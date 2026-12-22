//! 发布元数据与桌面端本地偏好持久化。

use std::collections::BTreeMap;
use std::path::PathBuf;

use serde::{Deserialize, Serialize};

const RELEASE_CONFIG_JSON: &str = include_str!("../release.json");

#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ReleaseConfig {
    pub product_name: String,
    pub version: String,
    pub identifier: String,
    pub updater: UpdaterConfig,
}

#[derive(Debug, Clone, Deserialize)]
pub struct UpdaterConfig {
    pub pubkey: String,
    pub endpoints: Vec<String>,
}

impl ReleaseConfig {
    pub fn load() -> Self {
        serde_json::from_str(RELEASE_CONFIG_JSON).expect("embedded release.json must be valid")
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize, Default)]
#[serde(rename_all = "lowercase")]
pub enum AppearancePref {
    #[default]
    System,
    Light,
    Dark,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DesktopPrefs {
    #[serde(default = "default_theme_color")]
    pub theme_color: String,
    #[serde(default)]
    pub appearance: AppearancePref,
    #[serde(default)]
    pub visible_columns: BTreeMap<String, bool>,
}

fn default_theme_color() -> String {
    "#eb4f9a".to_string()
}

impl Default for DesktopPrefs {
    fn default() -> Self {
        Self {
            theme_color: default_theme_color(),
            appearance: AppearancePref::System,
            visible_columns: BTreeMap::new(),
        }
    }
}

pub fn user_data_dir() -> PathBuf {
    if let Ok(env_dir) = std::env::var("DAXI_DATA_DIR") {
        let trimmed = env_dir.trim();
        if !trimmed.is_empty() {
            return PathBuf::from(trimmed);
        }
    }
    #[cfg(target_os = "macos")]
    {
        if let Ok(home) = std::env::var("HOME") {
            return PathBuf::from(home)
                .join("Library")
                .join("Application Support")
                .join("daxi");
        }
    }
    #[cfg(target_os = "windows")]
    {
        if let Ok(base) = std::env::var("LOCALAPPDATA").or_else(|_| std::env::var("APPDATA")) {
            return PathBuf::from(base).join("daxi");
        }
    }
    #[cfg(not(any(target_os = "macos", target_os = "windows")))]
    {
        if let Ok(base) = std::env::var("XDG_DATA_HOME") {
            if !base.trim().is_empty() {
                return PathBuf::from(base).join("daxi");
            }
        }
        if let Ok(home) = std::env::var("HOME") {
            return PathBuf::from(home).join(".local").join("share").join("daxi");
        }
    }
    PathBuf::from("data")
}

fn prefs_path() -> PathBuf {
    user_data_dir().join("cpui_prefs.json")
}

impl DesktopPrefs {
    pub fn load() -> Self {
        let path = prefs_path();
        std::fs::read_to_string(&path)
            .ok()
            .and_then(|raw| serde_json::from_str::<DesktopPrefs>(&raw).ok())
            .unwrap_or_default()
    }

    pub fn save(&self) {
        let path = prefs_path();
        if let Some(parent) = path.parent() {
            let _ = std::fs::create_dir_all(parent);
        }
        if let Ok(json) = serde_json::to_string_pretty(self) {
            let _ = std::fs::write(path, json);
        }
    }
}
