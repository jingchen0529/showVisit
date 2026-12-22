//! 数据查询页的 7 个弹窗与侧滑面板（列设置 / 导出 / 批量清除 / 详情 / 编辑 / 单条删除 / 海报预览）。

use cpui::{IconName, Ui, Waker};

use crate::domain::show_mutations::EditShowForm;
use crate::domain::source_catalog::{
    clean_poster_url, clean_text, format_performers, format_price_ladder, format_show_time,
    format_utc_to_local, normalize_title, other_channel_offers, parse_price_chips,
    source_label_owned, ticket_view,
};
use crate::image_cache::{ImageCache, ImageEntry};
use crate::models::{ClearPreviewResponse, ShowItem};

pub const DIALOG_COLUMNS: &str = "shows-columns";
pub const DIALOG_EXPORT: &str = "shows-export";
pub const DIALOG_CLEAR: &str = "shows-clear";
pub const DIALOG_DETAIL: &str = "shows-detail";
pub const DIALOG_EDIT: &str = "shows-edit";
pub const DIALOG_DELETE_SINGLE: &str = "shows-delete-single";
pub const DIALOG_IMAGE_PREVIEW: &str = "shows-image-preview";

#[derive(Debug, Clone)]
pub struct TableColumnDef {
    pub key: &'static str,
    pub title: &'static str,
    pub width: f32,
    pub visible: bool,
    pub default_visible: bool,
}

pub fn default_columns() -> Vec<TableColumnDef> {
    vec![
        col("id", "id", 150.0, true),
        col("seq", "序号", 64.0, true),
        col("poster", "海报", 68.0, true),
        col("city", "城市", 72.0, true),
        col("venue_name", "原始剧场", 160.0, true),
        col("norm_venue", "规范剧场", 140.0, true),
        col("venue_complex", "场馆综合体", 130.0, true),
        col("venue_seats", "场馆座位数", 96.0, true),
        col("district", "所在区", 86.0, true),
        col("venue_type", "场馆类型（新标准）", 130.0, true),
        col("area_code", "区号", 68.0, true),
        col("yanyi_cluster", "演艺集聚区", 110.0, true),
        col("title", "原名称", 260.0, true),
        col("norm_title", "规范剧目名称", 180.0, true),
        col("start_time", "演出时间", 145.0, true),
        col("year", "年份", 64.0, true),
        col("month", "月份", 56.0, true),
        col("quarter", "季度", 56.0, true),
        col("day", "日", 52.0, true),
        col("weekday", "星期", 74.0, true),
        col("holiday", "节假日", 84.0, true),
        col("troupe", "演出团体", 140.0, true),
        col("group_city", "团体城市", 86.0, true),
        col("hk_mo_tw", "港澳台", 74.0, true),
        col("organizer", "主办方名称", 140.0, true),
        col("organizer_city", "主办方城市", 86.0, true),
        col("category", "演出大类", 104.0, true),
        col("subcategory", "演出二级分类", 116.0, true),
        col("sub_sub_category", "演出三级分类", 116.0, true),
        col("yanyi_capital_cat", "演艺之都分类", 116.0, true),
        col("cat_order", "类型顺序", 86.0, true),
        col("session_count", "场次", 64.0, true),
        col("status", "状态", 92.0, true),
        col("troupe_attr", "院团属性", 96.0, true),
        col("performers", "演员", 145.0, true),
        col("price", "票价档", 170.0, true),
        col("url", "url", 200.0, true),
        col("crawled_at", "采集日期", 145.0, false),
        col("last_confirmed_at", "最近确认时间", 145.0, false),
        col("actions", "操作", 186.0, true),
    ]
}

fn col(key: &'static str, title: &'static str, width: f32, default_visible: bool) -> TableColumnDef {
    TableColumnDef {
        key,
        title,
        width,
        visible: default_visible,
        default_visible,
    }
}

pub enum ModalAction {
    None,
    SaveColumns,
    ExportSelected,
    ExportAll,
    ClearSelected,
    ClearFiltered,
    ClearAll,
    SaveEdit,
    ConfirmSingleDelete,
    OpenPreview { url: String, title: String },
    OpenExternal(String),
}

