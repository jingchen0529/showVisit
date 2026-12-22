//! 原生 Rust 自动更新器：完全兼容现有阿里云 OSS / GitHub Release `latest.json` 与 minisign 签名。

use std::collections::BTreeMap;
use std::io::Read;
use std::path::PathBuf;
use std::time::Duration;

use base64::Engine;
use minisign_verify::{PublicKey, Signature};
use semver::Version;
use serde::Deserialize;
use ureq::Agent;

use crate::config::ReleaseConfig;

#[derive(Debug, Clone, Deserialize)]
pub struct UpdateManifest {
    pub version: String,
    #[serde(default)]
    pub notes: String,
    #[serde(default)]
    #[allow(dead_code)]
    pub pub_date: String,
    #[serde(default)]
    pub platforms: BTreeMap<String, PlatformRelease>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct PlatformRelease {
    pub url: String,
    pub signature: String,
}

#[derive(Debug, Clone)]
pub struct AvailableUpdate {
    pub version: String,
    pub notes: String,
    pub download_url: String,
    pub signature: String,
}

pub fn current_platform_key() -> &'static str {
    #[cfg(all(target_os = "macos", target_arch = "aarch64"))]
    {
        "darwin-aarch64"
    }
    #[cfg(all(target_os = "macos", target_arch = "x86_64"))]
    {
        "darwin-x86_64"
    }
    #[cfg(all(target_os = "windows", target_arch = "x86_64"))]
    {
        "windows-x86_64"
    }
    #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
    {
        "linux-x86_64"
    }
    #[cfg(not(any(
        all(target_os = "macos", target_arch = "aarch64"),
        all(target_os = "macos", target_arch = "x86_64"),
        all(target_os = "windows", target_arch = "x86_64"),
        all(target_os = "linux", target_arch = "x86_64")
    )))]
    {
        "unknown"
    }
}

pub fn is_newer_version(current: &str, candidate: &str) -> bool {
    let cur = Version::parse(current.trim().trim_start_matches('v'));
    let cand = Version::parse(candidate.trim().trim_start_matches('v'));
    match (cur, cand) {
        (Ok(c), Ok(n)) => n > c,
        _ => candidate.trim() != current.trim(),
    }
}

pub fn decode_minisign_pubkey(raw_pubkey: &str) -> Result<PublicKey, String> {
    let trimmed = raw_pubkey.trim();
    if trimmed.starts_with("untrusted comment:") {
        return PublicKey::decode(trimmed).map_err(|e| format!("公钥解析失败: {e}"));
    }
    let decoded_bytes = base64::engine::general_purpose::STANDARD
        .decode(trimmed)
        .map_err(|e| format!("公钥 Base64 解码失败: {e}"))?;
    let decoded_text =
        String::from_utf8(decoded_bytes).map_err(|e| format!("公钥非 UTF-8 文本: {e}"))?;
    PublicKey::decode(&decoded_text)
        .or_else(|_| PublicKey::from_base64(trimmed))
        .map_err(|e| format!("minisign 公钥解析失败: {e}"))
}

pub fn decode_minisign_signature(raw_sig: &str) -> Result<Signature, String> {
    let trimmed = raw_sig.trim();
    if trimmed.starts_with("untrusted comment:") {
        return Signature::decode(trimmed).map_err(|e| format!("签名解析失败: {e}"));
    }
    let decoded_bytes = base64::engine::general_purpose::STANDARD
        .decode(trimmed)
        .map_err(|e| format!("签名 Base64 解码失败: {e}"))?;
    let decoded_text =
        String::from_utf8(decoded_bytes).map_err(|e| format!("签名非 UTF-8 文本: {e}"))?;
    Signature::decode(&decoded_text).map_err(|e| format!("minisign 签名解析失败: {e}"))
}

pub fn verify_payload_signature(
    raw_pubkey: &str,
    raw_sig: &str,
    payload: &[u8],
) -> Result<(), String> {
    let pubkey = decode_minisign_pubkey(raw_pubkey)?;
    let sig = decode_minisign_signature(raw_sig)?;
    pubkey
        .verify(payload, &sig, true)
        .map_err(|e| format!("安装包签名校验未通过: {e}"))
}

