# Changelog

本文档记录项目的所有重要变更。格式遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.0.0/)。

## [1.0.36] - 2026-12-13

### 新增
- 新增十个公开票务来源（纯 HTTP 匿名采集，无需登录或启动浏览器）：国家大剧院 (`ncpa`)、北京人艺 (`bjry`)、长安大戏院 (`cadxy`)、吉祥大戏院 (`bjjxxys`)、北京梅兰芳大剧院 (`bjmlfdjy`)、中央歌剧院 (`chinaopera`)、中山公园音乐堂 (`fcchbj`)、保利票务 (`poly`)、大眼睛票务 (`daeyes`) 与北京天桥艺术中心 (`tqpac`)，全面接入 CLI、FastAPI、SQLite、数据采集页、演出详情页及元数据城市同步
- 跨渠道同场去重与渠道明细保留：对新增公开来源按规范化标题、城市、场馆与明确到分钟的场次时间折叠展示，并在详情页「同场其他渠道」独立呈现各渠道票档、优惠/套票/学生票标识、原价与最近确认时间
- 批量清除范围预览接口（`POST /api/data/clear/preview`）：清除筛选前由后端精确计算影响的去重场次数、渠道记录数与原始记录数，避免跨渠道折叠导致的预期与实删不一致

### 修复
- 重采不完整保护与同时间场次幂等性：大眼睛/天桥/麦座/国家大剧院采集器补齐场次 ID 与有效日期校验，规范化与 SQLite 存储复核有效场次数并限制仅完整快照才清理历史缺失场次；`split_show_by_sessions` 改为幂等，修复无平台场次 ID 的同时间多场次入库互相覆盖问题
- 分页完整性与城市字典歧义校验：大眼睛、保利、麦座与国家大剧院在接口声明仍有后续数据却返回空页时明确报分页异常；大眼睛复用公共城市字典歧义检测，遇到同名不同 ID 不再静默覆盖
- 场次票价/状态隔离与保利票档识别：拆分后将项目参考价与单场实际价分离，无票档场次不再继承父项目价格和在售状态（界面显示「票价待公布」、导出留空）；保利优先识别学生票/套票/优惠票，0 元票档不计入单人最低价，`ticketCount=0` 不再触发校验失败导致项目丢失
- 筛选编辑与清除范围隔离：分离「正在编辑」与「已生效」筛选条件，修改搜索框未点击「筛选」不会扩大删除或导出范围
- 任务立即取消与 CLI 详情开关优先级：采集任务绑定统一完成回调，提交后未启动即取消不再卡在 `pending` 锁死后续提交；修复 CLI 未透传 `crawl.enrich_detail: false` 导致配置被默认值覆盖的问题，新增 `--enrich-detail/--no-enrich-detail` 选项
- 发布流水线与诊断落盘规范：`release.yml` 的发布与清单组装限制仅 `push` 事件触发，阿里云 OSS 改为先上传并公网校验全部安装包与 `.sig` 后最后更新 `latest.json`；验证码诊断产物统一受 `DAXI_CAPTCHA_PROBE=1` 控制并遵循 `DAXI_DATA_DIR` 路径约定

---

## [1.0.35] - 2026-12-07

### 新增
- 大麦详情断点续采与待补筛选：新增 `GET /api/crawl/pending`、`POST /api/crawl/resume-pending`；「数据采集」页顶部出现待补详情断点横幅（自动区分「安全配额已停批」「上次触发风控」与「风控冷却中」），支持跳过列表直接分批续补剩余详情；「数据查询」页新增「待补详情」快捷筛选按钮与行内「待补详情」徽标
- 大麦详情 100% 逐场精确防封控方案：新增「超稳慢采 (`safe`) / 稳妥 (`gentle`) / 标准 (`standard`)」三档节拍与按**真实 HTTP 子请求配额**优雅停批（默认每批 `45` 次子请求，完成当前完整项目并落库后自动停批保断点，避免触发 5 分钟高频封控）；支持 24 小时内库内已完整且列表摘要未变老项目的「增量跳过」
- 系统设置新增「网络代理出口 (HTTP / SOCKS5)」配置卡片与「测试连通性」探测（`/api/settings/proxy/test`），启用后 Playwright 浏览器与大麦移动端详情统一透传代理出口，支持鉴权且密码脱敏保存

### 修复
- 大麦详情中途遇风控或手动取消任务时，任务结果与进度计数看似「白干了」：现在列表阶段每页结果即刻落库，详情逐项落盘，取消任务自动结算已入库条数并保存断点队列
- 霸下风控日志补充非敏感结构诊断特征（如 `action=deny`、`rgv587_flag=sm`、页面标题），且超稳模式下命中风控立刻保存断点停批，不再原地反复无效长冷却

---

## [1.0.34] - 2026-09-18

### 新增
- 采集页大麦支持子类目筛选：选中一级类目后出现「子类」行（选项与官网搜索页一致），随采集请求透传搜索接口 `sctl`，关键词与城市不变的情况下可以只采子类（如「演唱会/音乐节」「话剧歌剧/话剧」）；主题频道与「全部」分类下没有子类行，与线上搜索页一致。多平台混合任务不区分子类，自动按全部子类执行。任务日志与导出同步显示「分类/子类」
- 验证码转人工时提醒更醒目：应用内弹窗之外，自动把浏览器窗口带到前台，并发 macOS 系统通知 + 提示音（Linux 用系统通知），人不在应用页面前也不会错过「需要人工拖滑块」的提示，避免干等 120 秒后任务失败

