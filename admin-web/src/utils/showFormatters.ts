/** 与桌面端 ShowsView（desktop/src/views/shows_view.rs & source_catalog.rs）保持一致的字段计算、票档格式化与列配置。 */

import dayjs from 'dayjs';
import type { ShowChannelOffer, ShowLicenseAdmin, ShowRecord, ShowTicketTier } from '@/api/shows';
import { SOURCE_LABELS } from './labels';

export const PUBLIC_SOURCES = new Set([
  'ncpa',
  'bjry',
  'cadxy',
  'bjjxxys',
  'bjmlfdjy',
  'chinaopera',
  'fcchbj',
  'poly',
  'daeyes',
  'tqpac',
  'bjyyt',
  'zgmoys',
  'bjetysjy',
  'cntc',
  'bjrmjc',
  'mahua',
  'ailehui',
  'tongminghu',
]);

export const PRICE_UNAVAILABLE_TEXT = '该渠道不支持购买';
export const PRICE_PENDING_TEXT = '票价待公布';

const WEEKDAYS = ['星期日', '星期一', '星期二', '星期三', '星期四', '星期五', '星期六'];

export interface ShowColumnDef {
  key: string;
  title: string;
  width: number;
  defaultVisible: boolean;
  sorterField?: string;
}

export const SHOW_TABLE_COLUMNS: ShowColumnDef[] = [
  { key: 'id', title: 'id', width: 156, defaultVisible: true },
  { key: 'seq', title: '序号', width: 64, defaultVisible: true },
  { key: 'poster', title: '海报', width: 68, defaultVisible: true },
  { key: 'source', title: '来源平台', width: 156, defaultVisible: true },
  { key: 'city', title: '城市', width: 82, defaultVisible: true },
  { key: 'venue_name', title: '原始剧场', width: 172, defaultVisible: true },
  { key: 'norm_venue', title: '规范剧场', width: 152, defaultVisible: true },
  { key: 'venue_complex', title: '场馆综合体', width: 130, defaultVisible: true },
  { key: 'venue_seats', title: '场馆座位数', width: 104, defaultVisible: true },
  { key: 'district', title: '所在区', width: 88, defaultVisible: true },
  { key: 'venue_type', title: '场馆类型（新标准）', width: 148, defaultVisible: true },
  { key: 'area_code', title: '区号', width: 72, defaultVisible: true },
  { key: 'yanyi_cluster', title: '演艺集聚区', width: 116, defaultVisible: true },
  { key: 'title', title: '原名称', width: 280, defaultVisible: true },
  { key: 'norm_title', title: '规范剧目名称', width: 192, defaultVisible: true },
  { key: 'start_time', title: '演出时间', width: 152, defaultVisible: true, sorterField: 'start_time' },
  { key: 'year', title: '年份', width: 66, defaultVisible: true },
  { key: 'month', title: '月份', width: 60, defaultVisible: true },
  { key: 'quarter', title: '季度', width: 64, defaultVisible: true },
  { key: 'day', title: '日', width: 56, defaultVisible: true },
  { key: 'weekday', title: '星期', width: 76, defaultVisible: true },
  { key: 'holiday', title: '节假日', width: 88, defaultVisible: true },
  { key: 'troupe', title: '演出团体', width: 148, defaultVisible: true },
  { key: 'group_city', title: '团体城市', width: 90, defaultVisible: true },
  { key: 'hk_mo_tw', title: '港澳台', width: 76, defaultVisible: true },
  { key: 'organizer', title: '主办方名称', width: 148, defaultVisible: true },
  { key: 'organizer_city', title: '主办方城市', width: 96, defaultVisible: true },
  { key: 'category', title: '演出大类', width: 108, defaultVisible: true },
  { key: 'subcategory', title: '演出二级分类', width: 120, defaultVisible: true },
  { key: 'sub_sub_category', title: '演出三级分类', width: 120, defaultVisible: true },
  { key: 'yanyi_capital_cat', title: '演艺之都分类', width: 120, defaultVisible: true },
  { key: 'cat_order', title: '类型顺序', width: 88, defaultVisible: true },
  { key: 'session_count', title: '场次', width: 68, defaultVisible: true },
  { key: 'status', title: '状态', width: 96, defaultVisible: true },
  { key: 'troupe_attr', title: '院团属性', width: 96, defaultVisible: true },
  { key: 'performers', title: '演员', width: 152, defaultVisible: true },
  { key: 'price', title: '票价档', width: 176, defaultVisible: true, sorterField: 'min_price' },
  { key: 'url', title: 'url', width: 112, defaultVisible: true },
  { key: 'last_admin', title: '关联管理员', width: 156, defaultVisible: true },
  { key: 'crawled_at', title: '采集日期', width: 152, defaultVisible: false, sorterField: 'crawled_at' },
  {
    key: 'last_confirmed_at',
    title: '最近确认时间',
    width: 152,
    defaultVisible: true,
    sorterField: 'last_confirmed_at',
  },
  { key: 'actions', title: '操作', width: 216, defaultVisible: true },
];

