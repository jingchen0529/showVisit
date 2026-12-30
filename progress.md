## 2026-12-29 - Task: 统一管理后台侧栏与内容区配色
### What was done
- 将管理后台侧栏背景和边框改为复用右侧内容区的主题变量。
- 将侧栏菜单切换为浅色主题，并同步品牌标题和副标题文字颜色。
### Testing
- `./node_modules/.bin/tsc --noEmit` 通过。
- `./node_modules/.bin/vite build` 通过，构建仅提示现有大分包体积警告。
- 已在运行中的管理后台热更新页面中目视确认侧栏与右侧主背景一致。
### Notes
- 改动文件为 `admin-web/src/styles/global.css` 和 `admin-web/src/layouts/AdminLayout.tsx`。
- 回滚方式是将上述两个文件恢复到本任务前版本，恢复 `.admin-shell-sider` 的深色变量、`.ant-menu-dark` 选择器、品牌文字颜色以及 `Menu` 的 `theme="dark"`。

## 2026-12-29 - Task: 平铺后台菜单并下发大麦打码配置
### What was done
- 管理端将动态菜单中的页面叶子统一平铺到一级侧栏，保留父级面包屑和原有权限树。
- 新增后台 `/system/captcha` 配置页和接口，支持服务商、账号、密码、API Key、Soft ID、自动/人工、回退策略和水果滑块参数。密码和 API Key 在中央服务端加密保存，后台查询只返回配置状态。
- 新增授权客户端配置接口。桌面端在启动、授权校验和开始采集前同步中央配置，云端模式以中央配置为准，本地模式继续无需激活。
- 桌面端设置读取也会刷新已激活设备的中央打码缓存，后台保存后重新打开设置页即可看到最新状态。
- 新增 `cryptography` 运行依赖和配置加密密钥设置项。
### Testing
- `./.venv/bin/python -m pytest tests/test_remote_config.py tests/test_server_platform.py -q` 通过，7 passed。
- 临时 TestClient 验证管理端默认配置、加密保存、未授权客户端拒绝和已绑定客户端解密读取均通过。
- `admin-web` 执行 `./node_modules/.bin/tsc --noEmit` 和 `./node_modules/.bin/vite build` 通过，构建仅保留现有大分包体积警告。
- 全量 `./.venv/bin/python -m pytest -q` 为 902 passed、3 skipped、1 failed。失败是既有 `tests/test_cntc_crawler.py::test_shared_lifecycle_persists_every_complete_project` 的时间敏感夹具，夹具项目日期早于当前上海日期，被现有过期过滤逻辑排除，本次改动未触及该采集器。
### Notes
- 改动文件包括 `admin-web/src/layouts/AdminLayout.tsx`、`admin-web/src/api/system.ts`、`admin-web/src/pages/system/CaptchaPage.tsx`、`admin-web/src/router/AppRouter.tsx`、`app/services/remote_config.py`、`app/main.py`、`app/routers/license.py`、`app/routers/crawl.py`、`app/routers/settings.py`、`server/routers/admin_captcha.py`、`server/routers/client_config.py`、`server/services/captcha_config_service.py`、`server/seed.py`、`server/config.py`、`pyproject.toml`、`server/Dockerfile` 和本文件。
- 回滚方式是恢复上述本任务文件，并移除 `captcha.damai` 配置记录。生产环境回滚前应先保留中央数据库备份，桌面端会继续使用上一次本地缓存配置。

## 2026-12-29 - Task: 桌面端大麦打码配置只读化
### What was done
- 桌面端设置页将冰拓账号、密码、水果滑块类型和自动/人工模式改为只读展示，并提示配置来源是中央后台。
- 桌面端不再请求本地明文密码接口，也不再向本地设置接口提交打码账号、密码或策略字段。主题和代理仍可单独保存。
- 云端模式下本地设置接口拒绝打码字段写入，修改主题或代理时跳过打码配置写入，避免覆盖中央下发缓存。
### Testing
- `cargo test --manifest-path desktop/Cargo.toml` 通过，25 passed。
- `cargo build --manifest-path desktop/Cargo.toml` 通过。
- `./.venv/bin/python -m pytest tests/test_settings.py tests/test_remote_config.py tests/test_server_captcha_config.py tests/test_server_platform.py -q` 通过，38 passed。
- 本地运行中的桌面进程已与 `127.0.0.1:8756` 建立连接。原生窗口自动化在当前环境超时，未完成截图级视觉验收。
### Notes
- 改动文件包括 `desktop/src/views/settings_view.rs`、`desktop/src/app.rs`、`desktop/src/events.rs`、`desktop/src/api.rs`、`desktop/src/models.rs`、`app/routers/settings.py`、`tests/test_settings.py` 和本文件。
- 回滚方式是恢复上述桌面端与设置接口文件。回滚后桌面端会重新显示本地打码编辑控件，云端模式下的本地写入保护也会恢复到改动前状态。

## 2026-12-29 - Task: 统一系统配置页面与大麦打码配置
### What was done
- 将后台入口标题统一为“系统配置”，保留 `/system/captcha` 旧路径，并增加 `/system/settings` 前端兼容路由。
- 将大麦打码作为系统配置中的独立分组，改为摘要状态、服务连接、识别策略和单一保存入口，减少大面积提示和字段堆叠。
- 新增 `/api/admin/system/settings` 分组接口，继续复用 `system_settings` 表的 `captcha.damai` 记录和敏感字段加密逻辑，不回显密码与 API Key。旧的大麦打码接口继续保留兼容。
### Testing
- `./.venv/bin/python -m pytest tests/test_server_system_settings.py tests/test_server_captcha_config.py tests/test_server_platform.py tests/test_settings.py -q` 通过，37 passed。
- `cd admin-web && ./node_modules/.bin/tsc --noEmit` 通过。
- `cd admin-web && ./node_modules/.bin/vite build` 通过，构建仅提示现有大分包体积警告。
- 重启本地中央后台后，`GET /api/admin/system/settings` 返回 `captcha` 分组，后台菜单显示“系统配置”。
### Notes
- 改动文件包括 `admin-web/src/pages/system/CaptchaPage.tsx`、`admin-web/src/styles/global.css`、`admin-web/src/api/system.ts`、`admin-web/src/router/AppRouter.tsx`、`admin-web/src/utils/labels.ts`、`server/routers/admin_settings.py`、`server/main.py`、`server/seed.py`、`tests/test_server_system_settings.py`、`docs/architecture/central-platform-design.md` 和本文件。
- 旧 `/api/admin/system/captcha` 接口和 `/system/captcha` 页面路径保留，便于已有书签和客户端兼容。回滚时恢复上述文件，并停止使用 `/api/admin/system/settings` 入口即可，现有 `captcha.damai` 数据无需迁移。