### 修复
- 大麦验证码两层拦截导致的「一直加载中」：第一道滑块过完后，接口还压在第二道 punish 滑块后面，此前第二道自动只拖 1 次就被拒、随即转最长 120 秒的人工兜底——现在自动求解次数提到 3 次，多数情况不再需要人工
- 求解结束后缓存队列里残留的旧题面没有清空，下一次取数请求会被旧题面「0 秒假抢占」、白白多绕一轮验证码流程；现在求解结束（自动/人工/失败均可）一律清空队列，真正的新题由监听器此后重新捕获，不会漏

### 变更
- 采集内核 Chromium 149 → 153（playwright 1.61.0 → 1.63.0），安装包内嵌浏览器与大麦页面同代，降低被风控按旧内核特征识别的概率

---

## [1.0.33] - 2026-09-15

### 新增
- 采集页秀动支持按剧场/音乐现场筛选：`/api/meta` 选项接口随每座城市下发场地列表（解析秀动 `list_params` 的 `sites`，自动去重、过滤空名称），已选单座城市时页面上出现该城的场地横排，默认收起为单行、可展开全部；选中后随采集请求下发 `site_id`。多选城市或混合平台时场地无法按城市区分，自动置空
- 前端白屏可诊断：页面挂载前注入降级状态区，捕获脚本加载失败、运行期错误与未处理的 Promise 拒绝，展示错误信息并提供「重新加载」按钮；Vue 渲染期异常经 `errorHandler` 同样进入降级界面，不再沉默只剩白屏。开发构建下 Tauri 在页面加载完成 3 秒后自动采集前端状态（挂载情况、启动错误列表）输出到控制台，排查白屏不必手动打开开发者工具
- 演出列表顶部新增大麦经典 21 热门城市横排（北京、上海、广州……顺序与经典大麦一致），一键选中常用城市；右侧「展开」提供全部收录城市的模糊搜索网格并显示总数，选中非热门城市时以高亮标签补呈在横排末尾。关键词搜索框与城市下拉顺序对调，城市筛选优先

---

## [1.0.32] - 2026-09-15

### 修复
- 猫眼多场次演出只入库 1 条、没有具体演出时间（客户反馈《城南旧事》实际 6 个场次，只抓到 1 条）：详情接口主体里的 `showTimeRange` 只是档期范围（如「2026.10.20 - 12.17 19:30」），台账按日期范围无法拆出单场，只剩一条无具体时间的记录。现在详情富化额外请求场次日历接口 `shows/dateCard`（匿名可用，项目 ID 放请求体），拿回每一天的具体场次（showId + 演出时间），一条多场次演出入库为 N 条独立记录，各有自己的演出时间。该接口只依赖项目 ID，详情失败也照常补场次；猫眼返回「前方拥堵」或单场次项目（`data=null`）时只告警不阻断，回退原有单条行为
- 场次日历的日期是东八区零点时间戳，换算固定 +08:00，不再依赖运行机器的时区，非东八区环境下日期不会整体错一天
- 多场次票价保持演出级不收窄：单场最低价不冒充该场完整票档（场次级票档接口需登录态，匿名访问返回「请先登录」），避免「40-140」被压成单一值「40」；前端价目沿用现有 `min|max` 回退显示

---

## [1.0.31] - 2026-09-09

### 修复
- 台账里前几天的数据被整体「改到今天」：1.0.30 把采集日期筛选与今日采集数改成了 `COALESCE(last_confirmed_at, crawled_at)`，而最近确认时间每次重采碰到同一场演出都会刷新，于是老数据一重采就从原来那天消失、堆到今天，按日查询和导出的结果跟着变。现在采集日期口径固定回首采时间 `crawled_at`，一条演出永远归属首次采到它的那天

### 新增
- 「最近确认时间」改为独立维度而不是覆盖采集日期：`/api/shows` 与 `/api/export` 新增 `confirmed_from` / `confirmed_to` 参数（与采集日期区间取交集），台账列配置里新增「采集日期」「最近确认时间」两列（默认隐藏），筛选栏新增「今天确认过」开关——打开即看今天这轮重采确认到的全部演出，含前几天首采的老数据
- `GET /api/stats` 拆出两个口径：`today_shows` 为今日新增（按首采时间，与台账「采集日期=今天」一致），`today_confirmed_shows` 为今日确认（含历史数据重采确认）。采集页卡片同时给出这两个数，不再用一个数字混指两件事

---

## [1.0.30] - 2026-09-08

