"""客户端版本发布管理模块端到端测试（CI 上传、本地落盘、发布/回滚、latest.json、最低版本门禁与 RBAC）。"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from scripts.upload_release_to_admin import upload_release
from server.config import clear_settings_cache
from server.db import DatabaseManager, set_db_manager
from server.main import create_app


def _make_server(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    ci_token: str = "ci-secret-token-123456",
    public_base_url: str = "https://admin.daolue.test",
) -> tuple[DatabaseManager, TestClient, Path]:
    releases_dir = tmp_path / "releases"
    monkeypatch.setenv("DAXI_SERVER_RELEASES_DIR", str(releases_dir))
    monkeypatch.setenv("DAXI_SERVER_CI_UPLOAD_TOKEN", ci_token)
    monkeypatch.setenv("DAXI_SERVER_PUBLIC_BASE_URL", public_base_url)
    clear_settings_cache()
    db_url = f"sqlite:///{tmp_path / 'release_server.sqlite3'}"
    mgr = DatabaseManager(db_url)
    set_db_manager(mgr)
    return mgr, TestClient(create_app()), releases_dir


def _admin_headers(client: TestClient) -> dict[str, str]:
    r = client.post(
        "/api/admin/auth/login",
        json={"username": "admin", "password": "Admin@123456"},
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['data']['accessToken']}"}


def test_ci_upload_publish_download_and_auto_purge(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _mgr, client, releases_dir = _make_server(tmp_path, monkeypatch)
    with client:
        headers = _admin_headers(client)

        # 未携带或错误 CI Token 必须被拦截
        bad = client.post(
            "/api/ci/releases",
            headers={"X-CI-Token": "wrong"},
            json={"version": "1.0.37"},
        )
        assert bad.status_code == 401

        # 准备模拟 GitHub Actions 产物目录（含 macOS dmg + app.tar.gz + .sig + Windows exe + .sig）
        build_dir = tmp_path / "gh-assets-1037"
        build_dir.mkdir()
        mac_tar_bytes = b"fake-macos-updater-archive-1.0.37"
        mac_dmg_bytes = b"fake-macos-dmg-installer-1.0.37"
        win_exe_bytes = b"fake-windows-nsis-installer-1.0.37"

        (build_dir / "Daolue-v1.0.37-macos-aarch64.app.tar.gz").write_bytes(mac_tar_bytes)
        (build_dir / "Daolue-v1.0.37-macos-aarch64.app.tar.gz.sig").write_text(
            "MAC_MINISIGN_SIG_1037\n", encoding="utf-8"
        )
        (build_dir / "Daolue-v1.0.37-macos-aarch64.dmg").write_bytes(mac_dmg_bytes)
        (build_dir / "Daolue-v1.0.37-linux-x86_64.deb").write_bytes(b"deb")
        (build_dir / "Daolue-v1.0.37-linux-x86_64.AppImage").write_bytes(b"appimage")
        (build_dir / "Daolue-v1.0.37-windows-x86_64.exe").write_bytes(win_exe_bytes)
        (build_dir / "Daolue-v1.0.37-windows-x86_64.exe.sig").write_text(
            "WIN_MINISIGN_SIG_1037\n", encoding="utf-8"
        )

        # 直接通过 scripts/upload_release_to_admin.py 流式上传到 TestClient
        upload_result = upload_release(
            server_url="http://testserver",
            token="ci-secret-token-123456",
            tag="v1.0.37",
            assets_dir=build_dir,
            notes="## 1.0.37 更新\n- 新增后台版本管理",
            commit_sha="abcdef123456",
            client=client,  # type: ignore[arg-type]
        )
        assert len(upload_result["assets"]) == 5
        rel_id = upload_result["release"]["release"]["id"]
        assert upload_result["release"]["release"]["status"] == "draft"

        # 尚未发布前 latest.json 返回 404
        assert client.get("/api/releases/latest.json").status_code == 404

        # 后台发布 v1.0.37 上线
        pub = client.post(f"/api/admin/releases/{rel_id}/publish", headers=headers)
        assert pub.status_code == 200, pub.text
        pub_data = pub.json()["data"]
        assert pub_data["status"] == "published"
        assert sorted(pub_data["manifestPlatforms"]) == ["darwin-aarch64", "windows-x86_64"]

        # 公开 latest.json 严格符合 desktop/src/updater.rs 契约
        manifest_resp = client.get("/api/releases/latest.json")
        assert manifest_resp.status_code == 200
        manifest = manifest_resp.json()
        assert manifest["version"] == "1.0.37"
        assert "新增后台版本管理" in manifest["notes"]
        assert manifest["pub_date"].endswith("Z")
        assert manifest["platforms"]["darwin-aarch64"]["signature"] == "MAC_MINISIGN_SIG_1037"
        assert manifest["platforms"]["windows-x86_64"]["signature"] == "WIN_MINISIGN_SIG_1037"
        assert manifest["platforms"]["darwin-aarch64"]["url"].startswith(
            "https://admin.daolue.test/api/releases/download/"
        )

        # 下载安装包并校验 SHA-256 与下载计数自增
        mac_asset = next(
            a for a in pub_data["assets"] if a["fileName"].endswith(".app.tar.gz")
        )
        assert mac_asset["sha256"] == hashlib.sha256(mac_tar_bytes).hexdigest()
        dl = client.get(f"/api/releases/download/{mac_asset['id']}/{mac_asset['fileName']}")
        assert dl.status_code == 200
        assert dl.content == mac_tar_bytes
        assert dl.headers["x-content-sha256"] == mac_asset["sha256"]

        detail = client.get(f"/api/admin/releases/{rel_id}", headers=headers).json()["data"]
        assert detail["totalDownloads"] == 1

        # 已发布版本禁止 CI 覆写
        conflict = client.post(
            "/api/ci/releases",
            headers={"X-CI-Token": "ci-secret-token-123456"},
            json={"version": "1.0.37"},
        )
        assert conflict.status_code == 409

        # 网页手动创建 v1.0.38 草稿并上传更新包，发布后自动将 v1.0.37 归档
        r2 = client.post(
            "/api/admin/releases",
            headers=headers,
            json={"version": "1.0.38", "title": "Daolue v1.0.38", "notes": "修复问题"},
        )
        assert r2.status_code == 200, r2.text
        rel2_id = r2.json()["data"]["id"]

        up2 = client.post(
            f"/api/admin/releases/{rel2_id}/assets",
            headers=headers,
            data={
                "platform": "darwin-aarch64",
                "assetKind": "updater",
                "signature": "MAC_MINISIGN_SIG_1038",
            },
            files={
                "file": (
                    "Daolue-v1.0.38-macos-aarch64.app.tar.gz",
                    b"fake-macos-1.0.38",
                    "application/gzip",
                )
            },
        )
        assert up2.status_code == 200, up2.text

        pub2 = client.post(f"/api/admin/releases/{rel2_id}/publish", headers=headers)
        assert pub2.status_code == 200
        assert client.get("/api/releases/latest.json").json()["version"] == "1.0.38"

        # 旧版本仅保留记录和下载统计，不再占用安装包空间或提供无效更新。
        old_state = client.get(f"/api/admin/releases/{rel_id}", headers=headers).json()["data"]
        assert old_state["status"] == "archived"
        assert old_state["totalDownloads"] == 1
        assert old_state["totalSize"] == old_state["assetCount"] == 0
        assert len(old_state["assets"]) == 5
        assert not any(a["fileExists"] for a in old_state["assets"])
        assert not old_state["manifestPlatforms"] and not old_state["updaterReady"]
        assert not (releases_dir / "v1.0.37").exists()
        assert client.get(mac_asset["downloadUrl"]).status_code == 404
        assert client.get(up2.json()["data"]["downloadUrl"]).content == b"fake-macos-1.0.38"

        rollback = client.post(f"/api/admin/releases/{rel_id}/publish", headers=headers)
        assert rollback.status_code == 400
        assert client.get("/api/releases/latest.json").json()["version"] == "1.0.38"

        purge = client.post(f"/api/admin/releases/{rel_id}/purge-files", headers=headers)
        assert purge.status_code == 200
        assert purge.json()["data"]["removedFiles"] == 0
        assert client.post(f"/api/admin/releases/{rel2_id}/purge-files", headers=headers).status_code == 400

        # 补传同名但内容不同的文件不能沿用已清理文件的旧签名。
        restored = client.post(
            f"/api/admin/releases/{rel_id}/assets",
            headers=headers,
            files={"file": (mac_asset["fileName"], b"modified", "application/gzip")},
        )
        assert not restored.json()["data"]["hasSignature"]

        # 当前线上版本禁止删除
        del_live = client.delete(f"/api/admin/releases/{rel2_id}", headers=headers)
        assert del_live.status_code == 400

        del_old = client.delete(f"/api/admin/releases/{rel_id}", headers=headers)
        assert del_old.status_code == 200


def _draft(client, headers, version):
    url = "/api/admin/releases"
    created = client.post(url, headers=headers, json={"version": version})
    release_id = created.json()["data"]["id"]
    uploaded = client.post(
        f"{url}/{release_id}/assets", headers=headers,
        files={"file": ("desktop.deb", version.encode(), "application/octet-stream")},
    )
    assert uploaded.status_code == 200
    return f"{url}/{release_id}", uploaded.json()["data"]["downloadUrl"]


def test_draft_and_failed_publish_preserve_live_files(tmp_path, monkeypatch):
    from sqlalchemy.orm import Session

    _, client, root = _make_server(tmp_path, monkeypatch)
    with client:
        headers = _admin_headers(client)
        live, old_file = _draft(client, headers, "1.0.0")
        assert client.post(live + "/publish", headers=headers).status_code == 200
        new, new_file = _draft(client, headers, "1.0.1")
        _, draft_file = _draft(client, headers, "1.0.2")
        assert client.get(old_file).content == b"1.0.0"
        package = root / "v1.0.1" / "desktop.deb"
        package.unlink()
        assert client.post(new + "/publish", headers=headers).status_code == 400
        package.write_bytes(b"bad")
        assert client.post(new + "/publish", headers=headers).status_code == 400
        package.write_bytes(b"1.0.1")

        def fail_commit(self):
            raise RuntimeError("commit failed")

        with monkeypatch.context() as m:
            m.setattr(Session, "commit", fail_commit)
            with pytest.raises(RuntimeError, match="commit failed"):
                client.post(new + "/publish", headers=headers)
        assert client.get(old_file).content == b"1.0.0"
        assert client.get(live, headers=headers).json()["data"]["status"] == "published"
        assert client.post(new + "/publish", headers=headers).status_code == 200
        assert client.get(old_file).status_code == 404
        assert client.get(new_file).content == b"1.0.1"
        assert client.get(draft_file).content == b"1.0.2"


def test_incomplete_ci_upload_cannot_replace_live_release(tmp_path, monkeypatch):
    _, client, _ = _make_server(tmp_path, monkeypatch)
    with client:
        headers = _admin_headers(client)
        live, old_file = _draft(client, headers, "1.0.0")
        assert client.post(live + "/publish", headers=headers).status_code == 200
        new = client.post("/api/ci/releases", headers={"X-CI-Token": "ci-secret-token-123456"},
                          json={"version": "1.0.1"}).json()["release"]
        url = f"/api/admin/releases/{new['id']}"
        for suffix in ("linux.deb", "linux.AppImage", "macos.dmg", "macos.app.tar.gz", "windows.exe"):
            upload = client.post(url + "/assets", headers=headers,
                                 files={"file": (suffix, b"test", "application/octet-stream")})
            assert upload.status_code == 200
            # 传输中、以及虽有五个文件但缺少签名时，仍不能切换。
            assert client.post(url + "/publish", headers=headers).status_code == 400
        assert client.get(old_file).content == b"1.0.0"
        assert client.get(url, headers=headers).json()["data"]["status"] == "draft"


def test_auto_purge_failure_does_not_undo_publish(tmp_path, monkeypatch):
    _, client, root = _make_server(tmp_path, monkeypatch)
    with client:
        headers = _admin_headers(client)
        old, old_file = _draft(client, headers, "2.0.0")
        assert client.post(old + "/publish", headers=headers).status_code == 200
        new, new_file = _draft(client, headers, "2.0.1")
        original_unlink = Path.unlink

        def deny_old_file(path, *args, **kwargs):
            if path == root / "v2.0.0" / "desktop.deb":
                raise PermissionError("in use")
            return original_unlink(path, *args, **kwargs)

        with monkeypatch.context() as m:
            m.setattr(Path, "unlink", deny_old_file)
            result = client.post(new + "/publish", headers=headers)
        assert result.status_code == 200 and "清理失败" in result.json()["message"]
        assert client.get(new_file).content == b"2.0.1"
        assert client.get(new, headers=headers).json()["data"]["status"] == "published"
        assert client.get(old_file).content == b"2.0.0"
        retry = client.post(old + "/purge-files", headers=headers)
        assert retry.json()["data"]["freedBytes"] == len(b"2.0.0")
        assert client.get(old_file).status_code == 404


def test_yanked_files_and_restored_archive(tmp_path, monkeypatch):
    _, client, root = _make_server(tmp_path, monkeypatch)
    with client:
        headers = _admin_headers(client)
        old, old_file = _draft(client, headers, "2.0.0")
        new, new_file = _draft(client, headers, "2.0.1")
        assert client.post(old + "/publish", headers=headers).status_code == 200
        assert client.post(old + "/yank", headers=headers).status_code == 200
        assert client.get(old_file).content == b"2.0.0"
        other = root / "v2.0.0" / "unrelated.txt"
        other.write_text("keep")
        assert client.post(new + "/publish", headers=headers).status_code == 200
        assert client.get(old_file).status_code == 404
        assert other.read_text() == "keep"
        assert client.post(old + "/publish", headers=headers).status_code == 400
        restored = client.post(old + "/assets", headers=headers,
                               files={"file": ("desktop.deb", b"2.0.0", "application/octet-stream")})
        assert restored.status_code == 200
        assert client.post(old + "/publish", headers=headers).status_code == 200
        assert client.get(old_file).content == b"2.0.0"
        assert client.get(new_file).status_code == 404


def test_minimum_version_gate_and_device_version_distribution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _mgr, client, _releases_dir = _make_server(tmp_path, monkeypatch)
    with client:
        headers = _admin_headers(client)

        # 签发 2 个桌面密钥
        batch = client.post(
            "/api/admin/licenses/batch",
            headers=headers,
            json={"count": 2, "label": "版本测试"},
        )
        assert batch.status_code == 200
        key1 = batch.json()["data"]["items"][0]["plaintextKey"]
        key2 = batch.json()["data"]["items"][1]["plaintextKey"]

        # 两台设备分别以 1.0.35 与 1.0.37 激活
        a1 = client.post(
            "/api/client/license/activate",
            json={
                "license_key": key1,
                "device_fingerprint": "device-fp-old-11111111",
                "device_name": "OldMac",
                "device_os": "macOS 15",
                "app_version": "1.0.35",
            },
        )
        assert a1.status_code == 200, a1.text

        a2 = client.post(
            "/api/client/license/activate",
            json={
                "license_key": key2,
                "device_fingerprint": "device-fp-new-22222222",
                "device_name": "NewWin",
                "device_os": "Windows 11",
                "app_version": "1.0.37",
            },
        )
        assert a2.status_code == 200, a2.text

        # 配置最低兼容版本为 1.0.36
        pol = client.put(
            "/api/admin/releases/policy",
            headers=headers,
            json={
                "minSupportedVersion": "1.0.36",
                "minVersionMessage": "请升级至 1.0.36 及以上版本",
            },
        )
        assert pol.status_code == 200
        assert pol.json()["data"]["minSupportedVersion"] == "1.0.36"

        # 旧版本设备校验被拦截并收到自定义提示
        v_old = client.post(
            "/api/client/license/verify",
            json={
                "license_key": key1,
                "device_fingerprint": "device-fp-old-11111111",
                "app_version": "1.0.35",
            },
        )
        assert v_old.status_code == 403
        assert "请升级至 1.0.36 及以上版本" in v_old.json()["detail"]

        # 新版本设备校验照常放行
        v_new = client.post(
            "/api/client/license/verify",
            json={
                "license_key": key2,
                "device_fingerprint": "device-fp-new-22222222",
                "app_version": "1.0.37",
            },
        )
        assert v_new.status_code == 200

        # 终端版本分布统计与大盘汇总一致
        dist = client.get("/api/admin/releases/devices", headers=headers).json()["data"]
        assert dist["totalBoundDevices"] == 2
        assert dist["outdatedCount"] == 1
        assert {x["version"]: x["count"] for x in dist["byVersion"]} == {
            "1.0.35": 1,
            "1.0.37": 1,
        }

        overview = client.get("/api/admin/dashboard/overview", headers=headers).json()["data"]
        assert overview["releases"]["minSupportedVersion"] == "1.0.36"
        assert overview["releases"]["outdatedDevices"] == 1


def test_ci_upload_disabled_when_token_unset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _mgr, client, _releases_dir = _make_server(tmp_path, monkeypatch, ci_token="")
    with client:
        r = client.post("/api/ci/releases", json={"version": "1.0.37"})
        assert r.status_code == 503


def test_ci_desktop_upload_stays_draft(tmp_path, monkeypatch):
    from scripts.release_desktop import check_files

    _, client, _ = _make_server(tmp_path, monkeypatch)
    assets = tmp_path / "assets"
    assets.mkdir()
    for suffix in ("windows-x86_64.exe", "linux-x86_64.deb", "linux-x86_64.AppImage",
                   "macos-aarch64.dmg", "macos-aarch64.app.tar.gz"):
        path = assets / f"Daolue-v1.0.38-{suffix}"
        path.write_text(suffix)
        if suffix.endswith((".exe", ".tar.gz")):
            Path(str(path) + ".sig").write_text("test-signature")
    check_files(assets, "v1.0.38")
    with client:
        result = upload_release(server_url="http://testserver", token="ci-secret-token-123456",
                                tag="v1.0.38", assets_dir=assets, commit_sha="abc", client=client)
        assert len(result["assets"]) == 5
        rel_id = result["release"]["release"]["id"]
        rel = client.get(f"/api/admin/releases/{rel_id}", headers=_admin_headers(client)).json()["data"]
        assert rel["status"] == "draft" and rel["commitSha"] == "abc"
        assert rel["manifestPlatforms"] == ["darwin-aarch64", "windows-x86_64"]
        assert client.get("/api/releases/latest.json").status_code == 404


def test_ci_upload_checks_server_hash(tmp_path):
    import httpx

    (tmp_path / "example.deb").write_bytes(b"sample")

    def reply(request):
        if request.url.path == "/api/ci/releases":
            return httpx.Response(200, json={"release": {"status": "draft"}})
        return httpx.Response(200, json={"fileName": "example.deb", "fileSize": 6, "sha256": "wrong"})

    with httpx.Client(transport=httpx.MockTransport(reply)) as client:
        with pytest.raises(RuntimeError, match="SHA-256"):
            upload_release(server_url="http://testserver", token="test", tag="v1.0.38",
                           assets_dir=tmp_path, client=client)
