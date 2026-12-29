# 中央云端平台、一机一密授权与 RBAC 管理后台架构设计

## 1. 系统拓扑

```mermaid
flowchart LR
    subgraph Desktop["桌面客户端 (Tauri 2 + Vue 3 + 本地 FastAPI 8756)"]
        Tauri["Rust 壳\n硬件指纹采集 get_device_identity"]
        WebUI["桌面前端 web/\n密钥解锁门禁 + 采集/查询/设置"]
        LocalAPI["本地采集引擎 app/\nPlaywright + 13 平台采集器\nLicenseGuard + RemoteStorage"]
        Tauri --> WebUI
        WebUI --> LocalAPI
    end

    subgraph Cloud["中央平台"]
        Server["中央 FastAPI 服务 server/ (8800)\nRBAC鉴权 / 密钥授权 / 演出与城市主数据"]
        PG[("PostgreSQL 16+\n全局共享演出库 + 城市主数据\n+ 不可解绑密钥 + RBAC")]
        AdminWeb["后台管理端 admin-web/\nvue-vben-admin v5 (web-antd)"]
        AdminWeb --> Server
        Server --> PG
    end

    LocalAPI -->|"HTTPS + 绑定设备 JWT\n激活/强联网校验/写入演出/读取城市"| Server
```

### 核心职责边界
- **桌面端本地运行态**：本机仅保留 `cookies/`、大麦断点 JSON、前端主题/列偏好以及已激活密钥与服务端地址配置（`license_state.json`）；不再将业务演出数据与城市主数据孤立存在本地 SQLite。
- **中央服务端 (`server/`)**：统一托管 PostgreSQL 中的演出数据（`shows`、`raw_items`、`crawl_runs`）、平台/城市/分类主数据（`platforms`、`cities`、`categories`）、设备永久绑定密钥（`license_keys`、`license_events`）与后台 RBAC（`admin_users`、`admin_roles`、`admin_menus`、`admin_audit_logs`）。
- **向后兼容**：本地未配置 `DAXI_SERVER_URL` 且未启用云端模式时，桌面端既有本地 SQLite 路径和全部 812 项既有后端测试继续完整兼容；一旦配置 `DAXI_SERVER_URL`（或打包生产环境开启 `DAXI_REQUIRE_LICENSE=true`），所有业务请求必须先完成设备密钥解锁并通过中央服务端读写数据。

## 2. 一机一密不可解绑机制

### 2.1 设备硬件指纹采集
- **Rust Tauri 原生命令 `get_device_identity`**：
  - macOS：读取 `IOPlatformUUID` + `IOPlatformSerialNumber`（`ioreg -rd1 -c IOPlatformExpertDevice`）
  - Windows：读取注册表 `HKLM\SOFTWARE\Microsoft\Cryptography\MachineGuid` + 主板/BIOS UUID（`wmic csproduct get uuid` / `powershell Get-CimInstance`）
  - Linux：读取 `/etc/machine-id` 或 `/sys/class/dmi/id/product_uuid`
  - 使用 SHA-256 哈希结合应用固定域盐生成 64 位不可逆 `device_fingerprint`，附带非敏感元信息（`hostname`、`os_name`、`arch`、`app_version`）。
- **Python 侧兜底 (`app/core/device.py`)**：在开发期或非 Tauri 环境下读取相同 OS 底层硬件标识并生成一致格式指纹。

### 2.2 密钥生命周期与永久绑定约束（双重防御）
1. **密钥存储**：数据库保存 `key_hash`（SHA-256）与掩码展示 `key_prefix`（如 `DAXI-XXXX-****-YYYY`），后台仅在创建时一次性返回明文密钥列表，后续不可反查明文。
2. **首次激活绑定**：
   - `POST /api/client/license/activate` 在 PostgreSQL 事务内使用 `SELECT ... FOR UPDATE` 锁定 `license_keys` 记录：
     - 状态为 `unused` → 写入 `bound_device_fingerprint`、`bound_device_meta`、`bound_at`、`status='bound'`，签发绑定该 `license_id + device_fingerprint` 的短期会话 JWT（默认 2 小时，可经 `/verify` 强联网刷新）。
     - 状态为 `bound` 且 `bound_device_fingerprint == 请求指纹` → 幂等重新签发会话 JWT 并刷新 `last_seen_at`。
     - 状态为 `bound` 且 `bound_device_fingerprint != 请求指纹` → 拒绝（HTTP 403 `LICENSE_BOUND_OTHER_DEVICE`），记录异常尝试日志。
     - 状态为 `revoked` / `disabled` 或已过 `expires_at` → 拒绝并记录事件。
