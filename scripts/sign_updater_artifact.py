"""使用 minisign 为更新包生成与 latest.json / 客户端校验器兼容的单行 Base64 .sig 文件。"""

from __future__ import annotations

import argparse
import base64
import os
import subprocess
import tempfile
from pathlib import Path


def normalize_secret_key(raw_key: str) -> str:
    """支持直接传入 minisign 原文私钥或单行 Base64 编码私钥。"""
    trimmed = raw_key.strip()
    if not trimmed:
        raise ValueError("签名私钥为空")
    if trimmed.startswith("untrusted comment:"):
        return trimmed + "\n"
    try:
        decoded = base64.b64decode(trimmed, validate=True).decode("utf-8").strip()
    except Exception as exc:  # noqa: BLE001
        raise ValueError("签名私钥既不是 minisign 原文，也不是有效 Base64 文本") from exc
    if not decoded.startswith("untrusted comment:"):
        raise ValueError("解码后的签名私钥缺少 untrusted comment 头")
    return decoded + "\n"


def encode_signature_single_line(raw_minisign_sig: str) -> str:
    """将多行 minisign 签名编码为单行 Base64（与 latest.json 字符串字段及客户端解码一致）。"""
    text = raw_minisign_sig.strip() + "\n"
    if not text.startswith("untrusted comment:"):
        raise ValueError("minisign 输出格式异常")
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


def sign_artifact(
    *,
    artifact_path: Path,
    sig_output_path: Path,
    raw_private_key: str,
    password: str = "",
    minisign_bin: str = "minisign",
) -> Path:
    if not artifact_path.is_file():
        raise FileNotFoundError(f"待签名产物不存在: {artifact_path}")

    key_text = normalize_secret_key(raw_private_key)
    with tempfile.TemporaryDirectory(prefix="daxi-sign-") as tmp_dir:
        tmp = Path(tmp_dir)
        key_file = tmp / "minisign.key"
        raw_sig_file = tmp / "artifact.minisig"
        key_file.write_text(key_text, encoding="utf-8")
        try:
            os.chmod(key_file, 0o600)
        except OSError:
            pass

        cmd = [
            minisign_bin,
            "-Sm",
            str(artifact_path),
            "-s",
            str(key_file),
            "-x",
            str(raw_sig_file),
        ]
        result = subprocess.run(
            cmd,
            input=f"{password}\n",
            text=True,
            capture_output=True,
            check=False,
        )
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "").strip()
            raise RuntimeError(f"minisign 签名失败 (exit={result.returncode}): {detail}")

        raw_sig = raw_sig_file.read_text(encoding="utf-8")
        encoded_sig = encode_signature_single_line(raw_sig)
        sig_output_path.write_text(encoded_sig, encoding="utf-8")
        return sig_output_path


def main() -> None:
    parser = argparse.ArgumentParser(description="使用 minisign 生成更新包单行 Base64 .sig")
    parser.add_argument("artifact", type=Path, help="待签名更新包路径")
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="输出 .sig 路径，默认为 <artifact>.sig",
    )
    parser.add_argument(
        "--minisign-bin",
        default=os.environ.get("MINISIGN_BIN", "minisign"),
        help="minisign 可执行文件路径",
    )
    args = parser.parse_args()

    private_key = os.environ.get("TAURI_SIGNING_PRIVATE_KEY", "")
    password = os.environ.get("TAURI_SIGNING_PRIVATE_KEY_PASSWORD", "")
    output_path = args.output or Path(f"{args.artifact}.sig")

    sign_artifact(
        artifact_path=args.artifact,
        sig_output_path=output_path,
        raw_private_key=private_key,
        password=password,
        minisign_bin=args.minisign_bin,
    )
    print(f"signed: {args.artifact.name} -> {output_path.name}")


if __name__ == "__main__":
    main()
