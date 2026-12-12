# ticket-lens / daxi

- Python 3.11+、FastAPI、Pydantic 2、httpx；前端 Vue 3 + Vite，桌面壳 Tauri 2。
- 源码在 `app/`，测试在 `tests/`；前端在 `web/`。CLI 入口为 `app/cli.py`，编排入口为 `app/services/crawl.py`，采集器在 `app/crawlers/` 注册。
- 使用已有 `.venv/bin/python -m pytest` 执行后端测试；前端在 `web/` 执行 `npm test` 和 `npm run build`。
- 外部票务接口测试使用独立 `DAXI_DATA_DIR` 或显式临时 SQLite 路径，保留用户现有 `data/`。真实请求应节流，只读取公开数据。
- `RawShowItem` 经 pipeline 规范化并按场次拆分，保留稳定平台项目/场次ID、票档原文和来源；列表快照不得覆盖已完整详情。
- 本地后端固定端口8756，前端开发代理与Tauri配置保持一致。新增纯HTTP源设置 `requires_browser=False`。
- 业务数据与缓存不提交；测试样本放 `tests/fixtures/`，移除会话头和个人信息。复盘写 `ERROR_PREVENTION_LOG.md`。