## 2026-12-29 - Task: 强制桌面端密钥激活门禁
### What was done
- 桌面端授权配置默认开启强制门禁。未激活前只允许健康检查、授权状态、激活和在线复检接口，其余本地 API 统一返回 `403 LICENSE_REQUIRED`。
- 桌面端启动后先检查授权状态，未确认 `unlocked=true` 前不加载采集、查询、设置、迁移和更新数据，并停留在授权解锁页面。激活或在线复检成功后才加载完整工作区。
- 本地运行配置和随包模板均写入 `cloud.require_license: true`。测试夹具使用显式本地模式覆盖，仅用于保持历史业务单测的独立性，不影响实际运行配置。
### Testing
- `./.venv/bin/python -m pytest tests/test_license_required_default.py tests/test_server_platform.py tests/test_settings.py tests/test_remote_config.py -q` 通过，46 passed。
- `./.venv/bin/python -m pytest -q` 通过 915 项、跳过 3 项。唯一失败是既有时间敏感夹具 `tests/test_cntc_crawler.py::test_shared_lifecycle_persists_every_complete_project`，与本次授权门禁无关。
- `cargo test --manifest-path desktop/Cargo.toml` 通过，27 passed。
- `DAXI_BUNDLED_SERVER_URL=https://platform.example.test cargo test --manifest-path desktop/Cargo.toml config::tests::bundled_server_url_matches_compiled_configuration -q` 通过，1 passed。
- `DAXI_BUNDLED_SERVER_URL=https://platform.example.test cargo build --release --manifest-path desktop/Cargo.toml` 通过，且 release 二进制中可检索到该编译地址。
- 重启本地后端时注入 `DAXI_SERVER_URL=http://127.0.0.1:8800 DAXI_REQUIRE_LICENSE=true`，实测授权状态为 `required=true, cloud_enabled=true, unlocked=false`，业务接口仍返回 `403 LICENSE_REQUIRED`；中央健康检查和管理后台页面均为 200。
- `cargo build --manifest-path desktop/Cargo.toml` 通过。
- 实际运行验证：`/api/license/status` 返回 `required=true, unlocked=false`，`/api/shows`、`/api/meta`、`/api/settings`、`/api/license/local-data` 返回 403 `LICENSE_REQUIRED`，`/api/health` 返回 200。中央后台 8800、管理后台 5173、本地后端 8756 和桌面端进程均已重启。
### Notes
- 改动文件包括 `app/core/config.py`、`app/main.py`、`configs/default.yaml`、`data/configs/default.yaml`、`desktop/src/app.rs`、`tests/test_license_required_default.py`、`tests/test_server_platform.py`、`tests/conftest.py`、`.env.example`、`docs/architecture/central-platform-design.md` 和本文件。
- 回滚方式是恢复上述授权门禁文件，并将运行配置中的 `cloud.require_license` 改回 `false`。回滚后未配置中央服务器时会恢复本地免密模式，生产回滚前应先确认这符合授权要求。

## 2026-12-29 - Task: 打包内置中央平台地址
### What was done
- 桌面端通过编译变量 `DAXI_BUNDLED_SERVER_URL` 内置中央平台地址，激活页移除可编辑的服务器地址输入，只保留授权密钥输入。
- 随包 Python 后端启动时强制接收同一地址并开启授权门禁，用户数据目录中残留的旧 `DAXI_SERVER_URL` 或配置不会覆盖当前发布地址。
- GitHub Actions 正式打包复用现有 `DAXI_ADMIN_SERVER_URL` Secret 注入平台地址，并在缺少 HTTPS 地址时直接阻止生成安装包。源码开发未注入时回落 `http://127.0.0.1:8800`。
### Testing
- `cargo test --manifest-path desktop/Cargo.toml` 通过，26 passed。
- `./.venv/bin/python -m pytest tests/test_release_workflow.py -q` 通过，3 passed。
- 未硬编码仓库中不存在的正式域名，正式包需要现有发布 Secret 提供实际地址。
### Notes
- 改动文件包括 `desktop/src/config.rs`、`desktop/build.rs`、`desktop/src/backend.rs`、`desktop/src/views/license_unlock.rs`、`.github/workflows/release.yml`、`.env.example`、`docs/architecture/central-platform-design.md` 和 `tests/test_release_workflow.py`。
- 回滚方式是恢复这些文件，或移除发布步骤的 `DAXI_BUNDLED_SERVER_URL` 注入并恢复激活页的地址输入。回滚后桌面端将重新依赖用户填写或本地持久化的服务器地址。

## 2026-12-29 - Task: 安装 Wireshark 并接入开心麻花公开演出源
### What was done
- 从 `/Users/zhangyang/Downloads/29122026_Wireshark 5.0.1.dmg` 安装 Wireshark 5.0.1 到 `/Applications/Wireshark.app`，安装并验证 `Install ChmodBPF.pkg`，当前用户已加入 `access_bpf`，`dumpcap -D` 可以枚举抓包接口。
- 在授权接口上完成一次抓包。微信小程序流量主要位于加密的 `/mmtls/` 通道，未解密、未复用登录态或票务请求；从同一运行中确认了官方公开 H5 的城市、剧目、详情和票档接口。
- 新增 `mahua` 来源和匿名 HTTP 采集器，读取 `http://h5.kaixinguopiao.com` 的城市、剧目、场次、票档和售罄状态，支持北京、上海以及首页动态城市。采集器不登录、不下单、不支付、不锁座，并且不保存上游无关的手机号字段。
- 接入后端注册表、来源元数据、城市同步、配置模板、桌面来源目录、管理后台标签和公开来源文档，加入脱敏夹具与适配器回归测试。
### Testing
- `./.venv/bin/python -m pytest tests/test_mahua_crawler.py tests/test_public_integration.py tests/test_public_http.py tests/test_meta_api.py -q`：52 passed。
- `./.venv/bin/python -m pytest -q`：919 passed、3 skipped、1 failed。失败是既有时间敏感夹具 `tests/test_cntc_crawler.py::test_shared_lifecycle_persists_every_complete_project`，其 2026-12-26 演出已相对当前日期 2026-12-29 过期，与本次开心麻花改动无关。
- `cargo test --manifest-path desktop/Cargo.toml`：26 passed。
- `cd admin-web && ./node_modules/.bin/tsc --noEmit`：通过。
- 公开接口冒烟：`/home` 返回 32 个城市，北京列表返回《出马》，详情返回 7 场，首场票档接口返回 8 个票档和 1030 条票记录。
- `cargo fmt --check` 未通过仓库已有的大量格式差异，未执行全量格式化，避免触碰无关改动。
### Notes
- 改动文件包括 `app/models/enums.py`、`app/core/source_catalog.py`、`app/core/config.py`、`app/core/platform_meta.py`、`app/core/cities.py`、`app/crawlers/registry.py`、`app/crawlers/mahua/`、`app/services/meta_sync.py`、`configs/default.yaml`、`desktop/src/domain/source_catalog.rs`、`admin-web/src/utils/labels.ts`、`tests/test_mahua_crawler.py`、`tests/fixtures/public_sources/mahua/`、相关公开来源测试、`docs/public-ticket-sources.md` 和本文件。原有工作区改动未清理或覆盖。
- 公开 H5 当前 HTTPS 证书过期并重定向到 HTTP，配置暂按已验证的 HTTP 入口运行。官方恢复有效证书后，应先验证重定向和接口，再把 `sources.mahua.base_url` 切回 HTTPS。
- 回滚时仅反向应用本任务的新增 `mahua` 差异，删除 `app/crawlers/mahua/`、`tests/test_mahua_crawler.py` 和 `tests/fixtures/public_sources/mahua/`，并从同名配置、目录、文档和测试文件移除对应行。不要对这些与既有工作共存的文件执行整文件 `git restore`。

## 2026-12-29 - Task: 验证开心麻花系统端到端采集
### What was done
- 使用 CLI 通过注册表、统一编排和 JSON 后端执行 `mahua` 北京「出马」公开采集，验证不是只调用适配器单元代码。
### Testing
- `DAXI_DATA_DIR=<临时目录> ./.venv/bin/python -m app.cli crawl -s mahua -c 北京 -k 出马 -p 1 --backend json --no-enrich-detail`：真实公开接口返回 2 个项目，`by_source={'mahua': 2}`，`errors=0`。临时数据目录已删除。
### Notes
- 本次只读公开列表并关闭详情补全，避免在验收时重复请求所有场次；详情和票档已由上一轮公开接口冒烟及适配器测试覆盖。

