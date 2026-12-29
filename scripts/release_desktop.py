"""在 Apple 芯片 Mac 上运行 python -m scripts.release_desktop vX.Y.Z。"""

from __future__ import annotations

import argparse
import base64
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from scripts.sign_updater_artifact import sign_artifact
from scripts.upload_release_to_admin import upload_release

ROOT = Path(__file__).resolve().parents[1]
SERVER = "https://daxi.idaolue.com"
KEY = Path.home() / ".tauri/daolue_signing.key"
TOKEN = Path.home() / ".config/daxi/ci-upload-token"
UPDATERS = ("windows-x86_64.exe", "macos-aarch64.app.tar.gz")


def check_files(assets: Path, tag: str) -> None:
    suffixes = [*UPDATERS, *(s + ".sig" for s in UPDATERS),
                "linux-x86_64.deb", "linux-x86_64.AppImage", "macos-aarch64.dmg"]
    expected = {f"Daolue-{tag}-{s}" for s in suffixes}
    if {p.name for p in assets.iterdir()} != expected or any(
        p.is_symlink() or not p.is_file() or not p.stat().st_size for p in assets.iterdir()
    ):
        raise ValueError("产物必须完整匹配本次版本的五个安装/更新包和两份签名")


def check_run(info: dict, sha: str, tag: str) -> None:
    expected = dict(headSha=sha, headBranch="main", workflowName="Release",
                    event="workflow_dispatch", displayTitle=f"Desktop {tag}", conclusion="success")
    if any(info[k] != value for k, value in expected.items()):
        raise ValueError(f"Actions 结果与本次构建不一致，停止上传。{info}")


def output(*args: str) -> str:
    return subprocess.check_output(args, cwd=ROOT, text=True).strip()


def build_mac(tmp: Path, assets: Path, sha: str, tag: str) -> None:
    src = tmp / "source"
    src.mkdir()
    with (tmp / "source.tar").open("wb") as archive:
        subprocess.run(["git", "archive", sha], cwd=ROOT, stdout=archive, check=True)
    subprocess.run(["tar", "-xf", tmp / "source.tar"], cwd=src, check=True)
    subprocess.run(["bash", "scripts/build_macos.sh", tag, sha, assets,
                    sys.executable, ROOT / "pw-browsers"], cwd=src, check=True,
                   env={**os.environ, "DAXI_BUNDLED_SERVER_URL": SERVER})
    mac = assets / f"Daolue-{tag}-macos-aarch64.app.tar.gz"
    sign_artifact(artifact_path=mac, sig_output_path=Path(str(mac) + ".sig"),
                  raw_private_key=KEY.read_text().strip(),
                  password=os.getenv("TAURI_SIGNING_PRIVATE_KEY_PASSWORD", ""))


def verify_signatures(tmp: Path, assets: Path, tag: str) -> None:
    pubkey = json.loads((ROOT / "desktop/release.json").read_text())["updater"]["pubkey"]
    (tmp / "sign.pub").write_bytes(base64.b64decode(pubkey))
    for suffix in UPDATERS:
        payload = assets / f"Daolue-{tag}-{suffix}"
        sig = Path(str(payload) + ".sig").read_text().strip()
        (tmp / "sign.minisig").write_bytes(base64.b64decode(sig, validate=True))
        subprocess.run(["minisign", "-V", "-p", tmp / "sign.pub", "-m", payload,
                        "-x", tmp / "sign.minisig"], check=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version", help="vX.Y.Z")
    parser.add_argument("--run-id", type=int, help="复用同提交、同版本的 Actions 运行")
    parser.add_argument("--verify-only", action="store_true", help="构建并校验，不上传后台")
    args = parser.parse_args()
    tag = args.version
    if not re.fullmatch(r"v(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", tag):
        parser.error("请使用 vX.Y.Z 格式的版本号")
    if (sys.platform, platform.machine()) != ("darwin", "arm64"):
        parser.error("请在 Apple 芯片 Mac 上运行")
    os.environ["PATH"] = f"{Path.home()}/.local/share/daxi-release/bin:" + os.environ["PATH"]
    for tool in ("cargo-packager", "minisign", "gh"):
        if not shutil.which(tool):
            parser.error(f"缺少 {tool}，请参阅 BUILD.md")
    if not KEY.is_file() or (not args.verify_only and not TOKEN.is_file()):
        parser.error("缺少本机签名密钥或后台上传令牌，请参阅 BUILD.md")
    sha = output("git", "rev-parse", "HEAD")
    if (output("git", "branch", "--show-current") != "main"
            or output("git", "status", "--porcelain", "--untracked-files=no")
            or not output("git", "ls-remote", "origin", "refs/heads/main").startswith(sha)):
        parser.error("请先将本机 main 的代码提交并同步至 origin/main")
    run_id = args.run_id
    if not run_id:
        response = output("gh", "workflow", "run", "release.yml", "--ref", "main", "-f", f"version={tag}")
        match = re.search(r"/actions/runs/(\d+)", response)
        if not match:
            parser.error("未取得运行编号，请在 Actions 查到本次运行后带 --run-id 重试")
        run_id = int(match[1])
    print(f"{tag} · {sha} · Actions {run_id}", flush=True)
    with tempfile.TemporaryDirectory(prefix="daxi-release-") as folder:
        tmp = Path(folder).resolve()
        assets = tmp / "assets"
        assets.mkdir()
        build_mac(tmp, assets, sha, tag)
        subprocess.run(["gh", "run", "watch", str(run_id), "--compact", "--interval", "30", "--exit-status"],
                       cwd=ROOT, check=True)
        info = json.loads(output("gh", "run", "view", str(run_id), "--json",
                                 "headSha,headBranch,workflowName,event,displayTitle,conclusion"))
        check_run(info, sha, tag)
        for label in ("windows-x86_64", "linux-x86_64"):
            output("gh", "run", "download", str(run_id), "--name", f"release-assets-{label}",
                   "--dir", str(assets))
        check_files(assets, tag)
        verify_signatures(tmp, assets, tag)
        version_dir = ROOT / "desktop/dist" / tag
        version_dir.mkdir(parents=True, exist_ok=True)
        dest = Path(tempfile.mkdtemp(prefix=f"{run_id}-", dir=version_dir)) / "assets"
        shutil.move(assets, dest)
        print(f"三端产物已校验并保存到 {dest}", flush=True)
        if not args.verify_only:
            upload_release(server_url=SERVER, token=TOKEN.read_text().strip(), tag=tag,
                           assets_dir=dest, commit_sha=sha)
            print(f"{tag} 已上传到草稿，等待人工发布 {SERVER}/release/list")


if __name__ == "__main__":
    main()
