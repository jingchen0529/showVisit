"""NCPA HTML search and public product calendar; no purchase/session endpoints."""
from __future__ import annotations

import math
import re
from collections.abc import AsyncIterator, Sequence
from datetime import datetime
from html.parser import HTMLParser
from typing import Any
from urllib.parse import parse_qs, urljoin, urlsplit
from zoneinfo import ZoneInfo

import httpx

from app.crawlers.public_http import PublicHttpCrawler
from app.models import RawShowItem, SourcePlatform
from app.utils.identity import stable_fallback_source_id
from app.utils.text import clean_text, html_to_text

_SITE = 'https://www.chncpa.org'
_SEARCH = _SITE + '/was5/web/search'
_DETAIL = 'https://openapi.chncpa.org/product/detail'
_VENUE_FILTER = 'https://m.chncpa.org/search/type.html'
# The official selector publishes venue names, not city codes. Each listed
# campus is mapped to its city from the official venue information.
_CAMPUS_CITIES = {
    '国家大剧院': '北京',
    '北京艺术中心': '北京',
    '台湖舞美艺术中心': '北京',
}
_DATE = re.compile(r'(\d{4})[-.](\d{2})[-.](\d{2})')
_CLOCK = re.compile(r'\b(\d{2}):(\d{2})(?::(\d{2}))?\b')


class _Node:
    def __init__(self, tag='', attrs=()):
        self.tag = tag
        self.attrs = dict(attrs)
        self.children: list[_Node | str] = []

    def nodes(self, tag):
        for child in self.children:
            if isinstance(child, _Node):
                if child.tag == tag:
                    yield child
                yield from child.nodes(tag)

    def text(self):
        return ''.join(c.text() if isinstance(c, _Node) else c for c in self.children)


class _HTML(HTMLParser):
    """Small stdlib tree for the site's semantic h3/li/input structure."""
    _VOID = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'param', 'source', 'track', 'wbr'}

    def __init__(self, text):
        super().__init__(convert_charrefs=True)
        self.root = _Node(); self.stack = [self.root]
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        node = _Node(tag, attrs)
        self.stack[-1].children.append(node)
        if tag not in self._VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in self._VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                break

    def handle_data(self, data):
        self.stack[-1].children.append(data)


def _datetime(value: Any, fallback_time: str = '') -> str:
    text = str(value or '')
    date = _DATE.search(text)
    clock = _CLOCK.search(text) or _CLOCK.search(fallback_time)
    if not date:
        return ''
    try:
        values = [int(x) for x in date.groups()]
        if clock:
            values += [int(clock[1]), int(clock[2]), int(clock[3] or 0)]
        dt = datetime(*values)
    except ValueError:
        return ''
    return dt.strftime('%Y-%m-%d %H:%M:%S') if dt.year >= 2000 else ''


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        result = float(value)
        return result if math.isfinite(result) and result >= 0 else None
    except (TypeError, ValueError):
        return None


def _session_status(session: dict) -> str:
    label = str(session.get('sessionSaleStatus') or '')
    if '售罄' in label:
        return 'sold_out'
    if str(session.get('canSaleStatus')) == '1' and label in ('售票中', '售卖中', '在售'):
        return 'onsale'
    return 'unknown'


def _price_tier(price: dict, session: dict) -> dict:
    name = clean_text(str(price.get('name') or ''))
    numeric = _number(price.get('price'))
    face = re.match(r'^\s*[¥￥]?\s*(\d+(?:\.\d+)?)(?=\s*(?:元|[（(]|$))', name)
    face_value = float(face[1]) if face else None
    value = numeric if numeric is not None else face_value
    package = re.search(r'(\d+)\s*(?:张|人|位)', name)
    if package or '套票' in name:
        kind = 'package'
    elif '学生' in name:
        kind = 'student'
    elif any(w in name for w in ('早鸟', '折', '会员', '优惠')):
        kind = 'promotion'
    else:
        kind = 'standard' if value is not None else 'unknown'
    # The official template disables a tier when stock == 0. It is an availability
    # flag, not the remaining quantity. Unknown values must stay unknown.
    stock = price.get('stock')
    state = _session_status(session)
    if str(stock) == '0' or state == 'sold_out':
        status = 'sold_out'
    elif str(stock) == '1' and state == 'onsale':
        status = 'onsale'
    else:
        status = 'unknown'
    instruction = name if kind != 'standard' else ''
    if numeric is None and face_value is not None:
        instruction += '；金额提取自票档名称，为票面价，折扣及最终结算价以官网为准'
    return {
        'sku_id': str(price.get('id') or ''), 'name': name, 'price': value,
        'original_price': face_value if numeric is None else None,
        'status': status, 'salable': status == 'onsale',
        'ticket_count': int(package[1]) if package else None,
        'price_kind': kind, 'raw': name, 'instruction': instruction.lstrip('；'),
    }