## 2026-12-29 - Task: 兼容平台排序元数据的本地 SQLite 迁移
### What was done
- 为本地 `platforms` 主表补充 `sort_order` 字段，并在旧数据库缺列时自动迁移。
- 平台种子写入顺序同时落入 `sort_order`。旧表升级时按现有平台代码回填默认顺序，已有带排序字段的用户值继续保留。
- 增加旧平台表迁移回归测试，覆盖缺列数据库的启动路径。
### Testing
- `./.venv/bin/python -m pytest tests/test_cities.py tests/test_admin_platforms.py tests/test_server_platform.py tests/test_meta_api.py tests/test_public_integration.py -q`：53 passed。
### Notes
- 改动文件为 `app/core/cities.py`、`tests/test_cities.py` 和本文件。
- 回滚方式是恢复上述两个代码文件。回滚后本地元数据仓储查询需同步移除 `platforms.sort_order` 字段读取，旧数据库中的新增字段可保留且不影响旧代码。

## 2026-12-29 - Task: 后台平台维护与桌面端元数据收口
### What was done
- 新增中央后台平台独立维护接口与权限菜单，支持平台名称、接口地址、启停状态和排序编辑，并返回城市数量、启用数量与最近同步时间。
- 管理端新增 `/ticket/platforms` 平台表格，每个平台行提供“同步城市”按钮。城市维护页移除重复的平台卡片同步入口，改为按所属平台筛选城市。
- 本地与云端 `/meta` 均下发平台名称、排序、城市和分类。桌面端的平台选项、城市列表和演出筛选从后台元数据生成，移除桌面端本地城市同步任务、重试入口和城市维护设置页。
- 桌面端继续内部使用编译时内置中央地址完成授权激活，移除用户界面中的中央服务器地址展示。
### Testing
- `./.venv/bin/python -m pytest tests/test_cities.py tests/test_admin_platforms.py tests/test_server_platform.py tests/test_meta_api.py tests/test_public_integration.py -q`：53 passed。
- `cargo test --manifest-path desktop/Cargo.toml -q`：27 passed。
- `cd admin-web && ./node_modules/.bin/tsc --noEmit`：通过。
- `git diff --check`：通过。
### Notes
- 改动文件包括 `app/core/cities.py`、`app/repositories/meta_repo.py`、`app/repositories/remote_meta_repo.py`、`app/routers/meta.py`、`desktop/src/api.rs`、`desktop/src/app.rs`、`desktop/src/domain/crawl_logic.rs`、`desktop/src/domain/source_catalog.rs`、`desktop/src/events.rs`、`desktop/src/models.rs`、`desktop/src/views/crawl_view.rs`、`desktop/src/views/license_unlock.rs`、`desktop/src/views/settings_view.rs`、`desktop/src/views/shows_view.rs`、`server/main.py`、`server/seed.py`、`server/services/meta_service.py`、`server/routers/admin_platforms.py`、`admin-web/src/api/platforms.ts`、`admin-web/src/pages/ticket/PlatformsPage.tsx`、`admin-web/src/pages/ticket/CitiesPage.tsx`、`admin-web/src/router/AppRouter.tsx`、`admin-web/src/utils/labels.ts`、相关测试文件和本文件。工作区中其他既有未提交改动未清理或覆盖。
- 回滚时反向应用本轮平台接口、管理端页面、桌面元数据改动及对应测试。旧 SQLite 的 `sort_order` 字段可保留，不影响回滚后的旧代码。

## 2026-12-29 - Task: 平台元数据收口复核
### What was done
- 删除桌面端未再使用的动态城市同步状态与元数据同步响应模型，保留后端同步接口供平台后台调用。
- 更新架构文档与主数据注释，明确平台维护和城市同步入口归属中央后台。
### Testing
- `cargo test --manifest-path desktop/Cargo.toml -q`：27 passed。
- `cd admin-web && ./node_modules/.bin/vite build`：构建通过，仅有现有大分包体积提示。
### Notes
- 改动文件为 `desktop/src/models.rs`、`desktop/src/api.rs`、`desktop/src/domain/source_catalog.rs`、`desktop/src/views/crawl_view.rs`、`app/core/cities.py`、`app/core/platform_meta.py`、`docs/architecture/central-platform-design.md` 和本文件。回滚时恢复这些文件对应的本轮差异即可。

## 2026-12-29 - Task: 接入爱乐汇与通明湖中演大剧院小程序来源
### What was done
- 新增爱乐汇公开购票通采集器，读取匿名列表、项目详情、场次、票档和购票说明，兼容上游异常响应头，不登录、不下单、不支付、不锁座。
- 新增通明湖中演大剧院 CYY/中演票+匿名采集器，按固定场馆 ID 过滤项目，读取详情、场次、动态售卖状态、票档和图片。动态场次接口失败时保留静态场次并标记该场次不完整。
- 接入 Python 枚举、注册表、配置、来源目录、桌面端来源目录、管理端标签、CLI 帮助、元数据与公开来源文档。
- 将用户提供的中国儿艺深链、天桥艺术中心小程序名称以及带【】的爱乐汇、通明湖原文映射到已有来源或新来源，加入脱敏夹具与回归测试。
### Testing
- `./.venv/bin/python -m pytest tests/test_ailehui_crawler.py tests/test_tongminghu_crawler.py tests/test_public_integration.py tests/test_public_http.py tests/test_meta_api.py tests/test_task_log_translation.py tests/test_router_sources.py tests/test_cities.py -q`：129 passed，1 warning。
- `./.venv/bin/python -m pytest -q`：938 passed、3 skipped、1 failed。唯一失败为既有的 `tests/test_cntc_crawler.py::test_shared_lifecycle_persists_every_complete_project`，当前时间敏感夹具预期 6 项但返回 0 项，与本轮新增来源无关。
- `cargo test --manifest-path desktop/Cargo.toml -q`：27 passed。
- `cd admin-web && ./node_modules/.bin/tsc --noEmit`：通过。
- `git diff --check`：通过。
- 真实匿名接口冒烟：爱乐汇北京关键词列表 4 项，首项详情 3 场且票档完整；通明湖北京列表 4 项，首项详情 1 场且票档完整。
### Notes
- 本轮改动文件包括 `app/crawlers/ailehui/`、`app/crawlers/tongminghu/`、`tests/test_ailehui_crawler.py`、`tests/test_tongminghu_crawler.py`、对应 `tests/fixtures/public_sources/`，以及 `app/models/enums.py`、`app/core/source_catalog.py`、`app/core/config.py`、`app/crawlers/registry.py`、`app/cli.py`、`configs/default.yaml`、`desktop/src/domain/source_catalog.rs`、`admin-web/src/utils/labels.ts`、`docs/public-ticket-sources.md` 和相关测试文件。
- 本轮未把微信登录态或小程序内部协议写入采集器，爱乐汇和通明湖采用已验证的匿名公开接口。回滚时只反向移除上述新增来源和对应目录、配置、目录登记、文档及测试行，不要整文件恢复，以免覆盖工作区中其他未提交改动。

## 2026-12-29 - Task: 汇总 main 工作区改动并检查 qwhd 部署条件
### What was done
- 汇总当前工作区中央配置、版本管理、桌面激活、发布流程与旧版管理前端移除等已有变更。未纳入本机工具状态、构建缓存和截图。
- 通过 SSH 只读核对 qwhd。现有 Nginx 服务 qwhd.idaolue.com，未安装 Docker，未发现 PostgreSQL 服务，未执行部署。
### Testing
- 独立 DAXI_DATA_DIR 下运行 .venv/bin/python -m pytest -q，937 通过、4 跳过、1 失败。tests/test_cntc_crawler.py::test_shared_lifecycle_persists_every_complete_project 在 63edf84 独立归档中同样返回 0 项，预期 6 项。
- 服务端、发布、授权及配置相关 pytest 子集 54 通过、1 跳过。临时 SQLite 执行 alembic upgrade head，TestClient 请求 /api/health 返回 200。未验证生产 PostgreSQL。
- cargo test --manifest-path desktop/Cargo.toml -q 通过 27 项，cargo build --release --manifest-path desktop/Cargo.toml 成功。admin-web 下 tsc --noEmit 与 vite build 通过。git diff --cached --check 通过。
### Notes
- 文件范围包括 .env.example、.github/workflows/release.yml、admin-web/、app/、configs/、desktop/、docker-compose.yml、alembic.ini、pyproject.toml、scripts/upload_release_to_admin.py、server/、tests/、docs/architecture/central-platform-design.md 和 progress.md。
- 本次汇总前本地回滚点为 63edf84，推送前远端回滚点为 e9effac。共享分支需要撤销时使用 git revert 指定汇总提交。

