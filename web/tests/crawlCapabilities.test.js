import assert from 'node:assert/strict'
import test from 'node:test'

import {
  buildCrawlPayload,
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
