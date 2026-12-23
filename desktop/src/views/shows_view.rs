//! 演出数据查询、筛选、表格展示、分页与批量导出/清除视图（对应原 ShowsView.vue）。

use std::collections::{BTreeMap, HashSet};
use std::path::PathBuf;

use chrono::{Datelike, NaiveDate, NaiveDateTime};
use cpui::{Date, FileDialog, IconName, Ui, Waker};
use serde_json::{Map, Value, json};

use crate::domain::show_mutations::{
    DATE_PRESETS, EditShowForm, ShowFilters, build_filter_criteria, build_filtered_clear_payload,
    build_selected_delete_payload, build_show_patch, cpui_to_date_string,
    has_active_clear_filters, naive_to_cpui_date, parse_naive_date, preset_range, today_date,
    today_string,
};
use crate::domain::source_catalog::{
    ALL_SOURCES, DAMAI_HOT_CITIES, clean_poster_url, format_performers, format_price_ladder,
    format_show_time, format_utc_to_local, normalize_title, source_label,
};
use crate::image_cache::{ImageCache, ImageEntry};
use crate::models::{ClearPreviewResponse, FacetsResponse, ShowItem};
use crate::theme::{accent_soft_bg, tile_surface};
use crate::views::show_modals::*;

pub const EXPORT_XLSX_DIALOG_KEY: &str = "shows-export-xlsx";

const WEEKDAYS: &[&str] = &[
    "星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日",
];

const PERF_STATES: &[(&str, &str)] = &[
    ("all", "全部状态"),
    ("upcoming", "未演出"),
    ("ongoing", "演出中"),
    ("done", "已演出"),
    ("cancelled", "取消"),
];

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ExportScope {
    Selected,
    All,
}

pub struct ShowsViewState {
    pub filters: ShowFilters,
    pub applied_filters: ShowFilters,
    date_before_confirmed: Option<(String, String)>,
    date_before_pending: Option<(String, String)>,
    pub draft_range: Option<(Date, Date)>,

    pub is_city_expanded: bool,
    pub city_fuzzy_search: String,

    pub columns: Vec<TableColumnDef>,
    pub rows: Vec<ShowItem>,
    pub total: usize,
    pub channel_total: usize,
    pub loading: bool,
    pub refreshing: bool,
    pub error_msg: String,
    pub page: usize,
    pub page_size: usize,
    pub selected_ids: HashSet<String>,
    pub facets: FacetsResponse,

    // Modals state
    pub detail_row: Option<ShowItem>,
    pub edit_form: EditShowForm,
    pub saving_edit: bool,
    pub delete_target: Option<ShowItem>,
    pub deleting_row: bool,
    pub preview_image_url: String,
    pub preview_image_title: String,

    // Clear modal state
    pub clearing: bool,
    pub clear_preview_loading: bool,
    pub clear_preview_error: String,
    pub clear_preview: Option<ClearPreviewResponse>,
    pub confirmed_clear_payload: Option<Value>,
    pub clear_preview_seq: u64,

    // Pending export scope waiting for Save File dialog
    pub pending_export_scope: Option<ExportScope>,
}

impl ShowsViewState {
    pub fn new(saved_cols: &BTreeMap<String, bool>) -> Self {
        let filters = ShowFilters::default_today();
        let mut columns = default_columns();
        for c in &mut columns {
            if let Some(&vis) = saved_cols.get(c.key) {
                c.visible = vis;
            }
        }
        let today = today_date();
        let draft_range = naive_to_cpui_date(today).map(|d| (d, d));
        Self {
            applied_filters: filters.clone(),
            filters,
            date_before_confirmed: None,
            date_before_pending: None,
            draft_range,
            is_city_expanded: false,
            city_fuzzy_search: String::new(),
            columns,
            rows: Vec::new(),
            total: 0,
            channel_total: 0,
            loading: false,
            refreshing: false,
            error_msg: String::new(),
            page: 1,
            page_size: 50,
            selected_ids: HashSet::new(),
            facets: FacetsResponse::default(),
            detail_row: None,
            edit_form: EditShowForm::default(),
            saving_edit: false,
            delete_target: None,
            deleting_row: false,
            preview_image_url: String::new(),
            preview_image_title: String::new(),
            clearing: false,
            clear_preview_loading: false,
            clear_preview_error: String::new(),
            clear_preview: None,
            confirmed_clear_payload: None,
            clear_preview_seq: 0,
            pending_export_scope: None,
        }
    }

    pub fn visible_columns_map(&self) -> BTreeMap<String, bool> {
        self.columns
            .iter()
            .map(|c| (c.key.to_string(), c.visible))
            .collect()
    }

    pub fn build_query_params(&self) -> Map<String, Value> {
        let mut map = build_filter_criteria(&self.applied_filters);
        map.insert("limit".to_string(), json!(self.page_size));
        map.insert(
            "offset".to_string(),
            json!(self.page.saturating_sub(1) * self.page_size),
        );
        map.insert("sort_by".to_string(), json!("start_time"));
        map.insert("descending".to_string(), json!(true));
        map
    }

    pub fn total_pages(&self) -> usize {
        if self.total == 0 {
            1
        } else {
            self.total.div_ceil(self.page_size)
        }
    }

    pub fn confirmed_today_active(&self) -> bool {
        let today = today_string();
        self.filters.confirmed_from == today && self.filters.confirmed_to == today
    }