pub fn check_for_update(config: &ReleaseConfig) -> Result<Option<AvailableUpdate>, String> {
    let agent: Agent = Agent::config_builder()
        .timeout_connect(Some(Duration::from_secs(8)))
        .timeout_global(Some(Duration::from_secs(20)))
        .build()
        .into();

    let platform_key = current_platform_key();
    let mut last_err = String::from("未配置更新源地址");

    for endpoint in &config.updater.endpoints {
        match agent.get(endpoint).call() {
            Ok(mut resp) => {
                let text = match resp.body_mut().read_to_string() {
                    Ok(t) => t,
                    Err(err) => {
                        last_err = format!("读取更新清单失败: {err}");
                        continue;
                    }
                };
                let manifest: UpdateManifest = match serde_json::from_str(&text) {
                    Ok(m) => m,
                    Err(err) => {
                        last_err = format!("解析更新清单失败: {err}");
                        continue;
                    }
                };
                if !is_newer_version(&config.version, &manifest.version) {
                    return Ok(None);
                }
                let Some(entry) = manifest.platforms.get(platform_key) else {
                    return Err(format!("最新版本清单缺少当前平台 ({platform_key}) 安装包"));
                };
                return Ok(Some(AvailableUpdate {
                    version: manifest.version,
                    notes: manifest.notes,
                    download_url: entry.url.clone(),
                    signature: entry.signature.clone(),
                }));
            }
            Err(err) => {
                last_err = format!("连接更新源失败 ({endpoint}): {err}");
            }
        }
    }

    Err(last_err)
}

/// 下载并校验更新包，返回本地临时文件路径。
pub fn download_and_verify_update(
    config: &ReleaseConfig,
    update: &AvailableUpdate,
    mut on_progress: impl FnMut(u8),
) -> Result<PathBuf, String> {
    let agent: Agent = Agent::config_builder()
        .timeout_connect(Some(Duration::from_secs(15)))
        .timeout_global(Some(Duration::from_secs(600)))
        .build()
        .into();

    let mut resp = agent
        .get(&update.download_url)
        .call()
        .map_err(|e| format!("下载更新包失败: {e}"))?;

    let content_length: u64 = resp
        .headers()
        .get("content-length")
        .and_then(|v| v.to_str().ok())
        .and_then(|s| s.parse::<u64>().ok())
        .unwrap_or(0);

    let mut reader = resp.body_mut().as_reader();
    let mut data = Vec::new();
    let mut buf = [0u8; 64 * 1024];
    let mut downloaded: u64 = 0;
    let mut last_pct: u8 = 0;

    loop {
        let n = reader
            .read(&mut buf)
            .map_err(|e| format!("下载流中断: {e}"))?;
        if n == 0 {
            break;
        }
        data.extend_from_slice(&buf[..n]);
        downloaded += n as u64;
        if content_length > 0 {
            let pct = ((downloaded.saturating_mul(100)) / content_length).min(100) as u8;
            if pct != last_pct {
                last_pct = pct;
                on_progress(pct);
            }
        }
    }
    on_progress(100);

    verify_payload_signature(&config.updater.pubkey, &update.signature, &data)?;

    let ext = if update.download_url.ends_with(".app.tar.gz") {
        "app.tar.gz"
    } else if update.download_url.ends_with(".exe") {
        "exe"
    } else {
        "bin"
    };
    let dest = std::env::temp_dir().join(format!("daolue-update-{}.{ext}", update.version));
    std::fs::write(&dest, &data).map_err(|e| format!("写入更新包失败: {e}"))?;
    Ok(dest)
}

/// 安装已通过签名校验的更新包。
pub fn install_verified_update(artifact_path: &PathBuf) -> Result<(), String> {
    #[cfg(target_os = "macos")]
    {
        install_macos_tar_gz(artifact_path)
    }
    #[cfg(target_os = "windows")]
    {
        install_windows_nsis(artifact_path)
    }
    #[cfg(not(any(target_os = "macos", target_os = "windows")))]
    {
        let _ = artifact_path;
        Err("当前平台暂不支持应用内自动安装，请前往 Release 页面手动升级".to_string())
    }
}

