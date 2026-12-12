/** Central source identity, labels, and channel/ticket presentation helpers. */
export const PUBLIC_SOURCES = Object.freeze([
  'ncpa', 'bjry', 'cadxy', 'bjjxxys', 'bjmlfdjy', 'chinaopera', 'fcchbj', 'poly', 'daeyes', 'tqpac',
])
export const ALL_SOURCES = Object.freeze([
  'damai', 'maoyan', 'showstart',
  ...PUBLIC_SOURCES,
])
export const PRICE_UNAVAILABLE_TEXT = '该渠道不支持购买'
export const PRICE_PENDING_TEXT = '票价待公布'
export const SOURCE_LABELS = Object.freeze({
  damai: '大麦网', maoyan: '猫眼演出', showstart: '秀动 ShowStart',
  ncpa: '国家大剧院', bjry: '北京人艺', cadxy: '长安大戏院', bjjxxys: '吉祥大戏院',
  bjmlfdjy: '北京梅兰芳大剧院', chinaopera: '中央歌剧院', fcchbj: '中山公园音乐堂',
  poly: '保利票务', daeyes: '大眼睛票务', tqpac: '北京天桥艺术中心',
})

export function sourceLabel(source) {
  const value = String(source ?? '').trim().toLowerCase()
  return SOURCE_LABELS[value] || String(source ?? '')
}

export function resolveSources(selection) {
  const value = String(selection ?? '').trim().toLowerCase()
  if (value === 'all') return [...ALL_SOURCES]
  return ALL_SOURCES.includes(value) ? [value] : []
}

export function needsShowstartMetadata(selection) {
  return resolveSources(selection).includes('showstart')
}

const KIND_LABELS = { standard: '标准票', student: '学生票', package: '套票', promotion: '优惠票', unknown: '票档' }
const STATUS_LABELS = { onsale: '在售', sold_out: '已售罄', presale: '预售', off_sale: '停售', unknown: '状态待确认' }

export function ticketView(tier = {}) {
  const price = tier.price === null || tier.price === undefined || tier.price === '' ? null : Number(tier.price)
  return {
    statusLabel: STATUS_LABELS[tier.status] || STATUS_LABELS.unknown,
    kindLabel: KIND_LABELS[tier.price_kind] || KIND_LABELS.unknown,
    countLabel: tier.ticket_count > 1 ? `套票含 ${tier.ticket_count} 张` : tier.ticket_count === 1 ? '单张票' : '',
    priceLabel: price === null || !Number.isFinite(price) ? '票价待确认' : `¥${price}`,
    salableLabel: tier.salable === true ? '当前可售' : tier.salable === false ? '当前不可售' : '可售状态待确认',
  }
}

export function otherChannelOffers(row = {}) {
  const source = String(row.source ?? '')
  const id = String(row.id ?? row.source_id ?? '')
  return (Array.isArray(row.channel_offers) ? row.channel_offers : [])
    .filter(offer => String(offer?.source ?? '') !== source || String(offer?.id ?? offer?.source_id ?? '') !== id)
}

function fmtPriceNumber(value) {
  if (typeof value !== 'number' || Number.isNaN(value)) return ''
  return Number.isInteger(value) ? String(value) : String(value)
}

export function isSessionPriceMissing(row = {}) {
  const extras = row.extras || {}
  if (extras.price_edited) return false
  if (extras.session_price_missing) return true
  const sessions = Array.isArray(row.sessions) ? row.sessions : []
  if (sessions.length === 0) return false
  const hasTierPrice = sessions.some(
    s => Array.isArray(s?.ticket_tiers) && s.ticket_tiers.some(
      t => typeof t?.price === 'number' && !Number.isNaN(t.price)
    )
  )
  if (hasTierPrice) return false
  const source = String(row.source ?? '').trim().toLowerCase()
  return PUBLIC_SOURCES.includes(source) || Boolean(extras.has_explicit_sessions)
}

export function formatPriceLadder(row = {}) {
  const price = row.price || {}
  const rawDirect = String(price.raw || '').trim()
  if (rawDirect === PRICE_UNAVAILABLE_TEXT || row.extras?.price_unavailable) {
    return PRICE_UNAVAILABLE_TEXT
  }
  const rawExtra = String(row.extras?.price_raw || '').trim()
  if (rawExtra === PRICE_UNAVAILABLE_TEXT) {
    return PRICE_UNAVAILABLE_TEXT
  }
  const nums = []
  for (const s of row.sessions || []) {
    for (const t of s.ticket_tiers || []) {
      if (typeof t.price === 'number' && !Number.isNaN(t.price)) {
        nums.push(t.price)
      }
    }
  }
  if (nums.length > 0) {
    const uniq = [...new Set(nums)].sort((a, b) => a - b)
    return uniq.map(fmtPriceNumber).join('|')
  }
  if (isSessionPriceMissing(row)) {
    return PRICE_PENDING_TEXT
  }
  const raw = String(price.raw || row.extras?.price_ladder || '').trim()
  if (raw === PRICE_UNAVAILABLE_TEXT) return PRICE_UNAVAILABLE_TEXT
  if (raw.includes('|')) {
    return raw
  }
  if (price.min_price != null && price.max_price != null) {
    if (price.min_price === price.max_price) return fmtPriceNumber(price.min_price)
    return `${fmtPriceNumber(price.min_price)}|${fmtPriceNumber(price.max_price)}`
  }
  if (price.min_price != null) return fmtPriceNumber(price.min_price)
  return raw
}