    pub fn selected_date_label(&self) -> String {
        match (
            self.filters.date_from.as_str(),
            self.filters.date_to.as_str(),
        ) {
            ("", "") => "选择采集日期".to_string(),
            (f, "") => format!("{f} 起"),
            ("", t) => format!("{t} 前"),
            (f, t) if f == t => f.to_string(),
            (f, t) => format!("{f} ~ {t}"),
        }
    }

    fn export_date_suffix(&self) -> String {
        match (
            self.filters.date_from.as_str(),
            self.filters.date_to.as_str(),
        ) {
            ("", "") => today_string(),
            (f, t) if !f.is_empty() && !t.is_empty() => {
                if f == t {
                    f.to_string()
                } else {
                    format!("{f}_{t}")
                }
            }
            (f, t) => {
                if !f.is_empty() {
                    f.to_string()
                } else {
                    t.to_string()
                }
            }
        }
    }

    fn sync_draft_from_filters(&mut self) {
        let start = parse_naive_date(&self.filters.date_from).and_then(naive_to_cpui_date);
        let end = parse_naive_date(&self.filters.date_to).and_then(naive_to_cpui_date);
        self.draft_range = match (start, end) {
            (Some(s), Some(e)) => Some((s, e)),
            (Some(s), None) => Some((s, s)),
            _ => None,
        };
    }

    fn apply_date_range(&mut self, from: String, to: String) {
        self.filters.date_from = from;
        self.filters.date_to = to;
        self.date_before_confirmed = None;
        self.date_before_pending = None;
        self.sync_draft_from_filters();
        self.commit_search();
    }

    fn commit_search(&mut self) {
        self.applied_filters = self.filters.clone();
        self.selected_ids.clear();
        self.page = 1;
    }

    fn open_edit_for(&mut self, row: &ShowItem) {
        let venue = row.venue.as_ref();
        let price = row.price.as_ref();
        let dt = parse_row_time(row.start_time.as_deref());
        self.edit_form = EditShowForm {
            id: row.id.clone(),
            poster_url: row.poster_url.clone().unwrap_or_default(),
            title: row.title.clone(),
            norm_title: {
                let s = row.extra_str("norm_title");
                if s.is_empty() {
                    normalize_title(&row.title)
                } else {
                    s
                }
            },
            city: venue.and_then(|v| v.city.clone()).unwrap_or_default(),
            district: row.extra_str("district"),
            venue_name: venue.and_then(|v| v.name.clone()).unwrap_or_default(),
            norm_venue: {
                let nv = row.extra_str("norm_venue");
                if nv.is_empty() {
                    venue.and_then(|v| v.name.clone()).unwrap_or_default()
                } else {
                    nv
                }
            },
            venue_address: venue.and_then(|v| v.address.clone()).unwrap_or_default(),
            venue_complex: row.extra_str("venue_complex"),
            venue_seats: row.extra_str("venue_seats"),
            venue_type: row.extra_str("venue_type"),
            area_code: row.extra_str("area_code"),
            yanyi_cluster: row.extra_str("yanyi_cluster"),
            start_time: row.start_time.clone().unwrap_or_default(),
            year: dt.map(|d| d.year().to_string()).unwrap_or_default(),
            month: dt.map(|d| d.month().to_string()).unwrap_or_default(),
            quarter: dt
                .map(|d| format!("Q{}", (d.month() - 1) / 3 + 1))
                .unwrap_or_default(),
            day: dt.map(|d| d.day().to_string()).unwrap_or_default(),
            weekday: dt
                .map(|d| WEEKDAYS[d.weekday().num_days_from_monday() as usize].to_string())
                .unwrap_or_default(),
            holiday: {
                let h = row.extra_str("holiday");
                if h.is_empty() {
                    row.holiday.clone().unwrap_or_default()
                } else {
                    h
                }
            },
            category: row.category.clone().unwrap_or_default(),
            subcategory: row.extra_str("subcategory"),
            sub_sub_category: row.extra_str("sub_sub_category"),
            yanyi_capital_cat: row.extra_str("yanyi_capital_cat"),
            cat_order: row.extra_str("cat_order"),
            troupe: row.extra_str("troupe"),
            group_city: row.extra_str("group_city"),
            troupe_attr: row.extra_str("troupe_attr"),
            hk_mo_tw: row.extra_str("hk_mo_tw"),
            organizer: row.extra_str("organizer"),
            organizer_city: row.extra_str("organizer_city"),
            performers: format_performers(row),
            min_price: price
                .and_then(|p| p.min_price)
                .map(|n| n.to_string())
                .unwrap_or_default(),
            max_price: price
                .and_then(|p| p.max_price)
                .map(|n| n.to_string())
                .unwrap_or_default(),
            price_raw: price.and_then(|p| p.raw.clone()).unwrap_or_default(),
            session_count: row.sessions.len().to_string(),
            url: row.url.clone().unwrap_or_default(),
        };
    }

