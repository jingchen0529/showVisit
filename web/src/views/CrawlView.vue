<script setup>
import { ref, computed, watch, nextTick, onMounted, onUnmounted, defineExpose } from 'vue'
import { save } from '@tauri-apps/plugin-dialog'
import { writeFile } from '@tauri-apps/plugin-fs'
import { api, IN_TAURI } from '../api'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { toast } from '@/components/ui/toast'
import { translateLogText } from '@/utils/logTranslator'
import { buildCrawlPayload, supportedCitiesForPlatform, parseKeywordInput, reconcileSelectedCities } from '@/utils/crawlCapabilities'
import { ALL_SOURCES, SOURCE_LABELS, resolveSources, needsShowstartMetadata, sourceLabel } from '@/utils/sourceCatalog'
import { ScrollArea } from '@/components/ui/scroll-area'
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogFooter,
} from '@/components/ui/dialog'

// 1. 目标平台
const selectedPlatformTab = ref('all')
const selectedPlatforms = computed(() => resolveSources(selectedPlatformTab.value))
const platformChoices = [
  { value: 'all', label: '全部平台' },
  ...ALL_SOURCES.map(value => ({ value, label: SOURCE_LABELS[value] })),
]

// 平台主数据：城市（hot/letter）与分类，来自后端 /api/meta（SQLite 主表）
const platformMeta = ref(null)
const platformMetaLoading = ref(true)
const cityCatalogErrors = ref({})
const cityCatalogLoading = ref([])
const dynamicCitySources = computed(() =>
  ALL_SOURCES.filter(source => Object.hasOwn(platformMeta.value?.[source] || {}, 'cities_synced_at'))
)
const activeDynamicCitySources = computed(() =>
  dynamicCitySources.value.filter(source => selectedPlatforms.value.includes(source))
)
const selectedCitiesSynced = computed(() =>
  Boolean(platformMeta.value?.[selectedPlatformTab.value]?.cities_synced_at)
)
const activeCityCatalogErrors = computed(() =>
  activeDynamicCitySources.value.filter(source => cityCatalogErrors.value[source])
)
const isLoadingActiveCities = computed(() =>
  activeDynamicCitySources.value.some(source => cityCatalogLoading.value.includes(source))
)
let cityRefresh = null

async function loadPlatformMeta() {
  platformMetaLoading.value = true
  try {
    platformMeta.value = await api.getMeta()
    return true
  } catch (e) {
    toast.error('获取平台城市与分类失败：' + (e.message || e))
    return false
  } finally {
    platformMetaLoading.value = false
  }
}

async function syncMissingCityCatalogs(sources = dynamicCitySources.value) {
  if (cityRefresh) return cityRefresh
  const pending = sources.filter(source => !platformMeta.value?.[source]?.cities_synced_at)
  if (!pending.length) return
  cityCatalogLoading.value = pending
  cityRefresh = (async () => {
    // The sync API serializes writes for all platforms.
    for (const source of pending) {
      try {
        await api.syncMeta(source)
        const updated = await api.getMeta(source)
        platformMeta.value = { ...platformMeta.value, ...updated }
        delete cityCatalogErrors.value[source]
      } catch (error) {
        cityCatalogErrors.value[source] = error.message || '同步失败'
      } finally {
        cityCatalogLoading.value = cityCatalogLoading.value.filter(code => code !== source)
      }
    }
  })()
  try {
    await cityRefresh
  } finally {
    cityRefresh = null
  }
}

async function refreshPlatformCities() {
  if (await loadPlatformMeta()) {
    for (const source of dynamicCitySources.value) {
      if (platformMeta.value[source]?.cities_synced_at) delete cityCatalogErrors.value[source]
    }
    await syncMissingCityCatalogs()
  }
}

onMounted(() => {
  refreshPlatformCities()
})

const DAMAI_PRIMARY_CATEGORIES = [
  '曲苑杂坛',
  '话剧歌剧',
  '音乐会',
  '演唱会',
  '展览休闲',
  '体育',
  '舞蹈芭蕾',
  '其他',
  '儿童亲子',
]

// 大麦子类兜底（与 /api/meta 种数据一致，2026-09 对照线上搜索页核实）；
// 主数据可用时以主数据为准。
const DAMAI_SUBCATEGORY_FALLBACKS = {
  曲苑杂坛: ['其他', '戏曲'],
  话剧歌剧: ['话剧', '音乐剧'],
  音乐会: ['其他'],
  演唱会: ['livehouse', '其他', '音乐节'],
  展览休闲: ['展会', '特色体验'],
  体育: ['其他', '球类运动', '电竞'],
  舞蹈芭蕾: ['舞蹈'],
}

const damaiCategories = computed(() => {
  const metaCats = (platformMeta.value?.damai?.categories || [])
    .filter(c => !c.parent && c.name !== '二次元')
    .map(c => c.name)
  const list = metaCats.length > 0 ? metaCats : DAMAI_PRIMARY_CATEGORIES
  return [...new Set(list.filter(Boolean))]
})
const selectedDamaiCategory = ref('all')
// 大麦子类（搜索接口 sctl）：随一级分类联动，仅 ctl 类目有子类行
const selectedDamaiSubcategory = ref('all')
watch(selectedDamaiCategory, () => {
  selectedDamaiSubcategory.value = 'all'
})
const maoyanCategories = computed(() =>
  (platformMeta.value?.maoyan?.categories || []).map(c => c.name)
)
const selectedMaoyanCategory = ref('all')
const selectedShowstartCategory = ref('all')
const selectedShowstartSiteId = ref('') // 秀动剧场/场地筛选，来自 options.cities[].sites
const showstartOptions = ref({ cities: [], styles: [], maoyan_cities: [] })
const showstartOptionsLoaded = ref(false)
const showstartDate = ref('') // 演出时间 YYYY-MM-DD，默认今天
const todayStr = () => {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}
showstartDate.value = todayStr()

const showstartCategories = computed(() => {
  const metaCats = (platformMeta.value?.showstart?.categories || []).map(c => c.name)
  const list = metaCats.length > 0 ? metaCats : (showstartOptions.value?.styles || []).map(s => s.name)
  return [...new Set(list.filter(Boolean))]
})

async function loadShowstartOptions() {
  if (showstartOptionsLoaded.value) return
  try {
    showstartOptions.value = await api.getShowstartOptions()
    showstartOptionsLoaded.value = true
  } catch (e) {
    toast.error('获取平台城市与秀动分类失败：' + (e.message || e))
  }
}

const damaiCategoryValue = computed(() =>
  selectedDamaiCategory.value === 'all' ? '' : selectedDamaiCategory.value
)

// 主题频道（儿童亲子/二次元，走 tn 参数）与线上搜索页一致：没有子类筛选行。
// 主数据缺 param 字段时按大麦官网导航兜底（与后端 _DAMAI_THEME_CATEGORIES 一致）。
const damaiThemeCategories = computed(() => {
  const metaCats = platformMeta.value?.damai?.categories || []
  const themes = metaCats
    .filter(c => !c.parent && c.param === 'tn')
    .map(c => c.name)
  return themes.length > 0 ? themes : ['儿童亲子', '二次元']
})

const damaiSubcategories = computed(() => {
  const parent = selectedDamaiCategory.value
  if (parent === 'all' || damaiThemeCategories.value.includes(parent)) return []
  const metaCats = platformMeta.value?.damai?.categories || []
  const children = metaCats.filter(c => c.parent === parent).map(c => c.name)
  if (children.length > 0) return children
  return DAMAI_SUBCATEGORY_FALLBACKS[parent] || []
})

const damaiSubcategoryValue = computed(() =>
  selectedDamaiSubcategory.value === 'all' ? '' : selectedDamaiSubcategory.value
)

const maoyanCategoryValue = computed(() =>
  selectedMaoyanCategory.value === 'all' ? '' : selectedMaoyanCategory.value
)

const showstartCategoryValue = computed(() =>
  selectedShowstartCategory.value === 'all' ? '' : selectedShowstartCategory.value
)


// 秀动剧场/场地选项：已选单城市时展示该城市的场地列表（多选/全部时 siteId 无法按城市区分，置空）
const showstartSites = computed(() => {
  if (isAllSelected.value || selectedCities.value.length !== 1) return []
  const cityName = selectedCities.value[0]
  const city = (showstartOptions.value?.cities || []).find(c => c.name === cityName)
  return city?.sites || []
})

function setPlatformTab(tab) {
  if (selectedPlatformTab.value === tab) return
  const previousCities = selectedCities.value
  selectedPlatformTab.value = tab
  if (platformMeta.value) {
    selectedCities.value = reconcileSelectedCities(previousCities, availableCities.value, { platformChanged: true })
  }
  searchCityQuery.value = ''
  submitError.value = ''
  if (hasCityChoices.value) scrollToLetter('ALL')
  else activeLetter.value = 'ALL'
  if (needsShowstartMetadata(tab)) loadShowstartOptions()
}

let lastNotifiedJobIdState = ''

function triggerToast(msg, type = 'default') {
  if (type === 'error' || type === 'destructive') toast.error(msg)
  else if (type === 'success') toast.success(msg)
  else if (type === 'warn' || type === 'warning') toast.warn(msg)
  else toast(msg)
}

// 2. 演艺多平台完整城市列表 (热门城市及 A-Z 拼音字母索引)
const activeLetter = ref('ALL')
const alphabetLetters = ['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H', 'J', 'K', 'L', 'M', 'N', 'P', 'Q', 'R', 'S', 'T', 'W', 'X', 'Y', 'Z']
const cityScrollAreaRef = ref(null)
let isProgrammaticScroll = false
let programmaticScrollTimer = null

// 剧场/音乐现场展开/收起状态（默认收起为单行，与图 3 保持一致）
const isTheaterExpanded = ref(false)

const availableCities = computed(() =>
  supportedCitiesForPlatform(selectedPlatforms.value, platformMeta.value || {})
)
const hasCityChoices = computed(() => availableCities.value.length > 1)
const singleCity = computed(() => availableCities.value.length === 1 ? availableCities.value[0] : '')

const availableCitySet = computed(() => new Set(availableCities.value))

// 已选城市列表 (默认 ['北京'])
const selectedCities = ref(['北京'])
const searchCityQuery = ref('')

const isAllSelected = computed(() => {
  return selectedCities.value.length === 1 && selectedCities.value[0] === '全部'
})

// 城市状态初始化后再注册监听；城市/选项变化时清空不属于新城市的场地。
watch([selectedCities, showstartOptions], () => {
  if (selectedShowstartSiteId.value && !showstartSites.value.some(s => s.id === selectedShowstartSiteId.value)) {
    selectedShowstartSiteId.value = ''
  }
}, { flush: 'sync' })

watch(availableCities, (cities) => {
  if (platformMeta.value) selectedCities.value = reconcileSelectedCities(selectedCities.value, cities)
}, { flush: 'sync' })

// 当前平台对应的主数据城市数组（'all' 为各平台城市并集）
const activeMetaCities = computed(() => {
  const meta = platformMeta.value || {}
  const platforms = selectedPlatforms.value
  const out = []
  for (const p of platforms) for (const c of meta[p]?.cities || []) out.push(c)
  return out
})

// 热门城市组 (支持搜索过滤)
const filteredHotCities = computed(() => {
  const query = searchCityQuery.value.trim().toLowerCase()
  const candidates = []
  const seen = new Set()
  for (const city of activeMetaCities.value) {
    if (!city?.hot || seen.has(city.name) || !availableCitySet.value.has(city.name)) continue
    seen.add(city.name)
    candidates.push(city.name)
  }
  if (!query) return candidates
  return candidates.filter(c => c.toLowerCase().includes(query))
})

