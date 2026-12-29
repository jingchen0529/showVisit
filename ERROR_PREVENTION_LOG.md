# 问题复盘与回归

## 2026-12-09：十个公开票务来源接入

以下问题在真实接口、浏览器或针对性测试中发现并修复；不涉及线上发布。

| 问题与原因 | 修复 | 防复发证据 |
|---|---|---|
| 大眼睛合法空搜索返回 `data={total:0,rows:null}`，严格数组校验误报失败 | 仅接受已观察到的明确整数零总数与显式null行；其他畸形数据仍失败 | `test_daeyes_crawler.py` 空搜索/畸形响应用例；真实十源空任务重跑0异常 |
| 保利把 `actuallyPrice` 面值当作优惠价，漏掉七折金额 | 展示金额优先 `price`，保留原价和独立政策 | `test_poly_crawler.py` 真实优惠响应；同场页面显示70元与原价100元 |
| 空场次/空票档/无效价格或ID也可能被标完整 | 各适配器验证必要字段，分场记录失败；保留可用部分并报告任务失败 | 五类适配器中的完整性与部分失败测试 |
| 项目末场开始时间被当成单场结束时间 | 新十源仅采用明确 `session.end_time`；旧三源保留兼容逻辑 | `test_public_integration.py` 十源缺失、明确结束及旧源兼容回归 |
| 天桥缺失 `isCombo` 时默认单张，库存哨兵容易被误解 | 仅按明确非套票标志、票数字段或名称判张数，未知保持null | `test_tqpac_crawler.py` 字段缺失/类型/套票/999999用例 |
| 已有完整详情被同场数的失败重采覆盖 | 按完整性保护已有raw和show，不能只比较场次数/票档数 | `test_public_integration.py` 失败重采不覆盖完整介绍 |
| 仅创建元数据表的SQLite文件被当成已有演出库，首次界面500 | `ShowRepository.exists()` 检查shows表存在 | `test_public_integration.py` 新数据库空统计回归 |
| 其他渠道最近确认时间按演出时间直接截UTC字符串 | 采集时间走UTC转本地函数，采用last_confirmed_at；演出墙钟时间独立 | `web/tests/channelDetail.test.js` 05:48→13:48及19:30不偏移 |
| 新来源沿用大麦“待补详情/一键续采”日志容易误导 | 使用完整来源标签；新源说明重新采集补全 | `test_task_log_translation.py` 新十源保存/取消文案回归 |

验收使用独立 `reports/public_platform_acceptance/` 数据目录。真实返回样本位于 `tests/fixtures/public_sources/`；运行日志及原始验收报告按现有 `.gitignore` 保留在本地。

## 2026-12-10：北京十平台全量采集

| 问题与原因 | 修复与复核 |
|---|---|
| 国家大剧院第 10 页出现无售票 ID 的预告，解析中止后两页 | 使用标题、场馆和日期生成稳定的列表身份，保留预告并标记待补详情。实测重跑 11 页；已预告但未公布日历的项目保留官网描述，空档不写成 0 元 |
| 慢速详情穿插分页时，保利和大眼睛发生上架变化和页间重复 | 先遍历列表，再补详情。列表失败仍处理已发现项目并报告异常。两站分别复扫 6 页和 41 页，检查唯一 ID 并补采差集 |
| 保利、大眼睛把常驻票品的开始日当成截止日 | 保留上游明确的有效期，场次时间仍记录原值。保利定向重采，大眼睛回放真实响应恢复受影响项目 |
| 保利四个已结束历史项目返回空场次，被列为采集失败 | 用已结束标志和公开档期核验，过滤后再统计详情失败。四个项目定向复查仍无场次，保留原始响应供追溯 |
| 麦座双人套票漏读中文张数 | 保留套票总额，提取明确中文张数。对梅兰芳 17 个项目回放，修复 44 个票档 |
| 大眼睛数量 0 表示张数未提供，规范化会拒绝票档 | 未知张数保留为空，保存原始字段和金额，覆盖迪士尼特展实际响应 |
| 同场折叠代表行可能没票档，而同组有公开票档 | 查询优先展示有票档的行，组内所有来源和票品变体仍可查 |

### 桌面端城市范围对齐

保利和大眼睛的采集器已有线上城市字典，桌面只读取初始北京种子。现通过元数据同步接入各自的城市列表，保留上次成功结果。桌面多来源任务按各平台的启用城市分别派发，避免把城市并集直接交给每个采集器。前端切换时保留共同支持的已选城市，清理不适用的选择和搜索条件。

城市列表只有一项时，自动选中并用一行显示。回归测试覆盖清空后切到单城市、从「全部」收窄到单城市，以及唯一城市不是北京的情况。多城市滚动区重新挂载时重新绑定字母索引监听。

## 2026-12-13：审查问题批量修复（Spec 1–12 与诊断路径规范）

