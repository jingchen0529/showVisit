"""中央云端服务（RBAC、不可解绑一机一密密钥、云端演出/城市库）与桌面端联动端到端测试。"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core import paths
from app.core.clock import utc_now
from app.core.device import DeviceIdentity
from app.main import app as desktop_app
from app.models import PriceRange, RawShowItem, Show, ShowSession, ShowStatus, SourcePlatform, TicketTier, Venue
from app.repositories.remote_meta_repo import RemoteMetaRepository
from app.repositories.remote_show_repo import RemoteShowRepository
from app.repositories.show_repo import ShowQuery
from app.repositories.storage.remote_store import RemoteStorage
from app.services.license_client import LicenseClient, set_license_client
from server.db import DatabaseManager, set_db_manager
from server.main import create_app
from server.models import LicenseKey
from server.security import generate_license_key, hash_license_key, mask_license_key


def _make_server_client(db_url: str) -> tuple[DatabaseManager, TestClient]:
    mgr = DatabaseManager(db_url)
    set_db_manager(mgr)
    srv_app = create_app()
    return mgr, TestClient(srv_app)


def _admin_login(client: TestClient, username: str = "admin", password: str = "Admin@123456") -> dict[str, str]:
    r = client.post("/api/admin/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    token = r.json()["data"]["accessToken"]
    return {"Authorization": f"Bearer {token}"}


def _build_complete_show(source_id: str, title: str, session_specs: list[tuple[str, str, float]]) -> tuple[RawShowItem, Show]:
    now = utc_now()
    sessions_raw = []
    sessions = []
    for sid, dt_str, price in session_specs:
        dt = datetime.fromisoformat(dt_str)
        sessions_raw.append(
            {
                "id": sid,
                "name": dt_str,
                "start_time": dt_str,
                "ticket_tiers": [{"name": f"{int(price)}元", "price": price, "available": True}],
            }
        )
        sessions.append(
            ShowSession(
                session_id=sid,
                name=dt_str,
                start_time=dt,
                ticket_tiers=[TicketTier(name=f"{int(price)}元", price=price, available=True)],
            )
        )
    raw = RawShowItem(
        source=SourcePlatform.DAEYES,
        source_id=source_id,
        title=title,
        city="北京",
        venue_name="测试大剧院",
        category="话剧歌剧",
        sessions_raw=sessions_raw,
        raw_payload={
            "detail_enriched": True,
            "detail_complete": True,
            "ticket_sessions_requested": len(session_specs),
            "ticket_sessions_failed": 0,
        },
        crawled_at=now,
    )
    min_p = min(p for _, _, p in session_specs)
    max_p = max(p for _, _, p in session_specs)
    show = Show(
        id=f"daeyes:{source_id}",
        source=SourcePlatform.DAEYES,
        source_id=source_id,
        title=title,
        category="话剧歌剧",
        venue=Venue(name="测试大剧院", city="北京"),
        price=PriceRange(min_price=min_p, max_price=max_p),
        status=ShowStatus.ONSALE,
        start_time=sessions[0].start_time,
        sessions=sessions,
        extras={
            "detail_enriched": True,
            "detail_complete": True,
            "ticket_sessions_requested": len(session_specs),
            "ticket_sessions_failed": 0,
            "ticket_tier_count": len(session_specs),
        },
        crawled_at=now,
        normalized_at=now,
    )
    return raw, show


def test_rbac_roles_menus_users_and_permission_enforcement(tmp_path: Path):
    db_url = f"sqlite:///{tmp_path / 'server.sqlite3'}"
    _mgr, client = _make_server_client(db_url)
    with client:
        super_headers = _admin_login(client)

        # 1. 超级管理员可以看到全部 5 个顶级目录，且按既定顺序与 4 字菜单名展示（含独立采集记录）
        menus_resp = client.get("/api/admin/menu/all", headers=super_headers)
        assert menus_resp.status_code == 200
        menu_tree = menus_resp.json()["data"]
        top_names = [m["name"] for m in menu_tree]
        assert top_names == ["Dashboard", "TicketData", "LicenseCenter", "ReleaseCenter", "System"]
        leaf_titles = [
            child["meta"]["title"]
            for root in menu_tree
            for child in (root.get("children") or [])
        ]
        assert leaf_titles == [
            "数据总览",
            "演出数据",
            "采集记录",
            "平台管理",
            "城市管理",
            "授权管理",
            "版本发布",
            "系统配置",
            "账号管理",
            "角色权限",
            "菜单管理",
            "操作日志",
        ]
        assert all(len(t) == 4 for t in leaf_titles)

        # 2. 获取完整菜单树，定位只读查看所需节点
        tree_resp = client.get("/api/admin/system/menus", headers=super_headers)
        assert tree_resp.status_code == 200
        menu_id_by_code: dict[str, int] = {}

        def _collect(nodes):
            for n in nodes:
                if n.get("authCode"):
                    menu_id_by_code[n["authCode"]] = n["id"]
                for ch in n.get("children") or []:
                    _collect([ch])

        _collect(tree_resp.json()["data"])
        assert "license:create" in menu_id_by_code
        assert "ticket:show:list" in menu_id_by_code

        # 3. 新建受限角色（仅大盘 + 演出查看，无密钥与系统管理权限）
        role_resp = client.post(
            "/api/admin/system/roles",
            headers=super_headers,
            json={
                "code": "show_reader",
                "name": "演出只读专员",
                "menuIds": [
                    menu_id_by_code["dashboard:overview"],
                    menu_id_by_code["ticket:show:list"],
                ],
            },
        )
        assert role_resp.status_code == 200, role_resp.text
        role_id = role_resp.json()["data"]["id"]

        # 4. 新建绑定该角色的普通管理员
        user_resp = client.post(
            "/api/admin/system/users",
            headers=super_headers,
            json={
                "username": "alice",
                "password": "Password@123",
                "realName": "爱丽丝",
                "roleIds": [role_id],
            },
        )
        assert user_resp.status_code == 200, user_resp.text

        # 5. alice 登录：动态路由只包含 Dashboard & TicketData（自动向上补齐父目录，不含空目录）
        alice_headers = _admin_login(client, "alice", "Password@123")
        alice_menus = client.get("/api/admin/menu/all", headers=alice_headers).json()["data"]
        assert [m["name"] for m in alice_menus] == ["Dashboard", "TicketData"]
        assert [c["name"] for c in alice_menus[1]["children"]] == ["TicketShows"]

        # 6. 后端接口真实 RBAC 拦截：允许查演出，拒绝查密钥 / 删演出 / 改角色
        assert client.get("/api/admin/shows", headers=alice_headers).status_code == 200
        assert client.get("/api/admin/licenses", headers=alice_headers).status_code == 403
        assert (
            client.post(
                "/api/admin/shows/clear",
                headers=alice_headers,
                json={"scope": "all", "confirm": True},
            ).status_code
            == 403
        )
        assert client.get("/api/admin/system/users", headers=alice_headers).status_code == 403

        # 7. 菜单管理：禁止形成循环父子关系，且新增/删除可正常落库
        new_menu = client.post(
            "/api/admin/system/menus",
            headers=super_headers,
            json={
                "parentId": menu_id_by_code["system:manage"],
                "type": "button",
                "name": "CustomBtn",
                "title": "自定义测试按钮",
                "authCode": "system:custom:test",
            },
        )
        assert new_menu.status_code == 200
        btn_id = new_menu.json()["data"]["id"]
        cycle_resp = client.put(
            f"/api/admin/system/menus/{btn_id}",
            headers=super_headers,
            json={"parentId": btn_id},
        )
        assert cycle_resp.status_code == 400
        assert client.delete(f"/api/admin/system/menus/{btn_id}", headers=super_headers).status_code == 200

        # 8. 操作审计日志完整记录上述行为
        audit_resp = client.get("/api/admin/system/audit-logs", headers=super_headers)
        assert audit_resp.status_code == 200
        actions = {row["action"] for row in audit_resp.json()["data"]["items"]}
        assert {"admin.login", "system.role.create", "system.user.create", "system.menu.create"} <= actions


def test_license_immutable_single_device_binding_and_db_trigger(tmp_path: Path):
    db_url = f"sqlite:///{tmp_path / 'lic.sqlite3'}"
    mgr, client = _make_server_client(db_url)
    with client:
        admin_headers = _admin_login(client)

        # 1. 批量签发密钥，仅本次返回明文
        issue_resp = client.post(
            "/api/admin/licenses/batch",
            headers=admin_headers,
            json={"count": 2, "label": "北京采集机"},
        )
        assert issue_resp.status_code == 200
        created = issue_resp.json()["data"]["items"]
        assert len(created) == 2
        key1 = created[0]["plaintextKey"]
        lic1_id = created[0]["id"]
        assert key1.startswith("DAXI-")

        # 列表接口绝不回传明文
        list_resp = client.get("/api/admin/licenses", headers=admin_headers)
        assert list_resp.status_code == 200
        for row in list_resp.json()["data"]["items"]:
            assert "plaintextKey" not in row

        # 2. 设备 A 首次激活并永久绑定
        fp_a = "a" * 64
        fp_b = "b" * 64
        act_a = client.post(
            "/api/client/license/activate",
            json={
                "license_key": key1,
                "device_fingerprint": fp_a,
                "device_name": "Device-A",
                "device_os": "macos-aarch64",
            },
        )
        assert act_a.status_code == 200, act_a.text
        token_a = act_a.json()["access_token"]

        # 3. 设备 A 重复激活/校验幂等成功
        assert (
            client.post(
                "/api/client/license/verify",
                json={"license_key": key1, "device_fingerprint": fp_a},
            ).status_code
            == 200
        )

        # 4. 设备 B 尝试激活或校验同一个密钥 -> 严格拒绝 403
        act_b = client.post(
            "/api/client/license/activate",
            json={
                "license_key": key1,
                "device_fingerprint": fp_b,
                "device_name": "Device-B",
                "device_os": "windows-x86_64",
            },
        )
        assert act_b.status_code == 403
        assert "永久绑定" in act_b.json()["detail"]

        # 5. 数据库触发器底层校验：即便绕过 API 直接 UPDATE 清除或改写指纹也必须失败！
        with mgr.session_factory() as db:
            lic = db.get(LicenseKey, lic1_id)
            assert lic is not None and lic.bound_device_fingerprint == fp_a
            with pytest.raises(DBAPIError):
                lic.bound_device_fingerprint = None
                db.commit()
            db.rollback()

            lic = db.get(LicenseKey, lic1_id)
            with pytest.raises(DBAPIError):
                lic.bound_device_fingerprint = fp_b
                db.commit()
            db.rollback()

            lic = db.get(LicenseKey, lic1_id)
            with pytest.raises(DBAPIError):
                lic.status = "unused"
                db.commit()
            db.rollback()

        # 6. 停用后设备 A 立即失效（403）；恢复后恢复正常且设备指纹不变
        headers_a = {"Authorization": f"Bearer {token_a}", "X-Device-Fingerprint": fp_a}
        assert client.get("/api/client/shows/stats", headers=headers_a).status_code == 200

        client.post(f"/api/admin/licenses/{lic1_id}/status", headers=admin_headers, json={"enabled": False})
        assert client.get("/api/client/shows/stats", headers=headers_a).status_code == 403

        client.post(f"/api/admin/licenses/{lic1_id}/status", headers=admin_headers, json={"enabled": True})
        assert client.get("/api/client/shows/stats", headers=headers_a).status_code == 200

        # 7. 到期时间早于当前 -> 立即拒绝 403
        past = (utc_now() - timedelta(hours=1)).isoformat()
        client.put(f"/api/admin/licenses/{lic1_id}", headers=admin_headers, json={"expiresAt": past})
        assert client.get("/api/client/shows/stats", headers=headers_a).status_code == 403
        # 续期后恢复
        future = (utc_now() + timedelta(days=30)).isoformat()
        client.put(f"/api/admin/licenses/{lic1_id}", headers=admin_headers, json={"expiresAt": future})
        assert client.get("/api/client/shows/stats", headers=headers_a).status_code == 200

        # 8. 永久吊销后不可恢复且设备立即锁定
        assert client.post(f"/api/admin/licenses/{lic1_id}/revoke", headers=admin_headers, json={"reason": "换机"}).status_code == 200
        assert client.get("/api/client/shows/stats", headers=headers_a).status_code == 403
        assert (
            client.post(
                f"/api/admin/licenses/{lic1_id}/status",
                headers=admin_headers,
                json={"enabled": True},
            ).status_code
            == 400
        )

        # 9. 事件日志包含 reject_other_device / revoke
        events = client.get(f"/api/admin/licenses/{lic1_id}/events", headers=admin_headers).json()["data"]
        event_types = {e["eventType"] for e in events}
        assert {"activate", "reject_other_device", "disable", "enable", "revoke"} <= event_types


def test_desktop_cloud_roundtrip_gate_antidowngrade_and_cities(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """完整桌面端(app) ↔ 中央服务(server)联动：门禁阻断 -> 激活解锁 -> 云端写入防劣化 -> 查询编辑清除 -> 城市同步。"""
    monkeypatch.setenv("DAXI_DATA_DIR", str(tmp_path / "desktop_data"))
    monkeypatch.setenv("DAXI_SERVER_URL", "http://central.test")
    monkeypatch.setenv("DAXI_REQUIRE_LICENSE", "true")
    monkeypatch.setenv("DAXI_DEVICE_FINGERPRINT", "c" * 64)
    monkeypatch.setenv("DAXI_DEVICE_NAME", "Desktop-Test-Mac")
    paths.data_dir.cache_clear()

    db_url = f"sqlite:///{tmp_path / 'cloud.sqlite3'}"
    mgr = DatabaseManager(db_url)
    set_db_manager(mgr)
    server_app = create_app()

    # 使用 ASGI TestClient 直接在进程内充当桌面端访问的中央服务 HTTP 客户端
    with TestClient(server_app, base_url="http://central.test") as srv_client:
        admin_headers = _admin_login(srv_client)
        issued = srv_client.post(
            "/api/admin/licenses/batch",
            headers=admin_headers,
            json={"count": 1, "label": "e2e-desktop"},
        ).json()["data"]["items"][0]
        raw_key = issued["plaintextKey"]

        # 将桌面端 LicenseClient 绑定到内存中的中央服务端
        lic_client = LicenseClient(http_client=srv_client)
        set_license_client(lic_client)
        try:
            with TestClient(desktop_app) as desk:
                # 1. 未激活前：/api/health 和 /api/license/status 放行；业务接口全部 403 LICENSE_REQUIRED
                assert desk.get("/api/health").status_code == 200
                st = desk.get("/api/license/status").json()
                assert st["required"] is True and st["unlocked"] is False

                blocked_shows = desk.get("/api/shows")
                assert blocked_shows.status_code == 403
                assert blocked_shows.json()["code"] == "LICENSE_REQUIRED"
                assert desk.get("/api/meta").status_code == 403

                # 2. 通过桌面端接口在线激活密钥
                act = desk.post(
                    "/api/license/activate",
                    json={"server_url": "http://central.test", "license_key": raw_key},
                )
                assert act.status_code == 200, act.text
                assert act.json()["unlocked"] is True

                # 3. 激活后桌面端立即读写云端演出库（含按场次拆分与防劣化保护）
                store = RemoteStorage()
                raw_complete, show_complete = _build_complete_show(
                    "proj-100",
                    "《云端话剧》",
                    [("s1", "2026-12-20T19:30:00", 180.0), ("s2", "2026-12-21T19:30:00", 280.0)],
                )
                store.save_checkpoint([raw_complete], [show_complete])

                # 模拟第二次不完整重采（仅剩 1 场且 detail_complete=False）-> 绝不能删除原有 2 场！
                raw_incomplete = raw_complete.model_copy(deep=True)
                raw_incomplete.sessions_raw = [raw_complete.sessions_raw[0]]
                raw_incomplete.raw_payload["detail_complete"] = False
                raw_incomplete.raw_payload["ticket_sessions_failed"] = 1
                show_incomplete = show_complete.model_copy(deep=True)
                show_incomplete.sessions = [show_complete.sessions[0]]
                show_incomplete.extras["detail_complete"] = False
                show_incomplete.extras["ticket_sessions_failed"] = 1
                store.save_checkpoint([raw_incomplete], [show_incomplete])

                listed = desk.get("/api/shows").json()
                assert listed["total"] == 2
                assert {item["start_time"] for item in listed["items"]} == {
                    "2026-12-20T19:30:00",
                    "2026-12-21T19:30:00",
                }
                first_id = listed["items"][0]["id"]

                # 4. 桌面端编辑演出 & 导出 CSV 均走云端数据
                upd = desk.post(
                    f"/api/shows/{first_id}/update",
                    json={"title": "《云端话剧-修订》"},
                )
                assert upd.status_code == 200
                assert upd.json()["title"] == "《云端话剧-修订》"

                csv_resp = desk.get("/api/export?fmt=csv")
                assert csv_resp.status_code == 200
                assert "《云端话剧-修订》" in csv_resp.content.decode("utf-8-sig")

                # 5. 后台新增云端城市 -> 桌面端 /api/meta 实时获取
                add_city = srv_client.post(
                    "/api/admin/cities",
                    headers=admin_headers,
                    json={
                        "platformCode": "damai",
                        "name": "云端测试市",
                        "pinyin": "yunduanceshishi",
                        "isHot": True,
                        "enabled": True,
                    },
                )
                assert add_city.status_code == 200
                meta_resp = desk.get("/api/meta?platform=damai")
                assert meta_resp.status_code == 200
                assert meta_resp.json()["damai"]["name"] == "大麦"
                assert meta_resp.json()["damai"]["sort_order"] == 0
                city_names = [c["name"] for c in meta_resp.json()["damai"]["cities"]]
                assert "云端测试市" in city_names

                # 6. 清除预览与清除操作联动云端库
                prev = desk.post(
                    "/api/data/clear/preview",
                    json={"scope": "filtered", "keyword": "云端话剧"},
                )
                assert prev.status_code == 200
                assert prev.json()["channel_rows"] == 2
                assert prev.json()["raw_items"] == 1

                clr = desk.post(
                    "/api/data/clear",
                    json={"scope": "filtered", "keyword": "云端话剧"},
                )
                assert clr.status_code == 200
                assert clr.json()["deleted"]["shows"] == 2
                assert desk.get("/api/shows").json()["total"] == 0

                # 7. 后台吊销密钥后，桌面端下一次请求立即被锁回 403 LICENSE_REQUIRED
                srv_client.post(
                    f"/api/admin/licenses/{issued['id']}/revoke",
                    headers=admin_headers,
                    json={"reason": "test revoke"},
                )
                locked_again = desk.get("/api/shows")
                assert locked_again.status_code == 403
                assert locked_again.json()["code"] == "LICENSE_REQUIRED"
        finally:
            set_license_client(None)
            monkeypatch.undo()
            paths.data_dir.cache_clear()


def test_real_postgresql_trigger_and_cloud_workflow():
    """若本机 PostgreSQL 可连接，验证真实 PostgreSQL 的建表、种子、不可解绑触发器与云端写入。"""
    pg_url = "postgresql+psycopg://postgres@localhost:5432/daxi_test"
    try:
        mgr = DatabaseManager(pg_url)
        with mgr.engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception:
        pytest.skip("local PostgreSQL daxi_test not reachable")

    set_db_manager(mgr)
    mgr.init_and_seed()
    with mgr.session_factory() as db:
        raw_key = generate_license_key()
        lic = LicenseKey(
            key_hash=hash_license_key(raw_key),
            key_mask=mask_license_key(raw_key),
            status="unused",
            label="pg-trigger-pytest",
        )
        db.add(lic)
        db.commit()
        lic_id = lic.id

        try:
            lic.bound_device_fingerprint = "pg-fp-11111111"
            lic.status = "bound"
            db.commit()

            with pytest.raises(DBAPIError):
                lic.bound_device_fingerprint = None
                db.commit()
            db.rollback()

            lic = db.get(LicenseKey, lic_id)
            with pytest.raises(DBAPIError):
                lic.bound_device_fingerprint = "pg-fp-22222222"
                db.commit()
            db.rollback()
        finally:
            lic = db.get(LicenseKey, lic_id)
            if lic is not None:
                db.delete(lic)
                db.commit()


def test_local_sqlite_migration_desktop_admin_and_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """验证三种历史数据迁移路径：桌面端一键上传、后台上传 .sqlite3 导入、服务端 CLI 批量导入。"""
    import sqlite3

    from app.models import CrawlJob, CrawlResult
    from app.repositories.storage.sqlite_store import SqliteStorage
    from server import migrate_sqlite as server_migrate_cli

    desktop_data_dir = tmp_path / "desktop_legacy"
    desktop_data_dir.mkdir(parents=True, exist_ok=True)
    local_db = desktop_data_dir / "daxi.sqlite3"

    # 构造客户 A 的历史本地库（含 2 场完整演出 + 1 条 raw_item + 1 条 crawl_run，带明确历史时间戳）
    local_store = SqliteStorage(desktop_data_dir, db_path=local_db)
    raw_a, show_a = _build_complete_show(
        "mig-100",
        "《本地历史话剧》",
        [("s1", "2026-12-22T19:30:00", 120.0), ("s2", "2026-12-23T19:30:00", 220.0)],
    )
    local_store.save_checkpoint([raw_a], [show_a])
    local_store.save_result(
        CrawlResult(
            job=CrawlJob(sources=[SourcePlatform.DAEYES], cities=["北京"]),
            started_at=utc_now(),
            raw_count=1,
            show_count=2,
        )
    )
    # 模拟真实旧库：首采时间为 2025-11-01，最近确认时间为 2025-11-05
    with sqlite3.connect(local_db) as conn:
        conn.execute(
            "UPDATE shows SET crawled_at = ?, last_confirmed_at = ?",
            ("2025-11-01T08:00:00", "2025-11-05T10:00:00"),
        )
        conn.commit()

    # 构造客户 B 的历史本地库（包含同一项目的不完整快照但首采更早，以及一个全新项目）
    customer_b_dir = tmp_path / "customer_b"
    customer_b_dir.mkdir(parents=True, exist_ok=True)
    customer_b_db = customer_b_dir / "customer_b.sqlite3"
    store_b = SqliteStorage(customer_b_dir, db_path=customer_b_db)
    raw_b_inc = raw_a.model_copy(deep=True)
    raw_b_inc.sessions_raw = [raw_a.sessions_raw[0]]
    raw_b_inc.raw_payload["detail_complete"] = False
    raw_b_inc.raw_payload["ticket_sessions_failed"] = 1
    show_b_inc = show_a.model_copy(deep=True)
    show_b_inc.sessions = [show_a.sessions[0]]
    show_b_inc.extras["detail_complete"] = False
    show_b_inc.extras["ticket_sessions_failed"] = 1

    raw_b_new, show_b_new = _build_complete_show(
        "mig-200",
        "《客户B独有音乐会》",
        [("m1", "2026-12-25T20:00:00", 380.0)],
    )
    store_b.save_checkpoint([raw_b_inc, raw_b_new], [show_b_inc, show_b_new])
    with sqlite3.connect(customer_b_db) as conn:
        conn.execute(
            "UPDATE shows SET crawled_at = ?, last_confirmed_at = ? WHERE source_id = 'mig-100'",
            ("2025-10-15T06:00:00", "2025-10-16T06:00:00"),
        )
        conn.commit()

    monkeypatch.setenv("DAXI_DATA_DIR", str(desktop_data_dir))
    monkeypatch.setenv("DAXI_SERVER_URL", "http://central.test")
    monkeypatch.setenv("DAXI_REQUIRE_LICENSE", "true")
    monkeypatch.setenv("DAXI_DEVICE_FINGERPRINT", "d" * 64)
    monkeypatch.setenv("DAXI_DEVICE_NAME", "Legacy-Desktop")
    paths.data_dir.cache_clear()

    cloud_db_url = f"sqlite:///{tmp_path / 'cloud_mig.sqlite3'}"
    mgr = DatabaseManager(cloud_db_url)
    set_db_manager(mgr)
    server_app = create_app()

    with TestClient(server_app, base_url="http://central.test") as srv_client:
        admin_headers = _admin_login(srv_client)
        issued = srv_client.post(
            "/api/admin/licenses/batch",
            headers=admin_headers,
            json={"count": 1, "label": "mig-client"},
        ).json()["data"]["items"][0]

        lic_client = LicenseClient(http_client=srv_client)
        set_license_client(lic_client)
        try:
            with TestClient(desktop_app) as desk:
                # 1. 未解锁时连本地迁移信息也不可读取，桌面端功能统一锁定
                blocked_info = desk.get("/api/license/local-data")
                assert blocked_info.status_code == 403
                assert blocked_info.json()["code"] == "LICENSE_REQUIRED"

                # 解锁后执行桌面端一键上传
                act = desk.post(
                    "/api/license/activate",
                    json={"server_url": "http://central.test", "license_key": issued["plaintextKey"]},
                )
                assert act.status_code == 200

                info = desk.get("/api/license/local-data").json()
                assert info["exists"] is True
                assert info["shows"] == 2
                assert info["raw_items"] == 1
                assert info["crawl_runs"] == 1
                assert info["already_migrated"] is False

                mig1 = desk.post("/api/license/migrate-local")
                assert mig1.status_code == 200, mig1.text
                s1 = mig1.json()["summary"]
                assert s1["shows_inserted"] == 2
                assert s1["raw_written"] == 1
                assert s1["runs_inserted"] == 1

                # 验证首采与确认时间完整保留，且原本地 SQLite 文件完好未删
                assert local_db.exists()
                cloud_shows = desk.get("/api/shows").json()["items"]
                assert len(cloud_shows) == 2
                assert all(item["crawled_at"] == "2025-11-01T08:00:00" for item in cloud_shows)
                assert all(item["last_confirmed_at"] == "2025-11-05T10:00:00" for item in cloud_shows)

                # 重复点击上传完全幂等（不重复入库，runs 自动去重）
                info_after = desk.get("/api/license/local-data").json()
                assert info_after["already_migrated"] is True
                mig2 = desk.post("/api/license/migrate-local")
                assert mig2.status_code == 200
                s2 = mig2.json()["summary"]
                assert s2["shows_inserted"] == 0
                assert s2["shows_unchanged"] == 2
                assert s2["runs_inserted"] == 0
                assert s2["runs_skipped"] == 1

            # 2. 后台上传客户 B 的 .sqlite3 文件：防劣化保护已有 2 场并合并更早首采时间，同时新增客户 B 独有项目
            with customer_b_db.open("rb") as fh:
                upload_resp = srv_client.post(
                    "/api/admin/shows/import-sqlite",
                    headers=admin_headers,
                    files={"file": ("customer_b.sqlite3", fh, "application/octet-stream")},
                )
            assert upload_resp.status_code == 200, upload_resp.text
            sb = upload_resp.json()["data"]["summary"]
            assert sb["shows_protected"] >= 1
            assert sb["shows_inserted"] == 1

            # 确认云端现在共 3 场演出，且 mig-100 完整保留 2 场并吸纳了更早的首采时间 2025-10-15
            all_admin_shows = srv_client.get(
                "/api/admin/shows", headers=admin_headers, params={"dedupe": False}
            ).json()["data"]["items"]
            assert len(all_admin_shows) == 3
            mig100_rows = [r for r in all_admin_shows if r["source_id"] == "mig-100"]
            assert len(mig100_rows) == 2
            assert any(r["crawled_at"] == "2025-10-15T06:00:00" for r in mig100_rows)

            # 伪造非 SQLite 文件上传应返回 400
            bad_resp = srv_client.post(
                "/api/admin/shows/import-sqlite",
                headers=admin_headers,
                files={"file": ("fake.sqlite3", b"not-a-sqlite-db", "application/octet-stream")},
            )
            assert bad_resp.status_code == 400

            # 3. 服务端 CLI 批量导入（dry-run 与真实幂等导入）
            assert (
                server_migrate_cli.main(
                    ["--sqlite", str(local_db), "--dry-run"]
                )
                == 0
            )
            assert (
                server_migrate_cli.main(
                    ["--sqlite", str(local_db), "--database-url", cloud_db_url]
                )
                == 0
            )
        finally:
            set_license_client(None)
            monkeypatch.undo()
            paths.data_dir.cache_clear()


@pytest.fixture
def migration_db(tmp_path):
    from server.db import init_database

    mgr = DatabaseManager(f"sqlite:///{tmp_path / 'migration.sqlite3'}")
    init_database(mgr.engine)
    with mgr.session_factory() as db:
        yield db
    mgr.engine.dispose()


def test_migration_old_prices_cannot_replace_newer_cloud_data(migration_db):
    from server.models import CloudRawItem, CloudShow
    from server.services.migration_service import ingest_migration_batch

    db = migration_db
    for stamp, price in [("2026-10-20T00:00:00", 380), ("2026-06-01T00:00:00", 180)]:
        raw, show = _build_complete_show(
            "age", "同一场", [("one", "2026-12-22T20:00:00", price)]
        )
        raw.crawled_at = show.crawled_at = datetime.fromisoformat(stamp)
        ingest_migration_batch(
            db,
            show_records=[{"payload": show.model_dump(mode="json"), "last_confirmed_at": stamp}],
            raw_records=[{"payload": raw.model_dump(mode="json"), "crawled_at": stamp}],
        )
    db.expire_all()
    row = db.query(CloudShow).one()
    assert row.min_price == 380
    assert row.crawled_at == "2026-06-01T00:00:00"
    assert row.last_confirmed_at == "2026-10-20T00:00:00"
    assert db.query(CloudRawItem).one().payload["sessions_raw"][0]["ticket_tiers"][0]["price"] == 380


def test_migration_incomplete_project_can_contribute_a_different_session(migration_db):
    from server.models import CloudShow
    from server.services.migration_service import ingest_migration_batch

    db = migration_db
    for sid, day in [("A", 22), ("B", 23), ("B", 23)]:
        _, show = _build_complete_show(
            "series", "另一个客户的场次", [(sid, f"2026-12-{day}T20:00:00", 180)]
        )
        if sid == "B":
            show.extras.update(detail_complete=False, ticket_sessions_failed=1)
        ingest_migration_batch(db, show_records=[show.model_dump(mode="json")])
    assert sorted(r.start_time for r in db.query(CloudShow)) == [
        "2026-12-22T20:00:00", "2026-12-23T20:00:00"
    ]


def test_migration_cloud_manual_price_survives_newer_history(migration_db):
    from server.models import CloudShow
    from server.services import show_service
    from server.services.migration_service import ingest_migration_batch

    db = migration_db
    _, show = _build_complete_show(
        "edited", "人工修订", [("one", "2026-12-22T20:00:00", 180)]
    )
    show.crawled_at = datetime(2026, 4, 1)
    record = {"payload": show.model_dump(mode="json"), "last_confirmed_at": "2026-04-01"}
    ingest_migration_batch(db, show_records=[record])
    key = db.query(CloudShow).one().id
    show_service.update_show(db, key, {"price": {"min_price": 320, "max_price": 320}})
    record["last_confirmed_at"] = "2026-11-01"
    ingest_migration_batch(db, show_records=[record])
    db.expire_all()
    assert db.get(CloudShow, key).min_price == 320


def test_migration_counts_unreadable_rows_in_all_tables(tmp_path, migration_db):
    import sqlite3

    from app.repositories.storage.sqlite_store import SqliteStorage
    from server.services.migration_service import import_sqlite_file

    source = tmp_path / "bad.sqlite3"
    store = SqliteStorage(tmp_path, db_path=source)
    raw, show = _build_complete_show(
        "bad", "部分损坏", [("a", "2026-12-22T20:00:00", 180),
                         ("b", "2026-12-23T20:00:00", 280),
                         ("c", "2026-12-24T20:00:00", 380)]
    )
    store.save_checkpoint([raw], [show])
    with sqlite3.connect(source) as con:
        con.execute("UPDATE shows SET payload='invalid' WHERE id=(SELECT min(id) FROM shows)")
        con.execute("UPDATE shows SET payload='{}' WHERE id=(SELECT max(id) FROM shows)")
        con.execute("UPDATE raw_items SET payload='[]'")
        con.execute("INSERT INTO crawl_runs(payload) VALUES ('not-json')")
    result = import_sqlite_file(migration_db, source)
    summary = result["summary"]
    assert summary["shows_inserted"] == 1
    assert summary["shows_invalid"] == 2
    assert summary["raw_invalid"] == 1
    assert summary["runs_invalid"] == 1
    from server.models import MigrationBatch
    failures = [
        error for batch in migration_db.query(MigrationBatch) for error in batch.failures
    ]
    assert sorted(item["table"] for item in failures) == ["crawl_runs", "raw_items", "shows", "shows"]
    assert all(item["row"] and item["reason"] and "payload" not in item for item in failures)


def test_migration_shares_manual_price_but_not_private_capture_fields(tmp_path, migration_db):
    import json
    import sqlite3

    from app.repositories.show_repo import ShowRepository
    from app.repositories.storage.sqlite_store import SqliteStorage
    from app.services.migration_records import iter_sqlite_migration_batches
    from server.models import CloudShow
    from server.services.migration_service import import_sqlite_file

    source = tmp_path / "manual.sqlite3"
    store = SqliteStorage(tmp_path, db_path=source)
    raw, show = _build_complete_show(
        "manual", "带原票档的人工改价", [("one", "2026-12-22T20:00:00", 180)]
    )
    raw.raw_payload["headers"] = {"Cookie": "private-data"}
    raw.raw_payload["record"] = {"token": "private-data"}
    raw.url = "https://example.test/show?id=123&token=private-data"
    show.extras["private_note"] = "private-data"
    show.extras["performers"] = ["甲演员", "乙演员"]
    show.extras["pictures"] = ["https://example.test/poster.jpg?token=private-data"]
    store.save_checkpoint([raw], [show])
    with sqlite3.connect(source) as con:
        key = con.execute("SELECT id FROM shows").fetchone()[0]
        con.execute("""INSERT INTO crawl_runs(payload)
            VALUES ('{"raw_count": 1, "output_path": "private-data", "errors": ["private-data"]}')""")
    ShowRepository(source).update_show(
        key, {"price": {"min_price": 320, "max_price": 320, "raw": "客户手工报价"}}
    )
    batches = list(iter_sqlite_migration_batches(source))
    outgoing = json.dumps(batches, ensure_ascii=False)
    assert "客户手工报价" in outgoing
    assert "private-data" not in outgoing
    assert "id=123" in outgoing
    result = import_sqlite_file(migration_db, source)
    assert result["summary"]["manual_prices"] == 1
    uploaded = migration_db.query(CloudShow).one()
    assert uploaded.min_price == 320
    assert uploaded.payload["extras"].get("price_edited")
    assert uploaded.payload["extras"]["performers"] == ["甲演员", "乙演员"]
    assert uploaded.payload["extras"]["pictures"] == ["https://example.test/poster.jpg"]
    assert uploaded.payload["sessions"][0]["ticket_tiers"][0]["price"] == 180
    from app.services.export import _price
    assert _price(uploaded.payload) == "320"
    from server.services import show_service
    show_service.ingest_shows(migration_db, [show])
    migration_db.expire_all()
    assert migration_db.query(CloudShow).one().min_price == 320
    with sqlite3.connect(source) as con:
        assert con.execute("SELECT min_price FROM shows").fetchone()[0] == 320


def test_migration_crawl_history_deduplicates_per_license(migration_db):
    from server.models import CloudCrawlRun
    from server.services.migration_service import ingest_migration_batch

    for owner in (100, 200, 100):
        ingest_migration_batch(
            migration_db, license_id=owner,
            crawl_runs=[{"payload": {"raw_count": 3}, "created_at": "2026-11-01T10:00:00"}],
        )
    assert sorted(row.license_id for row in migration_db.query(CloudCrawlRun)) == [100, 200]


def test_migration_does_not_delete_more_recent_or_manually_edited_cloud_fallback(migration_db):
    from server.models import CloudShow
    from server.services import show_service
    from server.services.migration_service import ingest_migration_batch

    db = migration_db
    for project, edited in (("new", False), ("manual", True), ("replace", False)):
        _, full = _build_complete_show(
            project, "列表兜底", [("one", "2026-12-22T20:00:00", 180)]
        )
        fallback = full.model_copy(deep=True)
        fallback.sessions = []
        fallback.extras = {"detail_complete": False}
        fallback.crawled_at = datetime(2026, 11 if project == "new" else 2, 1)
        full.crawled_at = datetime(2026, 10, 1)
        ingest_migration_batch(db, show_records=[fallback.model_dump(mode="json")])
        if edited:
            show_service.update_show(db, fallback.id, {"price": {"min_price": 320}})
        ingest_migration_batch(db, show_records=[full.model_dump(mode="json")])
        assert (db.get(CloudShow, fallback.id) is None) == (project == "replace")
        assert db.query(CloudShow).filter_by(source_id=project).count() == (
            1 if project == "replace" else 2
        )


def test_migration_duplicate_raw_prefers_newer_and_accounts_for_both_rows(migration_db):
    from server.models import CloudRawItem
    from server.services.migration_service import ingest_migration_batch

    data = [{"source": "damai", "source_id": "sample", "title": title, "crawled_at": stamp}
            for title, stamp in [("new", "2026-11-25T16:01:00Z"), ("old", "2026-11-26T00:00:00+08:00")]]
    summary = ingest_migration_batch(migration_db, raw_records=data)
    assert migration_db.query(CloudRawItem).one().title == "new"
    assert summary["raw_written"] == 1
    assert summary["raw_protected"] == 1


def test_migration_job_idempotency_owner_conflict_and_guarded_rollback(migration_db):
    from fastapi import HTTPException
    from server.models import CloudCrawlRun, CloudRawItem, CloudShow, MigrationBatch
    from server.services import migration_jobs as jobs, show_service

    db = migration_db
    raw, show = _build_complete_show("task", "共享人工修订", [("S1", "2027-01-01T20:00:00", 180)])
    show.extras["price_edited"] = True
    show.price.min_price = show.price.max_price = 320
    batch = {
        "shows": [{"payload": show.model_dump(mode="json")}],
        "raw_items": [{"payload": raw.model_dump(mode="json")}],
        "crawl_runs": [{"payload": {"raw_count": 1}, "created_at": "2026-12-30"}],
    }
    counts = dict.fromkeys(batch, 1)

    def send(key, owner=1):
        return jobs.apply_batch(db, key, 1, counts, batch, license_id=owner, origin="desktop")

    result = send("first")
    assert send("first") == result
    assert db.query(CloudCrawlRun).count() == 1
    with pytest.raises(HTTPException) as denied:
        send("first", 2)
    assert denied.value.status_code == 404
    batch["shows"][0]["payload"]["price"].update(min_price=420, max_price=420)
    with pytest.raises(HTTPException) as mismatch:
        send("first")
    assert mismatch.value.status_code == 409
    assert send("second", 2)["conflicts"] == 1
    current = db.query(CloudShow).one()
    assert current.min_price == 320
    assert db.get(MigrationBatch, ("second", 1)).issues[0]["id"] == current.id
    jobs.resolve_issue(db, "second", 1, 0, "accept")
    db.commit()
    assert current.min_price == 420
    assert db.query(CloudCrawlRun).count() == 2
    assert jobs.rollback_batch(db, "second", 1)["skipped"] == 0
    db.commit()
    db.expire_all()
    assert db.query(CloudShow).one().min_price == 320
    assert db.query(CloudCrawlRun).one().license_id == 1
    show_service.update_show(db, current.id, {"title": "其他客户后续修订"})
    assert jobs.rollback_batch(db, "first", 1)["skipped"] == 1
    db.commit()
    assert db.query(CloudShow).one().title == "其他客户后续修订"
    assert db.query(CloudCrawlRun).count() == db.query(CloudRawItem).count() == 0


def test_migration_rollback_preserves_another_customers_identical_show(migration_db):
    from server.models import CloudShow
    from server.services import migration_jobs

    db = migration_db
    _, show = _build_complete_show(
        "repeat", "多客户共用", [("A", "2026-12-22T19:00:00", 320)]
    )
    rows = {"shows": [show.model_dump(mode="json")], "raw_items": [], "crawl_runs": []}
    counts = {key: len(value) for key, value in rows.items()}
    for customer in (1, 2):
        migration_jobs.apply_batch(
            db, str(customer), 1, counts, rows, license_id=customer, origin="desktop"
        )
    assert migration_jobs.rollback_batch(db, "1", 1)["skipped"] == 1
    db.commit()
    assert db.query(CloudShow).count() == 1


def test_migration_api_ownership_replay_review_and_rollback(tmp_path):
    from uuid import uuid4

    manager, client = _make_server_client(f"sqlite:///{tmp_path / 'api.sqlite3'}")
    with client:
        admin = _admin_login(client)
        assert client.get("/api/admin/migrations").status_code == 401
        issued = client.post("/api/admin/licenses/batch", headers=admin, json={"count": 2}).json()
        clients = []
        for i, license_info in enumerate(issued["data"]["items"]):
            fp = str(i + 2) * 64
            auth = client.post("/api/client/license/activate", json={
                "license_key": license_info["plaintextKey"], "device_fingerprint": fp,
                "device_name": "migration-test", "device_os": "macos", "app_version": "test",
            })
            assert auth.status_code == 200, auth.text
            clients.append({"Authorization": "Bearer " + auth.json()["access_token"],
                            "X-Device-Fingerprint": fp})

        path = "/api/client/migrations/" + uuid4().hex
        _, show = _build_complete_show(
            "client", "旧库迁移演出", [("s1", "2026-12-22T19:00:00", 180)]
        )
        body = {"counts": {"shows": 1, "raw_items": 0, "crawl_runs": 1},
                "shows": [show.model_dump(mode="json")]}
        assert client.post(path + "/batches/2", headers=clients[0], json=body).status_code == 409
        first = client.post(path + "/batches/1", headers=clients[0], json=body)
        assert first.status_code == 200, first.text
        assert client.post(path + "/batches/1", headers=clients[0], json=body).json() == first.json()
        assert client.get(path, headers=clients[0]).json()["status"] == "uploading"
        assert client.get(path, headers=clients[1]).status_code == 404
        assert client.post(path + "/batches/1", headers=clients[1], json=body).status_code == 404
        second = {"counts": body["counts"], "crawl_runs": [{"payload": {"show_count": 1}}]}
        assert client.post(path + "/batches/2", headers=clients[0], json=second).status_code == 200
        assert client.get(path, headers=clients[0]).json()["status"] == "completed"
        assert client.get("/api/admin/migrations", headers=clients[0]).status_code == 401
        result = client.get("/api/admin/migrations", headers=admin).json()["data"]
        assert result["total"] == 1
        job = result["items"][0]
        assert job["license_id"] == issued["data"]["items"][0]["id"]
        assert job["batches"] == 2
        admin_path = "/api/admin/migrations/" + job["id"]
        assert client.get(admin_path, headers=admin).json()["data"]["total"] == 2
        rollback = admin_path + "/batches/1/rollback"
        assert client.post(rollback, headers=admin, json={"confirm": False}).status_code == 422
        assert client.post(rollback, headers=admin, json={"confirm": True}).json()["data"]["restored"] == 1
        assert client.get(path, headers=clients[0]).json()["status"] == "partial_rollback"
        assert client.post(path + "/batches/1", headers=clients[0], json=body).status_code == 409
    manager.engine.dispose()


def test_legacy_menu_seed_upgrade_and_custom_preservation(tmp_path: Path):
    """已有数据库重启初始化时，将旧默认菜单名称/顺序平滑升级为 4 字规范顺序并补齐采集记录，同时保留人工自定义菜单。"""
    from sqlalchemy import select

    from server.models import AdminMenu
    from server.seed import seed_rbac

    mgr, client = _make_server_client(f"sqlite:///{tmp_path / 'legacy_menus.sqlite3'}")
    with client:
        with mgr.session_factory() as db:
            by_name = {m.name: m for m in db.execute(select(AdminMenu)).scalars().all()}
            db.delete(by_name["TicketCrawlRuns"])
            db.flush()
            by_name["TicketShows"].title = "演出管理"
            by_name["SystemUser"].title = "管理员"
            by_name["TicketPlatforms"].sort_order = 2
            by_name["TicketCities"].sort_order = 3
            by_name["ReleaseCenter"].sort_order = 3
            by_name["LicenseCenter"].sort_order = 4
            by_name["System"].sort_order = 4
            by_name["SystemUser"].sort_order = 1
            by_name["SystemRole"].sort_order = 2
            by_name["SystemMenu"].sort_order = 3
            by_name["SystemAudit"].sort_order = 4
            by_name["SystemCaptcha"].sort_order = 5
            by_name["TicketCities"].title = "自定城市"
            by_name["TicketCities"].sort_order = 99
            db.commit()

            seed_rbac(db)
            db.commit()

        headers = _admin_login(client)
        tree = client.get("/api/admin/menu/all", headers=headers).json()["data"]
        assert [m["name"] for m in tree] == [
            "Dashboard",
            "TicketData",
            "LicenseCenter",
            "ReleaseCenter",
            "System",
        ]
        ticket_children = [c["meta"]["title"] for c in tree[1]["children"]]
        assert ticket_children == ["演出数据", "采集记录", "平台管理", "自定城市"]
        system_children = [c["meta"]["title"] for c in tree[4]["children"]]
        assert system_children == ["系统配置", "账号管理", "角色权限", "菜单管理", "操作日志"]
    mgr.engine.dispose()


def test_admin_shows_enriches_perf_state_holiday_and_channel_total(tmp_path: Path):
    """后台 /api/admin/shows 列表、详情与编辑接口均注入演出状态、节假日及渠道总数。"""
    from server.models import CloudShow

    mgr, client = _make_server_client(f"sqlite:///{tmp_path / 'shows_enrich.sqlite3'}")
    with client:
        with mgr.session_factory() as db:
            for src, sid, price in [("tongminghu", "p1", 180.0), ("damai", "p2", 220.0)]:
                db.add(
                    CloudShow(
                        id=f"{src}:{sid}:s1",
                        source=src,
                        source_id=sid,
                        title="【北京】话剧《钦差大臣》",
                        city="北京",
                        venue_name="通明湖中演大剧院",
                        category="话剧歌剧",
                        status="onsale",
                        min_price=price,
                        max_price=price,
                        start_time="2026-10-01T19:30:00",
                        event_group_id="grp-same-event",
                        ticket_tier_count=1,
                        payload={
                            "id": f"{src}:{sid}:s1",
                            "source": src,
                            "source_id": sid,
                            "title": "【北京】话剧《钦差大臣》",
                            "category": "话剧歌剧",
                            "venue": {"name": "通明湖中演大剧院", "city": "北京"},
                            "price": {"min_price": price, "max_price": price},
                            "status": "onsale",
                            "start_time": "2026-10-01T19:30:00",
                            "extras": {"event_group_id": "grp-same-event"},
                        },
                        crawled_at="2026-12-30T05:00:00",
                        last_confirmed_at="2026-12-30T05:27:00",
                    )
                )
            db.commit()

        headers = _admin_login(client)
        listed = client.get("/api/admin/shows", headers=headers).json()["data"]
        assert listed["total"] == 1
        assert listed["channel_total"] == 2
        row = listed["items"][0]
        assert row["perf_state"] == "已演出"
        assert row["holiday"] == "国庆节"

        detail = client.get(f"/api/admin/shows/{row['id']}", headers=headers).json()["data"]
        assert detail["perf_state"] == "已演出"
        assert detail["holiday"] == "国庆节"

        patched = client.patch(
            f"/api/admin/shows/{row['id']}",
            headers=headers,
            json={"status": "cancelled"},
        ).json()["data"]
        assert patched["perf_state"] == "取消"
    mgr.engine.dispose()


def test_admin_crawl_runs_reporting_listing_filtering_and_detail(tmp_path: Path):
    """客户端上报采集记录后，管理后台可按授权/关联管理员、平台、状态与关键词查询并查看详情。"""
    mgr, client = _make_server_client(f"sqlite:///{tmp_path / 'crawl_runs.sqlite3'}")
    with client:
        admin_headers = _admin_login(client)
        issued = client.post(
            "/api/admin/licenses/batch",
            headers=admin_headers,
            json={"count": 1, "label": "北京运营1号机"},
        ).json()["data"]["items"][0]
        fp = "f" * 64
        act = client.post(
            "/api/client/license/activate",
            json={
                "license_key": issued["plaintextKey"],
                "device_fingerprint": fp,
                "device_name": "Mac-Studio-BJ",
                "device_os": "macos-aarch64",
            },
        )
        assert act.status_code == 200
        client_headers = {
            "Authorization": f"Bearer {act.json()['access_token']}",
            "X-Device-Fingerprint": fp,
        }

        r1 = client.post(
            "/api/client/ingest/run",
            headers=client_headers,
            json={
                "payload": {
                    "job": {
                        "sources": ["tongminghu", "damai"],
                        "cities": ["北京"],
                        "max_pages": 5,
                        "mode": "full",
                    },
                    "started_at": "2026-12-30T05:00:00",
                    "finished_at": "2026-12-30T05:02:15",
                    "raw_count": 6,
                    "show_count": 12,
                    "ledger_visible_count": 12,
                    "ledger_hidden_count": 0,
                    "duplicate_count": 4,
                    "db_rows_before": 100,
                    "db_rows_after": 108,
                    "by_source": {"tongminghu": 4, "damai": 2},
                    "errors": [],
                }
            },
        )
        assert r1.status_code == 200
        run1_id = r1.json()["id"]

        r2 = client.post(
            "/api/client/ingest/run",
            headers=client_headers,
            json={
                "payload": {
                    "job": {"sources": ["damai"], "cities": ["上海"], "mode": "resume_detail"},
                    "started_at": "2026-12-30T05:10:00",
                    "finished_at": "2026-12-30T05:10:40",
                    "raw_count": 2,
                    "show_count": 2,
                    "by_source": {"damai": 2},
                    "errors": ["damai: 触发风控冷却"],
                }
            },
        )
        assert r2.status_code == 200

        summary = client.get("/api/admin/crawl-runs/summary", headers=admin_headers).json()["data"]
        assert summary["totalRuns"] == 2
        assert summary["partialRuns"] == 1
        assert summary["failedRuns"] == 0
        assert len(summary["licenses"]) == 1

        all_runs = client.get("/api/admin/crawl-runs", headers=admin_headers).json()["data"]
        assert all_runs["total"] == 2
        assert all_runs["items"][0]["status"] == "partial"
        assert all_runs["items"][1]["id"] == run1_id
        assert all_runs["items"][1]["licenseAdmin"]["username"] == "admin"
        assert all_runs["items"][1]["deviceName"] == "Mac-Studio-BJ"
        assert all_runs["items"][1]["durationSeconds"] == 135
        assert all_runs["items"][1]["newCount"] == 8

        filtered_source = client.get(
            "/api/admin/crawl-runs",
            headers=admin_headers,
            params={"source": "tongminghu"},
        ).json()["data"]
        assert filtered_source["total"] == 1
        assert filtered_source["items"][0]["id"] == run1_id

        filtered_partial = client.get(
            "/api/admin/crawl-runs",
            headers=admin_headers,
            params={"status": "partial", "keyword": "风控"},
        ).json()["data"]
        assert filtered_partial["total"] == 1

        detail = client.get(f"/api/admin/crawl-runs/{run1_id}", headers=admin_headers).json()["data"]
        assert detail["payload"]["by_source"]["tongminghu"] == 4
        assert client.get("/api/admin/crawl-runs/999999", headers=admin_headers).status_code == 404
    mgr.engine.dispose()