// 按字母分组 (保留所有字母组，渲染完整列表，支持定位平滑滚动及上下自由浏览)
const groupedAlphabetCategories = computed(() => {
  const query = searchCityQuery.value.trim().toLowerCase()
  const lettersByCity = new Map()
  for (const city of activeMetaCities.value) {
    if (!city?.name || lettersByCity.has(city.name)) continue
    lettersByCity.set(city.name, String(city.letter || '#').toUpperCase())
  }
  const grouped = new Map()
  for (const city of availableCities.value) {
    if (query && !city.toLowerCase().includes(query)) continue
    const letter = lettersByCity.get(city) || '#'
    if (!grouped.has(letter)) grouped.set(letter, [])
    grouped.get(letter).push(city)
  }
  const order = [...alphabetLetters, '#']
  return order
    .filter(letter => grouped.has(letter))
    .map(letter => ({ letter, matchingCities: grouped.get(letter) }))
})

const displayedAlphabetLetters = computed(() =>
  groupedAlphabetCategories.value.map(group => group.letter)
)

function scrollToLetter(letter) {
  activeLetter.value = letter
  nextTick(() => {
    if (!cityScrollAreaRef.value) return
    const scrollEl = cityScrollAreaRef.value.$el || cityScrollAreaRef.value
    const viewport = scrollEl.querySelector?.('[data-radix-scroll-area-viewport]') || scrollEl

    if (!viewport) return

    isProgrammaticScroll = true
    clearTimeout(programmaticScrollTimer)
    programmaticScrollTimer = setTimeout(() => {
      isProgrammaticScroll = false
    }, 700)

    if (letter === 'ALL') {
      viewport.scrollTo({ top: 0, behavior: 'smooth' })
      return
    }

    const targetId = `city-group-${letter}`
    const targetEl = viewport.querySelector(`#${targetId}`)
    if (targetEl) {
      const viewportRect = viewport.getBoundingClientRect()
      const targetRect = targetEl.getBoundingClientRect()
      const targetScrollTop = Math.max(
        0,
        targetRect.top - viewportRect.top + viewport.scrollTop - 12
      )
      viewport.scrollTo({ top: targetScrollTop, behavior: 'smooth' })
    }
  })
}

function handleCityAreaScroll(e) {
  if (isProgrammaticScroll) return
  const viewport = e.target
  if (!viewport) return

  const viewportRect = viewport.getBoundingClientRect()
  const groupElements = viewport.querySelectorAll('[id^="city-group-"]')

  let currentActive = 'ALL'
  let minDiff = Infinity

  groupElements.forEach(el => {
    const rect = el.getBoundingClientRect()
    const diff = Math.abs(rect.top - viewportRect.top)
    if (rect.top <= viewportRect.top + 60 && diff < minDiff) {
      minDiff = diff
      const id = el.id.replace('city-group-', '')
      currentActive = id
    }
  })

  if (currentActive) {
    activeLetter.value = currentActive
  }
}

watch(cityScrollAreaRef, (area, _, onCleanup) => {
  if (!area) return
  const scrollEl = area.$el || area
  const viewport = scrollEl.querySelector?.('[data-radix-scroll-area-viewport]') || scrollEl
  viewport.addEventListener('scroll', handleCityAreaScroll, { passive: true })
  onCleanup(() => viewport.removeEventListener('scroll', handleCityAreaScroll))
}, { flush: 'post' })

onUnmounted(() => {
  clearTimeout(programmaticScrollTimer)
})

function selectCity(city) {
  selectedCities.value = [city]
}

// 执行参数：采集页数上限 (空字符串 = 全量)
const maxPagesInput = ref('10')
const keywordInput = ref('')
// 大麦防风控参数：增量跳过（跳过 24h 内已完整老项目）、超稳低频节拍、按真实 HTTP 请求配额安全分批
const incrementalDetail = ref(true)
const paceProfile = ref('safe')
const detailMaxRequestsInput = ref('45')

// 大麦待补全详情断点概况（来自 GET /api/crawl/pending）
const pendingDamai = ref({
  pending_count: 0,
  checkpoint_count: 0,
  db_pending_count: 0,
  state: '',
  deferred: false,
  resume_after: null,
  updated_at: null,
  last_block_summary: '',
  cities: [],
})
const resumeMaxRequests = ref('45')
const resumingPending = ref(false)

const includesDamai = computed(() => selectedPlatforms.value.includes('damai'))
const hasPendingDamai = computed(() => Number(pendingDamai.value?.pending_count || 0) > 0)
const pendingCooldownLabel = computed(() => {
  const raw = pendingDamai.value?.resume_after
  if (!raw) return ''
  try {
    const d = new Date(raw)
    if (Number.isNaN(d.getTime())) return String(raw)
    return d.toLocaleTimeString('zh-CN', { hour12: false })
  } catch {
    return String(raw)
  }
})

// 冰拓凭据检查状态
const bingtuoStatus = ref({ hasCredentials: false, username: '' })
const isCheckingBingtuo = ref(false)
const bingtuoPoints = ref(null)
const bingtuoBalanceState = ref('idle') // idle | loading | ready | unconfigured | error
const bingtuoBalanceError = ref('')

const bingtuoPointsDisplay = computed(() => {
  if (bingtuoBalanceState.value === 'loading') return '...'
  if (bingtuoPoints.value === null || bingtuoPoints.value === undefined) return '--'
  const points = Number(bingtuoPoints.value)
  return Number.isFinite(points) ? points.toLocaleString() : String(bingtuoPoints.value)
})

const bingtuoBalanceHint = computed(() => {
  if (bingtuoBalanceState.value === 'loading') return '正在查询平台余额'
  if (bingtuoBalanceState.value === 'unconfigured') return '请先在系统设置中配置'
  if (bingtuoBalanceState.value === 'error') return '查询失败，点击卡片重试'
  if (bingtuoBalanceState.value === 'ready') return '点击卡片可刷新余额'
  return '等待查询余额'
})

// ---- 真实采集任务状态（对接后端 /api/crawl）----
const activeJob = ref(null)   // 当前/最近一次任务记录
const liveJob = ref(null)     // 后端当前运行任务；与用户选中的历史详情分离
const jobs = ref([])          // 历史任务列表
const selectedJobId = ref('') // 用户正在查看的任务；列表摘要不能覆盖其详细日志
const totalShows = ref(0)     // 库内已采集演出总数
const todayShows = ref(0)     // 今日首次入库的数据数（按首采时间，与台账口径一致）
const todayConfirmedShows = ref(0) // 今日被抓到确认过的数据数（含历史数据重采确认）
const starting = ref(false)
const submitError = ref('')
const logConsoleEl = ref(null)
const exportingLogs = ref(false)
let pollTimer = null

// 后端 JobState → 中文
const STATE_LABELS = {
  pending: '排队中', running: '抓取中',
  succeeded: '已完成', partial: '部分完成', failed: '异常', cancelled: '已取消'
}

// 是否有任务在跑
const isCrawling = computed(() =>
  !!liveJob.value && ['pending', 'running'].includes(liveJob.value.state)
)

function sourcesLabel(sources) {
  return (sources || [])
    .map(sourceLabel)
    .join('/') || '大麦网'
}

function taskResultCounts(result = {}) {
  const imported = Number(result.show_count ?? 0) || 0
  const breakdown = result.ledger_hidden_by_category || {}
  const breakdownHidden = Object.values(breakdown)
    .reduce((sum, value) => sum + (Number(value) || 0), 0)
  const hidden = Number(result.ledger_hidden_count ?? breakdownHidden) || 0
  const visible = Number(result.ledger_visible_count ?? Math.max(0, imported - hidden)) || 0
  // 库存对照：后端不支持统计（JSON 后端）或旧任务结果时为 null，展示层跳过
  const hasStock = result.duplicate_count != null && result.db_rows_after != null
  const duplicate = hasStock ? Number(result.duplicate_count) || 0 : null
  const added = hasStock
    ? (Number(result.new_count ?? Math.max(0, imported - duplicate)) || 0)
    : null
  const dbBefore = hasStock ? Number(result.db_rows_before) || 0 : null
  const dbAfter = hasStock ? Number(result.db_rows_after) || 0 : null
  const dbVisibleBefore = hasStock ? Number(result.db_visible_before ?? dbBefore) || 0 : null
  const dbVisibleAfter = hasStock ? Number(result.db_visible_after ?? dbAfter) || 0 : null
  return {
    imported,
    visible,
    hidden,
    hasStock,
    duplicate,
    added,
    dbBefore,
    dbAfter,
    dbVisibleBefore,
    dbVisibleAfter,
  }
}

function formatDateTime(ts) {
  if (!ts) return '-'
  try {
    const d = new Date(ts)
    if (Number.isNaN(d.getTime())) return String(ts)
    const yyyy = d.getFullYear()
    const mm = String(d.getMonth() + 1).padStart(2, '0')
    const dd = String(d.getDate()).padStart(2, '0')
    const hh = String(d.getHours()).padStart(2, '0')
    const min = String(d.getMinutes()).padStart(2, '0')
    const ss = String(d.getSeconds()).padStart(2, '0')
    return `${yyyy}-${mm}-${dd} ${hh}:${min}:${ss}`
  } catch {
    return String(ts)
  }
}

// ---- 日志清空与复制 ----
const isLogCleared = ref(false)
const isUserScrolledUpLogConsole = ref(false)

function handleLogConsoleScroll(e) {
  const el = e?.target || logConsoleEl.value
  if (!el) return
  const distanceFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight
  // 距离底部大于 30px 时判定为用户主动向上翻页查看历史日志，暂停强制置底
  isUserScrolledUpLogConsole.value = distanceFromBottom > 15
}

function scrollToLogBottom() {
  isUserScrolledUpLogConsole.value = false
  nextTick(() => {
    const el = logConsoleEl.value
    if (el) el.scrollTop = el.scrollHeight
  })
}

function activateJobRecord(job) {
  const currentId = activeJob.value?.id || ''
  const nextId = job?.id || ''
  if (nextId && nextId !== currentId) {
    // 新任务必须使用全新的日志视图；之前点过 Clear 也不能影响新任务。
    isLogCleared.value = false
    isUserScrolledUpLogConsole.value = false
  }
  activeJob.value = job
}

function clearLogs() {
  isLogCleared.value = true
  isUserScrolledUpLogConsole.value = false
  triggerToast('✓ 已成功清空实时日志输出', 'success')
}

async function copyLogs() {
  if (displayLogs.value.length === 0) {
    triggerToast('当前没有可复制的日志内容', 'warn')
    return
  }
  const text = displayLogs.value
    .map(l => `[${l.time}] [${l.levelLabel || mapLogLevelLabel(l.type)}] ${l.text}`)
    .join('\n')
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(text)
    } else {
      const ta = document.createElement('textarea')
      ta.value = text
      document.body.appendChild(ta)
      ta.select()
      document.execCommand('copy')
      document.body.removeChild(ta)
    }
    triggerToast('✓ 已成功将实时日志复制到剪贴板！', 'success')
  } catch {
    triggerToast('复制日志失败，请手动选择复制', 'error')
  }
}

