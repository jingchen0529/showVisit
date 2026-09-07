import assert from 'node:assert/strict'
import test from 'node:test'

import {
  buildCrawlPayload,
  supportedCitiesForPlatform,
} from '../src/utils/crawlCapabilities.js'

test('damai cities come from the ordered static list without blanks or duplicates', () => {
  const staticCities = [' 北京 ', '上海', '', '北京', '广州']

  assert.deepEqual(
    supportedCitiesForPlatform('damai', staticCities, {}),
    ['北京', '上海', '广州'],
  )
})

test('maoyan exposes only the explicit backend city contract', () => {
  const sourceOptions = {
    maoyan_cities: [' 成都 ', '上海', '成都', ''],
    cities: [{ name: '秀动城市' }],
  }

  assert.deepEqual(
    supportedCitiesForPlatform('maoyan', ['北京', '广州'], sourceOptions),
    ['成都', '上海'],
  )
  assert.deepEqual(
    supportedCitiesForPlatform('maoyan', ['北京'], {}),
    [],
  )
})

test('showstart cities come from dynamic option names', () => {
  assert.deepEqual(
    supportedCitiesForPlatform('showstart', ['北京'], {
      cities: [
        { code: '10', name: ' 杭州 ' },
        '上海',
        { code: '11', name: '杭州' },
        { code: '12', name: '' },
      ],
    }),
    ['杭州', '上海'],
  )
})

test('all platforms form a stable union and never mutate producer inputs', () => {
  const staticCities = ['北京', '上海']
  const sourceOptions = {
    maoyan_cities: ['上海', '成都'],
    cities: [{ name: '成都' }, { name: '武汉' }],
  }
  const originalStatic = structuredClone(staticCities)
  const originalOptions = structuredClone(sourceOptions)

  assert.deepEqual(
    supportedCitiesForPlatform('all', staticCities, sourceOptions),
    ['北京', '上海', '成都', '武汉'],
  )
  assert.deepEqual(
    supportedCitiesForPlatform(['showstart', 'maoyan'], staticCities, sourceOptions),
    ['成都', '武汉', '上海'],
  )
  assert.deepEqual(staticCities, originalStatic)
  assert.deepEqual(sourceOptions, originalOptions)
  assert.deepEqual(supportedCitiesForPlatform('unknown', staticCities, sourceOptions), [])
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
    site_id: '',
    time_range: '2026-09-07',
    max_pages: 0,
    headed: true,
  })
  assert.equal('bingtuo' in payload, false)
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