#[cfg(target_os = "macos")]
fn install_macos_tar_gz(archive_path: &PathBuf) -> Result<(), String> {
    use flate2::read::GzDecoder;
    use std::fs::File;
    use std::process::Command;

    let current_exe = std::env::current_exe().map_err(|e| format!("无法定位当前程序: {e}"))?;
    // 期望结构: /Applications/Daolue.app/Contents/MacOS/daxi-desktop
    let app_bundle = current_exe
        .parent()
        .and_then(|p| p.parent())
        .and_then(|p| p.parent())
        .filter(|p| p.extension().is_some_and(|e| e == "app"))
        .ok_or_else(|| "当前非 .app 安装包运行环境，无法自动覆盖升级".to_string())?
        .to_path_buf();

    let extract_dir = std::env::temp_dir().join(format!("daolue-stage-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&extract_dir);
    std::fs::create_dir_all(&extract_dir).map_err(|e| format!("创建临时解压目录失败: {e}"))?;

    let file = File::open(archive_path).map_err(|e| format!("打开更新包失败: {e}"))?;
    let gz = GzDecoder::new(file);
    let mut archive = tar::Archive::new(gz);
    archive
        .unpack(&extract_dir)
        .map_err(|e| format!("解压 macOS 更新包失败: {e}"))?;

    let new_app = std::fs::read_dir(&extract_dir)
        .map_err(|e| format!("读取解压目录失败: {e}"))?
        .filter_map(Result::ok)
        .map(|e| e.path())
        .find(|p| p.extension().is_some_and(|e| e == "app"))
        .ok_or_else(|| "更新包中未找到 .app 应用目录".to_string())?;

    let backup_app = app_bundle.with_extension("app.bak");
    let _ = std::fs::remove_dir_all(&backup_app);
    std::fs::rename(&app_bundle, &backup_app).map_err(|e| format!("备份旧版应用失败: {e}"))?;

    if let Err(err) = std::fs::rename(&new_app, &app_bundle) {
        let _ = std::fs::rename(&backup_app, &app_bundle);
        return Err(format!("替换新版应用失败: {err}"));
    }
    let _ = std::fs::remove_dir_all(&backup_app);
    let _ = std::fs::remove_dir_all(&extract_dir);

    Command::new("open")
        .arg("-n")
        .arg(&app_bundle)
        .spawn()
        .map_err(|e| format!("重启新版应用失败: {e}"))?;
    Ok(())
}

#[cfg(target_os = "windows")]
fn install_windows_nsis(installer_path: &PathBuf) -> Result<(), String> {
    use std::process::Command;

    // 确认安装器进程确实拉起后才允许外层退出，避免 UAC 取消或权限错误时静默退出。
    Command::new(installer_path)
        .spawn()
        .map_err(|e| format!("启动 Windows 安装器失败（如 UAC 被取消请重试）: {e}"))?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn compares_semver_versions_correctly() {
        assert!(is_newer_version("1.0.35", "1.0.36"));
        assert!(is_newer_version("v1.0.35", "v1.1.0"));
        assert!(!is_newer_version("1.0.36", "1.0.36"));
        assert!(!is_newer_version("1.0.36", "1.0.35"));
    }

    #[test]
    fn decodes_embedded_minisign_pubkey() {
        let cfg = ReleaseConfig::load();
        assert!(decode_minisign_pubkey(&cfg.updater.pubkey).is_ok());
    }

    #[test]
    fn decodes_single_line_base64_minisign_signature() {
        let raw_sig = concat!(
            "untrusted comment: signature from minisign secret key\n",
            "RUQf6LRCGA9i559r3g7V1qNyJDApGip8MfqcadIgT9CuhV3EMhHoN1mGTkUidF/z7SrlQgXdy8ofjb7bNJJylDOocrCo8KLzZwo=\n",
            "trusted comment: timestamp:1633700835\tfile:test\tprehashed\n",
            "wLMDjy9FLAuxZ3q4NlEvkgtyhrr0gtTu6KC4KBJdITbbOeAi1zBIYo0v4iTgt8jJpIidRJnp94ABQkJAgAooBQ==\n",
        );
        let b64 = base64::engine::general_purpose::STANDARD.encode(raw_sig);
        assert!(!b64.contains('\n'));
        assert!(decode_minisign_signature(&b64).is_ok());
        assert!(decode_minisign_signature(raw_sig).is_ok());
    }
}
