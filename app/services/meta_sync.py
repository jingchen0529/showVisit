"""平台城市 / 分类元数据同步：从各平台线上接口拉取最新值并落库。

各平台的城市列表都走纯 HTTP，不需要 Playwright：
  - 大麦   `api-gw.damai.cn/cityList.html`（JSONP，无签名）→ hotCities / allCities
  - 猫眼   `show.maoyan.com/.../frontEnd.config.cities`（data 是二次编码的 JSON 串）
  - 秀动   `ShowstartClient.all_city()` + `list_params()`（已有签名客户端）
  - 保利   `www.polyt.cn/platform-backend/dictionary/place/city/list`
  - 大眼睛 `gateway.daeyes.com/api/1.0/project/searchCityList`（无签名）
  - 独立剧院 从各自售票入口的项目城市或公开场馆信息确认范围

分类只有秀动能真同步（`list_params()` 带 styles）。猫眼的 categoryId 与大麦的
ctl/tn 分流沿用仓库内置值；保利和大眼睛只同步城市，分类也报告 `skipped`。

写库口径（客户选定）：只增补和更新，从不删除。平台下架的城市保留在库里，
避免某次接口限流/解析异常把客户已有的城市列表清空。

字段级还有一条：**空值不覆盖已有值**。各平台提供的字段并不齐全——大麦不给拼音、
猫眼不给热门标记——若直接覆盖，大麦城市的 pinyin 会被清空，前端 A-Z 索引的
letter 全部退化成 '#'。所以 external_id / pinyin / param 只在线上确实返回时才写。
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import sqlite3
import time
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any

import httpx

from app.core.clock import utc_now
from app.core.cities import DYNAMIC_CITY_PLATFORMS, THEATRE_CITY_PLATFORMS, seed_platform_metadata
from app.core.platform_meta import CITIES
from app.core.source_catalog import SOURCE_LABELS, SOURCE_URLS
from app.crawlers.damai.detail import DAMAI_DESKTOP_UA
from app.crawlers.public_http import city_key, parse_public_city_dictionary
from app.crawlers.showstart.client import ShowstartClient

logger = logging.getLogger(__name__)

_TIMEOUT_SECONDS = 25.0

_DAMAI_CITY_URL = "https://api-gw.damai.cn/cityList.html"
_MAOYAN_CITY_URL = (
    "https://show.maoyan.com/maoyansh/myshow/ajax/config/"
    "maoyan-show-m-web.frontEnd.config.cities"
)
_POLY_CITY_URL = SOURCE_URLS["poly"] + "/platform-backend/dictionary/place/city/list"
_DAEYES_CITY_URL = "https://gateway.daeyes.com/api/1.0/project/searchCityList"

_JSONP_RE = re.compile(r"^\s*(?:jsonp\d*|callback)\s*\(")
_CITY_CODE_RE = re.compile(r"[1-9][0-9]*")
# The new sources do not supply pinyin. Reuse names already known by
# the packaged city dictionary; a name with no known spelling remains blank.
_KNOWN_PINYIN: dict[str, str] = {}
for _platform, _name, _, _pinyin, _, _ in CITIES:
    if _pinyin:
        _KNOWN_PINYIN.setdefault(city_key(_name), _pinyin.lower())

# 分类可同步的平台；其余平台沿用内置映射（见模块 docstring）
_CATEGORY_SYNCABLE = {"showstart"}


@dataclass
class SyncOutcome:
    """一个平台一次同步的结果，直接序列化给前端展示。"""

    platform: str
    cities_fetched: int = 0
    cities_added: int = 0
    cities_updated: int = 0
    categories_fetched: int = 0
    categories_added: int = 0
    categories_updated: int = 0
    categories_skipped: bool = False
    synced_at: str = ""
    warnings: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "platform": self.platform,
            "cities": {
                "fetched": self.cities_fetched,
                "added": self.cities_added,
                "updated": self.cities_updated,
            },
            "categories": {
                "fetched": self.categories_fetched,
                "added": self.categories_added,
                "updated": self.categories_updated,
                "skipped": self.categories_skipped,
            },
            "synced_at": self.synced_at,
            "warnings": self.warnings,
        }


def _strip_jsonp(text: str) -> str:
    """剥掉 JSONP 包裹，返回纯 JSON 文本。

    尾部形态不固定（`)`、`);`、`) ;`），逐字符 rstrip 会在遇到中间空格时提前
    停下、把右括号留在结果里，所以统一按最后一个右括号截断。JSON 串内部的
    `)` 不受影响——包裹的右括号一定是最后一个。
    """
    match = _JSONP_RE.match(text)
    if not match:
        return text.strip()
    body = text[match.end() :].strip()
    tail = body.rfind(")")
    return body[:tail].strip() if tail != -1 else body


def _pinyin_initial(pinyin: str) -> str:
    head = (pinyin or "")[:1].upper()
    return head if head.isalpha() else "#"


async def _fetch_damai() -> tuple[list[tuple], list[tuple]]:
    """大麦城市：JSONP 返回 {hotCities, allCities}，都是纯城市名（无 ID）。"""
    params = {"_ksTS": f"{int(time.time() * 1000)}_1", "callback": "jsonp1"}
    headers = {"User-Agent": DAMAI_DESKTOP_UA, "Referer": "https://www.damai.cn/"}
    async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
        response = await client.get(_DAMAI_CITY_URL, params=params, headers=headers)
        response.raise_for_status()
        payload = json.loads(_strip_jsonp(response.text))

    hot = [str(c) for c in (payload.get("hotCities") or []) if c]
    every = [str(c) for c in (payload.get("allCities") or []) if c]
    if not every:
        raise ValueError("大麦 cityList 返回的 allCities 为空")

    hot_set = set(hot)
    # 热门城市排在前面，与首页城市切换器的视觉顺序一致
    ordered = hot + [c for c in every if c not in hot_set]
    # 大麦按城市名传参，没有独立 ID；pinyin 线上不提供，留空由前端回退 '#'
    cities = [
        ("damai", name, "", "", name in hot_set, index)
        for index, name in enumerate(ordered)
    ]
    return cities, []


async def _fetch_maoyan() -> tuple[list[tuple], list[tuple]]:
    """猫眼城市：外层 JSON 的 data 字段是再一次编码的 JSON 字符串。"""
    headers = {"User-Agent": "Mozilla/5.0", "Referer": "https://show.maoyan.com/"}
    async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
        response = await client.get(_MAOYAN_CITY_URL, headers=headers)
        response.raise_for_status()
        envelope = response.json()

    raw = envelope.get("data")
    items = json.loads(raw) if isinstance(raw, str) else (raw or [])
    if not items:
        raise ValueError("猫眼城市配置返回为空")

    cities = []
    for index, item in enumerate(items):
        name = str(item.get("nm") or "")
        city_id = item.get("id")
        if not name or city_id is None:
            continue
        pinyin = str(item.get("py") or "")
        cities.append(("maoyan", name, str(city_id), pinyin, False, index))
    if not cities:
        raise ValueError("猫眼城市配置解析后为空")
    return cities, []


async def _fetch_showstart() -> tuple[list[tuple], list[tuple]]:
    """秀动城市 + 风格：allCity 给展示元信息，list_params 给可采集城市与 styles。"""
    client = ShowstartClient()
    try:
        all_cities, params = await asyncio.gather(
            client.all_city(), client.list_params()
        )
    finally:
        await client.aclose()

    meta = {
        str(c.get("name") or ""): c
        for c in all_cities
        if c.get("name")
    }
    # 只有 list_params 里的城市能实际采集，用它定范围；allCity 补 hot/拼音
    seen: dict[str, str] = {}
    styles: dict[str, str] = {}
    for entry in params:
        name = str(entry.get("cityName") or "")
        code = str(entry.get("cityCode") or "")
        if name and code:
            seen.setdefault(name, code)
        for style in entry.get("styles") or []:
            key = str(style.get("key") or "")
            show_name = str(style.get("showName") or "")
            if key and show_name:
                styles.setdefault(show_name, key)

    if not seen:
        raise ValueError("秀动 list_params 未返回任何城市")

    cities = []
    for index, (name, code) in enumerate(sorted(seen.items())):
        info = meta.get(name) or {}
        cities.append(
            (
                "showstart",
                name,
                code,
                str(info.get("nameEn") or "").lower(),
                info.get("isHot") == 1,
                index,
            )
        )
    categories = [
        ("showstart", name, key, "showStyle", "", index)
        for index, (name, key) in enumerate(sorted(styles.items()))
    ]
    return cities, categories


def _public_city_rows(platform: str, data: Any, name_field: str, id_field: str) -> list[tuple]:
    """Validate a complete upstream snapshot and keep unambiguous city names."""
    label = SOURCE_LABELS[platform]
    skip = (
        (lambda name, code: name == "其他" and code == "0")
        if platform == "poly"
        else None
    )
    entries, ambiguous = parse_public_city_dictionary(
        data,
        label=label,
        name_field=name_field,
        id_field=id_field,
        skip_non_city=skip,
    )
    if ambiguous:
        logger.warning("%s城市列表跳过同名不同编号的条目：%s", label, "、".join(sorted(ambiguous)))
    rows = [
        (platform, name, code, _KNOWN_PINYIN.get(name, ""), False, index)
        for name, code, index in entries
    ]
    if not rows:
        raise ValueError(f"{label}城市列表没有可用的城市")
    return rows


async def _fetch_poly() -> tuple[list[tuple], list[tuple]]:
    headers = {
        "Referer": SOURCE_URLS["poly"] + "/", "Channel": "plat_pc",
        "Flagship-Store": "false", "Theater": "40",
    }
    async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
        response = await client.get(_POLY_CITY_URL, headers=headers)
        response.raise_for_status()
        payload = response.json()
    if not isinstance(payload, dict) or payload.get("state") != "SUCCESS":
        raise ValueError("保利票务城市接口返回失败")
    return _public_city_rows("poly", payload.get("data"), "cityName", "regionCode"), []


async def _fetch_daeyes() -> tuple[list[tuple], list[tuple]]:
    headers = {"Origin": SOURCE_URLS["daeyes"], "Referer": SOURCE_URLS["daeyes"] + "/"}
    async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
        response = await client.post(_DAEYES_CITY_URL, json={}, headers=headers)
        response.raise_for_status()
        payload = response.json()
    if not isinstance(payload, dict) or payload.get("code") != 200:
        raise ValueError("大眼睛票务城市接口返回失败")
    return _public_city_rows("daeyes", payload.get("data"), "name", "cityId"), []


async def _fetch_mahua() -> tuple[list[tuple], list[tuple]]:
    """开心麻花公开 H5 首页内嵌城市编号，读取后用于城市选择器。"""
    from app.crawlers.mahua.crawler import DEFAULT_BASE, parse_city_rows

    async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS, follow_redirects=True) as client:
        response = await client.get(DEFAULT_BASE + "/home", headers={"Referer": DEFAULT_BASE + "/home"})
        response.raise_for_status()
    rows = parse_city_rows(response.text)
    if not rows:
        raise ValueError("开心麻花城市列表为空")
    return [
        ("mahua", name, city_id, _KNOWN_PINYIN.get(name, ""), False, index)
        for index, (name, city_id) in enumerate(rows)
    ], []


async def _fetch_theatre_cities(platform: str) -> tuple[list[tuple], list[tuple]]:
    """Use the venue's own storefront, without loading project details."""
    from app.core.config import AppConfig
    from app.crawlers.registry import get_crawler

    crawler = get_crawler(platform, None, AppConfig())
    async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS, follow_redirects=True) as client:
        cities = await crawler.list_project_cities(client)
    if not cities:
        raise ValueError(f"{SOURCE_LABELS[platform]}当前未返回可确认的城市")
    return [
        (platform, name, code, _KNOWN_PINYIN.get(name, ""), False, order)
        for order, (name, code) in enumerate(cities)
    ], []


