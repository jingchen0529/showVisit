"""Conservative cross-channel session identity; source records stay intact."""

import hashlib
import re
import unicodedata

from app.core.source_catalog import PUBLIC_SOURCES
from app.models import Show


def _text(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).casefold()
    return re.sub(r"[\s·•，,。:：、—－\-《》〈〉“”\"'（）()]", "", value)


def event_group_id(show: Show) -> str:
    if show.source.value not in PUBLIC_SOURCES or not show.start_time:
        return ""
    # Missing time (midnight is often a date placeholder) is insufficient evidence.
    if show.start_time.hour == show.start_time.minute == 0:
        return ""
    venue = _text(show.venue.name)
    city = _text(show.venue.city).removesuffix("市")
    if not venue or not city:
        return ""
    aliases = {"中山公园音乐堂": "北京中山音乐堂", "中山音乐堂": "北京中山音乐堂"}
    venue = aliases.get(venue, venue)
    title = _text(show.title)
    # No fuzzy title matching: edition, language and cast may identify different shows.
    payload = "|".join([title, city, venue, show.start_time.isoformat(timespec="minutes")])
    return "event:" + hashlib.sha256(payload.encode()).hexdigest()[:24]


def available_single_prices(show: Show) -> dict:
    prices = [
        t.price
        for s in show.sessions
        for t in s.ticket_tiers
        if t.price is not None
        and t.price > 0
        and t.salable
        and t.status == "onsale"
        and t.ticket_count == 1
        and t.price_kind == "standard"
    ]
    return {
        "price_basis": "published_ticket_tiers",
        "available_single_min_price": min(prices) if prices else None,
        "available_single_max_price": max(prices) if prices else None,
    }