### 新增
- 设置页新增「城市分类同步」：城市与分类不再写死在客户端，改为后端主表存储，可一键从大麦 / 猫眼 / 秀动的线上接口拉取最新城市。同步只增补和更新、从不删除，某次接口限流或解析异常不会清空客户已有的城市；平台不提供的字段（大麦不给拼音、猫眼不给热门标记）保留原值，城市 A-Z 索引不会退化成「#」。分类的 `categoryId` 与大麦 `ctl/tn` 分流映射线上取不到，仍随版本下发，同步时明确报告「已跳过」而不是假装成功
- 采集结束日志给出库存对照：除「入库 / 台账可见 / 隐藏 / 异常」外，补充「与库内数据重复 N 条、新增 M 条」与「库内数据采集前 X 条、现在 Y 条」，一眼看出本次采集带来了多少新数据；库内存着展览休闲 / 体育时额外标出台账可见口径的变化。任务日志导出同步包含这几行
- 台账新增「最近确认时间」口径：重采到同一场演出即使内容没变也计入当天采集数据，今日采集数与按采集日期筛选 / 导出都改用该口径，同时保留首次采集时间不被重采覆盖，历史数据不会被整体归到今天
- 发布说明自动生成：GitHub Release 正文改为按本次实际变更渲染，CHANGELOG 里有对应版本段落就用人工撰写的描述，缺失时按提交前缀归类兜底，不再是每版一样的固定文案
- 设置页冰拓密码支持回显（新增 `GET /api/settings/bingtuo/password`）

### 修复
- 发布流水线首次启用后端测试即失败：1358 语义错误用例直接读 `data/` 下的真实验证码样张，而该目录不入库，CI 和干净 checkout 里都取不到，硬断言必然失败。该用例只校验「打码服务返回语义错误时不重复提交 HTTP」，无需真实图像，现改为样张缺失时退化成能过图片校验的最小 JPEG/PNG；需要真图的用例仍按原样跳过
- 发布流水线 Rust 单元测试无法编译：Tauri 的 build script 会校验 `bundle.resources` 声明的后端路径 `packaging/dist/daxi` 存在，而该目录由 PyInstaller 产出、不入库，只跑测试的 verify 阶段没有它。现在 `cargo test` 前建一个空占位目录，不必为跑 4 个单元测试先花几分钟打一遍后端；安装包里的真实后端仍由 build 阶段产出
- 猫眼详情频繁触发「前方拥堵」：单条详情抓取间隔拉长至 5~10 秒（新增配置 `maoyan_detail_delay_min` / `maoyan_detail_delay_max`），并把 HTTP 500 与响应里的「前方拥堵」统一识别为拥堵提示透传给客户，不再报成含糊的接口错误；列表日志补上城市、分类与是否还有下一页

### 变更
- 平台主数据落库：新增 `platforms` / `cities` / `categories` 三张主表与升级路径（`cities` 缺 `platform_id` 直接重建、`categories` 补 `parent_name` 后重建），种子数据固化在 `app/core/platform_meta.py`，仅作首次安装兜底；前端删除 `web/src/data/cityData.js`，城市与分类统一由 `GET /api/meta` 提供
- `shows` 表幂等补 `last_confirmed_at` 列并回填（优先取 `raw_items` 里该项目最近一次被抓到的时间，否则退回首采 `crawled_at`），迁移在服务启动前用可写连接执行——查询侧是只读连接，改不了表结构
- 全库时间戳统一走新增的 `app/core/clock.py`（落库固定 naive UTC ISO 串），替换散落各处的 `datetime.utcnow()`
- `app/models` 按数据库表拆成子模块（`enums` / `venue` / `price` / `session` / `show` / `raw_item` / `crawl` / `city`），`__init__` 只做 re-export，调用方仍是 `from app.models import X`
- 大麦可选分类移除「旅游展览」：该分类走首页频道，搜索页筛选行里取不到
- `.gitignore` 按用途重组

---

## [1.0.27] - 2026-09-07

### 修复
- 大麦采集在风控重定向后整体卡死：风控会让 Playwright 的导航/请求 promise 长期挂起，而此时验证码题面响应其实已经到达。现在导航改为先 `commit` 再等目标 load state，两段都包在抢占逻辑里——题面先到就立刻取消挂起的操作，超时则抛出带耗时的明确错误；`page.evaluate` 与 `context.request.get` 走同一套抢占，命中即交给过码流程。`search.htm` 导航 promise 失败但页面上下文仍可用时不再盲目二次导航，直接进入带硬超时的 `searchajax`。
- 验证码题面已截获但 UI 未渲染完时无法进入过码：`CaptchaSolver` 新增 `_challenge_from_payload_hint` 钩子，大麦把已截获的双图直接视为水果滑块证据。同时 `attach_payload_listener` 支持 `ready_event` 通知，`response.text()` 加超时避免读 body 自身挂死；求解一次后统一丢弃早到的过期 payload，避免下一请求复用失效 token。
- CLI 与前端端口口径不一致：`--config` 默认值由 `configs/default.yaml` 改为 `None`（走用户数据目录配置），`serve` 默认端口 8000 → 8756 与前端固定端口对齐；vite dev server 固定 `127.0.0.1:5173` + `strictPort`，Tauri `devUrl` 同步。

### 新增
- 新增 `tests/test_cli.py`，以及导航/请求抢占、Python 侧硬超时、题面即证据共 6 项回归测试

---

## [1.0.26] - 2026-08-25

