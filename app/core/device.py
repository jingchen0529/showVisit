"""设备硬件指纹采集（优先复用 Tauri Rust 原生注入，兜底与 Rust 算法逐位一致）。"""

from __future__ import annotations

import hashlib
import os
import platform
import socket
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path

_INVALID_HW_IDS = {
    "00000000-0000-0000-0000-000000000000",
    "ffffffff-ffff-ffff-ffff-ffffffffffff",
    "none",
    "unknown",
    "default string",
}


@dataclass(frozen=True)
class DeviceIdentity:
    device_fingerprint: str
    device_name: str
    device_os: str
    device_arch: str
    hardware_source: str

    def as_dict(self) -> dict[str, str]:
        return asdict(self)


def _rust_os_name() -> str:
    sys_name = platform.system().lower()
    if sys_name == "darwin":
        return "macos"
    if sys_name == "windows":
        return "windows"
    if sys_name == "linux":
        return "linux"
    return sys_name or "unknown"


def _rust_arch_name() -> str:
    machine = platform.machine().lower()
    if machine in ("arm64", "aarch64"):
        return "aarch64"
    if machine in ("x86_64", "amd64", "x64"):
        return "x86_64"
    return machine or "unknown"


def _is_valid_hw_id(value: str) -> bool:
    v = value.strip()
    return len(v) >= 8 and v.lower() not in _INVALID_HW_IDS


def compute_device_fingerprint(os_name: str, arch_name: str, hardware_id: str) -> str:
    normalized = hardware_id.strip().lower()
    payload = f"daxi-device-v1|{os_name}|{arch_name}|{normalized}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _read_os_hardware_id(os_name: str) -> tuple[str, str] | None:
    if os_name == "macos":
        try:
            proc = subprocess.run(
                ["ioreg", "-rd1", "-c", "IOPlatformExpertDevice"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            if proc.returncode == 0:
                for line in proc.stdout.splitlines():
                    if "IOPlatformUUID" in line and "=" in line:
                        val = line.split("=", 1)[1].strip().strip('"').strip()
                        if _is_valid_hw_id(val):
                            return val, "macos-ioreg-uuid"
        except Exception:
            pass
    elif os_name == "windows":
        try:
            import winreg  # type: ignore[import-not-found]

            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography"
            ) as key:
                val, _ = winreg.QueryValueEx(key, "MachineGuid")
                if isinstance(val, str) and _is_valid_hw_id(val):
                    return val, "windows-machine-guid"
        except Exception:
            pass
    elif os_name == "linux":
        for path, source in (
            ("/etc/machine-id", "linux-machine-id"),
            ("/var/lib/dbus/machine-id", "linux-dbus-machine-id"),
            ("/sys/class/dmi/id/product_uuid", "linux-dmi-uuid"),
        ):
            try:
                content = Path(path).read_text(encoding="utf-8").strip()
                if _is_valid_hw_id(content):
                    return content, source
            except OSError:
                continue
    return None


def get_device_identity() -> DeviceIdentity:
    os_name = _rust_os_name()
    arch_name = _rust_arch_name()
    env_fp = os.environ.get("DAXI_DEVICE_FINGERPRINT", "").strip()
    env_name = os.environ.get("DAXI_DEVICE_NAME", "").strip()
    env_os = os.environ.get("DAXI_DEVICE_OS", "").strip()
    hostname = env_name or socket.gethostname() or "desktop-client"

    if len(env_fp) >= 16:
        return DeviceIdentity(
            device_fingerprint=env_fp,
            device_name=hostname,
            device_os=env_os or f"{os_name}-{arch_name}",
            device_arch=arch_name,
            hardware_source="tauri-native-env",
        )

    hw = _read_os_hardware_id(os_name)
    if hw is not None:
        hw_id, source = hw
    else:
        hw_id, source = f"host:{hostname}:{os_name}:{arch_name}", "hostname-fallback"

    return DeviceIdentity(
        device_fingerprint=compute_device_fingerprint(os_name, arch_name, hw_id),
        device_name=hostname,
        device_os=f"{os_name}-{arch_name}",
        device_arch=arch_name,
        hardware_source=source,
    )
