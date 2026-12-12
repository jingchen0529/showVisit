"""Static contract tests for .github/workflows/release.yml (Specs 11 & 12)."""

from __future__ import annotations

from pathlib import Path

import yaml


WORKFLOW_PATH = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "release.yml"


def _load_workflow() -> dict:
    return yaml.safe_load(WORKFLOW_PATH.read_text(encoding="utf-8"))


def test_release_publish_jobs_require_push_event_and_version_tag():
    """Spec 11：手动 workflow_dispatch 仅构建产物，绝不触发 GitHub Release 或 OSS 发布。"""
    workflow = _load_workflow()
    for job_name in ("publish", "assemble-latest-json"):
        condition = str(workflow["jobs"][job_name].get("if") or "")
        assert "github.event_name == 'push'" in condition
        assert "startsWith(github.ref, 'refs/tags/v')" in condition


def test_oss_uploads_and_verifies_packages_before_publishing_latest_json():
    """Spec 12：必须先上传安装包与签名并完成公网校验，最后才更新 OSS latest.json。"""
    workflow = _load_workflow()
    steps = workflow["jobs"]["assemble-latest-json"]["steps"]
    names = [step.get("name", "") for step in steps]

    upload_assets_idx = next(
        i for i, step in enumerate(steps) if "oss://" in str(step.get("run", "")) and ".app.tar.gz" in str(step.get("run", ""))
    )
    verify_assets_idx = next(
        i for i, step in enumerate(steps) if "updater-urls.txt" in str(step.get("run", "")) and "--head" in str(step.get("run", ""))
    )
    publish_latest_idx = next(
        i for i, step in enumerate(steps) if "oss://${OSS_BUCKET}/releases/latest.json" in str(step.get("run", ""))
    )
    verify_feed_idx = next(
        i for i, step in enumerate(steps) if "uploaded-latest.json" in str(step.get("run", ""))
    )

    assert upload_assets_idx < verify_assets_idx < publish_latest_idx < verify_feed_idx, names
    assert "latest.json" not in str(steps[upload_assets_idx].get("run", ""))