    pub fn cell_value(&self, row: &ShowItem, key: &str, row_idx_1based: usize) -> String {
        let dt = parse_row_time(row.start_time.as_deref());
        match key {
            "id" => row.id.clone(),
            "seq" => ((self.page.saturating_sub(1)) * self.page_size + row_idx_1based).to_string(),
            "city" => row
                .venue
                .as_ref()
                .and_then(|v| v.city.clone())
                .unwrap_or_default(),
            "venue_name" => row
                .venue
                .as_ref()
                .and_then(|v| v.name.clone())
                .unwrap_or_default(),
            "norm_venue" => {
                let s = row.extra_str("norm_venue");
                if s.is_empty() {
                    row.venue
                        .as_ref()
                        .and_then(|v| v.name.clone())
                        .unwrap_or_default()
                } else {
                    s
                }
            }
            "venue_complex" => row.extra_str("venue_complex"),
            "venue_seats" => row.extra_str("venue_seats"),
            "district" => row.extra_str("district"),
            "venue_type" => row.extra_str("venue_type"),
            "area_code" => row.extra_str("area_code"),
            "yanyi_cluster" => row.extra_str("yanyi_cluster"),
            "title" => row.title.clone(),
            "norm_title" => normalize_title(&row.title),
            "start_time" => format_show_time(row.start_time.as_deref()),
            "year" => dt.map(|d| d.year().to_string()).unwrap_or_default(),
            "month" => dt.map(|d| d.month().to_string()).unwrap_or_default(),
            "quarter" => dt
                .map(|d| format!("Q{}", (d.month() - 1) / 3 + 1))
                .unwrap_or_default(),
            "day" => dt.map(|d| d.day().to_string()).unwrap_or_default(),
            "weekday" => dt
                .map(|d| WEEKDAYS[d.weekday().num_days_from_monday() as usize].to_string())
                .unwrap_or_default(),
            "holiday" => row.holiday.clone().unwrap_or_default(),
            "troupe" => {
                let s = row.extra_str("troupe");
                if !s.is_empty() {
                    s
                } else {
                    row.artists.first().cloned().unwrap_or_default()
                }
            }
            "group_city" => {
                let s = row.extra_str("group_city");
                if !s.is_empty() {
                    s
                } else {
                    row.venue
                        .as_ref()
                        .and_then(|v| v.city.clone())
                        .unwrap_or_default()
                }
            }
            "hk_mo_tw" => row.extra_str("hk_mo_tw"),
            "organizer" => row.extra_str("organizer"),
            "organizer_city" => {
                let s = row.extra_str("organizer_city");
                if !s.is_empty() {
                    s
                } else {
                    row.venue
                        .as_ref()
                        .and_then(|v| v.city.clone())
                        .unwrap_or_default()
                }
            }
            "category" => row.category.clone().unwrap_or_default(),
            "subcategory" => row.extra_str("subcategory"),
            "sub_sub_category" => row.extra_str("sub_sub_category"),
            "yanyi_capital_cat" => row.extra_str("yanyi_capital_cat"),
            "cat_order" => row.extra_str("cat_order"),
            "session_count" => row.sessions.len().to_string(),
            "status" => row.perf_state.clone().unwrap_or_default(),
            "troupe_attr" => row.extra_str("troupe_attr"),
            "performers" => format_performers(row),
            "price" => format_price_ladder(row),
            "url" => row.url.clone().unwrap_or_default(),
            "crawled_at" => format_utc_to_local(row.crawled_at.as_deref()),
            "last_confirmed_at" => format_utc_to_local(row.last_confirmed_at.as_deref()),
            _ => String::new(),
        }
    }
}

pub enum ShowsAction {
    None,
    FetchShows { notify_refresh: bool },
    RefreshAll,
    SaveColumnsPrefs,
    PreviewClear { seq: u64, payload: Value },
    ExecuteClear(Value),
    SaveShowEdit { id: String, patch: Value },
    DeleteSingleShow { id: String, payload: Value },
    ExportToPath {
        path: PathBuf,
        params: Map<String, Value>,
        scope_text: String,
    },
    OpenExternal(String),
    ToastError(String),
}

impl ShowsViewState {
    pub fn view(
        &mut self,
        ui: &mut Ui<'_>,
        image_cache: &ImageCache,
        waker: &Waker,
    ) -> ShowsAction {
        let mut action = ShowsAction::None;

        // Check Save File dialog result for Excel export
        if let Some(paths) = ui.file_dialog_result(EXPORT_XLSX_DIALOG_KEY)
            && let Some(path) = paths.first().cloned()
            && let Some(scope) = self.pending_export_scope.take()
        {
            let selected_count = self.selected_ids.len();
            let (params, scope_text) = if scope == ExportScope::Selected && selected_count > 0 {
                let mut m = Map::new();
                let ids: Vec<String> = self.selected_ids.iter().cloned().collect();
                m.insert("ids".to_string(), json!(ids.join(",")));
                (m, format!("勾选的 {selected_count} 条"))
            } else {
                (
                    build_filter_criteria(&self.applied_filters),
                    format!("筛选的全部 {} 条", self.total),
                )
            };
            action = ShowsAction::ExportToPath {
                path,
                params,
                scope_text,
            };
        }

        ui.column().fill().p(16).gap(12).children(|ui| {
            self.render_filter_card(ui, &mut action);
            self.render_table_card(ui, image_cache, waker, &mut action);
            self.render_pagination_bar(ui, &mut action);
        });

        // Modals & sheets
        self.render_all_modals(ui, image_cache, waker, &mut action);

        action
    }

