"""Daeyes lists and complete project performances, without user credentials."""
from __future__ import annotations

import hashlib
import math
import re
import time
from datetime import datetime
from html.parser import HTMLParser
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

import httpx

from app.crawlers.public_http import PublicHttpCrawler, city_key, parse_public_city_dictionary
from app.models import RawShowItem, SourcePlatform
from app.utils.text import html_to_text

API = 'https://gateway.daeyes.com/api/1.0/'


class _Images(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.urls = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        if tag.lower() != 'img':
            return
        attrs = dict(attrs)
        src = attrs.get('src') or attrs.get('data-src') or ''
        if src:
            url = urljoin('https://show.daeyes.com/', src)
            if url.startswith(('https://', 'http://')) and url not in self.urls:
                self.urls.append(url)


def _number(value):
    try:
        number = float(value)
        return number if math.isfinite(number) and number >= 0 and not isinstance(value, bool) else None
    except (TypeError, ValueError):
        return None


def _time(value):
    if value is None or value == '' or isinstance(value, bool):
        return ''
    max_year = datetime.now(ZoneInfo('Asia/Shanghai')).year + 10
    if isinstance(value, (int, float)):
        if not math.isfinite(value):
            return ''
        try:
            dt = datetime.fromtimestamp(value / 1000, ZoneInfo('Asia/Shanghai'))
        except (ValueError, OverflowError, OSError):
            return ''
        return dt.strftime('%Y-%m-%d %H:%M:%S') if 2000 <= dt.year <= max_year else ''
    match = re.search(r'(\d{4})[-./年](\d{1,2})[-./月](\d{1,2})日?(?:\s+(\d{1,2}):(\d{2})(?::(\d{2}))?)?', str(value))
    if not match:
        return ''
    parts = [int(p or 0) for p in match.groups()]
    try:
        dt = datetime(*parts)
    except ValueError:
        return ''
    return dt.strftime('%Y-%m-%d %H:%M:%S') if 2000 <= dt.year <= max_year else ''


def _status(tiers):
    statuses = {t['status'] for t in tiers}
    return 'onsale' if 'onsale' in statuses else ('sold_out' if statuses == {'sold_out'} else 'unknown')


class DaeyesCrawler(PublicHttpCrawler):
    source = SourcePlatform.DAEYES

    async def _post(self, client, path, payload, *, sign_keys=None):
        body = dict(payload)
        if sign_keys is not None:
            body['timestamp'] = int(time.time() * 1000)
            text = ''.join(str(body[key]) for key in [*sign_keys, 'timestamp'])
            body['uuid'] = hashlib.md5(text.encode()).hexdigest()
        response = await self.request(client, 'POST', API + path, json=body,
                                      headers={'Origin': 'https://show.daeyes.com', 'Referer': 'https://show.daeyes.com/'})
        data = response.json()
        if not isinstance(data, dict) or data.get('code') != 200:
            raise RuntimeError(f'daeyes {path}: {str(data)[:200]}')
        return data.get('data')

    @staticmethod
    def parse_record(record, *, city='', category=''):
        if not isinstance(record, dict) or record.get('projectId') is None:
            raise ValueError('daeyes projectId missing')
        venue = str(record.get('venueName') or '')
        parts = venue.split('|', 1)
        inferred_city = city_key(parts[0]) if len(parts) == 2 else city_key(city)
        return RawShowItem(
            source=SourcePlatform.DAEYES, source_id=str(record['projectId']),
            url=f"https://show.daeyes.com/#/ticket?id={record['projectId']}",
            title=str(record.get('projectName') or ''), city=inferred_city,
            venue_name=parts[-1].strip(), poster_url=str(record.get('poster') or ''),
            price_raw=str(record.get('minPrice') or ''), status_raw='unknown',
            category=str(record.get('categoryName') or category),
            start_time_raw=_time(record.get('startDate')), end_time_raw=_time(record.get('finishDate')),
            raw_payload={'from_api': True, 'record': record, 'detail': {'detail_complete': False}},
        )

    async def iter_list(self, client, *, cities, keywords, max_pages, category):
        city_rows = await self._post(client, 'project/searchCityList', {})
        if not isinstance(city_rows, list):
            raise RuntimeError('daeyes city list is not an array')
        requested = [city_key(c) for c in cities if c]
        all_cities = not requested or any(c.lower() in {'all', '全部', '全国'} for c in requested)
        if all_cities:
            scopes = [('', 0)]
        else:
            city_entries, ambiguous = parse_public_city_dictionary(
                city_rows,
                label='大眼睛票务',
                name_field='name',
                id_field='cityId',
            )
            city_map = {name: code for name, code, _ in city_entries}
            ambiguous_requested = list(dict.fromkeys(c for c in requested if c in ambiguous))
            if ambiguous_requested:
                raise ValueError('daeyes ambiguous city: ' + ', '.join(ambiguous_requested))
            unsupported = list(dict.fromkeys(c for c in requested if c not in city_map))
            if unsupported:
                raise ValueError('daeyes unknown city: ' + ', '.join(unsupported))
            scopes = [(c, city_map[c]) for c in dict.fromkeys(requested)]
        categories = await self._post(client, 'home/getCategoryList', {'requestSource': '1', 'current': 1, 'size': 10}, sign_keys=['requestSource', 'current', 'size'])
        if not isinstance(categories, list):
            raise RuntimeError('daeyes category list is not an array')
        self._category_names = {str(c['categoryId']): c['categoryName'] for c in categories}
        category_ids = {name: int(cid) for cid, name in self._category_names.items()}
        if category and category not in category_ids:
            raise ValueError(f'daeyes unknown category: {category}')
        for city, city_id in scopes:
            for keyword in dict.fromkeys(keywords or ['']):
                page = 1
                fingerprints = set()
                while True:
                    params = {'cityId': city_id, 'requestSource': '1', 'categoryId': category_ids.get(category, 0),
                              'current': page, 'size': 10, 'keyword': keyword, 'beginTime': '', 'endTime': '',
                              'minPrice': '0', 'maxPrice': '100000'}
                    result = await self._post(client, 'project/searchProject', params, sign_keys=list(params))
                    # Observed anonymous zero-hit searches return total=0 with rows=null.
                    # Require both explicit fields and an integer zero; missing/malformed
                    # data or null rows with a positive total must remain failures.
                    if (isinstance(result, dict) and type(result.get('total')) is int
                            and result['total'] == 0 and 'rows' in result and result['rows'] is None):
                        if page > 1:
                            raise RuntimeError(f'daeyes incomplete list at page {page}: empty page after prior results')
                        break
                    if not isinstance(result, dict) or not isinstance(result.get('rows'), list):
                        raise RuntimeError('daeyes malformed list response')
                    rows = result['rows']
                    raw_total = result.get('total')
                    total = None
                    if raw_total is not None:
                        if isinstance(raw_total, bool):
                            raise RuntimeError('daeyes malformed list total')
                        try:
                            total = int(raw_total)
                        except (TypeError, ValueError) as exc:
                            raise RuntimeError('daeyes malformed list total') from exc
                        if total < 0:
                            raise RuntimeError('daeyes malformed list total')
                    if not rows:
                        if total is not None and (page - 1) * 10 < total:
                            raise RuntimeError(
                                f'daeyes incomplete list at page {page}: empty rows while total={total}'
                            )
                        if total is None and page > 1:
                            raise RuntimeError(
                                f'daeyes incomplete list at page {page}: unexpected empty page'
                            )
                        break
                    signature = tuple(str(r.get('projectId')) for r in rows)
                    if signature in fingerprints:
                        raise RuntimeError(f'daeyes repeated page {page}')
                    fingerprints.add(signature)
                    for row in rows:
                        yield self.parse_record(row, city=city, category=category)
                    if (max_pages > 0 and page >= max_pages) or (total is not None and page * 10 >= total):
                        break
                    if total is None and len(rows) < 10:
                        break
                    page += 1

    @staticmethod
    def _tier(raw):
        name = str(raw.get('priceName') or '')
        price = _number(raw.get('ticketPrice'))
        count = raw.get('quantity')
        # Zero quantity also occurs on priced, purchasable offerings.
        count = int(count) if count is not None and str(count).isdigit() else 0
        kind = 'student' if '学生' in name else ('package' if count > 1 or '套票' in name else ('promotion' if re.search(r'折|优惠|特惠', name) else 'standard'))
        original = _number(raw.get('originalPrice'))
        # Explicit package notation is the only source for a struck-through original.
        match = re.search(r'[（(]\s*(\d+(?:\.\d+)?)\s*[xX*×]\s*(\d+)\s*[）)]', name)
        if original is None and match:
            original = float(match[1]) * int(match[2])
        if original is None and kind == 'standard':
            original = price
        status = 'onsale' if raw.get('priceStatus') == 0 else ('sold_out' if raw.get('priceStatus') == 3 else 'unknown')
        return {'sku_id': str(raw.get('performancePriceId') or ''), 'name': name,
                'price': price, 'original_price': original, 'status': status, 'salable': status == 'onsale',
                'ticket_count': count or None, 'price_kind': kind, 'raw': name,
                'instruction': str(raw.get('instruction') or ''), 'source_record': raw}

    async def enrich(self, client, item):
        d = item.raw_payload.setdefault('detail', {})
        d.update(detail_complete=False, description='', pictures=[], ticket_sessions_requested=0,
                 ticket_sessions_fetched=0, ticket_sessions_failed=[])
        errors = []
        validity_start, validity_end = '', ''
        params = {'projectId': item.source_id, 'requestSource': '1'}
        try:
            info = await self._post(client, 'project/getProjectDetail', params, sign_keys=['requestSource', 'projectId'])
            if not isinstance(info, dict):
                raise RuntimeError('daeyes missing project detail')
            d['source_record'] = info
            html = str(info.get('projectDescription') or '')
            d.update(description=html_to_text(html), pictures=_Images(html).urls,
                     purchase_notes=html_to_text(info.get('projectWarn')), show_notes=html_to_text(info.get('showNotes')))
            coordinate = str(info.get('venueCoordinate') or '').split(',')
            if len(coordinate) == 2:
                d.update(lng=_number(coordinate[0]), lat=_number(coordinate[1]))
            item.title = str(info.get('projectName') or item.title)
            item.venue_address = str(info.get('venueAddress') or '')
            item.venue_name = str(info.get('venueName') or item.venue_name).split('|')[-1].strip()
            item.category = getattr(self, '_category_names', {}).get(str(info.get('categoryId')), item.category)
            item.price_raw = '-'.join(str(info[k]) for k in ('minPrice', 'maxPrice') if info.get(k) is not None)
            if info.get('projectType') == 6:
                validity_start, validity_end = _time(info.get('startDate')), _time(info.get('finishDate'))
        except (httpx.HTTPError, ValueError, TypeError, RuntimeError) as exc:
            errors.append(f'detail: {exc}')
        try:
            performances = await self._post(client, 'project/getPerformanceDetail', params, sign_keys=['requestSource', 'projectId'])
            if not isinstance(performances, list):
                raise RuntimeError('daeyes performances are not an array')
            d['ticket_sessions_requested'] = len(performances)
            # Enrichment may be retried by orchestration; keep the item idempotent.
            item.sessions_raw = []
            d['ticket_sessions_fetched'] = 0
            d['ticket_sessions_failed'] = []
            for record in performances:
                if not isinstance(record, dict):
                    d['ticket_sessions_failed'].append({'session_id': '', 'error': 'invalid performance record'})
                    continue
                session_id = str(record.get('performanceId') or '').strip()
                start_time = _time(record.get('showDate'))
                session = {'id': session_id, 'name': str(record.get('performanceName') or ''),
                           'start_time': start_time, 'status': 'unknown', 'ticket_tiers': []}
                item.sessions_raw.append(session)
                session_errors = []
                if not session_id:
                    session_errors.append('performanceId missing')
                if not start_time:
                    session_errors.append('showDate missing or invalid')
                try:
                    prices = record.get('ticketPriceList')
                    if not isinstance(prices, list) or not prices:
                        raise RuntimeError('ticketPriceList missing or empty')
                    session['ticket_tiers'] = [self._tier(p) for p in prices if isinstance(p, dict)]
                    if len(session['ticket_tiers']) != len(prices) or any(not t['sku_id'] or t['price'] is None for t in session['ticket_tiers']):
                        raise RuntimeError('malformed ticket tier id or price')
                    # Public UI saleKind=3 disables a sold-out session; 2 is timed sale.
                    # Preserve tier records, but never advertise an open purchase gate.
                    if record.get('saleKind') in {2, 3}:
                        gate_status = 'sold_out' if record['saleKind'] == 3 else 'unknown'
                        for tier in session['ticket_tiers']:
                            tier.update(status=gate_status, salable=False)
                    session['status'] = _status(session['ticket_tiers'])
                except (ValueError, TypeError, RuntimeError) as exc:
                    session_errors.append(str(exc))
                if session_errors:
                    d['ticket_sessions_failed'].append({'session_id': session_id, 'error': '; '.join(session_errors)})
                else:
                    d['ticket_sessions_fetched'] += 1
        except (httpx.HTTPError, ValueError, TypeError, RuntimeError) as exc:
            d['ticket_sessions_failed'].append({'session_id': '', 'error': str(exc)})
        if item.sessions_raw:
            item.status_raw = _status([{'status': s['status']} for s in item.sessions_raw])
            dates = sorted(s['start_time'] for s in item.sessions_raw if s['start_time'])
            if dates:
                item.start_time_raw, item.end_time_raw = dates[0], dates[-1]
                # Some type-6 listings expose ticket selectors keyed by a
                # midnight anchor within a multi-day validity period. Timed
                # performances of the same project type keep their own dates.
                if (validity_start and validity_start[:10] < validity_end[:10]
                        and len(dates) == len(item.sessions_raw)
                        and all(t.endswith(' 00:00:00') and validity_start <= t < validity_end for t in dates)):
                    item.start_time_raw, item.end_time_raw = validity_start, validity_end
                    for session in item.sessions_raw:
                        session['end_time'] = validity_end
        d['errors'] = errors
        d['detail_complete'] = (
            bool(item.sessions_raw)
            and not errors
            and not d['ticket_sessions_failed']
            and d['ticket_sessions_fetched'] == d['ticket_sessions_requested']
        )
        return item
