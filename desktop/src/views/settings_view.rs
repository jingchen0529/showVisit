//! 系统设置与偏好视图（对应原 SettingsView.vue，保留全部 7 个分组与交互）。

use std::collections::BTreeMap;
use std::time::{Duration, Instant};

use cpui::{Color, IconName, Tone, Ui};
use serde_json::json;

use crate::config::AppearancePref;
use crate::domain::source_catalog::{ALL_SOURCES, format_datetime_full, source_label};
use crate::models::{
    BingtuoBalanceResponse, LicenseStatus, LocalMigrationInfo, MetaSyncResponse,
    MigrationSummary, ProxyTestResponse, PublicSettings,
};
use crate::theme::{
    THEME_PRESETS, accent_soft_bg, accent_soft_border, accent_text, color_to_hex, parse_hex_color,
    readable_on, status_soft_bg, status_soft_border, tile_border, tile_surface,
};
use crate::updater::AvailableUpdate;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SettingsSection {
    All,
    License,
    Bingtuo,
    Captcha,
    Proxy,
    Theme,
    Meta,
    Update,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum UpdateStatus {
    Idle,
    Checking,
    Available,
    Downloading,
    UpToDate,
    Error,
}

#[derive(Debug, Clone)]
pub struct MetaSyncEntryState {
    pub fetched: u64,
    pub added: u64,
    pub updated: u64,
    pub synced_at: String,
    pub error: Option<String>,
}

pub struct SettingsViewState {
    pub active_section: SettingsSection,
    // License & local migration
    pub license_verifying: bool,
    pub local_migrating: bool,
    pub last_migration_summary: Option<MigrationSummary>,
    pub copied_fp_until: Option<Instant>,
    // Bingtuo
    pub bingtuo_user: String,
    pub bingtuo_pass: String,
    pub saved_bingtuo_user: String,
    pub saved_bingtuo_pass: String,
    pub has_password_configured: bool,
    pub fruit_captcha_type: String,
    pub balance: Option<String>,
    pub balance_error: String,
    pub balance_loading: bool,
    // Captcha mode ("auto" | "manual")
    pub captcha_mode: String,
    // Proxy
    pub proxy_enabled: bool,
    pub proxy_server: String,
    pub proxy_username: String,
    pub proxy_password: String,
    pub proxy_has_password: bool,
    pub testing_proxy: bool,
    pub proxy_test_result: Option<ProxyTestResponse>,
    // Theme
    pub custom_hex: String,
    pub picker_color: Color,
    pub appearance: AppearancePref,
    // City meta sync
    pub syncing_platform: String,
    pub sync_results: BTreeMap<String, MetaSyncEntryState>,
    // Saving
    pub is_saving: bool,
    // Updater
    pub update_status: UpdateStatus,
    pub update_progress: u8,
    pub update_error: String,
    pub pending_update: Option<AvailableUpdate>,
}

impl SettingsViewState {
    pub fn new(theme_hex: &str, appearance: AppearancePref) -> Self {
        let color = parse_hex_color(theme_hex).unwrap_or_else(|| Color::hex(0xeb4f9a));
        Self {
            active_section: SettingsSection::All,
            license_verifying: false,
            local_migrating: false,
            last_migration_summary: None,
            copied_fp_until: None,
            bingtuo_user: String::new(),
            bingtuo_pass: String::new(),
            saved_bingtuo_user: String::new(),
            saved_bingtuo_pass: String::new(),
            has_password_configured: false,
            fruit_captcha_type: "1358".to_string(),
            balance: None,
            balance_error: String::new(),
            balance_loading: false,
            captcha_mode: "auto".to_string(),
            proxy_enabled: false,
            proxy_server: String::new(),
            proxy_username: String::new(),
            proxy_password: String::new(),
            proxy_has_password: false,
            testing_proxy: false,
            proxy_test_result: None,
            custom_hex: theme_hex.to_string(),
            picker_color: color,
            appearance,
            syncing_platform: String::new(),
            sync_results: BTreeMap::new(),
            is_saving: false,
            update_status: UpdateStatus::Idle,
            update_progress: 0,
            update_error: String::new(),
            pending_update: None,
        }
    }

    pub fn apply_loaded_settings(&mut self, settings: PublicSettings, password: Option<String>) {
        self.bingtuo_user = settings.bingtuo.username;
        self.saved_bingtuo_user = self.bingtuo_user.clone();
        self.has_password_configured = settings.bingtuo.has_password;
        if self.has_password_configured {
            let pass = password
                .filter(|p| !p.is_empty())
                .unwrap_or_else(|| "••••••••".to_string());
            self.bingtuo_pass = pass.clone();
            self.saved_bingtuo_pass = pass;
        } else {
            self.bingtuo_pass.clear();
            self.saved_bingtuo_pass.clear();
        }
        if settings.fruit_captcha_type > 0 {
            self.fruit_captcha_type = settings.fruit_captcha_type.to_string();
        }
        if !settings.captcha_mode.is_empty() {
            self.captcha_mode = settings.captcha_mode;
        }
        self.proxy_enabled = settings.proxy.enabled;
        self.proxy_server = settings.proxy.server;
        self.proxy_username = settings.proxy.username;
        self.proxy_has_password = settings.proxy.has_password;
        self.proxy_password = if self.proxy_has_password {
            "••••••••".to_string()
        } else {
            String::new()
        };
        if let Some(color) = parse_hex_color(&settings.theme_color) {
            self.custom_hex = settings.theme_color;
            self.picker_color = color;
        }
    }

    pub fn apply_balance_result(&mut self, res: Result<BingtuoBalanceResponse, String>) -> Result<String, String> {
        self.balance_loading = false;
        match res {
            Ok(data) => {
                if !data.configured {
                    self.balance = None;
                    self.balance_error = "请先填写并保存冰拓账号".to_string();
                    Err(self.balance_error.clone())
                } else if !data.error.is_empty() {
                    self.balance = None;
                    self.balance_error = data.error.clone();
                    Err(format!("查询余额异常: {}", data.error))
                } else {
                    let pts = data
                        .points
                        .map(|v| match v {
                            serde_json::Value::String(s) => s,
                            other => other.to_string(),
                        })
                        .unwrap_or_else(|| "0".to_string());
                    self.balance = Some(pts.clone());
                    self.balance_error.clear();
                    Ok(format!("冰拓打码平台剩余可用点数：{pts} 点"))
                }
            }
            Err(err) => {
                self.balance = None;
                self.balance_error = err.clone();
                Err(format!("查询余额失败: {err}"))
            }
        }
    }

    pub fn apply_meta_sync(&mut self, platform: String, res: Result<MetaSyncResponse, String>) {
        self.syncing_platform.clear();
        match res {
            Ok(data) => {
                self.sync_results.insert(
                    platform,
                    MetaSyncEntryState {
                        fetched: data.cities.fetched,
                        added: data.cities.added,
                        updated: data.cities.updated,
                        synced_at: data.synced_at,
                        error: None,
                    },
                );
            }
            Err(err) => {
                self.sync_results.insert(
                    platform,
                    MetaSyncEntryState {
                        fetched: 0,
                        added: 0,
                        updated: 0,
                        synced_at: String::new(),
                        error: Some(err),
                    },
                );
            }
        }
    }

    pub fn has_complete_bingtuo(&self) -> bool {
        !self.bingtuo_user.trim().is_empty()
            && (!self.bingtuo_pass.trim().is_empty() || self.has_password_configured)
    }

    pub fn has_saved_bingtuo(&self) -> bool {
        self.has_complete_bingtuo()
            && self.bingtuo_user == self.saved_bingtuo_user
            && (self.bingtuo_pass == self.saved_bingtuo_pass
                || (self.has_password_configured && self.bingtuo_pass.trim().is_empty()))
    }

    pub fn build_save_payload(&self) -> (serde_json::Value, bool, String) {
        let clearing_pass = self.has_password_configured && self.bingtuo_pass.trim().is_empty();
        let clearing_proxy_pass = self.proxy_has_password && self.proxy_password.trim().is_empty();
        let fruit_type = self
            .fruit_captcha_type
            .trim()
            .parse::<i64>()
            .unwrap_or(1358);
        let payload = json!({
            "bingtuo": {
                "username": self.bingtuo_user,
                "password": self.bingtuo_pass,
                "clear_password": clearing_pass,
            },
            "fruit_captcha_type": fruit_type,
            "theme_color": self.custom_hex,
            "captcha_mode": self.captcha_mode,
            "proxy": {
                "enabled": self.proxy_enabled,
                "server": self.proxy_server.trim(),
                "username": self.proxy_username.trim(),
                "password": self.proxy_password,
                "clear_password": clearing_proxy_pass,
            }
        });
        (payload, clearing_pass, self.bingtuo_pass.clone())
    }
}

pub enum SettingsAction {
    None,
    SaveAll,
    ReverifyLicense,
    RefreshLocalData,
    RunLocalMigration,
    CheckBingtuoBalance,
    TestProxy(serde_json::Value),
    ThemeChanged { hex: String, appearance: AppearancePref },
    SyncMeta(String),
    CheckUpdate { silent: bool },
    InstallUpdate,
    Warn(String),
    CopiedFingerprint,
}

struct SyncPlatformMeta {
    code: &'static str,
    label: &'static str,
    short: &'static str,
    hint: &'static str,
}

fn sync_platforms() -> Vec<SyncPlatformMeta> {
    let mut list = vec![
        SyncPlatformMeta {
            code: "damai",
            label: "大麦网",
            short: "大麦",
            hint: "从大麦官方城市接口拉取热门与全部城市（含热门标记）",
        },
        SyncPlatformMeta {
            code: "maoyan",
            label: "猫眼演出",
            short: "猫眼",
            hint: "从猫眼前端配置接口拉取城市及其 ID 与拼音",
        },
        SyncPlatformMeta {
            code: "showstart",
            label: "秀动 (ShowStart)",
            short: "秀动",
            hint: "拉取秀动当前可采集的城市列表",
        },
        SyncPlatformMeta {
            code: "poly",
            label: "保利票务",
            short: "保利城市",
            hint: "从保利票务拉取当前可选城市",
        },
        SyncPlatformMeta {
            code: "daeyes",
            label: "大眼睛票务",
            short: "大眼睛城市",
            hint: "从大眼睛票务拉取当前可选城市",
        },
    ];
    for &code in ALL_SOURCES {
        if matches!(code, "damai" | "maoyan" | "showstart" | "poly" | "daeyes") {
            continue;
        }
        let label = source_label(code);
        list.push(SyncPlatformMeta {
            code,
            label,
            short: label,
            hint: "从这个剧院的官方售票入口核对可采集城市",
        });
    }
    list
}

impl SettingsViewState {
    pub fn view(
        &mut self,
        ui: &mut Ui<'_>,
        current_version: &str,
        license_status: Option<&LicenseStatus>,
        local_migration: Option<&LocalMigrationInfo>,
    ) -> SettingsAction {
        let mut action = SettingsAction::None;

        ui.column().fill().p(20).gap(16).children(|ui| {
            // Top bar
            ui.row()
                .w_fill()
                .justify_between()
                .items_center()
                .pb(12)
                .children(|ui| {
                    ui.row().gap(12).items_center().children(|ui| {
                        let t = ui.theme();
                        ui.column()
                            .size(40, 40)
                            .rounded_lg()
                            .bg(accent_soft_bg(&t))
                            .border(1, accent_soft_border(&t))
                            .center()
                            .children(|ui| {
                                ui.icon(IconName::Settings)
                                    .size(20)
                                    .text_color(accent_text(&t));
                            });
                        ui.column().gap(2).children(|ui| {
                            ui.heading("系统设置与偏好");
                            ui.text("配置第三方打码平台凭据、验证码过码逻辑、代理出口与专属主题外观")
                                .text_sm()
                                .muted();
                        });
                    });

                    let save_text = if self.is_saving {
                        "正在保存…"
                    } else {
                        "保存所有设置"
                    };
                    if ui
                        .button(save_text)
                        .icon(IconName::Check)
                        .primary()
                        .loading(self.is_saving)
                        .disabled(self.is_saving)
                        .clicked()
                    {
                        action = SettingsAction::SaveAll;
                    }
                });

            ui.separator();

            // Split layout: left sidebar + right scroll content
            ui.row().fill().gap(18).items_stretch().children(|ui| {
                // Left Sidebar
                ui.card()
                    .w(224)
                    .h_fill()
                    .p(12)
                    .gap(8)
                    .justify_between()
                    .children(|ui| {
                        ui.column().w_fill().gap(3).children(|ui| {
                            ui.sidebar_label("设置导航");
                            ui.sidebar_item(&mut self.active_section, SettingsSection::All, "全部配置总览")
                                .icon(IconName::Table);
                            ui.sidebar_item(
                                &mut self.active_section,
                                SettingsSection::License,
                                "云端授权与设备",
                            )
                            .icon(IconName::Lock)
                            .badge(if license_status.is_some_and(|s| s.cloud_enabled) {
                                "云端"
                            } else {
                                "本地"
                            });
                            let bingtuo_badge = self
                                .balance
                                .as_deref()
                                .map(|b| format!("{b}点"))
                                .unwrap_or_default();
                            ui.sidebar_item(
                                &mut self.active_section,
                                SettingsSection::Bingtuo,
                                "冰拓打码服务",
                            )
                            .icon(IconName::Key)
                            .when(!bingtuo_badge.is_empty(), |item| item.badge(bingtuo_badge));
                            ui.sidebar_item(
                                &mut self.active_section,
                                SettingsSection::Captcha,
                                "验证码过码模式",
                            )
                            .icon(IconName::Shield)
                            .badge(if self.captcha_mode == "auto" {
                                "自动"
                            } else {
                                "手动"
                            });
                            ui.sidebar_item(
                                &mut self.active_section,
                                SettingsSection::Proxy,
                                "网络代理出口",
                            )
                            .icon(IconName::Globe)
                            .badge(if self.proxy_enabled && !self.proxy_server.trim().is_empty() {
                                "已启用"
                            } else {
                                "直连"
                            });
                            ui.sidebar_item(
                                &mut self.active_section,
                                SettingsSection::Theme,
                                "主题与视觉外观",
                            )
                            .icon(IconName::Palette);
                            ui.sidebar_item(
                                &mut self.active_section,
                                SettingsSection::Meta,
                                "城市数据同步",
                            )
                            .icon(IconName::Refresh);
                            let has_upd = self.update_status == UpdateStatus::Available;
                            ui.sidebar_item(
                                &mut self.active_section,
                                SettingsSection::Update,
                                "软件版本更新",
                            )
                            .icon(IconName::Download)
                            .when(has_upd, |item| item.badge("新版本"));
                        });

                        let t = ui.theme();
                        ui.column().w_fill().gap(10).children(|ui| {
                            ui.column()
                                .w_fill()
                                .p(10)
                                .gap(4)
                                .rounded_md()
                                .bg(tile_surface(&t))
                                .border(1, tile_border(&t))
                                .children(|ui| {
                                    ui.row().gap(6).items_center().children(|ui| {
                                        ui.icon(IconName::Info)
                                            .size(13)
                                            .text_color(accent_text(&t));
                                        ui.text("配置提示").text_sm().font_semibold();
                                    });
                                    ui.text("修改后点击「保存所有设置」写入后端并立即生效。")
                                        .text_sm()
                                        .muted();
                                });
                            if ui
                                .button(if self.is_saving { "保存中…" } else { "保存系统设置" })
                                .primary()
                                .w_fill()
                                .disabled(self.is_saving)
                                .clicked()
                            {
                                action = SettingsAction::SaveAll;
                            }
                        });
                    });

                // Right scrollable cards
                ui.scroll().fill().pr(6).gap(16).children(|ui| {
                    let show_all = self.active_section == SettingsSection::All;

                    if show_all || self.active_section == SettingsSection::License {
                        self.render_license_card(ui, license_status, local_migration, &mut action);
                    }
                    if show_all || self.active_section == SettingsSection::Bingtuo {
                        self.render_bingtuo_card(ui, &mut action);
                    }
                    if show_all || self.active_section == SettingsSection::Captcha {
                        self.render_captcha_card(ui);
                    }
                    if show_all || self.active_section == SettingsSection::Proxy {
                        self.render_proxy_card(ui, &mut action);
                    }
                    if show_all || self.active_section == SettingsSection::Theme {
                        self.render_theme_card(ui, &mut action);
                    }
                    if show_all || self.active_section == SettingsSection::Meta {
                        self.render_meta_sync_card(ui, &mut action);
                    }
                    if show_all || self.active_section == SettingsSection::Update {
                        self.render_update_card(ui, current_version, &mut action);
                    }
                });
            });
        });

        action
    }

    fn render_license_card(
        &mut self,
        ui: &mut Ui<'_>,
        license_status: Option<&LicenseStatus>,
        local_migration: Option<&LocalMigrationInfo>,
        action: &mut SettingsAction,
    ) {
        let cloud = license_status.is_some_and(|s| s.cloud_enabled);
        let required = license_status.is_some_and(|s| s.required);
        let unlocked = license_status.is_some_and(|s| s.unlocked);
        let has_key_mask = license_status.is_some_and(|s| !s.key_mask.is_empty());
        let key_value = license_status
            .filter(|s| !s.key_mask.is_empty())
            .map(|s| s.key_mask.as_str())
            .unwrap_or(if required { "未绑定" } else { "本地免密模式" });
        let server_url = license_status
            .filter(|s| !s.server_url.is_empty())
            .map(|s| s.server_url.as_str());
        let fp = license_status
            .and_then(|s| s.device.as_ref())
            .map(|d| d.device_fingerprint.as_str())
            .filter(|s| !s.is_empty())
            .unwrap_or("-");

        let header_badge = if cloud && unlocked {
            Some(("云端已授权", Tone::Success))
        } else if required && !unlocked {
            Some(("待联网解锁", Tone::Warning))
        } else {
            Some(("本地模式", Tone::Accent))
        };

        let copied_now = self
            .copied_fp_until
            .is_some_and(|until| Instant::now() < until);
        if !copied_now {
            self.copied_fp_until = None;
        }

        ui.card().w_fill().p(20).gap(16).children(|ui| {
            let mut clicked_reverify = false;
            section_header(
                ui,
                IconName::Lock,
                "云端授权与设备永久绑定",
                "一机一密永久绑定本机硬件指纹，不支持自行解绑或迁移至其他设备",
                header_badge,
                |ui| {
                    if required
                        && ui
                            .button(if self.license_verifying {
                                "校验中…"
                            } else {
                                "立即在线复检"
                            })
                            .outline()
                            .small()
                            .disabled(self.license_verifying)
                            .clicked()
                    {
                        clicked_reverify = true;
                    }
                },
            );
            if clicked_reverify {
                self.license_verifying = true;
                *action = SettingsAction::ReverifyLicense;
            }

            ui.separator();

            let mut clicked_copy_fp = false;
            ui.grid_cols(2).w_fill().gap(12).children(|ui| {
                info_tile(
                    ui,
                    "存储模式",
                    if cloud { "云端集中库" } else { "本地模式" },
                    Some(if cloud {
                        "PostgreSQL 云端集中存储"
                    } else {
                        "未配置中央服务，数据保存在本机"
                    }),
                    false,
                    Some(if cloud {
                        ("云端", Tone::Success)
                    } else {
                        ("本地", Tone::Accent)
                    }),
                );

                info_tile(
                    ui,
                    "授权密钥",
                    key_value,
                    Some(if has_key_mask {
                        "已与本机硬件指纹永久绑定"
                    } else if required {
                        "请联系系统管理员签发授权密钥"
                    } else {
                        "当前无需联网授权即可使用"
                    }),
                    has_key_mask,
                    Some(if has_key_mask {
                        ("已绑定", Tone::Success)
                    } else if required {
                        ("未绑定", Tone::Warning)
                    } else {
                        ("免密", Tone::Neutral)
                    }),
                );

                if let Some(url) = server_url {
                    info_tile(
                        ui,
                        "中央服务器",
                        url,
                        Some("当前已配置的中央授权与数据地址"),
                        true,
                        Some(("已配置", Tone::Success)),
                    );
                } else {
                    info_tile(
                        ui,
                        "中央服务器",
                        "未配置",
                        Some("可在启动环境变量 DAXI_SERVER_URL 指定"),
                        false,
                        Some(("未配置", Tone::Neutral)),
                    );
                }

                clicked_copy_fp = fingerprint_tile(ui, fp, copied_now);
            });

            if clicked_copy_fp && fp != "-" {
                ui.copy_text(fp);
                self.copied_fp_until = Some(Instant::now() + Duration::from_secs(2));
                ui.request_repaint_after(Duration::from_secs(2));
                *action = SettingsAction::CopiedFingerprint;
            }

            if required {
                ui.text("密钥绑定后永久锁定本机；如需更换电脑，请联系系统管理员吊销旧密钥并签发新密钥。")
                    .text_sm()
                    .muted();
            }

            if cloud {
                ui.separator();
                ui.row()
                    .w_fill()
                    .justify_between()
                    .items_center()
                    .gap(12)
                    .children(|ui| {
                        ui.column().gap(4).w_fill().children(|ui| {
                            ui.row().gap(8).items_center().children(|ui| {
                                ui.text("本机历史数据迁移上云").font_semibold();
                                if local_migration.is_some_and(|m| m.already_migrated) {
                                    ui.badge("已上传").success();
                                } else if local_migration.is_some_and(|m| m.has_data) {
                                    ui.badge("待上传").warning();
                                }
                            });
                            ui.text("将本机旧版 daxi.sqlite3 中的演出、原始详情与采集记录分批上传至云端，保留原始采集时间并按防劣化规则去重合并。")
                                .text_sm()
                                .muted();
                        });

                        ui.row().gap(8).children(|ui| {
                            if ui
                                .button("重新检测")
                                .outline()
                                .small()
                                .disabled(self.local_migrating)
                                .clicked()
                            {
                                *action = SettingsAction::RefreshLocalData;
                            }
                            let can_migrate = !self.local_migrating
                                && local_migration.is_some_and(|m| m.has_data)
                                && unlocked;
                            let label = if self.local_migrating {
                                "正在分批上传…"
                            } else if local_migration.is_some_and(|m| m.already_migrated) {
                                "再次核对补传"
                            } else {
                                "一键上传历史数据"
                            };
                            if ui
                                .button(label)
                                .primary()
                                .small()
                                .disabled(!can_migrate)
                                .clicked()
                            {
                                self.local_migrating = true;
                                *action = SettingsAction::RunLocalMigration;
                            }
                        });
                    });

                ui.grid_cols(3).w_fill().gap(10).children(|ui| {
                    metric_tile(
                        ui,
                        "本地演出场次",
                        &local_migration.map(|m| m.shows).unwrap_or(0).to_string(),
                    );
                    metric_tile(
                        ui,
                        "本地原始详情",
                        &local_migration
                            .map(|m| m.raw_items)
                            .unwrap_or(0)
                            .to_string(),
                    );
                    metric_tile(
                        ui,
                        "本地采集记录",
                        &local_migration
                            .map(|m| m.crawl_runs)
                            .unwrap_or(0)
                            .to_string(),
                    );
                });

                if let Some(s) = self
                    .last_migration_summary
                    .as_ref()
                    .or_else(|| local_migration.and_then(|m| m.last_summary.as_ref()))
                {
                    ui.alert(format!(
                        "最近上传结果：新增演出 {}，更新 {}，未变跳过 {}，防劣化保留 {}；原始详情写入 {}；采集记录新增 {}。",
                        s.shows_inserted,
                        s.shows_updated,
                        s.shows_unchanged,
                        s.shows_protected,
                        s.raw_written,
                        s.runs_inserted
                    ))
                    .success();
                }
            }
        });
    }

    fn render_bingtuo_card(&mut self, ui: &mut Ui<'_>, action: &mut SettingsAction) {
        ui.card().w_fill().p(20).gap(16).children(|ui| {
            let mut trigger_balance = false;
            section_header(
                ui,
                IconName::Key,
                "冰拓 (Bingtuo) 平台打码凭据",
                "配置大麦网演出数据采集自动滑动验证码的解算账号与密钥",
                None,
                |ui| {
                    if ui
                        .button("查询余额")
                        .icon(IconName::Refresh)
                        .outline()
                        .small()
                        .disabled(self.balance_loading)
                        .clicked()
                    {
                        trigger_balance = true;
                    }
                },
            );

            ui.separator();

            let mut cred_changed = false;
            ui.field("冰拓账号").children(|ui| {
                cred_changed |= ui
                    .text_input(&mut self.bingtuo_user)
                    .placeholder("请输入冰拓平台账号")
                    .w_fill()
                    .changed();
            });

            let pass_label = if self.has_password_configured {
                "冰拓密码（已保存）"
            } else {
                "冰拓密码"
            };
            ui.field(pass_label).children(|ui| {
                cred_changed |= ui
                    .text_input(&mut self.bingtuo_pass)
                    .password()
                    .revealable()
                    .placeholder(if self.has_password_configured {
                        "已保存密码（如需修改请输入新密码，清空后保存可删除）"
                    } else {
                        "请输入冰拓平台密码"
                    })
                    .w_fill()
                    .changed();
            });
            if cred_changed {
                self.balance = None;
                self.balance_error.clear();
            }

            ui.field("水果滑块类型 ID（默认 1358）").children(|ui| {
                ui.text_input(&mut self.fruit_captcha_type)
                    .placeholder("1358")
                    .mono()
                    .w_fill();
            });

            // Balance widget
            let t = ui.theme();
            let balance_tone = if self.balance.is_some() {
                t.success
            } else {
                t.warning
            };
            let balance_bg = tile_surface(&t);
            let balance_ink = readable_on(balance_tone, balance_bg, t.foreground);
            ui.row()
                .w_fill()
                .px(14)
                .py(12)
                .rounded_md()
                .bg(balance_bg)
                .border(1, tile_border(&t))
                .justify_between()
                .items_center()
                .gap(12)
                .children(|ui| {
                    ui.row().gap(12).items_center().w_fill().children(|ui| {
                        ui.column()
                            .size(34, 34)
                            .rounded_md()
                            .bg(status_soft_bg(&t, balance_tone))
                            .border(1, status_soft_border(&t, balance_tone))
                            .center()
                            .children(|ui| {
                                ui.icon(IconName::CreditCard)
                                    .size(16)
                                    .text_color(balance_ink);
                            });
                        ui.column().gap(2).w_fill().children(|ui| {
                            ui.text("冰拓打码平台剩余可用点数").text_sm().muted();
                            if self.balance_loading {
                                ui.text("正在联网查询余额…").text_sm().muted();
                            } else if let Some(pts) = &self.balance {
                                ui.row().gap(5).items_baseline().children(|ui| {
                                    ui.text(pts)
                                        .text_size(16)
                                        .font_bold()
                                        .mono()
                                        .tabular_nums(true)
                                        .text_color(balance_ink);
                                    ui.text("点数").text_sm().muted();
                                });
                            } else {
                                let hint = if self.balance_error.is_empty() {
                                    "尚未查询"
                                } else {
                                    &self.balance_error
                                };
                                ui.text(hint)
                                    .text_sm()
                                    .font_medium()
                                    .text_color(balance_ink);
                            }
                        });
                    });
                    if ui
                        .button("刷新点数")
                        .outline()
                        .small()
                        .disabled(self.balance_loading)
                        .clicked()
                    {
                        trigger_balance = true;
                    }
                });

            if trigger_balance {
                if !self.has_complete_bingtuo() {
                    self.balance = None;
                    self.balance_error = "请先填写并保存冰拓账号和密码".to_string();
                    *action = SettingsAction::Warn(self.balance_error.clone());
                } else if !self.has_saved_bingtuo() {
                    self.balance = None;
                    self.balance_error = "账号或密码尚未保存，请先保存设置".to_string();
                    *action = SettingsAction::Warn(self.balance_error.clone());
                } else {
                    self.balance_loading = true;
                    self.balance_error.clear();
                    *action = SettingsAction::CheckBingtuoBalance;
                }
            }
        });
    }

    fn render_captcha_card(&mut self, ui: &mut Ui<'_>) {
        ui.card().w_fill().p(20).gap(16).children(|ui| {
            section_header(
                ui,
                IconName::Shield,
                "验证码处理模式",
                "选择在采集大麦演出遇到拼图滑块时的解算策略",
                None,
                |_| {},
            );
            ui.separator();

            let is_auto = self.captcha_mode != "manual";
            if captcha_option_card(
                ui,
                IconName::Sparkle,
                "自动打码识别（推荐）",
                "系统优先调用冰拓打码平台或本地算法解码，识别失败时自动弹窗人工兜底滑块",
                is_auto,
            ) {
                self.captcha_mode = "auto".to_string();
            }

            if captcha_option_card(
                ui,
                IconName::Edit,
                "纯人工拖动过码",
                "不消耗打码平台点数，每次遇到拼图滑块直接弹出窗口，由人工手动滑动完成过码",
                !is_auto,
            ) {
                self.captcha_mode = "manual".to_string();
            }
        });
    }

    fn render_proxy_card(&mut self, ui: &mut Ui<'_>, action: &mut SettingsAction) {
        ui.card().w_fill().p(20).gap(16).children(|ui| {
            let proxy_label = if self.proxy_enabled {
                "已启用代理"
            } else {
                "当前直连"
            };
            section_header(
                ui,
                IconName::Globe,
                "网络代理出口",
                "启用后，浏览器采集与大麦移动端详情将统一走该代理出口；支持 HTTP / HTTPS / SOCKS5",
                Some(if self.proxy_enabled {
                    ("已启用", Tone::Success)
                } else {
                    ("直连", Tone::Neutral)
                }),
                |ui| {
                    ui.switch(&mut self.proxy_enabled, proxy_label);
                },
            );

            ui.separator();

            ui.field("代理服务器地址（支持 http:// · https:// · socks5://）")
                .children(|ui| {
                    ui.text_input(&mut self.proxy_server)
                        .placeholder("例如：http://127.0.0.1:7890 或 socks5://127.0.0.1:1080")
                        .mono()
                        .w_fill();
                });

            ui.grid_cols(2).w_fill().gap(12).children(|ui| {
                ui.field("代理用户名（可选）").children(|ui| {
                    ui.text_input(&mut self.proxy_username)
                        .placeholder("无需认证请留空")
                        .w_fill();
                });
                let p_label = if self.proxy_has_password {
                    "代理密码（已保存，可选）"
                } else {
                    "代理密码（可选）"
                };
                ui.field(p_label).children(|ui| {
                    ui.text_input(&mut self.proxy_password)
                        .password()
                        .revealable()
                        .placeholder(if self.proxy_has_password {
                            "已保存密码（清空后保存可删除）"
                        } else {
                            "无需认证请留空"
                        })
                        .w_fill();
                });
            });

            // Connectivity test bar
            let t = ui.theme();
            let bar_bg = tile_surface(&t);
            ui.row()
                .w_fill()
                .px(14)
                .py(12)
                .rounded_md()
                .bg(bar_bg)
                .border(1, tile_border(&t))
                .justify_between()
                .items_center()
                .gap(12)
                .children(|ui| {
                    ui.column().w_fill().gap(2).children(|ui| {
                        ui.text("代理出口连通性检测（目标：大麦网）").text_sm().muted();
                        if self.testing_proxy {
                            ui.text("正在通过代理探测连通性，请稍候…").text_sm();
                        } else if let Some(res) = &self.proxy_test_result {
                            let raw_color = if res.ok { t.success } else { t.danger };
                            let color = readable_on(raw_color, bar_bg, t.foreground);
                            ui.text(&res.message)
                                .text_sm()
                                .font_semibold()
                                .text_color(color);
                        } else {
                            ui.text("填好地址后可先点右侧测试，确认通畅再点击「保存所有设置」。")
                                .text_sm()
                                .muted();
                        }
                    });
                    if ui
                        .button(if self.testing_proxy { "测试中…" } else { "测试连通性" })
                        .icon(IconName::Refresh)
                        .outline()
                        .small()
                        .disabled(self.testing_proxy)
                        .clicked()
                    {
                        if self.proxy_server.trim().is_empty() {
                            let msg = "请先填写代理服务器地址（如 http://127.0.0.1:7890 或 socks5://127.0.0.1:1080）".to_string();
                            self.proxy_test_result = Some(ProxyTestResponse {
                                ok: false,
                                latency_ms: None,
                                status_code: None,
                                message: msg.clone(),
                            });
                            *action = SettingsAction::Warn(msg);
                        } else {
                            self.testing_proxy = true;
                            self.proxy_test_result = None;
                            let clear_pass =
                                self.proxy_has_password && self.proxy_password.trim().is_empty();
                            *action = SettingsAction::TestProxy(json!({
                                "enabled": true,
                                "server": self.proxy_server.trim(),
                                "username": self.proxy_username.trim(),
                                "password": self.proxy_password,
                                "clear_password": clear_pass,
                            }));
                        }
                    }
                });
        });
    }

    fn render_theme_card(&mut self, ui: &mut Ui<'_>, action: &mut SettingsAction) {
        ui.card().w_fill().p(20).gap(16).children(|ui| {
            section_header(
                ui,
                IconName::Palette,
                "全局系统主题外观",
                "选择浅色/深色外观、预设配色调色盘或自定义专属 Hex 色值",
                None,
                |_| {},
            );
            ui.separator();

            // Appearance selector
            ui.row().gap(12).items_center().children(|ui| {
                ui.text("外观模式").text_sm().font_semibold();
                let mut app_mode = self.appearance;
                let changed = ui.segmented(&mut app_mode).small().children(|seg| {
                    seg.item(AppearancePref::System, "跟随系统");
                    seg.item(AppearancePref::Light, "浅色").icon(IconName::Sun);
                    seg.item(AppearancePref::Dark, "深色").icon(IconName::Moon);
                });
                if changed {
                    self.appearance = app_mode;
                    *action = SettingsAction::ThemeChanged {
                        hex: self.custom_hex.clone(),
                        appearance: self.appearance,
                    };
                }
            });

            // Presets with real color swatches
            ui.column().w_fill().gap(8).children(|ui| {
                ui.text("预设官方配色").text_sm().muted();
                let t = ui.theme();
                let soft_bg = accent_soft_bg(&t);
                let idle_bg = tile_surface(&t);
                let idle_border = tile_border(&t);
                let ink_accent = accent_text(&t);
                ui.grid_cols(3).w_fill().gap(10).children(|ui| {
                    for preset in THEME_PRESETS {
                        let active = self.custom_hex.eq_ignore_ascii_case(preset.hex);
                        let swatch = parse_hex_color(preset.hex).unwrap_or(t.accent);
                        let (_, resp) = ui
                            .row()
                            .w_fill()
                            .px(12)
                            .py(9)
                            .gap(8)
                            .rounded_md()
                            .items_center()
                            .justify_between()
                            .bg(if active { soft_bg } else { idle_bg })
                            .border(
                                if active { 2 } else { 1 },
                                if active { t.accent } else { idle_border },
                            )
                            .when(!active, |c| c.hover(|s| s.border(1, t.border_strong)))
                            .children_with_response(|ui| {
                                ui.row().gap(8).items_center().children(|ui| {
                                    ui.column()
                                        .size(14, 14)
                                        .rounded_full()
                                        .bg(swatch)
                                        .border(1, Color::hex(0x000000).alpha(0.12))
                                        .children(|_| {});
                                    ui.text(preset.name)
                                        .text_sm()
                                        .when(active, |txt| txt.font_semibold());
                                });
                                if active {
                                    ui.icon(IconName::Check).size(13).text_color(ink_accent);
                                }
                            });
                        if resp.clicked() {
                            self.custom_hex = preset.hex.to_string();
                            self.picker_color = swatch;
                            *action = SettingsAction::ThemeChanged {
                                hex: self.custom_hex.clone(),
                                appearance: self.appearance,
                            };
                        }
                    }
                });
            });

            // Custom ColorPicker + Hex input
            ui.row().gap(12).items_center().children(|ui| {
                ui.text("自定义 Hex 色值").text_sm().font_semibold();
                let preset_colors: Vec<Color> = THEME_PRESETS
                    .iter()
                    .filter_map(|p| parse_hex_color(p.hex))
                    .collect();
                if ui
                    .color_picker(&mut self.picker_color)
                    .presets(&preset_colors)
                    .changed()
                {
                    self.custom_hex = color_to_hex(self.picker_color);
                    *action = SettingsAction::ThemeChanged {
                        hex: self.custom_hex.clone(),
                        appearance: self.appearance,
                    };
                }
                let resp = ui
                    .text_input(&mut self.custom_hex)
                    .mono()
                    .w(116)
                    .placeholder("#eb4f9a")
                    .response();
                if (resp.submitted() || resp.lost_focus())
                    && let Some(c) = parse_hex_color(&self.custom_hex)
                {
                    self.picker_color = c;
                    *action = SettingsAction::ThemeChanged {
                        hex: self.custom_hex.clone(),
                        appearance: self.appearance,
                    };
                }
            });
        });
    }

    fn render_meta_sync_card(&mut self, ui: &mut Ui<'_>, action: &mut SettingsAction) {
        ui.card().w_fill().p(20).gap(16).children(|ui| {
            section_header(
                ui,
                IconName::Refresh,
                "城市数据同步",
                "从各平台的官方售票入口核对可选城市。采集页显示最新成功同步的范围，已设定的启用状态会保留。",
                None,
                |_| {},
            );
            ui.separator();

            let t = ui.theme();
            let row_bg = tile_surface(&t);
            let row_border = tile_border(&t);
            let accent_ink = readable_on(t.accent, row_bg, t.foreground);
            let danger_ink = readable_on(t.danger, row_bg, t.foreground);

            ui.column().w_fill().gap(8).children(|ui| {
                for plat in sync_platforms() {
                    ui.key(plat.code, |ui| {
                        ui.column()
                            .w_fill()
                            .px(14)
                            .py(11)
                            .gap(6)
                            .rounded_md()
                            .bg(row_bg)
                            .border(1, row_border)
                            .children(|ui| {
                                ui.row()
                                    .w_fill()
                                    .justify_between()
                                    .items_center()
                                    .gap(10)
                                    .children(|ui| {
                                        ui.column().w_fill().gap(2).children(|ui| {
                                            ui.text(plat.label).font_semibold();
                                            ui.text(plat.hint).text_sm().muted();
                                        });
                                        let is_this = self.syncing_platform == plat.code;
                                        let label = if is_this {
                                            "同步中…".to_string()
                                        } else {
                                            format!("同步{}", plat.short)
                                        };
                                        let btn = ui
                                            .button(label)
                                            .icon(IconName::Refresh)
                                            .small()
                                            .loading(is_this)
                                            .disabled(!self.syncing_platform.is_empty());
                                        let clicked = if is_this {
                                            btn.primary().clicked()
                                        } else {
                                            btn.outline().clicked()
                                        };
                                        if clicked {
                                            self.syncing_platform = plat.code.to_string();
                                            *action =
                                                SettingsAction::SyncMeta(plat.code.to_string());
                                        }
                                    });

                                if let Some(res) = self.sync_results.get(plat.code) {
                                    if let Some(err) = &res.error {
                                        ui.text(format!("同步失败：{err}"))
                                            .text_sm()
                                            .text_color(danger_ink);
                                    } else {
                                        ui.text(format!(
                                            "同步成功 · 城市 {} 项（新增 {} / 更新 {}）· {}",
                                            res.fetched,
                                            res.added,
                                            res.updated,
                                            format_datetime_full(Some(&res.synced_at))
                                        ))
                                        .text_sm()
                                        .text_color(accent_ink);
                                    }
                                }
                            });
                    });
                }
            });
        });
    }

    fn render_update_card(
        &mut self,
        ui: &mut Ui<'_>,
        current_version: &str,
        action: &mut SettingsAction,
    ) {
        ui.card().w_fill().p(20).gap(16).children(|ui| {
            let mut clicked_install = false;
            let mut clicked_check = false;
            let ver_badge = format!("v{current_version}");
            section_header(
                ui,
                IconName::Download,
                "桌面客户端版本更新",
                "检测并在线校验签名后升级 CPUI 桌面客户端版本",
                Some((ver_badge.as_str(), Tone::Neutral)),
                |ui| {
                    if self.update_status == UpdateStatus::Available {
                        if ui
                            .button("立即升级版本")
                            .icon(IconName::Download)
                            .primary()
                            .small()
                            .clicked()
                        {
                            clicked_install = true;
                        }
                    } else {
                        let busy = matches!(
                            self.update_status,
                            UpdateStatus::Checking | UpdateStatus::Downloading
                        );
                        if ui
                            .button(if self.update_status == UpdateStatus::Checking {
                                "正在联网检查…"
                            } else {
                                "检查软件更新"
                            })
                            .icon(IconName::Refresh)
                            .outline()
                            .small()
                            .disabled(busy)
                            .clicked()
                        {
                            clicked_check = true;
                        }
                    }
                },
            );

            if clicked_install {
                self.update_status = UpdateStatus::Downloading;
                self.update_progress = 0;
                *action = SettingsAction::InstallUpdate;
            } else if clicked_check {
                self.update_status = UpdateStatus::Checking;
                self.update_error.clear();
                *action = SettingsAction::CheckUpdate { silent: false };
            }

            ui.separator();

            let t = ui.theme();
            let box_bg = tile_surface(&t);
            let success_ink = readable_on(t.success, box_bg, t.foreground);
            let danger_ink = readable_on(t.danger, box_bg, t.foreground);
            ui.column()
                .w_fill()
                .px(14)
                .py(12)
                .gap(8)
                .rounded_md()
                .bg(box_bg)
                .border(1, tile_border(&t))
                .children(|ui| match self.update_status {
                    UpdateStatus::Available => {
                        if let Some(upd) = &self.pending_update {
                            ui.text(format!("发现可用的新版本：v{}", upd.version))
                                .font_semibold()
                                .text_color(success_ink);
                            if !upd.notes.is_empty() {
                                ui.text(&upd.notes).text_sm().muted().mono().w_fill();
                            }
                        }
                    }
                    UpdateStatus::Downloading => {
                        ui.row().w_fill().justify_between().children(|ui| {
                            ui.text("正在下载并校验更新包…").font_semibold();
                            ui.text(format!("{}%", self.update_progress))
                                .mono()
                                .tabular_nums(true);
                        });
                        ui.progress(Some(f64::from(self.update_progress) / 100.0))
                            .w_fill();
                    }
                    UpdateStatus::UpToDate => {
                        ui.text("目前已是最新版本，无需升级。").text_sm().muted();
                    }
                    UpdateStatus::Error => {
                        ui.text(format!("更新异常：{}", self.update_error))
                            .text_sm()
                            .text_color(danger_ink);
                    }
                    UpdateStatus::Checking => {
                        ui.row().gap(8).items_center().children(|ui| {
                            ui.spinner().size(14);
                            ui.text("正在从更新源检查最新版本…").text_sm().muted();
                        });
                    }
                    UpdateStatus::Idle => {
                        ui.text("点击右上角「检查软件更新」按钮检测是否有新版本发布。")
                            .text_sm()
                            .muted();
                    }
                });
        });
    }
}

fn section_header(
    ui: &mut Ui<'_>,
    icon: IconName,
    title: &str,
    subtitle: &str,
    badge: Option<(&str, Tone)>,
    trailing: impl FnOnce(&mut Ui<'_>),
) {
    let t = ui.theme();
    ui.row()
        .w_fill()
        .justify_between()
        .items_center()
        .gap(12)
        .children(|ui| {
            ui.row().w_fill().gap(12).items_center().children(|ui| {
                ui.column()
                    .size(34, 34)
                    .rounded_md()
                    .bg(accent_soft_bg(&t))
                    .border(1, accent_soft_border(&t))
                    .center()
                    .children(|ui| {
                        ui.icon(icon).size(16).text_color(accent_text(&t));
                    });
                ui.column().w_fill().gap(2).children(|ui| {
                    ui.row().gap(8).items_center().children(|ui| {
                        ui.text(title).text_size(15).font_bold();
                        if let Some((badge_text, tone)) = badge {
                            ui.badge(badge_text).tone(tone);
                        }
                    });
                    ui.text(subtitle).text_sm().muted().w_fill();
                });
            });
            trailing(ui);
        });
}

fn captcha_option_card(
    ui: &mut Ui<'_>,
    icon: IconName,
    title: &str,
    description: &str,
    selected: bool,
) -> bool {
    let t = ui.theme();
    let card_bg = if selected {
        accent_soft_bg(&t)
    } else {
        tile_surface(&t)
    };
    let card_border = if selected { t.accent } else { tile_border(&t) };
    let icon_bg = if selected { t.accent } else { t.muted };
    let icon_fg = if selected {
        t.accent_foreground
    } else {
        t.muted_foreground
    };

    let (_, resp) = ui
        .row()
        .w_fill()
        .p(14)
        .gap(12)
        .rounded_md()
        .items_start()
        .bg(card_bg)
        .border(if selected { 2 } else { 1 }, card_border)
        .when(!selected, |c| c.hover(|s| s.border(1, t.border_strong)))
        .children_with_response(|ui| {
            ui.column()
                .size(34, 34)
                .rounded_md()
                .bg(icon_bg)
                .center()
                .children(|ui| {
                    ui.icon(icon).size(16).text_color(icon_fg);
                });
            ui.column().w_fill().gap(4).children(|ui| {
                ui.row().w_fill().justify_between().items_center().children(|ui| {
                    ui.text(title).font_semibold();
                    if selected {
                        ui.badge("生效中").primary();
                    }
                });
                ui.text(description).text_sm().muted().w_fill();
            });
        });
    resp.clicked()
}

pub(crate) fn format_short_fingerprint(fp: &str) -> String {
    let trimmed = fp.trim();
    if trimmed.is_empty() || trimmed == "-" {
        return "-".to_string();
    }
    if trimmed.len() <= 28 {
        return trimmed.to_string();
    }
    format!("{}…{}", &trimmed[..12], &trimmed[trimmed.len() - 12..])
}

fn info_tile(
    ui: &mut Ui<'_>,
    label: &str,
    value: &str,
    hint: Option<&str>,
    mono: bool,
    badge: Option<(&str, Tone)>,
) {
    let t = ui.theme();
    ui.column()
        .w_fill()
        .px(14)
        .py(12)
        .gap(6)
        .rounded_md()
        .bg(tile_surface(&t))
        .border(1, tile_border(&t))
        .children(|ui| {
            ui.row()
                .w_fill()
                .justify_between()
                .items_center()
                .gap(8)
                .children(|ui| {
                    ui.text(label).text_sm().muted().truncate();
                    if let Some((badge_text, tone)) = badge {
                        ui.badge(badge_text).tone(tone);
                    }
                });

            let mut val = ui
                .text(value)
                .font_medium()
                .truncate()
                .w_fill()
                .selectable();
            if mono {
                val = val.mono().text_size(12.5);
            }
            if value.chars().count() > 24 {
                val.tooltip(value);
            } else {
                drop(val);
            }

            if let Some(sub) = hint {
                ui.text(sub)
                    .text_sm()
                    .muted()
                    .truncate()
                    .w_fill()
                    .tooltip(sub);
            }
        });
}

fn fingerprint_tile(ui: &mut Ui<'_>, fp: &str, copied: bool) -> bool {
    let t = ui.theme();
    let has_fp = !fp.trim().is_empty() && fp.trim() != "-";
    let display = format_short_fingerprint(fp);
    let mut clicked_copy = false;

    ui.column()
        .w_fill()
        .px(14)
        .py(12)
        .gap(6)
        .rounded_md()
        .bg(tile_surface(&t))
        .border(1, tile_border(&t))
        .children(|ui| {
            ui.row()
                .w_fill()
                .justify_between()
                .items_center()
                .gap(8)
                .children(|ui| {
                    ui.text("本机硬件指纹").text_sm().muted().truncate();
                    if has_fp {
                        let chip_bg = if copied {
                            status_soft_bg(&t, t.success)
                        } else {
                            accent_soft_bg(&t)
                        };
                        let chip_border = if copied {
                            status_soft_border(&t, t.success)
                        } else {
                            accent_soft_border(&t)
                        };
                        let chip_fg = if copied {
                            readable_on(t.success, chip_bg, t.foreground)
                        } else {
                            readable_on(t.accent, chip_bg, t.foreground)
                        };
                        let (_, resp) = ui
                            .row()
                            .px(8)
                            .py(2)
                            .gap(4)
                            .rounded_full()
                            .items_center()
                            .bg(chip_bg)
                            .border(1, chip_border)
                            .hover(|s| s.border(1, t.accent))
                            .children_with_response(|ui| {
                                ui.icon(if copied {
                                    IconName::Check
                                } else {
                                    IconName::Copy
                                })
                                .size(11)
                                .text_color(chip_fg);
                                ui.text(if copied { "已复制" } else { "复制" })
                                    .text_sm()
                                    .font_medium()
                                    .text_color(chip_fg);
                            });
                        if resp.clicked() {
                            clicked_copy = true;
                        }
                    }
                });

            let val = ui
                .text(&display)
                .mono()
                .text_size(12.5)
                .font_medium()
                .truncate()
                .w_fill()
                .selectable();
            if has_fp {
                val.tooltip(format!("完整硬件指纹：{fp}"));
            } else {
                drop(val);
            }

            ui.text(if has_fp {
                "64 位本机设备唯一标识（悬停可查看完整值）"
            } else {
                "暂未读取到硬件指纹"
            })
            .text_sm()
            .muted()
            .truncate()
            .w_fill();
        });

    clicked_copy
}

fn metric_tile(ui: &mut Ui<'_>, label: &str, value: &str) {
    let t = ui.theme();
    ui.column()
        .w_fill()
        .px(14)
        .py(12)
        .gap(4)
        .rounded_md()
        .bg(tile_surface(&t))
        .border(1, tile_border(&t))
        .children(|ui| {
            ui.text(label).text_sm().muted().truncate();
            ui.text(value)
                .text_size(16)
                .font_bold()
                .mono()
                .tabular_nums(true)
                .truncate()
                .w_fill()
                .selectable();
        });
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::device::DeviceIdentity;
    use crate::events::MainTab;
    use crate::theme::build_themes;
    use crate::views::crawl_view::CrawlViewState;
    use cpui::{App, Context, Offscreen};

    #[test]
    fn short_fingerprint_truncates_64_char_hex_cleanly() {
        let full = "59f2709f022d0623cacf0dfa90c08b4002a7b1a5f84fc2146dc7b12c8e0f1234";
        let short = format_short_fingerprint(full);
        assert!(short.starts_with("59f2709f022d"));
        assert!(short.ends_with("dc7b12c8e0f1234") || short.ends_with("b12c8e0f1234"));
        assert_eq!(short.chars().count(), 25);
        assert_eq!(format_short_fingerprint(""), "-");
        assert_eq!(format_short_fingerprint("-"), "-");
        assert_eq!(format_short_fingerprint("short-id"), "short-id");
    }

    fn write_bmp(path: &std::path::Path, width: u32, height: u32, pixels: &[u32]) {
        let row_bytes = width * 4;
        let pixel_bytes = row_bytes * height;
        let file_size = 54 + pixel_bytes;
        let mut buf = Vec::with_capacity(file_size as usize);
        buf.extend_from_slice(b"BM");
        buf.extend_from_slice(&file_size.to_le_bytes());
        buf.extend_from_slice(&0u32.to_le_bytes());
        buf.extend_from_slice(&54u32.to_le_bytes());
        buf.extend_from_slice(&40u32.to_le_bytes());
        buf.extend_from_slice(&(width as i32).to_le_bytes());
        buf.extend_from_slice(&(-(height as i32)).to_le_bytes());
        buf.extend_from_slice(&1u16.to_le_bytes());
        buf.extend_from_slice(&32u16.to_le_bytes());
        buf.extend_from_slice(&0u32.to_le_bytes());
        buf.extend_from_slice(&pixel_bytes.to_le_bytes());
        buf.extend_from_slice(&2835u32.to_le_bytes());
        buf.extend_from_slice(&2835u32.to_le_bytes());
        buf.extend_from_slice(&0u32.to_le_bytes());
        buf.extend_from_slice(&0u32.to_le_bytes());
        for &px in pixels {
            let b = (px & 0xff) as u8;
            let g = ((px >> 8) & 0xff) as u8;
            let r = ((px >> 16) & 0xff) as u8;
            let a = ((px >> 24) & 0xff) as u8;
            buf.extend_from_slice(&[b, g, r, a]);
        }
        std::fs::write(path, buf).expect("write bmp snapshot");
    }

    struct SettingsPreviewApp {
        tab: MainTab,
        settings: SettingsViewState,
        crawl: CrawlViewState,
        license: LicenseStatus,
        migration: Option<LocalMigrationInfo>,
    }

    impl App for SettingsPreviewApp {
        fn ui(&mut self, ui: &mut Ui<'_>) {
            let t = ui.theme();
            let mut next_tab = self.tab;
            ui.column().fill().bg(t.background).children(|ui| {
                ui.column().w_fill().bg(t.surface).children(|ui| {
                    ui.row()
                        .w_fill()
                        .h(56)
                        .px(20)
                        .justify_between()
                        .items_center()
                        .gap(16)
                        .children(|ui| {
                            ui.row().w_fill().gap(10).items_center().children(|ui| {
                                ui.column()
                                    .size(30, 30)
                                    .rounded_md()
                                    .bg(t.accent)
                                    .center()
                                    .children(|ui| {
                                        ui.icon(IconName::Sparkle)
                                            .size(16)
                                            .text_color(t.accent_foreground);
                                    });
                                ui.text("演出数据采集")
                                    .text_size(15)
                                    .font_bold()
                                    .text_color(t.foreground);
                                ui.row()
                                    .px(7)
                                    .py(2)
                                    .rounded_full()
                                    .bg(t.muted)
                                    .border(1, t.border)
                                    .children(|ui| {
                                        ui.text("v0.1.0").mono().text_sm().muted();
                                    });
                            });
                            ui.segmented(&mut next_tab).children(|seg| {
                                seg.item(MainTab::Crawl, "数据采集").icon(IconName::Cloud);
                                seg.item(MainTab::Shows, "数据查询").icon(IconName::Table);
                                seg.item(MainTab::Settings, "系统设置")
                                    .icon(IconName::Settings);
                            });
                            ui.row()
                                .w_fill()
                                .justify_end()
                                .gap(8)
                                .items_center()
                                .children(|ui| {
                                if self.license.cloud_enabled && self.license.unlocked {
                                    ui.badge("云端已授权")
                                        .icon(IconName::ShieldCheck)
                                        .success();
                                }
                            });
                        });
                    ui.separator();
                });

                ui.column().fill().children(|ui| match self.tab {
                    MainTab::Settings => {
                        let _ = self.settings.view(
                            ui,
                            "0.1.0",
                            Some(&self.license),
                            self.migration.as_ref(),
                        );
                    }
                    MainTab::Crawl => {
                        let _ = self.crawl.view(ui);
                    }
                    MainTab::Shows => {}
                });
            });
            self.tab = next_tab;
        }
    }

    #[test]
    fn offscreen_settings_and_crawl_render_cleanly() {
        let local_license = LicenseStatus {
            required: false,
            unlocked: true,
            cloud_enabled: false,
            server_url: String::new(),
            has_saved_key: false,
            key_mask: String::new(),
            last_error: String::new(),
            device: Some(DeviceIdentity {
                device_fingerprint:
                    "59f2709f022d0623cacf0dfa90c08b4002a7b1a5f84fc2146dc7b12c8e0f1234".to_string(),
                device_name: "MacBook-Pro".to_string(),
                device_os: "macOS".to_string(),
                device_arch: "aarch64".to_string(),
                hardware_source: "ioreg".to_string(),
            }),
        };

        let cloud_license = LicenseStatus {
            required: true,
            unlocked: true,
            cloud_enabled: true,
            server_url: "https://api.ticket-lens.example.com/v1/central-license/gateway-prod"
                .to_string(),
            has_saved_key: true,
            key_mask: "DAXI-9F2A-****-****-7B12".to_string(),
            last_error: String::new(),
            device: local_license.device.clone(),
        };

        let cloud_migration = LocalMigrationInfo {
            shows: 4286,
            raw_items: 9120,
            crawl_runs: 64,
            has_data: true,
            already_migrated: false,
            last_summary: None,
        };

        let out_dir = std::env::var("DAXI_RENDER_SNAPSHOT_DIR")
            .ok()
            .filter(|s| !s.is_empty());

        let cases = [
            ("settings_light_1200_pink", MainTab::Settings, SettingsSection::All, "#eb4f9a", false, 1200.0, 820.0, false),
            ("settings_light_900_pink", MainTab::Settings, SettingsSection::License, "#eb4f9a", false, 900.0, 620.0, false),
            ("settings_cloud_900_pink", MainTab::Settings, SettingsSection::License, "#eb4f9a", false, 900.0, 720.0, true),
            ("settings_dark_1200_pink", MainTab::Settings, SettingsSection::All, "#eb4f9a", true, 1200.0, 820.0, false),
            ("settings_theme_light_blue", MainTab::Settings, SettingsSection::Theme, "#3b82f6", false, 1200.0, 720.0, false),
            ("crawl_light_1200_tall", MainTab::Crawl, SettingsSection::All, "#eb4f9a", false, 1200.0, 1320.0, false),
        ];

        for (name, tab, section, hex, dark, w, h, is_cloud) in cases {
            let (light_t, dark_t) = build_themes(hex);
            let theme = if dark { dark_t } else { light_t };
            let mut settings = SettingsViewState::new(
                hex,
                if dark {
                    AppearancePref::Dark
                } else {
                    AppearancePref::Light
                },
            );
            settings.active_section = section;
            settings.balance = Some("1280".to_string());

            let mut app = SettingsPreviewApp {
                tab,
                settings,
                crawl: CrawlViewState::default(),
                license: if is_cloud {
                    cloud_license.clone()
                } else {
                    local_license.clone()
                },
                migration: is_cloud.then(|| cloud_migration.clone()),
            };
            let mut target = Offscreen::new(w, h, 2.0).expect("offscreen target");
            let mut ctx = Context::new(theme);
            ctx.frame(&mut target, &mut app);
            ctx.frame(&mut target, &mut app);
            let snap = target.snapshot();
            assert_eq!(snap.width, (w * 2.0) as u32);
            assert_eq!(snap.height, (h * 2.0) as u32);
            if let Some(dir) = &out_dir {
                let p = std::path::PathBuf::from(dir);
                let _ = std::fs::create_dir_all(&p);
                write_bmp(&p.join(format!("{name}.bmp")), snap.width, snap.height, &snap.pixels);
            }
        }
    }
}
