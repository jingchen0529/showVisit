"""把同一发布身份写入 CPUI 桌面配置、Cargo.toml 与 PyInstaller 后端源码。"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from urllib.parse import urlparse

_SEMVER_RE = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$"
)
_CARGO_PACKAGE_VERSION_RE = re.compile(
    r'(\[package\][\s\S]*?^version\s*=\s*")([^"]+)(")',
    re.MULTILINE,
)


def _stamp_cargo_version(cargo_toml_path: Path, version: str) -> None:
    text = cargo_toml_path.read_text(encoding="utf-8")
    updated, count = _CARGO_PACKAGE_VERSION_RE.subn(
        rf"\g<1>{version}\g<3>",
        text,
        count=1,
    )
    if count != 1:
        raise ValueError(f"{cargo_toml_path} 缺少 [package] version 字段")
    cargo_toml_path.write_text(updated, encoding="utf-8")


def stamp_release(
    *,
    version: str,
    build_id: str,
    updater_url: str,
    config_path: Path,
    build_info_path: Path,
    cargo_toml_path: Path | None = None,
) -> None:
    """原子发布所需的身份来源必须在后端与桌面端打包前一起更新。"""
    if not _SEMVER_RE.fullmatch(version):
        raise ValueError(f"非法发布版本: {version!r}")
    if not build_id.strip():
        raise ValueError("后端 build_id 不能为空")
    parsed_url = urlparse(updater_url)
    if parsed_url.scheme != "https" or not parsed_url.netloc:
        raise ValueError("updater URL 必须是完整 HTTPS 地址")

    config = json.loads(config_path.read_text(encoding="utf-8"))
    if isinstance(config.get("updater"), dict) and isinstance(
        config["updater"].get("endpoints"), list
    ):
        endpoints = config["updater"]["endpoints"]
        if not endpoints:
            raise ValueError(f"{config_path.name} 缺少 updater endpoints")
        config["version"] = version
        config["updater"]["endpoints"] = [updater_url, *endpoints[1:]]
    elif isinstance(config.get("plugins", {}).get("updater", {}).get("endpoints"), list):
        endpoints = config["plugins"]["updater"]["endpoints"]
        if not endpoints:
            raise ValueError(f"{config_path.name} 缺少 updater endpoints")
        config["version"] = version
        config["plugins"]["updater"]["endpoints"] = [updater_url, *endpoints[1:]]
    else:
        raise ValueError(f"{config_path.name} 缺少 updater endpoints")

    config_path.write_text(
        json.dumps(config, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    resolved_cargo = cargo_toml_path
    if resolved_cargo is None:
        sibling = config_path.parent / "Cargo.toml"
        if sibling.is_file():
            resolved_cargo = sibling
    if resolved_cargo is not None:
        _stamp_cargo_version(resolved_cargo, version)

    build_info_path.write_text(
        '"""由发布流水线生成；不要在构建产物中手工修改。"""\n\n'
        f"BACKEND_VERSION = {version!r}\n"
        f"BACKEND_BUILD_ID = {build_id!r}\n",
        encoding="utf-8",
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--version", required=True)
    parser.add_argument("--build-id", required=True)
    parser.add_argument("--updater-url", required=True)
    parser.add_argument(
        "--config",
        type=Path,
        default=Path("desktop/release.json"),
    )
    parser.add_argument(
        "--cargo-toml",
        type=Path,
        default=None,
    )
    parser.add_argument("--build-info", type=Path, default=Path("app/build_info.py"))
    args = parser.parse_args()
    stamp_release(
        version=args.version,
        build_id=args.build_id,
        updater_url=args.updater_url,
        config_path=args.config,
        build_info_path=args.build_info,
        cargo_toml_path=args.cargo_toml,
    )


if __name__ == "__main__":
    main()
