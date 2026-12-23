//! 数据采集控制台视图（对应原 CrawlView.vue，保留完整平台/分类/城市索引/防风控/断点续采/暗色终端日志与人工过码弹窗）。

use std::collections::{BTreeMap, HashMap, HashSet};
use std::path::PathBuf;

use cpui::{Color, FileDialog, Gradient, IconName, Ui};
use serde_json::{Value, json};

use crate::domain::crawl_logic::{
    CrawlPayloadInput, build_crawl_payload, parse_keyword_input, reconcile_selected_cities,
    supported_cities_for_platform,
};
use crate::domain::log_translator::{
    build_task_log_export, map_log_level, map_log_level_label, state_label, task_log_filename,
    translate_log_text,
};
use crate::domain::show_mutations::today_string;
use crate::domain::source_catalog::{
    ALL_SOURCES, format_log_time, needs_showstart_metadata, resolve_sources, source_label,
    source_label_owned,
};
use crate::models::{
    BingtuoBalanceResponse, CrawlJobRecord, PendingDamaiSummary, PlatformMetaMap,
    ShowstartOptionsResponse, StatsResponse,
};
use crate::theme::{
    accent_soft_bg, accent_soft_border, accent_text, status_soft_bg, status_soft_border,
};

pub const MANUAL_CAPTCHA_DIALOG_KEY: &str = "manual-captcha-dialog";
pub const EXPORT_LOG_DIALOG_KEY: &str = "export-crawl-log";

const ALPHABET_LETTERS: &[&str] = &[
    "A", "B", "C", "D", "E", "F", "G", "H", "J", "K", "L", "M", "N", "P", "Q", "R", "S", "T",
    "W", "X", "Y", "Z",
];

const DAMAI_PRIMARY_FALLBACK: &[&str] = &[
    "曲苑杂坛",
    "话剧歌剧",
    "音乐会",
    "演唱会",
    "展览休闲",
    "体育",
    "舞蹈芭蕾",
    "其他",
    "儿童亲子",
];

