#!/bin/bash
# 在 release_desktop.py 导出的独立源码目录中运行。
set -euo pipefail
tag=$1
sha=$2
assets=$3
python=$4
browsers=$5
base="Daolue-${tag}-macos-aarch64"
export PYTHONPATH="$PWD" DAXI_DATA_DIR="$PWD/build-data"
export PLAYWRIGHT_BROWSERS_PATH="$browsers" PLAYWRIGHT_SKIP_BROWSER_GC=1

"$python" scripts/stamp_release.py --version "${tag#v}" --build-id "$sha" \
  --updater-url "$DAXI_BUNDLED_SERVER_URL/api/releases/latest.json"
"$python" -m playwright install chromium
(cd packaging && "$python" -m PyInstaller daxi.spec --noconfirm)
backend=packaging/dist/daxi
mkdir -p "$backend/ms-playwright"
# 仅带入当前 Playwright 版本需要的三个目录。
"$python" -m playwright install --dry-run chromium > browser-paths.txt
sed -n 's/^ *Install location: *//p' browser-paths.txt | while IFS= read -r dir; do
  ditto --noextattr "$dir" "$backend/ms-playwright/$(basename "$dir")"
done
test -d "$backend"/ms-playwright/chromium-*
test -d "$backend"/ms-playwright/chromium_headless_shell-*
test -d "$backend"/ms-playwright/ffmpeg-*

(cd desktop && cargo build --release --target aarch64-apple-darwin &&
  cargo packager --release --target aarch64-apple-darwin --formats app)
mkdir image
mv desktop/dist/Daolue.app image/
app=image/Daolue.app
# cargo-packager 会展开 Chromium framework 的符号链接，重新放入保留链接的原始资源。
mv "$app/Contents/Resources/backend" expanded-backend
ditto --noextattr "$backend" "$app/Contents/Resources/backend"
xattr -cr "$app"
codesign --force --sign - --timestamp=none "$app"
codesign --verify --strict "$app"
ln -s /Applications image/Applications
hdiutil create -volname Daolue -srcfolder image -format UDZO "$assets/$base.dmg"
hdiutil verify "$assets/$base.dmg"
COPYFILE_DISABLE=1 tar -czf "$assets/$base.app.tar.gz" -C image Daolue.app
