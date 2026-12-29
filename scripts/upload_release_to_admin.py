"""将 GitHub Actions 构建产物及 minisign 签名流式上传至后台版本发布服务。

用法示例：
  python scripts/upload_release_to_admin.py \
    --server-url https://admin.example.com \
    --token "$DAXI_CI_UPLOAD_TOKEN" \
    --tag v1.0.37 \
    --assets-dir release-assets \
    --notes-file release-notes.md \
    --commit-sha "$GITHUB_SHA"
"""

from __future__ import annotations

import argparse
import hashlib
import os
import sys
from pathlib import Path
from typing import Any

import httpx


def infer_asset_meta(file_name: str, *, has_sig: bool) -> tuple[str, str]:
    lower = file_name.lower()
    if "macos-aarch64" in lower or "darwin-aarch64" in lower or "arm64" in lower:
        platform = "darwin-aarch64"
    elif "macos-x86_64" in lower or "darwin-x86_64" in lower:
        platform = "darwin-x86_64"
    elif "windows" in lower or lower.endswith((".exe", ".msi")):
        platform = "windows-x86_64"
    elif "linux" in lower or lower.endswith((".deb", ".appimage", ".rpm")):
        platform = "linux-x86_64"
    elif lower.endswith((".dmg", ".app.tar.gz")):
        platform = "darwin-aarch64"
    else:
        platform = "other"

    if lower.endswith(".app.tar.gz") or (lower.endswith(".exe") and has_sig):
        kind = "updater"
    else:
        kind = "installer"
    return platform, kind


def collect_uploadable_assets(assets_dir: Path) -> list[tuple[Path, str]]:
    """收集构建目录中的真实安装包/更新包及其伴生 .sig 签名内容。"""
    if not assets_dir.is_dir():
        raise FileNotFoundError(f"产物目录不存在: {assets_dir}")

    results: list[tuple[Path, str]] = []
    for path in sorted(assets_dir.iterdir()):
        if not path.is_file():
            continue
        if path.name.endswith(".sig") or path.name == "latest.json":
            continue
        sig_path = path.with_name(f"{path.name}.sig")
        sig_text = ""
        if sig_path.is_file():
            sig_text = sig_path.read_text(encoding="utf-8").strip()
        results.append((path, sig_text))
    return results


def upload_release(
    *,
    server_url: str,
    token: str,
    tag: str,
    assets_dir: Path,
    notes: str = "",
    title: str = "",
    commit_sha: str = "",
    is_prerelease: bool = False,
    timeout: float = 600.0,
    client: httpx.Client | None = None,
) -> dict[str, Any]:
    base_url = server_url.strip().rstrip("/")
    if not base_url:
        raise ValueError("server_url 不能为空")
    if not token.strip():
        raise ValueError("token 不能为空")

    norm_tag = tag.strip()
    version = norm_tag.lstrip("vV")
    headers = {"X-CI-Token": token.strip()}

    assets = collect_uploadable_assets(assets_dir)
    if not assets:
        raise ValueError(f"目录 {assets_dir} 下未找到任何可上传的构建产物")

    own_client = client is None
    http = client or httpx.Client(timeout=httpx.Timeout(timeout, connect=30.0))
    try:
        upsert_resp = http.post(
            f"{base_url}/api/ci/releases",
            headers=headers,
            json={
                "version": version,
                "tag": norm_tag,
                "title": title.strip() or f"Daolue {norm_tag}",
                "notes": notes,
                "isPrerelease": is_prerelease,
                "commitSha": commit_sha.strip(),
            },
        )
        if upsert_resp.status_code >= 400:
            raise RuntimeError(
                f"创建/更新版本草稿失败 ({upsert_resp.status_code}): {upsert_resp.text}"
            )
        release_info = upsert_resp.json()
        if release_info["release"]["status"] != "draft":
            raise RuntimeError("后台返回的版本不是草稿，停止上传")

        uploaded: list[dict[str, Any]] = []
        for file_path, sig_text in assets:
            platform, asset_kind = infer_asset_meta(
                file_path.name, has_sig=bool(sig_text)
            )
            with file_path.open("rb") as fp:
                resp = http.post(
                    f"{base_url}/api/ci/releases/{version}/assets",
                    headers=headers,
                    data={
                        "platform": platform,
                        "assetKind": asset_kind,
                        "signature": sig_text,
                    },
                    files={"file": (file_path.name, fp, "application/octet-stream")},
                )
            if resp.status_code >= 400:
                raise RuntimeError(
                    f"上传产物 {file_path.name} 失败 ({resp.status_code}): {resp.text}"
                )
            item = resp.json()
            with file_path.open("rb") as fp:
                digest = hashlib.file_digest(fp, "sha256").hexdigest()
            if (item.get("fileName") != file_path.name
                    or item.get("fileSize") != file_path.stat().st_size
                    or item.get("sha256") != digest
                    or item.get("signature", "") != sig_text):
                raise RuntimeError(f"{file_path.name} 上传后文件信息、SHA-256 或签名不匹配")
            uploaded.append(item)
            print(
                f"uploaded: {file_path.name} "
                f"[{platform}/{asset_kind}] ({item.get('fileSize', 0)} bytes)"
            )

        return {"release": release_info, "assets": uploaded}
    finally:
        if own_client:
            http.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="上传构建产物到管理后台")
    parser.add_argument(
        "--server-url",
        default=os.environ.get("DAXI_ADMIN_SERVER_URL", ""),
        help="后台服务公网地址（如 https://admin.example.com）",
    )
    parser.add_argument(
        "--token",
        default=os.environ.get("DAXI_CI_UPLOAD_TOKEN", ""),
        help="后台配置的 DAXI_SERVER_CI_UPLOAD_TOKEN",
    )
    parser.add_argument("--tag", required=True, help="发布 tag，例如 v1.0.37")
    parser.add_argument(
        "--assets-dir",
        type=Path,
        required=True,
        help="包含构建产物与 .sig 文件的目录",
    )
    parser.add_argument("--notes-file", type=Path, default=None, help="更新日志 Markdown 文件")
    parser.add_argument("--title", default="", help="版本标题")
    parser.add_argument("--commit-sha", default="", help="Git 提交哈希")
    parser.add_argument("--prerelease", action="store_true", help="标记为预发布版本")
    parser.add_argument("--timeout", type=float, default=600.0, help="单文件上传超时秒数")
    args = parser.parse_args()

    notes = ""
    if args.notes_file and args.notes_file.is_file():
        notes = args.notes_file.read_text(encoding="utf-8")

    result = upload_release(
        server_url=args.server_url,
        token=args.token,
        tag=args.tag,
        assets_dir=args.assets_dir,
        notes=notes,
        title=args.title,
        commit_sha=args.commit_sha,
        is_prerelease=args.prerelease,
        timeout=args.timeout,
    )
    print(f"done: uploaded {len(result['assets'])} assets for {args.tag}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
