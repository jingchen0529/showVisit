//! 原生硬件指纹采集模块：用于桌面端一机一密永久绑定。
//!
//! 算法与 Python 兜底实现 (`app/core/device.py`) 保持逐位一致：
//!   fingerprint = SHA256("daxi-device-v1|<os>|<arch>|<hardware_id>")
//! 其中 hardware_id 来自操作系统底层稳定硬件标识（重装软件不变化）：
//!   - macOS:   IOPlatformExpertDevice -> IOPlatformUUID
//!   - Windows: HKLM\SOFTWARE\Microsoft\Cryptography -> MachineGuid
//!   - Linux:   /etc/machine-id（或 /var/lib/dbus/machine-id）

use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::process::Command;

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct DeviceIdentity {
    #[serde(default)]
    pub device_fingerprint: String,
    #[serde(default)]
    pub device_name: String,
    #[serde(default)]
    pub device_os: String,
    #[serde(default)]
    pub device_arch: String,
    #[serde(default)]
    pub hardware_source: String,
}

fn sha256_hex(input: &str) -> String {
    let mut hasher = Sha256::new();
    hasher.update(input.as_bytes());
    let digest = hasher.finalize();
    let mut out = String::with_capacity(digest.len() * 2);
    for byte in digest {
        out.push_str(&format!("{byte:02x}"));
    }
    out
}

pub fn compute_fingerprint(os: &str, arch: &str, hardware_id: &str) -> String {
    let normalized = hardware_id.trim().to_ascii_lowercase();
    let payload = format!("daxi-device-v1|{os}|{arch}|{normalized}");
    sha256_hex(&payload)
}

fn is_valid_hardware_id(value: &str) -> bool {
    let v = value.trim();
    if v.len() < 8 {
        return false;
    }
    let lower = v.to_ascii_lowercase();
    !matches!(
        lower.as_str(),
        "00000000-0000-0000-0000-000000000000"
            | "ffffffff-ffff-ffff-ffff-ffffffffffff"
            | "none"
            | "unknown"
            | "default string"
    )
}

#[cfg(target_os = "macos")]
fn read_os_hardware_id() -> Option<(String, &'static str)> {
    let output = Command::new("ioreg")
        .args(["-rd1", "-c", "IOPlatformExpertDevice"])
        .output()
        .ok()?;
    if !output.status.success() {
        return None;
    }
    let stdout = String::from_utf8_lossy(&output.stdout);
    for line in stdout.lines() {
        if line.contains("IOPlatformUUID")
            && let Some(val) = line.split('=').nth(1)
        {
            let cleaned = val.trim().trim_matches('"').trim();
            if is_valid_hardware_id(cleaned) {
                return Some((cleaned.to_string(), "macos-ioreg-uuid"));
            }
        }
    }
    None
}

#[cfg(target_os = "windows")]
fn read_os_hardware_id() -> Option<(String, &'static str)> {
    use std::os::windows::process::CommandExt;
    const CREATE_NO_WINDOW: u32 = 0x0800_0000;

    let output = Command::new("reg")
        .args([
            "query",
            r"HKLM\SOFTWARE\Microsoft\Cryptography",
            "/v",
            "MachineGuid",
        ])
        .creation_flags(CREATE_NO_WINDOW)
        .output()
        .ok()?;
    if output.status.success() {
        let stdout = String::from_utf8_lossy(&output.stdout);
        for line in stdout.lines() {
            if line.contains("MachineGuid")
                && let Some(val) = line.split_whitespace().last()
                && is_valid_hardware_id(val)
            {
                return Some((val.to_string(), "windows-machine-guid"));
            }
        }
    }
    None
}

#[cfg(target_os = "linux")]
fn read_os_hardware_id() -> Option<(String, &'static str)> {
    for (path, source) in [
        ("/etc/machine-id", "linux-machine-id"),
        ("/var/lib/dbus/machine-id", "linux-dbus-machine-id"),
        ("/sys/class/dmi/id/product_uuid", "linux-dmi-uuid"),
    ] {
        if let Ok(content) = std::fs::read_to_string(path) {
            let trimmed = content.trim();
            if is_valid_hardware_id(trimmed) {
                return Some((trimmed.to_string(), source));
            }
        }
    }
    None
}

#[cfg(not(any(target_os = "macos", target_os = "windows", target_os = "linux")))]
fn read_os_hardware_id() -> Option<(String, &'static str)> {
    None
}

fn read_hostname() -> String {
    if let Ok(name) = std::env::var("COMPUTERNAME").or_else(|_| std::env::var("HOSTNAME")) {
        let trimmed = name.trim();
        if !trimmed.is_empty() {
            return trimmed.to_string();
        }
    }
    if let Ok(output) = Command::new("hostname").output()
        && output.status.success()
    {
        let name = String::from_utf8_lossy(&output.stdout).trim().to_string();
        if !name.is_empty() {
            return name;
        }
    }
    "desktop-client".to_string()
}

pub fn collect_device_identity() -> DeviceIdentity {
    let os = std::env::consts::OS;
    let arch = std::env::consts::ARCH;
    let hostname = read_hostname();

    let (hw_id, source) = read_os_hardware_id().unwrap_or_else(|| {
        let fallback = format!("host:{hostname}:{os}:{arch}");
        (fallback, "hostname-fallback")
    });

    let fingerprint = compute_fingerprint(os, arch, &hw_id);
    DeviceIdentity {
        device_fingerprint: fingerprint,
        device_name: hostname,
        device_os: format!("{os}-{arch}"),
        device_arch: arch.to_string(),
        hardware_source: source.to_string(),
    }
}

#[cfg(test)]
mod tests {
    use super::{collect_device_identity, compute_fingerprint, is_valid_hardware_id};

    #[test]
    fn fingerprint_is_deterministic_and_64_hex() {
        let a = compute_fingerprint("macos", "aarch64", "A1B2C3D4-1111-2222-3333-444455556666");
        let b = compute_fingerprint("macos", "aarch64", "a1b2c3d4-1111-2222-3333-444455556666 ");
        let c = compute_fingerprint("macos", "aarch64", "B1B2C3D4-1111-2222-3333-444455556666");
        assert_eq!(a.len(), 64);
        assert_eq!(a, b);
        assert_ne!(a, c);
        assert!(a.chars().all(|ch| ch.is_ascii_hexdigit()));
    }

    #[test]
    fn rejects_placeholder_hardware_ids() {
        assert!(!is_valid_hardware_id("00000000-0000-0000-0000-000000000000"));
        assert!(!is_valid_hardware_id("short"));
        assert!(is_valid_hardware_id("550e8400-e29b-41d4-a716-446655440000"));
    }

    #[test]
    fn collects_stable_identity_on_host() {
        let first = collect_device_identity();
        let second = collect_device_identity();
        assert_eq!(first.device_fingerprint, second.device_fingerprint);
        assert_eq!(first.device_fingerprint.len(), 64);
        assert!(!first.device_name.is_empty());
    }
}
