"""Release builds two platforms on Actions and assembles a draft on the Mac."""

from pathlib import Path

import pytest
import yaml

WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/release.yml"


def test_actions_only_builds_windows_linux_on_dispatch():
    text = WORKFLOW.read_text()
    workflow = yaml.safe_load(text)
    triggers = workflow.get("on", workflow.get(True))
    assert set(triggers) == {"workflow_dispatch"}
    assert triggers["workflow_dispatch"]["inputs"]["version"]["required"]
    assert workflow["permissions"] == {"contents": "read"}
    assert set(workflow["jobs"]) == {"verify", "build"}
    build = workflow["jobs"]["build"]
    assert build["needs"] == "verify"
    assert {x["label"] for x in build["strategy"]["matrix"]["include"]} == {
        "windows-x86_64", "linux-x86_64",
    }
    for forbidden in ("macos-", "action-gh-release", "gh release", "oss://", "DAXI_CI_UPLOAD_TOKEN"):
        assert forbidden not in text


def test_ci_stamps_and_signs_only_versioned_artifacts():
    workflow = yaml.safe_load(WORKFLOW.read_text())
    build = workflow["jobs"]["build"]
    assert build["env"]["RELEASE_VERSION"] == "${{ inputs.version }}"
    assert build["env"]["DAXI_BUNDLED_SERVER_URL"] == "https://daxi.idaolue.com"
    assert "inputs.version" in workflow["run-name"]
    steps = build["steps"]
    commands = "\n".join(s.get("run", "") for s in steps)
    assert 'scripts/stamp_release.py' in commands
    assert 'DAXI_BUNDLED_SERVER_URL}/api/releases/latest.json' in commands
    assert 'scripts/sign_updater_artifact.py' in commands
    assert 'Daolue-${RELEASE_VERSION}-${LABEL}' in commands
    assert steps[-1]["uses"].startswith("actions/upload-artifact@")


def test_local_release_requires_all_five_assets_and_two_signatures(tmp_path):
    from scripts.release_desktop import check_files

    tag = "v1.0.38"
    for suffix in ("windows-x86_64.exe", "windows-x86_64.exe.sig", "linux-x86_64.AppImage",
                   "linux-x86_64.deb", "macos-aarch64.dmg", "macos-aarch64.app.tar.gz",
                   "macos-aarch64.app.tar.gz.sig"):
        (tmp_path / f"Daolue-{tag}-{suffix}").write_bytes(b"test")
    check_files(tmp_path, tag)
    with pytest.raises(ValueError):
        check_files(tmp_path, "v1.0.39")
    (tmp_path / "old.exe").touch()
    with pytest.raises(ValueError):
        check_files(tmp_path, tag)
    (tmp_path / "old.exe").unlink()
    (tmp_path / f"Daolue-{tag}-windows-x86_64.exe.sig").write_bytes(b"")
    with pytest.raises(ValueError):
        check_files(tmp_path, tag)


def test_run_must_match_source_and_version():
    from scripts.release_desktop import check_run

    info = dict(headSha="abc", displayTitle="Desktop v1.0.38", headBranch="main",
                event="workflow_dispatch", workflowName="Release", conclusion="success")
    check_run(info, "abc", "v1.0.38")
    for field, bad in (("headSha", "def"), ("displayTitle", "Desktop v1.0.37"),
                       ("conclusion", "failure"), ("headBranch", "dev"), ("workflowName", "other")):
        with pytest.raises(ValueError):
            check_run({**info, field: bad}, "abc", "v1.0.38")


@pytest.mark.parametrize("verify_only", [True, False])
def test_mac_coordinator_uploads_only_after_verification(tmp_path, monkeypatch, verify_only):
    import json
    import sys
    from scripts import release_desktop as release

    calls = []
    tag = "v1.0.38"
    sha = "b" * 40

    def mock_output(*args):
        if args[:2] == ("git", "branch"):
            return "main"
        if args[:2] == ("git", "status"):
            return ""
        if args[0] == "git":
            return sha
        if args[:3] == ("gh", "workflow", "run"):
            return "https://github.com/test/project/actions/runs/1234"
        assert args[3] == "1234"
        if args[2] == "view":
            return json.dumps(dict(headSha=sha, headBranch="main", workflowName="Release",
                                   event="workflow_dispatch", displayTitle=f"Desktop {tag}",
                                   conclusion="success"))
        assert args[2] == "download"
        files = ("exe", "exe.sig") if "windows" in args[5] else ("deb", "AppImage")
        for ext in files:
            name = f"Daolue-{tag}-{args[5].removeprefix('release-assets-')}.{ext}"
            (Path(args[-1]) / name).write_bytes(b"ci")

    def build_mac(tmp, assets, commit, version):
        assert (commit, version) == (sha, tag)
        for ext in ("dmg", "app.tar.gz", "app.tar.gz.sig"):
            (assets / f"Daolue-{tag}-macos-aarch64.{ext}").write_bytes(b"local")

    def upload(**kwargs):
        assert calls == ["verified"]
        assert (kwargs["commit_sha"], kwargs["tag"]) == (sha, tag)
        assert kwargs["server_url"] == "https://daxi.idaolue.com"
        release.check_files(kwargs["assets_dir"], tag)
        calls.append("uploaded")

    monkeypatch.setattr(release, "ROOT", tmp_path)
    monkeypatch.setattr(release, "KEY", Path(__file__))
    monkeypatch.setattr(release, "TOKEN", tmp_path / "token")
    if not verify_only:
        release.TOKEN.write_text("test")
    monkeypatch.setattr(sys, "argv", ["release", tag] + (["--verify-only"] if verify_only else []))
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(release.platform, "machine", lambda: "arm64")
    monkeypatch.setattr(release.shutil, "which", lambda tool: tool)
    monkeypatch.setattr(release.subprocess, "run", lambda *a, **kw: None)
    monkeypatch.setattr(release, "output", mock_output)
    monkeypatch.setattr(release, "build_mac", build_mac)
    monkeypatch.setattr(release, "verify_signatures", lambda *a: calls.append("verified"))
    monkeypatch.setattr(release, "upload_release", upload)
    release.main()
    assert calls == (["verified"] if verify_only else ["verified", "uploaded"])
