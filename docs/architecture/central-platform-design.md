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
        AdminWeb["后台管理端 admin-web/\nReact 19 + TypeScript + Ant Design 6"]
        AdminWeb --> Server
        Server --> PG
    end

    LocalAPI -->|"HTTPS + 绑定设备 JWT\n激活/强联网校验/写入演出/读取城市"| Server
```

### 核心职责边界
- **桌面端本地运行态**：本机仅保留 `cookies/`、大麦断点 JSON、前端主题/列偏好以及已激活密钥与服务端地址配置（`license_state.json`）；不再将业务演出数据与城市主数据孤立存在本地 SQLite。
- **中央服务端 (`server/`)**：统一托管 PostgreSQL 中的演出数据（`shows`、`raw_items`、`crawl_runs`）、平台/城市/分类主数据（`platforms`、`cities`、`categories`）、设备永久绑定密钥（`license_keys`、`license_events`）与后台 RBAC（`admin_users`、`admin_roles`、`admin_menus`、`admin_audit_logs`）。
- **运行门禁**：桌面端默认强制授权，未完成设备密钥激活时，除健康检查和授权状态/激活/复检接口外的所有本地 API 均返回 `403 LICENSE_REQUIRED`。激活后才允许查询、采集、设置、导出和本地迁移等功能。
- 当前开发运行态也按强制授权启动。没有有效密钥时桌面端只保留健康检查和授权解锁页，业务数据不会回退到本地免密模式。
- 桌面端中央平台地址在编译时通过 `DAXI_BUNDLED_SERVER_URL` 写入桌面壳，激活页只要求输入授权密钥。正式构建使用 `https://daxi.idaolue.com`，随包后端同时以 `DAXI_SERVER_URL` 强制使用它，避免用户数据目录中的旧配置覆盖平台地址。源码开发未注入时回落 `http://127.0.0.1:8800`。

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
     - 状态为 `unused` → 写入 `bound_device_fingerprint`、`bound_device_meta`、`bound_at`、`status='bound'`，签发绑定该 `license_id + device_fingerprint` 的短期会话 JWT（默认 60 分钟，可经 `/verify` 强联网刷新）。
     - 状态为 `bound` 且 `bound_device_fingerprint == 请求指纹` → 幂等重新签发会话 JWT 并刷新 `last_seen_at`。
     - 状态为 `bound` 且 `bound_device_fingerprint != 请求指纹` → 拒绝（HTTP 403 `LICENSE_BOUND_OTHER_DEVICE`），记录异常尝试日志。
     - 状态为 `revoked` / `disabled` 或已过 `expires_at` → 拒绝并记录事件。
3. **绝对不可解绑（应用层 + 数据库触发器双重保障）**：
   - 应用层不提供任何「解绑」接口或参数；管理后台仅允许超级管理员执行「编辑」「停用/启用（不改绑定设备）」「吊销（永久作废）」与「签发新密钥」，普通账号只能查看本人归属授权。
   - PostgreSQL 建表同时创建 `BEFORE UPDATE ON license_keys` 触发器 `prevent_license_unbind`：一旦 `OLD.bound_device_fingerprint IS NOT NULL`，任何将其清空（`NEW.bound_device_fingerprint IS NULL`）或改写为其他设备指纹（`NEW.bound_device_fingerprint <> OLD.bound_device_fingerprint`）的 SQL 更新都会被数据库直接拒绝并抛错。
4. **强联网运行期校验**：
   - 桌面端启动时强制调用 `POST /api/client/license/verify` 向中央服务端校验设备与密钥状态，未解锁、断网校验失败、密钥被吊销或到期均立即锁定桌面端采集与查询接口（HTTP 403 `LICENSE_REQUIRED`）。

## 3. PostgreSQL 数据模型

- **RBAC 权限体系**：
  - `admin_users`：管理员账号、`password_hash` (bcrypt)、昵称、状态、超级管理员标志、最近登录时间
  - `admin_roles`：角色名、角色编码（如 `super_admin`、`operator`、`viewer`）、描述、状态
  - `admin_menus`：树形菜单与权限节点（`type`: `catalog` / `menu` / `button`、`parent_id`、`name`、`path`、`component`、`auth_code`、`icon`、`sort_order`、`status`、`meta_json`）
  - `admin_user_roles`、`admin_role_menus`：多对多关联表
  - `admin_audit_logs`：管理员关键操作审计（登录、改角色、改菜单、签发/拒绝签发/吊销密钥、删除演出、同步城市）
- **密钥授权表**：
  - `license_keys`：密钥哈希、掩码前缀、备注、状态（`unused` / `bound` / `disabled` / `revoked`）、过期时间、永久绑定设备指纹与设备信息、首次绑定时间、最近心跳时间
  - `license_events`：激活、校验、异机拦截、吊销、停用流水
- **云端共享业务数据表**：
  - `platforms`、`cities`、`categories`：统一平台、城市、分类主数据（沿用既有 `external_id` / `pinyin` / `is_hot` / `enabled` / `sort_order` / `synced_at` 语义）
  - `shows`：按场次拆分的统一演出行（保留 `event_group_id` 索引、跨渠道折叠、防劣化完整度保护、`crawled_at` / `last_confirmed_at` 双时间列、`payload` JSONB）
  - `raw_items`：原始采集快照（`(source, source_id)` 唯一约束，防劣化保护）
  - `crawl_runs`：采集运行记录（附 `license_id` / `device_fingerprint` 溯源）