### 变更
- 默认采集页数上限 `max_pages` 由 3 改为 0，即跟随列表接口报告的 `totalPage` 采完全部页；填正整数仍作为硬上限
- 列表项目一经发现就写入 `raw_items` 与 `shows`，详情成功后再按同键覆盖。此前要等详情阶段结束才落库，中途熔断会丢掉已发现的项目；未完成详情的行保留 `detail_pending` 标记
- 采集配置新增 `search_captcha_retries`（默认 3，范围 1~8）：`searchajax` 某页再次命中验证时，最多重新验证并重放该页的次数

---

## [1.0.25] - 2026-08-24

### 修复
- 大麦无价演出整条丢失：列表有价但详情 subpage 与移动端均取不到票档价格时，此前直接跳过，导致剧目、场馆、URL 一并丢掉。现改为打 `PRICE_UNAVAILABLE_TEXT` 哨兵并保留富化字段正常落库，移动端兜底失败时回退到 PC 详情保存；pipeline 与前端对该哨兵直通展示为「该渠道不支持购买」

---

## [1.0.24] - 2026-08-23

### 新增
- 秀动采集支持场地与日期筛选：`CrawlJob` 新增 `site_id` / `time_range` 字段，仅在单源秀动任务时随 job 透传至 `client.activity_list`，多平台任务保持忽略，不影响大麦/猫眼
- 新增秀动元数据接口 `/api/sources/showstart/options` 与 `/sites`：前端切换秀动 tab 时实时调用秀动 API 获取可选城市与分类，不再硬编码，options 结果 10 分钟短缓存
- 秀动采集请求日志推送至前端：`ShowstartClient._send` 输出完整 URL、payload 与 `state`/`msg`/结果数，日志翻译增加「秀动请求 / 秀动响应」前缀透传规则，避免被统一翻译成「正在处理任务」盖掉

### 变更
- 采集页秀动配置改用动态元数据：分类改由后端接口实时获取（演出风格卡片），城市选择器三平台统一复用全国字母索引版；移除「音乐现场」与「演出时间」输入框，演出时间默认今天并随 `time_range` 提交

### 修复
- `test_recrawl_keeps_first_crawled_at` 跨时区/跨日运行误判：原断言最近规范化时间以固定日期字符串开头，改为只校验晚于首次采集时间，语义等价且更稳健

---

## [1.0.23] - 2026-08-21

### 修复
- 导出「规范剧目名称」只保留第一个书名号剧目：改为保留原名称里**所有**《…》剧目名（多剧目连演场景，如曲苑杂坛《A》《B》《C》专场），无书名号仍留空待人工规范。
- 完全重复的采集不再产生任何写入：重采行与库中内容（剔除时间戳后）完全一致时整行跳过，连 `normalized_at` 都不刷新。配合上一条，采集语义为——新演出正常入库；已有演出有内容变化只更新内容、保留首次采集时间；完全重复不入库。
- 重采覆盖首次采集时间导致按日期查询/导出失真：SQLite 存储原实现「先删该演出全部旧行再重插」，重采会把历史数据全部归到当天（如 8-17 采集的演出在 8-21 重采后 crawled_at 变成 8-21）。现改为只删除本批不再存在的拆分孤儿行，仍存在的行走 upsert 且保留首次 `crawled_at`，内容与 `normalized_at` 照常更新。
- 大麦「儿童亲子」等主题分类采不到数据：大麦分类分两套参数（官网首页导航实测）——演出类目走 `ctl`（演唱会/话剧歌剧等），主题频道必须走 `tn`（儿童亲子/二次元/旅游展览）。原实现把分类统一塞进 `ctl`，主题频道返回空。现按分类名自动分流到 `tn`/`ctl`。
- 大麦跨城数据混入：搜索接口推荐位会返回非目标城市项目（如详情页「为你推荐」的外地相声社）。API 路径新增城市校验，记录自带城市与请求城市不一致时丢弃并记日志。
- 大麦价格口径：只统计正价票档——排除优惠/折扣/「打X折」/促销/早鸟票（折后价非正价）、双人/多人/套票/家庭票（多人总价口径不一致）；「50元(二层两侧座位对区不对号)」这类低价正价票保留。票档取价改为原价字段优先（`price` 优先于 `salePrice`），最低价与页面主票档一致。

### 新增
- 新增第三个数据源：秀动（showstart.com）演出采集。纯签名 HTTP API，无需浏览器与验证码：
  - `app/crawlers/showstart/`：签名客户端（`/waf/gettoken` 取 token + `crpsign` 签名）、采集策略（`requires_browser=False`，编排层自动跳过 Playwright）
  - 列表按 `sortType=2` 时间排序，优先近期/未来场次；详情补全场馆详细地址、艺人、票档价格
  - 分类按秀动风格映射 `showStyle`（摇滚 / 流行 / 爵士 / 民谣 等 23 类）
  - 演出状态按场次时间推导：已过场次标记「已结束」，未来场次标记「在售」（实测秀动列表 `soldOut` 字段恒为 1、票档 `status` 恒为 0，无法区分在售/售罄）
  - CLI / API 支持 `showstart` / `秀动` 别名，`all` 与默认源均包含秀动
  - 前端采集页新增秀动平台与分类面板，查询页/日志翻译增加秀动标签
- 新增 `tests/test_showstart_client.py`、`tests/test_showstart_crawler.py`

