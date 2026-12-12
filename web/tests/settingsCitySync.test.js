import assert from 'node:assert/strict'
import test from 'node:test'
import { fileURLToPath } from 'node:url'
import { createSSRApp } from 'vue'
import { renderToString } from '@vue/server-renderer'
import { createServer } from 'vite'

test('settings offers city sync for all thirteen individual platforms', async () => {
  const server = await createServer({
    root: fileURLToPath(new URL('..', import.meta.url)),
    server: { middlewareMode: true, hmr: false, ws: false, watch: null },
    optimizeDeps: { noDiscovery: true, include: [] },
    appType: 'custom',
    logLevel: 'error',
  })
  try {
    const { default: Settings } = await server.ssrLoadModule('/src/views/SettingsView.vue')
    const html = await renderToString(createSSRApp(Settings))
    const syncButtons = [...html.replace(/<!--.*?-->/g, '').matchAll(/<button\b[^>]*>\s*(同步[^<]*)\s*<\/button>/g)]
      .map(match => match[1].trim())
    assert.deepEqual(syncButtons, [
      '同步大麦', '同步猫眼', '同步秀动', '同步保利城市', '同步大眼睛城市',
      '同步国家大剧院', '同步北京人艺', '同步长安大戏院', '同步吉祥大戏院', '同步北京梅兰芳大剧院',
      '同步中央歌剧院', '同步中山公园音乐堂', '同步北京天桥艺术中心',
    ])
  } finally {
    await server.close()
  }
})
