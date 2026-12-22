# ticket-lens / daxi

- Python 3.11+、FastAPI、Pydantic 2、httpx；桌面客户端采用 Rust 原生 CPU 渲染框架 CPUI（`desktop/`，通过 `cargo-packager` 打包）。
- 源码在 `app/`，测试在 `tests/`；桌面客户端在 `desktop/`。CLI 入口为 `app/cli.py`，编排入口为 `app/services/crawl.py`，采集器在 `app/crawlers/` 注册。
- 使用已有 `.venv/bin/python -m pytest` 执行后端测试；桌面端执行 `cargo test --manifest-path desktop/Cargo.toml` 和 `cargo build --release --manifest-path desktop/Cargo.toml`。
- 外部票务接口测试使用独立 `DAXI_DATA_DIR` 或显式临时 SQLite 路径，保留用户现有 `data/`。真实请求应节流，只读取公开数据。
- `RawShowItem` 经 pipeline 规范化并按场次拆分，保留稳定平台项目/场次ID、票档原文和来源；列表快照不得覆盖已完整详情。
- 本地后端固定端口8756，CPUI 桌面端（`desktop/src/backend.rs`、`desktop/src/api.rs`）保持一致。新增纯HTTP源设置 `requires_browser=False`。
- 业务数据与缓存不提交；测试样本放 `tests/fixtures/`，移除会话头和个人信息。复盘写 `ERROR_PREVENTION_LOG.md`。