---

## [1.0.22] - 2026-08-19

### 修复
- 日期区间选择器（RangeCalendar）事件传递异常：补齐内部 RangeCalendarRoot 的 `@update:model-value` 与 `@update:placeholder` 事件转发，修复选区状态未能同步至响应式变量的问题
- 日期筛选弹窗体验优化：新增底部操作栏（【今天】、【取消】、【确定】按钮），支持单日直接确认生效与区间明确提交

---

## [1.0.21] - 2026-08-18

### 新增
- 数据查询的采集日期支持区间筛选（含起止两端），内置今天 / 近 7 天 / 近 30 天 / 近 3 个月 / 近半年 / 近一年 / 近两年七个快捷范围
- 日期弹层改为双月并排日历，点两下即可自选任意区间；起止都落定后才触发查询
- `/api/shows`、`/api/export` 与清除接口新增 `date_from` / `date_to` 参数，原单日参数 `date` 保留兼容，区间参数同传时优先

### 变更
- 数据查询默认只看当天采集的数据，不再默认加载全部日期
- 日期筛选按钮始终显示真实日期区间（如 `2026-08-12 ~ 2026-08-18`），不再显示「近 7 天」这类预设名

### 修复
- 日历组件周起始日错误：表头原本从星期二开始，现为周一起
- NSIS 安装器钩子编译错误

---

## [1.0.20] - 2026-08-17

### 修复
- 自动更新退出/重启桌面壳时同步停止后端；正式版启动时回收旧版遗留服务，并拒绝连接占用端口的未知服务
- Windows 更新器只有在安装器确实启动后才退出；取消 UAC 或启动失败会保留当前客户端与后端
- 后端随桌面壳监督管道自动退出，避免应用崩溃或 Windows 更新器直接退出时遗留进程占用 8756
- 更新或退出时取消并等待当前采集任务，让 Playwright 完成资源清理后再结束后端
- Windows 安装/卸载前兜底结束旧 `daxi.exe`，首个修复版本也能接管尚不支持新生命周期协议的旧后端
- Windows 后端取消管理员权限要求，自动把 Program Files 中的旧数据库、Cookie 等数据迁入 `LOCALAPPDATA`，确保桌面壳可以可靠回收子进程且升级不丢数据
- 桌面客户端强制单实例，重复打开只唤醒已有窗口，不再让两个客户端争抢或互相结束后端
- 重复项目且没有有效更新时，任务日志明确显示"与已有数据重复，已暂时跳过"
- 打包版导出 Excel 失败（提示 Load failed）：`openpyxl` 未打进后端包，xlsx 导出接口返回 500；已在打包配置中显式收集 `openpyxl` 及其数据文件，CSV 导出不受影响

### 新增
- `/api/health` 增加独立后端构建版本、构建 ID、进程关系与单次启动实例标识；桌面壳同时校验协议、版本和 PID，旧后端无法冒充新后端

---

## [1.0.19] - 2026-08-17

### 修复
- 后端打包请求管理员权限（UAC），修复 Windows 安装到 `C:\Program Files\Daolue` 时报 "Error opening file for writing" 的问题
- 采集浏览器启动失败时，任务日志直接显示真实异常摘要，不再只给笼统的「采集引擎发生异常」
- 人工介入提示不再误报「冰拓连续 N 次未返回距离」，改为描述真实的「识别 / 滑块执行 / 平台校验」三阶段失败

### 新增
- 后端日志落盘到用户数据目录 `logs/server.log`（含完整堆栈），任务失败时可直接取文件排障
- 滑块验证任务日志显示诊断信息：冰拓返回的原始距离、换算后的页面拖动距离、鼠标/滑块实际位移及大麦校验状态码（不暴露 URL、captchaId、图片和令牌）

---

## [1.0.18] - 2026-08-14

### 修复
- 大麦采集中断恢复与详情兜底加固：详情解析（`detail.py`）大幅重写，subpage 取不到票档时走移动端接口兜底；验证码 cookie 复用与 `base.py` 求解流程同步调整，采集中断后可从原始数据继续补跑
- 验证码 cookie 在多次采集间失效：`captcha/cookies.py` 改为按域名分组持久化与校验，避免过期 cookie 被继续复用

### 新增
- 数据查询页支持按采集日期筛选，日历组件补齐边界处理
- 设置页新增更新检测入口，启动时静默检查新版本并在 header 提示
- 新增 `scripts/verify_damai_detail_live.py`：对线上真实详情页做逐字段核对，用于回归大麦解析改动
- 新增 `tests/test_backfill_detail.py`、`tests/test_captcha_cookies.py`

---

## [1.0.17] - 2026-08-13

### 新增
- 数据查询支持按天筛选：`ShowRepository` 新增日期过滤，`/api/shows` 接入 `date` 参数，前端引入 Calendar 组件
- 新增 `tests/test_show_repo_date_filter.py`

### 变更
- 导出精简：移除 `export.py` 中冗余列拼装逻辑，导出列与查询页展示对齐

---

## [1.0.16] - 2026-08-12