pub fn render_column_config_sheet(ui: &mut Ui<'_>, columns: &mut [TableColumnDef]) -> ModalAction {
    let mut action = ModalAction::None;
    let visible_count = columns.iter().filter(|c| c.visible).count();
    let total_count = columns.len();

    ui.sheet(DIALOG_COLUMNS)
        .title(format!("列显示与隐藏设置（{visible_count}/{total_count}）"))
        .description("勾选决定表格是否展示该数据列，保存后自动记忆配置。")
        .size(560.0)
        .children(|ui| {
            ui.row().w_fill().gap(8).children(|ui| {
                if ui.button("全选所有字段").outline().small().clicked() {
                    for c in columns.iter_mut() {
                        c.visible = true;
                    }
                }
                if ui.button("反选").outline().small().clicked() {
                    for c in columns.iter_mut() {
                        c.visible = !c.visible;
                    }
                }
                if ui.button("重置默认").ghost().small().clicked() {
                    for c in columns.iter_mut() {
                        c.visible = c.default_visible;
                    }
                }
            });

            ui.scroll().fill().pr(4).children(|ui| {
                ui.grid_cols(2).w_fill().gap(8).children(|ui| {
                    for c in columns.iter_mut() {
                        ui.row()
                            .w_fill()
                            .p(8)
                            .rounded_md()
                            .bordered()
                            .items_center()
                            .children(|ui| {
                                ui.checkbox(&mut c.visible, format!("{} ({})", c.title, c.key));
                            });
                    }
                });
            });

            ui.separator();
            ui.row().w_fill().justify_between().items_center().children(|ui| {
                ui.text(format!("已有 {visible_count} 个字段生效"))
                    .text_sm()
                    .muted();
                ui.row().gap(8).children(|ui| {
                    if ui.button("关闭").outline().small().clicked() {
                        ui.close_dialog(DIALOG_COLUMNS);
                    }
                    if ui.button("保存配置").primary().small().clicked() {
                        action = ModalAction::SaveColumns;
                        ui.close_dialog(DIALOG_COLUMNS);
                    }
                });
            });
        });

    action
}

pub fn render_export_dialog(
    ui: &mut Ui<'_>,
    selected_count: usize,
    total: usize,
) -> ModalAction {
    let mut action = ModalAction::None;
    ui.dialog(DIALOG_EXPORT)
        .title("数据导出确认")
        .children(|ui| {
            ui.column().w_fill().gap(14).children(|ui| {
                if selected_count > 0 {
                    ui.text(format!(
                        "您当前勾选了 {selected_count} 条记录，符合筛选条件的记录共 {total} 条。请选择导出的范围："
                    ));
                } else {
                    ui.text(format!(
                        "符合当前筛选条件的演出数据共 {total} 条，确认生成导出 Excel (.xlsx) 文件吗？"
                    ));
                }
                ui.separator();
                ui.row().w_fill().justify_between().gap(8).children(|ui| {
                    if ui.button("取消").outline().small().clicked() {
                        ui.close_dialog(DIALOG_EXPORT);
                    }
                    ui.row().gap(8).children(|ui| {
                        if selected_count > 0
                            && ui
                                .button(format!("导出勾选的 {selected_count} 条"))
                                .primary()
                                .small()
                                .clicked()
                        {
                            action = ModalAction::ExportSelected;
                            ui.close_dialog(DIALOG_EXPORT);
                        }
                        if ui
                            .button(format!("导出全部 {total} 条"))
                            .outline()
                            .small()
                            .clicked()
                        {
                            action = ModalAction::ExportAll;
                            ui.close_dialog(DIALOG_EXPORT);
                        }
                    });
                });
            });
        });
    action
}