## 2026-12-29 - Task: 管理后台桌面端 v1.0.37 发版准备
### What was done
- 正式服务地址配置为 https://daxi.idaolue.com，手动 Actions 支持按版本写入客户端、后端及更新地址。Linux 对上次失败的 AppRun 0744 权限修正后调用原打包工具。
- 中国儿艺历史样本按实际采集日判断过期，保留原有六条断言。
### Testing
- 复现原样本失败及手动构建版本测试失败，修复后独立 DAXI_DATA_DIR 运行 .venv/bin/python -m pytest -q，940 通过、3 跳过。带正式地址的 cargo test --manifest-path desktop/Cargo.toml -q 为 27 通过。构建步骤 bash -n 及 git diff --check 通过。
### Notes
- 文件为 .github/workflows/release.yml、tests/test_release_workflow.py、tests/test_cntc_crawler.py、docs/architecture/central-platform-design.md 和 progress.md。发布分支基线 774ede0。构建及后台上线另行验收，后台可通过版本发布页撤回。

## 2026-12-29 - Task: daxi 管理后台发布 v1.0.37
### What was done
- GitHub Actions 52530572253 以源码 5941fd4 构建 Windows x64 EXE 与 Linux x64 DEB、AppImage。通过管理员接口上传并发布到 https://daxi.idaolue.com/release/list（版本记录 1），后台来源为“后台手动”。没有创建 GitHub Release 或 v1.0.37 标签。
### Testing
- 运行中 Python 与 Rust 验证通过。两个 Actions 压缩包对照 GitHub SHA-256 通过，解包核对三个客户端中的服务地址、更新清单和版本号。使用客户端校验逻辑与内置公钥验证 Windows 签名通过。
- 后台浏览器登录显示 v1.0.37 线上生效，共 3 个文件。三份服务器文件 SHA-256 与本地一致，公网 Range 请求均返回 206 且首 4096 字节一致。latest.json 返回 Windows 更新地址及对应签名。原 qwhd 站点登录页 200。未在 Windows/Linux 实机安装。
- macos-15 共 3 次、macos-26 补构建 52537365712 共 1 次均因 GitHub Apple 芯片构建机容量不足在排队阶段取消，两个工作流整体未通过。Mac 文件未发布，未启用强制升级。
### Notes
- 本轮仓库仅追加 progress.md。补包应使用源码 5941fd4，核实 Mac 包版本和签名后仅添加缺失文件。需要回滚可在后台版本发布页撤回 v1.0.37，这是本站首版，撤回后无生效版本。

## 2026-12-29 - Task: 本机补齐 v1.0.37 Apple 芯片 Mac 安装包和更新包
### What was done
- 从同版源码 5941fd4 独立导出，写入版本、构建号与 https://daxi.idaolue.com。用本机 arm64 PyInstaller、Rust 和 cargo-packager 0.11.8 构建，保留 Chromium 和 Python 依赖的符号链接，为应用做本地临时签名，用项目原有密钥签署更新包。
- 仅在 daxi 管理后台版本 1 追加 DMG（产物 4）和带签名的 app.tar.gz（产物 5），更新下载说明。没有创建 GitHub Release。
### Testing
- hdiutil verify、codesign --verify --strict、minisign 及客户端自身签名校验通过。只读挂载 DMG 并以独立 DAXI_DATA_DIR 启动应用，确认随包后端 1.0.37、构建号 5941fd4、正式服务地址和授权门禁。未使用客户密钥激活，未验证 Apple 公证或跨版本自动安装。
- 服务器 sha256sum 与本地一致，Windows/Linux 三个原文件哈希未变。两个新文件公网 Range 请求均返回 206，首段内容相同。后台页面显示 5 个文件，latest.json 包含 darwin-aarch64 和 windows-x86_64。
### Notes
- 本次补包仓库只追加 progress.md。钥匙串未发现 Developer ID 签名身份，未做 Apple 公证。回滚时可在版本管理页面仅移除产物 4、5 并恢复原下载说明，保留 Windows/Linux 文件。

## 2026-12-29 - Task: 合并常规发布流程修复到 main
### What was done
- 以 774ede0 为基线快进合并 release/daxi-v1.0.37 至 4739205，保留手动版本输入、打包权限修复和测试时间固定。未合入临时 macOS 补构建分支，未推送发布标签。
### Testing
- 独立 DAXI_DATA_DIR 下 .venv/bin/python -m pytest -q 为 940 通过、3 跳过。设置 DAXI_BUNDLED_SERVER_URL 后 cargo test --manifest-path desktop/Cargo.toml -q 通过 27 项，cargo build --release --manifest-path desktop/Cargo.toml 成功。
- 核对工作流三平台矩阵、无固定构建提交，构建 Bash 步骤通过 bash -n。git diff --check 通过。
### Notes
- 范围为 .github/workflows/release.yml、docs/architecture/central-platform-design.md、tests/test_cntc_crawler.py、tests/test_release_workflow.py 及 progress.md。本机 Mac 产物保留在 Git 忽略的 desktop/dist/v1.0.37/。
- 若要回退流程改动，在 main 上执行 git revert 5941fd4，保留历史验收日志。后台版本状态与 Git 分开管理。

## 2026-12-29 - Task: 固定 Windows/Linux 云端构建、Mac 本机构建与统一后台草稿
### What was done
- main 提交 5d17684 将 Release 改为仅 workflow_dispatch，contents 只读。仅构建 Windows x64 和 Linux x64，Actions 产物保留 1 天。移除 GitHub Release、标签触发、GitHub 更新源与 OSS 回退。
- 在本机运行 .venv/bin/python -m scripts.release_desktop vX.Y.Z，自动触发工作流，独立导出同一提交构建 Apple 芯片 Mac，收齐 5 份文件和 2 份签名，验证后统一上传后台草稿。上线由管理员确认。
- 经确认，仅重建 qwhd 的 daxi server 容器启用专用上传令牌。令牌保留在服务器与 Mac 用户私有目录。既有数据库容器未重建，既有网站配置未改。
### Testing
- 独立 DAXI_DATA_DIR 执行 .venv/bin/python -m pytest -q，944 通过、3 跳过。cargo test --manifest-path desktop/Cargo.toml -q 通过 27 项，cargo build --release --manifest-path desktop/Cargo.toml 通过。bash -n 与 git diff --check 通过。
- .venv/bin/python -m scripts.release_desktop v1.0.37 --verify-only 通过。GitHub Actions 52547663236 的测试、Linux 和 Windows 均成功，未运行 macOS 云端任务或创建 GitHub Release。Actions 提示若干旧版动作使用 Node 24 兼容运行。
- 只读挂载新 DMG 启动，后端返回 5d17684、1.0.37、正式域名及已启用授权门禁。Windows 与 Mac 更新包均通过 minisign 和客户端验证逻辑。
- 临时本地服务和独立 SQLite 实测上传本轮 5 个文件共 1818191786 字节，文件大小、SHA-256 与签名一致，状态 draft，latest.json 返回 404。正式 CI 接口只发空请求，未带令牌 401，正确令牌 422。正式库仍仅有 5941fd4 的 v1.0.37，5 个哈希未变，无新草稿。原网站登录页 200。
### Notes
- 文件为 .github/workflows/release.yml、desktop/release.json、scripts/build_macos.sh、scripts/release_desktop.py、scripts/upload_release_to_admin.py、tests/test_release_workflow.py、tests/test_server_releases.py、.env.example、README.md、BUILD.md、docs/architecture/central-platform-design.md 和 progress.md。
- Git 回滚点 01716e5。回退前注意旧版工作流会恢复标签公开发布。服务器配置备份在 /opt/daxi/before-ci-20261229/，如需停用上传，核对后恢复其中 .env 和 compose.yaml，并在 /opt/daxi 执行 docker compose up -d --no-deps --wait server。

