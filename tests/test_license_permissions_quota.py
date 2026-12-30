"""授权管理权限、配额和桌面端绑定生命周期验收。"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import select

from server.config import clear_settings_cache
from server.db import DatabaseManager, set_db_manager
from server.main import create_app
from server.models import AdminRole


def _make_server_client(tmp_path: Path) -> tuple[DatabaseManager, TestClient]:
    clear_settings_cache()
    manager = DatabaseManager(f"sqlite:///{tmp_path / 'license-policy.sqlite3'}")
    set_db_manager(manager)
    return manager, TestClient(create_app())


def _login(
    client: TestClient,
    username: str = "admin",
    password: str = "Admin@123456",
) -> dict[str, str]:
    response = client.post(
        "/api/admin/auth/login",
        json={"username": username, "password": password},
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['data']['accessToken']}"}


def _menu_ids(client: TestClient, headers: dict[str, str]) -> dict[str, int]:
    response = client.get("/api/admin/system/menus", headers=headers)
    assert response.status_code == 200, response.text
    result: dict[str, int] = {}

    def collect(nodes: list[dict]) -> None:
        for node in nodes:
            code = node.get("authCode")
            if code:
                result[code] = int(node["id"])
            collect(node.get("children") or [])

    collect(response.json()["data"])
    return result


def _create_user(
    client: TestClient,
    headers: dict[str, str],
    *,
    username: str,
    role_ids: list[int],
) -> int:
    response = client.post(
        "/api/admin/system/users",
        headers=headers,
        json={
            "username": username,
            "password": "Password@123",
            "realName": username,
            "roleIds": role_ids,
        },
    )
    assert response.status_code == 200, response.text
    return int(response.json()["data"]["id"])


def _issue(
    client: TestClient,
    headers: dict[str, str],
    *,
    owner_user_id: int | None = None,
    count: int = 1,
) -> dict:
    payload: dict[str, object] = {"count": count, "label": "policy-test"}
    if owner_user_id is not None:
        payload["ownerUserId"] = owner_user_id
    response = client.post("/api/admin/licenses/batch", headers=headers, json=payload)
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _activate(
    client: TestClient,
    plaintext_key: str,
    fingerprint: str = "desktop-policy-test-0001",
) -> dict[str, str]:
    response = client.post(
        "/api/client/license/activate",
        json={
            "license_key": plaintext_key,
            "device_fingerprint": fingerprint,
            "device_name": "Policy-Test-Desktop",
            "device_os": "macos-aarch64",
            "app_version": "1.0.38",
        },
    )
    assert response.status_code == 200, response.text
    return {
        "Authorization": f"Bearer {response.json()['access_token']}",
        "X-Device-Fingerprint": fingerprint,
    }


def test_seed_roles_are_read_only_for_license_mutations(tmp_path: Path) -> None:
    manager, client = _make_server_client(tmp_path)
    with client:
        with manager.session_factory() as db:
            roles = {
                role.code: {menu.auth_code for menu in role.menus}
                for role in db.execute(select(AdminRole)).scalars().all()
            }
        mutation_codes = {"license:create", "license:toggle", "license:revoke"}
        assert "license:list" in roles["operator"]
        assert not mutation_codes & roles["operator"]
        assert "license:list" in roles["viewer"]
        assert not mutation_codes & roles["viewer"]
    manager.engine.dispose()


def test_regular_account_can_view_own_license_but_cannot_mutate(tmp_path: Path) -> None:
    manager, client = _make_server_client(tmp_path)
    with client:
        admin_headers = _login(client)
        menu_ids = _menu_ids(client, admin_headers)
        role = client.post(
            "/api/admin/system/roles",
            headers=admin_headers,
            json={
                "code": "license_reader_with_stale_mutation_codes",
                "name": "授权只读",
                "menuIds": [
                    menu_ids["license:list"],
                    menu_ids["license:create"],
                    menu_ids["license:toggle"],
                    menu_ids["license:revoke"],
                ],
            },
        )
        assert role.status_code == 200, role.text
        user_id = _create_user(
            client,
            admin_headers,
            username="license_reader",
            role_ids=[int(role.json()["data"]["id"])],
        )
        issued = _issue(client, admin_headers, owner_user_id=user_id)
        license_item = issued["items"][0]
        reader_headers = _login(client, "license_reader", "Password@123")

        listed = client.get("/api/admin/licenses", headers=reader_headers)
        assert listed.status_code == 200, listed.text
        assert [row["id"] for row in listed.json()["data"]["items"]] == [license_item["id"]]
        assert listed.json()["data"]["quota"]["used"] == 1

        assert (
            client.post(
                "/api/admin/licenses/batch",
                headers=reader_headers,
                json={"count": 1},
            ).status_code
            == 403
        )
        assert (
            client.put(
                f"/api/admin/licenses/{license_item['id']}",
                headers=reader_headers,
                json={"label": "must-be-denied"},
            ).status_code
            == 403
        )
        assert (
            client.post(
                f"/api/admin/licenses/{license_item['id']}/status",
                headers=reader_headers,
                json={"enabled": False},
            ).status_code
            == 403
        )
        assert (
            client.post(
                f"/api/admin/licenses/{license_item['id']}/revoke",
                headers=reader_headers,
                json={"reason": "must-be-denied"},
            ).status_code
            == 403
        )
    manager.engine.dispose()


def test_super_admin_enforces_batch_and_owner_quota_and_audits_rejection(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("DAXI_SERVER_LICENSE_BATCH_MAX", "2")
    monkeypatch.setenv("DAXI_SERVER_LICENSE_OWNER_QUOTA", "2")
    manager, client = _make_server_client(tmp_path)
    with client:
        admin_headers = _login(client)
        issued = _issue(client, admin_headers, count=2)
        assert issued["quota"] == {"limit": 2, "used": 2, "remaining": 0}

        too_many = client.post(
            "/api/admin/licenses/batch",
            headers=admin_headers,
            json={"count": 3},
        )
        assert too_many.status_code == 400

        over_quota = client.post(
            "/api/admin/licenses/batch",
            headers=admin_headers,
            json={"count": 1},
        )
        assert over_quota.status_code == 409
        assert "配额" in over_quota.json()["error"]

        admin_id = int(client.get("/api/admin/user/info", headers=admin_headers).json()["data"]["userId"])
        listed = client.get(
            "/api/admin/licenses",
            headers=admin_headers,
            params={"ownerUserId": admin_id},
        ).json()["data"]
        assert listed["total"] == 2
        assert listed["batchMax"] == 2
        assert listed["quota"] == {"limit": 2, "used": 2, "remaining": 0}
        audit = client.get(
            "/api/admin/system/audit-logs",
            headers=admin_headers,
            params={"action": "license.batch_create_rejected"},
        ).json()["data"]["items"]
        assert audit[0]["detail"]["statusCode"] == 409
        assert audit[0]["detail"]["count"] == 1
    manager.engine.dispose()


def test_bound_desktop_survives_metadata_edit_but_not_disable(tmp_path: Path) -> None:
    manager, client = _make_server_client(tmp_path)
    with client:
        admin_headers = _login(client)
        item = _issue(client, admin_headers)["items"][0]
        desktop_headers = _activate(client, item["plaintextKey"])

        edited = client.put(
            f"/api/admin/licenses/{item['id']}",
            headers=admin_headers,
            json={"label": "after-edit", "remark": "metadata-only"},
        )
        assert edited.status_code == 200, edited.text
        assert edited.json()["data"]["boundDeviceFingerprint"] == "desktop-policy-test-0001"
        assert client.get("/api/client/shows/stats", headers=desktop_headers).status_code == 200

        disabled = client.post(
            f"/api/admin/licenses/{item['id']}/status",
            headers=admin_headers,
            json={"enabled": False, "reason": "policy test"},
        )
        assert disabled.status_code == 200, disabled.text
        assert client.get("/api/client/shows/stats", headers=desktop_headers).status_code == 403

        enabled = client.post(
            f"/api/admin/licenses/{item['id']}/status",
            headers=admin_headers,
            json={"enabled": True},
        )
        assert enabled.status_code == 200, enabled.text
        assert client.get("/api/client/shows/stats", headers=desktop_headers).status_code == 200
    manager.engine.dispose()
