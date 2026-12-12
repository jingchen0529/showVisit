import { ALL_SOURCES, resolveSources } from './sourceCatalog.js'

function uniqueStrings(values) {
  const result = []
  const seen = new Set()
  for (const raw of Array.isArray(values) ? values : []) {
    const value = String(raw ?? '').trim()
    if (!value || seen.has(value)) continue
    seen.add(value)
    result.push(value)
  }
  return result
}

export function parseKeywordInput(value) {
  return uniqueStrings(String(value ?? '').split(/[,，;；\n]+/))
}

function metaCityNames(metaMap, source) {
  const cities = metaMap?.[source]?.cities
  if (!Array.isArray(cities)) return []
  return uniqueStrings(cities.map(city => (typeof city === 'string' ? city : city?.name)))
}

export function supportedCitiesForPlatform(platform, metaMap = {}) {
  const requested = Array.isArray(platform)
    ? platform
    : resolveSources(platform)
  const sources = uniqueStrings(requested.map(value => String(value ?? '').toLowerCase()))
  const result = []
  const seen = new Set()

  for (const source of sources) {
    if (!ALL_SOURCES.includes(source)) continue
    for (const city of metaCityNames(metaMap, source)) {
      if (seen.has(city)) continue
      seen.add(city)
      result.push(city)
    }
  }
  return result
}

export function reconcileSelectedCities(selected, available, { platformChanged = false } = {}) {
  if (available.length === 1) return [available[0]]
  if (selected.length === 0) return []
  if (!platformChanged && selected.includes('全部') && available.length) return ['全部']
  const allowed = new Set(available)
  const matched = selected.filter(city => allowed.has(city))
  return matched.length ? matched : allowed.has('北京') ? ['北京'] : []
}

function normalizedMaxPages(value) {
  if (value === null || value === undefined) return 0
  const raw = String(value).trim()
  if (!raw) return 0
  if (!/^\d+$/.test(raw)) {
    throw new Error('采集页数请留空（全部）或填写 1–9999 的整数')
  }
  const number = Number(raw)
  if (!Number.isInteger(number) || number < 0 || number > 9999) {
    throw new Error('采集页数请留空（全部）或填写 1–9999 的整数')
  }
  return number
}

function normalizedDetailBatchLimit(value, label = '单批详情上限') {
  if (value === null || value === undefined) return 0
  const raw = String(value).trim()
  if (!raw) return 0
  if (!/^\d+$/.test(raw)) {
    throw new Error(`${label}请留空（不限）或填写 0–5000 的整数`)
  }
  const number = Number(raw)
  if (!Number.isInteger(number) || number < 0 || number > 5000) {
    throw new Error(`${label}请留空（不限）或填写 0–5000 的整数`)
  }
  return number
}

export function buildCrawlPayload({
  platforms,
  cities,
  keywords = [],
  category = '',
  subcategory = '',
  siteId = '',
  showstartDate = '',
  maxPages = 0,
  headed = true,
  incrementalDetail,
  detailBatchLimit,
  detailMaxRequests,
  paceProfile,
} = {}) {
  const sources = uniqueStrings(
    (Array.isArray(platforms) ? platforms : [platforms])
      .map(value => String(value ?? '').toLowerCase()),
  )
  const selectedCities = uniqueStrings(cities)
  if (sources.length === 0) throw new Error('请至少选择一个平台')
  if (selectedCities.length === 0) throw new Error('请至少选择一个城市')

  const singleShowstart = sources.length === 1 && sources[0] === 'showstart'
  const singleDamai = sources.length === 1 && sources[0] === 'damai'
  const payload = {
    sources,
    cities: selectedCities,
    keywords: uniqueStrings(keywords),
    category: sources.length === 1 && ['damai', 'maoyan', 'showstart'].includes(sources[0]) ? String(category ?? '').trim() : '',
    // 大麦子类（搜索接口 sctl），仅单源大麦任务生效；对应后端 subcategory 字段
    subcategory: singleDamai ? String(subcategory ?? '').trim() : '',
    site_id: singleShowstart ? String(siteId ?? '').trim() : '',
    time_range: singleShowstart ? String(showstartDate ?? '').trim() : '',
    max_pages: normalizedMaxPages(maxPages),
    headed: Boolean(headed),
  }
  if (sources.includes('damai')) {
    if (incrementalDetail !== undefined) {
      payload.incremental_detail = Boolean(incrementalDetail)
    }
    if (detailBatchLimit !== undefined) {
      payload.detail_batch_limit = normalizedDetailBatchLimit(detailBatchLimit, '单批详情上限')
    }
    if (detailMaxRequests !== undefined) {
      payload.detail_max_requests = normalizedDetailBatchLimit(detailMaxRequests, '单批请求配额')
    }
    if (paceProfile !== undefined) {
      const normalizedPace = String(paceProfile ?? '').trim().toLowerCase()
      if (normalizedPace && !['safe', 'gentle', 'standard'].includes(normalizedPace)) {
        throw new Error('采集节拍仅支持超稳防封控（safe）、稳妥（gentle）或标准（standard）')
      }
      payload.pace_profile = normalizedPace
    }
  }
  return payload
}
