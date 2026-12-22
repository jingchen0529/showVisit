// Release 构建在 Windows 上不弹控制台黑窗。
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod api;
mod app;
mod backend;
mod config;
mod device;
mod domain;
mod events;
mod image_cache;
mod models;
mod open_url;
mod theme;
mod updater;
mod views;

use cpui::{Bitmap, Locale, Options};
use cpui_desktop::{Acquired, SingleInstance};

use crate::app::DaolueApp;
use crate::backend::BackendManager;
use crate::config::{DesktopPrefs, ReleaseConfig};
use crate::theme::{build_themes, to_cpui_appearance};

const WINDOW_ICON_PNG: &[u8] = include_bytes!("../assets/icons/128x128.png");

fn main() -> Result<(), cpui::Error> {
    let release_config = ReleaseConfig::load();

    // 必须排在后端启动前：第二个实例直接唤醒已有窗口并退出，绝不回收正在运行的后端。
    let single_instance = match SingleInstance::acquire(&release_config.identifier) {
        Ok(Acquired::Held(instance)) => instance,
        Ok(Acquired::Forwarded) => return Ok(()),
        Err(err) => {
            eprintln!("[cpui] single instance lock failed: {err}");
            return Ok(());
        }
    };

    let prefs = DesktopPrefs::load();
    let (light, dark) = build_themes(&prefs.theme_color);

    let mut options = Options::new(&release_config.product_name)
        .app_id(&release_config.identifier)
        .size(1200, 800)
        .min_size(900, 600)
        .centered()
        .locale(Locale::zh_cn())
        .appearance(to_cpui_appearance(prefs.appearance))
        .themes(light, dark);

    if let Ok(icon) = Bitmap::from_png(WINDOW_ICON_PNG) {
        options = options.icon(icon);
    }

    let backend = BackendManager::new();
    let backend_cleanup = backend.clone();
    let app = DaolueApp::new(release_config, prefs, single_instance, backend);

    let result = cpui::run(options, app);
    if let Err(err) = backend_cleanup.stop() {
        eprintln!("[cpui] final backend stop error: {err}");
    }
    result
}
