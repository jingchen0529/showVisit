import assert from 'node:assert/strict'
import test from 'node:test'
import { fileURLToPath } from 'node:url'
import { createSSRApp } from 'vue'
import { renderToString } from '@vue/server-renderer'
import { createServer } from 'vite'

test('crawl screen initializes and renders its ready state before backend requests', async () => {
  // Run the real SFC and its dependencies. SSR exercises setup and rendering
  // without starting onMounted polling, making startup failures testable offline.
  const server = await createServer({
    root: fileURLToPath(new URL('..', import.meta.url)),
    server: { middlewareMode: true, hmr: false, ws: false, watch: null },
    optimizeDeps: { noDiscovery: true, include: [] },
    appType: 'custom',
    logLevel: 'error',
  })

  try {
    const { default: CrawlView } = await server.ssrLoadModule('/src/views/CrawlView.vue')
    const html = await renderToString(createSSRApp(CrawlView))
    assert.match(html, /数据采集系统正处于就绪状态/)
  } finally {
    await server.close()
  }
})
