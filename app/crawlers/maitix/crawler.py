"""麦座共用公开 API；源站 Origin/Referer 决定院线身份。"""
from __future__ import annotations

import math
import re
from collections.abc import AsyncIterator, Sequence
from datetime import datetime
from html.parser import HTMLParser
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from app.crawlers.public_http import PublicHttpCrawler, city_key
from app.models import RawShowItem, SourcePlatform
from app.utils.text import clean_text, html_to_text

_BEIJING = ZoneInfo('Asia/Shanghai')
_API = 'https://client.maitix.com'
_PROJECT_CITY_PATH = '/api/region/getProjectCityList'


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
        return number if math.isfinite(number) and number >= 0 else None
    except (ValueError, TypeError):
        return None


def _time(value: Any) -> str:
    number = _number(value)
    if not number:
        return ''
    max_year = datetime.now(_BEIJING).year + 10
    try:
        dt = datetime.fromtimestamp(number / 1000, _BEIJING)
    except (ValueError, OverflowError, OSError):
        return ''
    return dt.strftime('%Y-%m-%d %H:%M:%S') if 2000 <= dt.year <= max_year else ''


class _Images(HTMLParser):
    def __init__(self):
        super().__init__()
        self.urls: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == 'img':
            src = dict(attrs).get('src') or ''
            if src.startswith('//'):
                src = 'https:' + src
            if src.startswith(('https://', 'http://')) and src not in self.urls:
                self.urls.append(src)


def _state(sold_out: Any, sale_state: Any, button_state: Any = None) -> str:
    # Official web_intl/1.0.59 module 91589: NA saleState, CF buttonState.
    sale = str(sale_state)
    button = str(button_state)
    if sale == '4':
        return 'cancelled'
    if sale == '3' or button == '3':
        return 'off_sale'
    if sale == '1' or button == '1':
        return 'presale'
    if sold_out is True or button == '2':
        return 'sold_out'
    if sale == '2' or button in ('0', '5'):
        return 'onsale'
    return 'unknown'


def _tier(price: dict[str, Any], event: dict[str, Any]) -> dict[str, Any]:
    name = clean_text(str(price.get('priceName') or price.get('priceAlias') or ''))
    package = re.search(r'(\d+)\s*(?:张|人|位)', name)
    count = int(package.group(1)) if package else None
    if count is None:
        # The stated headcount precedes or follows 套票, or multiplies a face value（原价180*2）.
        named_count = re.search(r'([双两二三四五六七八九十])\s*(?:人|张|位)\s*套票'
                                r'|套票\s*([双两二三四五六七八九十])\s*(?:人|张|位)', name)
        numeral = next((g for g in named_count.groups() if g), '') if named_count else ''
        multiplier = re.search(r'[（(【]\s*(?:原价\s*)?\d+(?:\.\d+)?\s*[*×ｘ＊]\s*(\d+)\s*[）)】]', name)
        if numeral:
            count = 2 if numeral in '双两' else '零一二三四五六七八九十'.index(numeral)
        elif multiplier:
            count = int(multiplier.group(1))
    if package or '套票' in name or '家庭票' in name:
        kind = 'package'
    elif '学生' in name or price.get('priceClassify') == 2:
        kind = 'student'
    elif any(word in name for word in ('早鸟', '折', '会员', '优惠', '特惠')):
        kind = 'promotion'
    elif name:
        kind = 'standard'
    else:
        kind = 'unknown'
    event_status = _state(event.get('sellOut'), event.get('saleState'), event.get('buttonState'))
    if event_status == 'onsale':
        status = _state(price.get('sellOut'), event.get('saleState'), event.get('buttonState'))
    else:
        status = event_status
    value = _number(price.get('price'))
    original = _number(price.get('sourcePrice'))
    # sourcePrice=0 and marginCount/goodCount=0 are placeholders in public details.
    if not original:
        original = None
    instruction = name if kind in ('package', 'student', 'promotion') else ''
    if kind == 'package':
        instruction += '；金额为该套票标价，不折算为单人票价'
    return {
        'sku_id': str(price.get('priceId') or ''), 'name': name, 'price': value,
        'original_price': original, 'status': status, 'salable': status == 'onsale',
        'ticket_count': count, 'price_kind': kind,
        'raw': clean_text(f'{name} {price.get("price") or ""}'),
        'instruction': instruction,
    }


