//! 桌面端一机一密强联网授权解锁门禁视图（对应原 LicenseUnlockView.vue）。

use cpui::{IconName, Ui};

use crate::device::DeviceIdentity;
use crate::models::{ActivateLicenseRequest, LicenseStatus};
use crate::theme::{accent_soft_bg, accent_soft_border, accent_text, tile_border, tile_surface};
use crate::views::settings_view::format_short_fingerprint;

pub struct LicenseUnlockState {
    pub server_url: String,
    pub license_key: String,
    pub submitting: bool,
    pub verifying: bool,
    pub error_message: String,
    pub copied_until_ticks: u32,
}

impl Default for LicenseUnlockState {
    fn default() -> Self {
        Self {
            server_url: "http://127.0.0.1:8800".to_string(),
            license_key: String::new(),
            submitting: false,
            verifying: false,
            error_message: String::new(),
            copied_until_ticks: 0,
        }
    }
}

pub enum LicenseUnlockAction {
    None,
    Activate(ActivateLicenseRequest),
    RetryVerify,
    CopiedFingerprint,
}

impl LicenseUnlockState {
    pub fn sync_from_status(&mut self, status: &LicenseStatus) {
        if !status.server_url.is_empty()
            && (self.server_url.is_empty() || self.server_url == "http://127.0.0.1:8800")
        {
            self.server_url = status.server_url.clone();
        }
        if !status.last_error.is_empty() && !self.submitting {
            self.error_message = status.last_error.clone();
        }
    }

