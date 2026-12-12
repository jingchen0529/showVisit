import assert from 'node:assert/strict'
import test from 'node:test'

import {
  buildFilteredClearPayload,
  buildSelectedDeletePayload,
  buildShowPatch,
  cloneShowFilters,
  filtersEqual,
  hasActiveClearFilters,
} from '../src/utils/showMutations.js'

test('flattened edit values become the backend nested patch contract', () => {
  const patch = buildShowPatch({
    id: 'showstart:101:session',
    source: 'showstart',
    source_id: '101',
    seq: 9,
    title: '新标题',
    category: '摇滚',
    url: 'https://example.test/new',
    poster_url: 'https://example.test/new.jpg',
    start_time: '2026-10-01T19:30:00',
    city: '上海',
    venue_name: '新场馆',
    venue_address: '新地址',
    min_price: ' 120 ',
    max_price: '380.5',
    price: '早鸟 120-380.5',
    norm_title: '规范标题',
    district: '浦东新区',
    norm_venue: '规范场馆',
    venue_complex: '演艺中心',
    venue_seats: '1200',
    venue_type: '剧场',
    area_code: '021',
    yanyi_cluster: '前滩',
    subcategory: 'Livehouse',
    sub_sub_category: '独立摇滚',
    yanyi_capital_cat: '音乐现场',
    cat_order: '2',
    troupe: '乐队甲',
    group_city: '上海',
    troupe_attr: '民营',
    hk_mo_tw: '否',
    organizer: '主办方甲',
    organizer_city: '上海',
    performers: '甲 / 乙、丙',
  })

  assert.deepEqual(patch, {
    title: '新标题',
    category: '摇滚',
    url: 'https://example.test/new',
    poster_url: 'https://example.test/new.jpg',
    start_time: '2026-10-01T19:30:00',
    venue: {
      city: '上海',
      name: '新场馆',
      address: '新地址',
    },
    price: {
      min_price: 120,
      max_price: 380.5,
      raw: '早鸟 120-380.5',
    },
    extras: {
      norm_title: '规范标题',
      district: '浦东新区',
      norm_venue: '规范场馆',
      venue_complex: '演艺中心',
      venue_seats: '1200',
      venue_type: '剧场',
      area_code: '021',
      yanyi_cluster: '前滩',
      subcategory: 'Livehouse',
      sub_sub_category: '独立摇滚',
      yanyi_capital_cat: '音乐现场',
      cat_order: '2',
      troupe: '乐队甲',
      group_city: '上海',
      troupe_attr: '民营',
      hk_mo_tw: '否',
      organizer: '主办方甲',
      organizer_city: '上海',
      performers: ['甲', '乙', '丙'],
    },
  })
})

test('identity and derived display fields are never sent as mutations', () => {
  const patch = buildShowPatch({
    id: 'immutable',
    source: 'maoyan',
    source_id: 'source-id',
    seq: 8,
    holiday: '国庆节',
    perf_state: '已演出',
    year: 2026,
    month: 10,
    quarter: 'Q4',
    day: 1,
    weekday: '星期四',
    session_count: 99,
    title: '可修改',
  })

  assert.deepEqual(patch, { title: '可修改' })
  for (const key of [
    'id', 'source', 'source_id', 'seq', 'holiday', 'perf_state',
    'year', 'month', 'quarter', 'day', 'weekday', 'session_count', 'status',
  ]) {
    assert.equal(key in patch, false)
  }
})

test('deliberate clears survive falsy values and invalid numeric text is rejected', () => {
  assert.deepEqual(
    buildShowPatch({
      title: '',
      start_time: '',
      city: '',
      min_price: '',
      max_price: null,
      performers: '',
    }),
    {
      title: '',
      start_time: null,
      venue: { city: '' },
      price: { min_price: null, max_price: null },
      extras: { performers: [] },
    },
  )

  assert.throws(() => buildShowPatch({ min_price: '免费' }), /最低票价/)
})

test('selected deletion uses one exact row id and rejects blanks', () => {
  assert.deepEqual(
    buildSelectedDeletePayload({ id: ' showstart:101:session ' }),
    { scope: 'selected', ids: 'showstart:101:session' },
  )
  assert.deepEqual(
    buildSelectedDeletePayload('damai:202'),
    { scope: 'selected', ids: 'damai:202' },
  )
  assert.throws(() => buildSelectedDeletePayload({ id: '   ' }), /ID/)
})

test('draft search edits do not widen applied filtered clear payload', () => {
  const draft = {
    keyword: '春天',
    source: 'all',
    city: 'all',
    category: 'all',
    status: 'all',
    dateFrom: '2026-12-13',
    dateTo: '2026-12-13',
    confirmedFrom: '',
    confirmedTo: '',
    detailPendingOnly: false,
  }
  const applied = cloneShowFilters(draft)
  // 清空草稿搜索框但未点筛选
  draft.keyword = ''
  assert.equal(filtersEqual(draft, applied), false)
  assert.equal(hasActiveClearFilters(applied), true)
  assert.deepEqual(buildFilteredClearPayload(applied), {
    scope: 'filtered',
    keyword: '春天',
    date_from: '2026-12-13',
    date_to: '2026-12-13',
  })
})