### 修复
- OSS 自动更新发布链路修复：`release.yml` 重写产物收集与 `latest.json` 组装（扩展名不能用 `${art#*.}` 截取——版本号里的点会被误切，改为按已知后缀 case 匹配），`updater.js` 同步调整检查与安装流程
- 新增发布后校验：从客户端实际访问的公网 URL 回读清单并逐个 HEAD 检查更新包，避免 endpoint/bucket 配错后仍发布成功

---

## [1.0.15] - 2026-08-12

### 修复
- OSS endpoint 改为北京节点 `oss-cn-beijing`（此前地域配置错误导致客户端拉不到更新清单）

> 本版本与 v1.0.14 内置了错误的 OSS 更新地址，需手动安装一次后续版本才能恢复自动更新。

---

## [1.0.14] - 2026-08-12

### 变更
- 自动更新改走阿里云 OSS，客户无需访问 GitHub：`tauri.conf.json` 的 updater endpoint 换为 OSS 地址，`latest.json` 内下载 URL 同步指向 OSS，发版后自动同步产物到 OSS

---

## [1.0.13] - 2026-08-12

### 修复
- 发布包缺少前端城市数据：`web/src/data/cityData.js` 之前被忽略规则误排除，导致打包后城市选择器为空

---

## [1.0.12] - 2026-08-12

### 新增
- 大麦详情新增移动端接口兜底（`app/crawlers/damai/mobile_detail.py`）：PC subpage 拿不到场次/票档时改走移动端详情，显著降低详情缺失率
- 任务日志全面中文化（`app/utils/task_log_translation.py`）：采集过程日志按规则翻译成客户可读的中文描述，前端运行日志不再是英文技术串
- 台账可见性口径（`app/utils/show_visibility.py`）：查询固定隐藏展览休闲与体育大类，采集结果同时保留可见与隐藏计数，避免任务结果与数据查看页看起来不一致

### 修复
- 采集任务生命周期与详情富化流程调整（`crawl.py` / `crawl_jobs.py` / `sqlite_store.py`），中断后原始数据可继续补跑

---

## [1.0.11] - 2026-08-03

### 变更
- 仓库卫生清理：`.gitignore` 补齐 `*.sqlite3` 及 wal/shm/journal，失效的 `web/frontend` 条目改为 `web`，新增 `.workbuddy/`
- 删除 `app/export.py`（旧版 37 列导出，全仓库无引用；生效实现是 `app/services/export.py`）
- README / BUILD / 系统架构文档中 `web/frontend` 路径漂移全部修正为 `web`；验证码脚本路径更正为 `tools/dev/`
- README 新增命名说明章节，固定 ticket-lens / daxi / daxicrawler / damai 的语义

---

## [1.0.10] - 2026-08-02

### 变更
- 猫眼采集改用移动端 API（`m.dianping.com`）：重构 `MaoyanCrawler` 核心逻辑，新增城市 ID 映射支持 40+ 城市，修复猫眼返回空数据的问题
- 清理仓库结构：删除冗余的后端与 frontend 目录及重复文件
- 城市筛选改为可搜索下拉（ShowsView / CrawlView）
- `.gitignore` 移除对构建产物的追踪

### 修复
- CI 发布路径断裂：`release.yml` 中 7 处 `web/frontend` → `web`，匹配重构后的目录结构
- `show_repo.stats()` 时区错误：`crawled_at` 存的是 UTC，改用本地日的 UTC 区间比较，此前在 CST 的 00:00-08:00 会漏计当天数据
- 采集页移除假数据（142509 / 99.82% / 伪造日志），接真实 `/api/stats`
- 新增 `tests/test_show_repo_stats.py` 回归测试

---

## [1.0.9] - 2026-07-29

### 新增
- 冰拓连续识别失败时自动刷新验证码并按三次预算重试
- 自动过码耗尽后向采集页发布人工介入状态，并弹出浏览器手动验证指引

### 修复
- 统一默认配置、设置保存和运行时的冰拓重试次数
- 人工介入弹窗可稳定关闭，不会因任务状态轮询反复弹出

---

## [1.0.8] - 2026-07-29

### 新增
- 采集详情完成后逐条规范化并即时写入数据库，长任务期间即可查看已完成数据
- 新增历史场次拆分迁移脚本，支持预览、备份和安全迁移
- macOS 升级时自动迁移旧版应用内用户数据到系统用户数据目录

### 修复
- 同一项目跨城市、关键词或翻页重复返回时先去重，避免详情重复请求和重复入库
- 演出记录按真实场次拆分，修复同日多场聚合及日期名称数字误解析问题
- 冰拓余额不再在空凭据或未保存凭据时自动显示
- 冰拓 HTTPS 查询使用随包 CA，修复桌面环境证书路径异常
- 冰拓未返回有效距离时停止付费重试并回退免费本地算法
- 顶部“有新版本”入口可直接打开更新专页并复用已检测到的更新

---

## [1.0.7] - 2026-07-27

### 修复
- Mac 客户端「检查更新失败」：`createUpdaterArtifacts` 只在 bundle 目标包含 `app` 时才产出 macOS 的 `*.app.tar.gz` 与 `.sig`，而此前 macos-aarch64 只打 `dmg`，于是 `latest.json` 缺少 `darwin-aarch64` 条目，Mac 客户端 `check()` 找不到本平台直接抛错。现改为 `bundles: app,dmg`（dmg 仍保留供首次手动安装）。Windows 未受影响——nsis 的 `-setup.exe` 本身即 updater 产物

