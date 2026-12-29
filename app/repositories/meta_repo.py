"""平台 / 城市 / 分类主数据查询仓储。"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from app.core.cities import DYNAMIC_CITY_PLATFORMS, seed_platform_metadata


class MetaRepository:
    """读取 platforms / cities / categories 三张主数据表。

    首次访问时以读写连接兜底 seed（幂等），之后只读查询。
    """

    def __init__(self, db_path: Path) -> None:
        self._db_path = Path(db_path)
        self._ensure()

    def _ensure(self) -> None:
        try:
            self._db_path.parent.mkdir(parents=True, exist_ok=True)
            with sqlite3.connect(self._db_path) as conn:
                seed_platform_metadata(conn)
        except sqlite3.Error:
            pass

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(f"file:{self._db_path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        return conn

    def platforms(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, code, name, sort_order FROM platforms ORDER BY sort_order, id"
            ).fetchall()
        return [dict(r) for r in rows]

    def cities(self, platform: str) -> list[dict]:
        """某平台启用城市的展示元数据；letter 为拼音首字母，供前端 A-Z 索引。"""
        if platform in DYNAMIC_CITY_PLATFORMS:
            return self.city_snapshot(platform)[0]
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT c.name, c.external_id, c.pinyin, c.is_hot, c.sort_order
                FROM cities c JOIN platforms p ON p.id = c.platform_id
                WHERE p.code = ? AND c.enabled = 1
                ORDER BY c.sort_order ASC, c.name ASC
                """,
                (platform,),
            ).fetchall()
        return self._format_cities(rows)

    def city_snapshot(self, platform: str) -> tuple[list[dict], str]:
        """最新成功城市批次和时间；首次同步前显示种子行。

        批次时间包含禁用城市；如果最新一批全禁用，返回空列表而不回退历史。
        """
        with self._connect() as conn:
            rows = conn.execute(
                """
                WITH snapshot AS (
                    SELECT p.id AS platform_id, COALESCE(MAX(c.synced_at), '') AS synced_at
                    FROM platforms p LEFT JOIN cities c ON c.platform_id = p.id
                    WHERE p.code = ?
                    GROUP BY p.id
                )
                SELECT c.name, c.external_id, c.pinyin, c.is_hot, c.sort_order,
                       snapshot.synced_at
                FROM snapshot LEFT JOIN cities c
                    ON c.platform_id = snapshot.platform_id AND c.enabled = 1
                    AND COALESCE(c.synced_at, '') = snapshot.synced_at
                ORDER BY c.sort_order ASC, c.name ASC
                """,
                (platform,),
            ).fetchall()
        stamp = rows[0]["synced_at"] if rows else ""
        return self._format_cities([row for row in rows if row["name"] is not None]), stamp

    @staticmethod
    def _format_cities(rows: list[sqlite3.Row]) -> list[dict]:
        out = []
        for r in rows:
            letter = (r["pinyin"] or "")[:1].upper()
            if not letter.isalpha():
                letter = "#"
            out.append(
                {
                    "name": r["name"],
                    "external_id": r["external_id"],
                    "pinyin": r["pinyin"],
                    "letter": letter,
                    "hot": bool(r["is_hot"]),
                    "sort_order": r["sort_order"],
                }
            )
        return out

    def categories(self, platform: str) -> list[dict]:
        """某平台启用分类，附带接口参数形态（ctl/tn、categoryId、showStyle）。"""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT c.name, c.external_id, c.param, c.parent_name, c.sort_order
                FROM categories c JOIN platforms p ON p.id = c.platform_id
                WHERE p.code = ? AND c.enabled = 1
                ORDER BY c.sort_order ASC, c.name ASC
                """,
                (platform,),
            ).fetchall()
        return [
            {
                "name": r["name"],
                "external_id": r["external_id"],
                "param": r["param"],
                "parent": r["parent_name"],
                "sort_order": r["sort_order"],
            }
            for r in rows
        ]
