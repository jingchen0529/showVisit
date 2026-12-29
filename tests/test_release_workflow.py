"""Static contract tests for .github/workflows/release.yml (Specs 11 & 12)."""

from __future__ import annotations

from pathlib import Path

import yaml


WORKFLOW_PATH = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "release.yml"


def _load_workflow() -> dict:
    return yaml.safe_load(WORKFLOW_PATH.read_text(encoding="utf-8"))


def test_release_publish_jobs_require_push_event_and_version_tag():
    """Spec 11：手动 workflow_dispatch 仅构建产物，绝不触发 GitHub Release 或后台自动上传。"""
    workflow = _load_workflow()
    for job_name in ("publish", "assemble-latest-json"):
        condition = str(workflow["jobs"][job_name].get("if") or "")
        assert "github.event_name == 'push'" in condition
        assert "startsWith(github.ref, 'refs/tags/v')" in condition


def test_release_uploads_to_self_hosted_admin_without_oss():
    """发版流水线不再同步阿里云 OSS，改为通过 upload_release_to_admin.py 上传至自建后台本地存储。"""
    workflow = _load_workflow()
    steps = workflow["jobs"]["assemble-latest-json"]["steps"]
    all_runs = "\n".join(str(step.get("run", "")) for step in steps)

    assert "oss://" not in all_runs
    assert "ossutil" not in all_runs

    upload_step = next(
        step
        for step in steps
        if "scripts/upload_release_to_admin.py" in str(step.get("run", ""))
    )
    env = upload_step.get("env") or {}
    assert "DAXI_ADMIN_SERVER_URL" in env
    assert "DAXI_CI_UPLOAD_TOKEN" in env


def test_release_desktop_build_embeds_admin_origin_as_platform_url():
    """桌面安装包必须在编译期携带中央平台地址，不能交给用户手工填写。"""
    workflow = _load_workflow()
    steps = workflow["jobs"]["build"]["steps"]
    package_step = next(
        step
        for step in steps
        if "cargo packager --release" in str(step.get("run", ""))
    )
    env = package_step.get("env") or {}
    assert env.get("DAXI_BUNDLED_SERVER_URL") == "${{ secrets.DAXI_ADMIN_SERVER_URL }}"
    assert "DAXI_BUNDLED_SERVER_URL" in str(package_step.get("run", ""))
    assert "https://*" in str(package_step.get("run", ""))


def test_manual_build_stamps_version_and_names_assets_consistently():
    steps = _load_workflow()["jobs"]["build"]["steps"]
    stamp = next(s for s in steps if "scripts/stamp_release.py" in s.get("run", ""))
    collect = next(s for s in steps if "scripts/sign_updater_artifact.py" in s.get("run", ""))
    assert "inputs.version" in stamp["if"]
    assert stamp["env"]["RELEASE_VERSION"] == "${{ inputs.version || github.ref_name }}"
    assert collect["env"]["RELEASE_VERSION"] == stamp["env"]["RELEASE_VERSION"]
    assert 'version="${RELEASE_VERSION}"' in collect["run"]
