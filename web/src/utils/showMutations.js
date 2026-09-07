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