const COLUMNS_STORAGE_KEY = 'daxi_admin_shows_columns_v2';

export function formatLicenseAdmin(admin?: ShowLicenseAdmin | null): string {
  if (!admin?.username) return '';
  return admin.real_name ? `${admin.username}（${admin.real_name}）` : admin.username;
}

export function defaultVisibleColumnsMap(): Record<string, boolean> {
  const out: Record<string, boolean> = {};
  for (const c of SHOW_TABLE_COLUMNS) {
    out[c.key] = c.defaultVisible;
  }
  return out;
}

export function loadVisibleColumnsMap(): Record<string, boolean> {
  const base = defaultVisibleColumnsMap();
  try {
    const raw = localStorage.getItem(COLUMNS_STORAGE_KEY);
    if (!raw) return base;
    const parsed = JSON.parse(raw) as Record<string, unknown>;
    if (!parsed || typeof parsed !== 'object') return base;
    for (const c of SHOW_TABLE_COLUMNS) {
      if (typeof parsed[c.key] === 'boolean') {
        base[c.key] = parsed[c.key] as boolean;
      }
    }
  } catch {
    // ignore storage errors
  }
  return base;
}

export function saveVisibleColumnsMap(map: Record<string, boolean>): void {
  try {
    localStorage.setItem(COLUMNS_STORAGE_KEY, JSON.stringify(map));
  } catch {
    // ignore storage errors
  }
}

export interface DatePresetItem {
  key: string;
  label: string;
  days?: number;
  months?: number;
}

export const SHOW_DATE_PRESETS: DatePresetItem[] = [
  { key: 'today', label: '今天', days: 1 },
  { key: '7d', label: '近 7 天', days: 7 },
  { key: '30d', label: '近 30 天', days: 30 },
  { key: '3m', label: '近 3 个月', months: 3 },
  { key: '6m', label: '近半年', months: 6 },
  { key: '1y', label: '近一年', months: 12 },
  { key: '2y', label: '近两年', months: 24 },
];

export function todayDateString(): string {
  return dayjs().format('YYYY-MM-DD');
}

export function computeDatePresetRange(preset: DatePresetItem): [string, string] {
  const today = dayjs();
  const start = preset.months
    ? today.subtract(preset.months, 'month')
    : today.subtract(Math.max(0, (preset.days || 1) - 1), 'day');
  return [start.format('YYYY-MM-DD'), today.format('YYYY-MM-DD')];
}

export function sourceLabel(source?: string | null): string {
  const key = (source || '').trim().toLowerCase();
  if (!key) return '未知来源';
  return SOURCE_LABELS[key] || source!.trim();
}

export function extraStr(row: ShowRecord, key: string): string {
  const val = row.extras?.[key];
  if (typeof val === 'string') return val;
  if (typeof val === 'number' || typeof val === 'boolean') return String(val);
  return '';
}

export function extraBool(row: ShowRecord, key: string): boolean {
  return row.extras?.[key] === true;
}

export function extraStringList(row: ShowRecord, key: string): string[] {
  const val = row.extras?.[key];
  if (!Array.isArray(val)) return [];
  return val
    .filter((v): v is string => typeof v === 'string')
    .map((s) => s.trim())
    .filter(Boolean);
}

/** 海报 URL 清洗：处理大麦双拼 URL 与协议相对地址。 */
export function cleanPosterUrl(url?: string | null): string {
  let s = (url || '').trim();
  if (!s) return '';
  const lastHttp = s.lastIndexOf('http://');
  const lastHttps = s.lastIndexOf('https://');
  const idx = Math.max(lastHttp, lastHttps);
  if (idx > 0) {
    s = s.slice(idx);
  }
  if (s.startsWith('//')) {
    s = `https:${s}`;
  }
  return s;
}

