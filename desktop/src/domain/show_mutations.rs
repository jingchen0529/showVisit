//! 演出筛选快照、日期快捷区间、编辑补丁与删除 payload 构造（与原 showMutations.js 对齐）。

use chrono::{Datelike, Days, Local, Months, NaiveDate};
use serde_json::{Map, Value, json};

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ShowFilters {
    pub keyword: String,
    pub source: String,
    pub city: String,
    pub category: String,
    pub status: String,
    pub date_from: String,
    pub date_to: String,
    pub confirmed_from: String,
    pub confirmed_to: String,
    pub detail_pending_only: bool,
}

impl ShowFilters {
    pub fn default_today() -> Self {
        let today = today_string();
        Self {
            keyword: String::new(),
            source: "all".to_string(),
            city: "all".to_string(),
            category: "all".to_string(),
            status: "all".to_string(),
            date_from: today.clone(),
            date_to: today,
            confirmed_from: String::new(),
            confirmed_to: String::new(),
            detail_pending_only: false,
        }
    }

    pub fn normalized_eq(&self, other: &Self) -> bool {
        self.keyword.trim() == other.keyword.trim()
            && self.source == other.source
            && self.city == other.city
            && self.category == other.category
            && self.status == other.status
            && self.date_from == other.date_from
            && self.date_to == other.date_to
            && self.confirmed_from == other.confirmed_from
            && self.confirmed_to == other.confirmed_to
            && self.detail_pending_only == other.detail_pending_only
    }
}

pub fn today_date() -> NaiveDate {
    Local::now().date_naive()
}