class MaitixCrawler(PublicHttpCrawler):
    """Nine site-specific crawlers share transport and parsing, never source identity."""

    origin: str
    default_city = '北京'

    @property
    def site_headers(self) -> dict[str, str]:
        return {
            'User-Agent': 'Mozilla/5.0', 'Accept': 'application/json',
            'Origin': self.origin, 'Referer': self.origin + '/',
            # Official web_intl/1.0.66 umi.js request interceptor sets Site="app" only inside
            # mini-program containers and the constant "m" in a browser. Responsive-template
            # tenants (bjyyt, bjetysjy) answer a request without it with code=200 and an empty
            # list or zero sessions; every other tenant returns identical data either way.
            'site': 'm',
        }

    def parse_item(self, record: dict[str, Any], detail: dict[str, Any] | None = None) -> RawShowItem:
        if not isinstance(record, dict) or not record.get('projectToken') or not record.get('projectName'):
            raise ValueError('麦座列表缺少 projectToken/projectName')
        data = detail if detail is not None else record
        source_id = str(record['projectToken'])
        sessions: list[dict[str, Any]] = []
        failed: list[str] = []
        requested = 0
        has_sessions = detail is not None and isinstance(detail.get('eventDetailList'), list)
        events = detail.get('eventDetailList', []) if has_sessions else []
        seen: set[str] = set()
        for index, event in enumerate(events):
            requested += 1
            if not isinstance(event, dict) or not event.get('eventToken'):
                failed.append(f'event[{index}]:missing_id')
                continue
            event_id = str(event['eventToken'])
            if event_id in seen:
                requested -= 1
                continue
            seen.add(event_id)
            prices = event.get('priceList')
            start = _time(event.get('showTime'))
            if not isinstance(prices, list) or not prices or not start or any(not isinstance(p, dict) for p in prices):
                failed.append(event_id)
            tiers = [_tier(p, event) for p in prices if isinstance(p, dict)] if isinstance(prices, list) else []
            if event_id not in failed and any(not t['sku_id'] or t['price'] is None for t in tiers):
                failed.append(event_id)
            sessions.append({
                'id': event_id, 'name': clean_text(str(event.get('eventCaption') or event.get('aliasName') or start)),
                'start_time': start, 'end_time': _time(event.get('showEndTime')),
                'status': _state(event.get('sellOut'), event.get('saleState'), event.get('buttonState')),
                'ticket_tiers': tiers,
            })
        description = html_to_text(str(data.get('projectDetail') or ''))
        images = _Images(); images.feed(str(data.get('projectDetail') or ''))
        poster = str(data.get('imgUrl') or record.get('imgUrl') or '')
        pictures = list(dict.fromkeys(([poster] if poster else []) + images.urls))
        city = city_key(data.get('cityName') or '') or city_key(record.get('cityName') or '') or self.default_city
        raw_detail = {
            'description': description, 'pictures': pictures,
            'detail_complete': has_sessions and bool(sessions) and not failed,
            'ticket_sessions_requested': requested,
            'ticket_sessions_fetched': requested - len(failed),
            'ticket_sessions_failed': failed,
            'lat': _number(data.get('latitude')), 'lng': _number(data.get('longitude')),
        }
        status = _state(data.get('sellOut'), data.get('saleState'), data.get('buttonState'))
        # Missing detail-level flags must not erase list evidence; full calendars
        # also allow all-sold-out or partially-on-sale projects to be classified.
        if status in ('onsale', 'unknown') and sessions:
            states = [session['status'] for session in sessions]
            if all(state == 'sold_out' for state in states):
                status = 'sold_out'
            elif 'onsale' in states:
                status = 'onsale'
        if status == 'unknown':
            status = _state(record.get('sellOut'), record.get('saleState'), record.get('buttonState'))
        return RawShowItem(
            source=self.source, source_id=source_id,
            url=f'{self.origin}/#/allEvents/detail?projectId={source_id}',
            title=str(data.get('projectName') or record['projectName']), city=city,
            venue_name=str(data.get('siteName') or record.get('siteName') or ''),
            venue_address=str(data.get('siteAddress') or record.get('siteAddress') or ''),
            category=str(record.get('projectTypeName') or ''), poster_url=poster,
            price_raw='-'.join(str(data[k]) for k in ('minPrice', 'maxPrice') if data.get(k) is not None),
            status_raw=status,
            start_time_raw=_time(data.get('startTime')), end_time_raw=_time(data.get('endTime')),
            sessions_raw=sessions,
            raw_payload={'from_api': True, 'record': record, 'source_detail': detail, 'detail': raw_detail},
        )

    async def _get_payload_data(self, client: httpx.AsyncClient, path: str, params: dict[str, Any]) -> Any:
        response = await self.request(client, 'GET', _API + path, params=params, headers=self.site_headers)
        payload = response.json()
        if not isinstance(payload, dict) or str(payload.get('code')) != '200':
            code = payload.get('code') if isinstance(payload, dict) else 'invalid'
            message = payload.get('msg') if isinstance(payload, dict) else ''
            raise RuntimeError(f'麦座接口 {path} 业务失败 code={code} {message or ""}')
        return payload.get('data')

    async def _get_data(self, client: httpx.AsyncClient, path: str, params: dict[str, Any]) -> dict:
        data = await self._get_payload_data(client, path, params)
        if not isinstance(data, dict):
            raise ValueError(f'麦座接口 {path} 缺少业务 data')
        return data

    async def list_project_cities(self, client: httpx.AsyncClient) -> list[tuple[str, str]]:
        """Read this storefront's published project cities, with their area IDs."""
        data = await self._get_payload_data(client, _PROJECT_CITY_PATH, {})
        if not isinstance(data, list):
            raise ValueError(f'麦座接口 {_PROJECT_CITY_PATH} 缺少城市列表 data')
        cities: dict[str, str] = {}
        for row in data:
            name = row.get('areaName') if isinstance(row, dict) else None
            city = city_key(name) if isinstance(name, str) else ''
            code = str(row.get('areaId') or '').strip() if isinstance(row, dict) else ''
            if not city or not re.fullmatch(r'[1-9][0-9]*', code):
                raise ValueError(f'麦座接口 {_PROJECT_CITY_PATH} 返回无效城市或 areaId')
            if cities.setdefault(city, code) != code:
                raise ValueError(f'麦座接口 {_PROJECT_CITY_PATH} 返回冲突的城市 ID：{city}')
        return list(cities.items())

    async def iter_list(self, client: httpx.AsyncClient, *, cities: Sequence[str], keywords: Sequence[str],
                        max_pages: int, category: str = '') -> AsyncIterator[RawShowItem]:
        if max_pages < 0:
            raise ValueError('max_pages 不能为负数')
        wanted_cities = {name for city in cities if (name := city_key(city))}
        filter_city = bool(wanted_cities) and not any(
            name.casefold() in {'all', '全国', '全部'} for name in wanted_cities
        )
        words = list(dict.fromkeys(k.strip() for k in keywords)) or ['']
        if '' in words:
            words = ['']
        seen: set[str] = set()
        for keyword in words:
            path = '/api/pro/language/projects' if keyword else '/api/pro/customizableProjects'
            page_no = 1
            fingerprints: set[tuple[str, ...]] = set()
            while not max_pages or page_no <= max_pages:
                params = dict(page=page_no, pageSize=12, projectClass='', city='', startTime='',
                              endTime='', projectName=keyword, areaId='', langType=1)
                data = await self._get_data(client, path, params)
                records = data.get('dataList')
                if not isinstance(records, list):
                    raise ValueError('麦座列表缺少 dataList')
                next_page = data.get('nextPage')
                raw_total = data.get('totalPage')
                total = (
                    int(raw_total)
                    if raw_total is not None and not isinstance(raw_total, bool)
                    else None
                )
                raw_total_count = (
                    data.get('totalCount') if 'totalCount' in data else data.get('total')
                )
                total_count = (
                    int(raw_total_count)
                    if raw_total_count is not None and not isinstance(raw_total_count, bool)
                    else None
                )
                if not records:
                    if (
                        next_page is True
                        or (total is not None and total > 0 and page_no <= total)
                        or (total_count is not None and (page_no - 1) * 12 < total_count)
                    ):
                        raise RuntimeError(
                            f'麦座分页异常（第 {page_no} 页为空但仍有未完成分页），拒绝报告为成功'
                        )
                    break
                parsed = [self.parse_item(r) for r in records]
                fingerprint = tuple(i.source_id for i in parsed)
                if fingerprint in fingerprints:
                    raise RuntimeError('麦座分页重复，拒绝将未完成分页报告为成功')
                fingerprints.add(fingerprint)
                for item in parsed:
                    if item.source_id in seen or (category and item.category != category):
                        continue
                    if filter_city and item.city not in wanted_cities:
                        continue
                    if keyword and keyword.casefold() not in item.title.casefold():
                        continue
                    seen.add(item.source_id)
                    yield item
                if next_page is False:
                    if total is not None and page_no < total:
                        raise RuntimeError(
                            f'麦座分页异常（第 {page_no}/{total} 页提前声明无下一页），拒绝报告为成功'
                        )
                    break
                if total is not None and page_no >= total:
                    if next_page is True:
                        raise RuntimeError(
                            f'麦座分页异常（第 {page_no}/{total} 页仍声明有下一页），拒绝报告为成功'
                        )
                    break
                if total is None and 'nextPage' not in data:
                    raise ValueError('麦座列表缺少分页终止信息')
                page_no += 1

    async def enrich(self, client: httpx.AsyncClient, item: RawShowItem) -> RawShowItem:
        detail = await self._get_data(client, '/api/pro/queryProjectDetail',
                                      {'projectToken': item.source_id, 'langType': 1})
        if str(detail.get('projectToken') or '') != item.source_id:
            raise ValueError('麦座详情项目标识与列表不符')
        return self.parse_item(item.raw_payload['record'], detail)