export function cleanText(val?: string | null): string {
  if (!val) return '';
  return val
    .replace(/<[^>]*>/g, ' ')
    .replace(/&nbsp;/gi, ' ')
    .replace(/&amp;/gi, '&')
    .replace(/&lt;/gi, '<')
    .replace(/&gt;/gi, '>')
    .replace(/&quot;/gi, '"')
    .replace(/&#39;|&apos;/gi, "'")
    .replace(/&#(\d+);/g, (_, code: string) => {
      const n = Number(code);
      return Number.isFinite(n) ? String.fromCodePoint(n) : '';
    })
    .replace(/[\u00A0\s]+/g, ' ')
    .trim();
}

export function normalizeTitle(title?: string | null): string {
  const s = title || '';
  const matched = s.match(/《[^》]+》/);
  return matched ? matched[0] : s;
}

export function formatArtists(artists?: string[]): string {
  if (!Array.isArray(artists)) return '';
  return artists
    .map((a) => String(a || '').trim().replace(/^艺人[：:]\s*/, '').trim())
    .filter(Boolean)
    .join('、');
}

export function formatPerformers(row: ShowRecord): string {
  const list = extraStringList(row, 'performers');
  if (list.length > 0) return list.join('、');
  return formatArtists(row.artists);
}

export function fmtPriceNumber(value: number): string {
  if (!Number.isFinite(value)) return '';
  return Number.isInteger(value) ? String(value) : String(value);
}

export function isSessionPriceMissing(row: ShowRecord): boolean {
  if (extraBool(row, 'price_edited')) return false;
  if (extraBool(row, 'session_price_missing')) return true;
  const sessions = row.sessions || [];
  if (sessions.length === 0) return false;
  const hasTierPrice = sessions.some((s) =>
    (s.ticket_tiers || []).some((t) => typeof t.price === 'number' && Number.isFinite(t.price)),
  );
  if (hasTierPrice) return false;
  const src = (row.source || '').trim().toLowerCase();
  return PUBLIC_SOURCES.has(src) || extraBool(row, 'has_explicit_sessions');
}

export function formatPriceLadder(row: ShowRecord): string {
  if (extraBool(row, 'price_edited') && row.price) {
    const a = row.price.min_price;
    const b = row.price.max_price;
    if (a != null && b != null && a !== b) {
      return `${fmtPriceNumber(a)}|${fmtPriceNumber(b)}`;
    }
    if (a != null) return fmtPriceNumber(a);
    if (b != null) return fmtPriceNumber(b);
    return row.price.raw || '';
  }

  const rawDirect = (row.price?.raw || '').trim();
  if (rawDirect === PRICE_UNAVAILABLE_TEXT || extraBool(row, 'price_unavailable')) {
    return PRICE_UNAVAILABLE_TEXT;
  }
  if (extraStr(row, 'price_raw').trim() === PRICE_UNAVAILABLE_TEXT) {
    return PRICE_UNAVAILABLE_TEXT;
  }

  const seenCents = new Set<number>();
  const vals: number[] = [];
  for (const s of row.sessions || []) {
    for (const t of s.ticket_tiers || []) {
      if (typeof t.price === 'number' && Number.isFinite(t.price)) {
        const key = Math.round(t.price * 100);
        if (!seenCents.has(key)) {
          seenCents.add(key);
          vals.push(t.price);
        }
      }
    }
  }
  if (vals.length > 0) {
    vals.sort((x, y) => x - y);
    return vals.map(fmtPriceNumber).join('|');
  }
  if (isSessionPriceMissing(row)) {
    return PRICE_PENDING_TEXT;
  }

  const raw = rawDirect || extraStr(row, 'price_ladder').trim();
  if (raw === PRICE_UNAVAILABLE_TEXT) return PRICE_UNAVAILABLE_TEXT;
  if (raw.includes('|')) return raw;

  if (row.price) {
    const { min_price: min, max_price: max } = row.price;
    if (min != null && max != null && Number.isFinite(min) && Number.isFinite(max)) {
      return Math.abs(min - max) < 1e-9
        ? fmtPriceNumber(min)
        : `${fmtPriceNumber(min)}|${fmtPriceNumber(max)}`;
    }
    if (min != null && Number.isFinite(min)) return fmtPriceNumber(min);
  }
  return raw;
}

export interface PriceChip {
  text: string;
  tag: string;
  isSoldout: boolean;
  isHui: boolean;
  raw: boolean;
}

