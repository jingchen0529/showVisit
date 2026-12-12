const TOP_LEVEL_FIELDS = [
  'title',
  'category',
  'url',
  'poster_url',
  'start_time',
  'end_time',
  'description',
]

const VENUE_FIELDS = {
  city: 'city',
  venue_name: 'name',
  venue_address: 'address',
}

const EXTRA_FIELDS = [
  'norm_title',
  'district',
  'norm_venue',
  'venue_complex',
  'venue_seats',
  'venue_type',
  'area_code',
  'yanyi_cluster',
  'subcategory',
  'sub_sub_category',
  'yanyi_capital_cat',
  'cat_order',
  'troupe',
  'group_city',
  'troupe_attr',
  'hk_mo_tw',
  'organizer',
  'organizer_city',
]

function hasValue(object, key) {
  return Object.prototype.hasOwnProperty.call(object, key) && object[key] !== undefined
}

function nullableNumber(value, label) {
  if (value === null || String(value).trim() === '') return null
  const number = Number(value)
  if (!Number.isFinite(number)) throw new Error(`${label}必须是数字或留空`)
  return number
}

function performers(value) {
  if (Array.isArray(value)) {
    return value.map(item => String(item ?? '').trim()).filter(Boolean)
  }
  return String(value ?? '')
    .split(/[,，、/;；\n]+/)
    .map(item => item.trim())
    .filter(Boolean)
}

export function buildShowPatch(editRow = {}) {
  const patch = {}
  for (const key of TOP_LEVEL_FIELDS) {
    if (!hasValue(editRow, key)) continue
    if ((key === 'start_time' || key === 'end_time') && String(editRow[key] ?? '').trim() === '') {
      patch[key] = null
    } else {
      patch[key] = editRow[key]
    }
  }

  const venue = {}
  for (const [sourceKey, targetKey] of Object.entries(VENUE_FIELDS)) {
    if (hasValue(editRow, sourceKey)) venue[targetKey] = editRow[sourceKey]
  }
  if (Object.keys(venue).length) patch.venue = venue

  const price = {}
  if (hasValue(editRow, 'min_price')) {
    price.min_price = nullableNumber(editRow.min_price, '最低票价')
  }
  if (hasValue(editRow, 'max_price')) {
    price.max_price = nullableNumber(editRow.max_price, '最高票价')
  }
  if (hasValue(editRow, 'price')) {
    const raw = editRow.price
    price.raw = raw && typeof raw === 'object' ? String(raw.raw ?? '') : String(raw ?? '')
  }
  if (Object.keys(price).length) patch.price = price

  const extras = {}
  for (const key of EXTRA_FIELDS) {
    if (hasValue(editRow, key)) extras[key] = editRow[key]
  }
  if (hasValue(editRow, 'performers')) extras.performers = performers(editRow.performers)
  if (Object.keys(extras).length) patch.extras = extras

  return patch
}

export function buildSelectedDeletePayload(rowOrId) {
  const rawId = rowOrId && typeof rowOrId === 'object' ? rowOrId.id : rowOrId
  const id = String(rawId ?? '').trim()
  if (!id) throw new Error('缺少要删除的演出 ID')
  return { scope: 'selected', ids: id }
}

const FILTER_KEYS = [
  'keyword',
  'source',
  'city',
  'category',
  'status',
  'dateFrom',
  'dateTo',
  'confirmedFrom',
  'confirmedTo',
  'detailPendingOnly',
]

export function cloneShowFilters(filters = {}) {
  return {
    keyword: String(filters.keyword ?? ''),
    source: String(filters.source ?? 'all') || 'all',
    city: String(filters.city ?? 'all') || 'all',
    category: String(filters.category ?? 'all') || 'all',
    status: String(filters.status ?? 'all') || 'all',
    dateFrom: String(filters.dateFrom ?? ''),
    dateTo: String(filters.dateTo ?? ''),
    confirmedFrom: String(filters.confirmedFrom ?? ''),
    confirmedTo: String(filters.confirmedTo ?? ''),
    detailPendingOnly: Boolean(filters.detailPendingOnly),
  }
}

export function filtersEqual(a = {}, b = {}) {
  const left = cloneShowFilters(a)
  const right = cloneShowFilters(b)
  return FILTER_KEYS.every((key) => {
    if (key === 'keyword') return left.keyword.trim() === right.keyword.trim()
    return left[key] === right[key]
  })
}

export function buildFilterCriteria(filters = {}) {
  const normalized = cloneShowFilters(filters)
  const criteria = {}
  if (normalized.keyword.trim()) criteria.keyword = normalized.keyword.trim()
  if (normalized.source && normalized.source !== 'all') criteria.source = normalized.source
  if (normalized.city && normalized.city !== 'all' && normalized.city !== '全部') {
    criteria.city = normalized.city
  }
  if (normalized.category && normalized.category !== 'all') criteria.category = normalized.category
  if (normalized.status && normalized.status !== 'all') criteria.perf_state = normalized.status
  if (normalized.dateFrom) criteria.date_from = normalized.dateFrom
  if (normalized.dateTo) criteria.date_to = normalized.dateTo
  if (normalized.confirmedFrom) criteria.confirmed_from = normalized.confirmedFrom
  if (normalized.confirmedTo) criteria.confirmed_to = normalized.confirmedTo
  if (normalized.detailPendingOnly) criteria.detail_pending = true
  return criteria
}

export function hasActiveClearFilters(filters = {}) {
  const criteria = buildFilterCriteria(filters)
  for (const key of ['city', 'keyword']) {
    const val = criteria[key]
    if (typeof val === 'string' && !val.replace(/[%_]/g, '')) {
      delete criteria[key]
    }
  }
  return Object.keys(criteria).length > 0
}

export function buildFilteredClearPayload(appliedFilters = {}) {
  return {
    scope: 'filtered',
    ...buildFilterCriteria(appliedFilters),
  }
}
