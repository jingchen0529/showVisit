# 打包说明

桌面客户端已采用纯 Rust 原生 GUI 框架 **CPUI**（`desktop/`，CPU 渲染，无需 Node.js / WebView2 / WebKitGTK），通过 `cargo-packager` 生成各平台原生安装包。

## 🚀 自动化打包（推荐）

### 方式一：打 Tag 自动发布
```bash
# 创建版本 tag（例如 v1.0.0）
git tag v1.0.0
git push origin v1.0.0
```

推送 tag 后，`Release` workflow 会自动：
1. 在 Ubuntu 上运行 Python 后端单元测试和 Rust 桌面端单元测试（`verify`）
2. 并行在 3 个 runner 上构建 PyInstaller 后端 + CPUI 原生桌面客户端（见下表）
3. 使用 `minisign` 为 macOS `.app.tar.gz` 与 Windows `.exe` 生成单行 Base64 `.sig` 签名
4. 创建 GitHub Release 并上传安装包与签名
5. 组装并同步更新包与 `latest.json` 到阿里云 OSS 和 GitHub Release

| 产物 | runner | 安装包 |
| --- | --- | --- |
| windows-x86_64 | windows-latest | `.exe`（NSIS） |
| macos-aarch64 | macos-15 | `.dmg` + `.app.tar.gz` |
| linux-x86_64 | ubuntu-22.04 | `.deb` + `.AppImage` |

产物统一命名成 `Daolue-<tag>-<label>.<ext>`。

> macOS 不打 universal 包：PyInstaller 后端是单架构的，universal 壳配单架构后端
> 会在另一架构的机器上崩。所以只出 Apple Silicon 版 dmg。

下载地址：`https://github.com/jingchen0529/ticket-lens/releases`

### 方式二：手动触发打包
GitHub Actions 页面手动运行 `Release`（`workflow_dispatch`）。手动触发只跑构建、
产物留在 workflow artifacts 里，不创建 Release（创建 Release 只在 tag 推送时发生）。

## 💻 本地开发与打包

### 开发模式
需要先在本地启动后端服务（固定端口 `8756`）：
```bash
.venv/bin/python -m app.cli serve --port 8756
```

然后启动 CPUI 桌面端（开发模式下自动复用外部 `127.0.0.1:8756` 后端）：
```bash
cargo run --manifest-path desktop/Cargo.toml
```

运行桌面端单元测试：
```bash
cargo test --manifest-path desktop/Cargo.toml
```

### 本地 Release 构建与打包

安装 `cargo-packager`（仅首次）：
```bash
cargo install cargo-packager --locked
```

先打包本地 Python 后端 + Chromium 到 `packaging/dist/daxi`，再运行：

#### macOS 打包
```bash
cd desktop
cargo build --release
cargo packager --release --formats app,dmg
```
- **输出位置**: `desktop/dist/`
- **产物**: `Daolue.app`、`Daolue_*.dmg`

#### Windows 打包
> ⚠️ 必须在 Windows 系统上执行

```bash
cd desktop
cargo build --release
cargo packager --release --formats nsis
```
- **输出位置**: `desktop/dist/`
- **产物**: `Daolue_*-setup.exe`

#### Linux 打包
> ⚠️ 必须在 Linux 系统上执行（需安装 `libxkbcommon-dev libx11-dev libxcb1-dev libwayland-dev libfontconfig1-dev libdbus-1-dev`）

```bash
cd desktop
cargo build --release
cargo packager --release --formats deb,appimage
```
- **输出位置**: `desktop/dist/`
- **产物**: `.deb`、`.AppImage`

## Git 策略

### 已排除的文件
- ✅ 所有 `desktop/target/`、`desktop/dist/` 编译与打包产物
- ✅ 所有平台安装包（`.dmg`, `.exe`, `.msi`, `.deb`, `.AppImage` 等）
- ✅ Backend 打包产物 `packaging/dist/`