    pub fn view(
        &mut self,
        ui: &mut Ui<'_>,
        status: Option<&LicenseStatus>,
        fallback_device: &DeviceIdentity,
    ) -> LicenseUnlockAction {
        let mut action = LicenseUnlockAction::None;
        let device = status
            .and_then(|s| s.device.as_ref())
            .unwrap_or(fallback_device);
        let short_fp = if device.device_fingerprint.is_empty() {
            String::new()
        } else {
            format_short_fingerprint(&device.device_fingerprint)
        };

        let t = ui.theme();
        let bg = t.background;

        ui.scroll()
            .fill()
            .bg(bg)
            .p(28)
            .items_center()
            .justify_center()
            .children(|ui| {
                ui.card()
                    .w(540)
                    .p(24)
                    .gap(18)
                    .rounded_lg()
                    .shadow_md()
                    .children(|ui| {
                        // Header
                        ui.row().gap(14).items_center().children(|ui| {
                            ui.column()
                                .size(44, 44)
                                .rounded_lg()
                                .bg(accent_soft_bg(&t))
                                .border(1, accent_soft_border(&t))
                                .center()
                                .children(|ui| {
                                    ui.icon(IconName::Key)
                                        .size(22)
                                        .text_color(accent_text(&t));
                                });
                            ui.column().gap(2).w_fill().children(|ui| {
                                ui.heading("桌面端授权密钥解锁");
                                ui.text("连接云端票务数据中心前，需要完成本机一机一密联网授权校验")
                                    .text_sm()
                                    .muted();
                            });
                        });

                        ui.separator();

                        // Warning alert
                        ui.alert("每个授权密钥仅允许激活一台桌面设备，首次激活后将与本机硬件指纹永久绑定，不可解绑或迁移至其他设备。每次启动需联网实时验证授权状态。")
                            .title("单设备永久绑定规则")
                            .warning();

                        // Device info card
                        ui.column()
                            .w_fill()
                            .p(14)
                            .gap(10)
                            .rounded_md()
                            .bg(tile_surface(&t))
                            .border(1, tile_border(&t))
                            .children(|ui| {
                                ui.row()
                                    .w_fill()
                                    .justify_between()
                                    .items_center()
                                    .children(|ui| {
                                        ui.row().gap(6).items_center().children(|ui| {
                                            ui.icon(IconName::Monitor).size(14);
                                            ui.text("本机设备识别信息").text_sm().font_semibold();
                                        });
                                        let os_text = if device.device_os.is_empty() {
                                            "-"
                                        } else {
                                            &device.device_os
                                        };
                                        ui.badge(os_text);
                                    });

                                ui.row()
                                    .w_fill()
                                    .justify_between()
                                    .items_center()
                                    .children(|ui| {
                                        ui.text("设备名称").text_sm().muted();
                                        let name = if device.device_name.is_empty() {
                                            "-"
                                        } else {
                                            &device.device_name
                                        };
                                        ui.text(name).text_sm().font_medium();
                                    });

                                ui.row()
                                    .w_fill()
                                    .justify_between()
                                    .items_center()
                                    .gap(8)
                                    .children(|ui| {
                                        ui.text("硬件指纹").text_sm().muted();
                                        ui.row().gap(6).items_center().children(|ui| {
                                            ui.text(if short_fp.is_empty() {
                                                "读取中…"
                                            } else {
                                                &short_fp
                                            })
                                            .mono()
                                            .text_sm();
                                            let copy_label = if self.copied_until_ticks > 0 {
                                                "已复制"
                                            } else {
                                                "复制"
                                            };
                                            if ui
                                                .button(copy_label)
                                                .icon(if self.copied_until_ticks > 0 {
                                                    IconName::Check
                                                } else {
                                                    IconName::Copy
                                                })
                                                .outline()
                                                .small()
                                                .disabled(device.device_fingerprint.is_empty())
                                                .clicked()
                                            {
                                                ui.copy_text(&device.device_fingerprint);
                                                self.copied_until_ticks = 4;
                                                action = LicenseUnlockAction::CopiedFingerprint;
                                            }
                                        });
                                    });
                            });

                        // Form
                        ui.field("中央服务器地址").children(|ui| {
                            ui.text_input(&mut self.server_url)
                                .placeholder("例如 http://127.0.0.1:8800 或 https://api.example.com")
                                .mono()
                                .w_fill()
                                .disabled(self.submitting);
                        });

                        let key_label = match status.filter(|s| !s.key_mask.is_empty()) {
                            Some(st) => format!("授权密钥（本机记录：{}）", st.key_mask),
                            None => "授权密钥".to_string(),
                        };
                        let mut submitted_key = false;
                        ui.field(key_label).children(|ui| {
                            submitted_key = ui
                                .text_input(&mut self.license_key)
                                .placeholder("DAXI-XXXX-XXXX-XXXX-XXXX")
                                .mono()
                                .w_fill()
                                .disabled(self.submitting)
                                .submitted();
                        });

                        if !self.error_message.is_empty() {
                            ui.alert(&self.error_message).danger();
                        }

                        ui.row().w_fill().gap(10).children(|ui| {
                            let activate_label = if self.submitting {
                                "正在联网绑定并验证…"
                            } else {
                                "联网激活并解锁"
                            };
                            let clicked_activate = ui
                                .button(activate_label)
                                .icon(IconName::ShieldCheck)
                                .primary()
                                .w_fill()
                                .loading(self.submitting)
                                .disabled(self.submitting)
                                .clicked();
                            if (clicked_activate || submitted_key) && !self.submitting {
                                let target_url =
                                    self.server_url.trim().trim_end_matches('/').to_string();
                                let raw_key = self.license_key.trim().to_uppercase();
                                if target_url.is_empty() {
                                    self.error_message = "请填写中央授权服务器地址".to_string();
                                } else if raw_key.is_empty() {
                                    self.error_message = "请输入授权密钥".to_string();
                                } else {
                                    self.error_message.clear();
                                    self.submitting = true;
                                    action = LicenseUnlockAction::Activate(ActivateLicenseRequest {
                                        server_url: target_url,
                                        license_key: raw_key,
                                        device_name: (!device.device_name.is_empty())
                                            .then(|| device.device_name.clone()),
                                        device_os: (!device.device_os.is_empty())
                                            .then(|| device.device_os.clone()),
                                    });
                                }
                            }

                            if status.is_some_and(|s| s.has_saved_key)
                                && ui
                                    .button(if self.verifying { "校验中…" } else { "重试校验" })
                                    .icon(IconName::Refresh)
                                    .outline()
                                    .disabled(self.verifying || self.submitting)
                                    .clicked()
                            {
                                self.error_message.clear();
                                self.verifying = true;
                                action = LicenseUnlockAction::RetryVerify;
                            }
                        });

                    });
            });

        if self.copied_until_ticks > 0 {
            self.copied_until_ticks -= 1;
        }
        action
    }
}