function formatSingleChip(val: string): PriceChip | null {
  let text = val.trim();
  if (!text) return null;
  let tag = '';
  let isSoldout = false;
  let isHui = false;

  if (text.includes('缺货') || text.includes('无票')) {
    tag = '缺货登记';
    isSoldout = true;
    text = text.replace(/缺货登记|缺货|无票/g, '').trim();
  } else if (text.includes('惠') || text.includes('早鸟')) {
    tag = '惠';
    isHui = true;
    text = text.replace(/早鸟|惠/g, '').trim();
  }

  const numStr = text.replace(/[^0-9.]/g, '');
  const num = numStr ? Number(numStr) : Number.NaN;
  if (numStr && Number.isFinite(num)) {
    text = Number.isInteger(num) ? `${num}元` : `${num.toFixed(1)}元`;
  } else if (!text.includes('元') && text) {
    text = `${text}元`;
  }
  return { text, tag, isSoldout, isHui, raw: false };
}

export function parsePriceChips(priceVal?: string | null): PriceChip[] {
  const trimmed = (priceVal || '').trim();
  if (trimmed === PRICE_UNAVAILABLE_TEXT) {
    return [{ text: PRICE_UNAVAILABLE_TEXT, tag: '', isSoldout: false, isHui: false, raw: true }];
  }
  if (trimmed === PRICE_PENDING_TEXT) {
    return [{ text: PRICE_PENDING_TEXT, tag: '', isSoldout: false, isHui: false, raw: true }];
  }
  if (!trimmed || trimmed === 'null' || trimmed === 'undefined') {
    return [{ text: '暂无票价数据', tag: '', isSoldout: false, isHui: false, raw: true }];
  }
  if (trimmed.includes('|')) {
    const pipePart = trimmed.split('/').find((p) => p.includes('|')) || trimmed;
    const list = pipePart
      .split('|')
      .map(formatSingleChip)
      .filter((c): c is PriceChip => c !== null);
    return list.length > 0
      ? list
      : [{ text: trimmed, tag: '', isSoldout: false, isHui: false, raw: true }];
  }
  if (trimmed.startsWith('CNY')) {
    return [{ text: trimmed, tag: '', isSoldout: false, isHui: false, raw: true }];
  }
  const list = trimmed
    .split(/[\/,、;\s]+/)
    .map(formatSingleChip)
    .filter((c): c is PriceChip => c !== null);
  return list.length > 0
    ? list
    : [{ text: trimmed, tag: '', isSoldout: false, isHui: false, raw: true }];
}

export interface TicketPresentation {
  statusLabel: string;
  kindLabel: string;
  countLabel: string;
  priceLabel: string;
}

export function ticketView(tier: ShowTicketTier): TicketPresentation {
  const statusMap: Record<string, string> = {
    onsale: '在售',
    sold_out: '已售罄',
    presale: '预售',
    off_sale: '停售',
  };
  const kindMap: Record<string, string> = {
    standard: '标准票',
    student: '学生票',
    package: '套票',
    promotion: '优惠票',
  };
  const statusLabel =
    statusMap[tier.status || ''] ||
    (tier.available === false ? '已售罄' : tier.available === true ? '在售' : '状态待确认');
  const kindLabel = kindMap[tier.price_kind || ''] || '票档';
  const countLabel =
    typeof tier.ticket_count === 'number' && tier.ticket_count > 1
      ? `套票含 ${tier.ticket_count} 张`
      : tier.ticket_count === 1
        ? '单张票'
        : '';
  const priceLabel =
    typeof tier.price === 'number' && Number.isFinite(tier.price)
      ? `¥${fmtPriceNumber(tier.price)}`
      : '票价待确认';
  return { statusLabel, kindLabel, countLabel, priceLabel };
}

export function otherChannelOffers(row: ShowRecord): ShowChannelOffer[] {
  const source = row.source || '';
  const id = row.id || row.source_id || '';
  return (row.channel_offers || []).filter((offer) => {
    const offerId = offer.id || offer.source_id || '';
    return offer.source !== source || offerId !== id;
  });
}

export function formatShowTime(raw?: string | null): string {
  const t = (raw || '').trim();
  if (!t) return '';
  const replaced = t.replace('T', ' ');
  return replaced.length >= 16 ? replaced.slice(0, 16) : replaced;
}