_FETCHERS = {
    "damai": _fetch_damai,
    "maoyan": _fetch_maoyan,
    "showstart": _fetch_showstart,
    "poly": _fetch_poly,
    "daeyes": _fetch_daeyes,
    "mahua": _fetch_mahua,
    **{code: partial(_fetch_theatre_cities, code) for code in sorted(THEATRE_CITY_PLATFORMS)},
}
SUPPORTED_PLATFORMS = tuple(_FETCHERS)


def _platform_id(conn: sqlite3.Connection, platform: str) -> int:
    row = conn.execute(
        "SELECT id FROM platforms WHERE code = ?", (platform,)
    ).fetchone()
    if row is None:
        raise ValueError(f"未知平台: {platform}")
    return int(row[0])


def _dedupe(rows: list[tuple], key_of) -> list[tuple]:
    """按 key 去重，保留首次出现的那条（即 sort_order 更小的）。

    平台返回的数据自身就可能有重复——实测大麦 `allCities` 里「新竹」出现两次。
    不去重会让同一批 executemany 内部撞唯一键，后一条把前一条的 sort_order
    覆盖掉，fetched 计数也会虚高。
    """
    deduped: dict[Any, tuple] = {}
    for row in rows:
        deduped.setdefault(key_of(row), row)
    return list(deduped.values())