fn damai_subcategory_fallback(parent: &str) -> &'static [&'static str] {
    match parent {
        "曲苑杂坛" => &["其他", "戏曲"],
        "话剧歌剧" => &["话剧", "音乐剧"],
        "音乐会" => &["其他"],
        "演唱会" => &["livehouse", "其他", "音乐节"],
        "展览休闲" => &["展会", "特色体验"],
        "体育" => &["其他", "球类运动", "电竞"],
        "舞蹈芭蕾" => &["舞蹈"],
        _ => &[],
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum BingtuoBalanceState {
    Idle,
    Loading,
    Ready,
    Unconfigured,
    Error,
}

pub struct CrawlViewState {
    // 1. Platform & categories
    pub selected_platform_tab: String,
    pub platform_meta: Option<PlatformMetaMap>,
    pub platform_meta_loading: bool,
    pub city_catalog_errors: BTreeMap<String, String>,
    pub city_catalog_loading: HashSet<String>,

    pub selected_damai_category: String,
    pub selected_damai_subcategory: String,
    pub selected_maoyan_category: String,
    pub selected_showstart_category: String,
    pub selected_showstart_site_id: String,
    pub showstart_options: ShowstartOptionsResponse,
    pub showstart_options_loaded: bool,
    pub showstart_date: String,
    pub is_theater_expanded: bool,

    // 2. Cities
    pub active_letter: String,
    pub selected_cities: Vec<String>,
    pub search_city_query: String,

    // 3. Execution params
    pub max_pages_input: String,
    pub keyword_input: String,
    pub incremental_detail: bool,
    pub pace_profile: String,
    pub detail_max_requests_input: String,

    // 4. Pending Damai resume
    pub pending_damai: PendingDamaiSummary,
    pub resume_max_requests: String,
    pub resuming_pending: bool,

    // 5. Bingtuo balance card
    pub bingtuo_points: Option<String>,
    pub bingtuo_balance_state: BingtuoBalanceState,
    pub bingtuo_balance_error: String,

    // 6. Live jobs & stats & logs
    pub active_job: Option<CrawlJobRecord>,
    pub live_job: Option<CrawlJobRecord>,
    pub jobs: Vec<CrawlJobRecord>,
    pub selected_job_id: String,
    pub total_shows: u64,
    pub today_shows: u64,
    pub today_confirmed_shows: u64,
    pub starting: bool,
    pub submit_error: String,
    pub is_log_cleared: bool,

    // 7. Manual captcha modal
    pub dismissed_manual_captcha_key: String,
}

impl Default for CrawlViewState {
    fn default() -> Self {
        Self {
            selected_platform_tab: "all".to_string(),
            platform_meta: None,
            platform_meta_loading: true,
            city_catalog_errors: BTreeMap::new(),
            city_catalog_loading: HashSet::new(),
            selected_damai_category: "all".to_string(),
            selected_damai_subcategory: "all".to_string(),
            selected_maoyan_category: "all".to_string(),
            selected_showstart_category: "all".to_string(),
            selected_showstart_site_id: String::new(),
            showstart_options: ShowstartOptionsResponse::default(),
            showstart_options_loaded: false,
            showstart_date: today_string(),
            is_theater_expanded: false,
            active_letter: "ALL".to_string(),
            selected_cities: vec!["北京".to_string()],
            search_city_query: String::new(),
            max_pages_input: "10".to_string(),
            keyword_input: String::new(),
            incremental_detail: true,
            pace_profile: "safe".to_string(),
            detail_max_requests_input: "45".to_string(),
            pending_damai: PendingDamaiSummary::default(),
            resume_max_requests: "45".to_string(),
            resuming_pending: false,
            bingtuo_points: None,
            bingtuo_balance_state: BingtuoBalanceState::Idle,
            bingtuo_balance_error: String::new(),
            active_job: None,
            live_job: None,
            jobs: Vec::new(),
            selected_job_id: String::new(),
            total_shows: 0,
            today_shows: 0,
            today_confirmed_shows: 0,
            starting: false,
            submit_error: String::new(),
            is_log_cleared: false,
            dismissed_manual_captcha_key: String::new(),
        }
    }
}

pub enum CrawlAction {
    None,
    RefreshBingtuoBalance,
    LoadShowstartOptions,
    RetryDynamicCitySync(Vec<String>),
    StartCrawl {
        payload: Value,
        success_hint: String,
    },
    ResumePending {
        payload: Value,
        success_hint: String,
    },
    CancelCrawl(String),
    SaveLogExport {
        path: PathBuf,
        content: String,
    },
    ToastInfo(String),
    ToastWarn(String),
}

impl CrawlViewState {
    pub fn selected_platforms(&self) -> Vec<String> {
        resolve_sources(&self.selected_platform_tab)
    }

    pub fn is_crawling(&self) -> bool {
        self.live_job
            .as_ref()
            .is_some_and(|j| matches!(j.state.as_str(), "pending" | "running"))
    }

    pub fn available_cities(&self) -> Vec<String> {
        match &self.platform_meta {
            Some(meta) => supported_cities_for_platform(&self.selected_platforms(), meta),
            None => Vec::new(),
        }
    }

    pub fn is_all_cities_selected(&self) -> bool {
        self.selected_cities.len() == 1 && self.selected_cities[0] == "全部"
    }

    pub fn dynamic_city_sources(&self) -> Vec<String> {
        let Some(meta) = &self.platform_meta else {
            return Vec::new();
        };
        ALL_SOURCES
            .iter()
            .filter(|&&src| meta.get(src).is_some_and(|e| e.has_dynamic_cities))
            .map(|s| (*s).to_string())
            .collect()
    }

    pub fn pending_dynamic_city_sources(&self) -> Vec<String> {
        let Some(meta) = &self.platform_meta else {
            return Vec::new();
        };
        self.dynamic_city_sources()
            .into_iter()
            .filter(|src| {
                meta.get(src)
                    .is_some_and(|e| e.cities_synced_at.as_deref().unwrap_or("").is_empty())
            })
            .collect()
    }

    pub fn is_loading_active_cities(&self) -> bool {
        let selected = self.selected_platforms();
        self.dynamic_city_sources()
            .iter()
            .any(|src| selected.contains(src) && self.city_catalog_loading.contains(src))
    }

    pub fn apply_stats(&mut self, stats: StatsResponse) {
        self.total_shows = stats.total_shows;
        self.today_shows = stats.today_shows;
        self.today_confirmed_shows = stats.today_confirmed_shows.unwrap_or(stats.today_shows);
    }

    pub fn apply_balance(&mut self, res: Result<BingtuoBalanceResponse, String>) {
        match res {
            Ok(data) => {
                if !data.configured {
                    self.bingtuo_points = None;
                    self.bingtuo_balance_state = BingtuoBalanceState::Unconfigured;
                } else if !data.error.is_empty() {
                    self.bingtuo_points = None;
                    self.bingtuo_balance_state = BingtuoBalanceState::Error;
                    self.bingtuo_balance_error = data.error;
                } else {
                    let pts = data
                        .points
                        .map(|v| match v {
                            Value::String(s) => s,
                            other => other.to_string(),
                        })
                        .unwrap_or_else(|| "0".to_string());
                    self.bingtuo_points = Some(pts);
                    self.bingtuo_balance_state = BingtuoBalanceState::Ready;
                    self.bingtuo_balance_error.clear();
                }
            }
            Err(err) => {
                self.bingtuo_points = None;
                self.bingtuo_balance_state = BingtuoBalanceState::Error;
                self.bingtuo_balance_error = err;
            }
        }
    }

    pub fn activate_job_record(&mut self, next: Option<CrawlJobRecord>) {
        let cur_id = self.active_job.as_ref().map(|j| j.id.as_str()).unwrap_or("");
        let next_id = next.as_ref().map(|j| j.id.as_str()).unwrap_or("");
        if !next_id.is_empty() && next_id != cur_id {
            self.is_log_cleared = false;
        }
        self.active_job = next;
    }

    pub fn manual_captcha_alert_key(&self) -> Option<String> {
        let job = self.live_job.as_ref()?;
        let alert = job.manual_captcha_required.as_ref()?;
        if !alert.required {
            return None;
        }
        if !alert.updated_at.is_empty() {
            Some(alert.updated_at.clone())
        } else {
            Some(format!("{}:{}:{}", job.id, alert.provider, alert.reason))
        }
    }

    pub fn reconcile_cities(&mut self, platform_changed: bool) {
        if self.platform_meta.is_some() {
            let avail = self.available_cities();
            self.selected_cities =
                reconcile_selected_cities(&self.selected_cities, &avail, platform_changed);
        }
        self.reconcile_showstart_site();
    }

    fn reconcile_showstart_site(&mut self) {
        if !self.selected_showstart_site_id.is_empty() {
            let sites = self.showstart_sites();
            if !sites.iter().any(|s| s.id == self.selected_showstart_site_id) {
                self.selected_showstart_site_id.clear();
            }
        }
    }

    fn damai_categories(&self) -> Vec<String> {
        let mut out = Vec::new();
        if let Some(entry) = self.platform_meta.as_ref().and_then(|m| m.get("damai")) {
            for c in &entry.categories {
                if c.parent.as_deref().unwrap_or("").is_empty()
                    && c.name != "二次元"
                    && !c.name.is_empty()
                    && !out.contains(&c.name)
                {
                    out.push(c.name.clone());
                }
            }
        }
        if out.is_empty() {
            out = DAMAI_PRIMARY_FALLBACK
                .iter()
                .map(|s| (*s).to_string())
                .collect();
        }
        out
    }

    fn damai_theme_categories(&self) -> Vec<String> {
        let mut out = Vec::new();
        if let Some(entry) = self.platform_meta.as_ref().and_then(|m| m.get("damai")) {
            for c in &entry.categories {
                if c.parent.as_deref().unwrap_or("").is_empty()
                    && c.param.as_deref() == Some("tn")
                {
                    out.push(c.name.clone());
                }
            }
        }
        if out.is_empty() {
            out = vec!["儿童亲子".to_string(), "二次元".to_string()];
        }
        out
    }

    fn damai_subcategories(&self) -> Vec<String> {
        if self.selected_damai_category == "all"
            || self
                .damai_theme_categories()
                .contains(&self.selected_damai_category)
        {
            return Vec::new();
        }
        let mut out = Vec::new();
        if let Some(entry) = self.platform_meta.as_ref().and_then(|m| m.get("damai")) {
            for c in &entry.categories {
                if c.parent.as_deref() == Some(self.selected_damai_category.as_str())
                    && !out.contains(&c.name)
                {
                    out.push(c.name.clone());
                }
            }
        }
        if out.is_empty() {
            out = damai_subcategory_fallback(&self.selected_damai_category)
                .iter()
                .map(|s| (*s).to_string())
                .collect();
        }
        out
    }

    fn maoyan_categories(&self) -> Vec<String> {
        self.platform_meta
            .as_ref()
            .and_then(|m| m.get("maoyan"))
            .map(|e| e.categories.iter().map(|c| c.name.clone()).collect())
            .unwrap_or_default()
    }

    fn showstart_categories(&self) -> Vec<String> {
        let mut out: Vec<String> = self
            .platform_meta
            .as_ref()
            .and_then(|m| m.get("showstart"))
            .map(|e| e.categories.iter().map(|c| c.name.clone()).collect())
            .unwrap_or_default();
        if out.is_empty() {
            for s in &self.showstart_options.styles {
                if !s.name.is_empty() && !out.contains(&s.name) {
                    out.push(s.name.clone());
                }
            }
        }
        out
    }

    fn showstart_sites(&self) -> Vec<crate::models::ShowstartSite> {
        if self.is_all_cities_selected() || self.selected_cities.len() != 1 {
            return Vec::new();
        }
        let city = &self.selected_cities[0];
        self.showstart_options
            .cities
            .iter()
            .find(|c| &c.name == city)
            .map(|c| c.sites.clone())
            .unwrap_or_default()
    }

    fn computed_success_rate(&self) -> (String, usize) {
        let finished: Vec<&CrawlJobRecord> = self
            .jobs
            .iter()
            .filter(|j| matches!(j.state.as_str(), "succeeded" | "partial" | "failed"))
            .collect();
        if finished.is_empty() {
            return ("100.0".to_string(), 0);
        }
        let ok = finished.iter().filter(|j| j.state == "succeeded").count();
        let pct = (ok as f64 / finished.len() as f64) * 100.0;
        (format!("{pct:.1}"), finished.len())
    }

    pub fn view(&mut self, ui: &mut Ui<'_>) -> CrawlAction {
        let mut action = CrawlAction::None;

        // Check save file dialog outcome for log export
        if let Some(paths) = ui.file_dialog_result(EXPORT_LOG_DIALOG_KEY)
            && let Some(path) = paths.first().cloned()
            && let Some(job) = &self.active_job
        {
            action = CrawlAction::SaveLogExport {
                path,
                content: build_task_log_export(job),
            };
        }

        // Open/close manual captcha modal reactively
        if let Some(key) = self.manual_captcha_alert_key() {
            if key != self.dismissed_manual_captcha_key && !ui.is_dialog_open(MANUAL_CAPTCHA_DIALOG_KEY) {
                ui.open_dialog(MANUAL_CAPTCHA_DIALOG_KEY);
            }
        } else {
            self.dismissed_manual_captcha_key.clear();
            if ui.is_dialog_open(MANUAL_CAPTCHA_DIALOG_KEY) {
                ui.close_dialog(MANUAL_CAPTCHA_DIALOG_KEY);
            }
        }

        ui.scroll().fill().p(20).gap(16).children(|ui| {
            self.render_status_banner(ui, &mut action);
            if self.pending_damai.pending_count > 0 {
                self.render_pending_damai_banner(ui, &mut action);
            }
            self.render_task_console(ui, &mut action);
            self.render_log_terminal(ui, &mut action);
        });

        self.render_manual_captcha_dialog(ui, &mut action);

        action
    }

    fn render_status_banner(&mut self, ui: &mut Ui<'_>, action: &mut CrawlAction) {
        let t = ui.theme();
        let is_crawling = self.is_crawling();
        let grad = Gradient::linear(135.0, t.accent, t.accent_hover);
        let on_accent = t.accent_foreground;
        let glass_bg = on_accent.alpha(0.14);
        let glass_border = on_accent.alpha(0.24);
        let on_accent_muted = on_accent.alpha(0.84);
        let pill_bg = Color::hex(0x000000).alpha(if on_accent == Color::hex(0xffffff) {
            0.20
        } else {
            0.10
        });

        ui.column()
            .w_fill()
            .p(20)
            .gap(16)
            .rounded_lg()
            .bg_gradient(grad)
            .shadow_md()
            .children(|ui| {
                ui.row()
                    .w_fill()
                    .justify_between()
                    .items_center()
                    .gap(16)
                    .children(|ui| {
                        ui.column().w_fill().gap(6).children(|ui| {
                            ui.row()
                                .px(10)
                                .py(4)
                                .rounded_full()
                                .bg(pill_bg)
                                .items_center()
                                .gap(6)
                                .children(|ui| {
                                    ui.text(if is_crawling {
                                        "● 采集引擎正在运行中"
                                    } else {
                                        "● 数据采集系统就绪待命"
                                    })
                                    .text_sm()
                                    .font_semibold()
                                    .text_color(on_accent);
                                });
                            ui.title(if is_crawling {
                                "演艺数据实时采集任务执行中"
                            } else {
                                "数据采集系统正处于就绪状态"
                            })
                            .text_color(on_accent);
                            ui.text("支持大麦、猫眼、秀动及 10 个剧院与票务来源，按城市、关键词和页数采集，在运行日志中查看进度与结果。")
                                .text_sm()
                                .text_color(on_accent_muted);
                        });
                    });

                // 4 stat cards
                let (rate_str, finished_cnt) = self.computed_success_rate();
                let points_display = match self.bingtuo_balance_state {
                    BingtuoBalanceState::Loading => "...".to_string(),
                    _ => self
                        .bingtuo_points
                        .clone()
                        .unwrap_or_else(|| "--".to_string()),
                };
                let points_hint = match self.bingtuo_balance_state {
                    BingtuoBalanceState::Loading => "正在查询平台余额",
                    BingtuoBalanceState::Unconfigured => "请先在系统设置中配置",
                    BingtuoBalanceState::Error => "查询失败，点击卡片重试",
                    BingtuoBalanceState::Ready => "点击卡片可刷新余额",
                    BingtuoBalanceState::Idle => "等待查询余额",
                };

                ui.grid_cols(4).w_fill().gap(12).children(|ui| {
                    stat_glass_card(
                        ui,
                        glass_bg,
                        glass_border,
                        on_accent,
                        on_accent_muted,
                        "活跃采集任务",
                        if is_crawling { "1" } else { "0" },
                        "个",
                        if is_crawling {
                            "任务正在执行中"
                        } else {
                            "资源就绪待命"
                        },
                    );
                    stat_glass_card(
                        ui,
                        glass_bg,
                        glass_border,
                        on_accent,
                        on_accent_muted,
                        "今日新增数据",
                        &self.today_shows.to_string(),
                        "条",
                        &format!(
                            "今日确认 {} 条 · 库内总计 {} 条",
                            self.today_confirmed_shows, self.total_shows
                        ),
                    );
                    stat_glass_card(
                        ui,
                        glass_bg,
                        glass_border,
                        on_accent,
                        on_accent_muted,
                        "采集成功率",
                        &rate_str,
                        "%",
                        &format!("基于 {finished_cnt} 次历史任务"),
                    );
                    let (_, resp) = ui
                        .column()
                        .w_fill()
                        .p(14)
                        .gap(6)
                        .rounded_md()
                        .bg(glass_bg)
                        .border(1, glass_border)
                        .children_with_response(|ui| {
                            ui.text("冰拓剩余点数").text_sm().text_color(on_accent_muted);
                            ui.row().gap(4).items_baseline().children(|ui| {
                                ui.title(&points_display)
                                    .mono()
                                    .tabular_nums(true)
                                    .text_color(on_accent);
                                ui.text("点").text_sm().text_color(on_accent_muted);
                            });
                            ui.text(points_hint).text_sm().text_color(on_accent_muted);
                        });
                    if resp.clicked() && self.bingtuo_balance_state != BingtuoBalanceState::Loading
                    {
                        self.bingtuo_balance_state = BingtuoBalanceState::Loading;
                        *action = CrawlAction::RefreshBingtuoBalance;
                    }
                });
            });
    }

    fn render_pending_damai_banner(&mut self, ui: &mut Ui<'_>, action: &mut CrawlAction) {
        let p = self.pending_damai.clone();
        let warning_color = ui.theme().warning;
        let state_badge = match p.state.as_str() {
            "batch_paused" => "安全配额已停批",
            "suspended" => "上次触发风控",
            _ => "断点可续采",
        };
        let desc = match p.state.as_str() {
            "suspended" => "前批已入库数据安全保留（可在「数据查询」点「待补详情」查看）。建议静置 15~30 分钟或在「系统设置 → 网络代理出口」切换合规线路后再继续。",
            "batch_paused" => "前批项目已 100% 逐场精确落库并自动停批保断点。建议休整 3~5 分钟后按安全请求配额继续下一批。",
            _ => "这些项目的列表数据已安全入库（可在「数据查询」页点「待补详情」筛选）。点击右侧按钮可直接跳过列表，按超稳节拍分批续补剩余详情。",
        };

        let t = ui.theme();
        ui.card()
            .w_fill()
            .p(16)
            .gap(10)
            .bg(status_soft_bg(&t, warning_color))
            .border(1, status_soft_border(&t, warning_color))
            .children(|ui| {
                ui.row()
                    .w_fill()
                    .justify_between()
                    .items_center()
                    .gap(12)
                    .children(|ui| {
                        ui.column().w_fill().gap(4).children(|ui| {
                            ui.flow().gap(8).items_center().children(|ui| {
                                let b = ui.badge(state_badge);
                                match p.state.as_str() {
                                    "batch_paused" => {
                                        b.success();
                                    }
                                    "suspended" => {
                                        b.danger();
                                    }
                                    _ => {
                                        b.warning();
                                    }
                                }
                                ui.text(format!(
                                    "发现 {} 个待补全详情的大麦项目",
                                    p.pending_count
                                ))
                                .font_bold();
                                if p.deferred
                                    && let Some(after) = &p.resume_after
                                {
                                    ui.badge(format!("冷却至 {}", format_log_time(after)))
                                        .danger();
                                } else if p.state == "suspended" && !p.last_block_summary.is_empty()
                                {
                                    ui.badge(&p.last_block_summary).danger();
                                }
                                if !p.cities.is_empty() {
                                    let preview: Vec<&str> =
                                        p.cities.iter().take(6).map(String::as_str).collect();
                                    let suffix = if p.cities.len() > 6 { " 等" } else { "" };
                                    ui.text(format!("涉及城市：{}{suffix}", preview.join("、")))
                                        .text_sm()
                                        .muted();
                                }
                            });
                            ui.text(desc).text_sm().muted();
                        });

                        ui.row().gap(8).items_center().children(|ui| {
                            ui.segmented(&mut self.resume_max_requests)
                                .small()
                                .children(|seg| {
                                    seg.item("35".to_string(), "35次");
                                    seg.item("45".to_string(), "45次");
                                    seg.item("60".to_string(), "60次");
                                    seg.item(String::new(), "不限");
                                });
                            let disabled =
                                self.is_crawling() || self.resuming_pending || p.deferred;
                            let btn_text = if self.resuming_pending {
                                "正在启动续采…"
                            } else if p.deferred {
                                "冷却中请稍候"
                            } else {
                                "继续补全下一批详情"
                            };
                            if ui
                                .button(btn_text)
                                .primary()
                                .small()
                                .disabled(disabled)
                                .clicked()
                            {
                                self.resuming_pending = true;
                                self.submit_error.clear();
                                let max_req = if self.resume_max_requests.is_empty() {
                                    0
                                } else {
                                    self.resume_max_requests.parse::<u32>().unwrap_or(45)
                                };
                                let pace = if self.pace_profile.is_empty() {
                                    "safe"
                                } else {
                                    self.pace_profile.as_str()
                                };
                                let hint = if max_req > 0 {
                                    format!(
                                        "已启动大麦详情续采（本批安全请求配额 {max_req} 次，100% 逐场精确）"
                                    )
                                } else {
                                    "已启动大麦详情续采（本批请求配额不限，100% 逐场精确）"
                                        .to_string()
                                };
                                *action = CrawlAction::ResumePending {
                                    payload: json!({
                                        "batch_limit": 0,
                                        "max_requests": max_req,
                                        "pace_profile": pace,
                                        "headed": true,
                                    }),
                                    success_hint: hint,
                                };
                            }
                        });
                    });
            });
    }

    fn render_task_console(&mut self, ui: &mut Ui<'_>, action: &mut CrawlAction) {
        ui.card().w_fill().p(20).gap(16).children(|ui| {
            // Card Header
            let t = ui.theme();
            ui.row()
                .w_fill()
                .justify_between()
                .items_center()
                .children(|ui| {
                    ui.row().gap(12).items_center().children(|ui| {
                        ui.column()
                            .size(34, 34)
                            .rounded_md()
                            .bg(accent_soft_bg(&t))
                            .border(1, accent_soft_border(&t))
                            .center()
                            .children(|ui| {
                                ui.icon(IconName::Terminal)
                                    .size(16)
                                    .text_color(accent_text(&t));
                            });
                        ui.column().gap(2).children(|ui| {
                            ui.text("任务控制台").text_size(15).font_bold();
                            ui.text("配置采集目标平台、地域城市及执行参数")
                                .text_sm()
                                .muted();
                        });
                    });
                });

            ui.separator();

            // Step 1: Platform
            ui.column().w_fill().gap(10).children(|ui| {
                ui.text("1. 选择目标演艺平台 (Platform)").font_semibold();
                ui.flow().w_fill().gap(8).children(|ui| {
                    let mut choices: Vec<(&str, &str)> = vec![("all", "全部平台")];
                    for &src in ALL_SOURCES {
                        choices.push((src, source_label(src)));
                    }
                    for (code, label) in choices {
                        let active = self.selected_platform_tab == code;
                        let btn = ui.button(label).small();
                        let clicked = if active {
                            btn.primary().clicked()
                        } else {
                            btn.outline().clicked()
                        };
                        if clicked && !active {
                            self.selected_platform_tab = code.to_string();
                            self.search_city_query.clear();
                            self.submit_error.clear();
                            self.active_letter = "ALL".to_string();
                            self.reconcile_cities(true);
                            if needs_showstart_metadata(code) && !self.showstart_options_loaded {
                                *action = CrawlAction::LoadShowstartOptions;
                            }
                        }
                    }
                });

                // Damai category & subcategory
                if self.selected_platform_tab == "damai" {
                    let cats = self.damai_categories();
                    render_category_row(ui, "分类：", &cats, &mut self.selected_damai_category, true);
                    let subs = self.damai_subcategories();
                    if !subs.is_empty() {
                        render_category_row(
                            ui,
                            "子类：",
                            &subs,
                            &mut self.selected_damai_subcategory,
                            false,
                        );
                    } else {
                        self.selected_damai_subcategory = "all".to_string();
                    }
                } else if self.selected_platform_tab == "maoyan" {
                    let cats = self.maoyan_categories();
                    if !cats.is_empty() {
                        render_category_row(
                            ui,
                            "分类：",
                            &cats,
                            &mut self.selected_maoyan_category,
                            false,
                        );
                    }
                } else if self.selected_platform_tab == "showstart" {
                    let cats = self.showstart_categories();
                    if !cats.is_empty() {
                        render_category_row(
                            ui,
                            "分类：",
                            &cats,
                            &mut self.selected_showstart_category,
                            false,
                        );
                    }
                    let sites = self.showstart_sites();
                    if !sites.is_empty() {
                        ui.row()
                            .w_fill()
                            .gap(10)
                            .items_start()
                            .pt(6)
                            .children(|ui| {
                                ui.text("音乐现场").text_sm().font_semibold().w(60);
                                let shown_count = if self.is_theater_expanded {
                                    sites.len()
                                } else {
                                    sites.len().min(8)
                                };
                                ui.flow().w_fill().gap(6).children(|ui| {
                                    let all_active = self.selected_showstart_site_id.is_empty();
                                    let btn = ui.button("全部").small();
                                    let all_clicked = if all_active {
                                        btn.primary().clicked()
                                    } else {
                                        btn.ghost().clicked()
                                    };
                                    if all_clicked {
                                        self.selected_showstart_site_id.clear();
                                    }
                                    for site in &sites[..shown_count] {
                                        let active = self.selected_showstart_site_id == site.id;
                                        let b = ui.button(&site.name).small();
                                        let clicked = if active {
                                            b.primary().clicked()
                                        } else {
                                            b.ghost().clicked()
                                        };
                                        if clicked {
                                            self.selected_showstart_site_id = site.id.clone();
                                        }
                                    }
                                });
                                if sites.len() > 8
                                    && ui
                                        .button(if self.is_theater_expanded {
                                            "收起"
                                        } else {
                                            "展开"
                                        })
                                        .ghost()
                                        .small()
                                        .clicked()
                                {
                                    self.is_theater_expanded = !self.is_theater_expanded;
                                }
                            });
                    }
                }
            });

            ui.separator();

            // Step 2: Target cities
            self.render_city_selector(ui, action);

            ui.separator();

            // Step 3: Execution parameters & start/stop button
            self.render_execution_params(ui, action);
        });
    }

    fn render_city_selector(&mut self, ui: &mut Ui<'_>, action: &mut CrawlAction) {
        let available = self.available_cities();
        let has_choices = available.len() > 1;
        let single_city = if available.len() == 1 {
            Some(available[0].clone())
        } else {
            None
        };
        let loading_cities = self.platform_meta_loading || self.is_loading_active_cities();
        let selected_synced = self
            .platform_meta
            .as_ref()
            .and_then(|m| m.get(&self.selected_platform_tab))
            .is_some_and(|e| e.cities_synced_at.as_deref().is_some_and(|s| !s.is_empty()));

        ui.column().w_fill().gap(10).children(|ui| {
            ui.row()
                .w_fill()
                .justify_between()
                .items_center()
                .gap(10)
                .children(|ui| {
                    ui.row().gap(8).items_center().children(|ui| {
                        ui.text(if has_choices {
                            "2. 选择目标地域城市"
                        } else {
                            "2. 采集城市"
                        })
                        .font_semibold();
                        if loading_cities {
                            ui.text("正在同步城市列表…").text_sm().muted();
                        } else if self.platform_meta.is_none() {
                            ui.text("城市列表加载失败").text_sm().muted();
                        } else if let Some(city) = &single_city {
                            ui.badge(format!("{city} · 已选")).primary();
                        } else if has_choices {
                            let suffix = if selected_synced { " · 来源已同步" } else { "" };
                            ui.text(format!("当前可选 {} 个城市{suffix}", available.len()))
                                .text_sm()
                                .muted();
                        } else {
                            ui.text("暂无可选城市").text_sm().muted();
                        }
                    });

                    if has_choices {
                        ui.row().gap(8).items_center().children(|ui| {
                            ui.text_input(&mut self.search_city_query)
                                .placeholder("搜索城市...")
                                .icon(IconName::Search)
                                .clearable()
                                .small()
                                .w(180);
                            let all_sel = self.is_all_cities_selected();
                            let all_btn = ui.button("全部城市").small().disabled(loading_cities);
                            let all_clicked = if all_sel {
                                all_btn.primary().clicked()
                            } else {
                                all_btn.outline().clicked()
                            };
                            if all_clicked {
                                self.selected_cities = vec!["全部".to_string()];
                                self.reconcile_showstart_site();
                            }
                            if ui.button("重置").ghost().small().clicked() {
                                self.selected_cities.clear();
                                self.reconcile_showstart_site();
                            }
                        });
                    }
                });

            // Sync errors notice
            let selected_plats = self.selected_platforms();
            let active_errs: Vec<String> = self
                .dynamic_city_sources()
                .into_iter()
                .filter(|s| selected_plats.contains(s) && self.city_catalog_errors.contains_key(s))
                .collect();
            if !active_errs.is_empty() {
                ui.row().gap(8).items_center().children(|ui| {
                    let labels: Vec<String> =
                        active_errs.iter().map(|s| source_label_owned(s)).collect();
                    let warn_color = ui.theme().warning;
                    ui.text(format!(
                        "{}城市同步失败，当前显示本地城市。",
                        labels.join("、")
                    ))
                    .text_sm()
                    .text_color(warn_color);
                    if ui.button("重试").link().small().clicked() {
                        *action = CrawlAction::RetryDynamicCitySync(active_errs);
                    }
                });
            }

            if !has_choices {
                return;
            }

            // Current selected summary
            ui.row().gap(8).items_center().children(|ui| {
                ui.text("当前已选：").text_sm().muted();
                if self.is_all_cities_selected() {
                    ui.badge(format!("当前平台全部城市 ({} 市)", available.len()))
                        .primary();
                } else if self.selected_cities.is_empty() {
                    ui.text("未选择").text_sm().muted();
                } else {
                    for c in &self.selected_cities {
                        ui.badge(c).primary();
                    }
                }
            });

            // Build hot cities & A-Z groups
            let query = self.search_city_query.trim().to_lowercase();
            let avail_set: HashSet<&str> = available.iter().map(String::as_str).collect();
            let mut hot_cities = Vec::new();
            let mut hot_seen = HashSet::new();
            let mut letters_by_city: HashMap<String, String> = HashMap::new();

            if let Some(meta) = &self.platform_meta {
                for p in &selected_plats {
                    if let Some(entry) = meta.get(p) {
                        for city in &entry.cities {
                            if city.name.is_empty() {
                                continue;
                            }
                            letters_by_city.entry(city.name.clone()).or_insert_with(|| {
                                let l = city.letter.trim().to_uppercase();
                                if l.is_empty() { "#".to_string() } else { l }
                            });
                            if city.hot
                                && avail_set.contains(city.name.as_str())
                                && hot_seen.insert(city.name.clone())
                                && (query.is_empty() || city.name.to_lowercase().contains(&query))
                            {
                                hot_cities.push(city.name.clone());
                            }
                        }
                    }
                }
            }

            let mut grouped: BTreeMap<String, Vec<String>> = BTreeMap::new();
            for city in &available {
                if !query.is_empty() && !city.to_lowercase().contains(&query) {
                    continue;
                }
                let letter = letters_by_city
                    .get(city)
                    .cloned()
                    .unwrap_or_else(|| "#".to_string());
                grouped.entry(letter).or_default().push(city.clone());
            }

            let mut ordered_groups: Vec<(String, Vec<String>)> = Vec::new();
            for &l in ALPHABET_LETTERS {
                if let Some(list) = grouped.remove(l) {
                    ordered_groups.push((l.to_string(), list));
                }
            }
            if let Some(list) = grouped.remove("#") {
                ordered_groups.push(("#".to_string(), list));
            }
            for (k, v) in grouped {
                ordered_groups.push((k, v));
            }

            // Alphabet filter bar
            ui.flow().w_fill().gap(4).children(|ui| {
                ui.text("按字母筛选:").text_sm().muted();
                let mut tabs: Vec<(String, String)> = vec![("ALL".to_string(), "全部".to_string())];
                if !hot_cities.is_empty() {
                    tabs.push(("HOT".to_string(), "热门".to_string()));
                }
                for (letter, _) in &ordered_groups {
                    tabs.push((letter.clone(), letter.clone()));
                }
                for (key, label) in tabs {
                    let active = self.active_letter == key;
                    let b = ui.button(&label).small();
                    let clicked = if active {
                        b.primary().clicked()
                    } else {
                        b.ghost().clicked()
                    };
                    if clicked {
                        self.active_letter = key;
                    }
                }
            });

            // Fixed-height scrollable city grid
            ui.scroll()
                .w_fill()
                .h(240)
                .p(12)
                .gap(12)
                .rounded_md()
                .bg_muted()
                .bordered()
                .children(|ui| {
                    let show_hot = !hot_cities.is_empty()
                        && (self.active_letter == "ALL" || self.active_letter == "HOT");
                    if show_hot {
                        ui.column().w_fill().gap(6).children(|ui| {
                            ui.text(format!("热门城市 ({})", hot_cities.len()))
                                .text_sm()
                                .font_bold();
                            ui.flow().w_fill().gap(6).children(|ui| {
                                for city in &hot_cities {
                                    let active = self.selected_cities.contains(city);
                                    let b = ui.button(city).small();
                                    let clicked = if active {
                                        b.primary().clicked()
                                    } else {
                                        b.outline().clicked()
                                    };
                                    if clicked {
                                        self.selected_cities = vec![city.clone()];
                                        self.reconcile_showstart_site();
                                    }
                                }
                            });
                        });
                    }

                    let mut any_shown = show_hot;
                    for (letter, cities) in &ordered_groups {
                        if self.active_letter != "ALL" && &self.active_letter != letter {
                            continue;
                        }
                        any_shown = true;
                        ui.key(letter, |ui| {
                            ui.column().w_fill().gap(6).children(|ui| {
                                ui.row().gap(6).items_center().children(|ui| {
                                    ui.badge(letter);
                                    ui.text(format!("({})", cities.len())).text_sm().muted();
                                });
                                ui.flow().w_fill().gap(6).children(|ui| {
                                    for city in cities {
                                        let active = self.selected_cities.contains(city);
                                        let b = ui.button(city).small();
                                        let clicked = if active {
                                            b.primary().clicked()
                                        } else {
                                            b.outline().clicked()
                                        };
                                        if clicked {
                                            self.selected_cities = vec![city.clone()];
                                            self.reconcile_showstart_site();
                                        }
                                    }
                                });
                            });
                        });
                    }

                    if !any_shown {
                        let empty_msg = if loading_cities {
                            "正在加载城市…".to_string()
                        } else if !self.search_city_query.is_empty() {
                            format!("未找到匹配“{}”的城市", self.search_city_query)
                        } else {
                            "暂无可选城市".to_string()
                        };
                        ui.text(empty_msg).text_sm().muted();
                    }
                });
        });
    }

    fn render_execution_params(&mut self, ui: &mut Ui<'_>, action: &mut CrawlAction) {
        let includes_damai = self.selected_platforms().iter().any(|s| s == "damai");
        let is_crawling = self.is_crawling();
        let loading_cities = self.is_loading_active_cities();

        ui.column().w_fill().gap(12).children(|ui| {
            ui.text("3. 执行参数与任务控制 (Execution Parameters)")
                .font_semibold();

            ui.field("关键词（可选，多个用逗号分隔，留空采集全部）")
                .children(|ui| {
                    ui.text_input(&mut self.keyword_input)
                        .placeholder("如：晋剧，欢乐颂；留空采集全部")
                        .clearable()
                        .w_fill();
                });

            // Max pages row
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
                    ui.text("单城采集页数上限").font_semibold();
                    ui.row().gap(10).items_center().children(|ui| {
                        ui.text_input(&mut self.max_pages_input)
                            .placeholder("全量")
                            .mono()
                            .small()
                            .w(88);
                        ui.segmented(&mut self.max_pages_input).small().children(|seg| {
                            seg.item(String::new(), "全量");
                            seg.item("3".to_string(), "3页");
                            seg.item("10".to_string(), "10页");
                            seg.item("50".to_string(), "50页");
                        });
                    });
                });

            if includes_damai {
                ui.grid_cols(2).w_fill().gap(12).children(|ui| {
                    ui.row()
                        .w_fill()
                        .p(12)
                        .rounded_md()
                        .bg_muted()
                        .bordered()
                        .justify_between()
                        .items_center()
                        .gap(8)
                        .children(|ui| {
                            ui.column().gap(2).w_fill().children(|ui| {
                                ui.text("大麦详情策略").font_semibold();
                                ui.text("跳过 24h 内已完整且无变化老项目")
                                    .text_sm()
                                    .muted();
                            });
                            ui.segmented(&mut self.incremental_detail)
                                .small()
                                .children(|seg| {
                                    seg.item(true, "增量跳过");
                                    seg.item(false, "全量刷新");
                                });
                        });

                    ui.row()
                        .w_fill()
                        .p(12)
                        .rounded_md()
                        .bg_muted()
                        .bordered()
                        .justify_between()
                        .items_center()
                        .gap(8)
                        .children(|ui| {
                            ui.column().gap(2).w_fill().children(|ui| {
                                ui.text("大麦采集节拍").font_semibold();
                                ui.text("超稳档 5.5s+/次，防风控限流")
                                    .text_sm()
                                    .muted();
                            });
                            ui.segmented(&mut self.pace_profile).small().children(|seg| {
                                seg.item("safe".to_string(), "超稳慢采");
                                seg.item("gentle".to_string(), "稳妥");
                                seg.item("standard".to_string(), "标准");
                            });
                        });
                });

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
                        ui.column().gap(2).w_fill().children(|ui| {
                            ui.text("单批请求配额（100% 逐场精确）").font_semibold();
                            ui.text("按实际接口请求数控批，达配额后完成当前项目即自动停批保断点，远离 ~80 次风控红线")
                                .text_sm()
                                .muted();
                        });
                        ui.segmented(&mut self.detail_max_requests_input)
                            .small()
                            .children(|seg| {
                                seg.item("35".to_string(), "35次(最稳)");
                                seg.item("45".to_string(), "45次(推荐)");
                                seg.item("60".to_string(), "60次");
                                seg.item(String::new(), "不限");
                            });
                    });
            }

            if !self.submit_error.is_empty() {
                ui.alert(&self.submit_error).danger();
            }

            // Start / Stop primary CTA
            let label = if self.starting {
                "启动中..."
            } else if is_crawling {
                "停止数据采集任务"
            } else {
                "开始数据采集任务"
            };
            let icon = if is_crawling {
                IconName::Stop
            } else {
                IconName::Play
            };
            let btn = ui
                .button(label)
                .icon(icon)
                .large()
                .w_fill()
                .loading(self.starting)
                .disabled(self.starting || loading_cities);
            let clicked = if is_crawling {
                btn.danger().clicked()
            } else {
                btn.primary().clicked()
            };
            if clicked {
                if is_crawling {
                    if let Some(job) = &self.live_job {
                        *action = CrawlAction::CancelCrawl(job.id.clone());
                    }
                } else {
                    self.try_submit_crawl(action);
                }
            }
        });
    }

    fn try_submit_crawl(&mut self, action: &mut CrawlAction) {
        if self.selected_cities.is_empty() {
            self.submit_error = "请至少选择一个城市".to_string();
            return;
        }
        let available = self.available_cities();
        let cities_to_submit = if self.is_all_cities_selected() {
            available
        } else {
            self.selected_cities.clone()
        };
        let category = match self.selected_platform_tab.as_str() {
            "damai" if self.selected_damai_category != "all" => self.selected_damai_category.clone(),
            "maoyan" if self.selected_maoyan_category != "all" => {
                self.selected_maoyan_category.clone()
            }
            "showstart" if self.selected_showstart_category != "all" => {
                self.selected_showstart_category.clone()
            }
            _ => String::new(),
        };
        let subcategory = if self.selected_platform_tab == "damai"
            && self.selected_damai_subcategory != "all"
        {
            self.selected_damai_subcategory.clone()
        } else {
            String::new()
        };

        let input = CrawlPayloadInput {
            platforms: self.selected_platforms(),
            cities: cities_to_submit.clone(),
            keywords: parse_keyword_input(&self.keyword_input),
            category: category.clone(),
            subcategory: subcategory.clone(),
            site_id: self.selected_showstart_site_id.clone(),
            showstart_date: self.showstart_date.clone(),
            max_pages: self.max_pages_input.clone(),
            headed: true,
            incremental_detail: self.incremental_detail,
            detail_max_requests: self.detail_max_requests_input.clone(),
            pace_profile: self.pace_profile.clone(),
        };

        match build_crawl_payload(&input) {
            Ok(payload) => {
                self.starting = true;
                self.submit_error.clear();
                let city_hint = if self.is_all_cities_selected() {
                    "全部城市".to_string()
                } else {
                    format!("{} 城", cities_to_submit.len())
                };
                let max_p = payload["max_pages"].as_u64().unwrap_or(0);
                let pages_hint = if max_p == 0 {
                    "全部".to_string()
                } else {
                    max_p.to_string()
                };
                let success_hint =
                    format!("已启动采集（{city_hint} · 最多 {pages_hint} 页/城）");
                *action = CrawlAction::StartCrawl {
                    payload,
                    success_hint,
                };
            }
            Err(err) => {
                self.submit_error = err;
            }
        }
    }

    fn render_log_terminal(&mut self, ui: &mut Ui<'_>, action: &mut CrawlAction) {
        let term_bg = Color::hex(0x181825);
        let term_header = Color::hex(0x1e1e2e);
        let term_border = Color::hex(0x313244);
        let text_light = Color::hex(0xcdd6f4);
        let text_dim = Color::hex(0x6c7086);

        let is_live = self
            .live_job
            .as_ref()
            .is_some_and(|l| l.id == self.selected_job_id);
        let has_logs = self
            .active_job
            .as_ref()
            .and_then(|j| j.logs.as_ref())
            .is_some_and(|l| !l.is_empty());

        ui.column()
            .w_fill()
            .rounded_lg()
            .bg(term_bg)
            .border(1, term_border)
            .shadow_md()
            .children(|ui| {
                // Terminal top bar
                ui.row()
                    .w_fill()
                    .px(14)
                    .py(10)
                    .bg(term_header)
                    .rounded_t_lg()
                    .justify_between()
                    .items_center()
                    .children(|ui| {
                        ui.row().gap(8).items_center().children(|ui| {
                            ui.icon(IconName::Terminal)
                                .size(14)
                                .text_color(Color::hex(0xa6e3a1));
                            ui.text("实时输出 - 运行日志")
                                .mono()
                                .font_semibold()
                                .text_color(text_light);
                            let (tag_bg, tag_fg) = if is_live {
                                (Color::hex(0xa6e3a1).alpha(0.18), Color::hex(0xa6e3a1))
                            } else {
                                (Color::hex(0x313244), Color::hex(0xa6adc8))
                            };
                            ui.row()
                                .px(8)
                                .py(2)
                                .rounded_full()
                                .bg(tag_bg)
                                .children(|ui| {
                                    ui.text(if is_live { "实时" } else { "历史" })
                                        .text_sm()
                                        .font_medium()
                                        .text_color(tag_fg);
                                });
                        });

                        ui.row().gap(6).items_center().children(|ui| {
                            if terminal_action_btn(
                                ui,
                                Some(IconName::Copy),
                                "复制",
                                self.is_log_cleared,
                            ) {
                                let text = self.build_visible_log_lines().join("\n");
                                if text.is_empty() {
                                    *action = CrawlAction::ToastWarn(
                                        "当前没有可复制的日志内容".to_string(),
                                    );
                                } else {
                                    ui.copy_text(text);
                                    *action = CrawlAction::ToastInfo(
                                        "已将实时日志复制到剪贴板".to_string(),
                                    );
                                }
                            }
                            if terminal_action_btn(
                                ui,
                                Some(IconName::Download),
                                "导出",
                                !has_logs,
                            ) && let Some(job) = &self.active_job
                            {
                                let fname = task_log_filename(job);
                                ui.show_file_dialog(
                                    EXPORT_LOG_DIALOG_KEY,
                                    FileDialog::save_file()
                                        .title("导出当前任务日志")
                                        .file_name(fname)
                                        .filter("文本日志", &["txt"]),
                                );
                            }
                            if terminal_action_btn(ui, None, "清空", false) {
                                self.is_log_cleared = true;
                                *action =
                                    CrawlAction::ToastInfo("已清空实时日志输出".to_string());
                            }
                        });
                    });

                // Scrollable dark log console with auto stick-to-end
                ui.scroll()
                    .w_fill()
                    .h(220)
                    .p(12)
                    .gap(4)
                    .stick_to_end()
                    .children(|ui| {
                        if self.is_log_cleared {
                            ui.text("[日志已清空] 启动新采集任务后自动刷出最新引擎运行日志")
                                .mono()
                                .text_sm()
                                .text_color(text_dim);
                            return;
                        }
                        match &self.active_job {
                            None => {
                                ui.text(format!(
                                    "[{}] [信息] 数据采集系统就绪。在上方配置要采集的平台、城市及页数后，点击【开始数据采集任务】发起采集。",
                                    format_log_time("")
                                ))
                                .mono()
                                .text_sm()
                                .text_color(text_light);
                            }
                            Some(job) => {
                                let logs = job.logs.as_deref().unwrap_or(&[]);
                                if logs.is_empty() {
                                    let cities = job
                                        .job
                                        .as_ref()
                                        .filter(|s| !s.cities.is_empty())
                                        .map(|s| s.cities.join("、"))
                                        .unwrap_or_else(|| "全国".to_string());
                                    let short_id: String = job.id.chars().take(8).collect();
                                    ui.text(format!(
                                        "[{}] [信息] 任务 {}，状态：{}，城市：{}",
                                        format_log_time(
                                            job.started_at
                                                .as_deref()
                                                .or(job.created_at.as_deref())
                                                .unwrap_or("")
                                        ),
                                        short_id,
                                        state_label(&job.state),
                                        cities
                                    ))
                                    .mono()
                                    .text_sm()
                                    .text_color(text_light);
                                } else {
                                    for (idx, row) in logs.iter().enumerate() {
                                        let lvl = map_log_level(&row.level);
                                        let lvl_color = match lvl {
                                            "ERROR" => Color::hex(0xf38ba8),
                                            "WARN" => Color::hex(0xf9e2af),
                                            "SUCCESS" => Color::hex(0xa6e3a1),
                                            "DEBUG" => text_dim,
                                            _ => Color::hex(0x89dceb),
                                        };
                                        ui.key(idx, |ui| {
                                            ui.row().w_fill().gap(8).items_start().children(|ui| {
                                                ui.text(format_log_time(&row.ts))
                                                    .mono()
                                                    .text_sm()
                                                    .text_color(text_dim);
                                                ui.text(format!(
                                                    "[{}]",
                                                    map_log_level_label(&row.level)
                                                ))
                                                .mono()
                                                .text_sm()
                                                .font_bold()
                                                .text_color(lvl_color);
                                                ui.text(translate_log_text(&row.text))
                                                    .mono()
                                                    .text_sm()
                                                    .text_color(text_light)
                                                    .w_fill();
                                            });
                                        });
                                    }
                                }
                            }
                        }
                    });
            });
    }

    fn build_visible_log_lines(&self) -> Vec<String> {
        if self.is_log_cleared {
            return Vec::new();
        }
        let Some(job) = &self.active_job else {
            return Vec::new();
        };
        job.logs
            .as_deref()
            .unwrap_or(&[])
            .iter()
            .map(|row| {
                format!(
                    "[{}] [{}] {}",
                    format_log_time(&row.ts),
                    map_log_level_label(&row.level),
                    translate_log_text(&row.text)
                )
            })
            .collect()
    }

    fn render_manual_captcha_dialog(&mut self, ui: &mut Ui<'_>, action: &mut CrawlAction) {
        let reason = self
            .live_job
            .as_ref()
            .and_then(|j| j.manual_captcha_required.as_ref())
            .map(|a| a.reason.as_str())
            .filter(|s| !s.is_empty())
            .unwrap_or("验证码自动处理未完成，需要人工介入。")
            .to_string();
        let live_id = self.live_job.as_ref().map(|j| j.id.clone());
        let alert_key = self.manual_captcha_alert_key().unwrap_or_default();

        ui.dialog(MANUAL_CAPTCHA_DIALOG_KEY)
            .title("需要人工介入过验证")
            .children(|ui| {
                ui.column().w_fill().gap(12).children(|ui| {
                    ui.text(&reason).font_medium();
                    ui.alert(
                        "1. 请切换到已打开的 Playwright 浏览器窗口；\n2. 在网页中手动拖动滑块完成安全验证；\n3. 验证成功后，采集任务将自动恢复并继续运行。",
                    )
                    .title("操作指引")
                    .warning();

                    ui.row().w_fill().justify_between().pt(6).children(|ui| {
                        if ui.button("取消本次采集").danger().clicked() {
                            if let Some(id) = live_id {
                                *action = CrawlAction::CancelCrawl(id);
                            }
                            self.dismissed_manual_captcha_key = alert_key.clone();
                            ui.close_dialog(MANUAL_CAPTCHA_DIALOG_KEY);
                        }
                        if ui.button("我知道了（前往浏览器）").primary().clicked() {
                            self.dismissed_manual_captcha_key = alert_key.clone();
                            ui.close_dialog(MANUAL_CAPTCHA_DIALOG_KEY);
                        }
                    });
                });
            });

        if ui.dialog_dismissed(MANUAL_CAPTCHA_DIALOG_KEY) {
            self.dismissed_manual_captcha_key = alert_key;
        }
    }
}