/** 后端 naive UTC ISO 字符串 → 浏览器本地时间 YYYY-MM-DD HH:mm。 */
export function formatUtcToLocal(raw?: string | null): string {
  const t = (raw || '').trim();
  if (!t) return '';
  const hasZone = /[zZ]$|[+-]\d{2}:?\d{2}$/.test(t);
  const normalized = t.replace(' ', 'T');
  const parsed = dayjs(hasZone ? normalized : `${normalized}Z`);
  if (parsed.isValid()) {
    return parsed.format('YYYY-MM-DD HH:mm');
  }
  return formatShowTime(t);
}

export interface DerivedDateParts {
  year: string;
  month: string;
  quarter: string;
  day: string;
  weekday: string;
}

export function parseShowDateParts(raw?: string | null): DerivedDateParts {
  const t = (raw || '').trim();
  if (!t) {
    return { year: '', month: '', quarter: '', day: '', weekday: '' };
  }
  const match = t.match(/^(\d{4})-(\d{2})-(\d{2})/);
  if (!match) {
    return { year: '', month: '', quarter: '', day: '', weekday: '' };
  }
  const y = Number(match[1]);
  const m = Number(match[2]);
  const d = Number(match[3]);
  const dateObj = new Date(y, m - 1, d);
  if (Number.isNaN(dateObj.getTime())) {
    return { year: '', month: '', quarter: '', day: '', weekday: '' };
  }
  return {
    year: String(y),
    month: String(m),
    quarter: `Q${Math.floor((m - 1) / 3) + 1}`,
    day: String(d),
    weekday: WEEKDAYS[dateObj.getDay()] || '',
  };
}

export function getShowCellValue(row: ShowRecord, key: string, seqNumber: number): string {
  const dt = parseShowDateParts(row.start_time);
  switch (key) {
    case 'id':
      return row.id || '';
    case 'seq':
      return String(seqNumber);
    case 'source':
      return sourceLabel(row.source);
    case 'city':
      return row.venue?.city || '';
    case 'venue_name':
      return row.venue?.name || '';
    case 'norm_venue':
      return extraStr(row, 'norm_venue') || row.venue?.name || '';
    case 'venue_complex':
      return extraStr(row, 'venue_complex');
    case 'venue_seats':
      return extraStr(row, 'venue_seats');
    case 'district':
      return extraStr(row, 'district');
    case 'venue_type':
      return extraStr(row, 'venue_type');
    case 'area_code':
      return extraStr(row, 'area_code');
    case 'yanyi_cluster':
      return extraStr(row, 'yanyi_cluster');
    case 'title':
      return row.title || '';
    case 'norm_title':
      return extraStr(row, 'norm_title') || normalizeTitle(row.title);
    case 'start_time':
      return formatShowTime(row.start_time);
    case 'year':
      return dt.year;
    case 'month':
      return dt.month;
    case 'quarter':
      return dt.quarter;
    case 'day':
      return dt.day;
    case 'weekday':
      return dt.weekday;
    case 'holiday':
      return extraStr(row, 'holiday') || row.holiday || '';
    case 'troupe':
      return extraStr(row, 'troupe') || row.artists?.[0] || '';
    case 'group_city':
      return extraStr(row, 'group_city') || row.venue?.city || '';
    case 'hk_mo_tw':
      return extraStr(row, 'hk_mo_tw');
    case 'organizer':
      return extraStr(row, 'organizer');
    case 'organizer_city':
      return extraStr(row, 'organizer_city') || row.venue?.city || '';
    case 'category':
      return row.category || '';
    case 'subcategory':
      return extraStr(row, 'subcategory');
    case 'sub_sub_category':
      return extraStr(row, 'sub_sub_category');
    case 'yanyi_capital_cat':
      return extraStr(row, 'yanyi_capital_cat');
    case 'cat_order':
      return extraStr(row, 'cat_order');
    case 'session_count':
      return String(row.sessions?.length || 0);
    case 'status':
      return row.perf_state || '';
    case 'troupe_attr':
      return extraStr(row, 'troupe_attr');
    case 'performers':
      return formatPerformers(row);
    case 'price':
      return formatPriceLadder(row);
    case 'url':
      return row.url || '';
    case 'last_admin':
      return formatLicenseAdmin(row.last_license_admin);
    case 'crawled_at':
      return formatUtcToLocal(row.crawled_at);
    case 'last_confirmed_at':
      return formatUtcToLocal(row.last_confirmed_at || row.crawled_at);
    default:
      return '';
  }
}

