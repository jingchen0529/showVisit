"""Desktop discovery plus every public H5 session and static/dynamic price tier."""
from __future__ import annotations

import math
import re
from datetime import datetime
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse
from zoneinfo import ZoneInfo

import httpx

from app.crawlers.public_http import PublicHttpCrawler, city_key
from app.models import RawShowItem, SourcePlatform
from app.utils.text import html_to_text

DESKTOP = 'https://www.tqpac.com'
H5 = 'https://c.tqpac.com'
SHOW = '/cyy_gatewayapi/show/pub/v3/'
LIST_URL = DESKTOP + '/cyy_gatewayapi/home/pub/v3/show_list/search_by_front'
# The official desktop list sends this default. It is not the event city's
# identifier: the same Beijing programs are returned with or without it.
DESKTOP_CITY_PARAM = 3101
THEATRE_CITY = '北京'


def _number(value):
    try:
        number = float(value)
        return number if math.isfinite(number) and number >= 0 and not isinstance(value, bool) else None
    except (ValueError, TypeError):
        return None


def _time(value):
    number = _number(value)
    if number is None:
        return ''
    max_year = datetime.now(ZoneInfo('Asia/Shanghai')).year + 10
    try:
        dt = datetime.fromtimestamp(number / 1000, ZoneInfo('Asia/Shanghai'))
    except (ValueError, OverflowError, OSError):
        return ''
    return dt.strftime('%Y-%m-%d %H:%M:%S') if 2000 <= dt.year <= max_year else ''


def _status(tiers):
    statuses = {t['status'] for t in tiers}
    return 'onsale' if 'onsale' in statuses else ('sold_out' if statuses == {'sold_out'} else 'unknown')


class _Images(HTMLParser):
    def __init__(self, html, base):
        super().__init__()
        self.base, self.urls = base, []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        if tag.lower() != 'img':
            return
        attrs = dict(attrs)
        src = attrs.get('src') or attrs.get('data-src')
        if src:
            url = urljoin(self.base, src)
            if url.startswith(('http://', 'https://')) and url not in self.urls:
                self.urls.append(url)