fn render_category_row(
    ui: &mut Ui<'_>,
    label: &str,
    items: &[String],
    selected: &mut String,
    reset_flag: bool,
) {
    let _ = reset_flag;
    ui.row().w_fill().gap(8).items_start().children(|ui| {
        ui.text(label).text_sm().font_semibold().mt(4);
        ui.flow().w_fill().gap(6).children(|ui| {
            let all_active = selected == "all";
            let b = ui.button("全部").small();
            let all_clicked = if all_active {
                b.primary().clicked()
            } else {
                b.ghost().clicked()
            };
            if all_clicked {
                *selected = "all".to_string();
            }
            for item in items {
                let active = selected == item;
                let btn = ui.button(item).small();
                let clicked = if active {
                    btn.primary().clicked()
                } else {
                    btn.ghost().clicked()
                };
                if clicked {
                    *selected = item.clone();
                }
            }
        });
    });
}

#[allow(clippy::too_many_arguments)]
fn stat_glass_card(
    ui: &mut Ui<'_>,
    bg: Color,
    border: Color,
    white: Color,
    muted: Color,
    title: &str,
    value: &str,
    unit: &str,
    sub: &str,
) {
    ui.column()
        .w_fill()
        .p(14)
        .gap(6)
        .rounded_md()
        .bg(bg)
        .border(1, border)
        .children(|ui| {
            ui.text(title).text_sm().text_color(muted);
            ui.row().gap(4).items_baseline().children(|ui| {
                ui.title(value).mono().tabular_nums(true).text_color(white);
                ui.text(unit).text_sm().text_color(muted);
            });
            ui.text(sub).text_sm().text_color(muted);
        });
}

fn terminal_action_btn(
    ui: &mut Ui<'_>,
    icon: Option<IconName>,
    label: &str,
    disabled: bool,
) -> bool {
    let fg = if disabled {
        Color::hex(0x6c7086)
    } else {
        Color::hex(0xcdd6f4)
    };
    let idle_bg = Color::hex(0xffffff).alpha(if disabled { 0.03 } else { 0.07 });
    let hover_bg = Color::hex(0xffffff).alpha(0.15);
    let border = Color::hex(0xffffff).alpha(if disabled { 0.06 } else { 0.14 });

    let (_, resp) = ui
        .row()
        .px(9)
        .py(4)
        .gap(5)
        .rounded_sm()
        .items_center()
        .bg(idle_bg)
        .border(1, border)
        .when(!disabled, |c| c.hover(|s| s.bg(hover_bg)))
        .children_with_response(|ui| {
            if let Some(ic) = icon {
                ui.icon(ic).size(12).text_color(fg);
            }
            ui.text(label).text_sm().font_medium().text_color(fg);
        });
    !disabled && resp.clicked()
}