    fn render_filter_card(&mut self, ui: &mut Ui<'_>, action: &mut ShowsAction) {
        ui.card().w_fill().p(14).gap(10).children(|ui| {
            // Row 1: Classic 21 hot cities bar
            ui.row()
                .w_fill()
                .justify_between()
                .items_center()
                .gap(8)
                .children(|ui| {
                    ui.row().w_fill().gap(6).items_center().children(|ui| {
                        ui.text("演出城市").text_sm().muted();
                        ui.flow().w_fill().gap(4).children(|ui| {
                            let all_active = self.filters.city == "all" || self.filters.city.is_empty();
                            let all_btn = ui.button("全部").small();
                            let all_clicked = if all_active {
                                all_btn.primary().clicked()
                            } else {
                                all_btn.ghost().clicked()
                            };
                            if all_clicked {
                                self.filters.city = "all".to_string();
                                self.commit_search();
                                *action = ShowsAction::FetchShows {
                                    notify_refresh: false,
                                };
                            }
                            for &city in DAMAI_HOT_CITIES {
                                let active = self.filters.city == city;
                                let b = ui.button(city).small();
                                let clicked = if active {
                                    b.primary().clicked()
                                } else {
                                    b.ghost().clicked()
                                };
                                if clicked {
                                    self.filters.city = city.to_string();
                                    self.commit_search();
                                    *action = ShowsAction::FetchShows {
                                        notify_refresh: false,
                                    };
                                }
                            }
                            if !all_active && !DAMAI_HOT_CITIES.contains(&self.filters.city.as_str())
                            {
                                ui.badge(&self.filters.city).primary();
                            }
                        });
                    });

                    if ui
                        .button(if self.is_city_expanded { "收起" } else { "展开" })
                        .icon(if self.is_city_expanded {
                            IconName::ChevronUp
                        } else {
                            IconName::ChevronDown
                        })
                        .ghost()
                        .small()
                        .clicked()
                    {
                        self.is_city_expanded = !self.is_city_expanded;
                    }
                });

            // Expanded all-cities fuzzy search grid
            if self.is_city_expanded {
                let mut all_cities: Vec<String> = Vec::new();
                let mut seen = HashSet::new();
                for c in &self.facets.city {
                    if !c.is_empty() && c != "全部" && seen.insert(c.clone()) {
                        all_cities.push(c.clone());
                    }
                }
                let q = self.city_fuzzy_search.trim().to_lowercase();
                let filtered: Vec<&String> = all_cities
                    .iter()
                    .filter(|c| q.is_empty() || c.to_lowercase().contains(&q))
                    .collect();

                ui.column()
                    .w_fill()
                    .p(10)
                    .gap(8)
                    .rounded_md()
                    .bg_muted()
                    .bordered()
                    .children(|ui| {
                        ui.row().gap(10).items_center().children(|ui| {
                            ui.text_input(&mut self.city_fuzzy_search)
                                .placeholder("搜索更多城市...")
                                .icon(IconName::Search)
                                .clearable()
                                .small()
                                .w(220);
                            ui.text(format!("共收录 {} 个城市", all_cities.len() + 1))
                                .text_sm()
                                .muted();
                        });
                        ui.scroll().w_fill().max_h(120).children(|ui| {
                            ui.flow().w_fill().gap(6).children(|ui| {
                                for city in filtered {
                                    let active = &self.filters.city == city;
                                    let b = ui.button(city).small();
                                    let clicked = if active {
                                        b.primary().clicked()
                                    } else {
                                        b.outline().clicked()
                                    };
                                    if clicked {
                                        self.filters.city = city.clone();
                                        self.is_city_expanded = false;
                                        self.city_fuzzy_search.clear();
                                        self.commit_search();
                                        *action = ShowsAction::FetchShows {
                                            notify_refresh: false,
                                        };
                                    }
                                }
                            });
                        });
                    });
            }

            ui.separator();

            // Row 2: Action tools + Filters
            ui.flow().w_fill().gap(8).items_center().children(|ui| {
                // Refresh & Export
                if ui
                    .button("刷新")
                    .icon(IconName::Refresh)
                    .outline()
                    .small()
                    .disabled(self.loading || self.refreshing)
                    .clicked()
                {
                    self.refreshing = true;
                    *action = ShowsAction::RefreshAll;
                }
                if ui
                    .button("导出数据")
                    .icon(IconName::Download)
                    .outline()
                    .small()
                    .clicked()
                {
                    ui.open_dialog(DIALOG_EXPORT);
                }

                // Date range popover trigger
                let date_label = self.selected_date_label();
                let date_trigger = ui
                    .button(&date_label)
                    .icon(IconName::Calendar)
                    .outline()
                    .small()
                    .response();
                ui.popover(&date_trigger).children(|ui| {
                    ui.row().gap(12).items_start().children(|ui| {
                        // Left quick presets
                        ui.column().w(104).gap(4).children(|ui| {
                            let today = today_date();
                            for preset in DATE_PRESETS {
                                let (pf, pt) = preset_range(preset, today);
                                let active =
                                    self.filters.date_from == pf && self.filters.date_to == pt;
                                let b = ui.button(preset.label).small().w_fill();
                                let clicked = if active {
                                    b.primary().clicked()
                                } else {
                                    b.ghost().clicked()
                                };
                                if clicked {
                                    self.apply_date_range(pf, pt);
                                    ui.close_popover();
                                    *action = ShowsAction::FetchShows {
                                        notify_refresh: false,
                                    };
                                }
                            }
                        });
                        // Right calendar range
                        ui.column().gap(8).children(|ui| {
                            ui.calendar_range(&mut self.draft_range);
                            ui.row()
                                .w_fill()
                                .justify_between()
                                .items_center()
                                .gap(6)
                                .children(|ui| {
                                    if ui.button("今天").ghost().small().clicked() {
                                        let today = today_string();
                                        self.apply_date_range(today.clone(), today);
                                        ui.close_popover();
                                        *action = ShowsAction::FetchShows {
                                            notify_refresh: false,
                                        };
                                    }
                                    ui.row().gap(6).children(|ui| {
                                        if ui.button("取消").outline().small().clicked() {
                                            self.sync_draft_from_filters();
                                            ui.close_popover();
                                        }
                                        if ui
                                            .button("确定")
                                            .primary()
                                            .small()
                                            .disabled(self.draft_range.is_none())
                                            .clicked()
                                            && let Some((s, e)) = self.draft_range
                                        {
                                            self.apply_date_range(
                                                cpui_to_date_string(s),
                                                cpui_to_date_string(e),
                                            );
                                            ui.close_popover();
                                            *action = ShowsAction::FetchShows {
                                                notify_refresh: false,
                                            };
                                        }
                                    });
                                });
                        });
                    });
                });

                // Confirmed today toggle
                let conf_active = self.confirmed_today_active();
                let conf_btn = ui.button("今天确认过").small();
                let conf_clicked = if conf_active {
                    conf_btn.primary().clicked()
                } else {
                    conf_btn.outline().clicked()
                };
                if conf_clicked {
                    let today = today_string();
                    if conf_active {
                        self.filters.confirmed_from.clear();
                        self.filters.confirmed_to.clear();
                        if let Some((f, t)) = self.date_before_confirmed.take() {
                            self.filters.date_from = f;
                            self.filters.date_to = t;
                        }
                    } else {
                        if self.filters.detail_pending_only {
                            self.filters.detail_pending_only = false;
                            if let Some((f, t)) = self.date_before_pending.take() {
                                self.filters.date_from = f;
                                self.filters.date_to = t;
                            }
                        }
                        self.date_before_confirmed = Some((
                            self.filters.date_from.clone(),
                            self.filters.date_to.clone(),
                        ));
                        self.filters.date_from.clear();
                        self.filters.date_to.clear();
                        self.filters.confirmed_from = today.clone();
                        self.filters.confirmed_to = today;
                    }
                    self.sync_draft_from_filters();
                    self.commit_search();
                    *action = ShowsAction::FetchShows {
                        notify_refresh: false,
                    };
                }

                // Detail pending toggle
                let pend_active = self.filters.detail_pending_only;
                let pend_btn = ui.button("待补详情").small();
                let pend_clicked = if pend_active {
                    pend_btn.primary().clicked()
                } else {
                    pend_btn.outline().clicked()
                };
                if pend_clicked {
                    if pend_active {
                        self.filters.detail_pending_only = false;
                        if let Some((f, t)) = self.date_before_pending.take() {
                            self.filters.date_from = f;
                            self.filters.date_to = t;
                        }
                    } else {
                        if self.confirmed_today_active() {
                            self.filters.confirmed_from.clear();
                            self.filters.confirmed_to.clear();
                            if let Some((f, t)) = self.date_before_confirmed.take() {
                                self.filters.date_from = f;
                                self.filters.date_to = t;
                            }
                        }
                        self.date_before_pending = Some((
                            self.filters.date_from.clone(),
                            self.filters.date_to.clone(),
                        ));
                        self.filters.date_from.clear();
                        self.filters.date_to.clear();
                        self.filters.detail_pending_only = true;
                    }
                    self.sync_draft_from_filters();
                    self.commit_search();
                    *action = ShowsAction::FetchShows {
                        notify_refresh: false,
                    };
                }

                // Keyword input
                if ui
                    .text_input(&mut self.filters.keyword)
                    .placeholder("搜索演出、艺人、场馆...")
                    .icon(IconName::Search)
                    .clearable()
                    .small()
                    .w(190)
                    .submitted()
                {
                    self.commit_search();
                    *action = ShowsAction::FetchShows {
                        notify_refresh: false,
                    };
                }

                // Platform select
                let mut plat_opts: Vec<(String, String)> =
                    vec![("all".to_string(), "全部平台".to_string())];
                let mut plat_seen = HashSet::new();
                for &s in ALL_SOURCES {
                    plat_seen.insert(s.to_string());
                    plat_opts.push((s.to_string(), source_label(s).to_string()));
                }
                for s in &self.facets.source {
                    if plat_seen.insert(s.clone()) {
                        plat_opts.push((s.clone(), s.clone()));
                    }
                }
                if ui
                    .select(&mut self.filters.source, &plat_opts)
                    .small()
                    .w(118)
                    .changed()
                {
                    self.commit_search();
                    *action = ShowsAction::FetchShows {
                        notify_refresh: false,
                    };
                }

                // Category select
                let mut cat_opts: Vec<(String, String)> =
                    vec![("all".to_string(), "全部分类".to_string())];
                for cat in &self.facets.category {
                    if !cat.is_empty() {
                        cat_opts.push((cat.clone(), cat.clone()));
                    }
                }
                if ui
                    .select(&mut self.filters.category, &cat_opts)
                    .small()
                    .w(112)
                    .changed()
                {
                    self.commit_search();
                    *action = ShowsAction::FetchShows {
                        notify_refresh: false,
                    };
                }

                // Status select
                let status_opts: Vec<(String, String)> = PERF_STATES
                    .iter()
                    .map(|(v, l)| ((*v).to_string(), (*l).to_string()))
                    .collect();
                if ui
                    .select(&mut self.filters.status, &status_opts)
                    .small()
                    .w(104)
                    .changed()
                {
                    self.commit_search();
                    *action = ShowsAction::FetchShows {
                        notify_refresh: false,
                    };
                }

                // Search / Reset / Clear / Column Config buttons
                if ui
                    .button("筛选")
                    .icon(IconName::Filter)
                    .primary()
                    .small()
                    .clicked()
                {
                    self.commit_search();
                    *action = ShowsAction::FetchShows {
                        notify_refresh: false,
                    };
                }
                if ui.button("重置").outline().small().clicked() {
                    self.filters = ShowFilters::default_today();
                    self.date_before_confirmed = None;
                    self.date_before_pending = None;
                    self.sync_draft_from_filters();
                    self.commit_search();
                    *action = ShowsAction::FetchShows {
                        notify_refresh: false,
                    };
                }
                if ui
                    .button("清除数据")
                    .icon(IconName::Trash)
                    .danger()
                    .small()
                    .disabled(self.clearing)
                    .clicked()
                {
                    self.prepare_clear_modal(ui, action);
                }
                if ui
                    .button("列设置")
                    .icon(IconName::Table)
                    .outline()
                    .small()
                    .clicked()
                {
                    ui.open_dialog(DIALOG_COLUMNS);
                }
            });
        });
    }

