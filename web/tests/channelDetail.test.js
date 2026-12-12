import assert from 'node:assert/strict'
import test from 'node:test'
import { fileURLToPath } from 'node:url'
import { createSSRApp } from 'vue'
import { renderToString } from '@vue/server-renderer'
import { createServer } from 'vite'

test('detail component renders ticket availability and other channel offers', async () => {
  const server = await createServer({
    root: fileURLToPath(new URL('..', import.meta.url)),
    server: { middlewareMode: true, hmr: false, ws: false, watch: null },
    optimizeDeps: { noDiscovery: true, include: [] }, appType: 'custom', logLevel: 'error',
    plugins: [{ name: 'test-dialog-shell', enforce: 'pre', transform(code, id) {
      if (!id.endsWith('/ShowDetailModal.vue')) return
      return code.replace(/import\s*\{\s*Dialog,[\s\S]*?\}\s*from '@\/components\/ui\/dialog'/, 'const Dialog = { inheritAttrs: false, render() { return this.$slots.default?.() } }, DialogContent = Dialog, DialogHeader = Dialog, DialogTitle = Dialog, DialogFooter = Dialog, DialogClose = Dialog')
    } }],
  })
  try {
    const { default: Detail } = await server.ssrLoadModule('/src/components/custom/ShowDetailModal.vue')
    const props = {
      open: true,
      detailRow: { id: 'bjry-1', source: 'bjry', title: '测试演出', city: '北京', sessions: [{ session_id: '1', start_time: '2026-12-09T19:30:00', ticket_tiers: [{ name: '学生票40元', price: 40, status: 'sold_out', salable: false, price_kind: 'student', ticket_count: null }] }],
        channel_offers: [{ id: 'damai-2', source: 'damai', url: 'https://example.com/ticket', crawled_at: '2026-12-08T05:48:00', last_confirmed_at: '2026-12-09T05:48:00', sessions: [{ session_id: '2', start_time: '2026-12-09T19:30:00', ticket_tiers: [{ name: '双人套票', price: 180, status: 'onsale', salable: true, price_kind: 'package', ticket_count: 2 }] }] }] },
      cleanPosterUrl: value => value || '',
      formatShowTime: value => String(value || '').replace('T', ' ').slice(0, 16),
      formatCollectedTime: value => {
        assert.equal(value, '2026-12-09T05:48:00')
        return '2026-12-09 13:48'
      },
      parsePriceChips: () => [], formatPriceLadder: () => '', statusBadgeClass: () => '',
    }
    const context = {}
    const html = await renderToString(createSSRApp(Detail, props), context)
    const output = html + Object.values(context.teleports || {}).join('')
    assert.match(output, /已售罄/)
    assert.match(output, /同场其他渠道/)
    assert.match(output, /大麦网/)
    assert.match(output, /套票含 2 张/)
    assert.match(output, /票面金额/)
    assert.match(output, /最近确认：2026-12-09 13:48/)
    assert.doesNotMatch(output, /最近确认：2026-12-09 05:48/)
    assert.equal((output.match(/2026-12-09 19:30/g) || []).length, 2)
  } finally { await server.close() }
})
