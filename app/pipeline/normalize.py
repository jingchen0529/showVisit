"""将各平台 RawShowItem 统一规范化为 Show。"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections import Counter, defaultdict
from datetime import datetime

from app.core.clock import utc_now
from app.core.config import PipelineConfig
from app.models import (
    PriceRange,
    RawShowItem,
    Show,
    ShowSession,
    ShowStatus,
    TicketTier,
    Venue,
)
from app.utils.identity import has_explicit_year, stable_fallback_source_id
from app.core.source_catalog import PUBLIC_SOURCES
from app.pipeline.dedupe import event_group_id, available_single_prices
from app.utils.text import clean_poster_url, clean_text, split_artists
from app.utils.timeparse import parse_chinese_datetime, parse_price_range

logger = logging.getLogger(__name__)


_STATUS_MAP: list[tuple[tuple[str, ...], ShowStatus]] = [
    (("售罄", "已售罄", "sold out", "soldout", "sold_out"), ShowStatus.SOLD_OUT),
    # 「停售」必须排在「售」之前匹配，否则会被「在售」规则先吃掉
    (("停售", "已停售", "off sale", "off_sale", "offsale"), ShowStatus.OFF_SALE),
    (("预售", "即将开售", "未开售", "pending", "presale"), ShowStatus.PRESALE),
    (("在售", "热卖", "可购", "onsale", "on sale"), ShowStatus.ONSALE),
    (("延期", "delay"), ShowStatus.DELAYED),
    (("取消", "cancel"), ShowStatus.CANCELLED),
    (("结束", "已结束", "ended"), ShowStatus.ENDED),
]


def _opt_float(value: object) -> float | None:
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        parsed = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return parsed if parsed == parsed and abs(parsed) != float("inf") else None


def _opt_positive_int(value: object) -> int | None:
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        parsed = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if parsed != parsed or abs(parsed) == float("inf") or not parsed.is_integer():
        return None
    ival = int(parsed)
    return ival if ival >= 1 else None


def _parse_session_start(raw_session: dict) -> datetime | None:
    """解析场次时间；大麦 dateKey 是日期权威值，名称只用于补时分。"""
    raw_time = str(
        raw_session.get("start_time")
        or raw_session.get("time")
        or raw_session.get("showTime")
        or raw_session.get("name")
        or ""
    )
    date_key = re.sub(r"\D", "", str(raw_session.get("date_key") or ""))
    if len(date_key) == 8:
        try:
            base = datetime.strptime(date_key, "%Y%m%d")
            tm = re.search(r"(?<!\d)([01]?\d|2[0-3])[:：]([0-5]\d)(?!\d)", raw_time)
            if tm:
                return base.replace(hour=int(tm.group(1)), minute=int(tm.group(2)))
            return base
        except ValueError:
            pass
    return parse_chinese_datetime(raw_time)


def _is_date_range(raw_time: str) -> bool:
    """列表档期范围不是具体场次，不能据此伪造 00:00 场次。"""
    text = clean_text(raw_time)
    return bool(
        re.search(
            r"\d{4}[./]\d{1,2}[./]\d{1,2}\s*[-~—至]\s*"
            r"(?:\d{4}[./])?\d{1,2}[./]\d{1,2}",
            text,
        )
        or re.search(
            r"\d{4}年\d{1,2}月\d{1,2}日?\s*[-~—至]\s*"
            r"(?:\d{4}年)?\d{1,2}月\d{1,2}日?",
            text,
        )
        or re.search(
            r"\d{4}-\d{1,2}-\d{1,2}\s+(?:-|~|—|至)\s+"
            r"\d{4}-\d{1,2}-\d{1,2}",
            text,
        )
    )


def map_status(raw: str | None) -> ShowStatus:
    text = (raw or "").strip().lower()
    if not text:
        return ShowStatus.UNKNOWN
    for keys, status in _STATUS_MAP:
        if any(k.lower() in text for k in keys):
            return status
    return ShowStatus.UNKNOWN


def _fmt_price_num(p: float) -> str:
    if float(p) == int(p):
        return str(int(p))
    return str(p)


def format_price_ladder(prices: list[float]) -> str:
    """全部票档价格 → `80|180|280`（升序去重）。"""
    if not prices:
        return ""
    uniq = sorted(set(float(p) for p in prices))
    return "|".join(_fmt_price_num(p) for p in uniq)


PRICE_UNAVAILABLE_TEXT = "该渠道不支持购买"


def build_price_range(
    *,
    tier_prices: list[float],
    price_raw: str,
) -> PriceRange:
    if (price_raw or "").strip() == PRICE_UNAVAILABLE_TEXT:
        return PriceRange(raw=PRICE_UNAVAILABLE_TEXT)
    if tier_prices:
        ladder = format_price_ladder(tier_prices)
        return PriceRange(
            min_price=min(tier_prices),
            max_price=max(tier_prices),
            raw=ladder,
        )
    raw = (price_raw or "").strip()
    # 已是 90|180|280 形式
    if "|" in raw and re.search(r"\d", raw):
        nums: list[float] = []
        for part in raw.split("|"):
            part = part.strip().replace("元", "").replace("￥", "").replace("¥", "")
            try:
                nums.append(float(part))
            except ValueError:
                continue
        if nums:
            return PriceRange(
                min_price=min(nums),
                max_price=max(nums),
                raw=format_price_ladder(nums),
            )
    parsed = parse_price_range(price_raw)
    return parsed if parsed.raw or parsed.min_price is not None else PriceRange(raw=price_raw or "")


def _canonical_datetime(value: datetime | None) -> str:
    return value.isoformat(timespec="seconds") if value is not None else ""


def _sha256_hex(parts: list[str]) -> str:
    payload = json.dumps(parts, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _fallback_source_id(raw: RawShowItem) -> str:
    """由稳定的规范字段生成缺失平台 ID 的确定性替代值。"""
    return stable_fallback_source_id(
        source=raw.source.value,
        url=raw.url,
        title=raw.title,
        venue=raw.venue_name,
        start_time=raw.start_time_raw,
        end_time=raw.end_time_raw,
    )


def _session_identity(show: Show, session: ShowSession) -> str:
    """返回场次稳定身份的 16 位 SHA-256 摘要。"""
    platform_session_id = clean_text(session.session_id)
    if platform_session_id:
        parts = ["session_id", platform_session_id]
    else:
        project_id = Show.make_id(show.source, show.source_id)
        raw_time = clean_text(session.raw_time)
        if raw_time and not has_explicit_year(raw_time):
            time_parts = ["raw_time", raw_time, ""]
        else:
            time_parts = [
                "datetime",
                _canonical_datetime(session.start_time),
                _canonical_datetime(session.end_time),
            ]
        parts = [
            "session_fields",
            project_id,
            *time_parts,
            clean_text(session.name),
            clean_text(show.venue.name),
        ]
    return _sha256_hex(parts)[:16]


def _is_already_split_show(show: Show, project_id: str, identity: str) -> bool:
    """判断单场次 Show 是否已带有本次场次拆分生成的稳定 ID（含防撞后缀）。"""
    if len(show.sessions) != 1:
        return False
    return bool(
        re.fullmatch(
            rf"{re.escape(project_id)}:s:{re.escape(identity)}(?::[2-9]\d*)?",
            show.id,
        )
    )


def _session_collision_key(session: ShowSession) -> str:
    return json.dumps(
        session.model_dump(mode="json"),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def normalize_one(raw: RawShowItem) -> Show | None:
    title = clean_text(raw.title)
    source_id = clean_text(raw.source_id)
    if not title:
        return None
    if not source_id:
        # 仍然尝试生成，但 pipeline 可选择丢弃
        source_id = _fallback_source_id(raw)

    start = parse_chinese_datetime(raw.start_time_raw)
    end = parse_chinese_datetime(raw.end_time_raw)

    rec = raw.raw_payload.get("record") if isinstance(raw.raw_payload, dict) else None
    rec = rec if isinstance(rec, dict) else {}

    artists = list(raw.artists) if raw.artists else []
    if not artists and rec:
        for key in ("actors", "artists", "performer", "artistName"):
            if key in rec and rec[key]:
                artists = split_artists(re.sub(r"^艺人[：:]\s*", "", str(rec[key])))
                break
    detail_blob = raw.raw_payload.get("detail") if isinstance(raw.raw_payload, dict) else None
    detail_blob = detail_blob if isinstance(detail_blob, dict) else {}
    if detail_blob.get("troupe") and detail_blob["troupe"] not in artists:
        artists = [str(detail_blob["troupe"]), *artists]
    for name in detail_blob.get("performers") or []:
        name = clean_text(str(name))
        if name and name not in artists:
            artists.append(name)

    sessions: list[ShowSession] = []
    for s in raw.sessions_raw:
        st = _parse_session_start(s)
        tiers: list[TicketTier] = []
        for t in s.get("ticket_tiers") or s.get("skus") or []:
            if not isinstance(t, dict):
                continue
            price_val = _opt_float(t.get("price"))
            if price_val is not None and price_val < 0:
                price_val = None
            try:
                tiers.append(
                    TicketTier(
                        sku_id=str(t.get("sku_id") or t.get("skuId") or ""),
                        name=clean_text(str(t.get("name") or t.get("priceName") or "")),
                        price=price_val,
                        ticket_count=_opt_positive_int(t.get("ticket_count")),
                        price_kind=str(t.get("price_kind") or "unknown"),
                        original_price=_opt_float(t.get("original_price")),
                        status=str(t.get("status") or ""),
                        salable=bool(t.get("salable")),
                        sale_start_time=parse_chinese_datetime(str(t.get("sale_start_time") or "")),
                        sale_end_time=parse_chinese_datetime(str(t.get("sale_end_time") or "")),
                        instruction=clean_text(str(t.get("instruction") or "")),
                        raw=clean_text(str(t.get("raw") or t.get("name") or "")),
                    )
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "skip malformed ticket tier source=%s source_id=%s err=%s",
                    raw.source.value,
                    source_id,
                    exc,
                )
        sessions.append(
            ShowSession(
                session_id=str(s.get("id") or s.get("session_id") or s.get("sessionId") or ""),
                name=clean_text(str(s.get("name") or "")),
                start_time=st,
                end_time=parse_chinese_datetime(str(s.get("end_time") or "")),
                status=map_status(str(s.get("status") or "")),
                raw_time=str(
                    s.get("start_time") or s.get("time") or s.get("name") or s.get("showTime") or ""
                ),
                ticket_tiers=tiers,
            )
        )

    # 单个明确时间可补主场次；日期范围只是项目档期，不能伪造成午夜场次。
    if not sessions and (start or raw.start_time_raw) and not _is_date_range(raw.start_time_raw):
        sessions.append(
            ShowSession(
                start_time=start,
                status=map_status(raw.status_raw),
                raw_time=raw.start_time_raw,
            )
        )

    venue_name = clean_text(raw.venue_name)
    # 大麦有时 venue 带城市前缀「北京 | 工人体育馆」
    if "|" in venue_name:
        parts = [p.strip() for p in venue_name.split("|") if p.strip()]
        if len(parts) >= 2:
            # 若 city 空则取前段
            if not raw.city and re.search(r"市|城", parts[0]) is None and len(parts[0]) <= 6:
                pass
            venue_name = parts[-1]

    city = clean_text(raw.city)
    # 从 venue 文本抽城市
    if not city and venue_name:
        m = re.match(r"^(北京|上海|广州|深圳|成都|杭州|武汉|南京|西安|重庆|天津|苏州|长沙)", venue_name)
        if m:
            city = m.group(1)

    venue_address = clean_text(raw.venue_address)
    if not venue_address and city and venue_name:
        venue_address = f"{city} | {venue_name}"

    # 主时间：优先最早有解析结果的场次
    if sessions:
        timed = [s.start_time for s in sessions if s.start_time is not None]
        if timed:
            start = min(timed)

    # 汇总全部票档价格 → 80|180|280；项目级参考价单独留存，拆分场次时禁止串用。
    tier_prices: list[float] = []
    for s in sessions:
        for t in s.ticket_tiers:
            if t.price is not None:
                tier_prices.append(float(t.price))
    project_ref_price = build_price_range(tier_prices=[], price_raw=raw.price_raw)
    price = build_price_range(tier_prices=tier_prices, price_raw=raw.price_raw)

    detail_complete = bool(detail_blob.get("detail_complete", bool(raw.sessions_raw)))
    if raw.source.value == "showstart":
        detail_complete = bool(detail_blob) and detail_complete
    requested_sessions = int(detail_blob.get("ticket_sessions_requested") or 0)
    failed_sessions = detail_blob.get("ticket_sessions_failed") or []
    if detail_complete:
        if failed_sessions:
            detail_complete = False
        elif requested_sessions > len(sessions):
            detail_complete = False
        elif sessions and any(s.start_time is None for s in sessions):
            detail_complete = False

    show = Show(
        id=Show.make_id(raw.source, source_id),
        source=raw.source,
        source_id=source_id,
        url=raw.url,
        title=title,
        category=clean_text(raw.category),
        artists=artists,
        venue=Venue(
            name=venue_name,
            city=city,
            address=venue_address,
            lat=_opt_float(detail_blob.get("lat")),
            lng=_opt_float(detail_blob.get("lng")),
        ),
        price=price,
        status=map_status(raw.status_raw),
        start_time=start,
        end_time=end,
        sessions=sessions,
        poster_url=clean_poster_url(raw.poster_url),
        description=str(detail_blob.get("description") or ""),
        crawled_at=raw.crawled_at,
        normalized_at=utc_now(),
        extras={
            "status_raw": raw.status_raw,
            "start_time_raw": raw.start_time_raw,
            "price_raw": price.raw or raw.price_raw,
            "price_ladder": price.raw if "|" in (price.raw or "") else "",
            "project_price_raw": raw.price_raw,
            "project_min_price": project_ref_price.min_price,
            "project_max_price": project_ref_price.max_price,
            "has_explicit_sessions": bool(raw.sessions_raw),
            "price_unavailable": bool(detail_blob.get("price_unavailable")),
            "price_unavailable_reason": clean_text(str(detail_blob.get("price_unavailable_reason") or "")),
            "from_api": raw.raw_payload.get("from_api"),
            "detail_enriched": bool(detail_blob),
            "detail_complete": detail_complete,
            "detail_pending": bool(
                raw.source.value in ({"damai", "showstart"} | PUBLIC_SOURCES)
                and not detail_complete
            ),
            "calendar_date_count": int(detail_blob.get("calendar_date_count") or 0),
            "calendar_dates_fetched": int(detail_blob.get("calendar_dates_fetched") or 0),
            "calendar_dates_failed": detail_blob.get("calendar_dates_failed") or [],
            "ticket_sessions_requested": int(
                detail_blob.get("ticket_sessions_requested") or 0
            ),
            "ticket_sessions_fetched": int(detail_blob.get("ticket_sessions_fetched") or 0),
            "ticket_sessions_failed": detail_blob.get("ticket_sessions_failed") or [],
            "session_count": len(sessions),
            "ticket_tier_count": sum(len(s.ticket_tiers) for s in sessions),
            # 演出二级分类：大麦 record.subcategoryname（如 话剧/音乐会/儿童剧）
            "subcategory": clean_text(
                str(rec.get("subcategoryname") or rec.get("subCategoryName") or "")
            ),
            # 详情富化 → 模板列
            "troupe": clean_text(str(detail_blob.get("troupe") or "")),
            "organizer": clean_text(str(detail_blob.get("organizer") or "")),
            "organizers": detail_blob.get("organizers") or [],
            "performers": detail_blob.get("performers") or [],
            "conductor": clean_text(str(detail_blob.get("conductor") or "")),
            "program": clean_text(str(detail_blob.get("program") or "")),
            "norm_venue": clean_text(
                str(detail_blob.get("norm_venue") or venue_name or "")
            ),
            "district": clean_text(str(detail_blob.get("district") or "")),
            "group_city": clean_text(str(detail_blob.get("group_city") or city or "")),
            "organizer_city": clean_text(
                str(detail_blob.get("organizer_city") or city or "")
            ),
            "hk_mo_tw": clean_text(str(detail_blob.get("hk_mo_tw") or "")),
            "holiday": clean_text(str(detail_blob.get("holiday") or "")),
            "troupe_attr": clean_text(str(detail_blob.get("troupe_attr") or "")),
            "venue_contact": clean_text(str(detail_blob.get("venue_contact") or "")),
            "pictures": detail_blob.get("pictures") or [],
        },
    )
    return show


# 演出时间合理年份区间：早于 2000 或远超当前年（如 dateutil 误解析出的
# 0520 / 2820）一律视为无法可靠解析，拆分时按无效日期对待。
_MIN_SHOW_YEAR = 2000


def _year_upper_bound() -> int:
    return datetime.now().year + 10


def has_valid_show_date(dt: datetime | None) -> bool:
    """场次时间是否为可靠日期（在合理年份区间内）。"""
    if dt is None:
        return False
    return _MIN_SHOW_YEAR <= dt.year <= _year_upper_bound()


def split_show_by_sessions(show: Show) -> list[Show]:
    """按场次把一条演出拆成多条：每个有效日期的场次一条独立 Show。

    口径（据用户确认）：
    - 每个能可靠解析日期的场次 → 一条，ID 来自稳定场次身份。
      同一天多场也各拆一条。
    - 无法可靠解析日期的场次（含年份越界，如 0520/2820）直接跳过。
    - 若整条演出的所有场次都无有效日期 → 保留 1 条兜底（id 补 `:1`，
      start_time 置 None），避免整条演出被丢弃。
    - 每条只保留自身那一个场次，start_time / end_time / price / status
      按该场次重算，其余字段沿用父记录。
    """
    valid_sessions = [s for s in show.sessions if has_valid_show_date(s.start_time)]
    dropped_invalid_sessions = len(show.sessions) - len(valid_sessions)
    valid_sessions.sort(
        key=lambda session: (
            session.start_time,
            _session_identity(show, session),
            _session_collision_key(session),
        )
    )
    project_id = Show.make_id(show.source, show.source_id)
    already_split = (
        len(show.sessions) == 1
        and len(valid_sessions) == 1
        and _is_already_split_show(
            show, project_id, _session_identity(show, valid_sessions[0])
        )
    )
    extras_dict = show.extras if isinstance(show.extras, dict) else {}
    requested_sessions = int(extras_dict.get("ticket_sessions_requested") or 0)
    failed_sessions = extras_dict.get("ticket_sessions_failed") or []
    snapshot_incomplete = (
        not already_split
        and (
            dropped_invalid_sessions > 0
            or bool(failed_sessions)
            or (requested_sessions > 0 and len(valid_sessions) < requested_sessions)
        )
    )
    tracks_detail_pending = show.source.value in ({"damai", "showstart"} | PUBLIC_SOURCES)

    if not valid_sessions:
        # 全部场次都无有效日期：保留一条兜底，并清掉不可靠的主时间
        base = show.model_copy(deep=True)
        base.id = f"{project_id}:1"
        base.start_time = None
        if isinstance(base.extras, dict):
            next_extras = {**base.extras, "session_count": len(base.sessions)}
            if snapshot_incomplete or dropped_invalid_sessions > 0:
                next_extras["detail_complete"] = False
                next_extras["dropped_invalid_sessions"] = dropped_invalid_sessions
                if tracks_detail_pending:
                    next_extras["detail_pending"] = True
            base.extras = next_extras
        return [base]

    identities = [_session_identity(show, session) for session in valid_sessions]
    identity_counts = Counter(identities)
    identity_occurrences: defaultdict[str, int] = defaultdict(int)

    out: list[Show] = []
    for sess, identity in zip(valid_sessions, identities, strict=True):
        part = show.model_copy(deep=True)
        if already_split:
            part.id = show.id
        else:
            identity_occurrences[identity] += 1
            collision_index = identity_occurrences[identity]
            suffix = (
                f":{collision_index}"
                if identity_counts[identity] > 1 and collision_index > 1
                else ""
            )
            part.id = f"{project_id}:s:{identity}{suffix}"
        part.sessions = [sess.model_copy(deep=True)]
        part.start_time = sess.start_time
        # 新公开源的项目结束字段可能仅表示末场开始时间；仅信场次自身结束时间。
        # 旧三源保留单场项目级结束时间的兼容兜底，重复拆分时也不清掉该值。
        part.end_time = (
            sess.end_time
            if show.source.value in PUBLIC_SOURCES or sess.end_time is not None or len(show.sessions) > 1
            else show.end_time
        )
        # 状态与价格：多场次或公开来源场次严格使用本场次证据，绝不继承父项目
        # 或其他场次的在售状态与汇总价格；项目参考价独立保存在 extras.project_*。
        strict_session_scope = (
            show.source.value in PUBLIC_SOURCES
            or len(show.sessions) > 1
            or bool(extras_dict.get("has_explicit_sessions"))
        )
        if strict_session_scope:
            part.status = sess.status
        elif sess.status != ShowStatus.UNKNOWN:
            part.status = sess.status

        price_unavailable = (
            bool(extras_dict.get("price_unavailable"))
            or (show.price.raw or "").strip() == PRICE_UNAVAILABLE_TEXT
            or str(extras_dict.get("price_raw") or "").strip() == PRICE_UNAVAILABLE_TEXT
        )
        tier_prices = [float(t.price) for t in sess.ticket_tiers if t.price is not None]
        session_price_missing = False
        if tier_prices:
            part.price = build_price_range(
                tier_prices=tier_prices, price_raw=show.price.raw
            )
        elif price_unavailable:
            part.price = PriceRange(raw=PRICE_UNAVAILABLE_TEXT)
        elif strict_session_scope and not (
            already_split and bool(extras_dict.get("price_edited"))
        ):
            part.price = PriceRange()
            session_price_missing = True

        if isinstance(part.extras, dict):
            next_extras = {
                **part.extras,
                "session_count": 1,
                "ticket_tier_count": len(sess.ticket_tiers),
                "session_price_missing": session_price_missing,
            }
            if tier_prices:
                next_extras["price_raw"] = part.price.raw
                next_extras["price_ladder"] = (
                    part.price.raw if "|" in (part.price.raw or "") else ""
                )
            elif session_price_missing:
                next_extras["price_raw"] = ""
                next_extras["price_ladder"] = ""
            if snapshot_incomplete:
                next_extras["detail_complete"] = False
                if dropped_invalid_sessions > 0:
                    next_extras["dropped_invalid_sessions"] = dropped_invalid_sessions
                if tracks_detail_pending:
                    next_extras["detail_pending"] = True
            part.extras = next_extras
        part.extras.update(available_single_prices(part))
        part.extras["event_group_id"] = event_group_id(part)
        out.append(part)
    return out


def normalize_items(
    raw_items: list[RawShowItem],
    config: PipelineConfig | None = None,
) -> list[Show]:
    cfg = config or PipelineConfig()
    shows: list[Show] = []
    dropped = 0

    for raw in raw_items:
        try:
            show = normalize_one(raw)
        except Exception as exc:  # noqa: BLE001
            logger.warning("normalize failed: %s raw=%s", exc, raw.source_id)
            dropped += 1
            continue

        if show is None:
            dropped += 1
            continue
        if cfg.drop_invalid and (not show.title or not show.source_id):
            dropped += 1
            continue
        # 入库前按场次拆分：单日一条，多日多条
        shows.extend(split_show_by_sessions(show))

    if cfg.dedupe:
        seen: set[str] = set()
        unique: list[Show] = []
        for s in shows:
            if s.id in seen:
                continue
            seen.add(s.id)
            unique.append(s)
        shows = unique

    logger.info("normalize: in=%s out=%s dropped=%s", len(raw_items), len(shows), dropped)
    return shows
