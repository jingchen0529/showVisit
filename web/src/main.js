import { createApp } from 'vue'
import App from './App.vue'
import './style.css'

const app = createApp(App)
let startupFailed = false
app.config.errorHandler = (error, instance, info) => {
  startupFailed = true
  window.__DAXI_REPORT_STARTUP_ERROR__?.(error.message || String(error))
  console.error(`[vue] ${info}`, error)
}
app.mount('#app')
if (!startupFailed) window.__DAXI_STARTUP_DONE__?.()