## 2026-12-30 - Task: 固定“打包发布”项目指令
### What was done
- 约定由执行助手查询后台全部版本，默认递增最高版本的补丁号，调用现有三端构建入口并验收草稿，正式上线留给用户。
### Testing
- 核对 BUILD.md 与发布入口 --help。运行 .venv/bin/python -m pytest -q tests/test_release_workflow.py tests/test_server_releases.py -k 'release_workflow or desktop_upload_stays_draft'，7 项通过。git diff --check 通过。此次未触发实际发布。
### Notes
- 仅修改 AGENTS.md 和追加 progress.md。回滚可删除 AGENTS.md 新增的“桌面端打包发布”节，保留进度记录。脚本参数未变。

## 2026-12-30 - Task: 老客户桌面历史库迁移、人工修订审核和批次回滚
### What was done
- 按用户确认的范围在本地开发。演出、票档和人工修订共享，采集记录按客户授权编号保存。未指定编号的离线文件用独立文件摘要区分。未连接生产库、未上传真实客户数据、未发布。
- 桌面端检测常用旧目录，展示旧库路径和数量，要求勾选确认。校验本地一致性备份，从已确认批次继续上传。按服务地址、客户、设备、数据库和 WAL 状态区分任务。处理期间变库、坏行、回执缺失均不会误报完成。
- 服务端按场次保护较新数据，允许另一客户补充缺失场次，保留原始票档和人工改价。冲突先保留云端，审核采用后展示、导出和后续重采保留人工定价。后台演出管理增加任务列表、批次明细、错误行定位、补传入口、审核和受保护的回滚。
### Testing
- 独立 DAXI_DATA_DIR 下运行 .venv/bin/python -m pytest -q --tb=short -rs --disable-warnings，964 通过、3 跳过（验证码样本缺失）、7 个警告。迁移专项 21 项通过，覆盖跨客户隔离、重复批次、丢失回执、授权变化、WAL、损坏备份、时间先后、人工改价、补场次及后续改动保护。
- 用 v1.0.0、v1.0.36 标签内的原版存储代码在临时目录生成合成库。早期库 1 条拆为 2 场，v1.0.36 的 320 元人工价保留。再次导入未新增，旧库文件哈希不变。
- 本机临时 PostgreSQL 仅监听私有 Unix socket，执行 alembic upgrade head、downgrade 20261225_0001、再次 upgrade head，验证幂等、归属、审核和批次回滚，测试后已停止。临时 SQLite + FastAPI + Chromium 实测后台上传、坏行警告、补传入口、人工价 180 → 320 审核及回滚到 180，数据库与界面一致。
- 设置 DAXI_BUNDLED_SERVER_URL 后 cargo test --manifest-path desktop/Cargo.toml -q 为 27 通过，cargo build --release --manifest-path desktop/Cargo.toml 成功，检查了迁移卡片离屏渲染。admin-web 下 pnpm typecheck 和 pnpm exec vite build（临时输出目录）通过。git diff --check 通过。未在真实客户机器上覆盖安装或进行大库实测。
### Notes
- 旧库读取、确认与导出涉及 app/routers/license.py、app/services/local_migration.py、migration_records.py、export.py。桌面端涉及 desktop/src/api.rs、app.rs、models.rs、domain/source_catalog.rs、views/settings_view.rs。
- 中央服务涉及 server/main.py、models.py、migrate_sqlite.py、migrations/versions/20261230_0002_history_migration.py、routers/admin_shows.py、client_data.py、migrations.py、services/migration_service.py、migration_jobs.py、show_service.py。后台涉及 admin-web/src/api/shows.ts、pages/ticket/ShowsPage.tsx 和 MigrationManager.tsx。
- 测试为 tests/test_local_migration.py 和 tests/test_server_platform.py。文档为 docs/README.md、docs/历史数据迁移.md 及本机按项目约定不入库的 docs/客户使用手册.md。旧版只有人工改价具备明确标记，其他编辑随演出字段合并，不能还原完整编辑历史。
- 程序回滚点为 ff84142。部署前先备份数据库，先更新服务端及后台再更新客户端。已导入业务数据须在新后台从后往前逐批回滚，保留后续改动。回退程序时先保留迁移表及回执，数据库降级不能撤销已导入数据，详见 docs/历史数据迁移.md。

## 2026-12-30 - Task: 线上管理后台更名为采集平台
### What was done
- 将浏览器标题、登录页和登录后侧栏统一改为「采集平台」，用数据库图标替换 DL，移除侧栏英文副标题。仅更新 qwhd 的 daxi 静态前端，保留旧资源，未改管理员凭据、Nginx、后端、数据库或桌面包。
### Testing
- 改动前在 Chromium 复现登录页旧名。admin-web 下运行 pnpm typecheck、pnpm exec vite build --outDir 临时目录通过，打包产物在本地 Chromium 显示新名称，部署前后 6 个文件的 SHA-256 比对一致。
- 线上 Chromium 实际登录成功，确认标签、首页侧栏、折叠和展开、版本发布页均符合预期。v1.0.38 仍为草稿，公开更新清单仍为 v1.0.37。原站登录页和 daxi 健康检查均返回 200，Nginx 配置哈希、后端和 PostgreSQL 容器 ID 未变。git diff --check 通过。
### Notes
- admin-web/index.html、admin-web/src/pages/login/LoginPage.tsx、admin-web/src/layouts/AdminLayout.tsx 更新名称和标识，admin-web/src/styles/global.css 移除不再使用的副标题样式。docs/architecture/central-platform-design.md 记录名称范围，progress.md 追加本次记录。
- 源码回滚点为 acd683e。若仍使用本次静态目录，可在 qwhd 执行 `cd /var/www/daxi/acd683e && cmp index.html /opt/daxi/web-brand-20261230-1020/web/index.html && cp -p /opt/daxi/web-brand-20261230-1020/index.before.html .index-restore && mv .index-restore index.html` 恢复旧入口。

## 2026-12-30 - Task: 采集平台后台工具栏、表格与窄屏间距优化
### What was done
- 统一列表工具栏间距、卡片内边距和页签间距，演出筛选器按内容宽度分列，窄屏自动折叠侧栏。操作列随表格滚动，避免遮挡旁边的标题和数据。
### Testing
- 使用独立 SQLite、FastAPI、Vite 与 Chromium 验证。1516px 下复现按钮间距 0、固定列覆盖相邻列 118px。调整后 768、1024、1366、1516px 下间距均为 12px，末两列覆盖宽度为 0，页面无横向溢出。迁移抽屉、导入弹窗、深色模式和其他 8 个列表页都实际打开检查过。
- admin-web 运行 pnpm typecheck 与 pnpm exec vite build --outDir 临时目录通过。四种宽度的截图均通过平铺检查和独立视觉复核。
### Notes
- 改动 admin-web/src/layouts/AdminLayout.tsx、styles/global.css 以及 pages 下的 ticket/{Shows,Cities,Platforms}Page.tsx、license/LicensesPage.tsx、system/{Users,Roles,Menus,AuditLogs}Page.tsx、release/ReleasesPage.tsx 和 progress.md。布局回滚点 98220d6，回退上述布局差异即可。未操作线上环境。