class BeijingRenyiCrawler(MaitixCrawler):
    source = SourcePlatform.BJRY
    origin = 'https://piao.bjry.com'


class ChangAnCrawler(MaitixCrawler):
    source = SourcePlatform.CADXY
    origin = 'https://www.cadxy.cn'


class JixiangCrawler(MaitixCrawler):
    source = SourcePlatform.BJJXXYS
    origin = 'https://bjjxxys.maitix.com'


class MeilanfangCrawler(MaitixCrawler):
    source = SourcePlatform.BJMLFDJY
    origin = 'https://www.bjmlfdjy.cn'


class ChinaOperaCrawler(MaitixCrawler):
    source = SourcePlatform.CHINAOPERA
    origin = 'https://www.chinaopera.org.cn'


class BeijingConcertHallCrawler(MaitixCrawler):
    source = SourcePlatform.BJYYT
    origin = 'https://bjyyt.maitix.com'


class ChinaPuppetCrawler(MaitixCrawler):
    source = SourcePlatform.ZGMOYS
    origin = 'https://zgmoys.maitix.com'


class BeijingChildrenArtCrawler(MaitixCrawler):
    source = SourcePlatform.BJETYSJY
    origin = 'https://bjetysjy.maitix.com'


class BeijingRenminCrawler(MaitixCrawler):
    source = SourcePlatform.BJRMJC
    origin = 'https://bjrmjc.maitix.com'
