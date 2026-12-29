"""平台 / 城市 / 分类主表的建表与种子数据写入。

数据源来自 app.core.platform_meta（由 data/city_meta/*.json 固化生成）。
旧版单表 cities(name, sort_order) 已废弃，检测到旧结构时自动 DROP 重建。

两类主数据的权威来源不同，seed 的行为也不一样：

**城市 —— 只在空库时填充一次，之后由后台平台维护页的同步按钮维护。**
城市是会变的线上数据，打包时的快照没有权威性；每次启动都回写只会把客户刚
同步到的结果按旧快照打回去。所以 seed 只负责「首次安装能立刻用」这一件事，
某平台一旦有了城市行，seed 就再也不碰它。

**分类 —— 以种子为权威，每次启动回写并清理。**
猫眼的 categoryId 与大麦的 ctl/tn 分流是仓库内的映射知识，线上接口不提供，
所以必须靠发版更新，也因此要清理种子里已经删掉的分类（如大麦下掉的
「旅游展览」），否则老库会一直留着它。唯一例外是秀动——它的演出风格能真
同步，同步过的行带 synced_at，seed 不覆盖也不删除。
"""

from __future__ import annotations

import sqlite3

from app.core.platform_meta import CATEGORIES, CITIES, PLATFORMS
from app.core.source_catalog import PUBLIC_SOURCES

# These selectors show the latest available upstream snapshot; older rows
# remain in the database so their enabled choices survive a later reappearance.
DYNAMIC_CITY_PLATFORMS = PUBLIC_SOURCES
THEATRE_CITY_PLATFORMS = PUBLIC_SOURCES - {"poly", "daeyes", "mahua"}

_META_SCHEMA = """
CREATE TABLE IF NOT EXISTS platforms (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    sort_order INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    platform_id INTEGER NOT NULL REFERENCES platforms(id),
    name TEXT NOT NULL,
    external_id TEXT DEFAULT '',
    param TEXT DEFAULT '',
    parent_name TEXT DEFAULT '',
    sort_order INTEGER DEFAULT 0,
    enabled INTEGER DEFAULT 1,
    synced_at TEXT DEFAULT '',
    UNIQUE (platform_id, name, parent_name)
);
"""


def _migrate_categories_table(conn: sqlite3.Connection) -> None:
    """旧版 categories（无 parent_name、UNIQUE(platform_id,name)）不能容纳
    跨父类的同名子类（如演唱会与话剧歌剧下各有「其他」），直接 DROP 重建。
    分类是种子主数据，没有用户手写内容需要保留。"""
    cols = {row[1] for row in conn.execute("PRAGMA table_info(categories)")}
    if cols and "parent_name" not in cols:
        conn.execute("DROP TABLE categories")


def _ensure_column(conn: sqlite3.Connection, table: str, column: str, ddl: str) -> None:
    """给已存在的表补列（老库升级路径）。"""
    try:
        cols = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
    except sqlite3.Error:
        return
    if cols and column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")


