import assert from 'node:assert/strict'
import test from 'node:test'

import {
  buildCrawlPayload,
  reconcileSelectedCities,
  supportedCitiesForPlatform,
} from '../src/utils/crawlCapabilities.js'

test('cities come from the platform meta map, trimmed and deduplicated', () => {
  const meta = {
    damai: { cities: [{ name: ' 北京 ' }, { name: '上海' }, { name: '' }, { name: '北京' }, '广州'] },
  }

  assert.deepEqual(
    supportedCitiesForPlatform('damai', meta),
    ['北京', '上海', '广州'],
  )
})

test('maoyan exposes only the meta-provided city contract', () => {
  const meta = {
    maoyan: { cities: [{ name: ' 成都 ' }, { name: '上海' }, { name: '成都' }, { name: '' }] },
    showstart: { cities: [{ name: '秀动城市' }] },
  }

  assert.deepEqual(supportedCitiesForPlatform('maoyan', meta), ['成都', '上海'])
  assert.deepEqual(supportedCitiesForPlatform('maoyan', {}), [])
})

test('showstart cities come from meta city names', () => {
  const meta = {
    showstart: {
      cities: [
        { name: ' 杭州 ' },
        { name: '上海' },
        { name: '杭州' },
        { name: '' },
      ],
    },
  }
  assert.deepEqual(supportedCitiesForPlatform('showstart', meta), ['杭州', '上海'])
})

test('all platforms form a stable union and never mutate producer inputs', () => {
  const meta = {
    damai: { cities: [{ name: '北京' }, { name: '上海' }] },
    maoyan: { cities: [{ name: '上海' }, { name: '成都' }] },
    showstart: { cities: [{ name: '成都' }, { name: '武汉' }] },
  }
  const originalMeta = structuredClone(meta)

  assert.deepEqual(
    supportedCitiesForPlatform('all', meta),
    ['北京', '上海', '成都', '武汉'],
  )
  assert.deepEqual(
    supportedCitiesForPlatform(['showstart', 'maoyan'], meta),
    ['成都', '武汉', '上海'],
  )
  assert.deepEqual(meta, originalMeta)
  assert.deepEqual(supportedCitiesForPlatform('unknown', meta), [])
})

test('showstart submission can be built without Bingtuo credentials', () => {
  const payload = buildCrawlPayload({
    platforms: ['showstart'],
    cities: ['上海'],
    category: '摇滚',
    showstartDate: '2026-09-07',
    maxPages: '',
  })

  assert.deepEqual(payload, {
    sources: ['showstart'],
    cities: ['上海'],
    keywords: [],
    category: '摇滚',
    subcategory: '',
    site_id: '',
    time_range: '2026-09-07',
    max_pages: 0,
    headed: true,
  })
  assert.equal('bingtuo' in payload, false)
})

test('damai subcategory is passed through only for single-damai submissions', () => {
  const single = buildCrawlPayload({
    platforms: ['damai'],
    cities: ['北京'],
    category: '话剧歌剧',
    subcategory: '话剧',
    maxPages: '',
  })
  assert.equal(single.subcategory, '话剧')

  const multi = buildCrawlPayload({
    platforms: ['damai', 'maoyan'],
    cities: ['北京'],
    category: '话剧歌剧',
    subcategory: '话剧',
    maxPages: '',
  })
  assert.equal(multi.subcategory, '')
  assert.equal(multi.category, '')
})

test('showstart site_id is passed through for single-showstart submissions', () => {
  const payload = buildCrawlPayload({
    platforms: ['showstart'],
    cities: ['北京'],
    siteId: '113676',
    maxPages: '',
  })
  assert.equal(payload.site_id, '113676')
})

test('site_id is dropped for multi-platform submissions', () => {
  const payload = buildCrawlPayload({
    platforms: ['showstart', 'damai'],
    cities: ['北京'],
    siteId: '113676',
    maxPages: '',
  })
  assert.equal(payload.site_id, '')
})