#[allow(clippy::too_many_arguments)]
pub fn render_clear_dialog(
    ui: &mut Ui<'_>,
    selected_count: usize,
    total: usize,
    preview: Option<&ClearPreviewResponse>,
    has_active_filter: bool,
    has_pending_changes: bool,
    preview_loading: bool,
    preview_error: &str,
    clearing: bool,
) -> ModalAction {
    let mut action = ModalAction::None;
    let effective_events = preview.map(|p| p.events).unwrap_or(total);
    let effective_channels = preview.map(|p| p.channel_rows).unwrap_or(effective_events);
    let cross_channel = effective_channels > effective_events;
    let can_clear_filtered =
        !clearing && !preview_loading && preview_error.is_empty() && has_active_filter && effective_channels > 0;

    let filtered_btn_label = if preview_loading {
        "正在计算清除范围…".to_string()
    } else if !has_active_filter {
        "清除筛选（无有效条件）".to_string()
    } else if cross_channel {
        format!("清除筛选 {effective_events} 场（{effective_channels} 条渠道）")
    } else {
        format!("清除筛选 {effective_events} 场")
    };

    ui.dialog(DIALOG_CLEAR)
        .title("批量清除数据确认")
        .children(|ui| {
            ui.column().w_fill().gap(12).children(|ui| {
                if preview_loading {
                    ui.row().gap(8).items_center().children(|ui| {
                        ui.spinner().size(14);
                        ui.text("正在核对本次操作实际影响的演出场次与渠道记录数…")
                            .text_sm()
                            .muted();
                    });
                } else if !preview_error.is_empty() {
                    ui.alert(format!(
                        "无法计算筛选清除范围：{preview_error}。为避免误删，已禁用「清除筛选」。"
                    ))
                    .warning();
                } else {
                    if selected_count > 0 {
                        ui.text(format!("您当前勾选了 {selected_count} 条记录。"))
                            .font_semibold();
                    }
                    if has_active_filter {
                        let raw_hint = preview
                            .map(|p| format!("（连带删除 {} 条原始记录）", p.raw_items))
                            .unwrap_or_default();
                        ui.text(format!(
                            "确定清除筛选结果？共 {effective_events} 场演出，涉及 {effective_channels} 条渠道记录{raw_hint}。"
                        ));
                        if cross_channel {
                            let danger = ui.theme().danger;
                            ui.text("本次操作将同时删除跨渠道关联数据。")
                                .text_sm()
                                .text_color(danger);
                        }
                    } else {
                        ui.text("当前未设置有效筛选条件；如需清空全库，请使用「清除全部」。")
                            .text_sm()
                            .muted();
                    }
                }

                if has_pending_changes {
                    ui.alert("筛选栏中存在尚未点击「筛选」生效的输入改动；本次「清除筛选」仅针对当前列表中已生效的筛选结果执行，不会扩大删除范围。")
                        .warning();
                }

                ui.alert("清除操作会直接连带删除对应的数据库原始记录，此操作不可撤销！清除后需重新在「数据采集」页获取数据。")
                    .danger();

                ui.separator();
                ui.flow().w_fill().gap(8).children(|ui| {
                    if ui.button("取消").outline().small().clicked() {
                        ui.close_dialog(DIALOG_CLEAR);
                    }
                    if selected_count > 0
                        && ui
                            .button(format!("清除勾选 {selected_count} 条"))
                            .danger()
                            .small()
                            .disabled(clearing)
                            .clicked()
                    {
                        action = ModalAction::ClearSelected;
                        ui.close_dialog(DIALOG_CLEAR);
                    }
                    if ui
                        .button(&filtered_btn_label)
                        .outline()
                        .small()
                        .disabled(!can_clear_filtered)
                        .clicked()
                    {
                        action = ModalAction::ClearFiltered;
                        ui.close_dialog(DIALOG_CLEAR);
                    }
                    if ui
                        .button("清除全部")
                        .danger()
                        .small()
                        .disabled(clearing)
                        .clicked()
                    {
                        action = ModalAction::ClearAll;
                        ui.close_dialog(DIALOG_CLEAR);
                    }
                });
            });
        });
    action
}

pub fn render_single_delete_dialog(
    ui: &mut Ui<'_>,
    target: Option<&ShowItem>,
    deleting: bool,
) -> ModalAction {
    let mut action = ModalAction::None;
    ui.dialog(DIALOG_DELETE_SINGLE)
        .title("确认删除该条演出记录？")
        .children(|ui| {
            ui.column().w_fill().gap(12).children(|ui| {
                ui.text("您即将彻底删除演出项目：");
                if let Some(row) = target {
                    ui.alert(&row.title).danger();
                }
                ui.text("此删除操作属于二次确认保护，删除后该记录将直接从列表移除。")
                    .text_sm()
                    .muted();
                ui.separator();
                ui.row().w_fill().justify_end().gap(8).children(|ui| {
                    if ui.button("取消").outline().small().clicked() {
                        ui.close_dialog(DIALOG_DELETE_SINGLE);
                    }
                    if ui
                        .button(if deleting { "删除中…" } else { "确认删除" })
                        .danger()
                        .small()
                        .disabled(deleting)
                        .clicked()
                    {
                        action = ModalAction::ConfirmSingleDelete;
                    }
                });
            });
        });
    action
}

