"""China National Theatre for Children box office (eryi.cntc.org.cn): anonymous JSON API.

Sale states mirror the official ShowDetailView chunk: a session with saleflag 2 is
labelled （演出取消）and only saleable 1 is selectable; a price chip with soldoutflag
other than 2 is labelled （售罄）; the project button reads 未开票 / 已结束 / 已取消 /
已售罄 before it offers a purchase.
"""
from __future__ import annotations

import math
import re
from datetime import datetime
from html.parser import HTMLParser
from zoneinfo import ZoneInfo

import httpx

from app.crawlers.public_http import PublicHttpCrawler, city_key
from app.models import RawShowItem, SourcePlatform
from app.utils.text import clean_text, html_to_text

BASE = 'https://eryi.cntc.org.cn'
# Official tenant chunk: eryi => groupcode 7205. Its request interceptor adds
# vchannel/version/language and an empty membercode/token for anonymous visitors;
# without them the gateway answers code 14001 请求来源不合法 with an HTTP 200.
GROUP_CODE = '7205'
THEATRE_CITY = '北京'
_BEIJING = ZoneInfo('Asia/Shanghai')
_FACE_VALUE = re.compile(r'\s*(\d+(?:\.\d+)?)\s*(?:元|$)')
_PRICE_CONTEXT = {'priCodeDig': '', 'priActId': ''}


def _number(value):
    try:
        number = float(value)
        return number if math.isfinite(number) and number >= 0 and not isinstance(value, bool) else None
    except (ValueError, TypeError):
        return None


def _time(value):
    text = str(value or '').strip()
    max_year = datetime.now(_BEIJING).year + 10
    for fmt in ('%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M'):
        try:
            parsed = datetime.strptime(text, fmt)
        except ValueError:
            continue
        return parsed.strftime('%Y-%m-%d %H:%M:%S') if 2000 <= parsed.year <= max_year else ''
    return ''


def _session_status(feature, now):
    # Anything but saleable 1 is greyed out, and only a cancelled session gets a label.
    if str(feature.get('saleflag')) == '2':
        return 'cancelled'
    if str(feature.get('saleable')) == '1':
        return 'onsale'
    closed = _time(feature.get('closetime'))
    return 'off_sale' if closed and closed < now else 'unknown'


def _project_status(project, sessions):
    # 未开票 and 已结束 come first. Reservation (saleflag 2) still reports what its
    # sessions say, and a project without a published session shows 暂无票价.
    saleflag = str(project.get('saleflag'))
    if saleflag == '0':
        return 'presale'
    if saleflag == '4':
        return 'ended'
    if sessions and all(s['status'] == 'cancelled' for s in sessions):
        return 'cancelled'
    if (sessions and not any(s['status'] == 'onsale' for s in sessions)) or str(project.get('showSoldOutFlag')) == '1':
        return 'sold_out'
    return 'onsale' if sessions else 'unknown'


def _instruction(kind, name, price, policies):
    if kind == 'package':
        return f'{name}；金额为该套票标价，不折算为单人票价'
    if policies and price is not None:
        # sellprice is the best rung only: the page offers each rung by quantity.
        ladder = []
        for policy in policies:
            unit = policy.get('discountPrice')
            ladder.append(f"{policy.get('limitName') or ''}{policy.get('discountName') or ''}"
                          + (f'（单价{unit}元）' if unit not in (None, '') else ''))
        return f'优惠价{price:.2f}元需满足：' + '；'.join(ladder)
    return name if kind in ('student', 'promotion') else ''