## 4. 后台前端 (`admin-web/`) 与版本发布对接约定

管理后台统一显示为「采集平台」，浏览器标签、登录页和登录后的侧栏使用同一名称。桌面客户端的安装包名和更新地址保持不变。

基于 **React 19 + TypeScript + Vite + Ant Design 6** 构建轻量专业后台，开启后端驱动动态 RBAC 路由与按钮级权限控制：
- 统一响应包体：`{ "code": 0, "data": ..., "error": null, "message": "ok" }`
- 核心认证与菜单接口：
  - `POST /api/admin/auth/login` → `{ accessToken, refreshToken }`
  - `POST /api/admin/auth/refresh` → 刷新令牌（前端 Axios 拦截器单飞无感续期）
  - `POST /api/admin/auth/logout` → 退出登录
  - `GET /api/admin/auth/codes` → 当前管理员按钮权限码数组（如 `["system:user:create", "release:publish", "license:revoke", ...]`）
  - `GET /api/admin/user/info` → `{ userId, username, realName, roles, homePath, avatar }`
  - `GET /api/admin/menu/all` → 后端动态权限菜单树
- 业务模块路由：
  - `/dashboard/overview`：总览大盘（演出数、城市数、活跃密钥、当前线上版本与终端版本分布）
  - `/ticket/shows`：云端演出数据管理（跨渠道查询、筛选、详情、SQLite 导入、删除预览与清理、CSV/Excel 导出）
  - `/ticket/platforms`：票务平台主数据维护（平台名称、接口地址、启停、排序与每个平台的城市同步按钮）
  - `/ticket/cities`：城市主数据维护（按平台筛选、启停、热门标记和排序）
  - `/release/list`：客户端版本发布管理（本机汇总后通过 `POST /api/ci/releases*` 自动上传或后台手动上传安装包至服务器本地磁盘、编辑更新说明、确认发布、撤回、补传后重新上线、标准 `/api/releases/latest.json` 输出、最低兼容版本强更门禁、终端版本分布监控）
  - `/license/list`：桌面端密钥管理（普通账号只读本人授权，超级管理员可按配额批量生成、一次性导出明文、查看设备绑定、编辑、停用/吊销，无解绑操作）
  - `/system/user`：管理员管理
  - `/system/role`：角色与树形菜单/按钮权限分配
  - `/system/menu`：菜单与按钮权限树管理
  - `/system/audit`：操作审计日志

## 5. 菜单层级与大麦打码配置下发

- 管理端侧栏只展示后端菜单树中的叶子页面，统一平铺为一级菜单。后端仍保留目录、页面和按钮权限树，因此父级面包屑、路由鉴权和按钮权限不受影响。
- `/system/captcha`（菜单显示为“系统配置”，并兼容 `/system/settings`）用于维护大麦打码服务商、账号、密码、API Key、Soft ID、水果滑块类型、自动/人工模式、回退策略和最多尝试次数。服务端把密码和 API Key 加密后写入 `system_settings` 的 `captcha.damai` 记录，管理端查询只返回是否已配置，不回传明文。统一接口为 `/api/admin/system/settings`，按 `captcha` 分组读写。
- 平台与城市主数据统一由中央后台维护。`GET /api/client/meta` 和本地兼容的 `GET /api/meta` 向桌面端下发平台名称、排序、城市和分类。桌面端不再提供城市同步维护页，也不内置可供用户选择的平台或城市清单。平台管理员在 `/ticket/platforms` 的平台表中逐行触发城市同步。
- 已完成设备绑定且会话有效的桌面端通过 `/api/client/config/captcha` 获取解密配置。桌面端在启动、授权激活或校验成功，以及每次开始采集前同步配置到本地用户配置，采集时以中央下发值为准。未配置中央服务或未输入密钥时保持锁定，不允许回退到本地免密模式。
- 桌面端系统设置中的冰拓账号、密码、水果滑块类型和自动/人工模式均为只读展示，保存主题或代理时不会携带或覆盖这些字段。云端模式下本地设置接口拒绝打码字段写入，修改必须回到中央后台完成。
- 中央配置加密密钥使用 `DAXI_SERVER_CONFIG_ENCRYPTION_KEY`。未显式配置时从服务端 JWT 密钥派生，生产环境应固定显式密钥，避免更换 JWT 密钥后无法解密历史配置。

### 仅向管理后台发布桌面包

以 [BUILD.md](../../BUILD.md) 为准。本机 Mac 触发 GitHub Actions 构建 Windows 和 Linux，同时构建 Apple 芯片 Mac 包。所有平台按同一提交和版本汇总，签名和文件清单验证通过后，本机使用专用令牌上传到管理后台草稿。管理员确认发布后客户端才能获取该版本。GitHub Actions 仅暂存构建产物。

发布列表和产物详情共用确认框。发布事务提交成功后，服务端清理其他曾上线且已归档或撤回的版本文件，跳过其他版本仍引用的路径。清理保留数据库记录和下载统计，不影响未发布草稿。清理失败会提示重试，不撤销已成功的发布。恢复历史版本需先补传文件及对应签名。