    fn prepare_clear_modal(&mut self, ui: &mut Ui<'_>, action: &mut ShowsAction) {
        let snapshot = self.applied_filters.clone();
        self.clear_preview_error.clear();
        self.clear_preview = None;
        self.confirmed_clear_payload = None;
        ui.open_dialog(DIALOG_CLEAR);

        if !has_active_clear_filters(&snapshot) {
            self.clear_preview_loading = false;
            self.clear_preview = Some(ClearPreviewResponse::default());
            return;
        }
        let payload = build_filtered_clear_payload(&snapshot);
        self.confirmed_clear_payload = Some(payload.clone());
        self.clear_preview_loading = true;
        self.clear_preview_seq += 1;
        *action = ShowsAction::PreviewClear {
            seq: self.clear_preview_seq,
            payload,
        };
    }

    fn render_table_card(
        &mut self,
        ui: &mut Ui<'_>,
        image_cache: &ImageCache,
        waker: &Waker,
        action: &mut ShowsAction,
    ) {
        let visible_cols: Vec<TableColumnDef> = self
            .columns
            .iter()
            .filter(|c| c.visible)
            .cloned()
            .collect();
        let all_selected = !self.rows.is_empty()
            && self.rows.iter().all(|r| self.selected_ids.contains(&r.id));

        ui.card().fill().p(0).children(|ui| {
            if (self.loading || self.refreshing) && !self.rows.is_empty() {
                ui.row()
                    .w_fill()
                    .px(14)
                    .py(6)
                    .bg_muted()
                    .gap(8)
                    .items_center()
                    .children(|ui| {
                        ui.spinner().size(13);
                        ui.text("正在刷新数据…").text_sm().muted();
                    });
            }

            if self.loading && self.rows.is_empty() {
                ui.column().fill().center().gap(10).children(|ui| {
                    ui.spinner().size(24);
                    ui.text("正在加载演出数据…").text_sm().muted();
                });
                return;
            }
            if !self.loading && self.rows.is_empty() {
                ui.column().fill().center().p(24).children(|ui| {
                    let msg = if self.error_msg.is_empty() {
                        "暂无数据，请先在「数据采集」页启动采集或调整筛选条件"
                    } else {
                        &self.error_msg
                    };
                    ui.empty("暂无演出记录")
                        .icon(IconName::Database)
                        .description(msg);
                });
                return;
            }

            let t = ui.theme();
            let header_bg = t.muted;
            let stripe_bg = tile_surface(&t);
            let selected_bg = accent_soft_bg(&t);

            let mut open_detail_row: Option<ShowItem> = None;
            let mut open_edit_row: Option<ShowItem> = None;
            let mut open_delete_row: Option<ShowItem> = None;
            let mut open_preview: Option<(String, String)> = None;
            let mut toggle_select_all = false;
            let mut toggle_ids: Vec<(String, bool)> = Vec::new();

            ui.scroll().fill().both_axes().children(|ui| {
                // Sticky-look header row
                ui.row()
                    .bg(header_bg)
                    .px(10)
                    .py(9)
                    .gap(8)
                    .items_center()
                    .children(|ui| {
                        let mut chk = all_selected;
                        ui.row().w(34).center().children(|ui| {
                            if ui.checkbox(&mut chk, "").changed() {
                                toggle_select_all = true;
                            }
                        });
                        for col in &visible_cols {
                            ui.row().w(col.width).children(|ui| {
                                ui.text(col.title).text_sm().font_bold().truncate();
                            });
                        }
                    });

                // Data rows
                for (row_idx, row) in self.rows.iter().enumerate() {
                    let is_sel = self.selected_ids.contains(&row.id);
                    let row_bg = if is_sel {
                        selected_bg
                    } else if row_idx % 2 == 1 {
                        stripe_bg
                    } else {
                        t.surface
                    };
                    ui.key(&row.id, |ui| {
                        ui.row()
                            .px(10)
                            .py(8)
                            .gap(8)
                            .items_center()
                            .bg(row_bg)
                            .children(|ui| {
                                let mut checked = is_sel;
                                ui.row().w(34).center().children(|ui| {
                                    if ui.checkbox(&mut checked, "").changed() {
                                        toggle_ids.push((row.id.clone(), checked));
                                    }
                                });

                                for col in &visible_cols {
                                    ui.row().w(col.width).items_center().children(|ui| {
                                        match col.key {
                                            "poster" => {
                                                let url = clean_poster_url(
                                                    row.poster_url.as_deref().unwrap_or(""),
                                                );
                                                if url.is_empty() {
                                                    ui.text("—").text_sm().muted();
                                                } else {
                                                    match image_cache.get_or_fetch(&url, waker) {
                                                        ImageEntry::Ready(bmp) => {
                                                            let resp = ui
                                                                .image(&bmp)
                                                                .size(34, 46)
                                                                .alt(&row.title)
                                                                .response();
                                                            if resp.clicked() {
                                                                open_preview = Some((
                                                                    url,
                                                                    row.title.clone(),
                                                                ));
                                                            }
                                                        }
                                                        ImageEntry::Loading => {
                                                            ui.column()
                                                                .size(34, 46)
                                                                .rounded_sm()
                                                                .bg_muted()
                                                                .center()
                                                                .children(|ui| {
                                                                    ui.spinner().size(12);
                                                                });
                                                        }
                                                        ImageEntry::Failed => {
                                                            ui.text("—").text_sm().muted();
                                                        }
                                                    }
                                                }
                                            }
                                            "title" => {
                                                ui.row().w_fill().gap(4).items_center().children(|ui| {
                                                    ui.text(&row.title)
                                                        .text_sm()
                                                        .truncate()
                                                        .w_fill();
                                                    if row.extra_bool("detail_pending") {
                                                        ui.badge("待补").warning();
                                                    }
                                                });
                                            }
                                            "status" => {
                                                if let Some(st) =
                                                    row.perf_state.as_deref().filter(|s| !s.is_empty())
                                                {
                                                    let b = ui.badge(st);
                                                    match st {
                                                        "未演出" | "upcoming" => {
                                                            b.primary();
                                                        }
                                                        "演出中" | "ongoing" => {
                                                            b.success();
                                                        }
                                                        "取消" | "cancelled" => {
                                                            b.danger();
                                                        }
                                                        _ => {}
                                                    }
                                                } else if row.extra_bool("detail_pending") {
                                                    ui.badge("待补详情").warning();
                                                } else {
                                                    ui.text("-").text_sm().muted();
                                                }
                                            }
                                            "url" => {
                                                if let Some(u) =
                                                    row.url.as_deref().filter(|s| !s.is_empty())
                                                {
                                                    if ui
                                                        .button("打开链接 ↗")
                                                        .link()
                                                        .small()
                                                        .clicked()
                                                    {
                                                        *action = ShowsAction::OpenExternal(
                                                            u.to_string(),
                                                        );
                                                    }
                                                } else {
                                                    ui.text("-").text_sm().muted();
                                                }
                                            }
                                            "actions" => {
                                                ui.row().gap(4).items_center().children(|ui| {
                                                    if ui.button("详情").outline().small().clicked() {
                                                        open_detail_row = Some(row.clone());
                                                    }
                                                    if ui.button("编辑").outline().small().clicked() {
                                                        open_edit_row = Some(row.clone());
                                                    }
                                                    if ui.button("删除").danger().small().clicked() {
                                                        open_delete_row = Some(row.clone());
                                                    }
                                                });
                                            }
                                            other => {
                                                let val = self.cell_value(row, other, row_idx + 1);
                                                ui.text(if val.is_empty() { "-" } else { &val })
                                                    .text_sm()
                                                    .truncate();
                                            }
                                        }
                                    });
                                }
                            });
                    });
                }
            });

            if toggle_select_all {
                if all_selected {
                    for r in &self.rows {
                        self.selected_ids.remove(&r.id);
                    }
                } else {
                    for r in &self.rows {
                        self.selected_ids.insert(r.id.clone());
                    }
                }
            }
            for (id, checked) in toggle_ids {
                if checked {
                    self.selected_ids.insert(id);
                } else {
                    self.selected_ids.remove(&id);
                }
            }
            if let Some(row) = open_detail_row {
                self.detail_row = Some(row);
                ui.open_dialog(DIALOG_DETAIL);
            }
            if let Some(row) = open_edit_row {
                self.open_edit_for(&row);
                ui.open_dialog(DIALOG_EDIT);
            }
            if let Some(row) = open_delete_row {
                self.delete_target = Some(row);
                ui.open_dialog(DIALOG_DELETE_SINGLE);
            }
            if let Some((url, title)) = open_preview {
                self.preview_image_url = url;
                self.preview_image_title = title;
                ui.open_dialog(DIALOG_IMAGE_PREVIEW);
            }
        });
    }