class _Images(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.urls = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        src = dict(attrs).get('src') or ''
        if src.startswith('//'):
            src = 'https:' + src
        if tag == 'img' and src.startswith(('http://', 'https://')) and src not in self.urls:
            self.urls.append(src)


class CntcCrawler(PublicHttpCrawler):
    source = SourcePlatform.CNTC
    page_size = 20

    @property
    def site_headers(self):
        return {'User-Agent': 'Mozilla/5.0', 'Accept': 'application/json, text/plain, */*',
                'Referer': BASE + '/', 'vchannel': 'pc', 'version': '2.0.0', 'groupcode': GROUP_CODE,
                'membercode': '', 'token': '', 'language': 'zh'}

    async def _get(self, client, path, params):
        response = await self.request(client, 'GET', BASE + path, params=params, headers=self.site_headers)
        payload = response.json()
        if not isinstance(payload, dict) or str(payload.get('code')) != '0':
            code = payload.get('code') if isinstance(payload, dict) else 'invalid'
            message = payload.get('msg') if isinstance(payload, dict) else ''
            raise RuntimeError(f'儿艺票务接口 {path} 业务失败 code={code} {message or ""}')
        return payload.get('data')

    async def _iter_records(self, client, *, keyword, max_pages):
        page, fingerprints = 1, set()
        while not max_pages or page <= max_pages:
            data = await self._get(client, '/api/project/projectPage',
                                   dict(page=page, size=self.page_size, sort=1, typename='', prodatetime='',
                                        proname=keyword, protype='', theatercode=''))
            if not isinstance(data, dict) or not isinstance(data.get('records'), list):
                raise ValueError('儿艺票务列表缺少 records')
            records = data['records']
            raw_pages = data.get('pages')
            try:
                pages = int(raw_pages) if raw_pages is not None and not isinstance(raw_pages, bool) else None
            except ValueError:
                pages = None
            if pages is None:
                raise ValueError('儿艺票务列表缺少分页终止信息')
            # total also counts rows the storefront filters out; pages and records are what it shows.
            if not records:
                if page < pages:
                    raise RuntimeError(f'儿艺票务分页异常（第 {page} 页为空但声明共 {pages} 页），拒绝报告为成功')
                break
            fingerprint = tuple(str(r.get('procode')) for r in records)
            if fingerprint in fingerprints:
                raise RuntimeError('儿艺票务分页重复，拒绝将未完成分页报告为成功')
            fingerprints.add(fingerprint)
            for record in records:
                yield record
            if page >= pages:
                break
            page += 1

    @staticmethod
    def parse_record(record):
        if not isinstance(record, dict) or not record.get('procode') or not record.get('proname'):
            raise ValueError('儿艺票务列表缺少 procode/proname')
        saleflag = str(record.get('saleflag'))
        if saleflag == '0':
            status = 'presale'
        elif saleflag == '4':
            status = 'ended'
        else:
            status = 'sold_out' if str(record.get('showSoldOutFlag')) == '1' else 'onsale'
        return RawShowItem(
            source=SourcePlatform.CNTC, source_id=str(record['procode']),
            url=f"{BASE}/#/showDetail?code={record['procode']}&appselltype={record.get('appselltype') or 1}",
            title=str(record['proname']), city=city_key(record.get('cityname') or '') or THEATRE_CITY,
            venue_name=str(record.get('theatername') or ''), category=str(record.get('typename') or ''),
            poster_url=str(record.get('poster') or ''), price_raw=str(record.get('minsellprice') or ''),
            status_raw=status,
            raw_payload={'from_api': True, 'record': record, 'detail': {'detail_complete': False}},
        )

    async def iter_list(self, client, *, cities, keywords, max_pages, category):
        if max_pages < 0:
            raise ValueError('max_pages 不能为负数')
        if cities and not any(city_key(c).lower() in {THEATRE_CITY, '全国', '全部', 'all'} for c in cities):
            return
        seen = set()
        for keyword in dict.fromkeys(k.strip() for k in keywords) or ['']:
            async for record in self._iter_records(client, keyword=keyword, max_pages=max_pages):
                item = self.parse_record(record)
                if item.source_id in seen or (category and item.category != category):
                    continue
                if keyword and keyword.casefold() not in item.title.casefold():
                    continue
                seen.add(item.source_id)
                yield item

    async def list_project_cities(self, client):
        """Only this theatre is sold here; read the city from every published project."""
        names = set()
        async for record in self._iter_records(client, keyword='', max_pages=0):
            raw_name = record.get('cityname')
            name = city_key(raw_name) if isinstance(raw_name, str) else ''
            if not name:
                raise RuntimeError('儿艺票务项目城市缺失')
            names.add(name)
        return [(name, '') for name in sorted(names)]

    @staticmethod
    def _tier(raw, session_status):
        pack = 'pakcode' in raw or 'packcnt' in raw
        name = clean_text(str((raw.get('pakname') if pack else raw.get('pricename')) or ''))
        price = _number(raw.get('paksellprice') if pack else raw.get('sellprice'))
        face = _FACE_VALUE.match(name)
        original = float(face.group(1)) if face and price is not None and float(face.group(1)) > price else None
        policies = [p for p in raw.get('pricePolicys') or [] if isinstance(p, dict)]
        count = _number(raw.get('packcnt')) if pack else None
        count = int(count) if count is not None and count >= 1 and count.is_integer() else None
        if pack or '套票' in name:
            kind = 'package'
        elif '学生' in name:
            kind = 'student'
        elif policies or re.search(r'折|优惠|特惠', name):
            kind = 'promotion'
        else:
            kind = 'standard' if name else 'unknown'
        if session_status != 'onsale':
            status = session_status
        elif str(raw.get('soldoutflag')) != '2':
            status = 'sold_out'
        elif str(raw.get('saleable')) == '1':
            status = 'onsale'
        else:
            status = 'off_sale'
        return {
            'sku_id': str((raw.get('pakcode') if pack else raw.get('pricecode')) or ''), 'name': name, 'price': price,
            'original_price': original, 'status': status, 'salable': status == 'onsale',
            'ticket_count': count, 'price_kind': kind,
            'raw': clean_text(f'{name} {price if price is not None else ""}'),
            'instruction': _instruction(kind, name, price, policies), 'source_record': raw,
        }

    async def enrich(self, client, item):
        d = item.raw_payload.setdefault('detail', {})
        d.update(description='', pictures=[], detail_complete=False, ticket_sessions_requested=0,
                 ticket_sessions_fetched=0, ticket_sessions_failed=[])
        info = await self._get(client, '/api/project/projectInfo',
                               {'procode': item.source_id, 'membercode': '', **_PRICE_CONTEXT})
        project = info.get('project') if isinstance(info, dict) else None
        if not isinstance(project, dict) or str(project.get('procode')) != item.source_id:
            raise ValueError('儿艺票务详情项目标识与列表不符')
        theater = info.get('theater') if isinstance(info.get('theater'), dict) else {}
        prodetails = str(project.get('prodetails') or '')
        # 演出详情 is often a poster image alone; the notices carry the readable text.
        sections = [(title, html_to_text(str(project.get(field) or ''))) for field, title in
                    (('prodetails', ''), ('notice', '入场须知'), ('ticketnotice', '购票说明'))]
        d.update(source_detail=info,
                 description='\n\n'.join(f'{title}\n{text}' if title else text for title, text in sections if text),
                 pictures=_Images(prodetails).urls, lat=_number(theater.get('latitude')),
                 lng=_number(theater.get('longitude')), app_only=str(project.get('apponlyshow')) == '1')
        item.title = str(project.get('proname') or item.title)
        item.venue_name = str(theater.get('theatername') or item.venue_name)
        item.venue_address = str(theater.get('address') or '')
        item.poster_url = str(project.get('poster') or item.poster_url)
        features = await self._get(client, '/api/project/featurelist',
                                   {'procode': item.source_id, 'date': '', **_PRICE_CONTEXT})
        if not isinstance(features, list):
            raise ValueError('儿艺票务场次列表缺失')
        # Enrichment can be retried; replace rather than append duplicate sessions.
        item.sessions_raw = []
        d['ticket_sessions_requested'] = len(features)
        now = datetime.now(_BEIJING).strftime('%Y-%m-%d %H:%M:%S')
        for feature in features:
            session = {'id': '', 'name': '', 'start_time': '', 'end_time': '', 'status': 'unknown', 'ticket_tiers': []}
            item.sessions_raw.append(session)
            if not isinstance(feature, dict):
                d['ticket_sessions_failed'].append({'session_id': '', 'error': 'invalid session record'})
                continue
            sid = str(feature.get('featurecode') or '').strip()
            start = _time(feature.get('begtime'))
            session.update(id=sid, name=str(feature.get('featurename') or start), start_time=start,
                           end_time=_time(feature.get('endtime')), status=_session_status(feature, now))
            failures = []
            if not sid:
                failures.append('featurecode missing')
            if not start:
                failures.append('begtime missing or invalid')
            if sid:
                try:
                    data = await self._get(client, '/api/project/pricelist',
                                           {'procode': item.source_id, 'featurecode': sid, **_PRICE_CONTEXT})
                    packs = data.get('packlist') or [] if isinstance(data, dict) else None
                    if (not isinstance(data, dict) or not isinstance(data.get('pricelist'), list)
                            or not isinstance(packs, list)):
                        raise RuntimeError('pricelist missing')
                    raw_tiers = [t for t in [*data['pricelist'], *packs] if isinstance(t, dict)]
                    session['ticket_tiers'] = [self._tier(t, session['status']) for t in raw_tiers]
                    if (not session['ticket_tiers'] or len(session['ticket_tiers']) != len(raw_tiers)
                            or any(not t['sku_id'] or t['price'] is None for t in session['ticket_tiers'])):
                        failures.append('ticket tier id or price malformed')
                except (httpx.HTTPError, ValueError, TypeError, KeyError, RuntimeError) as exc:
                    failures.append(f'pricelist: {exc}')
            if failures:
                d['ticket_sessions_failed'].append({'session_id': sid, 'error': '; '.join(failures)})
            else:
                d['ticket_sessions_fetched'] += 1
        item.status_raw = _project_status(project, item.sessions_raw)
        starts = [s['start_time'] for s in item.sessions_raw if s['start_time']]
        ends = [s['end_time'] for s in item.sessions_raw if s['end_time']]
        if starts:
            item.start_time_raw = min(starts)
        if ends:
            item.end_time_raw = max(ends)
        d['detail_complete'] = (bool(item.sessions_raw) and not d['ticket_sessions_failed']
                                and d['ticket_sessions_fetched'] == d['ticket_sessions_requested'])
        return item