class NcpaCrawler(PublicHttpCrawler):
    source = SourcePlatform.NCPA

    @property
    def site_headers(self):
        return {'User-Agent': 'Mozilla/5.0', 'Referer': _SITE + '/searchall/?sw=',
                'Content-Type': 'charset=UTF-8'}

    async def list_project_cities(self, client: httpx.AsyncClient) -> list[tuple[str, str]]:
        response = await self.request(client, 'GET', _VENUE_FILTER)
        document = _HTML(response.text).root
        nav = next((node for node in document.nodes('div')
                    if node.attrs.get('id') == 'productVenueNav'), None)
        venues = [clean_text(node.text()) for node in nav.nodes('a') if node.attrs.get('type')] if nav else []
        if not venues or any(venue not in _CAMPUS_CITIES for venue in venues):
            raise ValueError('国家大剧院官方场馆列表缺失或包含待核实场馆')
        return [(city, '') for city in dict.fromkeys(_CAMPUS_CITIES[venue] for venue in venues)]

    def parse_list(self, html: str) -> tuple[list[RawShowItem], int]:
        document = _HTML(html).root
        hidden = {node.attrs.get('id'): node.attrs.get('value') for node in document.nodes('input')}
        try:
            total_pages = int(hidden['pagenum_per'])
            total_records = int(hidden['recordnum_per'])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError('国家大剧院列表缺少分页信息，可能返回验证页') from exc
        if total_pages < 0 or total_records < 0:
            raise ValueError('国家大剧院分页信息无效')
        rows = [node for node in document.nodes('div') if 'con' in (node.attrs.get('class') or '').split()]
        fragments = re.split(r'(?=<div\b[^>]*class=["\'][^"\']*\bcon\b)', html, flags=re.I)
        row_fragments = [part for part in fragments if re.match(r'<div\b', part, flags=re.I)]
        items: list[RawShowItem] = []
        for index, row in enumerate(rows):
            heading = next(row.nodes('h3'), None)
            anchor = next(heading.nodes('a'), None) if heading else None
            if anchor is None:
                raise ValueError('国家大剧院演出记录缺少标题链接')
            url = urljoin(_SITE, anchor.attrs.get('href') or '')
            source_id = parse_qs(urlsplit(url).query).get('id', [''])[0]
            title = clean_text(anchor.text())
            if not title:
                raise ValueError('国家大剧院演出记录缺少标题')
            labels = [clean_text(node.text()) for node in row.nodes('li')]
            values = {}
            for text in labels:
                if '：' in text:
                    key, value = text.split('：', 1)
                    values[key] = value
            dates = list(_DATE.finditer(values.get('演出日期', '')))
            start = _datetime(dates[0][0]) if dates else ''
            end = _datetime(dates[-1][0]) if dates else ''
            venue = values.get('演出剧场', '')
            if not source_id and (not start or not venue):
                raise ValueError('国家大剧院无产品标识的演出缺少日期或场馆')
            identity = source_id or stable_fallback_source_id(
                source=self.source.value, title=title, venue=venue, start_time=start, end_time=end,
            )
            image = next(row.nodes('img'), None)
            poster = urljoin(_SITE, image.attrs.get('src') or '') if image else ''
            record = {'productId': source_id, 'title': title, 'url': url, 'poster': poster,
                      'fields': values, 'html': row_fragments[index] if index < len(row_fragments) else html}
            items.append(RawShowItem(
                source=self.source, source_id=identity, title=title, url=url if source_id else '', city='北京',
                venue_name=venue, price_raw=values.get('演出票价', ''),
                poster_url=poster,
                start_time_raw=start, end_time_raw=end,
                raw_payload={'from_api': True, 'record': record, 'detail': {
                    'description': '', 'pictures': [], 'detail_complete': False,
                    'ticket_sessions_requested': 0, 'ticket_sessions_fetched': 0,
                    'ticket_sessions_failed': [], 'lat': None, 'lng': None,
                }},
            ))
        if total_records > 0 and not items:
            raise ValueError('国家大剧院列表声明有数据，但演出记录未能解析')
        return items, total_pages

    def apply_detail(self, item: RawShowItem, data: dict[str, Any]) -> RawShowItem:
        if not isinstance(data, dict) or not data.get('productName'):
            raise ValueError('国家大剧院详情缺少 productName')
        if str(data.get('productId') or '') != item.source_id:
            raise ValueError('国家大剧院详情产品标识与列表不符')
        calendar = data.get('calendar')
        has_calendar = isinstance(calendar, list)
        sessions = []; failed = []; seen = set(); requested = 0
        for index, session in enumerate(calendar if has_calendar else []):
            requested += 1
            if not isinstance(session, dict) or not session.get('sessionId'):
                failed.append(f'session[{index}]:missing_id')
                continue
            session_id = str(session['sessionId'])
            if session_id in seen:
                requested -= 1
                continue
            seen.add(session_id)
            prices = session.get('sessionPrices')
            start = _datetime(session.get('sessionDate'))
            if not isinstance(prices, list) or not prices or not start or any(not isinstance(p, dict) for p in prices):
                failed.append(session_id)
            tiers = [_price_tier(p, session) for p in prices if isinstance(p, dict)] if isinstance(prices, list) else []
            if session_id not in failed and any(not t['sku_id'] or t['price'] is None for t in tiers):
                failed.append(session_id)
            sessions.append({'id': session_id, 'name': str(session.get('sessionDate') or ''),
                             'start_time': start, 'status': _session_status(session), 'ticket_tiers': tiers})
        parts = []; pictures = []; artists = []
        poster = str(data.get('productImageMax') or item.poster_url)
        if poster:
            pictures.append(poster)
        for section in data.get('introduce') or []:
            if not isinstance(section, dict):
                continue
            for content in section.get('contents') or []:
                if not isinstance(content, dict):
                    continue
                html = str(content.get('content') or '')
                text = html_to_text(html)
                if text:
                    parts.append(text)
                name = clean_text(str(content.get('artistName') or ''))
                if name and name not in artists:
                    artists.append(name)
                image_urls = [str(content.get('img') or '')]
                image_urls += [n.attrs.get('src') or '' for n in _HTML(html).root.nodes('img')]
                for url in image_urls:
                    if url:
                        url = urljoin(_SITE, url)
                        if url.startswith(('https://', 'http://')) and url not in pictures:
                            pictures.append(url)
        detail = {
            'description': '\n\n'.join(parts) or str(data.get('productPageDescription') or ''),
            'pictures': pictures, 'detail_complete': has_calendar and bool(sessions) and not failed,
            'ticket_sessions_requested': requested,
            'ticket_sessions_fetched': requested - len(failed), 'ticket_sessions_failed': failed,
            'lat': None, 'lng': None,
        }
        if not sessions:
            detail['error'] = ('官网尚未发布售票日历' if data.get('productSaleStatus') == '即将开票'
                               else '官网详情未返回场次日历')
        date_values = sorted(s['start_time'] for s in sessions if s['start_time'])
        result = item.model_copy(deep=True)
        result.title = str(data['productName'])
        result.venue_name = str(data.get('venueName') or item.venue_name)
        result.venue_address = str(data.get('venueAddress') or '')
        result.poster_url = poster
        result.artists = artists
        result.status_raw = str(data.get('productSaleStatus') or '')
        result.start_time_raw = date_values[0] if date_values else _datetime(data.get('productStartDate'))
        result.end_time_raw = date_values[-1] if date_values else _datetime(data.get('productEndDate'))
        prices = [data[k] for k in ('minSessionPrice', 'maxSessionPrice') if data.get(k) is not None]
        if sessions or any(_number(v) for v in prices):
            result.price_raw = '-'.join(map(str, prices)) or result.price_raw
        result.sessions_raw = sessions
        result.raw_payload.update(source_detail=data, detail=detail)
        return result

    async def iter_list(self, client: httpx.AsyncClient, *, cities: Sequence[str], keywords: Sequence[str],
                        max_pages: int, category: str = '') -> AsyncIterator[RawShowItem]:
        if category:
            raise ValueError('国家大剧院公开列表暂不支持可靠分类筛选，请清空分类')
        if cities and not any(c.strip().lower() in ('北京', '北京市', 'all', '全国', '全部', '') for c in cities):
            return
        if max_pages < 0:
            raise ValueError('max_pages 不能为负数')
        words = list(dict.fromkeys(k.strip() for k in keywords)) or ['']
        if '' in words:
            words = ['']
        seen = set()
        today = datetime.now(ZoneInfo('Asia/Shanghai')).strftime('%Y-%m-%d')
        for word in words:
            page = 1; fingerprints = set()
            while not max_pages or page <= max_pages:
                params = {'channelid': '242606', 'orderby': ' kssj', 'page': page,
                          'sw': word, 'searchword': f"jssj>='{today}'", 'perPj': '', 'pjnumpos': ''}
                response = await self.request(client, 'POST', _SEARCH, params=params,
                                              content=b'', headers=self.site_headers)
                items, total_pages = self.parse_list(response.text)
                if not items:
                    if total_pages > 0 and page <= total_pages:
                        raise RuntimeError(f'国家大剧院分页异常（第 {page}/{total_pages} 页为空），拒绝报告为成功')
                    break
                fingerprint = tuple(i.source_id for i in items)
                if fingerprint in fingerprints:
                    raise RuntimeError('国家大剧院分页重复，拒绝将未完成分页报告为成功')
                fingerprints.add(fingerprint)
                for item in items:
                    if item.source_id in seen or (word and word.casefold() not in item.title.casefold()):
                        continue
                    seen.add(item.source_id)
                    yield item
                if page >= total_pages:
                    break
                page += 1

    async def enrich(self, client: httpx.AsyncClient, item: RawShowItem) -> RawShowItem:
        if not item.raw_payload.get('record', {}).get('productId') and item.source_id.startswith('unknown-'):
            item.raw_payload['detail']['error'] = '官网列表未提供产品标识，尚无可访问的售票详情'
            return item
        response = await self.request(client, 'GET', _DETAIL,
                                      params={'productId': item.source_id, 'channel': 'pc'},
                                      headers=self.site_headers)
        payload = response.json()
        if not isinstance(payload, dict) or str(payload.get('code')) != '0':
            code = payload.get('code') if isinstance(payload, dict) else 'invalid'
            raise RuntimeError(f'国家大剧院详情业务失败 code={code}')
        return self.apply_detail(item, payload.get('data'))