## 2026-12-30 - Task: 后台确认发布后自动清理旧安装包
### What was done
- 版本列表和详情共用确认框，说明旧包将被永久删除、其他草稿保留、恢复旧版需补传。发布事务提交成功后，清理其他曾上线的归档和撤回版本文件，保留版本信息、下载统计、审计记录和其他版本引用的文件。取消或发布失败不动原包。
- 自动上传草稿须有三端五个包、两个签名平台，发布前校验已登记文件存在且大小一致。文件缺失时禁用重新上线，补传内容变更时不复用旧签名。已清理文件不计入占用空间。清理失败单独提示，可重试。未改数据库结构、鉴权或桌面更新地址。
- 结合发布页验收继续调整 390px 下侧栏、页签、筛选器和演出操作按钮布局，避免首屏和切换页签时横向溢出。
### Testing
- 独立 DAXI_DATA_DIR 执行 .venv/bin/python -m pytest -q --tb=short -rs --disable-warnings，968 通过，3 跳过（缺少验证码及真实样本），7 个警告。覆盖上传中、缺签名、文件缺失或截断、提交失败、清理失败及重试、撤回、重新上传和恢复上线。
- admin-web 执行 pnpm typecheck、pnpm exec vite build --outDir 临时目录通过。使用构建产物、Chromium、本机独立 PostgreSQL 18 和真实 FastAPI 接口，三组各五个合成包验证列表取消、抽屉确认、旧版 5 个下载返回 404、新版及独立草稿 10 个下载返回 200。补传首个文件时禁止切换，补齐后通过列表确认重新上线。两次清理审计各记录 5 个成功、0 个失败。
- 复核 390、768、1024、1366、1516px。390px 下 9 个列表页均无整页横向溢出。最终确认弹窗、清理后列表和手机截图通过平铺及独立视觉复核。git diff --check 通过。临时服务和数据库已停止，未连接生产服务器、未执行正式发布。
### Notes
- server/services/release_service.py 负责文件校验、统计和清理，server/routers/admin_releases.py 负责发布提交、清理结果与审计，tests/test_server_releases.py 覆盖回归。admin-web/src/pages/release/ReleasesPage.tsx 更新发布交互，admin-web/src/layouts/AdminLayout.tsx、admin-web/src/stores/uiStore.ts 和 admin-web/src/styles/global.css 处理窄屏。BUILD.md、docs/architecture/central-platform-design.md 和 progress.md 说明使用及恢复步骤。
- 回滚点 98220d6。回退发布逻辑需同步回退后台前后端。已删除的包不会随代码回退恢复，需要从本机 desktop/dist 保存的原包和签名补传，再确认上线。

## 2026-12-30 - Task: 部署采集平台后台优化与新版发布清理流程
### What was done
- 提交并推送 9e4aef8 到远端 main。qwhd 已备份数据库、角色信息、compose、Nginx 配置和容器标识，备份目录为 /opt/daxi/backups/pre-9e4aef8-20261230-131643。数据库备份已在隔离 PostgreSQL 容器恢复，版本号和版本资产数量一致。
- qwhd 的 daxi 服务切换到镜像 daxi-server:9e4aef8-qwhd1，后台静态资源切换到 /var/www/daxi/9e4aef8。切换使用备用端口和 Nginx 平滑 reload，另一个 qwhd 网站保持原配置和容器不变。
### Testing
- 线上服务健康检查返回 200，qwhd 登录页返回 200，Nginx 配置检查通过，PostgreSQL 容器 ID 与备份前一致，服务容器健康且带有 9e4ef8 revision。
- 线上浏览器标题为「采集平台」，公开更新清单为已由用户此前上线的 v1.0.38。部署前数据库已只有该版本的 5 个文件，部署过程未触发发布清理。当前管理员初始环境密码已不再有效，登录接口返回 401，未重置账号。
### Notes
- 服务器回滚点为 /opt/daxi/backups/pre-9e4ef8-20261230-131643、镜像 daxi-server:acd683e-qwhd1 和静态目录 /var/www/daxi/acd683e。回滚需恢复备份配置、切换镜像和 Nginx root 后 reload。此次部署没有删除线上安装包。

### Correction
- 上一条部署记录中的路径和 revision 缩写应为 9e4aef8，正确备份目录是 /opt/daxi/backups/pre-9e4aef8-20261230-131643，正确静态目录是 /var/www/daxi/9e4aef8，正确镜像 revision 是 9e4aef8d244785a1f4be21860f9619ecc73c4b18。

## 2026-12-30 - Task: 后台最近同步排序和客户列
### What was done
- 后台演出列表默认按 `last_confirmed_at` 倒序，最近同步的数据优先出现在第一页。
- 演出接口返回最近同步授权编号及客户标签，后台表格增加“最近同步客户”列，时间列改为按最近确认时间排序。
- 保持共享演出库语义，客户标签表示最近同步者，不改变数据归属模型或采集上传协议。
### Testing
- `.venv/bin/python -m pytest tests/test_admin_show_sync_metadata.py -q` 通过 1 项。
- `.venv/bin/python -m pytest tests/test_server_platform.py -q` 通过 16 项。
- `admin-web` 执行 `pnpm typecheck` 和 `pnpm exec vite build --outDir /tmp/daxi-admin-build-current` 通过。
- `git diff --check` 通过。qwhd 已创建部署前备份 `/opt/daxi/backups/pre-sync-meta-20261230-054322`，数据库归档可由隔离 PostgreSQL 镜像读取。
### Notes
- 改动文件为 `server/services/show_service.py`、`server/routers/admin_shows.py`、`admin-web/src/api/shows.ts`、`admin-web/src/pages/ticket/ShowsPage.tsx`、`tests/test_admin_show_sync_metadata.py` 和 `docs/历史数据迁移.md`。
- 回滚方式是回退本次提交并重新构建 daxi 服务与后台静态资源，数据库无需回滚。部署前备份保留了 `.env`、compose、daxi Nginx 配置、PostgreSQL dump 和全局角色脚本。

## 2026-12-30 - Task: 关联管理员而非授权 key 名称
### What was done
- 演出列表通过 `license_keys.created_by` 关联 `admin_users`，新增响应字段 `last_license_admin`。
- “最近同步客户”列改为“关联管理员”，显示后台用户名和姓名，不再显示授权 key 的客户标签。
- 文档说明该关联代表 key 的签发/关联管理员，当前不等同于实际采集操作者。
### Testing
- `.venv/bin/python -m pytest tests/test_admin_show_sync_metadata.py -q` 通过 1 项。
- `.venv/bin/python -m pytest tests/test_server_platform.py -q` 通过 16 项。
- `admin-web` 执行 `pnpm typecheck` 和 `pnpm exec vite build --outDir /tmp/daxi-admin-build-admin-link` 通过。
### Notes
- 改动文件为 `server/services/show_service.py`、`admin-web/src/api/shows.ts`、`admin-web/src/pages/ticket/ShowsPage.tsx`、`tests/test_admin_show_sync_metadata.py` 和 `docs/历史数据迁移.md`。
- 本次不改数据库结构。若授权 key 的签发管理员被删除，页面显示“未关联管理员”。

