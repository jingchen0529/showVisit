import assert from 'node:assert/strict'
import test from 'node:test'

const catalog = () => import('../src/utils/sourceCatalog.js')

test('platform selection accepts all thirteen sources or one source', async () => {
  const { ALL_SOURCES, resolveSources } = await catalog()
  assert.equal(ALL_SOURCES.length, 13)
  assert.deepEqual(resolveSources('all'), ALL_SOURCES)
  for (const source of ALL_SOURCES) assert.deepEqual(resolveSources(source), [source])
  for (const removed of ['legacy', 'new', 'new_theaters', 'missing']) {
    assert.deepEqual(resolveSources(removed), [])
  }
})

test('metadata request is specific to selections containing Showstart', async () => {
  const { needsShowstartMetadata } = await catalog()
  assert.equal(needsShowstartMetadata('ncpa'), false)
  assert.equal(needsShowstartMetadata('maoyan'), false)
  assert.equal(needsShowstartMetadata('showstart'), true)
  assert.equal(needsShowstartMetadata('all'), true)
})

test('source labels cover every registered source with graceful unknown fallback', async () => {
  const { sourceLabel, ALL_SOURCES } = await catalog()
  for (const source of ALL_SOURCES) assert.notEqual(sourceLabel(source), source)
  assert.equal(sourceLabel('ncpa'), '国家大剧院')
  assert.equal(sourceLabel('bjry'), '北京人艺')
  assert.equal(sourceLabel('future'), 'future')
})

test('ticket view keeps sold-out package total separate from quantity and unknown availability', async () => {
  const { ticketView } = await catalog()
  assert.deepEqual(ticketView({ name: '3张8折V', price: 912, price_kind: 'package', ticket_count: 3, status: 'sold_out', salable: false }), {
    statusLabel: '已售罄', kindLabel: '套票', countLabel: '套票含 3 张', priceLabel: '¥912', salableLabel: '当前不可售',
  })
  assert.equal(ticketView({ price: 0, status: 'unknown', ticket_count: null }).priceLabel, '¥0')
  assert.equal(ticketView({ price: null, status: 'unknown' }).priceLabel, '票价待确认')
  assert.equal(ticketView({ price: null, status: 'unknown' }).salableLabel, '可售状态待确认')
  assert.equal(ticketView({ price_kind: 'standard', ticket_count: 1 }).countLabel, '单张票')
})

test('other channel offers preserve source-specific sessions and remove only current channel', async () => {
  const { otherChannelOffers } = await catalog()
  const row = { id: 'ncpa-1', source: 'ncpa', source_id: '1', channel_offers: [
    { id: 'ncpa-1', source: 'ncpa', source_id: '1', sessions: [] },
    { id: 'damai-2', source: 'damai', source_id: '2', url: 'https://example.com', sessions: [{ ticket_tiers: [{ name: '早鸟', price: 60, status: 'sold_out' }] }] },
  ] }
  const result = otherChannelOffers(row)
  assert.equal(result.length, 1)
  assert.equal(result[0].sessions[0].ticket_tiers[0].status, 'sold_out')
  assert.deepEqual(otherChannelOffers({}), [])
  assert.equal(row.channel_offers.length, 2)
})

test('partner venue labels match the actual theatre instead of another similarly named source', async () => {
  const { sourceLabel } = await catalog()
  assert.equal(sourceLabel('fcchbj'), '中山公园音乐堂')
  assert.equal(sourceLabel('poly'), '保利票务')
  assert.equal(sourceLabel('tqpac'), '北京天桥艺术中心')
})

test('sessions without ticket tiers show pending price instead of inherited project price', async () => {
  const { formatPriceLadder, PRICE_PENDING_TEXT } = await catalog()
  assert.equal(
    formatPriceLadder({
      source: 'daeyes',
      price: { min_price: 80, max_price: 280, raw: '80|280' },
      sessions: [{ session_id: 's2', ticket_tiers: [] }],
      extras: { price_ladder: '80|280' },
    }),
    PRICE_PENDING_TEXT,
  )
  assert.equal(
    formatPriceLadder({
      source: 'daeyes',
      price: { min_price: null, max_price: null, raw: '' },
      sessions: [{ session_id: 's2', ticket_tiers: [] }],
      extras: { session_price_missing: true, project_price_raw: '80-280' },
    }),
    PRICE_PENDING_TEXT,
  )
  assert.equal(
    formatPriceLadder({
      source: 'daeyes',
      price: { min_price: 80, max_price: 280, raw: '80|280' },
      sessions: [{ session_id: 's1', ticket_tiers: [{ price: 280 }, { price: 80 }] }],
    }),
    '80|280',
  )
})