---

## [1.0.6] - 2026-07-27

### 修复
- 演出详情弹窗场馆、团体、主办等信息显示为空：弹窗直接读行数据顶层的 `city` / `venue_name`，但列表 payload 把这些字段埋在 `venue.*` 与 `extras.*` 下。现在 `openDetail` 先把行数据拍平为规范对象再传入，同时新增 `cleanText` 去除富化字段里的残留 HTML 标签、解码实体、收敛空白
- 历史数据票档缺失：`raw_items` 表改为 upsert 避免重复堆积；`shows` 表先删旧拆分行再插入，避免场次变少时残留孤儿行；`delete_shows` 连带删除对应 `raw_items` 保持一致性
- 票档改用 `formatPriceLadder` 聚合结果与列表页保持一致；补充场馆地址展示，场馆行过滤空值后拼接避免孤立分隔符

### 新增
- 新增 `scripts/backfill_detail.py`：为已入库但未富化的演出补全场次/票档/地址（首次补跑处理 1000 条原始数据 → 3985 条规范化记录）

### 变更
- 前端引入 shadcn-vue 组件库重构全部视图，新增数据清除、列配置、导出、图片预览、详情查看等模态框
- 开发调试脚本从 `scripts/` 迁至 `tools/dev/`，`scripts/` 仅保留生产运维脚本

---

## [1.0.5] - 2026-07-26

### 新增
- 数据清除支持按范围：清除勾选的 N 条 / 清除筛选的 N 条 / 清除全部。`/api/data/clear` 接受可选 `ClearRequest`（scope + ids/筛选），不传 body 时默认整库清空以兼容旧调用；新增 `ShowRepository.delete_shows`，按 ids 或筛选删除并连带清理对应 `raw_items`

### 修复
- 勾选 N 条却导出全部：`/api/export` 支持按 ids 精确导出
- `raw_items` 改为先删同键旧行再插入，消除重复堆积导致的库无限膨胀
- 水果验证码调试落盘加 `DAXI_CAPTCHA_PROBE` 门控，避免交付版泄漏调试图片
- 清理误入库的运行产物（含个人数据的 `frontend_settings` / `raw_items` 等 4 个文件）

---

## [1.0.4] - 2026-07-26

### 新增
- 接入 Tauri 自动更新（updater 四件套 + CI 签名链路）：Cargo 与 main.rs 注册 `tauri-plugin-updater` 及 `tauri-plugin-process`，capabilities 加 `updater:default` / `process:allow-restart`，`tauri.conf.json` 开启 `createUpdaterArtifacts` 并配置 pubkey 与 endpoint；前端新增 `updater.js`、设置页「检查更新」按钮，启动静默检查并在 header 提示新版本

### 变更
- 应用改名为 **Daolue**：`productName` 与 CI 产物名 `daxi-*` → `Daolue-*`，Release 标题与说明同步。后端 exe 内部名保持 `daxi`，identifier 保持 `com.daxi.desktop` 以覆盖安装旧包
- 更换应用图标为道略文旅 logo，用 `tauri icon` 重新生成全平台图标（源图规范化为 1024×1024 RGBA、圆角外抠透明）；移除顶栏重复的 logo

---

## [1.0.3] - 2026-07-26

### 变更
- 仅版本号递进，无代码变更（该 tag 与 v1.0.2 指向同一提交）

---

## [1.0.2] - 2026-07-26

### 修复
- Release 被 Intel Mac 构建阻塞：v1.0.1 实测 `macos-13` runner 排队 2.5 小时仍未分配到机器，而 publish 的 `needs` 会等全部 matrix job，导致已成功的 Windows / macOS ARM / Linux 三个包也发不出去。matrix 去掉 `macos-x86_64`（保留注释，需要时可加回），Release 说明同步删掉 Intel Mac 下载项

---

## [1.0.1] - 2026-07-26

### 修复
- CI 打不出 mac/windows 包且不创建 Release：`bundle.targets` 写死成 `["nsis"]`（Windows 专用安装器），macOS/Linux 上 `tauri build` 跑完不产出任何包，`upload-artifact` 因 `if-no-files-found: error` 失败，而 release job `needs` 全部三个平台，mac 一挂 Release 就永远不会创建。`targets` 改为 `all`，CI 按平台用 `--bundles` 显式指定（Windows nsis / macOS dmg / Linux deb,appimage）——不在 conf 里直接走 `all` 是因为 Linux 会尝试打 rpm 而 ubuntu runner 没有 `rpmbuild`
- 包即使打出来也起不了后端：`main.rs` 找 `resource_dir/daxi/`，但 conf 把后端映射到 `backend/`，两侧路径不一致
- 同一个 tag 触发 4 条流水线、mac 包重复构建两遍：四个 workflow 合并成单一 matrix，删除 `build-{windows,macos,linux}.yml`
- macOS 不再打 universal 包，拆成 `macos-14`(arm64) + `macos-13`(x86_64) 各自原生构建

---

## [1.0.0] - 2026-07-26