def _write_cities(
    conn: sqlite3.Connection, platform: str, rows: list[tuple], stamp: str
) -> tuple[int, int]:
    """upsert 城市，返回 (新增数, 更新数)。enabled 不动——那是客户的选择。"""
    pid = _platform_id(conn, platform)
    existing = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM cities WHERE platform_id = ?", (pid,)
        )
    }
    # The public endpoints provide no pinyin or hot flag. A known pinyin
    # can fill a blank, but it should not replace an existing display value.
    preserve_display_fields = platform in DYNAMIC_CITY_PLATFORMS
    payload = [
        (pid, name, ext_id, pinyin, int(bool(is_hot)), sort, stamp,
         platform in THEATRE_CITY_PLATFORMS, preserve_display_fields, preserve_display_fields)
        for _, name, ext_id, pinyin, is_hot, sort in rows
    ]
    conn.executemany(
        """
        INSERT INTO cities
            (platform_id, name, external_id, pinyin, is_hot, sort_order, synced_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (platform_id, name) DO UPDATE SET
            external_id = CASE WHEN excluded.external_id != '' OR ?
                THEN excluded.external_id ELSE cities.external_id END,
            pinyin = CASE WHEN excluded.pinyin != '' AND (NOT ? OR COALESCE(cities.pinyin, '') = '')
                THEN excluded.pinyin ELSE cities.pinyin END,
            is_hot = CASE WHEN ? THEN cities.is_hot ELSE excluded.is_hot END,
            sort_order = excluded.sort_order,
            synced_at = excluded.synced_at
        """,
        payload,
    )
    fetched_names = {name for _, name, *_ in rows}
    added = len(fetched_names - existing)
    return added, len(fetched_names) - added