## 2026-12-30 - Task: 演出数据桌面端对齐、独立采集记录页与四字菜单重排部署
### What was done
- 提交并推送 `ff71038` 到远端 `main`：重构 `/ticket/shows` 对齐桌面端 42 列台账/热城栏/抽屉并修复长来源标签溢出；新增 `/api/admin/crawl-runs*` 接口与独立 `/ticket/crawl-runs` 页面展示桌面端上报的采集记录；左侧 12 项菜单按四分组重排并统一为 4 字标题，`seed.py` 自动安全升级旧默认值并为既有角色补授新菜单权限。
- 在 `qwhd` 备份数据库、角色、配置与容器状态至 `/opt/daxi/backups/pre-ff71038-20261230-141251`，构建 `daxi-server:ff71038-qwhd1` 并平滑切换后端容器与 `/var/www/daxi/ff71038` 静态资源；`daxi-postgres-1` 与同机 `qwhd` 站点均未变动。
### Testing
- 本地隔离 `DAXI_DATA_DIR` 执行服务端与演出接口测试共 78 passed；`admin-web` `pnpm typecheck` 与 `vite build` 通过；Playwright Chromium 1440px（浅色/深色）与 390px 实测无报错、无横向溢出、无标签/按钮裁切。
- 线上验证：`daxi-server-1` 健康且镜像 revision 为 `ff710384d30d4b847c45330b865096164700e7f0`；`daxi-postgres-1` 容器 ID 未变；线上 `admin_menus` 已升级为 12 项四字菜单并按新顺序生效，`TicketCrawlRuns` 已授予 `super_admin`/`operator`/`viewer`，线上 `crawl_runs` 表已有 23 条历史采集记录可查；`/api/health` 返回 200，`/api/admin/crawl-runs` 未鉴权返回 401，首页已切换至 `index-CDDktiMH.js` 与 `index-BO361TTc.css`，`latest.json` 保持 `v1.0.38`。
### Notes
- 服务器回滚点为 `/opt/daxi/backups/pre-ff71038-20261230-141251`、镜像 `daxi-server:4c85e40-qwhd1` 和静态目录 `/var/www/daxi/4c85e40`（原 Nginx 备份 `/opt/daxi/app.nginx.before-ff71038`）。本次部署未修改数据库表结构或线上安装包。


## 2026-12-30 - Task: 多账号数据彻底隔离与全局弹窗视口约束部署
### What was done
- 提交并推送 `28d4e5d` 到远端 `main`：新增 `owner_user_id` 归属隔离（覆盖密钥、演出、原始详情、采集记录、迁移任务、运行总览、终端版本分布、审计日志及桌面端 `/api/client/*`），超管可查看全部并按账号筛选、签发/编辑密钥时可指定或转移归属账号；新增幂等升级模块 `server/schema_upgrade.py` 与 Alembic 迁移 `20261230_0003`；前端全局居中并约束所有 Modal/Drawer 高度不超过视口且内容区内部滚动，登录/退出时清理 React Query 缓存。
- 在 `qwhd` 备份生产数据库、角色、配置与容器状态至 `/opt/daxi/backups/pre-28d4e5d-20261230-144627`；先在隔离的临时 PostgreSQL 16 容器恢复 `daxi.dump` 并演练 `alembic upgrade head` 通过后再构建部署 `daxi-server:28d4e5d-qwhd1` 与 `/var/www/daxi/28d4e5d` 静态产物并重载 Nginx；`daxi-postgres-1` 与同机 `qwhd` 站点未变动。
### Testing
- 本地测试：46 项服务端、迁移与账号隔离测试全部通过（含本机 PostgreSQL 18 触发器与老库补列验证）；SQLite 下 `alembic upgrade head -> downgrade 20261230_0002 -> upgrade head` 回环通过；`admin-web` `tsc --noEmit` 与 `vite build` 通过；Playwright Chromium 在 `1280x720`、`1024x560`、`390x844` 三分辨率验收 22 组弹窗无溢出且超管/`alice`/`bob` 浏览器切换隔离正常。
- 线上验证：`daxi-server-1` 健康且镜像 revision 为 `28d4e5da4f716c3ff0a4cb1f7a870f1e7c14fe06`；`daxi-postgres-1` 容器 ID 保持 `964c31779bd26738382006b6d2443d76f3fe286f89b4f4031ff9412bf25d9f7a` 未变；`alembic_version` 为 `20261230_0003`，1 把密钥、1572 条演出、849 条原始详情、23 条采集记录与 1 条迁移任务均已完成 `owner_user_id` 回填；只读核验 `admin` 可见全部、`huangxin` 隔离为 0 条他人数据；`/api/health` 200，`/api/admin/system/users/options` 与 `/api/admin/shows` 未鉴权 401，首页已切换至 `index-PSOCQAVF.js` 与 `index-9UifM_BY.css`（含 `.ant-modal-container` 视口约束），`latest.json` 保持 `v1.0.38`，同机 `qwhd.idaolue.com` 保持正常。
### Notes
- 服务器回滚点为 `/opt/daxi/backups/pre-28d4e5d-20261230-144627`（含完整 `daxi.dump` 与 `globals.sql`）、镜像 `daxi-server:ff71038-qwhd1` 和静态目录 `/var/www/daxi/ff71038`（原 Nginx 备份 `/opt/daxi/app.nginx.before-28d4e5d`）。如回滚至 `ff71038`，需同步从备份恢复数据库或执行 `alembic downgrade 20261230_0002`（注意多账号产生同场演出的场景需先备份）。

## 2026-12-30 - Task: 演出搜索筛选区与演出详情抽屉 UI 重构部署
### What was done
- 提交并推送 `24ab2c8` 到远端 `main`：保留底部桌面端对齐的演出台账表格，将 `/ticket/shows` 顶部筛选卡重构为四层结构（关键词搜索+快捷筛选+高频操作、多维筛选对齐网格、圆角城市胶囊与移动端横向滚动条、底部数据汇总与运维条）；将 `ShowDetailDrawer` 重做为结构化演出档案视图（头部核心信息卡+票价区间高亮、双列场次票档网格+多场次切换、紧凑多渠道对比胶囊、分区项目档案与采集记录、可折叠说明及 16:10 现场图集），并统一浅色/深色语义 CSS 变量。
- 本次仅涉及前端静态资源，未触及后端镜像或数据库结构；在 `qwhd` 上传静态产物至 `/var/www/daxi/24ab2c8`，备份 `/opt/daxi/app.nginx` 至 `/opt/daxi/app.nginx.before-24ab2c8` 后切换 Nginx `root` 并平滑重载；`daxi-server-1`（`daxi-server:28d4e5d-qwhd1`）、`daxi-postgres-1` 及同机 `qwhd.idaolue.com` 均保持原状。
### Testing
- 本地验证：`admin-web` 执行 `tsc --noEmit` 与 `vite build` 零错误通过；Impeccable 静态规范检测返回 `[]`；Playwright Chromium 在 `1440x900`（亮/暗色）、`1280x720`（亮色）与 `390x844`（移动端）完成 11 张截图与交互复核，零控制台/页面错误、零横向溢出、桌面端筛选栏严格单行对齐且抽屉高度不超视口。
- 线上验证：`https://daxi.idaolue.com/` 已切换至 `index-rCdCaCiS.js` 与 `index-BPcy7V0N.css`（确认包含 `.show-filter-footer`、`.show-detail-hero-panel`、`.show-tier-grid`）；`/api/health` 返回 200，`latest.json` 保持 `v1.0.38`，`daxi-server-1` 与 `daxi-postgres-1` 均 healthy，`https://qwhd.idaolue.com/` 返回 302 正常。
### Notes
- 回滚方式：在 `qwhd` 将 `/opt/daxi/app.nginx.before-24ab2c8` 覆盖回 `/opt/daxi/app.nginx`（指向 `/var/www/daxi/28d4e5d`），执行 `nginx -t && systemctl reload nginx` 即可瞬间回退，无需重启后端容器或处理数据库。

