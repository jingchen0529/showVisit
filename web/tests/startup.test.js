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
    const picker = html.match(/aria-label="采集平台"[^>]*>(.*?)<\/div>/s)?.[1]
    assert.ok(picker)
    const buttons = [...picker.matchAll(/<button\b([^>]*)>(.*?)<\/button>/gs)]
    const labels = buttons.map(([, , label]) => label.replace(/<[^>]*>/g, '').trim())
    assert.deepEqual(
      labels,
      ['全部平台', '大麦网', '猫眼演出', '秀动 ShowStart', '国家大剧院', '北京人艺',
        '长安大戏院', '吉祥大戏院', '北京梅兰芳大剧院', '中央歌剧院', '中山公园音乐堂',
        '保利票务', '大眼睛票务', '北京天桥艺术中心'],
    )
    assert.match(buttons[0][1], /aria-pressed="true"/)
    assert.equal(buttons.filter(([, attrs]) => attrs.includes('aria-pressed="true"')).length, 1)
    assert.match(html, /关键词（可选）/)
  } finally {
    await server.close()
  }
})
