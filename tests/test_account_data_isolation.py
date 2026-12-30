"""多账号数据彻底隔离（Web 后台 + 桌面端）、密钥归属分配/转移及存量数据回填迁移测试。"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.clock import utc_now
from app.models import (
    PriceRange,
    RawShowItem,
    Show,
    ShowSession,
    ShowStatus,
    SourcePlatform,
    TicketTier,
    Venue,
)
from server.db import DatabaseManager, set_db_manager
from server.main import create_app
from server.models import (
    AdminRole,
    CloudCrawlRun,
    CloudRawItem,
    CloudShow,
    LicenseKey,
)
from server.schema_upgrade import ensure_account_isolation_schema


def _login(client: TestClient, username: str, password: str) -> dict[str, str]:
    resp = client.post(
        "/api/admin/auth/login", json={"username": username, "password": password}
    )
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['data']['accessToken']}"}


def _activate_client(
    client: TestClient, raw_key: str, fp: str, device_name: str
) -> dict[str, str]:
    resp = client.post(
        "/api/client/license/activate",
        json={
            "license_key": raw_key,
            "device_fingerprint": fp,
            "device_name": device_name,
            "device_os": "macos-aarch64",
            "app_version": "1.0.38",
        },
    )
    assert resp.status_code == 200, resp.text
    return {
        "Authorization": f"Bearer {resp.json()['access_token']}",
        "X-Device-Fingerprint": fp,
    }


def _build_show(
    source_id: str,
    title: str,
    price: float,
    *,
    source: SourcePlatform = SourcePlatform.DAEYES,
    event_group: str = "grp-shared-1",
) -> tuple[RawShowItem, Show]:
    now = utc_now()
    dt = datetime(2027, 2, 14, 19, 30)
    raw = RawShowItem(
        source=source,
        source_id=source_id,
        title=title,
        city="北京",
        venue_name="保利剧院",
        category="话剧歌剧",
        sessions_raw=[
            {
                "id": "s1",
                "name": "2027-02-14 19:30",
                "start_time": dt.isoformat(),
                "ticket_tiers": [{"name": f"{int(price)}元", "price": price, "available": True}],
            }
        ],
        raw_payload={"detail_enriched": True, "detail_complete": True},
        crawled_at=now,
    )
    show = Show(
        id=f"{source.value}:{source_id}",
        source=source,
        source_id=source_id,
        title=title,
        category="话剧歌剧",
        venue=Venue(name="保利剧院", city="北京"),
        price=PriceRange(min_price=price, max_price=price),
        status=ShowStatus.ONSALE,
        start_time=dt,
        sessions=[
            ShowSession(
                session_id="s1",
                name="2027-02-14 19:30",
                start_time=dt,
                ticket_tiers=[TicketTier(name=f"{int(price)}元", price=price, available=True)],
            )
        ],
        extras={
            "event_group_id": event_group,
            "detail_enriched": True,
            "detail_complete": True,
            "ticket_tier_count": 1,
        },
        crawled_at=now,
        normalized_at=now,
    )
    return raw, show


def test_full_per_account_isolation_web_and_desktop(tmp_path: Path):
    """验证普通账号之间在密钥、演出、采集记录、迁移、总览与桌面端完全隔离，超管看全部并可按账号筛选。"""
    mgr = DatabaseManager(f"sqlite:///{tmp_path / 'isolation.sqlite3'}")
    set_db_manager(mgr)
    client = TestClient(create_app())

    with client:
        super_headers = _login(client, "admin", "Admin@123456")

        with mgr.session_factory() as db:
            operator_role = db.execute(
                select(AdminRole).where(AdminRole.code == "operator")
            ).scalar_one()
            op_role_id = operator_role.id

        # 1. 创建两个普通账号 alice 与 bob
        alice = client.post(
            "/api/admin/system/users",
            headers=super_headers,
            json={
                "username": "alice",
                "password": "Password@123",
                "realName": "爱丽丝",
                "roleIds": [op_role_id],
            },
        ).json()["data"]
        bob = client.post(
            "/api/admin/system/users",
            headers=super_headers,
            json={
                "username": "bob",
                "password": "Password@123",
                "realName": "鲍勃",
                "roleIds": [op_role_id],
            },
        ).json()["data"]
        alice_id, bob_id = alice["id"], bob["id"]
        alice_headers = _login(client, "alice", "Password@123")
        bob_headers = _login(client, "bob", "Password@123")

        # 用户信息返回 canViewAllData 标志
        assert client.get("/api/admin/user/info", headers=super_headers).json()["data"]["canViewAllData"] is True
        assert client.get("/api/admin/user/info", headers=alice_headers).json()["data"]["canViewAllData"] is False

        # 下拉账号选项：超管看到全部 3 人，普通账号只看到自己
        assert len(client.get("/api/admin/system/users/options", headers=super_headers).json()["data"]) == 3
        alice_opts = client.get("/api/admin/system/users/options", headers=alice_headers).json()["data"]
        assert [u["id"] for u in alice_opts] == [alice_id]

        # 2. 超管分别给 alice、bob 签发密钥；alice 自己再签发 1 把，但禁止替 bob 签发
        lic_a1 = client.post(
            "/api/admin/licenses/batch",
            headers=super_headers,
            json={"count": 1, "label": "Alice-Mac", "ownerUserId": alice_id},
        ).json()["data"]["items"][0]
        assert lic_a1["ownerUserId"] == alice_id
        assert lic_a1["ownerAdmin"]["username"] == "alice"

        lic_b1 = client.post(
            "/api/admin/licenses/batch",
            headers=super_headers,
            json={"count": 1, "label": "Bob-Win", "ownerUserId": bob_id},
        ).json()["data"]["items"][0]
        assert lic_b1["ownerUserId"] == bob_id

        lic_a2_resp = client.post(
            "/api/admin/licenses/batch",
            headers=alice_headers,
            json={"count": 1, "label": "Alice-Self"},
        )
        assert lic_a2_resp.status_code == 200
        lic_a2 = lic_a2_resp.json()["data"]["items"][0]
        assert lic_a2["ownerUserId"] == alice_id

        assert (
            client.post(
                "/api/admin/licenses/batch",
                headers=alice_headers,
                json={"count": 1, "label": "Cross", "ownerUserId": bob_id},
            ).status_code
            == 403
        )

        # 密钥列表隔离 + 超管按归属筛选
        alice_lics = client.get("/api/admin/licenses", headers=alice_headers).json()["data"]
        assert {x["id"] for x in alice_lics["items"]} == {lic_a1["id"], lic_a2["id"]}
        bob_lics = client.get("/api/admin/licenses", headers=bob_headers).json()["data"]
        assert {x["id"] for x in bob_lics["items"]} == {lic_b1["id"]}
        all_lics = client.get("/api/admin/licenses", headers=super_headers).json()["data"]
        assert all_lics["total"] == 3
        super_only_bob = client.get(
            "/api/admin/licenses", headers=super_headers, params={"ownerUserId": bob_id}
        ).json()["data"]
        assert [x["id"] for x in super_only_bob["items"]] == [lic_b1["id"]]

        # 普通账号越权查看/操作他人密钥 -> 403
        assert client.get("/api/admin/licenses", headers=alice_headers, params={"ownerUserId": bob_id}).status_code == 403
        assert client.get(f"/api/admin/licenses/{lic_b1['id']}/events", headers=alice_headers).status_code == 403
        assert client.put(f"/api/admin/licenses/{lic_b1['id']}", headers=alice_headers, json={"label": "hack"}).status_code == 403
        assert client.post(f"/api/admin/licenses/{lic_b1['id']}/status", headers=alice_headers, json={"enabled": False}).status_code == 403
        assert client.post(f"/api/admin/licenses/{lic_b1['id']}/revoke", headers=alice_headers, json={"reason": "hack"}).status_code == 403
        assert client.put(f"/api/admin/licenses/{lic_a1['id']}", headers=alice_headers, json={"ownerUserId": bob_id}).status_code == 403

        # 3. 两个桌面端分别激活并采集完全相同的演出（相同 source_id 与 event_group_id，但价格/标题不同）
        desk_a = _activate_client(client, lic_a1["plaintextKey"], "a" * 64, "Alice-MBP")
        desk_b = _activate_client(client, lic_b1["plaintextKey"], "b" * 64, "Bob-PC")

        raw_a, show_a = _build_show("same-100", "《茶馆》Alice版", 180.0)
        raw_b, show_b = _build_show("same-100", "《茶馆》Bob版", 280.0)
        assert client.post(
            "/api/client/ingest/checkpoint",
            headers=desk_a,
            json={
                "raw_items": [raw_a.model_dump(mode="json")],
                "shows": [show_a.model_dump(mode="json")],
            },
        ).status_code == 200
        assert client.post(
            "/api/client/ingest/checkpoint",
            headers=desk_b,
            json={
                "raw_items": [raw_b.model_dump(mode="json")],
                "shows": [show_b.model_dump(mode="json")],
            },
        ).status_code == 200

        # 底层各自存储独立副本，互不覆盖
        with mgr.session_factory() as db:
            assert db.query(CloudShow).count() == 2
            assert db.query(CloudRawItem).count() == 2

        # 桌面端各自查询只看到自己的规范 ID 与自己的数据
        desk_a_shows = client.get("/api/client/shows", headers=desk_a).json()
        desk_b_shows = client.get("/api/client/shows", headers=desk_b).json()
        assert desk_a_shows["total"] == 1
        canonical_id = desk_a_shows["items"][0]["id"]
        assert canonical_id.startswith("daeyes:same-100:s:")
        assert not canonical_id.startswith("u")
        assert desk_a_shows["items"][0]["title"] == "《茶馆》Alice版"
        assert desk_a_shows["items"][0]["channel_offers"] == []
        assert desk_b_shows["total"] == 1
        assert desk_b_shows["items"][0]["id"] == canonical_id
        assert desk_b_shows["items"][0]["title"] == "《茶馆》Bob版"

        # 桌面端 A 修改演出标题 -> 不影响桌面端 B
        assert (
            client.patch(
                f"/api/client/shows/{canonical_id}",
                headers=desk_a,
                json={"title": "《茶馆》Alice已编辑"},
            ).status_code
            == 200
        )
        assert (
            client.get(f"/api/client/shows/{canonical_id}", headers=desk_b).json()["title"]
            == "《茶馆》Bob版"
        )

        # 4. Web 后台演出列表：alice 与 bob 各自只看自己的；超管看全部 2 条（去重不把不同账号合并！）
        admin_a_shows = client.get("/api/admin/shows", headers=alice_headers).json()["data"]
        admin_b_shows = client.get("/api/admin/shows", headers=bob_headers).json()["data"]
        admin_all_shows = client.get("/api/admin/shows", headers=super_headers).json()["data"]
        assert admin_a_shows["total"] == 1
        assert admin_a_shows["items"][0]["title"] == "《茶馆》Alice已编辑"
        assert admin_b_shows["total"] == 1
        assert admin_b_shows["items"][0]["title"] == "《茶馆》Bob版"
        assert admin_all_shows["total"] == 2
        assert len({it["record_id"] for it in admin_all_shows["items"]}) == 2
        assert all(it["channel_offers"] == [] for it in admin_all_shows["items"])

        # 超管按账号筛选 & 按 record_id 精确编辑
        super_bob_shows = client.get(
            "/api/admin/shows", headers=super_headers, params={"owner_user_id": bob_id}
        ).json()["data"]
        assert super_bob_shows["total"] == 1
        bob_record_id = super_bob_shows["items"][0]["record_id"]
        assert (
            client.patch(
                f"/api/admin/shows/{bob_record_id}",
                headers=super_headers,
                json={"title": "《茶馆》超管改Bob"},
            ).status_code
            == 200
        )
        assert client.get("/api/admin/shows", headers=alice_headers).json()["data"]["items"][0]["title"] == "《茶馆》Alice已编辑"

        # 普通账号越权查看/编辑他人演出 -> 403
        assert client.get("/api/admin/shows", headers=alice_headers, params={"owner_user_id": bob_id}).status_code == 403
        assert client.get(f"/api/admin/shows/{bob_record_id}", headers=alice_headers).status_code == 403
        assert client.patch(f"/api/admin/shows/{bob_record_id}", headers=alice_headers, json={"title": "hack"}).status_code == 403

        # 5. 采集记录隔离
        run_a = client.post(
            "/api/client/ingest/run",
            headers=desk_a,
            json={"payload": {"job": {"sources": ["daeyes"], "cities": ["北京"]}, "show_count": 1}},
        ).json()["id"]
        run_b = client.post(
            "/api/client/ingest/run",
            headers=desk_b,
            json={"payload": {"job": {"sources": ["damai"], "cities": ["上海"]}, "show_count": 3}},
        ).json()["id"]

        assert [r["id"] for r in client.get("/api/admin/crawl-runs", headers=alice_headers).json()["data"]["items"]] == [run_a]
        assert [r["id"] for r in client.get("/api/admin/crawl-runs", headers=bob_headers).json()["data"]["items"]] == [run_b]
        assert client.get(f"/api/admin/crawl-runs/{run_b}", headers=alice_headers).status_code == 403
        assert client.get("/api/admin/crawl-runs/summary", headers=alice_headers).json()["data"]["totalRuns"] == 1
        assert client.get("/api/admin/crawl-runs/summary", headers=super_headers).json()["data"]["totalRuns"] == 2
        assert len(client.get("/api/admin/crawl-runs/summary", headers=alice_headers).json()["data"]["licenses"]) == 2

        # 6. 迁移任务隔离
        job_a = uuid4().hex
        job_b = uuid4().hex
        _, mig_show = _build_show("mig-1", "历史迁移演出", 199.0)
        mig_body = {"counts": {"shows": 1, "raw_items": 0, "crawl_runs": 0}, "shows": [mig_show.model_dump(mode="json")]}
        assert client.post(f"/api/client/migrations/{job_a}/batches/1", headers=desk_a, json=mig_body).status_code == 200
        assert client.post(f"/api/client/migrations/{job_b}/batches/1", headers=desk_b, json=mig_body).status_code == 200

        assert [j["id"] for j in client.get("/api/admin/migrations", headers=alice_headers).json()["data"]["items"]] == [job_a]
        assert client.get(f"/api/admin/migrations/{job_b}", headers=alice_headers).status_code == 403
        assert client.post(f"/api/admin/migrations/{job_b}/batches/1/rollback", headers=alice_headers, json={"confirm": True}).status_code == 403
        assert client.get("/api/admin/migrations", headers=super_headers).json()["data"]["total"] == 2

        # 7. 数据总览与终端版本分布隔离
        dash_a = client.get("/api/admin/dashboard/overview", headers=alice_headers).json()["data"]
        dash_b = client.get("/api/admin/dashboard/overview", headers=bob_headers).json()["data"]
        dash_all = client.get("/api/admin/dashboard/overview", headers=super_headers).json()["data"]
        assert dash_a["shows"]["total"] == 2
        assert dash_a["licenses"]["total"] == 2
        assert dash_b["shows"]["total"] == 2
        assert dash_b["licenses"]["total"] == 1
        assert dash_all["shows"]["total"] == 4
        assert dash_all["licenses"]["total"] == 3
        assert all(ev["licenseId"] in {lic_a1["id"], lic_a2["id"]} for ev in dash_a["recentLicenseEvents"])

        dev_a = client.get("/api/admin/releases/devices", headers=alice_headers).json()["data"]
        assert [d["licenseId"] for d in dev_a["devices"]] == [lic_a1["id"]]

        # 8. 桌面端 A 清空全部数据 -> 绝不影响 Bob！
        clear_resp = client.post(
            "/api/client/shows/clear",
            headers=desk_a,
            json={"scope": "all", "confirm": True},
        )
        assert clear_resp.status_code == 200
        assert client.get("/api/client/shows", headers=desk_a).json()["total"] == 0
        assert client.get("/api/client/shows", headers=desk_b).json()["total"] == 2
        assert client.get("/api/admin/crawl-runs", headers=bob_headers).json()["data"]["total"] == 1
    mgr.engine.dispose()


def test_superadmin_reassign_license_owner_transfers_data_safely(tmp_path: Path):
    """超管调整密钥归属账号后，该密钥及关联采集记录、非冲突演出平滑迁移到目标账号。"""
    mgr = DatabaseManager(f"sqlite:///{tmp_path / 'transfer.sqlite3'}")
    set_db_manager(mgr)
    client = TestClient(create_app())

    with client:
        super_headers = _login(client, "admin", "Admin@123456")
        with mgr.session_factory() as db:
            op_role_id = db.execute(
                select(AdminRole.id).where(AdminRole.code == "operator")
            ).scalar_one()
        alice = client.post(
            "/api/admin/system/users",
            headers=super_headers,
            json={
                "username": "alice",
                "password": "Password@123",
                "realName": "爱丽丝",
                "roleIds": [op_role_id],
            },
        ).json()["data"]
        alice_id = alice["id"]
        alice_headers = _login(client, "alice", "Password@123")

        # 超管先签发了一把默认归属自己的密钥，设备激活并同步了演出与采集记录
        lic = client.post(
            "/api/admin/licenses/batch",
            headers=super_headers,
            json={"count": 1, "label": "待分配设备"},
        ).json()["data"]["items"][0]
        desk = _activate_client(client, lic["plaintextKey"], "d" * 64, "Late-Assigned-Mac")
        raw, show = _build_show("xfer-1", "待转移演出", 220.0)
        assert client.post(
            "/api/client/ingest/checkpoint",
            headers=desk,
            json={
                "raw_items": [raw.model_dump(mode="json")],
                "shows": [show.model_dump(mode="json")],
            },
        ).status_code == 200
        assert client.post(
            "/api/client/ingest/run",
            headers=desk,
            json={"payload": {"job": {"sources": ["daeyes"]}, "show_count": 1}},
        ).status_code == 200

        # 转移前 alice 看不到任何密钥、演出、采集记录
        assert client.get("/api/admin/licenses", headers=alice_headers).json()["data"]["total"] == 0
        assert client.get("/api/admin/shows", headers=alice_headers).json()["data"]["total"] == 0
        assert client.get("/api/admin/crawl-runs", headers=alice_headers).json()["data"]["total"] == 0

        # 超管将密钥归属账号改为 alice
        upd = client.put(
            f"/api/admin/licenses/{lic['id']}",
            headers=super_headers,
            json={"ownerUserId": alice_id},
        )
        assert upd.status_code == 200, upd.text
        assert upd.json()["data"]["ownerUserId"] == alice_id
        assert upd.json()["data"]["ownerAdmin"]["username"] == "alice"

        # 转移后 alice 立即看到密钥、演出与采集记录
        assert client.get("/api/admin/licenses", headers=alice_headers).json()["data"]["total"] == 1
        alice_shows = client.get("/api/admin/shows", headers=alice_headers).json()["data"]
        assert alice_shows["total"] == 1
        assert alice_shows["items"][0]["id"].startswith("daeyes:xfer-1:s:")
        assert alice_shows["items"][0]["record_id"].startswith(f"u{alice_id}::")
        assert alice_shows["items"][0]["owner_user_id"] == alice_id
        assert client.get("/api/admin/crawl-runs", headers=alice_headers).json()["data"]["total"] == 1
    mgr.engine.dispose()


def test_legacy_database_upgrade_backfills_owner_and_is_idempotent(tmp_path: Path):
    """老库（无 owner_user_id / show_id）升级后按 created_by / last_license_id 回填，无关联归默认超管，且支持重复执行。"""
    db_file = tmp_path / "legacy.sqlite3"
    with sqlite3.connect(db_file) as con:
        con.executescript(
            """
            CREATE TABLE admin_users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username VARCHAR(64) UNIQUE NOT NULL,
                password_hash VARCHAR(255) NOT NULL,
                real_name VARCHAR(100) NOT NULL DEFAULT '',
                email VARCHAR(120) NOT NULL DEFAULT '',
                phone VARCHAR(32) NOT NULL DEFAULT '',
                avatar VARCHAR(500) NOT NULL DEFAULT '',
                status INTEGER NOT NULL DEFAULT 1,
                is_superuser BOOLEAN NOT NULL DEFAULT 0,
                remark TEXT NOT NULL DEFAULT '',
                last_login_at DATETIME,
                created_at DATETIME NOT NULL,
                updated_at DATETIME NOT NULL
            );
            CREATE TABLE license_keys (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                key_hash VARCHAR(64) UNIQUE NOT NULL,
                key_mask VARCHAR(64) NOT NULL,
                label VARCHAR(120) NOT NULL DEFAULT '',
                remark TEXT NOT NULL DEFAULT '',
                status VARCHAR(20) NOT NULL DEFAULT 'unused',
                expires_at DATETIME,
                bound_device_fingerprint VARCHAR(128),
                bound_device_name VARCHAR(200) NOT NULL DEFAULT '',
                bound_device_os VARCHAR(120) NOT NULL DEFAULT '',
                bound_app_version VARCHAR(64) NOT NULL DEFAULT '',
                bound_at DATETIME,
                last_seen_at DATETIME,
                last_ip VARCHAR(64) NOT NULL DEFAULT '',
                revoked_at DATETIME,
                revoke_reason TEXT NOT NULL DEFAULT '',
                created_by INTEGER,
                created_at DATETIME NOT NULL,
                updated_at DATETIME NOT NULL
            );
            CREATE TABLE shows (
                id VARCHAR(200) PRIMARY KEY,
                source VARCHAR(32) NOT NULL,
                source_id VARCHAR(128) NOT NULL,
                title TEXT NOT NULL,
                city VARCHAR(64),
                venue_name VARCHAR(255),
                category VARCHAR(64),
                status VARCHAR(32),
                min_price FLOAT,
                max_price FLOAT,
                start_time VARCHAR(64),
                url TEXT,
                poster_url TEXT,
                event_group_id VARCHAR(64) NOT NULL DEFAULT '',
                detail_pending BOOLEAN NOT NULL DEFAULT 0,
                detail_complete BOOLEAN NOT NULL DEFAULT 0,
                ticket_tier_count INTEGER NOT NULL DEFAULT 0,
                payload JSON NOT NULL,
                crawled_at VARCHAR(64),
                normalized_at VARCHAR(64),
                last_confirmed_at VARCHAR(64),
                last_license_id INTEGER
            );
            CREATE TABLE raw_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source VARCHAR(32) NOT NULL,
                source_id VARCHAR(128) NOT NULL,
                title TEXT NOT NULL DEFAULT '',
                payload JSON NOT NULL,
                crawled_at VARCHAR(64),
                updated_at DATETIME NOT NULL,
                CONSTRAINT uq_raw_items_source_source_id UNIQUE (source, source_id)
            );
            CREATE TABLE crawl_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                license_id INTEGER,
                device_fingerprint VARCHAR(128) NOT NULL DEFAULT '',
                payload JSON NOT NULL,
                created_at DATETIME NOT NULL
            );
            CREATE TABLE migration_jobs (
                id VARCHAR(64) PRIMARY KEY,
                origin VARCHAR(20) NOT NULL,
                license_id INTEGER,
                device_fingerprint VARCHAR(128) DEFAULT '',
                counts JSON,
                summary JSON,
                batches INTEGER DEFAULT 0,
                status VARCHAR(24) DEFAULT 'uploading',
                created_at DATETIME,
                updated_at DATETIME
            );
            CREATE TABLE migration_batches (
                job_id VARCHAR(64) NOT NULL,
                number INTEGER NOT NULL,
                checksum VARCHAR(64),
                summary JSON,
                issues JSON,
                failures JSON,
                rollback_result JSON,
                created_at DATETIME,
                PRIMARY KEY (job_id, number)
            );
            CREATE TABLE migration_changes (
                id INTEGER PRIMARY KEY,
                job_id VARCHAR(64),
                number INTEGER,
                entity VARCHAR(32),
                record_id VARCHAR(200),
                before JSON,
                after_digest VARCHAR(64),
                reference_only BOOLEAN DEFAULT 0,
                reverted BOOLEAN DEFAULT 0
            );
            """
        )
        now = "2026-12-30T00:00:00"
        con.execute(
            "INSERT INTO admin_users (id, username, password_hash, real_name, is_superuser, created_at, updated_at) VALUES (1, 'admin', 'h', '超管', 1, ?, ?)",
            (now, now),
        )
        con.execute(
            "INSERT INTO admin_users (id, username, password_hash, real_name, is_superuser, created_at, updated_at) VALUES (2, 'ops_a', 'h', '运营A', 0, ?, ?)",
            (now, now),
        )
        con.execute(
            "INSERT INTO license_keys (id, key_hash, key_mask, status, created_by, created_at, updated_at) VALUES (10, 'h10', 'DAXI-10', 'bound', 2, ?, ?)",
            (now, now),
        )
        con.execute(
            "INSERT INTO license_keys (id, key_hash, key_mask, status, created_by, created_at, updated_at) VALUES (11, 'h11', 'DAXI-11', 'unused', NULL, ?, ?)",
            (now, now),
        )
        con.execute(
            "INSERT INTO shows (id, source, source_id, title, payload, last_confirmed_at, last_license_id) VALUES ('damai:1:s:1', 'damai', '1', '用户A旧演出', '{}', ?, 10)",
            (now,),
        )
        con.execute(
            "INSERT INTO shows (id, source, source_id, title, payload, last_confirmed_at, last_license_id) VALUES ('damai:2:s:1', 'damai', '2', '无主旧演出', '{}', ?, NULL)",
            (now,),
        )
        con.execute(
            "INSERT INTO raw_items (source, source_id, title, payload, crawled_at, updated_at) VALUES ('damai', '1', '用户A旧演出', '{}', ?, ?)",
            (now, now),
        )
        con.execute(
            "INSERT INTO crawl_runs (license_id, payload, created_at) VALUES (10, '{}', ?)",
            (now,),
        )
        con.execute(
            "INSERT INTO crawl_runs (license_id, payload, created_at) VALUES (NULL, '{}', ?)",
            (now,),
        )
        con.execute(
            "INSERT INTO migration_jobs (id, origin, license_id, counts, summary, batches, status, created_at, updated_at) VALUES ('job1', 'desktop', 10, '{}', '{}', 1, 'review', ?, ?)",
            (now, now),
        )
        con.execute(
            "INSERT INTO migration_batches (job_id, number, checksum, summary, issues, failures, created_at) VALUES ('job1', 1, 'c', '{}', ?, '[]', ?)",
            (json.dumps([{"id": "damai:1:s:1", "decision": "pending"}]), now),
        )
        con.execute(
            "INSERT INTO migration_changes (id, job_id, number, entity, record_id, after_digest) VALUES (1, 'job1', 1, 'shows', 'damai:1:s:1', 'd')"
        )
        con.commit()

    mgr = DatabaseManager(f"sqlite:///{db_file}")
    # 连续执行两次验证幂等
    with mgr.engine.begin() as conn:
        ensure_account_isolation_schema(conn)
    with mgr.engine.begin() as conn:
        ensure_account_isolation_schema(conn)

    with mgr.session_factory() as db:
        assert db.get(LicenseKey, 10).owner_user_id == 2
        assert db.get(LicenseKey, 11).owner_user_id == 1

        s_a = db.get(CloudShow, "u2::damai:1:s:1")
        s_orphan = db.get(CloudShow, "u1::damai:2:s:1")
        assert s_a is not None and s_a.owner_user_id == 2 and s_a.show_id == "damai:1:s:1"
        assert s_orphan is not None and s_orphan.owner_user_id == 1 and s_orphan.show_id == "damai:2:s:1"

        # raw_items 已更换为按账号唯一约束，账号 1 可以独立再写入相同 (damai, 1)
        assert db.query(CloudRawItem).one().owner_user_id == 2
        db.add(
            CloudRawItem(
                owner_user_id=1,
                source="damai",
                source_id="1",
                title="超管副本",
                payload={},
            )
        )
        db.commit()
        assert db.query(CloudRawItem).count() == 2

        runs = db.query(CloudCrawlRun).order_by(CloudCrawlRun.id.asc()).all()
        assert [r.owner_user_id for r in runs] == [2, 1]

    with sqlite3.connect(db_file) as con:
        assert con.execute("SELECT owner_user_id FROM migration_jobs WHERE id='job1'").fetchone()[0] == 2
        assert con.execute("SELECT record_id FROM migration_changes WHERE id=1").fetchone()[0] == "u2::damai:1:s:1"
        issues = json.loads(
            con.execute("SELECT issues FROM migration_batches WHERE job_id='job1'").fetchone()[0]
        )
        assert issues[0]["id"] == "u2::damai:1:s:1"
    mgr.engine.dispose()