function buildTaskLogExport(job) {
  const rows = Array.isArray(job?.logs) ? job.logs : []
  const taskId = job?.id ? `任务-${job.id.slice(0, 8).toUpperCase()}` : '未知任务'
  const sources = sourcesLabel(job?.job?.sources)
  const cities = Array.isArray(job?.job?.cities) && job.job.cities.length
    ? job.job.cities.join('、')
    : '全国'
  const pages = !job?.job?.max_pages || job.job.max_pages <= 0
    ? '全部'
    : String(job.job.max_pages)
  const state = STATE_LABELS[job?.state] || job?.state || '未知'
  const result = job?.result || {}
  const resultCounts = taskResultCounts(result)
  const lines = [
    '大喜演出数据采集 - 任务运行日志',
    '========================================',
    `任务编号：${taskId}`,
    `任务状态：${state}`,
    `目标平台：${sources}`,
    `目标城市：${cities}`,
    `采集分类：${[job?.job?.category, job?.job?.subcategory].filter(Boolean).join('/') || '全部分类'}`,
    `采集页数：${pages} 页/城`,
    `创建时间：${formatDateTime(job?.created_at)}`,
    `开始时间：${formatDateTime(job?.started_at)}`,
    `结束时间：${formatDateTime(job?.finished_at)}`,
    `原始数据：${result.raw_count ?? 0} 条`,
    `入库：${resultCounts.imported} 条`,
    ...(resultCounts.hasStock
      ? [
        `与库内数据重复：${resultCounts.duplicate} 条`,
        `新增：${resultCounts.added} 条`,
        `库内数据（采集前 → 采集后）：${resultCounts.dbBefore} → ${resultCounts.dbAfter} 条`,
        ...(resultCounts.dbVisibleBefore !== resultCounts.dbBefore
          || resultCounts.dbVisibleAfter !== resultCounts.dbAfter
          ? [`库内台账可见（采集前 → 采集后）：${resultCounts.dbVisibleBefore} → ${resultCounts.dbVisibleAfter} 条`]
          : []),
      ]
      : []),
    `台账可见：${resultCounts.visible} 条`,
    `隐藏展览休闲/体育：${resultCounts.hidden} 条`,
    `错误摘要：${job?.error ? translateLogText(job.error) : '无'}`,
    `日志条数：${rows.length} 条`,
    '',
    '================ 运行日志 ================',
    '',
  ]

  for (const row of rows) {
    const time = formatDateTime(row?.ts)
    const level = mapLogLevelLabel(row?.level)
    const text = translateLogText(row?.text || '')
    lines.push(`[${time}] [${level}] ${text}`)
  }

  return lines.join('\r\n')
}

function taskLogFilename(job) {
  const id = job?.id ? job.id.slice(0, 8).toUpperCase() : '未知'
  const date = new Date(job?.started_at || job?.created_at || Date.now())
  const pad = value => String(value).padStart(2, '0')
  const stamp = Number.isNaN(date.getTime())
    ? '未知时间'
    : `${date.getFullYear()}${pad(date.getMonth() + 1)}${pad(date.getDate())}_${pad(date.getHours())}${pad(date.getMinutes())}${pad(date.getSeconds())}`
  const state = STATE_LABELS[job?.state] || '运行中'
  return `任务-${id}_${stamp}_${state}.txt`
}

async function exportCurrentTaskLogs() {
  const job = activeJob.value
  const rows = Array.isArray(job?.logs) ? job.logs : []
  if (!job || rows.length === 0) {
    triggerToast('当前任务还没有可导出的日志', 'warn')
    return
  }

  const filename = taskLogFilename(job)
  const content = `\uFEFF${buildTaskLogExport(job)}`
  exportingLogs.value = true
  try {
    if (IN_TAURI) {
      const path = await save({
        title: '导出当前任务日志',
        defaultPath: filename,
        filters: [{ name: '文本日志', extensions: ['txt'] }],
      })
      if (!path) return
      await writeFile(path, new TextEncoder().encode(content))
    } else {
      const blob = new Blob([content], { type: 'text/plain;charset=utf-8' })
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = filename
      document.body.appendChild(link)
      link.click()
      link.remove()
      URL.revokeObjectURL(url)
    }
    triggerToast(`✓ 当前任务日志已导出：${filename}`, 'success')
  } catch (e) {
    triggerToast(`导出任务日志失败：${e?.message || e}`, 'error')
  } finally {
    exportingLogs.value = false
  }
}

function mapLogLevel(level) {
  const u = String(level || 'INFO').toUpperCase()
  if (u === 'WARNING' || u === 'WARN') return 'WARN'
  if (u === 'ERROR' || u === 'CRITICAL') return 'ERROR'
  if (u === 'DEBUG') return 'DEBUG'
  return 'INFO'
}

function mapLogLevelLabel(level) {
  const normalized = mapLogLevel(level)
  if (normalized === 'ERROR') return '错误'
  if (normalized === 'WARN') return '警告'
  if (normalized === 'DEBUG') return '调试'
  if (normalized === 'SUCCESS') return '成功'
  return '信息'
}

function formatLogTime(ts) {
  if (!ts) {
    const d = new Date()
    return d.toLocaleTimeString('zh-CN', { hour12: false })
  }
  try {
    const d = new Date(ts)
    if (Number.isNaN(d.getTime())) return String(ts).slice(11, 19) || ts
    return d.toLocaleTimeString('zh-CN', { hour12: false })
  } catch {
    return String(ts).slice(11, 19) || ''
  }
}

// 实时日志
const logs = computed(() => {
  const out = []
  const j = activeJob.value
  if (!j) {
    out.push({
      type: 'INFO',
      time: formatLogTime(),
      text: '数据采集系统就绪。在上方配置要采集的平台、城市及页数后，点击【开始数据采集任务】发起采集。'
    })
    return out
  }

  const engineLogs = Array.isArray(j.logs) ? j.logs : []
  if (engineLogs.length > 0) {
    for (const row of engineLogs) {
      out.push({
        type: mapLogLevel(row.level),
        levelLabel: mapLogLevelLabel(row.level),
        time: formatLogTime(row.ts),
        text: translateLogText(row.text || '')
      })
    }
    return out
  }

  out.push({
    type: 'INFO',
    levelLabel: '信息',
    time: formatLogTime(j.started_at || j.created_at),
    text: `任务 ${j.id.slice(0, 8)}，状态：${STATE_LABELS[j.state] || '未知'}，城市：${(j.job?.cities || []).join('、') || '全国'}`
  })
  return out
})

const displayLogs = computed(() => {
  if (isLogCleared.value) return []
  return logs.value
})

watch(
  logs,
  async () => {
    await nextTick()
    const el = logConsoleEl.value
    // 只有当用户没有主动向上滚动查看历史日志时，才自动随新日志刷到底部
    if (el && !isUserScrolledUpLogConsole.value) {
      el.scrollTop = el.scrollHeight
    }
  },
  { deep: true }
)

// 统计数据
const stat = computed(() => {
  const j = activeJob.value
  return {
    total: totalShows.value,
    lastImported: j?.result?.show_count ?? 0,
    state: j ? (STATE_LABELS[j.state] || j.state) : '空闲'
  }
})

// 真实任务成功率（基于历史已结束的任务）
const computedSuccessRate = computed(() => {
  const finished = jobs.value.filter(j => ['succeeded', 'partial', 'failed'].includes(j.state))
  if (finished.length === 0) return '100.0'
  const succ = finished.filter(j => j.state === 'succeeded').length
  return ((succ / finished.length) * 100).toFixed(1)
})

async function refreshPending() {
  try {
    const data = await api.pendingCrawl()
    if (data && data.damai) {
      pendingDamai.value = data.damai
    }
  } catch {
    // 兼容旧后端（未提供 /api/crawl/pending 时静默忽略）
  }
}

async function refreshTotal() {
  try {
    const data = await api.getStats()
    totalShows.value = data.total_shows || 0
    todayShows.value = data.today_shows || 0
    // 旧后端没有这个字段，退回今日新增，卡片不至于显示 0
    todayConfirmedShows.value = data.today_confirmed_shows ?? data.today_shows ?? 0
  } catch {
    try {
      const data = await api.listShows({ limit: 1, offset: 0 })
      totalShows.value = data.total || 0
      todayShows.value = 0
      todayConfirmedShows.value = 0
    } catch {
      // 忽略
    }
  }
}

let isFirstLoad = true

async function refreshJobs() {
  try {
    const [activeResp, listResp] = await Promise.all([api.activeCrawl(), api.listCrawls()])
    jobs.value = listResp.items || []
    const previousJob = activeJob.value
    liveJob.value = activeResp.active || null
    let j = null
    if (liveJob.value && (!selectedJobId.value || selectedJobId.value === liveJob.value.id)) {
      j = liveJob.value
      selectedJobId.value = liveJob.value.id
    } else {
      const selectedSummary = jobs.value.find(job => job.id === selectedJobId.value)
      if (
        selectedSummary &&
        previousJob?.id === selectedSummary.id &&
        Array.isArray(previousJob.logs) &&
        previousJob.state === selectedSummary.state
      ) {
        j = { ...selectedSummary, logs: previousJob.logs }
      } else if (selectedSummary) {
        try {
          j = await api.getCrawl(selectedSummary.id)
        } catch {
          j = previousJob?.id === selectedSummary.id ? previousJob : selectedSummary
        }
      } else {
        j = liveJob.value || (jobs.value.length ? jobs.value[0] : null)
        selectedJobId.value = j?.id || ''
      }
    }
    activateJobRecord(j)
    if (
      previousJob?.id &&
      previousJob.id === j?.id &&
      previousJob.state !== j.state &&
      ['succeeded', 'partial', 'failed', 'cancelled'].includes(j.state)
    ) {
      refreshBingtuoBalance()
      refreshPending()
    }
    if (isFirstLoad && j) {
      lastNotifiedJobIdState = `${j.id}:${j.state}`
      isFirstLoad = false
    }
  } catch (e) {
    // 忽略
  }
}

async function startCrawl() {
  if (starting.value || isLoadingActiveCities.value) return
  if (selectedCities.value.length === 0) {
    submitError.value = '请至少选择一个城市'
    return
  }
  starting.value = true
  submitError.value = ''

  let citiesToSubmit = []
  if (selectedCities.value.includes('全部') || selectedCities.value.length === 0) {
    citiesToSubmit = availableCities.value
  } else {
    citiesToSubmit = selectedCities.value
  }

  try {
    const payload = buildCrawlPayload({
      platforms: selectedPlatforms.value,
      cities: citiesToSubmit,
      keywords: parseKeywordInput(keywordInput.value),
      category: selectedPlatformTab.value === 'damai'
        ? damaiCategoryValue.value
        : selectedPlatformTab.value === 'maoyan'
          ? maoyanCategoryValue.value
          : selectedPlatformTab.value === 'showstart'
            ? showstartCategoryValue.value
            : '',
      subcategory: selectedPlatformTab.value === 'damai' ? damaiSubcategoryValue.value : '',
      siteId: selectedShowstartSiteId.value,
      showstartDate: showstartDate.value,
      maxPages: maxPagesInput.value,
      headed: true,
      ...(includesDamai.value
        ? {
            incrementalDetail: incrementalDetail.value,
            detailBatchLimit: '',
            detailMaxRequests: detailMaxRequestsInput.value,
            paceProfile: paceProfile.value,
          }
        : {}),
    })
    const submittedJob = await api.startCrawl({ ...payload, scope_to_platform_cities: true })
    // 提交接口已返回新任务及首批日志，立即切换，不等待下一轮轮询。
    activateJobRecord(submittedJob)
    liveJob.value = submittedJob
    selectedJobId.value = submittedJob.id
    jobs.value = [submittedJob, ...jobs.value.filter(job => job.id !== submittedJob.id)]
    const hint = isAllSelected.value ? '全部城市' : `${citiesToSubmit.length} 城`
    const categoryHint = selectedPlatformTab.value === 'damai'
      ? ` · 大麦${[damaiCategoryValue.value, damaiSubcategoryValue.value].filter(Boolean).join('/') || '全部分类'}`
      : selectedPlatformTab.value === 'maoyan'
        ? ` · 猫眼${maoyanCategoryValue.value || '全部分类'}`
        : selectedPlatformTab.value === 'showstart'
          ? ` · 秀动${showstartCategoryValue.value || '全部分类'}`
          : ''
    toast.success(`已启动采集（${hint}${categoryHint} · 最多 ${payload.max_pages || '全部'} 页/城）`)
    await refreshJobs()
    refreshPending()
  } catch (e) {
    submitError.value = e.message || '启动采集失败'
  } finally {
    starting.value = false
  }
}

