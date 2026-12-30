# ticket-lens / daxi

- Python 3.11+、FastAPI、Pydantic 2、httpx；桌面客户端采用 Rust 原生 CPU 渲染框架 CPUI（`desktop/`，通过 `cargo-packager` 打包）。
- 源码在 `app/`，测试在 `tests/`；桌面客户端在 `desktop/`。CLI 入口为 `app/cli.py`，编排入口为 `app/services/crawl.py`，采集器在 `app/crawlers/` 注册。
- 使用已有 `.venv/bin/python -m pytest` 执行后端测试；桌面端执行 `cargo test --manifest-path desktop/Cargo.toml` 和 `cargo build --release --manifest-path desktop/Cargo.toml`。
- 外部票务接口测试使用独立 `DAXI_DATA_DIR` 或显式临时 SQLite 路径，保留用户现有 `data/`。真实请求应节流，只读取公开数据。
- `RawShowItem` 经 pipeline 规范化并按场次拆分，保留稳定平台项目/场次ID、票档原文和来源；列表快照不得覆盖已完整详情。
- 本地后端固定端口8756，CPUI 桌面端（`desktop/src/backend.rs`、`desktop/src/api.rs`）保持一致。新增纯HTTP源设置 `requires_browser=False`。
- 业务数据与缓存不提交；测试样本放 `tests/fixtures/`，移除会话头和个人信息。复盘写 `ERROR_PREVENTION_LOG.md`。

## 桌面端打包发布

用户说“打包发布”时，默认执行到 **daxi 后台草稿验收**，由用户手动上线。不得调用发布接口、切换线上版本、推送版本标签或创建 GitHub Release。

1. 核对本机 `main` 已提交并与 `origin/main` 同步。通过管理后台版本列表（`GET /api/admin/releases`，按需翻页）读取全部版本，包含草稿、已上线、已归档和已撤回版本。未指定版本时，按数字比较 `X.Y.Z`，取最高版本的补丁号加一，例如 `v1.0.39` → `v1.0.40`，无需用户报版本号。无法核实版本时停止并说明原因，不凭公开更新清单或 Git 标签猜号。仅重试同一提交的未完成草稿时复用原版本。
2. 在本机 Apple 芯片 Mac 的仓库根目录运行 `.venv/bin/python -m scripts.release_desktop vX.Y.Z`，将占位符替换为本次版本。由该入口触发 GitHub Actions 构建 Windows x64 和 Linux x64，本机同步构建 macOS arm64。三端使用同一提交和版本，服务地址为 `https://daxi.idaolue.com`。验签后统一自动上传，等待命令完成。重试方法见 [BUILD.md](BUILD.md)。
3. 在[版本发布页](https://daxi.idaolue.com/release/list)核实草稿版本、提交、EXE、DEB、AppImage、DMG 和 `.app.tar.gz` 五个文件，确认 Windows 和 macOS 更新签名就绪、线上版本未变。汇报版本号、提交、Actions 链接和草稿状态，提示用户手动上线。缺包或校验失败时明确报告未完成项。