pub fn render_show_detail_sheet(
    ui: &mut Ui<'_>,
    row: Option<&ShowItem>,
    image_cache: &ImageCache,
    waker: &Waker,
) -> ModalAction {
    let mut action = ModalAction::None;
    let source_text = row
        .map(|r| source_label_owned(&r.source))
        .unwrap_or_else(|| "未知来源".to_string());

    ui.sheet(DIALOG_DETAIL)
        .title("演出详情页")
        .description(format!("数据源：{source_text}"))
        .size(760.0)
        .children(|ui| {
            let Some(row) = row else {
                ui.text("暂无详情数据").muted();
                return;
            };

            let title = clean_text(&row.title);
            let norm_title = clean_text(&normalize_title(&row.title));
            let city = clean_text(
                row.venue
                    .as_ref()
                    .and_then(|v| v.city.as_deref())
                    .unwrap_or(""),
            );
            let venue_name = clean_text(
                row.venue
                    .as_ref()
                    .and_then(|v| v.name.as_deref())
                    .unwrap_or(""),
            );
            let venue_addr = clean_text(
                row.venue
                    .as_ref()
                    .and_then(|v| v.address.as_deref())
                    .unwrap_or(""),
            );
            let norm_venue = {
                let nv = clean_text(&row.extra_str("norm_venue"));
                if nv.is_empty() { venue_name.clone() } else { nv }
            };
            let poster = clean_poster_url(row.poster_url.as_deref().unwrap_or(""));

            ui.scroll().fill().pr(6).gap(16).children(|ui| {
                // Top two-column block: left poster + right info
                ui.row().w_fill().gap(18).items_start().children(|ui| {
                    // Left poster column
                    ui.column().w(200).gap(8).items_center().children(|ui| {
                        if !poster.is_empty() {
                            match image_cache.get_or_fetch(&poster, waker) {
                                ImageEntry::Ready(bmp) => {
                                    let resp = ui
                                        .image(&bmp)
                                        .size(200, 276)
                                        .alt(&title)
                                        .response();
                                    if resp.clicked() {
                                        action = ModalAction::OpenPreview {
                                            url: poster.clone(),
                                            title: title.clone(),
                                        };
                                    }
                                }
                                ImageEntry::Loading => {
                                    ui.column()
                                        .size(200, 276)
                                        .rounded_md()
                                        .bg_muted()
                                        .bordered()
                                        .center()
                                        .children(|ui| {
                                            ui.spinner().size(20);
                                        });
                                }
                                ImageEntry::Failed => {
                                    ui.column()
                                        .size(200, 276)
                                        .rounded_md()
                                        .bg_muted()
                                        .bordered()
                                        .center()
                                        .children(|ui| {
                                            ui.text("海报加载失败").text_sm().muted();
                                        });
                                }
                            }
                        } else {
                            ui.column()
                                .size(200, 276)
                                .rounded_md()
                                .bg_muted()
                                .bordered()
                                .center()
                                .children(|ui| {
                                    let muted = ui.theme().muted_foreground;
                                    ui.icon(IconName::Image).size(28).text_color(muted);
                                    ui.text("暂无海报").text_sm().muted();
                                });
                        }

                        if let Some(url) = row.url.as_deref().filter(|u| !u.is_empty())
                            && ui
                                .button("前往原始售票页面")
                                .icon(IconName::ExternalLink)
                                .link()
                                .small()
                                .clicked()
                        {
                            action = ModalAction::OpenExternal(url.to_string());
                        }
                    });

                    // Right details panel
                    ui.column().w_fill().gap(10).children(|ui| {
                        ui.row().w_fill().gap(8).items_center().children(|ui| {
                            if let Some(st) = row.perf_state.as_deref().filter(|s| !s.is_empty()) {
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
                            }
                            ui.heading(format!(
                                "【{}】{}",
                                if city.is_empty() { "-" } else { &city },
                                if norm_title.is_empty() {
                                    &title
                                } else {
                                    &norm_title
                                }
                            ))
                            .w_fill();
                        });
                        if !title.is_empty() && title != norm_title {
                            ui.text(format!("原名称：{title}")).text_sm().muted();
                        }

                        ui.column().w_fill().gap(4).children(|ui| {
                            let start = format_show_time(row.start_time.as_deref());
                            ui.text(format!(
                                "时间：{}",
                                if start.is_empty() { "暂无时间" } else { &start }
                            ))
                            .font_medium();
                            if let Some(end) = row.end_time.as_deref().filter(|s| !s.is_empty()) {
                                ui.text(format!("结束：{}", format_show_time(Some(end))))
                                    .font_medium();
                            }
                            let venue_display = [city.as_str(), norm_venue.as_str()]
                                .into_iter()
                                .filter(|s| !s.is_empty())
                                .collect::<Vec<_>>()
                                .join(" | ");
                            ui.text(format!(
                                "场馆：{}",
                                if venue_display.is_empty() {
                                    "剧场"
                                } else {
                                    &venue_display
                                }
                            ));
                            if !venue_addr.is_empty() {
                                ui.text(format!("地址：{venue_addr}")).text_sm().muted();
                            }
                            let contact = row.extra_str("venue_contact");
                            if !contact.is_empty() {
                                ui.text(format!("联系：{contact}")).text_sm().muted();
                            }
                            if let Some(v) = &row.venue
                                && let (Some(lat), Some(lng)) = (v.lat, v.lng)
                            {
                                ui.text(format!("坐标：{lat}, {lng}"))
                                    .mono()
                                    .text_sm()
                                    .muted();
                            }
                            ui.text("场次时间均为演出当地时间").text_sm().muted();
                        });

                        // Price chips
                        ui.column().w_fill().gap(6).children(|ui| {
                            ui.text("票档").text_sm().font_semibold().muted();
                            let ladder = format_price_ladder(row);
                            let chips = parse_price_chips(&ladder);
                            ui.flow().w_fill().gap(6).children(|ui| {
                                for chip in chips {
                                    let label = if chip.tag.is_empty() {
                                        chip.text
                                    } else {
                                        format!("{} ({})", chip.text, chip.tag)
                                    };
                                    let b = ui.badge(label);
                                    if chip.is_hui {
                                        b.primary();
                                    } else if chip.is_soldout {
                                        b.warning();
                                    }
                                }
                            });
                        });
                    });
                });

                // Ticket sessions details
                let ticket_sessions: Vec<_> = row
                    .sessions
                    .iter()
                    .filter(|s| !s.ticket_tiers.is_empty())
                    .collect();
                if !ticket_sessions.is_empty() {
                    ui.separator();
                    ui.column().w_fill().gap(8).children(|ui| {
                        ui.text("场次票档详情").font_semibold();
                        ui.text("票面金额可能包含已售罄、学生或优惠票档；套票金额为整套价格。可售资格与最终结算价以原始售票页面为准。")
                            .text_sm()
                            .muted();
                        for session in ticket_sessions {
                            ui.column()
                                .w_fill()
                                .p(10)
                                .gap(6)
                                .rounded_md()
                                .bordered()
                                .children(|ui| {
                                    if let Some(st) = session.start_time.as_deref() {
                                        ui.text(format_show_time(Some(st)))
                                            .text_sm()
                                            .font_semibold();
                                    }
                                    for tier in &session.ticket_tiers {
                                        let tv = ticket_view(tier);
                                        ui.column()
                                            .w_fill()
                                            .p(8)
                                            .gap(2)
                                            .rounded_sm()
                                            .bg_muted()
                                            .children(|ui| {
                                                let name = tier.name.as_deref().unwrap_or("票档");
                                                ui.text(format!("{name} · {}", tv.price_label))
                                                    .text_sm()
                                                    .font_semibold();
                                                let mut meta = vec![
                                                    tv.status_label.to_string(),
                                                    tv.kind_label.to_string(),
                                                ];
                                                if !tv.count_label.is_empty() {
                                                    meta.push(tv.count_label);
                                                }
                                                ui.text(meta.join(" · ")).text_sm().muted();
                                                if let Some(orig) = tier.original_price {
                                                    ui.text(format!("原票面金额：{orig} 元"))
                                                        .text_sm()
                                                        .muted();
                                                }
                                                if let Some(s) = tier.sale_start_time.as_deref() {
                                                    ui.text(format!(
                                                        "开售：{}",
                                                        format_show_time(Some(s))
                                                    ))
                                                    .text_sm()
                                                    .muted();
                                                }
                                                if let Some(e) = tier.sale_end_time.as_deref() {
                                                    ui.text(format!(
                                                        "停售：{}",
                                                        format_show_time(Some(e))
                                                    ))
                                                    .text_sm()
                                                    .muted();
                                                }
                                                if let Some(ins) =
                                                    tier.instruction.as_deref().filter(|s| !s.is_empty())
                                                {
                                                    ui.text(format!("说明：{ins}"))
                                                        .text_sm()
                                                        .muted();
                                                }
                                            });
                                    }
                                });
                        }
                    });
                }

                // Other channel offers
                let other_offers = other_channel_offers(row);
                if !other_offers.is_empty() {
                    ui.separator();
                    ui.column().w_fill().gap(8).children(|ui| {
                        ui.text(format!("同场其他渠道（{}）", other_offers.len()))
                            .font_semibold();
                        ui.text("各渠道独立保留票价与售票状态，更新时间可能不同。")
                            .text_sm()
                            .muted();
                        for offer in other_offers {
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
                                        .children(|ui| {
                                            ui.text(source_label_owned(&offer.source))
                                                .font_semibold();
                                            if let Some(u) = offer.url.as_deref().filter(|s| !s.is_empty())
                                                && ui
                                                    .button("查看该渠道售票页 ↗")
                                                    .link()
                                                    .small()
                                                    .clicked()
                                            {
                                                action = ModalAction::OpenExternal(u.to_string());
                                            }
                                        });
                                    let ts = offer
                                        .last_confirmed_at
                                        .as_deref()
                                        .or(offer.crawled_at.as_deref());
                                    if ts.is_some() {
                                        ui.text(format!(
                                            "最近确认：{}",
                                            format_utc_to_local(ts)
                                        ))
                                        .text_sm()
                                        .muted();
                                    }
                                    if offer.sessions.is_empty() {
                                        ui.text("该渠道尚未获取场次票档。").text_sm().muted();
                                    } else {
                                        for s in &offer.sessions {
                                            let st = format_show_time(s.start_time.as_deref());
                                            ui.text(if !st.is_empty() {
                                                st
                                            } else {
                                                s.name
                                                    .clone()
                                                    .unwrap_or_else(|| "场次时间待确认".to_string())
                                            })
                                            .text_sm()
                                            .font_medium();
                                            for t in &s.ticket_tiers {
                                                let tv = ticket_view(t);
                                                ui.text(format!(
                                                    "• {} — {} ({} / {})",
                                                    t.name.as_deref().unwrap_or("票档"),
                                                    tv.price_label,
                                                    tv.status_label,
                                                    tv.kind_label
                                                ))
                                                .text_sm()
                                                .muted();
                                            }
                                        }
                                    }
                                });
                        }
                    });
                }

                // Archive metadata
                ui.separator();
                ui.column().w_fill().gap(8).children(|ui| {
                    ui.row().w_fill().justify_between().children(|ui| {
                        ui.text("演出项目详细档案参数").font_semibold();
                        ui.text(format!("编号：{}", row.id)).mono().text_sm().muted();
                    });
                    let troupe = {
                        let t = clean_text(&row.extra_str("troupe"));
                        if !t.is_empty() {
                            t
                        } else {
                            row.artists.first().cloned().unwrap_or_default()
                        }
                    };
                    let performers = clean_text(&format_performers(row));
                    let organizer = clean_text(&row.extra_str("organizer"));
                    let session_count = if !row.sessions.is_empty() {
                        row.sessions.len().to_string()
                    } else {
                        let sc = row.extra_str("session_count");
                        if sc.is_empty() { "1".to_string() } else { sc }
                    };

                    ui.description_list().children(|list| {
                        list.item("演出大类")
                            .text(row.category.as_deref().filter(|s| !s.is_empty()).unwrap_or("未分类"));
                        list.item("二级分类").text(or_dash(&clean_text(&row.extra_str("subcategory"))));
                        list.item("演出团体").text(or_dash(&troupe));
                        list.item("团体城市").text(or_dash(&clean_text(&row.extra_str("group_city"))));
                        list.item("主办城市").text(or_dash(&clean_text(&row.extra_str("organizer_city"))));
                        list.item("院团属性").text(or_dash(&clean_text(&row.extra_str("troupe_attr"))));
                        list.item("港澳台属性").text(or_dash(&clean_text(&row.extra_str("hk_mo_tw"))));
                        list.item("总场次数").text(format!("{session_count} 场"));
                        list.item("节假日").text(row.holiday.as_deref().filter(|s| !s.is_empty()).unwrap_or("无"));
                        list.item("主办单位").text(or_dash(&organizer));
                        list.item("主要演员").text(or_dash(&performers));
                    });
                });

                // Description
                if let Some(desc) = row.description.as_deref().filter(|s| !s.trim().is_empty()) {
                    ui.column()
                        .w_fill()
                        .p(12)
                        .gap(6)
                        .rounded_md()
                        .bg_muted()
                        .bordered()
                        .children(|ui| {
                            ui.text("项目说明").text_sm().font_semibold().muted();
                            ui.text(desc).text_sm().selectable();
                        });
                }

                // Showstart pictures
                let pictures: Vec<String> = row
                    .extra_string_list("pictures")
                    .into_iter()
                    .map(|u| clean_poster_url(&u))
                    .filter(|u| !u.is_empty())
                    .collect();
                if !pictures.is_empty() {
                    ui.column().w_fill().gap(8).children(|ui| {
                        ui.text("现场图片").text_sm().font_semibold().muted();
                        ui.flow().w_fill().gap(8).children(|ui| {
                            for (idx, pic) in pictures.iter().enumerate() {
                                if let ImageEntry::Ready(bmp) =
                                    image_cache.get_or_fetch(pic, waker)
                                {
                                    let resp = ui.image(&bmp).size(120, 84).response();
                                    if resp.clicked() {
                                        action = ModalAction::OpenPreview {
                                            url: pic.clone(),
                                            title: format!("{title} 图片 {}", idx + 1),
                                        };
                                    }
                                }
                            }
                        });
                    });
                }
            });

            ui.separator();
            ui.row().w_fill().justify_between().items_center().children(|ui| {
                ui.text(format!("数据源：{source_text}")).text_sm().muted();
                if ui.button("关闭窗口").outline().small().clicked() {
                    ui.close_dialog(DIALOG_DETAIL);
                }
            });
        });

    action
}