def _create_cities_table(conn: sqlite3.Connection) -> None:
    """按新结构创建 cities 表；旧版（无 platform_id 列）直接 DROP 重建。"""
    try:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(cities)")}
    except sqlite3.Error:
        cols = set()
    if cols and "platform_id" not in cols:
        conn.execute("DROP TABLE cities")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS cities (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            platform_id INTEGER NOT NULL REFERENCES platforms(id),
            name TEXT NOT NULL,
            external_id TEXT DEFAULT '',
            pinyin TEXT DEFAULT '',
            is_hot INTEGER DEFAULT 0,
            sort_order INTEGER DEFAULT 0,
            enabled INTEGER DEFAULT 1,
            synced_at TEXT DEFAULT '',
            UNIQUE (platform_id, name)
        );
        """
    )


def _seed_cities(conn: sqlite3.Connection, platform_ids: dict[str, int]) -> None:
    """只给还没有任何城市的平台填充种子，已有城市的平台完全不动。

    城市的权威来源是后台平台维护页的同步按钮（app/services/meta_sync.py），
    这里仅保证首次安装 / 空库时采集页不是空的。
    """
    seeded = {
        row[0]
        for row in conn.execute("SELECT DISTINCT platform_id FROM cities")
    }
    # 大麦等平台的 hot 城市会在「其他」分组里重复出现；按 (platform, name) 去重，
    # is_hot 取真、sort_order 取更小值，保证热门标记不被普通行覆盖。
    merged: dict[tuple[str, str], list] = {}
    for p, name, ext_id, pinyin, is_hot, sort in CITIES:
        pid = platform_ids[p]
        if pid in seeded:
            continue
        key = (p, name)
        if key not in merged:
            merged[key] = [pid, name, ext_id, pinyin, int(is_hot), sort]
            continue
        row = merged[key]
        row[4] = int(bool(row[4] or is_hot))
        row[5] = min(row[5], sort)
    if not merged:
        return
    conn.executemany(
        """
        INSERT OR IGNORE INTO cities
            (platform_id, name, external_id, pinyin, is_hot, sort_order)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        list(merged.values()),
    )


def _seed_categories(conn: sqlite3.Connection, platform_ids: dict[str, int]) -> None:
    """分类以种子为权威：回写种子值，并删掉种子里已经不存在的分类。

    只处理 synced_at 为空的行——秀动的演出风格由同步按钮维护，既不回写也不删。
    """
    cat_rows = [
        (platform_ids[p], name, ext_id, param, parent, sort)
        for p, name, ext_id, param, parent, sort in CATEGORIES
    ]
    conn.executemany(
        """
        INSERT INTO categories
            (platform_id, name, external_id, param, parent_name, sort_order)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT (platform_id, name, parent_name) DO UPDATE SET
            external_id = excluded.external_id,
            param = excluded.param,
            sort_order = excluded.sort_order
        WHERE categories.synced_at = ''
        """,
        cat_rows,
    )

    # 清理下架分类：种子里没有、又不是同步来的行。逐 id 删而不是拼一条巨大的
    # NOT IN——SQLite 不支持元组 IN，且分类总量只有几十条。
    keep = {(pid, name, parent) for pid, name, _, _, parent, _ in cat_rows}
    stale = [
        (row[0],)
        for row in conn.execute(
            "SELECT id, platform_id, name, parent_name FROM categories "
            "WHERE synced_at = ''"
        )
        if (row[1], row[2], row[3]) not in keep
    ]
    if stale:
        conn.executemany("DELETE FROM categories WHERE id = ?", stale)


def seed_platform_metadata(conn: sqlite3.Connection) -> None:
    """初始化 platforms / cities / categories 三表并补齐种子数据。"""
    platform_columns = {
        row[1] for row in conn.execute("PRAGMA table_info(platforms)")
    }
    _migrate_categories_table(conn)
    conn.executescript(_META_SCHEMA)
    _create_cities_table(conn)
    # 老库升级：平台排序以及两张表的同步时间都可能缺失。
    _ensure_column(conn, "platforms", "sort_order", "INTEGER DEFAULT 0")
    _ensure_column(conn, "cities", "synced_at", "TEXT DEFAULT ''")
    _ensure_column(conn, "categories", "synced_at", "TEXT DEFAULT ''")

    platform_rows = [
        (code, name, sort_order)
        for sort_order, (code, name) in enumerate(PLATFORMS)
    ]
    if "sort_order" not in platform_columns:
        conn.executemany(
            "UPDATE platforms SET sort_order = ? WHERE code = ?",
            [(sort_order, code) for sort_order, (code, _) in enumerate(PLATFORMS)],
        )
    conn.executemany(
        "INSERT OR IGNORE INTO platforms (code, name, sort_order) VALUES (?, ?, ?)",
        platform_rows,
    )
    platform_ids = {
        row[1]: row[0]
        for row in conn.execute("SELECT id, code FROM platforms")
    }
    _seed_cities(conn, platform_ids)
    _seed_categories(conn, platform_ids)
    conn.commit()