pub fn today_string() -> String {
    today_date().format("%Y-%m-%d").to_string()
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct DatePreset {
    pub key: &'static str,
    pub label: &'static str,
    pub days: Option<u64>,
    pub months: Option<u32>,
}

pub const DATE_PRESETS: &[DatePreset] = &[
    DatePreset { key: "today", label: "今天", days: Some(1), months: None },
    DatePreset { key: "7d", label: "近 7 天", days: Some(7), months: None },
    DatePreset { key: "30d", label: "近 30 天", days: Some(30), months: None },
    DatePreset { key: "3m", label: "近 3 个月", days: None, months: Some(3) },
    DatePreset { key: "6m", label: "近半年", days: None, months: Some(6) },
    DatePreset { key: "1y", label: "近一年", days: None, months: Some(12) },
    DatePreset { key: "2y", label: "近两年", days: None, months: Some(24) },
];

pub fn preset_range(preset: &DatePreset, today: NaiveDate) -> (String, String) {
    let from = if let Some(m) = preset.months {
        today.checked_sub_months(Months::new(m)).unwrap_or(today)
    } else {
        let d = preset.days.unwrap_or(1).saturating_sub(1);
        today.checked_sub_days(Days::new(d)).unwrap_or(today)
    };
    (
        from.format("%Y-%m-%d").to_string(),
        today.format("%Y-%m-%d").to_string(),
    )
}

pub fn parse_naive_date(s: &str) -> Option<NaiveDate> {
    NaiveDate::parse_from_str(s.trim(), "%Y-%m-%d").ok()
}

pub fn naive_to_cpui_date(d: NaiveDate) -> Option<cpui::Date> {
    cpui::Date::new(d.year(), d.month() as u8, d.day() as u8)
}

pub fn cpui_to_date_string(d: cpui::Date) -> String {
    format!("{:04}-{:02}-{:02}", d.year(), d.month(), d.day())
}

pub fn build_filter_criteria(filters: &ShowFilters) -> Map<String, Value> {
    let mut map = Map::new();
    let kw = filters.keyword.trim();
    if !kw.is_empty() {
        map.insert("keyword".to_string(), json!(kw));
    }
    if !filters.source.is_empty() && filters.source != "all" {
        map.insert("source".to_string(), json!(filters.source));
    }
    if !filters.city.is_empty() && filters.city != "all" && filters.city != "全部" {
        map.insert("city".to_string(), json!(filters.city));
    }
    if !filters.category.is_empty() && filters.category != "all" {
        map.insert("category".to_string(), json!(filters.category));
    }
    if !filters.status.is_empty() && filters.status != "all" {
        map.insert("perf_state".to_string(), json!(filters.status));
    }
    if !filters.date_from.trim().is_empty() {
        map.insert("date_from".to_string(), json!(filters.date_from.trim()));
    }
    if !filters.date_to.trim().is_empty() {
        map.insert("date_to".to_string(), json!(filters.date_to.trim()));
    }
    if !filters.confirmed_from.trim().is_empty() {
        map.insert(
            "confirmed_from".to_string(),
            json!(filters.confirmed_from.trim()),
        );
    }
    if !filters.confirmed_to.trim().is_empty() {
        map.insert("confirmed_to".to_string(), json!(filters.confirmed_to.trim()));
    }
    if filters.detail_pending_only {
        map.insert("detail_pending".to_string(), json!(true));
    }
    map
}

pub fn has_active_clear_filters(filters: &ShowFilters) -> bool {
    let mut criteria = build_filter_criteria(filters);
    for key in ["city", "keyword"] {
        if let Some(val) = criteria.get(key).and_then(Value::as_str)
            && val.replace(['%', '_'], "").is_empty()
        {
            criteria.remove(key);
        }
    }
    !criteria.is_empty()
}

pub fn build_filtered_clear_payload(applied_filters: &ShowFilters) -> Value {
    let mut map = build_filter_criteria(applied_filters);
    map.insert("scope".to_string(), json!("filtered"));
    Value::Object(map)
}

pub fn build_selected_delete_payload(ids: &[String]) -> Result<Value, String> {
    let joined: Vec<&str> = ids
        .iter()
        .map(|s| s.trim())
        .filter(|s| !s.is_empty())
        .collect();
    if joined.is_empty() {
        return Err("缺少要删除的演出 ID".to_string());
    }
    Ok(json!({
        "scope": "selected",
        "ids": joined.join(","),
    }))
}

#[derive(Debug, Clone, Default)]
pub struct EditShowForm {
    pub id: String,
    pub poster_url: String,
    pub title: String,
    pub norm_title: String,
    pub city: String,
    pub district: String,
    pub venue_name: String,
    pub norm_venue: String,
    pub venue_address: String,
    pub venue_complex: String,
    pub venue_seats: String,
    pub venue_type: String,
    pub area_code: String,
    pub yanyi_cluster: String,
    pub start_time: String,
    pub year: String,
    pub month: String,
    pub quarter: String,
    pub day: String,
    pub weekday: String,
    pub holiday: String,
    pub category: String,
    pub subcategory: String,
    pub sub_sub_category: String,
    pub yanyi_capital_cat: String,
    pub cat_order: String,
    pub troupe: String,
    pub group_city: String,
    pub troupe_attr: String,
    pub hk_mo_tw: String,
    pub organizer: String,
    pub organizer_city: String,
    pub performers: String,
    pub min_price: String,
    pub max_price: String,
    pub price_raw: String,
    pub session_count: String,
    pub url: String,
}

fn parse_nullable_number(raw: &str, label: &str) -> Result<Value, String> {
    let trimmed = raw.trim();
    if trimmed.is_empty() {
        return Ok(Value::Null);
    }
    let num: f64 = trimmed
        .parse()
        .map_err(|_| format!("{label}必须是数字或留空"))?;
    if !num.is_finite() {
        return Err(format!("{label}必须是数字或留空"));
    }
    Ok(json!(num))
}

pub fn build_show_patch(form: &EditShowForm) -> Result<Value, String> {
    let mut patch = Map::new();
    patch.insert("title".to_string(), json!(form.title));
    patch.insert("category".to_string(), json!(form.category));
    patch.insert("url".to_string(), json!(form.url));
    patch.insert("poster_url".to_string(), json!(form.poster_url));
    if form.start_time.trim().is_empty() {
        patch.insert("start_time".to_string(), Value::Null);
    } else {
        patch.insert("start_time".to_string(), json!(form.start_time.trim()));
    }

    patch.insert(
        "venue".to_string(),
        json!({
            "city": form.city,
            "name": form.venue_name,
            "address": form.venue_address,
        }),
    );

    let min_price = parse_nullable_number(&form.min_price, "最低票价")?;
    let max_price = parse_nullable_number(&form.max_price, "最高票价")?;
    patch.insert(
        "price".to_string(),
        json!({
            "min_price": min_price,
            "max_price": max_price,
            "raw": form.price_raw,
        }),
    );

    let performers: Vec<String> = form
        .performers
        .split(|c: char| matches!(c, ',' | '，' | '、' | '/' | ';' | '；' | '\n' | '\r'))
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(ToString::to_string)
        .collect();

    patch.insert(
        "extras".to_string(),
        json!({
            "norm_title": form.norm_title,
            "district": form.district,
            "norm_venue": form.norm_venue,
            "venue_complex": form.venue_complex,
            "venue_seats": form.venue_seats,
            "venue_type": form.venue_type,
            "area_code": form.area_code,
            "yanyi_cluster": form.yanyi_cluster,
            "subcategory": form.subcategory,
            "sub_sub_category": form.sub_sub_category,
            "yanyi_capital_cat": form.yanyi_capital_cat,
            "cat_order": form.cat_order,
            "troupe": form.troupe,
            "group_city": form.group_city,
            "troupe_attr": form.troupe_attr,
            "hk_mo_tw": form.hk_mo_tw,
            "organizer": form.organizer,
            "organizer_city": form.organizer_city,
            "performers": performers,
        }),
    );

    Ok(Value::Object(patch))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn wildcard_only_keyword_does_not_count_as_active_clear_filter() {
        let mut f = ShowFilters::default_today();
        f.date_from.clear();
        f.date_to.clear();
        f.keyword = "%%%".to_string();
        assert!(!has_active_clear_filters(&f));
        f.keyword = "茶馆".to_string();
        assert!(has_active_clear_filters(&f));
    }

    #[test]
    fn builds_patch_and_validates_prices() {
        let mut form = EditShowForm {
            title: "话剧《茶馆》".to_string(),
            min_price: "180".to_string(),
            max_price: "680".to_string(),
            performers: "张三，李四/王五".to_string(),
            ..Default::default()
        };
        let patch = build_show_patch(&form).unwrap();
        assert_eq!(patch["price"]["min_price"], 180.0);
        assert_eq!(patch["extras"]["performers"], json!(["张三", "李四", "王五"]));

        form.min_price = "abc".to_string();
        assert!(build_show_patch(&form).is_err());
    }
}