async function resumePendingDetail() {
  if (resumingPending.value || isCrawling.value) return
  resumingPending.value = true
  submitError.value = ''
  try {
    const maxReq = resumeMaxRequests.value === '' ? 0 : Number(resumeMaxRequests.value)
    const normalizedMaxReq = Number.isFinite(maxReq) && maxReq >= 0 ? maxReq : 45
    const submittedJob = await api.resumePendingCrawl({
      batch_limit: 0,
      max_requests: normalizedMaxReq,
      pace_profile: paceProfile.value || 'safe',
      headed: true,
    })
    activateJobRecord(submittedJob)
    liveJob.value = submittedJob
    selectedJobId.value = submittedJob.id
    jobs.value = [submittedJob, ...jobs.value.filter(job => job.id !== submittedJob.id)]
    toast.success(
      normalizedMaxReq > 0
        ? `已启动大麦详情续采（本批安全请求配额 ${normalizedMaxReq} 次，100% 逐场精确）`
        : '已启动大麦详情续采（本批请求配额不限，100% 逐场精确）'
    )
    await refreshJobs()
    refreshPending()
  } catch (e) {
    const msg = e.message || '启动断点续采失败'
    submitError.value = msg
    toast.error(msg)
  } finally {
    resumingPending.value = false
  }
}

async function stopCrawl() {
  const j = liveJob.value
  if (!j) return
  try {
    await api.cancelCrawl(j.id)
    toast.warn('已成功发出停止采集指令')
    await refreshJobs()
    refreshPending()
  } catch (e) {
    submitError.value = e.message || '取消失败'
  }
}

function onEngineButton() {
  if (isCrawling.value) stopCrawl()
  else startCrawl()
}

async function checkBingtuo() {
  isCheckingBingtuo.value = true
  try {
    const info = await api.getBingtuoCredentials()
    const hasCredentials = !!(info.username && info.has_password)
    bingtuoStatus.value = {
      hasCredentials,
      username: info.username || ''
    }
    return hasCredentials
  } catch {
    bingtuoStatus.value = { hasCredentials: false, username: '' }
    return false
  } finally {
    isCheckingBingtuo.value = false
  }
}

async function refreshBingtuoBalance() {
  if (bingtuoBalanceState.value === 'loading') return
  bingtuoBalanceState.value = 'loading'
  bingtuoBalanceError.value = ''
  try {
    const data = await api.getBingtuoBalance()
    if (!data.configured) {
      bingtuoPoints.value = null
      bingtuoBalanceState.value = 'unconfigured'
      return
    }
    if (data.error) {
      bingtuoPoints.value = null
      bingtuoBalanceState.value = 'error'
      bingtuoBalanceError.value = data.error
      return
    }
    bingtuoPoints.value = data.points ?? 0
    bingtuoBalanceState.value = 'ready'
  } catch (e) {
    bingtuoPoints.value = null
    bingtuoBalanceState.value = 'error'
    bingtuoBalanceError.value = e?.message || '余额查询失败'
  }
}

async function checkBingtuoCredentials() {
  const [hasCredentials] = await Promise.all([
    checkBingtuo(),
    refreshBingtuoBalance(),
  ])
  return hasCredentials
}

const manualCaptchaModalOpen = ref(false)
const dismissedManualCaptchaKey = ref('')
const manualCaptchaAlertKey = computed(() => {
  const alert = liveJob.value?.manual_captcha_required
  if (!alert?.required) return ''
  return alert.updated_at || `${liveJob.value?.id || ''}:${alert.provider || ''}:${alert.reason || ''}`
})
const manualCaptchaReason = computed(() => {
  return liveJob.value?.manual_captcha_required?.reason || '验证码自动处理未完成，需要人工介入。'
})

watch(
  manualCaptchaAlertKey,
  (alertKey) => {
    if (alertKey && alertKey !== dismissedManualCaptchaKey.value) {
      manualCaptchaModalOpen.value = true
    } else if (!alertKey) {
      manualCaptchaModalOpen.value = false
      dismissedManualCaptchaKey.value = ''
    }
  },
  { immediate: true }
)

function dismissManualCaptchaModal() {
  dismissedManualCaptchaKey.value = manualCaptchaAlertKey.value
  manualCaptchaModalOpen.value = false
}

async function cancelCurrentCrawlFromModal() {
  if (liveJob.value?.id) {
    try {
      await api.cancelCrawl(liveJob.value.id)
      triggerToast('已成功提交取消操作', 'warn')
    } catch (e) {
      triggerToast(e.message || '取消任务失败', 'error')
    }
  }
  dismissManualCaptchaModal()
}

onMounted(() => {
  checkBingtuoCredentials()
  if (needsShowstartMetadata(selectedPlatformTab.value)) loadShowstartOptions()
  refreshTotal()
  refreshJobs()
  refreshPending()
  pollTimer = setInterval(() => {
    refreshTotal()
    refreshJobs()
    refreshPending()
  }, 2500)
})

onUnmounted(() => {
  if (pollTimer) clearInterval(pollTimer)
})

defineExpose({
  refreshTotal,
  refreshJobs,
  checkBingtuo,
  checkBingtuoCredentials,
  refreshBingtuoBalance,
  refreshPlatformCities,
})
</script>