def _write_categories(
    conn: sqlite3.Connection, platform: str, rows: list[tuple], stamp: str
) -> tuple[int, int]:
    """upsert 分类。唯一键含 parent_name——同一平台不同父类下可有同名子类。"""
    pid = _platform_id(conn, platform)
    existing = {
        (row[0], row[1])
        for row in conn.execute(
            "SELECT name, parent_name FROM categories WHERE platform_id = ?", (pid,)
        )
    }
    payload = [
        (pid, name, ext_id, param, parent, sort, stamp)
        for _, name, ext_id, param, parent, sort in rows
    ]
    conn.executemany(
        """
        INSERT INTO categories
            (platform_id, name, external_id, param, parent_name, sort_order, synced_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (platform_id, name, parent_name) DO UPDATE SET
            external_id = CASE WHEN excluded.external_id != ''
                THEN excluded.external_id ELSE categories.external_id END,
            param = CASE WHEN excluded.param != ''
                THEN excluded.param ELSE categories.param END,
            sort_order = excluded.sort_order,
            synced_at = excluded.synced_at
        """,
        payload,
    )
    fetched_keys = {(name, parent) for _, name, _, _, parent, _ in rows}
    added = len(fetched_keys - existing)
    return added, len(fetched_keys) - added


async def sync_platform(platform: str, db_path: Path) -> SyncOutcome:
    """拉取并落库某平台的城市与分类。抓取失败直接抛异常，不写入半份数据。"""
    if platform not in _FETCHERS:
        raise ValueError(f"不支持同步的平台: {platform}")

    cities, categories = await asyncio.wait_for(
        _FETCHERS[platform](), timeout=_TIMEOUT_SECONDS + 10
    )
    # 城市按 name 唯一，分类按 (name, parent_name) 唯一——与表上的唯一键对齐
    cities = _dedupe(cities, lambda row: row[1])
    categories = _dedupe(categories, lambda row: (row[1], row[4]))

    outcome = SyncOutcome(platform=platform)
    outcome.cities_fetched = len(cities)
    outcome.categories_fetched = len(categories)
    stamp = utc_now().isoformat()

    # 整批写在一个事务里：要么全部生效，要么回滚，不留下半同步状态
    conn = sqlite3.connect(db_path)
    try:
        # 先确保表结构就绪。客户可能在库还是老结构（没有 synced_at 列）时就点
        # 同步——该列是 seed 的 _ensure_column 补的，不能指望调用方先读过
        # /api/meta。seed 不覆盖已有城市，也不覆盖已同步的分类。
        seed_platform_metadata(conn)
        with conn:
            if cities:
                added, updated = _write_cities(conn, platform, cities, stamp)
                outcome.cities_added, outcome.cities_updated = added, updated
            if categories:
                added, updated = _write_categories(conn, platform, categories, stamp)
                outcome.categories_added, outcome.categories_updated = added, updated
    finally:
        conn.close()

    if platform not in _CATEGORY_SYNCABLE:
        outcome.categories_skipped = True
        if platform in DYNAMIC_CITY_PLATFORMS:
            outcome.warnings.append("本次只同步城市，分类保持不变")
        else:
            outcome.warnings.append(
                "该平台的分类映射（categoryId / ctl-tn 分流）线上不提供，仍使用内置值"
            )
    outcome.synced_at = stamp
    logger.info(
        "meta sync done platform=%s cities=%s(+%s) categories=%s(+%s)",
        platform,
        outcome.cities_fetched,
        outcome.cities_added,
        outcome.categories_fetched,
        outcome.categories_added,
    )
    return outcome