export interface ShowEditFormValues {
  title: string;
  norm_title: string;
  city: string;
  district: string;
  venue_name: string;
  norm_venue: string;
  venue_address: string;
  venue_complex: string;
  venue_seats: string;
  venue_type: string;
  area_code: string;
  yanyi_cluster: string;
  start_time: string;
  category: string;
  subcategory: string;
  sub_sub_category: string;
  yanyi_capital_cat: string;
  cat_order: string;
  troupe: string;
  group_city: string;
  troupe_attr: string;
  hk_mo_tw: string;
  organizer: string;
  organizer_city: string;
  performers: string;
  min_price: string;
  max_price: string;
  price_raw: string;
  status: string;
  url: string;
  poster_url: string;
}

export function showToEditFormValues(row: ShowRecord): ShowEditFormValues {
  return {
    title: row.title || '',
    norm_title: extraStr(row, 'norm_title') || normalizeTitle(row.title),
    city: row.venue?.city || '',
    district: extraStr(row, 'district'),
    venue_name: row.venue?.name || '',
    norm_venue: extraStr(row, 'norm_venue') || row.venue?.name || '',
    venue_address: row.venue?.address || '',
    venue_complex: extraStr(row, 'venue_complex'),
    venue_seats: extraStr(row, 'venue_seats'),
    venue_type: extraStr(row, 'venue_type'),
    area_code: extraStr(row, 'area_code'),
    yanyi_cluster: extraStr(row, 'yanyi_cluster'),
    start_time: row.start_time || '',
    category: row.category || '',
    subcategory: extraStr(row, 'subcategory'),
    sub_sub_category: extraStr(row, 'sub_sub_category'),
    yanyi_capital_cat: extraStr(row, 'yanyi_capital_cat'),
    cat_order: extraStr(row, 'cat_order'),
    troupe: extraStr(row, 'troupe'),
    group_city: extraStr(row, 'group_city'),
    troupe_attr: extraStr(row, 'troupe_attr'),
    hk_mo_tw: extraStr(row, 'hk_mo_tw'),
    organizer: extraStr(row, 'organizer'),
    organizer_city: extraStr(row, 'organizer_city'),
    performers: formatPerformers(row),
    min_price: row.price?.min_price != null ? String(row.price.min_price) : '',
    max_price: row.price?.max_price != null ? String(row.price.max_price) : '',
    price_raw: row.price?.raw || '',
    status: row.status || 'unknown',
    url: row.url || '',
    poster_url: row.poster_url || '',
  };
}

function parseNullableNumber(raw: string, label: string): number | null {
  const trimmed = (raw || '').trim();
  if (!trimmed) return null;
  const num = Number(trimmed);
  if (!Number.isFinite(num)) {
    throw new Error(`${label}必须是数字或留空`);
  }
  return num;
}

export function buildShowEditPatch(values: ShowEditFormValues): Record<string, unknown> {
  const minPrice = parseNullableNumber(values.min_price, '最低票价');
  const maxPrice = parseNullableNumber(values.max_price, '最高票价');
  const performers = (values.performers || '')
    .split(/[,，、/;；\n\r]+/)
    .map((s) => s.trim())
    .filter(Boolean);

  return {
    title: values.title,
    category: values.category,
    status: values.status || 'unknown',
    url: values.url,
    poster_url: values.poster_url,
    start_time: values.start_time.trim() ? values.start_time.trim() : null,
    venue: {
      city: values.city,
      name: values.venue_name,
      address: values.venue_address,
    },
    price: {
      min_price: minPrice,
      max_price: maxPrice,
      raw: values.price_raw,
    },
    extras: {
      norm_title: values.norm_title,
      district: values.district,
      norm_venue: values.norm_venue,
      venue_complex: values.venue_complex,
      venue_seats: values.venue_seats,
      venue_type: values.venue_type,
      area_code: values.area_code,
      yanyi_cluster: values.yanyi_cluster,
      subcategory: values.subcategory,
      sub_sub_category: values.sub_sub_category,
      yanyi_capital_cat: values.yanyi_capital_cat,
      cat_order: values.cat_order,
      troupe: values.troupe,
      group_city: values.group_city,
      troupe_attr: values.troupe_attr,
      hk_mo_tw: values.hk_mo_tw,
      organizer: values.organizer,
      organizer_city: values.organizer_city,
      performers,
    },
  };
}