| 问题与原因 | 修复 | 防复发证据 |
|---|---|---|
| 大眼睛/天桥缺场次 ID 或日期仍标 `detail_complete`，规范化过滤后 SQLite 删掉历史完整场次 | 采集器校验场次 ID 与合理年份日期；规范化与存储层复核有效场次数和 `ticket_sessions_requested`；非完整快照绝不删除历史真实场次行 | `test_daeyes_crawler.py`、`test_tqpac_crawler.py`、`test_sqlite_storage.py` 连续两次重采回归 |
| 大眼睛/保利/麦座在声明仍有总数或下一页时返回空页却报告成功 | 三类适配器与国家大剧院均增加空页/总页数/总条数完整性校验，异常分页显式抛错 | `test_daeyes_crawler.py`、`test_poly_crawler.py`、`test_maitix_crawler.py` 分页异常用例 |
| 无票档场次沿用父项目汇总价格和在售状态，污染列表与导出 | 拆分时隔离项目参考价（`extras.project_*`）与单场实际价/状态；前端展示「票价待公布」、导出留空 | `test_public_integration.py`、`test_export.py`、`web/tests/sourceCatalog.test.js` |
| 保利学生票误判为标准票、0 元票档进入可购单人最低价、`ticketCount=0` 触发模型校验丢弃项目 | 优先识别学生票/套票/优惠票；0 元票档置非可售且不参与单人最低价；非正张数归一化为 `None` 且逐档容错 | `test_poly_crawler.py` 边界样本回归 |
| 大眼睛城市字典归一化同名不同 ID 时后者静默覆盖前者 | 抽离公共 `parse_public_city_dictionary` 供同步与采集器复用，冲突城市显式报错 | `test_daeyes_crawler.py` 歧义城市回归 |
| 跨渠道折叠后弹窗只提示删除 1 条实删 3 条；编辑搜索框未点筛选却扩大删除范围 | 新增 `POST /api/data/clear/preview` 计算去重场次、渠道行与原始记录数；前端分离草稿 `filters` 与已生效 `appliedFilters`，弹窗绑定确认快照 | `test_router_shows_mutations.py`、`web/tests/showMutations.test.js`、`web/tests/clearDataModal.test.js` |
| 无平台场次 ID 的同时间同名场次在入库二次拆分时丢失 `:2` 防撞后缀导致覆盖 | `split_show_by_sessions` 识别已带稳定拆分 ID 的单场次行并保持幂等 | `test_sqlite_storage.py`、`test_router_shows_mutations.py` 端到端回归 |
| 提交任务后尚未进入协程即取消时，`finally` 未执行导致状态停在 `PENDING` 锁死后续提交 | 任务注册 `done_callback` 统一收尾，`cancel()` 立即回收未启动任务状态 | `test_router_crawl.py` 立即取消回归 |
| `CrawlJob.enrich_detail` 默认 `True` 覆盖配置文件 `crawl.enrich_detail: false` | `CrawlJob.enrich_detail` 默认 `None` 遵循配置，CLI 显式透传配置与 `--enrich-detail/--no-enrich-detail` 选项 | `test_cli.py`、`test_crawl_service.py` 配置优先级回归 |
| `release.yml` 仅按 tag 判断发布且先传 `latest.json` 后传安装包；诊断落盘写死相对 `data/` | 发布 job 限制 `github.event_name == 'push'`；OSS 先上传并公网校验安装包与 `.sig`，最后覆盖 `latest.json`；诊断产物统一走 `paths.captcha_probe_dir()` 并受 `DAXI_CAPTCHA_PROBE=1` 门控 | `test_release_workflow.py`、`test_paths.py` |
| 子目录 `admin-web`（vue-vben-admin）的 `prepare` 钩子自动执行 `lefthook install`，污染主仓库 `.git/hooks/` 与根目录 `lefthook.yml` | 移除 `admin-web/package.json` 中的 `prepare` 钩子并清理主仓库根残留钩子/示例文件；`RequestClient` 的 `PATCH` 统一通过 `requestClient.request(..., { method: 'PATCH' })` 调用并以 `vue-tsc` 验收 | `pnpm --filter @vben/web-antd typecheck`、`git status` |
| 桌面端测试切换 `DAXI_DATA_DIR` 时因 `paths.data_dir()` 存在 `@lru_cache` 导致 `license_state.json` 串扰后续测试 | 涉及修改 `DAXI_DATA_DIR` 或授权状态的测试前后显式调用 `paths.data_dir.cache_clear()` 并重置 `LicenseClient` | `tests/test_server_platform.py`、`tests/test_settings.py` |

## 2026-12-22：新增北京音乐厅、中国木偶艺术剧院、北京儿童艺术剧院与中国儿童艺术剧院

以下问题在真实接口、官方前端代码与针对性测试中发现并修复；不涉及线上发布。

