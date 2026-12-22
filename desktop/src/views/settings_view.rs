//! 系统设置与偏好视图（对应原 SettingsView.vue，保留全部 7 个分组与交互）。

use std::collections::BTreeMap;

use cpui::{Color, IconName, Ui};
use serde_json::json;

use crate::config::AppearancePref;
use crate::domain::source_catalog::{ALL_SOURCES, format_datetime_full, source_label};
use crate::models::{
    BingtuoBalanceResponse, LicenseStatus, LocalMigrationInfo, MetaSyncResponse,
    MigrationSummary, ProxyTestResponse, PublicSettings,
};
use crate::theme::{THEME_PRESETS, color_to_hex, parse_hex_color};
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
                        let accent = ui.theme().accent;
                        let accent_fg = ui.theme().accent_foreground;
                        ui.column()
                            .size(40, 40)
                            .rounded_lg()
                            .bg(accent)
                            .center()
                            .children(|ui| {
                                ui.icon(IconName::Settings).size(20).text_color(accent_fg);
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
                    .w(230)
                    .h_fill()
                    .p(12)
                    .gap(6)
                    .justify_between()
                    .children(|ui| {
                        ui.column().w_fill().gap(4).children(|ui| {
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

                        ui.column().w_fill().gap(8).children(|ui| {
                            ui.column()
                                .w_fill()
                                .p(10)
                                .gap(4)
                                .rounded_md()
                                .bg_muted()
                                .children(|ui| {
                                    ui.text("配置提示").text_sm().font_semibold();
                                    ui.text("所有设置修改后需点击「保存所有设置」写入后端并立即生效。")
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
        ui.card().w_fill().p(18).gap(14).children(|ui| {
            ui.row()
                .w_fill()
                .justify_between()
                .items_center()
                .children(|ui| {
                    ui.column().gap(2).children(|ui| {
                        ui.row().gap(8).items_center().children(|ui| {
                            ui.icon(IconName::Lock).size(16);
                            ui.heading("云端授权与设备永久绑定");
                        });
                        ui.text("一机一密永久绑定本机硬件指纹，不支持自行解绑或迁移至其他设备")
                            .text_sm()
                            .muted();
                    });
                    if license_status.is_some_and(|s| s.required)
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
                        self.license_verifying = true;
                        *action = SettingsAction::ReverifyLicense;
                    }
                });

            ui.separator();

            let cloud = license_status.is_some_and(|s| s.cloud_enabled);
            let required = license_status.is_some_and(|s| s.required);
            let key_mask = license_status
                .filter(|s| !s.key_mask.is_empty())
                .map(|s| s.key_mask.as_str())
                .unwrap_or(if required { "未绑定" } else { "本地免密模式" });
            let server_url = license_status
                .filter(|s| !s.server_url.is_empty())
                .map(|s| s.server_url.as_str())
                .unwrap_or("未配置（可在启动环境变量 DAXI_SERVER_URL 指定）");
            let fp = license_status
                .and_then(|s| s.device.as_ref())
                .map(|d| d.device_fingerprint.as_str())
                .filter(|s| !s.is_empty())
                .unwrap_or("-");

            ui.grid_cols(2).w_fill().gap(10).children(|ui| {
                info_tile(
                    ui,
                    "存储模式",
                    if cloud {
                        "云端集中库（PostgreSQL）"
                    } else {
                        "本地模式（未配置中央服务）"
                    },
                    false,
                );
                info_tile(ui, "授权密钥", key_mask, true);
                info_tile(ui, "中央服务器", server_url, true);
                info_tile(ui, "本机硬件指纹", fp, true);
            });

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
                                && license_status.is_some_and(|s| s.unlocked);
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
                    info_tile(
                        ui,
                        "本地演出场次",
                        &local_migration.map(|m| m.shows).unwrap_or(0).to_string(),
                        true,
                    );
                    info_tile(
                        ui,
                        "本地原始详情",
                        &local_migration.map(|m| m.raw_items).unwrap_or(0).to_string(),
                        true,
                    );
                    info_tile(
                        ui,
                        "本地采集记录",
                        &local_migration.map(|m| m.crawl_runs).unwrap_or(0).to_string(),
                        true,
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
        ui.card().w_fill().p(18).gap(14).children(|ui| {
            ui.row()
                .w_fill()
                .justify_between()
                .items_center()
                .children(|ui| {
                    ui.column().gap(2).children(|ui| {
                        ui.row().gap(8).items_center().children(|ui| {
                            ui.icon(IconName::Key).size(16);
                            ui.heading("冰拓 (Bingtuo) 平台打码凭据");
                        });
                        ui.text("配置大麦网演出数据采集自动滑动验证码的解算账号与密钥")
                            .text_sm()
                            .muted();
                    });
                    if ui
                        .button("查询余额")
                        .icon(IconName::Refresh)
                        .outline()
                        .small()
                        .disabled(self.balance_loading)
                        .clicked()
                    {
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
            ui.row()
                .w_fill()
                .p(12)
                .rounded_md()
                .bg_muted()
                .bordered()
                .justify_between()
                .items_center()
                .children(|ui| {
                    ui.column().gap(2).children(|ui| {
                        ui.text("冰拓打码平台剩余可用点数").text_sm().muted();
                        if self.balance_loading {
                            ui.text("正在联网查询余额…").text_sm().muted();
                        } else if let Some(pts) = &self.balance {
                            let success = ui.theme().success;
                            ui.row().gap(4).items_baseline().children(|ui| {
                                ui.heading(pts).mono().text_color(success);
                                ui.text("点数").text_sm().muted();
                            });
                        } else {
                            let hint = if self.balance_error.is_empty() {
                                "尚未查询"
                            } else {
                                &self.balance_error
                            };
                            let warn = ui.theme().warning;
                            ui.text(hint).text_sm().text_color(warn);
                        }
                    });
                    if ui
                        .button("刷新点数")
                        .outline()
                        .small()
                        .disabled(self.balance_loading)
                        .clicked()
                    {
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
        });
    }

    fn render_captcha_card(&mut self, ui: &mut Ui<'_>) {
        ui.card().w_fill().p(18).gap(14).children(|ui| {
            ui.column().gap(2).children(|ui| {
                ui.row().gap(8).items_center().children(|ui| {
                    ui.icon(IconName::Shield).size(16);
                    ui.heading("验证码处理模式 (Captcha Mode)");
                });
                ui.text("选择在采集大麦演出遇到拼图滑块时的解算策略")
                    .text_sm()
                    .muted();
            });
            ui.separator();

            let is_auto = self.captcha_mode != "manual";
            let t = ui.theme();

            let (_, auto_resp) = ui
                .row()
                .w_fill()
                .p(14)
                .gap(12)
                .rounded_md()
                .bordered()
                .when(is_auto, |c| c.border(2, t.accent).bg_muted())
                .children_with_response(|ui| {
                    ui.column().w_fill().gap(4).children(|ui| {
                        ui.row().w_fill().justify_between().items_center().children(|ui| {
                            ui.text("自动打码识别（推荐）").font_semibold();
                            if is_auto {
                                ui.badge("生效中").primary();
                            }
                        });
                        ui.text("系统优先调用冰拓打码平台或本地算法解码，识别失败时自动弹窗人工兜底滑块")
                            .text_sm()
                            .muted();
                    });
                });
            if auto_resp.clicked() {
                self.captcha_mode = "auto".to_string();
            }

            let (_, manual_resp) = ui
                .row()
                .w_fill()
                .p(14)
                .gap(12)
                .rounded_md()
                .bordered()
                .when(!is_auto, |c| c.border(2, t.accent).bg_muted())
                .children_with_response(|ui| {
                    ui.column().w_fill().gap(4).children(|ui| {
                        ui.row().w_fill().justify_between().items_center().children(|ui| {
                            ui.text("纯人工拖动过码").font_semibold();
                            if !is_auto {
                                ui.badge("生效中").primary();
                            }
                        });
                        ui.text("不消耗打码平台点数，每次遇到拼图滑块直接弹出窗口，由人工手动滑动完成过码")
                            .text_sm()
                            .muted();
                    });
                });
            if manual_resp.clicked() {
                self.captcha_mode = "manual".to_string();
            }
        });
    }

    fn render_proxy_card(&mut self, ui: &mut Ui<'_>, action: &mut SettingsAction) {
        ui.card().w_fill().p(18).gap(14).children(|ui| {
            ui.row()
                .w_fill()
                .justify_between()
                .items_center()
                .children(|ui| {
                    ui.column().gap(2).w_fill().children(|ui| {
                        ui.row().gap(8).items_center().children(|ui| {
                            ui.icon(IconName::Globe).size(16);
                            ui.heading("网络代理出口 (HTTP / SOCKS5)");
                        });
                        ui.text("启用后，浏览器采集与大麦移动端详情将统一走该代理出口；办公网公共出口受限时可切换至自有合规网络线路。")
                            .text_sm()
                            .muted();
                    });
                    let proxy_label = if self.proxy_enabled {
                        "已启用代理"
                    } else {
                        "当前直连"
                    };
                    ui.switch(&mut self.proxy_enabled, proxy_label);
                });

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
            ui.row()
                .w_fill()
                .p(12)
                .rounded_md()
                .bg_muted()
                .bordered()
                .justify_between()
                .items_center()
                .gap(12)
                .children(|ui| {
                    ui.column().w_fill().gap(2).children(|ui| {
                        ui.text("代理出口连通性检测（目标：大麦网）").text_sm().muted();
                        if self.testing_proxy {
                            ui.text("正在通过代理探测连通性，请稍候…").text_sm();
                        } else if let Some(res) = &self.proxy_test_result {
                            let color = if res.ok {
                                ui.theme().success
                            } else {
                                ui.theme().danger
                            };
                            ui.text(&res.message).text_sm().font_semibold().text_color(color);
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
        ui.card().w_fill().p(18).gap(14).children(|ui| {
            ui.column().gap(2).children(|ui| {
                ui.row().gap(8).items_center().children(|ui| {
                    ui.icon(IconName::Palette).size(16);
                    ui.heading("全局系统主题外观 (Theme System)");
                });
                ui.text("选择浅色/深色外观、预设配色调色盘或自定义专属 Hex 色值")
                    .text_sm()
                    .muted();
            });
            ui.separator();

            // Appearance selector
            ui.row().gap(12).items_center().children(|ui| {
                ui.text("外观模式：").text_sm().font_semibold();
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

            // Presets
            ui.text("预设官方配色：").text_sm().muted();
            ui.flow().w_fill().gap(8).children(|ui| {
                for preset in THEME_PRESETS {
                    let active = self.custom_hex.eq_ignore_ascii_case(preset.hex);
                    let btn = ui.button(preset.name).small();
                    let clicked = if active {
                        btn.primary().icon(IconName::Check).clicked()
                    } else {
                        btn.outline().clicked()
                    };
                    if clicked {
                        self.custom_hex = preset.hex.to_string();
                        if let Some(c) = parse_hex_color(preset.hex) {
                            self.picker_color = c;
                        }
                        *action = SettingsAction::ThemeChanged {
                            hex: self.custom_hex.clone(),
                            appearance: self.appearance,
                        };
                    }
                }
            });

            // Custom ColorPicker + Hex input
            ui.row().gap(12).items_center().children(|ui| {
                ui.text("自定义 Hex 色值：").text_sm().font_semibold();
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
                    .w(110)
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
        ui.card().w_fill().p(18).gap(14).children(|ui| {
            ui.column().gap(2).children(|ui| {
                ui.row().gap(8).items_center().children(|ui| {
                    ui.icon(IconName::Refresh).size(16);
                    ui.heading("城市数据同步 (City Sync)");
                });
                ui.text("从各平台的官方售票入口核对可选城市。采集页显示最新成功同步的范围，已设定的启用状态会保留。")
                    .text_sm()
                    .muted();
            });
            ui.separator();

            for plat in sync_platforms() {
                ui.key(plat.code, |ui| {
                    ui.column()
                        .w_fill()
                        .p(12)
                        .gap(6)
                        .rounded_md()
                        .bordered()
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
                                    if ui
                                        .button(label)
                                        .primary()
                                        .small()
                                        .disabled(!self.syncing_platform.is_empty())
                                        .clicked()
                                    {
                                        self.syncing_platform = plat.code.to_string();
                                        *action = SettingsAction::SyncMeta(plat.code.to_string());
                                    }
                                });

                            if let Some(res) = self.sync_results.get(plat.code) {
                                if let Some(err) = &res.error {
                                    let danger = ui.theme().danger;
                                    ui.text(format!("同步失败：{err}"))
                                        .text_sm()
                                        .text_color(danger);
                                } else {
                                    let accent = ui.theme().accent;
                                    ui.text(format!(
                                        "同步成功 · 城市 {} 项（新增 {} / 更新 {}）· {}",
                                        res.fetched,
                                        res.added,
                                        res.updated,
                                        format_datetime_full(Some(&res.synced_at))
                                    ))
                                    .text_sm()
                                    .text_color(accent);
                                }
                            }
                        });
                });
            }
        });
    }

    fn render_update_card(
        &mut self,
        ui: &mut Ui<'_>,
        current_version: &str,
        action: &mut SettingsAction,
    ) {
        ui.card().w_fill().p(18).gap(14).children(|ui| {
            ui.row()
                .w_fill()
                .justify_between()
                .items_center()
                .children(|ui| {
                    ui.column().gap(2).children(|ui| {
                        ui.row().gap(8).items_center().children(|ui| {
                            ui.icon(IconName::Download).size(16);
                            ui.heading("桌面客户端版本更新");
                            ui.badge(format!("v{current_version}"));
                        });
                        ui.text("检测并在线校验签名后升级 CPUI 桌面客户端版本")
                            .text_sm()
                            .muted();
                    });

                    if self.update_status == UpdateStatus::Available {
                        if ui
                            .button("立即升级版本")
                            .icon(IconName::Download)
                            .primary()
                            .small()
                            .clicked()
                        {
                            self.update_status = UpdateStatus::Downloading;
                            self.update_progress = 0;
                            *action = SettingsAction::InstallUpdate;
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
                            self.update_status = UpdateStatus::Checking;
                            self.update_error.clear();
                            *action = SettingsAction::CheckUpdate { silent: false };
                        }
                    }
                });

            ui.separator();

            ui.column()
                .w_fill()
                .p(12)
                .gap(8)
                .rounded_md()
                .bg_muted()
                .bordered()
                .children(|ui| match self.update_status {
                    UpdateStatus::Available => {
                        if let Some(upd) = &self.pending_update {
                            let success = ui.theme().success;
                            ui.text(format!("发现可用的新版本：v{}", upd.version))
                                .font_semibold()
                                .text_color(success);
                            if !upd.notes.is_empty() {
                                ui.text(&upd.notes).text_sm().muted().mono();
                            }
                        }
                    }
                    UpdateStatus::Downloading => {
                        ui.row().w_fill().justify_between().children(|ui| {
                            ui.text("正在下载并校验更新包…").font_semibold();
                            ui.text(format!("{}%", self.update_progress)).mono();
                        });
                        ui.progress(Some(f64::from(self.update_progress) / 100.0))
                            .w_fill();
                    }
                    UpdateStatus::UpToDate => {
                        ui.text("目前已是最新版本，无需升级。").text_sm().muted();
                    }
                    UpdateStatus::Error => {
                        let danger = ui.theme().danger;
                        ui.text(format!("更新异常：{}", self.update_error))
                            .text_sm()
                            .text_color(danger);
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

fn info_tile(ui: &mut Ui<'_>, label: &str, value: &str, mono: bool) {
    ui.column()
        .w_fill()
        .p(10)
        .gap(4)
        .rounded_md()
        .bg_muted()
        .bordered()
        .children(|ui| {
            ui.text(label).text_sm().muted();
            let t = ui.text(value).font_semibold().selectable();
            if mono {
                t.mono();
            }
        });
}
