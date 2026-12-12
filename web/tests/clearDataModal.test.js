import assert from 'node:assert/strict'
import test from 'node:test'
import { fileURLToPath } from 'node:url'
import { createSSRApp } from 'vue'
import { renderToString } from '@vue/server-renderer'
import { createServer } from 'vite'

test('clear modal renders cross-channel impact and unapplied draft filter warning', async () => {
  const server = await createServer({
    root: fileURLToPath(new URL('..', import.meta.url)),
    server: { middlewareMode: true, hmr: false, ws: false, watch: null },
    optimizeDeps: { noDiscovery: true, include: [] },
    appType: 'custom',
    logLevel: 'error',
    plugins: [{
      name: 'test-clear-dialog-shell',
      enforce: 'pre',
      transform(code, id) {
        if (!id.endsWith('/ClearDataModal.vue')) return
        return code.replace(
          /import\s*\{\s*Dialog,[\s\S]*?\}\s*from '@\/components\/ui\/dialog'/,
          'const Dialog = { inheritAttrs: false, render() { return this.$slots.default?.() } }, DialogContent = Dialog, DialogHeader = Dialog, DialogTitle = Dialog, DialogDescription = Dialog, DialogFooter = Dialog',
        )
      },
    }],
  })
  try {
    const { default: ClearDataModal } = await server.ssrLoadModule('/src/components/custom/ClearDataModal.vue')
    const html = await renderToString(createSSRApp(ClearDataModal, {
      open: true,
      selectedCount: 0,
      total: 1,
      filteredEvents: 1,
      filteredChannelRows: 3,
      filteredRawItems: 3,
      hasActiveFilter: true,
      hasPendingFilterChanges: true,
      previewLoading: false,
      previewError: '',
      clearing: false,
    }))
    assert.match(html, /确定清除筛选结果？/)
    assert.match(html, /共 .*1.* 场演出，涉及/)
    assert.match(html, /3.* 条渠道记录/)
    assert.match(html, /本次操作将同时删除对应渠道数据/)
    assert.match(html, /清除筛选 1 场（3 条渠道）/)
    assert.match(html, /尚未点击「筛选」生效/)
  } finally {
    await server.close()
  }
})
