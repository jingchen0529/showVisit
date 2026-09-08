import assert from 'node:assert/strict'
import test from 'node:test'

import { translateLogText } from '../src/utils/logTranslator.js'

test('finish log carries duplicates and database stock', () => {
  const raw = 'crawl job done id=d2d957f6 shows=60 ledger_visible=60 ledger_hidden=0 '
    + 'errors=0 duplicates=12 new=48 db_before=1200 db_after=1248 '
    + 'db_visible_before=1200 db_visible_after=1248'

  assert.equal(
    translateLogText(raw),
    '采集任务执行完毕（任务编号：d2d957f6），入库 60 条、台账可见 60 条、隐藏展览休闲/体育 0 条；'
    + '其中与库内数据重复 12 条、新增 48 条；库内数据采集前 1200 条、现在 1248 条',
  )
})

test('ledger-visible stock is spelled out only when it differs from the row total', () => {
  const raw = 'crawl job done id=abc123 shows=60 ledger_visible=50 ledger_hidden=10 '
    + 'errors=0 duplicates=12 new=48 db_before=1200 db_after=1248 '
    + 'db_visible_before=1100 db_visible_after=1138'

  assert.match(translateLogText(raw), /（台账可见 1100 → 1138 条）$/)
})

test('legacy finish log without stock counters still translates', () => {
  const raw = 'crawl job done id=abc123 shows=60 ledger_visible=60 ledger_hidden=0 errors=0'

  assert.equal(
    translateLogText(raw),
    '采集任务执行完毕（任务编号：abc123），入库 60 条、台账可见 60 条、隐藏展览休闲/体育 0 条',
  )
})