pub fn render_show_edit_sheet(
    ui: &mut Ui<'_>,
    form: &mut EditShowForm,
    saving: bool,
) -> ModalAction {
    let mut action = ModalAction::None;

    ui.sheet(DIALOG_EDIT)
        .title(format!("全量演出数据编辑 (ID: {})", form.id))
        .description("与表格全量字段对齐，修改后点击底部保存生效。")
        .size(640.0)
        .children(|ui| {
            ui.scroll().fill().pr(6).gap(10).children(|ui| {
                edit_field(ui, "原项目名称", &mut form.title, "输入原项目名称...", false);
                edit_field(ui, "规范剧目名称", &mut form.norm_title, "输入规范剧目名称...", false);
                ui.grid_cols(2).w_fill().gap(10).children(|ui| {
                    edit_field(ui, "城市", &mut form.city, "输入城市...", false);
                    edit_field(ui, "所在区", &mut form.district, "输入所在行政区...", false);
                    edit_field(ui, "原始剧场", &mut form.venue_name, "输入原始剧场名称...", false);
                    edit_field(ui, "规范剧场", &mut form.norm_venue, "输入规范剧场名称...", false);
                    edit_field(ui, "场馆综合体", &mut form.venue_complex, "输入场馆综合体...", false);
                    edit_field(ui, "场馆座位数", &mut form.venue_seats, "输入场馆座位数...", false);
                    edit_field(ui, "场馆类型（新标准）", &mut form.venue_type, "输入场馆类型...", false);
                    edit_field(ui, "区号", &mut form.area_code, "输入区号...", false);
                    edit_field(ui, "演艺集聚区", &mut form.yanyi_cluster, "输入演艺集聚区...", false);
                    edit_field(ui, "演出时间", &mut form.start_time, "YYYY-MM-DD HH:mm...", true);
                    edit_field(ui, "演出大类", &mut form.category, "输入演出大类...", false);
                    edit_field(ui, "演出二级分类", &mut form.subcategory, "输入二级分类...", false);
                    edit_field(ui, "演出三级分类", &mut form.sub_sub_category, "输入三级分类...", false);
                    edit_field(ui, "演艺之都分类", &mut form.yanyi_capital_cat, "输入演艺之都分类...", false);
                    edit_field(ui, "类型顺序", &mut form.cat_order, "输入类型顺序...", false);
                    edit_field(ui, "演出团体", &mut form.troupe, "输入演出团体...", false);
                    edit_field(ui, "团体城市", &mut form.group_city, "输入团体城市...", false);
                    edit_field(ui, "院团属性", &mut form.troupe_attr, "输入院团属性...", false);
                    edit_field(ui, "港澳台", &mut form.hk_mo_tw, "输入港澳台属性...", false);
                    edit_field(ui, "主办方城市", &mut form.organizer_city, "输入主办方城市...", false);
                });
                ui.flow().w_fill().gap(6).items_center().children(|ui| {
                    ui.text("自动派生：").text_sm().muted();
                    if !form.year.is_empty() {
                        ui.badge(format!(
                            "{}年 {}月 {} {}日 {}",
                            form.year, form.month, form.quarter, form.day, form.weekday
                        ));
                    }
                    if !form.holiday.is_empty() {
                        ui.badge(format!("节假日: {}", form.holiday));
                    }
                    if !form.session_count.is_empty() {
                        ui.badge(format!("场次: {}", form.session_count));
                    }
                });
                edit_field(ui, "出品/主办方名称", &mut form.organizer, "输入主办方名称...", false);
                edit_field(ui, "演员/演职人员（逗号分隔）", &mut form.performers, "输入主要演员/艺人...", false);
                ui.grid_cols(2).w_fill().gap(10).children(|ui| {
                    edit_field(ui, "最低票价", &mut form.min_price, "数字或留空", true);
                    edit_field(ui, "最高票价", &mut form.max_price, "数字或留空", true);
                });
                edit_field(ui, "票价档位", &mut form.price_raw, "例如: 120|280|680", true);
                edit_field(ui, "项目详情链接", &mut form.url, "https://...", true);
            });

            ui.separator();
            ui.row().w_fill().justify_between().items_center().children(|ui| {
                ui.text("修改直接作用于当前条目数据").text_sm().muted();
                ui.row().gap(8).children(|ui| {
                    if ui.button("取消").outline().small().clicked() {
                        ui.close_dialog(DIALOG_EDIT);
                    }
                    if ui
                        .button(if saving { "保存中…" } else { "保存全量变更" })
                        .primary()
                        .small()
                        .disabled(saving)
                        .clicked()
                    {
                        action = ModalAction::SaveEdit;
                    }
                });
            });
        });

    action
}

