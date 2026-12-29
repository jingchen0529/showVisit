//! 本地 Python 后端（127.0.0.1:8756）生命周期监督管理。
//!
//! 职责与原 Tauri 壳一致，并做两项关键优化：
//! 1. `reclaim_stale_backends` 仅刷新进程名与命令行，避免 `System::new_all()` 全系统扫描卡顿。
//! 2. 启动流程在后台线程异步执行，不阻塞原生窗口首屏秒开。

use std::io::{Read, Write};
use std::net::{Ipv4Addr, SocketAddr, SocketAddrV4, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use serde::Deserialize;
#[cfg(not(debug_assertions))]
use sysinfo::{Pid, ProcessRefreshKind, RefreshKind, Signal, System, UpdateKind};

use crate::device;
use crate::config::bundled_server_url;

pub const BACKEND_PORT: u16 = 8756;
pub const BACKEND_SERVICE_ID: &str = "com.daxi.backend";
pub const BACKEND_API_PROTOCOL: u32 = 2;
const BACKEND_START_TIMEOUT: Duration = Duration::from_secs(20);
const BACKEND_STOP_TIMEOUT: Duration = Duration::from_secs(5);

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum BackendState {
    Starting,
    Ready,
    DevExternal,
    Failed(String),
}

#[derive(Clone)]
pub struct BackendManager {
    child: Arc<Mutex<Option<Child>>>,
    state: Arc<Mutex<BackendState>>,
}

impl BackendManager {
    pub fn new() -> Self {
        Self {
            child: Arc::new(Mutex::new(None)),
            state: Arc::new(Mutex::new(BackendState::Starting)),
        }
    }

    fn set_state(&self, next: BackendState) {
        if let Ok(mut guard) = self.state.lock() {
            *guard = next;
        }
    }

    /// 异步启动随包后端并在就绪或失败时通过 `on_done` 唤醒 UI。
    pub fn start_async(
        &self,
        desktop_version: String,
        on_done: impl FnOnce(BackendState) + Send + 'static,
    ) {
        let manager = self.clone();
        thread::spawn(move || {
            let outcome = match spawn_backend(&desktop_version) {
                Ok(Some(child)) => {
                    if let Ok(mut guard) = manager.child.lock() {
                        *guard = Some(child);
                    }
                    BackendState::Ready
                }
                Ok(None) => BackendState::DevExternal,
                Err(err) => {
                    eprintln!("[cpui] backend startup error: {err}");
                    BackendState::Failed(err)
                }
            };
            manager.set_state(outcome.clone());
            on_done(outcome);
        });
    }

    pub fn stop(&self) -> Result<(), String> {
        let child = self
            .child
            .lock()
            .map_err(|_| "后端进程状态锁已损坏".to_string())?
            .take();
        match child {
            Some(child) => stop_child(child),
            None => Ok(()),
        }
    }
}

impl Default for BackendManager {
    fn default() -> Self {
        Self::new()
    }
}

pub fn port_is_listening() -> bool {
    let address = SocketAddr::V4(SocketAddrV4::new(Ipv4Addr::LOCALHOST, BACKEND_PORT));
    TcpStream::connect_timeout(&address, Duration::from_millis(150)).is_ok()
}

#[cfg(any(not(debug_assertions), test))]
fn has_option(command: &[String], name: &str, value: &str) -> bool {
    command
        .windows(2)
        .any(|pair| pair[0] == name && pair[1] == value)
        || command
            .iter()
            .any(|argument| argument == &format!("{name}={value}"))
}

/// 只识别桌面壳启动的固定后端，绝不误杀其他占端口程序。
#[cfg(any(not(debug_assertions), test))]
pub fn is_daxi_backend_command(process_name: &str, command: &[String]) -> bool {
    let name = process_name.to_ascii_lowercase();
    let executable_matches = name == "daxi" || name == "daxi.exe";
    let serves_api = command
        .iter()
        .any(|argument| argument.eq_ignore_ascii_case("serve"));
    executable_matches
        && serves_api
        && has_option(command, "--host", "127.0.0.1")
        && has_option(command, "--port", &BACKEND_PORT.to_string())
}

#[cfg(not(debug_assertions))]
fn reclaim_stale_backends() {
    let refresh = RefreshKind::new()
        .with_processes(ProcessRefreshKind::new().with_cmd(UpdateKind::Always));
    let mut system = System::new_with_specifics(refresh);
    let stale: Vec<Pid> = system
        .processes()
        .iter()
        .filter_map(|(pid, process)| {
            if pid.as_u32() != std::process::id()
                && is_daxi_backend_command(process.name(), process.cmd())
            {
                Some(*pid)
            } else {
                None
            }
        })
        .collect();

    if stale.is_empty() {
        return;
    }

    for pid in &stale {
        if let Some(process) = system.process(*pid) {
            eprintln!("[cpui] stopping stale backend pid={}", pid.as_u32());
            let _ = process.kill_with(Signal::Term);
        }
    }

    let deadline = Instant::now() + Duration::from_secs(2);
    while Instant::now() < deadline {
        system.refresh_processes_specifics(ProcessRefreshKind::new());
        if stale.iter().all(|pid| system.process(*pid).is_none()) {
            return;
        }
        thread::sleep(Duration::from_millis(100));
    }

    system.refresh_processes_specifics(ProcessRefreshKind::new());
    for pid in &stale {
        if let Some(process) = system.process(*pid) {
            eprintln!("[cpui] force killing stale backend pid={}", pid.as_u32());
            let _ = process.kill();
        }
    }
}

fn prepare_backend_port() -> Result<(), String> {
    #[cfg(not(debug_assertions))]
    reclaim_stale_backends();

    let deadline = Instant::now() + Duration::from_secs(4);
    while port_is_listening() && Instant::now() < deadline {
        thread::sleep(Duration::from_millis(100));
    }
    if port_is_listening() {
        Err(format!(
            "端口 {BACKEND_PORT} 仍被其他进程占用，拒绝连接旧后端"
        ))
    } else {
        Ok(())
    }
}

fn new_instance_id() -> String {
    let nanos = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_nanos();
    format!("{}-{nanos}", std::process::id())
}

#[derive(Debug, Deserialize)]
pub struct BackendIdentity {
    pub service_id: String,
    pub api_protocol: u32,
    pub backend_version: String,
    pub pid: u32,
    pub parent_pid: Option<u32>,
    pub instance_id: String,
}

pub fn backend_identity_matches(
    identity: &BackendIdentity,
    expected_pid: u32,
    expected_parent_pid: u32,
    expected_instance_id: &str,
    expected_version: &str,
) -> bool {
    identity.service_id == BACKEND_SERVICE_ID
        && identity.api_protocol == BACKEND_API_PROTOCOL
        && identity.backend_version == expected_version
        && identity.pid == expected_pid
        && identity.parent_pid == Some(expected_parent_pid)
        && identity.instance_id == expected_instance_id
}

fn fetch_backend_identity() -> Option<BackendIdentity> {
    let address = SocketAddr::V4(SocketAddrV4::new(Ipv4Addr::LOCALHOST, BACKEND_PORT));
    let mut stream = TcpStream::connect_timeout(&address, Duration::from_millis(250)).ok()?;
    stream
        .set_read_timeout(Some(Duration::from_millis(500)))
        .ok()?;
    stream
        .set_write_timeout(Some(Duration::from_millis(500)))
        .ok()?;
    stream
        .write_all(b"GET /api/health HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n")
        .ok()?;

    let mut response = String::new();
    stream.read_to_string(&mut response).ok()?;
    let (headers, body) = response.split_once("\r\n\r\n")?;
    if !headers.starts_with("HTTP/1.1 200") && !headers.starts_with("HTTP/1.0 200") {
        return None;
    }
    serde_json::from_str(body).ok()
}

fn wait_for_backend_ready(
    child: &mut Child,
    instance_id: &str,
    backend_version: &str,
) -> Result<(), String> {
    let deadline = Instant::now() + BACKEND_START_TIMEOUT;
    while Instant::now() < deadline {
        if let Some(status) = child
            .try_wait()
            .map_err(|error| format!("检查后端进程失败: {error}"))?
        {
            return Err(format!("后端启动后提前退出: {status}"));
        }
        if let Some(identity) = fetch_backend_identity()
            && backend_identity_matches(
                &identity,
                child.id(),
                std::process::id(),
                instance_id,
                backend_version,
            )
        {
            return Ok(());
        }
        thread::sleep(Duration::from_millis(120));
    }
    Err("等待新版后端健康检查超时".to_string())
}

fn stop_child(mut child: Child) -> Result<(), String> {
    let pid = child.id();
    drop(child.stdin.take());

    let deadline = Instant::now() + BACKEND_STOP_TIMEOUT;
    while Instant::now() < deadline {
        match child.try_wait() {
            Ok(Some(_)) => {
                eprintln!("[cpui] backend stopped pid={pid}");
                return Ok(());
            }
            Ok(None) => thread::sleep(Duration::from_millis(100)),
            Err(error) => return Err(format!("等待后端退出失败: {error}")),
        }
    }

    eprintln!("[cpui] backend graceful stop timed out; killing pid={pid}");
    match child.kill() {
        Ok(()) => {}
        Err(error) => {
            if child
                .try_wait()
                .map_err(|wait_error| format!("检查后端退出状态失败: {wait_error}"))?
                .is_none()
            {
                return Err(format!("强制结束后端失败: {error}"));
            }
        }
    }
    child
        .wait()
        .map_err(|error| format!("回收后端进程失败: {error}"))?;
    Ok(())
}

/// 定位打包后的随包后端 exe（兼容 macOS .app Resources、Windows 安装目录、Linux deb/AppImage）。
pub fn resolve_bundled_backend_exe() -> Option<PathBuf> {
    let exe_path = std::env::current_exe().ok()?;
    let exe_dir = exe_path.parent()?;
    resolve_backend_exe_from_dir(exe_dir)
}

pub fn resolve_backend_exe_from_dir(exe_dir: &Path) -> Option<PathBuf> {
    let exe_name = if cfg!(windows) { "daxi.exe" } else { "daxi" };
    let mut resource_roots = Vec::new();

    // macOS .app: Contents/MacOS/<bin> -> Contents/Resources/
    if let Some(contents) = exe_dir.parent() {
        resource_roots.push(contents.join("Resources"));
        // Linux deb/AppImage: /usr/bin/<bin> -> /usr/lib/<pkg>/ 或 ../share/<pkg>/
        resource_roots.push(contents.join("lib").join("daxi-desktop"));
        resource_roots.push(contents.join("lib").join("Daolue"));
        resource_roots.push(contents.join("share").join("daxi-desktop"));
        resource_roots.push(contents.join("share").join("Daolue"));
    }
    // Windows / 同级目录布局
    resource_roots.push(exe_dir.to_path_buf());

    for root in resource_roots {
        for sub in ["backend", "daxi"] {
            let candidate = root.join(sub).join(exe_name);
            if candidate.is_file() {
                return Some(candidate);
            }
        }
    }
    None
}

fn spawn_backend(desktop_version: &str) -> Result<Option<Child>, String> {
    let exe = match resolve_bundled_backend_exe() {
        Some(p) => p,
        None => {
            eprintln!("[cpui] 未找到随包后端 exe，跳过自动启动（开发模式请手动运行 daxi serve）");
            return Ok(None);
        }
    };

    #[cfg(debug_assertions)]
    if port_is_listening() {
        eprintln!("[cpui] dev backend already listening; skip bundled backend");
        return Ok(None);
    }

    prepare_backend_port()?;

    eprintln!("[cpui] launching backend: {}", exe.display());
    let instance_id = new_instance_id();
    let identity = device::collect_device_identity();
    let mut cmd = Command::new(&exe);
    cmd.arg("serve")
        .arg("--host")
        .arg("127.0.0.1")
        .arg("--port")
        .arg(BACKEND_PORT.to_string())
        .arg("--supervised")
        .env("DAXI_PARENT_PID", std::process::id().to_string())
        .env("DAXI_INSTANCE_ID", &instance_id)
        .env("DAXI_DESKTOP_VERSION", desktop_version)
        .env("DAXI_DEVICE_FINGERPRINT", &identity.device_fingerprint)
        .env("DAXI_DEVICE_NAME", &identity.device_name)
        .env("DAXI_DEVICE_OS", &identity.device_os)
        // 随包后端必须使用与桌面壳相同的中央平台地址，避免用户数据目录中的旧配置覆盖发布配置。
        .env("DAXI_SERVER_URL", bundled_server_url())
        .env("DAXI_REQUIRE_LICENSE", "true")
        .stdin(Stdio::piped());

    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        cmd.creation_flags(CREATE_NO_WINDOW);
    }

    let mut child = cmd
        .spawn()
        .map_err(|error| format!("启动后端失败: {error}"))?;
    if let Err(error) = wait_for_backend_ready(&mut child, &instance_id, desktop_version) {
        let _ = stop_child(child);
        return Err(error);
    }
    eprintln!(
        "[cpui] backend ready pid={} instance={instance_id}",
        child.id()
    );
    Ok(Some(child))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn command(args: &[&str]) -> Vec<String> {
        args.iter().map(|value| (*value).to_string()).collect()
    }

    #[test]
    fn matches_managed_backend_command() {
        let args = command(&[
            "/Applications/Daolue.app/Contents/Resources/backend/daxi",
            "serve",
            "--host",
            "127.0.0.1",
            "--port",
            &BACKEND_PORT.to_string(),
        ]);
        assert!(is_daxi_backend_command("daxi", &args));
        assert!(is_daxi_backend_command("DAXI.EXE", &args));
    }

    #[test]
    fn accepts_equals_style_options() {
        let args = command(&["daxi.exe", "serve", "--host=127.0.0.1", "--port=8756"]);
        assert!(is_daxi_backend_command("daxi.exe", &args));
    }

    #[test]
    fn rejects_unrelated_daxi_commands_and_processes() {
        let crawl = command(&["daxi", "crawl", "--host", "127.0.0.1", "--port", "8756"]);
        let other_port = command(&["daxi", "serve", "--host", "127.0.0.1", "--port", "9000"]);
        let other_program = command(&["other", "serve", "--host", "127.0.0.1", "--port", "8756"]);
        assert!(!is_daxi_backend_command("daxi", &crawl));
        assert!(!is_daxi_backend_command("daxi", &other_port));
        assert!(!is_daxi_backend_command("other", &other_program));
    }

    #[test]
    fn health_identity_rejects_old_or_unrelated_backend() {
        let mut identity = BackendIdentity {
            service_id: BACKEND_SERVICE_ID.to_string(),
            api_protocol: BACKEND_API_PROTOCOL,
            backend_version: "1.2.3".to_string(),
            pid: 200,
            parent_pid: Some(100),
            instance_id: "instance-abc".to_string(),
        };
        assert!(backend_identity_matches(
            &identity,
            200,
            100,
            "instance-abc",
            "1.2.3"
        ));

        identity.backend_version = "1.2.2".to_string();
        assert!(!backend_identity_matches(
            &identity,
            200,
            100,
            "instance-abc",
            "1.2.3"
        ));
        identity.backend_version = "1.2.3".to_string();
        identity.pid = 201;
        assert!(!backend_identity_matches(
            &identity,
            200,
            100,
            "instance-abc",
            "1.2.3"
        ));
    }
}