| 问题与原因 | 修复 | 防复发证据 |
|---|---|---|
| 麦座新版响应式模板租户在缺少官方常量请求头 `site: m` 时返回 `code=200` 但列表为空或场次为 0，空结果会被当成“该剧院没有演出”的成功 | 对照官方前端请求拦截器与 `web_intl/1.0.66` 代码后，在共用 `site_headers` 中统一带上 `site: m`；八个麦座站点带/不带对照实测，原五站结果集不变，北京音乐厅 0→11、北京儿童艺术剧院 0→5、中国木偶艺术剧院 9→11 | `test_maitix_crawler.py` 八站请求头断言、`test_official_site_header_accompanies_every_tenant_request`（去掉头或改成其他值均失败） |
| 麦座套票人数写在“套票”之后（“套票三人”）或写在“原价180*2”乘数里时 `ticket_count` 落成未知，桌面端“套票含 N 张”缺失 | 人数取自紧邻“套票”前后的中文数词，或括号内“面值*张数”的乘数；“一大一小”等构成描述仍保持未知 | `test_package_headcount_follows_the_name_whichever_way_it_is_written`；真实采集的 77 个套票名称回放全部识别且与原值零冲突 |
| 儿艺票务在缺少租户头时以 HTTP 200 返回 `code=14001 请求来源不合法`，易被误读为空列表 | 适配器带官方前端拦截器的静态头（`vchannel/version/groupcode/language`，匿名 `membercode/token` 为空）并校验业务码 | `test_rejected_source_is_not_an_empty_success`、`assert_official_context` |
| 儿艺票务列表 `total`（8）大于 `records`（6），按 total 对账会把官网实际展示的列表误判为不完整 | 以官方列表页使用的 `pages/records` 翻页；页数缺失、空页仍有后页、重复页才报错 | `test_public_list_sends_the_official_anonymous_context_and_follows_declared_pages`、`test_incomplete_or_repeated_pages_raise_instead_of_partial_success` |
| 儿艺阶梯优惠票档的 `sellprice` 是购买数量最多一档的单价，直接当单价会低估实际支出 | 金额取 `sellprice`、票面数字记为原价、类别记为优惠，并在说明中列出每一档“每满 N 张立减 X 元（单价 Y 元）” | `test_policy_tiers_keep_the_face_value_and_the_whole_discount_ladder`（真实优惠响应样本） |
| 儿艺场次不可选时官方只灰显不标原因，场次级“售罄”与“已关闭”需要区分 | 状态按官方按钮逻辑映射：`saleflag=2` 已取消、`saleable=1` 在售、其余已过关闭时间记停售、未过记未知；项目级无可选场次按官方“已售罄” | `test_session_status_follows_the_official_session_chip`、`test_project_status_follows_the_official_buy_button`、`test_tier_status_follows_the_official_price_chip` |
| 新适配器的端到端测试直接调用 `crawl()`，而基类在内部自建 HTTP 客户端，注入的 mock 未被使用，测试对线上发了未节流的真实请求 | 测试改为 monkeypatch 客户端工厂，使 `crawl()` 创建的客户端只走 mock 传输，并断言全部请求都经过 mock | `test_shared_lifecycle_persists_every_complete_project`（25 个请求全部命中 mock，耗时 0.2s） |
| 来源需要在 Python 枚举、桌面端 Rust 目录、管理端 TS 标签三处分别登记，任一处遗漏都不会被现有测试发现 | 新增三端一致性测试与桌面端目录单测 | `test_source_catalog_is_the_same_in_backend_desktop_and_admin`、`source_catalog.rs` 的 `lists_maitix_hall_puppet_and_children_sources_with_labels` |

## 2026-12-29：爱乐汇与通明湖中演大剧院公开来源接入

| 问题与原因 | 修复 | 防复发证据 |
|---|---|---|
| 爱乐汇购票通详情偶发返回带非法空格的响应头，HTTP 客户端会在拿到 HTML 前抛出协议错误 | 详情页和票档请求保留标准 HTTP 路径，遇到该协议错误时使用同一公开 URL 的 urllib 回退，不引入登录态 | `test_ailehui_crawler.py` 的详情、票档与回退用例；真实详情 3 场完整 |
| 通明湖列表包含其他场馆项目，直接按关键词会混入结果；动态场次或票档接口失败时丢失静态日历 | 按通明湖固定场馆 ID 过滤；静态场次始终保留，动态失败逐场标记不完整并阻止详情误报 complete | `test_tongminghu_crawler.py` 的场馆过滤、动态失败和票档回归；真实列表 4 项 |
| `canBuyCount=999999` 是票星球库存哨兵，不能当作实际余票数 | 只用该字段判断售卖状态，不落实际库存数量 | 通明湖票档夹具与详情状态断言 |
| 用户从微信分享复制的名称包含【】包装和小程序深链，单纯按精确中文名解析会漏源 | 增加品牌包含匹配、儿艺深链和天桥 URL 别名，并保留来源去重 | `test_public_integration.py` 覆盖 33 个来源解析用例 |