    fn render_pagination_bar(&mut self, ui: &mut Ui<'_>, action: &mut ShowsAction) {
        let total_pages = self.total_pages();
        let start_num = if self.total == 0 {
            0
        } else {
            (self.page.saturating_sub(1)) * self.page_size + 1
        };
        let end_num = (self.page * self.page_size).min(self.total);

        ui.card()
            .w_fill()
            .px(16)
            .py(10)
            .children(|ui| {
                ui.row()
                    .w_fill()
                    .justify_between()
                    .items_center()
                    .gap(12)
                    .children(|ui| {
                        ui.row().gap(10).items_center().children(|ui| {
                            ui.text(format!(
                                "当前显示 {start_num}-{end_num} / 共 {} 条记录",
                                self.total
                            ))
                            .text_sm()
                            .muted()
                            .tabular_nums(true);
                            if !self.selected_ids.is_empty() {
                                ui.badge(format!("已选中 {} 项", self.selected_ids.len()))
                                    .primary();
                            }
                        });

                        ui.row().gap(14).items_center().children(|ui| {
                            ui.row().gap(6).items_center().children(|ui| {
                                ui.text("每页条数").text_sm().muted();
                                let sizes = [
                                    (20usize, "20"),
                                    (50usize, "50"),
                                    (100usize, "100"),
                                ];
                                if ui
                                    .select(&mut self.page_size, &sizes)
                                    .small()
                                    .w(74)
                                    .changed()
                                {
                                    self.page = 1;
                                    *action = ShowsAction::FetchShows {
                                        notify_refresh: false,
                                    };
                                }
                            });

                            if ui.pagination(&mut self.page, total_pages).changed() {
                                *action = ShowsAction::FetchShows {
                                    notify_refresh: false,
                                };
                            }
                        });
                    });
            });
    }