## 2026-12-30 - Task: 收紧授权管理权限并增加签发配额
### What was done
- 普通后台账号保留授权列表和校验流水的本人范围查看权限，移除默认 `operator`、`viewer` 角色的签发、编辑、停用、恢复和吊销按钮权限。服务端新增超级管理员守卫，即使旧自定义角色仍带有这些按钮权限也不能执行写操作。
- 增加授权签发边界。默认单次最多 20 把，每个归属账号最多保留 100 把未吊销密钥，两个值可通过 `DAXI_SERVER_LICENSE_BATCH_MAX` 和 `DAXI_SERVER_LICENSE_OWNER_QUOTA` 调整。超额请求整批拒绝，配额查询和成功响应返回当前使用量，拒绝写入 `license.batch_create_rejected` 审计记录。
- 更新后台授权页的只读提示、配额展示和动态单次上限，补充授权权限、配额、绑定生命周期和回滚边界文档，并修正中央架构文档中的令牌有效期和角色说明。
### Testing
- `.venv/bin/python -m pytest -q --tb=short` 通过，979 passed，3 skipped，7 warnings。
- `.venv/bin/python -m pytest -q tests/test_license_permissions_quota.py tests/test_account_data_isolation.py --tb=short` 通过，7 passed。
- `admin-web` 执行 `pnpm typecheck` 和 `pnpm exec vite build --outDir /tmp/daxi-admin-auth-quota-build-2` 通过。构建存在已有的 Vite 大 chunk warning，未阻断构建。未执行浏览器手工交互验收。
- `git diff --check` 通过。
### Notes
- 改动文件包括 `server/config.py`、`server/deps.py`、`server/routers/admin_licenses.py`、`server/services/license_service.py`、`server/seed.py`、`admin-web/src/api/licenses.ts`、`admin-web/src/pages/license/LicensesPage.tsx`、`tests/test_license_permissions_quota.py`、`tests/test_account_data_isolation.py`、`docs/architecture/license-permission-and-quota.md`、`docs/architecture/central-platform-design.md`、`docs/README.md` 和本文件。
- 本轮未提交、未推送、未部署。回滚时回退上述源码、测试和文档差异即可，数据库无需迁移，已有授权密钥和设备绑定不会被修改。若只需放宽角色菜单，可恢复 `server/seed.py` 中的默认角色权限并重新运行服务初始化。

## 2026-12-30 - Task: 授权权限与配额改造部署上线
### What was done
- 将已推送的 `dc0491a32d4bddd1235b53cc3d5c63439adce072` 部署到 `qwhd`。后端切换为 `daxi-server:dc0491a-qwhd1`，前端静态资源切换为 `/var/www/daxi/dc0491a`，Nginx 与 compose 已更新并重载，未执行数据库结构迁移。
- 普通后台账号通过线上浏览器强制刷新验收，授权页仅显示本人 1 把密钥和 `1 / 100` 配额，只有“流水”操作，没有签发、编辑、停用、恢复或吊销入口。
- 部署前完整备份保存在 `/opt/daxi/backups/pre-dc0491a-20261230-074740`，包含环境配置、compose、Nginx 配置、PostgreSQL dump、全局角色脚本、容器检查信息和 SHA256 校验。
### Testing
- 本地既有验证保持通过：后端 `979 passed, 3 skipped`，`admin-web` `pnpm typecheck` 和 Vite 生产构建通过，授权权限/配额专项测试 `7 passed`。
- 线上 `daxi-server-1` 与 `daxi-postgres-1` 均为 `healthy`；本机及公开 `https://daxi.idaolue.com/api/health` 均返回 200。
- 公开首页已加载 `index-3kSdUgtT.js`，静态资源返回 200；未鉴权访问 `/api/admin/licenses` 返回 401。
- 超级管理员的写操作未使用有效生产账号在浏览器中单独执行，已由本地接口测试覆盖 `require_super_admin`、单次上限、归属账号配额和拒绝审计路径。
### Notes
- 当前回滚点为 `/opt/daxi/backups/pre-dc0491a-20261230-074740`、镜像 `daxi-server:28d4e5d-qwhd1` 和静态目录 `/var/www/daxi/24ab2c8`。回滚时恢复备份中的 `compose.yaml` 与 `app.nginx`，执行 `docker compose up -d`，再运行 `nginx -t && systemctl reload nginx`。数据库无需回滚。

## 2026-12-30 - Task: 后台全站页面 UI 样式统一与抽屉弹窗层级修复部署
### What was done
- 提交并推送 `8e9683f` 到远端 `main`：在 `App.tsx`、`AdminLayout.tsx` 与 `global.css` 建立全站统一的页面头（`.admin-page-head`）、KPI 指标网格（`.admin-kpi-grid`）、筛选卡（`.admin-filter-card`）、一体化表格卡（`.admin-table-card`）、紧凑数据表（`.admin-table`）及抽屉分区样式，全局关闭按钮二字自动插空格并统一 32px 控件高度与亮/暗色语义令牌。
- 逐页重构全部 15 个后台页面及抽屉/弹窗：修复 `CrawlRunsPage` 因 `.show-action-bar` 缺失导致筛选控件零间距贴死的问题；统一总览、演出、采集记录、城市、平台、授权、版本、账号、角色、菜单、审计、系统配置、个人中心、登录及异常页的间距、表格密度、移动端自适应与暗色模式；修复菜单弹窗双列表单宽度与系统配置页眉标/暗色硬编码；将演出详情抽屉与版本产物抽屉内打开的同级弹窗（图片预览、清单预览、发布确认等）显式提升至 `zIndex={1200}`，彻底解决抽屉盖住图片预览弹窗的问题。
- 本次仅涉及前端静态资源，未触及后端镜像、数据库结构或桌面端安装包；在 `qwhd` 上传静态产物至 `/var/www/daxi/8e9683f`，备份 `/opt/daxi/app.nginx` 至 `/opt/daxi/app.nginx.before-8e9683f` 后切换 Nginx `root` 并平滑重载；`daxi-server-1`（`daxi-server:dc0491a-qwhd1`）、`daxi-postgres-1` 及同机 `qwhd.idaolue.com` 均保持原状。
### Testing
- 本地验证：`pnpm --dir admin-web typecheck` 与 `vite build` 零错误通过；全站 CSS 类名核对无缺失；Playwright Chromium 完成 `1440x900`（亮色全 14 页 + 抽屉 + 暗色 3 页）与 `390x844`（移动端 4 页）共 21 组渲染与交互验证，全部满足 `overflow=0`、`touching=[]` 与零控制台/页面报错；专项验证演出详情抽屉内点击海报预览与版本抽屉内预览清单弹窗层级均为 `1200 > 1000` 且置顶无遮挡。
- 线上验证：`https://daxi.idaolue.com/` 已切换至 `index-C1T5Ue60.js` 与 `index-Cl01GBfY.css`（确认包含 `.admin-filter-card`、`.admin-kpi-grid`、`.admin-page-head`、`.admin-table-card`、`.show-action-bar`），JS/CSS 返回 200；`/api/health` 返回 200，`/api/releases/latest.json` 保持 `1.0.38`，`daxi-server-1` 与 `daxi-postgres-1` 均 healthy，`https://qwhd.idaolue.com/` 返回 302 正常。
### Notes
- 回滚方式：在 `qwhd` 将 `/opt/daxi/app.nginx.before-8e9683f` 覆盖回 `/opt/daxi/app.nginx`（指向 `/var/www/daxi/dc0491a`），执行 `nginx -t && systemctl reload nginx` 即可瞬间回退，无需重启后端容器或处理数据库。