test('crawl payload validation is independent of credential state', () => {
  assert.throws(
    () => buildCrawlPayload({ platforms: ['showstart'], cities: [], maxPages: 1 }),
    /城市/,
  )
  for (const maxPages of [-1, '1.5', '1abc', '1e2', 10000]) {
    assert.throws(
      () => buildCrawlPayload({ platforms: ['showstart'], cities: ['上海'], maxPages }),
      /页数/,
    )
  }
})

test('damai anti-risk controls are passed when damai is included and omitted otherwise', () => {
  const damaiPayload = buildCrawlPayload({
    platforms: ['damai'],
    cities: ['北京'],
    maxPages: '10',
    incrementalDetail: true,
    detailBatchLimit: '50',
    detailMaxRequests: '45',
    paceProfile: 'safe',
  })
  assert.equal(damaiPayload.incremental_detail, true)
  assert.equal(damaiPayload.detail_batch_limit, 50)
  assert.equal(damaiPayload.detail_max_requests, 45)
  assert.equal(damaiPayload.pace_profile, 'safe')

  const showstartPayload = buildCrawlPayload({
    platforms: ['showstart'],
    cities: ['北京'],
    maxPages: '10',
    incrementalDetail: true,
    detailBatchLimit: '50',
    detailMaxRequests: '45',
    paceProfile: 'safe',
  })
  assert.equal('incremental_detail' in showstartPayload, false)
  assert.equal('detail_batch_limit' in showstartPayload, false)
  assert.equal('pace_profile' in showstartPayload, false)

  assert.throws(
    () => buildCrawlPayload({
      platforms: ['damai'],
      cities: ['北京'],
      detailBatchLimit: '99999',
    }),
    /单批详情上限/,
  )
})

test('new public source cities are available without Showstart metadata', () => {
  const meta = { ncpa: { cities: [{ name: '北京' }] }, poly: { cities: [{ name: '上海' }, { name: '北京' }] } }
  assert.deepEqual(supportedCitiesForPlatform('ncpa', meta), ['北京'])
  assert.deepEqual(supportedCitiesForPlatform('poly', meta), ['上海', '北京'])
  assert.deepEqual(supportedCitiesForPlatform('all', meta), ['北京', '上海'])
})

test('switching platforms keeps shared cities and falls back to Beijing for an incompatible city', () => {
  assert.deepEqual(reconcileSelectedCities(['上海'], ['北京', '上海']), ['上海'])
  assert.deepEqual(reconcileSelectedCities(['成都'], ['北京', '上海']), ['北京'])
  assert.deepEqual(reconcileSelectedCities(['全部'], ['北京', '上海']), ['全部'])
  assert.deepEqual(reconcileSelectedCities(['全部'], ['北京', '上海'], { platformChanged: true }), ['北京'])
  assert.deepEqual(reconcileSelectedCities([], ['北京', '上海']), [])
  assert.deepEqual(reconcileSelectedCities(['成都'], []), [])
})

test('automatically selects the only available city', () => {
  assert.deepEqual(reconcileSelectedCities([], ['北京']), ['北京'])
  assert.deepEqual(reconcileSelectedCities(['全部'], ['北京']), ['北京'])
  assert.deepEqual(reconcileSelectedCities(['成都'], ['上海'], { platformChanged: true }), ['上海'])
})

test('new source payload ignores legacy category and Showstart-only filters', () => {
  const payload = buildCrawlPayload({ platforms: ['ncpa'], cities: ['北京'], category: '话剧', siteId: 'old-site', showstartDate: '2026-12-09', maxPages: '' })
  assert.equal(payload.category, '')
  assert.equal(payload.site_id, '')
  assert.equal(payload.time_range, '')
  assert.deepEqual(payload.sources, ['ncpa'])
})

test('keyword entry splits Chinese and western separators without duplicates', async () => {
  const { parseKeywordInput } = await import('../src/utils/crawlCapabilities.js')
  assert.deepEqual(parseKeywordInput(' 晋剧，欢乐颂,晋剧\n永定门里 '), ['晋剧', '欢乐颂', '永定门里'])
  assert.deepEqual(parseKeywordInput(''), [])
})