    fn render_all_modals(
        &mut self,
        ui: &mut Ui<'_>,
        image_cache: &ImageCache,
        waker: &Waker,
        action: &mut ShowsAction,
    ) {
        if let ModalAction::SaveColumns = render_column_config_sheet(ui, &mut self.columns) {
            *action = ShowsAction::SaveColumnsPrefs;
        }

        match render_export_dialog(ui, self.selected_ids.len(), self.total) {
            ModalAction::ExportSelected => {
                self.pending_export_scope = Some(ExportScope::Selected);
                let fname = format!("演出数据_{}.xlsx", self.export_date_suffix());
                ui.show_file_dialog(
                    EXPORT_XLSX_DIALOG_KEY,
                    FileDialog::save_file()
                        .title("导出演出数据")
                        .file_name(fname)
                        .filter("Excel 工作簿", &["xlsx"]),
                );
            }
            ModalAction::ExportAll => {
                self.pending_export_scope = Some(ExportScope::All);
                let fname = format!("演出数据_{}.xlsx", self.export_date_suffix());
                ui.show_file_dialog(
                    EXPORT_XLSX_DIALOG_KEY,
                    FileDialog::save_file()
                        .title("导出演出数据")
                        .file_name(fname)
                        .filter("Excel 工作簿", &["xlsx"]),
                );
            }
            _ => {}
        }

        let has_active_filter = has_active_clear_filters(&self.applied_filters);
        let has_pending_changes = !self.filters.normalized_eq(&self.applied_filters);
        match render_clear_dialog(
            ui,
            self.selected_ids.len(),
            self.total,
            self.clear_preview.as_ref(),
            has_active_filter,
            has_pending_changes,
            self.clear_preview_loading,
            &self.clear_preview_error,
            self.clearing,
        ) {
            ModalAction::ClearSelected => {
                let ids: Vec<String> = self.selected_ids.iter().cloned().collect();
                match build_selected_delete_payload(&ids) {
                    Ok(payload) => {
                        self.clearing = true;
                        *action = ShowsAction::ExecuteClear(payload);
                    }
                    Err(e) => *action = ShowsAction::ToastError(e),
                }
            }
            ModalAction::ClearFiltered => {
                if let Some(payload) = self.confirmed_clear_payload.clone() {
                    self.clearing = true;
                    *action = ShowsAction::ExecuteClear(payload);
                } else {
                    *action = ShowsAction::ToastError(
                        "清除失败：缺少已确认的筛选条件快照".to_string(),
                    );
                }
            }
            ModalAction::ClearAll => {
                self.clearing = true;
                *action = ShowsAction::ExecuteClear(json!({ "scope": "all" }));
            }
            _ => {}
        }

        if let ModalAction::ConfirmSingleDelete =
            render_single_delete_dialog(ui, self.delete_target.as_ref(), self.deleting_row)
            && let Some(row) = &self.delete_target
        {
            match build_selected_delete_payload(std::slice::from_ref(&row.id)) {
                Ok(payload) => {
                    self.deleting_row = true;
                    *action = ShowsAction::DeleteSingleShow {
                        id: row.id.clone(),
                        payload,
                    };
                }
                Err(e) => *action = ShowsAction::ToastError(e),
            }
        }

        match render_show_detail_sheet(ui, self.detail_row.as_ref(), image_cache, waker) {
            ModalAction::OpenPreview { url, title } => {
                self.preview_image_url = url;
                self.preview_image_title = title;
                ui.open_dialog(DIALOG_IMAGE_PREVIEW);
            }
            ModalAction::OpenExternal(url) => {
                *action = ShowsAction::OpenExternal(url);
            }
            _ => {}
        }

        if let ModalAction::SaveEdit =
            render_show_edit_sheet(ui, &mut self.edit_form, self.saving_edit)
        {
            match build_show_patch(&self.edit_form) {
                Ok(patch) => {
                    self.saving_edit = true;
                    *action = ShowsAction::SaveShowEdit {
                        id: self.edit_form.id.clone(),
                        patch,
                    };
                }
                Err(err) => {
                    *action = ShowsAction::ToastError(err);
                }
            }
        }

        render_image_preview_sheet(
            ui,
            &self.preview_image_url,
            &self.preview_image_title,
            image_cache,
            waker,
        );
    }
}

fn parse_row_time(raw: Option<&str>) -> Option<NaiveDateTime> {
    let t = raw?.trim();
    if t.is_empty() {
        return None;
    }
    for fmt in [
        "%Y-%m-%dT%H:%M:%S%.f",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%dT%H:%M",
    ] {
        if let Ok(dt) = NaiveDateTime::parse_from_str(t, fmt) {
            return Some(dt);
        }
    }
    if let Ok(d) = NaiveDate::parse_from_str(&t[..t.len().min(10)], "%Y-%m-%d") {
        return d.and_hms_opt(0, 0, 0);
    }
    None
}
