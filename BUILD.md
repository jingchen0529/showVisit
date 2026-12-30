# 打包说明

桌面客户端已采用纯 Rust 原生 GUI 框架 **CPUI**（`desktop/`，CPU 渲染，无需 Node.js / WebView2 / WebKitGTK），通过 `cargo-packager` 生成各平台原生安装包。

## 发布到 daxi 管理后台

在 Apple 芯片 Mac 的仓库根目录运行，替换为要提交审核的新版本号。

```bash
.venv/bin/python -m scripts.release_desktop v1.0.38
```

1. 入口要求本地 `main` 已提交并与 `origin/main` 一致。未跟踪的文件不会进入包。保持终端和网络可用。
2. Mac 通过 `gh` 触发一次 `Release` 手动工作流。GitHub Actions 测试后原生构建 Windows x64 EXE 和 Linux x64 DEB、AppImage。GitHub 仅暂存一天的 Actions 产物，不创建 GitHub Release。推送标签不会触发此流程。
3. 本机从相同提交独立导出源码，使用 PyInstaller、Rust、cargo-packager、ditto 和 hdiutil 生成 Apple 芯片 Mac 的 DMG 和 APP 更新包。使用本地临时签名，未做 Apple Developer ID 签名和公证。
4. 入口核对运行编号、工作流、版本、提交、五个产物及 Windows 和 Mac 更新签名，保存在 `desktop/dist/<版本>/<运行编号>-*/assets/`。五个文件统一从本机上传，核对后台返回的文件大小、SHA-256 和签名。
5. 在[后台版本发布页](https://daxi.idaolue.com/release/list)确认草稿的五个文件、两个更新平台及说明。点击「发布上线」并确认后，再检查 [latest.json](https://daxi.idaolue.com/api/releases/latest.json)。上传草稿或取消确认不会切换线上版本，也不会清理原包。

### 确认发布后的文件清理

- 新版成功上线后，服务器会永久删除其他曾上线版本的安装包和更新包，包括已归档和已撤回的版本。保留版本记录、文件信息、下载统计和其他草稿。页面的文件数和占用空间只统计仍在服务器上的文件。
- 自动上传的草稿须集齐三端五个包和 Windows、macOS 两份更新签名。缺包或发布事务失败时旧包保留。若发布成功但清理失败，先核实在线版本，再从对应历史版本行重试清理。
- 如需回滚，请提前保留本机 `desktop/dist/` 下的原包与签名。在历史版本的「产物」中用原文件名补传，恢复更新签名，检查清单后点击「重新上线」。这次切换同样会清理被替换的版本。仅恢复数据库无法恢复已删除的文件。

### 验收与重试

- 只构建和验签，在命令后加 `--verify-only`，不读上传令牌、不创建草稿。
- 只在 GitHub 页面运行工作流会得到两端产物。若网络或上传中断，或已在 GitHub 重跑失败任务，可用同一版本、同一提交追加 `--run-id 运行编号`，重新打包 Mac 并取回该次云端产物。产物过期则重新运行完整命令。
- 上传按文件执行。若中途失败，后台可能已有部分文件，完成核对前不要发布。重试只用同一提交的同一草稿。更换源码或已上线后请用新版本号。

### 首次准备

- 本机需已登录可操作此仓库的 GitHub CLI、Apple 开发工具、Rust、项目 Python 虚拟环境（含 PyInstaller 和 Playwright）、cargo-packager 0.11.8、minisign。脚本优先使用 `~/.local/share/daxi-release/bin`，其余工具来自 PATH。
- Windows 签名沿用仓库密钥 `TAURI_SIGNING_PRIVATE_KEY`。本机使用 `~/.tauri/daolue_signing.key`，若有密码使用 `TAURI_SIGNING_PRIVATE_KEY_PASSWORD`。两个签名均须通过 `desktop/release.json` 中的公钥验证。
- 上传令牌保存在本机 `~/.config/daxi/ci-upload-token`（权限 600），内容须与服务端 `DAXI_SERVER_CI_UPLOAD_TOKEN` 一致。只使用后台 CI 上传权限，不将令牌放入 GitHub 或仓库。正式服务为 `https://daxi.idaolue.com`。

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