pub fn render_image_preview_sheet(
    ui: &mut Ui<'_>,
    url: &str,
    title: &str,
    image_cache: &ImageCache,
    waker: &Waker,
) {
    ui.sheet(DIALOG_IMAGE_PREVIEW)
        .title(if title.is_empty() { "海报预览" } else { title })
        .size(560.0)
        .children(|ui| {
            ui.column().fill().center().gap(12).children(|ui| {
                if !url.is_empty() {
                    match image_cache.get_or_fetch(url, waker) {
                        ImageEntry::Ready(bmp) => {
                            let (bw, bh) = bmp.size();
                            let max_w = 480.0_f32;
                            let max_h = 620.0_f32;
                            let scale = (max_w / bw.max(1) as f32)
                                .min(max_h / bh.max(1) as f32)
                                .min(1.0);
                            let dw = (bw as f32 * scale).max(60.0);
                            let dh = (bh as f32 * scale).max(60.0);
                            ui.image(&bmp).size(dw, dh).alt(title);
                        }
                        ImageEntry::Loading => {
                            ui.spinner().size(28);
                            ui.text("正在加载高清海报…").text_sm().muted();
                        }
                        ImageEntry::Failed => {
                            ui.text("海报图片加载失败").text_sm().muted();
                        }
                    }
                }
                if ui.button("关闭").outline().small().clicked() {
                    ui.close_dialog(DIALOG_IMAGE_PREVIEW);
                }
            });
        });
}

fn edit_field(ui: &mut Ui<'_>, label: &str, value: &mut String, placeholder: &str, mono: bool) {
    ui.field(label).children(|ui| {
        let inp = ui
            .text_input(value)
            .placeholder(placeholder)
            .small()
            .w_fill();
        if mono {
            inp.mono();
        }
    });
}

fn or_dash(s: &str) -> &str {
    if s.trim().is_empty() { "-" } else { s }
}