<template>
  <div class="crawl-view-container flex flex-col gap-5 p-5 bg-[#f8fafc] h-full overflow-y-auto min-h-0 pb-10">

    <!-- 1. 顶部状态 Banner (Top Banner Header - Dynamic Theme System Color Glassmorphism Card) -->
    <div
      class="top-status-banner relative rounded-2xl p-6 md:p-7 text-white shadow-lg overflow-hidden transition-all shrink-0 border border-white/10"
      :style="{ background: 'linear-gradient(135deg, var(--primary) 0%, var(--primary-hover, var(--primary)) 100%)' }"
    >
      <!-- 动态发光底纹 -->
      <div class="absolute -right-16 -top-16 w-80 h-80 bg-white/10 rounded-full blur-3xl pointer-events-none"></div>
      <div class="absolute left-1/3 -bottom-20 w-80 h-80 bg-black/10 rounded-full blur-3xl pointer-events-none"></div>

      <div class="relative z-10 flex flex-col lg:flex-row items-start lg:items-center justify-between gap-6">
        <!-- 左侧标题与描述 -->
        <div class="banner-left max-w-xl">
          <div class="inline-flex items-center gap-2 px-3 py-1 rounded-full text-xs font-semibold tracking-wide mb-3 border border-white/25 bg-black/15 backdrop-blur-md text-white">
            <span class="relative flex h-2 w-2">
              <span class="animate-ping absolute inline-flex h-full w-full rounded-full bg-white opacity-75"></span>
              <span class="relative inline-flex rounded-full h-2 w-2 bg-white"></span>
            </span>
            <span>{{ isCrawling ? '采集引擎正在运行中' : '数据采集系统就绪待命' }}</span>
          </div>

          <h1 class="text-xl md:text-2xl font-black tracking-tight text-white flex items-center gap-2">
            {{ isCrawling ? '演艺数据实时采集任务执行中' : '数据采集系统正处于就绪状态' }}
          </h1>
          <p class="text-xs md:text-sm text-white/85 mt-2 leading-relaxed font-normal">
            支持大麦、猫眼、秀动及 10 个剧院与票务来源，按城市、关键词和页数采集，在运行日志中查看进度与结果。
          </p>
        </div>

        <!-- 右侧核心指标卡片 (系统主题透明 Glass Cards) -->
        <div class="banner-right-stats grid grid-cols-2 lg:grid-cols-4 gap-3.5 w-full lg:w-auto">

          <!-- 指标 1：活跃采集任务 -->
          <div class="stat-card bg-white/15 backdrop-blur-md border border-white/20 rounded-xl p-4 min-w-[150px] flex flex-col justify-between hover:bg-white/20 transition-all shadow-xs">
            <div class="flex items-center justify-between text-xs text-white/90 font-medium">
              <span>活跃采集任务</span>
              <svg class="w-4 h-4 text-white/80" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M13 10V3L4 14h7v7l9-11h-7z" />
              </svg>
            </div>
            <div class="flex items-baseline gap-1 mt-2.5 mb-1.5">
              <span class="text-2xl font-black tracking-tight text-white font-mono">{{ isCrawling ? '1' : '0' }}</span>
              <span class="text-xs text-white/80 font-medium">个</span>
            </div>
            <div class="text-[11px] text-white/85 flex items-center gap-1.5 mt-0.5">
              <span class="w-1.5 h-1.5 rounded-full bg-white" :class="{ 'animate-pulse': isCrawling }"></span>
              <span>{{ isCrawling ? '线程并发中' : '资源就绪待命' }}</span>
            </div>
          </div>

          <!-- 指标 2：今日已采集数据 -->
          <div class="stat-card bg-white/15 backdrop-blur-md border border-white/20 rounded-xl p-4 min-w-[160px] flex flex-col justify-between hover:bg-white/20 transition-all shadow-xs">
            <div class="flex items-center justify-between text-xs text-white/90 font-medium">
              <span>今日新增数据</span>
              <svg class="w-4 h-4 text-white/80" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M4 7v10c0 2.21 3.582 4 8 4s8-1.79 8-4V7M4 7c0 2.21 3.582 4 8 4s8-1.79 8-4M4 7c0-2.21 3.582-4 8-4s-8-1.79-8-4" />
              </svg>
            </div>
            <div class="flex items-baseline gap-1 mt-2.5 mb-1.5">
              <span class="text-2xl font-black tracking-tight text-white font-mono">{{ todayShows.toLocaleString() }}</span>
              <span class="text-xs text-white/80 font-medium">条</span>
            </div>
            <div class="text-[11px] text-white/85">
              今日确认 {{ todayConfirmedShows.toLocaleString() }} 条 · 库内总计 {{ totalShows.toLocaleString() }} 条
            </div>
          </div>

          <!-- 指标 3：采集成功率 -->
          <div class="stat-card bg-white/15 backdrop-blur-md border border-white/20 rounded-xl p-4 min-w-[150px] flex flex-col justify-between hover:bg-white/20 transition-all shadow-xs">
            <div class="flex items-center justify-between text-xs text-white/90 font-medium">
              <span>采集成功率</span>
              <svg class="w-4 h-4 text-white/80" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z" />
              </svg>
            </div>
            <div class="flex items-baseline gap-1 mt-2.5 mb-1.5">
              <span class="text-2xl font-black tracking-tight text-white font-mono">{{ computedSuccessRate }}</span>
              <span class="text-xs text-white/80 font-medium">%</span>
            </div>
            <div class="text-[11px] text-white/85">
              基于 {{ jobs.filter(j => ['succeeded', 'partial', 'failed'].includes(j.state)).length }} 次历史任务
            </div>
          </div>

          <!-- 指标 4：冰拓剩余点数 -->
          <button
            type="button"
            class="stat-card bg-white/15 backdrop-blur-md border border-white/20 rounded-xl p-4 min-w-[150px] flex flex-col justify-between hover:bg-white/20 transition-all shadow-xs text-left disabled:cursor-wait"
            :disabled="bingtuoBalanceState === 'loading'"
            :title="bingtuoBalanceError || '点击刷新冰拓剩余点数'"
            @click="refreshBingtuoBalance"
          >
            <div class="flex items-center justify-between text-xs text-white/90 font-medium w-full">
              <span>冰拓剩余点数</span>
              <svg class="w-4 h-4 text-white/80" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <circle cx="12" cy="12" r="9" stroke-width="2" />
                <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M8.5 9.5h6a2 2 0 0 1 0 4h-5a2 2 0 0 0 0 4h6M12 7v2.5M12 17.5V20" />
              </svg>
            </div>
            <div class="flex items-baseline gap-1 mt-2.5 mb-1.5">
              <span class="text-2xl font-black tracking-tight text-white font-mono">{{ bingtuoPointsDisplay }}</span>
              <span class="text-xs text-white/80 font-medium">点</span>
            </div>
            <div class="text-[11px] text-white/85 flex items-center gap-1.5 mt-0.5">
              <span
                class="w-1.5 h-1.5 rounded-full bg-white"
                :class="{ 'animate-pulse': bingtuoBalanceState === 'loading' }"
              ></span>
              <span>{{ bingtuoBalanceHint }}</span>
            </div>
          </button>

        </div>
      </div>
    </div>

    <!-- 1.5 大麦断点续采提示横幅（库内或断点存在未补全详情的大麦项目时自动浮现） -->
    <div
      v-if="hasPendingDamai"
      class="w-full shrink-0 rounded-2xl border border-amber-200 bg-amber-50/90 px-5 py-4 shadow-sm flex flex-col lg:flex-row lg:items-center justify-between gap-4"
    >
      <div class="flex items-start gap-3.5 min-w-0">
        <div class="w-9 h-9 rounded-xl bg-amber-500/15 text-amber-700 border border-amber-300/60 flex items-center justify-center shrink-0 mt-0.5">
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><circle cx="12" cy="12" r="10"/><line x1="10" y1="15" x2="10" y2="9"/><line x1="14" y1="15" x2="14" y2="9"/></svg>
        </div>
        <div class="space-y-1 min-w-0">
          <div class="flex flex-wrap items-center gap-2">
            <span
              class="inline-flex items-center px-2 py-0.5 rounded-md text-[11px] font-bold border"
              :class="
                pendingDamai.state === 'batch_paused'
                  ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                  : pendingDamai.state === 'suspended'
                    ? 'bg-rose-50 text-rose-700 border-rose-200'
                    : 'bg-amber-500/15 text-amber-800 border-amber-300/70'
              "
            >
              {{
                pendingDamai.state === 'batch_paused'
                  ? '安全配额已停批'
                  : pendingDamai.state === 'suspended'
                    ? '上次触发风控'
                    : '断点可续采'
              }}
            </span>
            <span class="text-sm font-bold text-slate-900">
              发现 {{ pendingDamai.pending_count }} 个待补全详情的大麦项目
            </span>
            <span
              v-if="pendingDamai.deferred && pendingCooldownLabel"
              class="px-2 py-0.5 rounded-md text-[11px] font-semibold bg-rose-100 text-rose-700 border border-rose-200"
            >
              风控冷却中 · 预计 {{ pendingCooldownLabel }} 解除
            </span>
            <span
              v-else-if="pendingDamai.state === 'suspended' && pendingDamai.last_block_summary"
              class="px-2 py-0.5 rounded-md text-[11px] font-mono bg-rose-50 text-rose-700 border border-rose-200"
            >
              {{ pendingDamai.last_block_summary }}
            </span>
            <span
              v-if="pendingDamai.cities && pendingDamai.cities.length"
              class="text-xs text-slate-500"
            >
              涉及城市：{{ pendingDamai.cities.slice(0, 6).join('、') }}{{ pendingDamai.cities.length > 6 ? ' 等' : '' }}
            </span>
          </div>
          <p class="text-xs text-slate-600 leading-relaxed">
            <template v-if="pendingDamai.state === 'suspended'">
              前批已入库数据安全保留（可在「数据查询」点「待补详情」查看）。实测触发封控后短冷却不易恢复，建议静置 15~30 分钟或在「系统设置 → 网络代理出口」切换合规线路后再继续。
            </template>
            <template v-else-if="pendingDamai.state === 'batch_paused'">
              前批项目已 100% 逐场精确落库并自动停批保断点。建议休整 3~5 分钟后点击右侧按安全请求配额继续下一批。
            </template>
            <template v-else>
              这些项目的列表数据已安全入库（可在「数据查询」页点「待补详情」筛选，老项目点「今天确认过」查看）。点击右侧按钮可直接跳过列表，按超稳节拍分批续补剩余详情。
            </template>
          </p>
        </div>
      </div>

      <div class="flex flex-wrap items-center gap-2.5 shrink-0">
        <div class="flex items-center gap-1 bg-white p-1 rounded-xl border border-amber-200/90 shadow-sm">
          <Button
            v-for="opt in [{ label: '35次', value: '35' }, { label: '45次', value: '45' }, { label: '60次', value: '60' }, { label: '不限', value: '' }]"
            :key="'resume-' + opt.label"
            type="button"
            variant="ghost"
            class="h-7 px-2.5 rounded-lg text-xs font-semibold cursor-pointer"
            :class="resumeMaxRequests === opt.value ? 'bg-amber-600 text-white font-bold shadow-sm hover:bg-amber-600 hover:text-white' : 'text-slate-600 hover:text-slate-900 hover:bg-amber-50'"
            @click="resumeMaxRequests = opt.value"
          >
            {{ opt.label }}
          </Button>
        </div>
        <Button
          type="button"
          class="h-9 px-4 rounded-xl bg-amber-600 hover:bg-amber-700 text-white text-xs font-bold shadow-sm cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed"
          :disabled="isCrawling || resumingPending || pendingDamai.deferred"
          @click="resumePendingDetail"
        >
          {{ resumingPending ? '正在启动续采…' : (pendingDamai.deferred ? '冷却中请稍候' : '继续补全下一批详情') }}
        </Button>
      </div>
    </div>

    <!-- 2. 中部主控制区 (Middle Section - Task Console Full Width Row) -->
    <div class="middle-grid-container w-full shrink-0 mb-5">

      <!-- 任务控制台 (全宽单行) -->
      <div class="bg-white rounded-2xl p-6 border border-slate-200/80 shadow-sm flex flex-col gap-6">
        <div>
          <!-- Card Header -->
          <div class="flex items-center justify-between pb-4 border-b border-slate-100 mb-5">
            <div class="flex items-center gap-2 font-bold text-slate-800 text-base">
              <span class="font-mono font-bold text-lg" :style="{ color: 'var(--primary)' }">>_</span>
              <span>任务控制台</span>
            </div>
            <span class="text-xs text-slate-400 font-normal">配置采集目标平台、地域城市及执行参数</span>
          </div>

          <!-- Step 1: 选择目标演艺平台 (Platform) -->
          <div class="step-group mb-6">
            <div class="text-xs font-bold text-slate-700 mb-3">1. 选择目标演艺平台 (Platform)</div>
            <div class="flex flex-wrap items-center gap-2" aria-label="采集平台">
              <Button
                v-for="choice in platformChoices"
                :key="choice.value"
                type="button"
                variant="outline"
                class="h-auto min-h-9 py-2 px-3 rounded-lg text-xs font-medium whitespace-normal text-left"
                :class="selectedPlatformTab === choice.value ? 'border-[var(--primary)] bg-[var(--primary-light)] font-semibold' : 'border-slate-200 text-slate-600'"
                :style="selectedPlatformTab === choice.value ? { color: 'var(--primary)' } : {}"
                :aria-pressed="selectedPlatformTab === choice.value"
                @click="setPlatformTab(choice.value)"
              >
                {{ choice.label }}
              </Button>
            </div>

            <div v-if="selectedPlatformTab === 'damai'" class="mt-4 flex items-start gap-3">
              <span class="text-xs font-bold text-slate-500 shrink-0 leading-8">分类：</span>
              <div class="flex flex-wrap items-center gap-x-1.5 gap-y-2">
                <Button
                  type="button"
                  variant="ghost"
                  class="h-8 px-3 text-xs font-semibold transition-colors cursor-pointer"
                  :class="selectedDamaiCategory === 'all' ? 'text-white' : 'text-slate-700 hover:bg-slate-100'"
                  :style="selectedDamaiCategory === 'all' ? { backgroundColor: 'var(--primary)' } : {}"
                  @click="selectedDamaiCategory = 'all'"
                >
                  全部
                </Button>
                <Button
                  v-for="category in damaiCategories"
                  :key="category"
                  type="button"
                  variant="ghost"
                  class="h-8 px-3 text-xs font-semibold transition-colors cursor-pointer"
                  :class="selectedDamaiCategory === category ? 'text-white' : 'text-slate-700 hover:bg-slate-100'"
                  :style="selectedDamaiCategory === category ? { backgroundColor: 'var(--primary)' } : {}"
                  @click="selectedDamaiCategory = category"
                >
                  {{ category }}
                </Button>
              </div>
            </div>

            <!-- 大麦子类（对应搜索接口 sctl）：仅选中 ctl 类目时出现，与线上搜索页一致 -->
            <div
              v-if="selectedPlatformTab === 'damai' && selectedDamaiCategory !== 'all' && !damaiThemeCategories.includes(selectedDamaiCategory)"
              class="mt-3 flex items-start gap-3"
            >
              <span class="text-xs font-bold text-slate-500 shrink-0 leading-8">子 类：</span>
              <div class="flex flex-wrap items-center gap-x-1.5 gap-y-2">
                <Button
                  type="button"
                  variant="ghost"
                  class="h-8 px-3 text-xs font-semibold transition-colors cursor-pointer"
                  :class="selectedDamaiSubcategory === 'all' ? 'text-white' : 'text-slate-700 hover:bg-slate-100'"
                  :style="selectedDamaiSubcategory === 'all' ? { backgroundColor: 'var(--primary)' } : {}"
                  @click="selectedDamaiSubcategory = 'all'"
                >
                  全部
                </Button>
                <Button
                  v-for="subcategory in damaiSubcategories"
                  :key="subcategory"
                  type="button"
                  variant="ghost"
                  class="h-8 px-3 text-xs font-semibold transition-colors cursor-pointer"
                  :class="selectedDamaiSubcategory === subcategory ? 'text-white' : 'text-slate-700 hover:bg-slate-100'"
                  :style="selectedDamaiSubcategory === subcategory ? { backgroundColor: 'var(--primary)' } : {}"
                  @click="selectedDamaiSubcategory = subcategory"
                >
                  {{ subcategory }}
                </Button>
              </div>
            </div>

            <div v-if="selectedPlatformTab === 'maoyan'" class="mt-4 flex items-start gap-3">
              <span class="text-xs font-bold text-slate-500 shrink-0 leading-8">分类：</span>
              <div class="flex flex-wrap items-center gap-x-1.5 gap-y-2">
                <Button
                  type="button"
                  variant="ghost"
                  class="h-8 px-3 text-xs font-semibold transition-colors cursor-pointer"
                  :class="selectedMaoyanCategory === 'all' ? 'text-white' : 'text-slate-700 hover:bg-slate-100'"
                  :style="selectedMaoyanCategory === 'all' ? { backgroundColor: 'var(--primary)' } : {}"
                  @click="selectedMaoyanCategory = 'all'"
                >
                  全部
                </Button>
                <Button
                  v-for="category in maoyanCategories"
                  :key="category"
                  type="button"
                  variant="ghost"
                  class="h-8 px-3 text-xs font-semibold transition-colors cursor-pointer"
                  :class="selectedMaoyanCategory === category ? 'text-white' : 'text-slate-700 hover:bg-slate-100'"
                  :style="selectedMaoyanCategory === category ? { backgroundColor: 'var(--primary)' } : {}"
                  @click="selectedMaoyanCategory = category"
                >
                  {{ category }}
                </Button>
              </div>
            </div>

            <div v-if="selectedPlatformTab === 'showstart'" class="mt-4 flex items-start gap-3">
              <span class="text-xs font-bold text-slate-500 shrink-0 leading-8">分类：</span>
              <div class="flex flex-wrap items-center gap-x-1.5 gap-y-2">
                <Button
                  type="button"
                  variant="ghost"
                  class="h-8 px-3 text-xs font-semibold transition-colors cursor-pointer"
                  :class="selectedShowstartCategory === 'all' ? 'text-white' : 'text-slate-700 hover:bg-slate-100'"
                  :style="selectedShowstartCategory === 'all' ? { backgroundColor: 'var(--primary)' } : {}"
                  @click="selectedShowstartCategory = 'all'"
                >
                  全部
                </Button>
                <Button
                  v-for="category in showstartCategories"
                  :key="category"
                  type="button"
                  variant="ghost"
                  class="h-8 px-3 text-xs font-semibold transition-colors cursor-pointer"
                  :class="selectedShowstartCategory === category ? 'text-white' : 'text-slate-700 hover:bg-slate-100'"
                  :style="selectedShowstartCategory === category ? { backgroundColor: 'var(--primary)' } : {}"
                  @click="selectedShowstartCategory = category"
                >
                  {{ category }}
                </Button>
              </div>
            </div>

            <!-- 秀动音乐现场 (1:1 还原图 3 media_1789475560315.png) -->
            <div
              v-if="selectedPlatformTab === 'showstart' && showstartSites.length > 0"
              class="mt-4 pt-3 pb-2 border-t border-b border-dotted border-slate-300 dark:border-slate-700"
            >
              <div class="flex items-start justify-between gap-3 text-xs select-none">
                <!-- 左侧固定标签 -->
                <span class="text-slate-900 font-bold shrink-0 pt-0.5 w-16">音乐现场</span>

                <!-- 剧场/音乐现场容器：折叠时单行，展开时显示全部 -->
                <div
                  class="flex-1 min-w-0 transition-all duration-200"
                  :class="isTheaterExpanded ? 'max-h-none' : 'max-h-7 overflow-hidden'"
                >
                  <div class="flex flex-wrap items-center gap-x-4 gap-y-2">
                    <button
                      type="button"
                      class="site-text-btn whitespace-nowrap transition-colors cursor-pointer py-0.5"
                      :class="selectedShowstartSiteId === '' ? 'font-bold' : 'text-slate-700 hover:text-[var(--primary)]'"
                      :style="selectedShowstartSiteId === '' ? { color: 'var(--primary)' } : {}"
                      @click="selectedShowstartSiteId = ''"
                    >
                      全部
                    </button>
                    <button
                      v-for="site in showstartSites"
                      :key="site.id"
                      type="button"
                      class="site-text-btn whitespace-nowrap transition-colors cursor-pointer py-0.5"
                      :class="selectedShowstartSiteId === site.id ? 'font-bold' : 'text-slate-700 hover:text-[var(--primary)]'"
                      :style="selectedShowstartSiteId === site.id ? { color: 'var(--primary)' } : {}"
                      @click="selectedShowstartSiteId = site.id"
                    >
                      {{ site.name }}
                    </button>
                  </div>
                </div>

                <!-- 右侧 展开 / 收起 切换按钮 -->
                <button
                  type="button"
                  class="flex items-center gap-0.5 text-slate-500 hover:text-[var(--primary)] text-xs font-medium cursor-pointer shrink-0 transition-colors pl-2 pt-0.5 select-none"
                  @click="isTheaterExpanded = !isTheaterExpanded"
                >
                  <span>{{ isTheaterExpanded ? '收起' : '展开' }}</span>
                  <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" class="transition-transform duration-200" :class="{ 'rotate-180': isTheaterExpanded }">
                    <polyline points="6 9 12 15 18 9"/>
                  </svg>
                </button>
              </div>
            </div>
          </div>

          <!-- Step 2: 选择目标地域城市 (Target Cities) -->
          <div class="step-group mb-5" role="group" aria-label="采集城市">
            <div class="flex flex-wrap items-center justify-between gap-2" :class="{ 'mb-3': hasCityChoices }">
              <div class="flex flex-wrap items-center gap-2">
                <span class="text-xs font-bold text-slate-700">{{ hasCityChoices ? '2. 选择目标地域城市' : '2. 采集城市' }}</span>
                <span v-if="platformMetaLoading || isLoadingActiveCities" role="status" class="text-[11px] text-slate-500">正在同步城市列表…</span>
                <span v-else-if="!platformMeta" role="status" class="text-[11px] text-slate-500">城市列表加载失败</span>
                <span v-else-if="singleCity" class="inline-flex items-center gap-1.5 rounded-md bg-slate-100 px-2 py-1 text-xs font-semibold text-slate-700">
                  {{ singleCity }} <span class="text-[11px] font-normal text-slate-500">已选</span>
                </span>
                <span v-else-if="hasCityChoices" class="text-[11px] text-slate-400 font-normal">
                  当前可选 {{ availableCities.length }} 个城市<span v-if="selectedCitiesSynced"> · 来源已同步</span>
                </span>
                <span v-else class="text-[11px] text-slate-500">暂无可选城市</span>
              </div>

              <!-- 搜索与全选快速控制 -->
              <div v-if="hasCityChoices" class="flex items-center gap-2.5">
                <div class="relative w-44">
                  <Input
                    type="text"
                    v-model="searchCityQuery"
                    placeholder="搜索城市..."
                    class="w-full bg-slate-50 border border-slate-200 text-slate-700 text-xs rounded-lg px-2.5 py-1 outline-none focus:border-[var(--primary)] focus:bg-white transition-all pr-6 h-8"
                  />
                  <span v-if="searchCityQuery" class="absolute right-2 top-1/2 -translate-y-1/2 text-xs text-slate-400 hover:text-slate-600 cursor-pointer" @click="searchCityQuery = ''">✕</span>
                </div>

                <Button
                  variant="ghost"
                  class="h-8 px-2.5 text-xs font-medium text-slate-500 hover:text-[var(--primary)] cursor-pointer"
                  :class="{ 'font-bold text-[var(--primary)]': isAllSelected }"
                  :disabled="!availableCities.length || isLoadingActiveCities"
                  @click="selectedCities = ['全部']"
                >
                  全部城市
                </Button>

                <Button
                  variant="link"
                  class="h-auto p-0 text-xs font-medium text-slate-400 hover:text-slate-600 cursor-pointer"
                  @click="selectedCities = []"
                >
                  重置
                </Button>
              </div>
            </div>

            <div v-if="activeCityCatalogErrors.length" role="status" class="my-3 flex items-center gap-2 text-xs text-slate-600">
              <span>{{ activeCityCatalogErrors.map(sourceLabel).join('、') }}城市同步失败，当前显示本地城市。</span>
              <Button type="button" variant="link" class="h-auto p-0 text-xs" @click="syncMissingCityCatalogs(activeCityCatalogErrors)">重试</Button>
            </div>

            <!-- 当前已选概况 -->
            <div v-if="hasCityChoices" class="flex items-center gap-2 mb-3 text-xs">
              <span class="text-slate-400 font-medium shrink-0">当前已选：</span>
              <span v-if="isAllSelected" class="px-2.5 py-0.5 rounded text-[11px] font-bold" :style="{ backgroundColor: 'var(--primary-light)', color: 'var(--primary)' }">🌐 当前平台全部城市 ({{ availableCities.length }} 市)</span>
              <span v-else-if="selectedCities.length === 0" class="text-slate-400 italic">未选择</span>
              <div v-else class="flex flex-wrap gap-1.5">
                <span v-for="c in selectedCities" :key="c" class="px-2.5 py-0.5 rounded text-[11px] font-bold" :style="{ backgroundColor: 'var(--primary-light)', color: 'var(--primary)' }">
                  {{ c }}
                </span>
              </div>
            </div>

            <!-- 按字母查找 快速索引定位条 (Alphabet Navigation Index) -->
            <div v-if="hasCityChoices" class="flex items-center gap-1.5 overflow-x-auto py-1.5 mb-3 text-[11px] font-medium custom-dark-scrollbar border-b border-slate-100">
              <span class="text-slate-400 font-bold shrink-0 mr-1">按字母查找:</span>
              <Button
                type="button"
                variant="ghost"
                class="h-auto px-2 py-0.5 rounded text-[11px] font-bold transition-all cursor-pointer shrink-0"
                :class="activeLetter === 'ALL' ? 'text-white shadow-2xs' : 'text-slate-500 hover:text-slate-800 hover:bg-slate-100'"
                :style="activeLetter === 'ALL' ? { backgroundColor: 'var(--primary)' } : {}"
                @click="scrollToLetter('ALL')"
              >
                全部
              </Button>
              <Button
                v-if="filteredHotCities.length"
                type="button"
                variant="ghost"
                class="h-auto px-2 py-0.5 rounded text-[11px] font-bold transition-all cursor-pointer shrink-0"
                :class="activeLetter === 'HOT' ? 'text-white shadow-2xs' : 'text-slate-500 hover:text-slate-800 hover:bg-slate-100'"
                :style="activeLetter === 'HOT' ? { backgroundColor: 'var(--primary)' } : {}"
                @click="scrollToLetter('HOT')"
              >
                热门
              </Button>
              <Button
                v-for="letter in displayedAlphabetLetters"
                :key="letter"
                type="button"
                variant="ghost"
                class="h-auto px-1.5 py-0.5 rounded text-[11px] font-mono font-bold transition-all cursor-pointer shrink-0"
                :class="activeLetter === letter ? 'text-white shadow-2xs' : 'text-slate-500 hover:text-slate-800 hover:bg-slate-100'"
                :style="activeLetter === letter ? { backgroundColor: 'var(--primary)' } : {}"
                @click="scrollToLetter(letter)"
              >
                {{ letter }}
              </Button>
            </div>

            <!-- 固定高度的独立滚动视口，字母索引只滚动这里，不带动整个页面 -->
            <ScrollArea
              v-if="hasCityChoices"
              ref="cityScrollAreaRef"
              class="h-[360px] rounded-xl border border-slate-200/60 bg-slate-50/70"
            >
              <div class="space-y-3 p-3 pr-5">
                <!-- 1. 热门城市分组 -->
                <div
                  v-if="filteredHotCities.length > 0"
                  id="city-group-HOT"
                  class="region-block space-y-2 pb-2 border-b border-slate-200/40"
                >
                  <div class="flex items-center gap-2">
                    <span class="text-xs font-bold text-slate-800 flex items-center gap-1">
                      <span class="text-pink-500">🔥</span> 热门城市
                    </span>
                    <span class="text-[10px] text-slate-400 font-mono">({{ filteredHotCities.length }})</span>
                  </div>
                  <div class="flex flex-wrap gap-2 pl-0.5">
                    <Button
                      v-for="c in filteredHotCities"
                      :key="'hot-' + c"
                      variant="outline"
                      class="city-chip h-auto px-2.5 py-1 rounded-lg border text-xs font-medium transition-all cursor-pointer"
                      :class="selectedCities.includes(c) ? 'shadow-xs font-semibold' : 'bg-white border-slate-200 text-slate-700 hover:bg-slate-100'"
                      :style="selectedCities.includes(c) ? {
                        backgroundColor: 'var(--primary-light, #fde8f3)',
                        borderColor: 'var(--primary-border, #f9a8d4)',
                        color: 'var(--primary)'
                      } : {}"
                      @click="selectCity(c)"
                    >
                      {{ c }}
                    </Button>
                  </div>
                </div>

                <!-- 2. 按 A-Z 拼音字母分类渲染城市 -->
                <template v-for="g in groupedAlphabetCategories" :key="g.letter">
                  <div :id="`city-group-${g.letter}`" class="region-block space-y-2">
                    <div class="flex items-center gap-2">
                      <span class="text-xs font-mono font-black text-slate-700 bg-slate-200/70 px-2 py-0.5 rounded-md">{{ g.letter }}</span>
                      <span class="text-[10px] text-slate-400 font-mono">({{ g.matchingCities.length }})</span>
                    </div>
                    <div class="flex flex-wrap gap-2 pl-0.5">
                      <Button
                        v-for="c in g.matchingCities"
                        :key="g.letter + '-' + c"
                        variant="outline"
                        class="city-chip h-auto px-2.5 py-1 rounded-lg border text-xs font-medium transition-all cursor-pointer"
                        :class="selectedCities.includes(c) ? 'shadow-xs font-semibold' : 'bg-white border-slate-200 text-slate-700 hover:bg-slate-100'"
                        :style="selectedCities.includes(c) ? {
                          backgroundColor: 'var(--primary-light, #fde8f3)',
                          borderColor: 'var(--primary-border, #f9a8d4)',
                          color: 'var(--primary)'
                        } : {}"
                        @click="selectCity(c)"
                      >
                        {{ c }}
                      </Button>
                    </div>
                  </div>
                </template>

                <!-- 搜索无匹配时的提示 -->
                <div v-if="filteredHotCities.length === 0 && groupedAlphabetCategories.length === 0" class="py-6 text-center text-xs text-slate-400">
                  {{ isLoadingActiveCities ? '正在加载城市…' : searchCityQuery ? `未找到匹配“${searchCityQuery}”的城市` : '暂无可选城市' }}
                </div>
              </div>
            </ScrollArea>
          </div>

          <!-- Step 3: 执行参数融入目标地域城市底部 (Execution Parameters & Action Button) -->
          <div class="step-group pt-5 mt-5 border-t border-slate-100">
            <div class="flex items-center justify-between mb-3.5">
              <div class="flex items-center gap-2 font-bold text-slate-800 text-xs">
                <div class="w-6 h-6 rounded-lg flex items-center justify-center shrink-0" :style="{ color: 'var(--primary)', backgroundColor: 'var(--primary-light, #fde8f3)' }">
                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
                    <line x1="4" y1="21" x2="4" y2="14"/><line x1="4" y1="10" x2="4" y2="3"/><line x1="12" y1="21" x2="12" y2="12"/><line x1="12" y1="8" x2="12" y2="3"/><line x1="20" y1="21" x2="20" y2="16"/><line x1="20" y1="12" x2="20" y2="3"/><line x1="1" y1="14" x2="7" y2="14"/><line x1="9" y1="8" x2="15" y2="8"/><line x1="17" y1="16" x2="23" y2="16"/>
                  </svg>
                </div>
                <span>3. 执行参数与任务控制 (Execution Parameters)</span>
              </div>
              <span class="text-[11px] text-slate-400 font-normal">设置单城采集页数上限</span>
            </div>

            <!-- 参数配置区 -->
            <div class="grid grid-cols-1 gap-3 mb-4">

              <div class="space-y-1.5">
                <label for="crawl-keywords" class="text-xs font-bold text-slate-700">关键词（可选）</label>
                <Input id="crawl-keywords" v-model="keywordInput" placeholder="如：晋剧，欢乐颂；留空采集全部" class="h-9 text-xs" />
                <p class="text-[11px] text-slate-500">多个关键词用逗号分隔，匹配任意一个；同一来源的重复结果会合并。</p>
              </div>
              <!-- 采集页数上限 -->
              <div class="bg-slate-50/80 rounded-xl py-2.5 px-4 border border-slate-200/70 flex items-center justify-between gap-3 flex-wrap sm:flex-nowrap">
                <span class="text-xs font-bold text-slate-700 shrink-0 flex items-center gap-1.5">
                  <span class="w-1.5 h-1.5 rounded-full" :style="{ backgroundColor: 'var(--primary)' }"></span>
                  页数上限
                </span>

                <div class="flex items-center gap-2">
                  <div class="relative w-28 shrink-0">
                    <Input
                      type="number"
                      v-model="maxPagesInput"
                      min="1"
                      max="9999"
                      placeholder="全量"
                      class="w-full bg-white border border-slate-200 text-slate-800 font-semibold !text-xs rounded-lg !px-2.5 !pr-7 text-center shadow-sm !h-8"
                    />
                    <span class="absolute right-2 top-1/2 -translate-y-1/2 text-[11px] font-medium text-slate-400 pointer-events-none">页</span>
                  </div>

                  <!-- 快捷 preset 按钮 -->
                  <div class="flex items-center gap-1 bg-slate-200/60 p-1 rounded-lg shrink-0 border border-slate-200/70">
                    <Button
                      type="button"
                      variant="ghost"
                      class="h-7 px-2.5 rounded-md text-xs font-semibold transition-all cursor-pointer text-center"
                      :class="maxPagesInput === '' ? 'text-white font-bold shadow-sm hover:opacity-95' : 'text-slate-600 hover:text-slate-900 hover:bg-white/60'"
                      :style="maxPagesInput === '' ? { backgroundColor: 'var(--primary)' } : {}"
                      @click="maxPagesInput = ''"
                    >
                      全量
                    </Button>
                    <Button
                      type="button"
                      variant="ghost"
                      class="h-7 px-2.5 rounded-md text-xs font-semibold transition-all cursor-pointer text-center"
                      :class="maxPagesInput === '3' ? 'text-white font-bold shadow-sm hover:opacity-95' : 'text-slate-600 hover:text-slate-900 hover:bg-white/60'"
                      :style="maxPagesInput === '3' ? { backgroundColor: 'var(--primary)' } : {}"
                      @click="maxPagesInput = '3'"
                    >
                      3页
                    </Button>
                    <Button
                      type="button"
                      variant="ghost"
                      class="h-7 px-2.5 rounded-md text-xs font-semibold transition-all cursor-pointer text-center"
                      :class="maxPagesInput === '10' ? 'text-white font-bold shadow-sm hover:opacity-95' : 'text-slate-600 hover:text-slate-900 hover:bg-white/60'"
                      :style="maxPagesInput === '10' ? { backgroundColor: 'var(--primary)' } : {}"
                      @click="maxPagesInput = '10'"
                    >
                      10页
                    </Button>
                    <Button
                      type="button"
                      variant="ghost"
                      class="h-7 px-2.5 rounded-md text-xs font-semibold transition-all cursor-pointer text-center"
                      :class="maxPagesInput === '50' ? 'text-white font-bold shadow-sm hover:opacity-95' : 'text-slate-600 hover:text-slate-900 hover:bg-white/60'"
                      :style="maxPagesInput === '50' ? { backgroundColor: 'var(--primary)' } : {}"
                      @click="maxPagesInput = '50'"
                    >
                      50页
                    </Button>
                  </div>
                </div>
              </div>

              <!-- 大麦防风控与增量分批参数（含大麦平台时显示） -->
              <div v-if="includesDamai" class="grid grid-cols-1 lg:grid-cols-2 gap-3">
                <!-- 详情增量跳过策略 -->
                <div class="bg-slate-50/80 rounded-xl py-2.5 px-4 border border-slate-200/70 flex items-center justify-between gap-3">
                  <div class="flex flex-col min-w-0">
                    <span class="text-xs font-bold text-slate-700 flex items-center gap-1.5">
                      <span class="w-1.5 h-1.5 rounded-full shrink-0" :style="{ backgroundColor: 'var(--primary)' }"></span>
                      <span>大麦详情策略</span>
                    </span>
                    <span class="text-[11px] text-slate-400 mt-0.5 truncate">跳过 24 小时内库内已完整且无变化的老项目</span>
                  </div>
                  <div class="flex items-center gap-1 bg-slate-200/60 p-1 rounded-lg shrink-0 border border-slate-200/70">
                    <Button
                      type="button"
                      variant="ghost"
                      class="h-7 px-2.5 rounded-md text-xs font-semibold cursor-pointer"
                      :class="incrementalDetail ? 'text-white font-bold shadow-sm hover:opacity-95' : 'text-slate-600 hover:text-slate-900 hover:bg-white/60'"
                      :style="incrementalDetail ? { backgroundColor: 'var(--primary)' } : {}"
                      @click="incrementalDetail = true"
                    >
                      增量跳过
                    </Button>
                    <Button
                      type="button"
                      variant="ghost"
                      class="h-7 px-2.5 rounded-md text-xs font-semibold cursor-pointer"
                      :class="!incrementalDetail ? 'text-white font-bold shadow-sm hover:opacity-95' : 'text-slate-600 hover:text-slate-900 hover:bg-white/60'"
                      :style="!incrementalDetail ? { backgroundColor: 'var(--primary)' } : {}"
                      @click="incrementalDetail = false"
                    >
                      全量刷新
                    </Button>
                  </div>
                </div>

                <!-- 采集节拍档位 -->
                <div class="bg-slate-50/80 rounded-xl py-2.5 px-4 border border-slate-200/70 flex items-center justify-between gap-3">
                  <div class="flex flex-col min-w-0">
                    <span class="text-xs font-bold text-slate-700 flex items-center gap-1.5">
                      <span class="w-1.5 h-1.5 rounded-full shrink-0" :style="{ backgroundColor: 'var(--primary)' }"></span>
                      <span>大麦采集节拍</span>
                    </span>
                    <span class="text-[11px] text-slate-400 mt-0.5 truncate">超稳档 5.5s+/次、每 15 次休眠 60~90s，压低 5 分钟请求密度</span>
                  </div>
                  <div class="flex items-center gap-1 bg-slate-200/60 p-1 rounded-lg shrink-0 border border-slate-200/70">
                    <Button
                      type="button"
                      variant="ghost"
                      class="h-7 px-2.5 rounded-md text-xs font-semibold cursor-pointer"
                      :class="paceProfile === 'safe' ? 'text-white font-bold shadow-sm hover:opacity-95' : 'text-slate-600 hover:text-slate-900 hover:bg-white/60'"
                      :style="paceProfile === 'safe' ? { backgroundColor: 'var(--primary)' } : {}"
                      @click="paceProfile = 'safe'"
                    >
                      超稳慢采
                    </Button>
                    <Button
                      type="button"
                      variant="ghost"
                      class="h-7 px-2.5 rounded-md text-xs font-semibold cursor-pointer"
                      :class="paceProfile === 'gentle' ? 'text-white font-bold shadow-sm hover:opacity-95' : 'text-slate-600 hover:text-slate-900 hover:bg-white/60'"
                      :style="paceProfile === 'gentle' ? { backgroundColor: 'var(--primary)' } : {}"
                      @click="paceProfile = 'gentle'"
                    >
                      稳妥
                    </Button>
                    <Button
                      type="button"
                      variant="ghost"
                      class="h-7 px-2.5 rounded-md text-xs font-semibold cursor-pointer"
                      :class="paceProfile === 'standard' ? 'text-white font-bold shadow-sm hover:opacity-95' : 'text-slate-600 hover:text-slate-900 hover:bg-white/60'"
                      :style="paceProfile === 'standard' ? { backgroundColor: 'var(--primary)' } : {}"
                      @click="paceProfile = 'standard'"
                    >
                      标准
                    </Button>
                  </div>
                </div>
              </div>

              <!-- 单批大麦请求配额（按真实 HTTP 子请求数控批，100% 逐场精确且绝不半截截断项目） -->
              <div v-if="includesDamai" class="bg-slate-50/80 rounded-xl py-2.5 px-4 border border-slate-200/70 flex items-center justify-between gap-3 flex-wrap sm:flex-nowrap">
                <div class="flex flex-col min-w-0">
                  <span class="text-xs font-bold text-slate-700 flex items-center gap-1.5">
                    <span class="w-1.5 h-1.5 rounded-full shrink-0" :style="{ backgroundColor: 'var(--primary)' }"></span>
                    <span>单批请求配额（100% 逐场精确）</span>
                  </span>
                  <span class="text-[11px] text-slate-400 mt-0.5">按实际接口请求数控批（达配额后完成当前项目即自动停批保断点，远离 ~80 次风控红线）</span>
                </div>

                <div class="flex items-center gap-1 bg-slate-200/60 p-1 rounded-lg shrink-0 border border-slate-200/70">
                  <Button
                    v-for="opt in [{ label: '35次（最稳）', value: '35' }, { label: '45次（推荐）', value: '45' }, { label: '60次', value: '60' }, { label: '不限', value: '' }]"
                    :key="'req-' + opt.label"
                    type="button"
                    variant="ghost"
                    class="h-7 px-2.5 rounded-md text-xs font-semibold transition-all cursor-pointer text-center"
                    :class="detailMaxRequestsInput === opt.value ? 'text-white font-bold shadow-sm hover:opacity-95' : 'text-slate-600 hover:text-slate-900 hover:bg-white/60'"
                    :style="detailMaxRequestsInput === opt.value ? { backgroundColor: 'var(--primary)' } : {}"
                    @click="detailMaxRequestsInput = opt.value"
                  >
                    {{ opt.label }}
                  </Button>
                </div>
              </div>

            </div>

            <!-- 主任务启动按钮 (单独单行) -->
            <div class="w-full flex flex-col justify-center">
              <div v-if="submitError" class="text-xs text-red-500 font-medium mb-1.5 text-center">{{ submitError }}</div>
              <Button
                class="w-full h-auto py-3.5 px-5 rounded-2xl text-white font-bold text-xs sm:text-sm flex items-center justify-center gap-2 shadow-lg hover:shadow-xl hover:opacity-95 active:scale-[0.99] transition-all cursor-pointer"
                :style="{
                  backgroundColor: 'var(--primary)',
                  boxShadow: '0 6px 18px -4px var(--primary-shadow, rgba(235, 79, 154, 0.35))'
                }"
                :disabled="starting || isLoadingActiveCities"
                @click="onEngineButton"
              >
                <template v-if="starting">
                  <svg class="animate-spin -ml-1 mr-2 h-4 w-4 text-white" fill="none" viewBox="0 0 24 24"><circle class="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" stroke-width="4"></circle><path class="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"></path></svg>
                  <span>启动中...</span>
                </template>
                <template v-else-if="isCrawling">
                  <svg width="15" height="15" viewBox="0 0 24 24" fill="currentColor"><rect x="6" y="6" width="12" height="12"/></svg>
                  <span>停止数据采集任务</span>
                </template>
                <template v-else>
                  <svg width="15" height="15" viewBox="0 0 24 24" fill="currentColor"><polygon points="5 3 19 12 5 21 5 3"/></svg>
                  <span>开始数据采集任务</span>
                </template>
              </Button>
            </div>
          </div>

        </div>
      </div>

    </div>

    <!-- 底部终端运行日志 (Bottom Live Stdout Terminal Window) -->
    <div class="terminal-card bg-[#181825] rounded-2xl border border-slate-800/80 overflow-hidden shadow-xl shrink-0 mb-6">
      <!-- Window Top Header Bar -->
      <div class="terminal-header px-4 py-3 bg-[#1e1e2e] border-b border-slate-800/60 flex items-center justify-between">
        <div class="flex items-center gap-3">
          <!-- macOS 3 Window Dots -->
          <div class="flex items-center gap-1.5">
            <span class="w-3 h-3 rounded-full bg-[#ff5f56] inline-block"></span>
            <span class="w-3 h-3 rounded-full bg-[#ffbd2e] inline-block"></span>
            <span class="w-3 h-3 rounded-full bg-[#27c93f] inline-block"></span>
          </div>
          <span class="font-mono text-xs font-bold text-slate-300 tracking-wide">实时输出 - 运行日志</span>
        </div>

        <div class="flex items-center gap-3">
          <span class="flex items-center gap-1.5 text-[11px] font-bold text-emerald-400 font-mono">
            <span class="w-2 h-2 rounded-full bg-emerald-400" :class="{ 'animate-pulse': selectedJobId === liveJob?.id }"></span>
            {{ selectedJobId === liveJob?.id ? '实时' : '历史' }}
          </span>
          <Button
            variant="ghost"
            class="h-auto px-2.5 py-1 rounded-md text-xs text-slate-300 bg-slate-800 hover:bg-slate-700 hover:text-white font-mono transition-all cursor-pointer disabled:cursor-not-allowed disabled:opacity-40"
            :disabled="exportingLogs || !activeJob || !activeJob.logs?.length"
            title="将当前任务的参数、结果和中文运行日志导出为 TXT"
            @click="exportCurrentTaskLogs"
          >
            <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>
            {{ exportingLogs ? '导出中…' : '导出' }}
          </Button>
          <Button
            variant="ghost"
            class="h-auto px-2.5 py-1 rounded-md text-xs text-slate-400 bg-slate-800 hover:bg-slate-700 hover:text-white font-mono transition-all cursor-pointer"
            @click="clearLogs"
          >
            清空
          </Button>
        </div>
      </div>

      <!-- Console Log Output Area -->
      <div class="relative">
        <div class="terminal-body p-4 font-mono text-xs text-slate-300 min-h-[160px] max-h-[260px] overflow-y-auto leading-relaxed space-y-1.5 custom-dark-scrollbar" ref="logConsoleEl" @scroll="handleLogConsoleScroll">
          <template v-if="displayLogs.length > 0">
            <div v-for="(l, i) in displayLogs" :key="i" class="log-line flex items-start gap-2.5">
              <span class="text-slate-500 shrink-0 font-normal">{{ l.time }}</span>
              <span
                class="px-1.5 py-0.5 rounded text-[10px] font-bold shrink-0 leading-none"
                :class="{
                  'bg-emerald-500/20 text-emerald-400 border border-emerald-500/30': l.type === 'SUCCESS',
                  'bg-sky-500/20 text-sky-400 border border-sky-500/30': l.type === 'INFO',
                  'bg-amber-500/20 text-amber-400 border border-amber-500/30': l.type === 'WARN',
                  'bg-rose-500/20 text-rose-400 border border-rose-500/30': l.type === 'ERROR',
                  'bg-slate-700 text-slate-400': l.type === 'DEBUG'
                }"
              >
                {{ l.levelLabel || mapLogLevelLabel(l.type) }}
              </span>
              <span class="text-slate-200 font-normal break-all">{{ l.text }}</span>
            </div>
          </template>
          <template v-else>
            <div class="text-slate-600 text-xs py-8 text-center font-mono">
              [日志已清空] 启动新采集任务后自动刷出最新引擎运行日志
            </div>
          </template>
        </div>

        <!-- 向上翻阅日志时的快捷“恢复置底”按钮 -->
        <button
          v-if="isUserScrolledUpLogConsole"
          type="button"
          class="absolute right-6 bottom-4 px-2.5 py-1 rounded-full text-[11px] font-mono bg-slate-800/90 text-sky-400 hover:bg-slate-700 hover:text-white border border-sky-500/40 shadow-lg backdrop-blur-xs flex items-center gap-1 transition-all cursor-pointer z-10"
          @click="scrollToLogBottom"
        >
          <span>↓ 恢复自动置底</span>
        </button>
      </div>
    </div>

    <!-- 人工介入过验证码提示 Modal -->
    <Dialog v-model:open="manualCaptchaModalOpen">
      <DialogContent class="max-w-md p-6 rounded-2xl bg-white dark:bg-slate-950 border-amber-500/30">
        <DialogHeader class="border-b pb-3">
          <DialogTitle class="text-base font-bold flex items-center gap-2 text-amber-600 dark:text-amber-400">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>
            <span>需要人工介入过验证</span>
          </DialogTitle>
        </DialogHeader>

        <div class="py-4 space-y-3 text-sm">
          <p class="text-slate-700 dark:text-slate-300 leading-relaxed font-medium">
            {{ manualCaptchaReason }}
          </p>
          <div class="p-3 bg-amber-50 dark:bg-amber-950/40 rounded-xl border border-amber-200/60 dark:border-amber-900/50 text-xs text-amber-800 dark:text-amber-300 space-y-1.5">
            <div class="font-bold flex items-center gap-1.5">
              <span>💡 操作指引：</span>
            </div>
            <ol class="list-decimal list-inside space-y-1 text-slate-600 dark:text-slate-400">
              <li>请切换到已打开的 Playwright 浏览器窗口；</li>
              <li>在网页中手动拖动滑块完成安全验证；</li>
              <li>验证成功后，采集任务将自动恢复并继续运行。</li>
            </ol>
          </div>
        </div>

        <DialogFooter class="pt-3 border-t flex items-center justify-between gap-3">
          <Button variant="outline" class="text-xs text-slate-500 hover:text-red-600" @click="cancelCurrentCrawlFromModal">
            取消本次采集
          </Button>
          <Button class="text-xs bg-amber-600 hover:bg-amber-700 text-white font-bold" @click="dismissManualCaptchaModal">
            我知道了（前往浏览器）
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>

  </div>
</template>

<style scoped>
/* 隐藏数字输入框默认上下调节按钮，防止与右侧 "页 / 城" 单位重叠 */
input[type=number]::-webkit-inner-spin-button,
input[type=number]::-webkit-outer-spin-button {
  -webkit-appearance: none;
  margin: 0;
}
input[type=number] {
  -moz-appearance: textfield;
}

.custom-dark-scrollbar::-webkit-scrollbar {
  width: 6px;
}
.custom-dark-scrollbar::-webkit-scrollbar-track {
  background: #181825;
}
.custom-dark-scrollbar::-webkit-scrollbar-thumb {
  background: #313244;
  border-radius: 4px;
}
.custom-dark-scrollbar::-webkit-scrollbar-thumb:hover {
  background: #45475a;
}
</style>