首个发布版本（仓库首个提交，`feat: 大麦/猫眼演出数据采集平台 (Tauri + FastAPI)`）。

### 新增
- **桌面应用形态**：Tauri 跨平台打包,支持 Windows / macOS（Intel + Apple Silicon）
- **数据采集功能**：
  - 大麦演出数据采集,支持城市/分类筛选
  - 猫眼演出数据采集
  - 验证码自动识别(冰拓 1358 平台)+ 手动兜底
  - 阿里 x5、baxia、水果滑块验证码处理
  - 美团 Yoda 验证码处理
  - 详情页富化:场次/票档/地址信息补全
- **数据管理**：
  - SQLite 本地存储
  - 按数据来源/城市/分类/状态/关键词筛选
  - 支持按时间范围清除数据
  - 数据导出为 Excel(.xlsx) 和 CSV 格式
- **用户界面**：
  - Vue 3 + Element Plus + Tailwind CSS
  - 采集页:城市选择器 + 页数控制 + 实时日志
  - 查询页:多条件筛选 + 分页表格 + 排序
  - 设置页:验证码模式切换 + 冰拓账号配置 + 主题色调整
- **跨平台路径管理**：智能处理打包后的资源路径、数据目录、浏览器位置

### 修复
- 采集页数布局优化:左右区域 50/50 平分,输入框加宽完整显示 placeholder

### 技术栈
- **前端**: Vue 3.5 + Element Plus 2.14 + Tailwind CSS 3.4 + Vite 6
- **后端**: FastAPI 0.115 + Python 3.11
- **采集**: Playwright 1.49 + Chromium
- **打包**: Tauri 2.11 + PyInstaller
- **数据**: SQLite + Pydantic 2.10

---

## [0.0.1] - 2026-07-初

### 初始版本
- 项目初始化
- 基础爬虫架构搭建
- 验证码处理探索和测试

---

[Unreleased]: https://github.com/jingchen0529/showVisit/compare/v1.0.31...HEAD
[1.0.31]: https://github.com/jingchen0529/showVisit/compare/v1.0.30...v1.0.31
[1.0.30]: https://github.com/jingchen0529/showVisit/compare/v1.0.27...v1.0.30
[1.0.27]: https://github.com/jingchen0529/showVisit/compare/v1.0.26...v1.0.27
[1.0.26]: https://github.com/jingchen0529/showVisit/compare/v1.0.25...v1.0.26
[1.0.25]: https://github.com/jingchen0529/showVisit/compare/v1.0.24...v1.0.25
[1.0.24]: https://github.com/jingchen0529/showVisit/compare/v1.0.23...v1.0.24
[1.0.23]: https://github.com/jingchen0529/showVisit/compare/v1.0.22...v1.0.23
[1.0.22]: https://github.com/jingchen0529/showVisit/compare/v1.0.21...v1.0.22
[1.0.21]: https://github.com/jingchen0529/showVisit/compare/v1.0.20...v1.0.21
[1.0.20]: https://github.com/jingchen0529/showVisit/compare/v1.0.19...v1.0.20
[1.0.19]: https://github.com/jingchen0529/showVisit/compare/v1.0.18...v1.0.19
[1.0.18]: https://github.com/jingchen0529/showVisit/compare/v1.0.17...v1.0.18
[1.0.17]: https://github.com/jingchen0529/showVisit/compare/v1.0.16...v1.0.17
[1.0.16]: https://github.com/jingchen0529/showVisit/compare/v1.0.15...v1.0.16
[1.0.15]: https://github.com/jingchen0529/showVisit/compare/v1.0.14...v1.0.15
[1.0.14]: https://github.com/jingchen0529/showVisit/compare/v1.0.13...v1.0.14
[1.0.13]: https://github.com/jingchen0529/showVisit/compare/v1.0.12...v1.0.13
[1.0.12]: https://github.com/jingchen0529/showVisit/compare/v1.0.11...v1.0.12
[1.0.11]: https://github.com/jingchen0529/showVisit/compare/v1.0.10...v1.0.11
[1.0.10]: https://github.com/jingchen0529/showVisit/compare/v1.0.9...v1.0.10
[1.0.9]: https://github.com/jingchen0529/showVisit/compare/v1.0.8...v1.0.9
[1.0.8]: https://github.com/jingchen0529/showVisit/compare/v1.0.7...v1.0.8
[1.0.7]: https://github.com/jingchen0529/showVisit/compare/v1.0.6...v1.0.7
[1.0.6]: https://github.com/jingchen0529/showVisit/compare/v1.0.5...v1.0.6
[1.0.5]: https://github.com/jingchen0529/showVisit/compare/v1.0.4...v1.0.5
[1.0.4]: https://github.com/jingchen0529/showVisit/compare/v1.0.3...v1.0.4
[1.0.3]: https://github.com/jingchen0529/showVisit/compare/v1.0.2...v1.0.3
[1.0.2]: https://github.com/jingchen0529/showVisit/compare/v1.0.1...v1.0.2
[1.0.1]: https://github.com/jingchen0529/showVisit/compare/v1.0.0...v1.0.1
[1.0.0]: https://github.com/jingchen0529/showVisit/releases/tag/v1.0.0