class TqpacCrawler(PublicHttpCrawler):
    source = SourcePlatform.TQPAC

    async def _get(self, client, url, params=None):
        response = await self.request(client, 'GET', url, params={'lang': 'zh', 'ver': '4.24.0', **(params or {})},
                                      headers={'product': 'pc', 'terminal-src': 'WEB', 'Referer': DESKTOP + '/list'})
        payload = response.json()
        if not isinstance(payload, dict) or payload.get('statusCode') != 200:
            raise RuntimeError(f'tqpac {url}: {str(payload)[:200]}')
        return payload.get('data')

    @staticmethod
    def parse_record(record):
        if not isinstance(record, dict) or not record.get('showId'):
            raise ValueError('tqpac showId missing')
        return RawShowItem(
            source=SourcePlatform.TQPAC, source_id=str(record['showId']),
            url=H5 + '/content/' + str(record['showId']), title=str(record.get('showName') or ''),
            city=city_key(record.get('cityName') or THEATRE_CITY), venue_name=str(record.get('venueName') or ''),
            category=str((record.get('backendCategory') or record.get('showType') or {}).get('displayName') or ''),
            poster_url=str(record.get('posterUrl') or ''), price_raw=str(record.get('minOriginalPrice') or ''),
            status_raw='sold_out' if record.get('soldOut') is True else ('onsale' if record.get('showStatus') == 'ONSALE' else 'unknown'),
            start_time_raw=_time(record.get('firstShowTime')), end_time_raw=_time(record.get('lastShowTime')),
            raw_payload={'from_api': True, 'record': record, 'detail': {'detail_complete': False}},
        )

    async def iter_list(self, client, *, cities, keywords, max_pages, category):
        if cities and not any(city_key(c).lower() in {THEATRE_CITY, '全国', '全部', 'all'} for c in cities):
            return
        for keyword in dict.fromkeys(keywords or ['']):
            async for row in self._iter_records(client, keyword=keyword, max_pages=max_pages, city_id=DESKTOP_CITY_PARAM):
                yield self.parse_record(row)

    async def list_project_cities(self, client: httpx.AsyncClient) -> list[tuple[str, str]]:
        """Read the official Tianqiao shop catalogue, without a city query."""
        names = set()
        async for row in self._iter_records(client, keyword='', max_pages=0, city_id=None):
            raw_name = row.get('cityName')
            name = city_key(raw_name) if isinstance(raw_name, str) else ''
            if not name:
                raise RuntimeError('tqpac project city missing')
            if name != THEATRE_CITY:
                raise RuntimeError(f'unexpected tqpac city: {name}')
            names.add(name)
        # The product city ID has changed (BL1034 and 1101 observed for
        # Beijing) and isn't a selector on this store. Only sync the name.
        return [(name, '') for name in sorted(names)]

    async def _iter_records(self, client, *, keyword, max_pages, city_id):
        page, offset, length = 1, 0, 20
        fingerprints = set()
        while True:
            params = {'offset': offset, 'length': length, 'bannerId': '', 'pageType': '',
                      'sortType': '', 'keyword': keyword, 'terminalSrc': 'WEB', 'bizFrontendCategoryId': ''}
            if city_id is not None:
                params['cityId'] = city_id
            data = await self._get(client, LIST_URL, params)
            if not isinstance(data, dict) or not isinstance(data.get('searchData'), list):
                raise RuntimeError('tqpac malformed show list')
            rows = data['searchData']
            total = (data.get('pagination') or {}).get('total')
            if total is not None:
                total = int(total)
            if not rows:
                if total is not None and offset < total:
                    raise RuntimeError(f'tqpac incomplete list at page {page}')
                break
            signature = tuple(str(r.get('showId')) for r in rows)
            if signature in fingerprints:
                raise RuntimeError(f'tqpac repeated page {page}')
            fingerprints.add(signature)
            for row in rows:
                yield row
            if max_pages > 0 and page >= max_pages:
                break
            if data.get('isLastPage') is True and total is not None and offset + len(rows) < total:
                raise RuntimeError(f'tqpac incomplete list at page {page}')
            if data.get('isLastPage') is True or (total is not None and offset + len(rows) >= total):
                break
            if total is None and len(rows) < length:
                break
            page, offset = page + 1, offset + length

    @staticmethod
    def _tier(raw, dynamic=None):
        name = str(raw.get('seatPlanName') or '')
        price = _number(raw.get('originalPrice'))
        dynamic = dynamic or {}
        available = _number(dynamic.get('canBuyCount'))
        started = dynamic.get('saleStarted', raw.get('saleStarted'))
        hidden = dynamic.get('channelHideFlag', raw.get('channelHideFlag'))
        if started is False or hidden is True or raw.get('isStopSale') is True:
            status = 'unknown'
        elif available is not None:
            status = 'onsale' if available > 0 else 'sold_out'
        else:
            status = 'unknown'
        combo = raw.get('isCombo') is True
        # Only an explicit count or unambiguous ticket label establishes package size.
        # canBuyCount is availability (including 999999 sentinels), never ticket count.
        count_value = _number(raw.get('ticketCount'))
        count = int(count_value) if count_value is not None and count_value > 0 and count_value.is_integer() else None
        if count is None:
            label_count = re.search(r'(?<![\d.])([1-9]\d*)\s*(?:张|人|位)(?=套票|联票|[)）\s]|$)', name)
            if label_count:
                count = int(label_count[1])
            else:
                chinese_count = re.search(r'([单双两二三四五六七八九十])(?:人|张|位)(?:套票|联票)', name)
                if chinese_count:
                    count = {'单': 1, '双': 2, '两': 2, '二': 2, '三': 3, '四': 4,
                             '五': 5, '六': 6, '七': 7, '八': 8, '九': 9, '十': 10}[chinese_count[1]]
        if count is None and raw.get('isCombo') is False:
            count = 1
        kind = 'student' if '学生' in name else ('package' if combo or '套票' in name or (count is not None and count > 1) else ('promotion' if re.search(r'折|优惠|特惠', name) else 'standard'))
        return {'sku_id': str(raw.get('seatPlanId') or ''), 'name': name, 'price': price,
                'original_price': price, 'status': status, 'salable': status == 'onsale',
                'ticket_count': count, 'price_kind': kind, 'raw': name,
                'instruction': str(raw.get('instruction') or ''), 'source_record': raw, 'availability_record': dynamic}

    async def enrich(self, client, item):
        d = item.raw_payload.setdefault('detail', {})
        d.update(description='', pictures=[], detail_complete=False, ticket_sessions_requested=0,
                 ticket_sessions_fetched=0, ticket_sessions_failed=[])
        errors = []
        try:
            info = await self._get(client, H5 + SHOW + 'show_static_data/' + item.source_id, {'locationCityId': '', 'siteId': ''})
            if not isinstance(info, dict):
                raise RuntimeError('tqpac missing static detail')
            d.update(source_record=info, lat=_number(info.get('venueLat')), lng=_number(info.get('venueLng')))
            item.venue_address = str(info.get('venueAddress') or '')
            item.venue_name = str(info.get('venueName') or item.venue_name)
            item.title = str(info.get('showName') or item.title)
            content_url = str(info.get('contentUrl') or '')
            if content_url:
                parsed = urlparse(content_url)
                if parsed.scheme not in {'https', 'http'} or parsed.hostname not in {'cdn.ticketmars.com', 'cdn.caiyicloud.com'}:
                    raise RuntimeError('unexpected tqpac description host')
                content = await self.request(client, 'GET', content_url)
                d.update(description=html_to_text(content.text), pictures=_Images(content.text, content_url).urls)
        except (httpx.HTTPError, ValueError, TypeError, RuntimeError) as exc:
            errors.append(f'detail: {exc}')
        try:
            result = await self._get(client, H5 + SHOW + f'show/{item.source_id}/sessions_static_data', {'showId': item.source_id})
            if not isinstance(result, dict) or not isinstance(result.get('sessionVOs'), list):
                raise RuntimeError('tqpac sessionVOs missing')
            sessions = result['sessionVOs']
            d['session_record'] = result
            # Enrichment can be retried; replace rather than append duplicate sessions.
            item.sessions_raw = []
            d['ticket_sessions_fetched'] = 0
            d['ticket_sessions_failed'] = []
            d['ticket_sessions_requested'] = len(sessions)
            for record in sessions:
                if not isinstance(record, dict):
                    d['ticket_sessions_failed'].append({'session_id': '', 'error': 'invalid session record'})
                    continue
                sid = str(record.get('bizShowSessionId') or '').strip()
                start_time = _time(record.get('beginDateTime'))
                session = {'id': sid, 'name': str(record.get('sessionName') or ''), 'start_time': start_time,
                           'end_time': _time(record.get('endDateTime')), 'status': 'unknown', 'ticket_tiers': []}
                item.sessions_raw.append(session)
                static, dynamic, failures = None, None, []
                if not sid:
                    failures.append('session id missing')
                if not start_time:
                    failures.append('beginDateTime missing or invalid')
                params = {'showId': item.source_id, 'sessionId': sid, 'bizSessionId': sid}
                if sid:
                    for suffix in ['static', 'dynamic']:
                        try:
                            data = await self._get(client, H5 + SHOW + f'show/{item.source_id}/show_session/{sid}/seat_plans_{suffix}_data', params)
                            if not isinstance(data, dict) or not isinstance(data.get('seatPlans'), list) or not data['seatPlans']:
                                raise RuntimeError(f'tqpac {suffix} seatPlans missing')
                            if suffix == 'static':
                                static = data['seatPlans']
                            else:
                                dynamic = {str(p['seatPlanId']): p for p in data['seatPlans']}
                        except (httpx.HTTPError, ValueError, TypeError, KeyError, RuntimeError) as exc:
                            failures.append(f'{suffix}: {exc}')
                if static is not None:
                    session['ticket_tiers'] = [self._tier(p, (dynamic or {}).get(str(p.get('seatPlanId')))) for p in static if isinstance(p, dict)]
                    if len(session['ticket_tiers']) != len(static) or any(not t['sku_id'] or t['price'] is None for t in session['ticket_tiers']):
                        failures.append('malformed ticket tier id or price')
                    if dynamic is not None and any(not isinstance(p, dict) or str(p.get('seatPlanId')) not in dynamic for p in static):
                        failures.append('dynamic prices missing for one or more static tiers')
                    session['status'] = _status(session['ticket_tiers'])
                if failures:
                    d['ticket_sessions_failed'].append({'session_id': sid, 'error': '; '.join(failures)})
                else:
                    d['ticket_sessions_fetched'] += 1
        except (httpx.HTTPError, ValueError, TypeError, KeyError, RuntimeError) as exc:
            d['ticket_sessions_failed'].append({'session_id': '', 'error': str(exc)})
        if item.sessions_raw:
            item.status_raw = _status([{'status': s['status']} for s in item.sessions_raw])
            starts = [s['start_time'] for s in item.sessions_raw if s['start_time']]
            ends = [s['end_time'] for s in item.sessions_raw if s['end_time']]
            if starts:
                item.start_time_raw = min(starts)
            if ends:
                item.end_time_raw = max(ends)
        d['errors'] = errors
        d['detail_complete'] = (
            bool(item.sessions_raw)
            and not errors
            and not d['ticket_sessions_failed']
            and d['ticket_sessions_fetched'] == d['ticket_sessions_requested']
        )
        return item