3. **绝对不可解绑（应用层 + 数据库触发器双重保障）**：
   - 应用层不提供任何「解绑」接口或参数；管理后台仅提供「停用/启用（不改绑定设备）」「吊销（永久作废）」与「签发新密钥」。
   - PostgreSQL 建表同时创建 `BEFORE UPDATE ON license_keys` 触发器 `prevent_license_unbind`：一旦 `OLD.bound_device_fingerprint IS NOT NULL`，任何将其清空（`NEW.bound_device_fingerprint IS NULL`）或改写为其他设备指纹（`NEW.bound_device_fingerprint <> OLD.bound_device_fingerprint`）的 SQL 更新都会被数据库直接拒绝并抛错。
4. **强联网运行期校验**：
   - 桌面端启动时强制调用 `POST /api/client/license/verify` 向中央服务端校验设备与密钥状态，未解锁、断网校验失败、密钥被吊销或到期均立即锁定桌面端采集与查询接口（HTTP 403 `LICENSE_REQUIRED`）。

## 3. PostgreSQL 数据模型

- **RBAC 权限体系**：
  - `admin_users`：管理员账号、`password_hash` (bcrypt)、昵称、状态、超级管理员标志、最近登录时间
  - `admin_roles`：角色名、角色编码（如 `super_admin`、`operator`、`viewer`）、描述、状态
  - `admin_menus`：树形菜单与权限节点（`type`: `catalog` / `menu` / `button`、`parent_id`、`name`、`path`、`component`、`auth_code`、`icon`、`sort_order`、`status`、`meta_json`）
  - `admin_user_roles`、`admin_role_menus`：多对多关联表
  - `admin_audit_logs`：管理员关键操作审计（登录、改角色、改菜单、签发/吊销密钥、删除演出、同步城市）
- **密钥授权表**：
  - `license_keys`：密钥哈希、掩码前缀、备注、状态（`unused` / `bound` / `disabled` / `revoked`）、过期时间、永久绑定设备指纹与设备信息、首次绑定时间、最近心跳时间
  - `license_events`：激活、校验、异机拦截、吊销、停用流水
- **云端共享业务数据表**：
  - `platforms`、`cities`、`categories`：统一平台、城市、分类主数据（沿用既有 `external_id` / `pinyin` / `is_hot` / `enabled` / `sort_order` / `synced_at` 语义）
  - `shows`：按场次拆分的统一演出行（保留 `event_group_id` 索引、跨渠道折叠、防劣化完整度保护、`crawled_at` / `last_confirmed_at` 双时间列、`payload` JSONB）
  - `raw_items`：原始采集快照（`(source, source_id)` 唯一约束，防劣化保护）
  - `crawl_runs`：采集运行记录（附 `license_id` / `device_fingerprint` 溯源）

## 4. 后台前端 (`admin-web/`) 对接约定

基于 `vue-vben-admin` v5 (`web-antd` Ant Design Vue 模板)，开启 `accessMode: 'backend'` 后端动态路由模式：
- 统一响应包体：`{ "code": 0, "data": ..., "error": null, "message": "ok" }`
- 核心认证与菜单接口：
  - `POST /api/admin/auth/login` → `{ accessToken, refreshToken }`
  - `POST /api/admin/auth/refresh` → 刷新令牌
  - `POST /api/admin/auth/logout` → 退出登录
  - `GET /api/admin/auth/codes` → 当前管理员按钮权限码数组（如 `["system:user:create", "license:revoke", ...]`）
  - `GET /api/admin/user/info` → `{ userId, username, realName, roles, homePath, avatar }`
  - `GET /api/admin/menu/all` → Vben v5 标准动态路由树
- 业务模块路由：
  - `/dashboard/overview`：总览大盘（演出数、城市数、活跃密钥、近期采集）
  - `/system/user`：管理员管理
  - `/system/role`：角色与权限管理
  - `/system/menu`：菜单与按钮权限管理
  - `/system/audit`：操作审计日志
  - `/license/list`：桌面端密钥管理（批量生成、一次性导出明文、设备绑定详情、停用/吊销，无解绑操作）
  - `/ticket/shows`：云端演出数据管理（跨渠道查询、筛选、详情、删除预览与清理、CSV/Excel 导出）
  - `/ticket/platforms`：票务平台主数据维护（平台名称、接口地址、启停、排序与每个平台的城市同步按钮）
  - `/ticket/cities`：城市主数据维护（按平台筛选、启停、热门标记和排序）
  - 平台与城市主数据统一由中央后台维护，桌面端从 `/api/client/meta` 或本地兼容的 `/api/meta` 获取平台名称、排序、城市和分类。
