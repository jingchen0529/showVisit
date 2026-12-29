//! 采集参数校验、城市范围推导与平台切换对齐（与原 crawlCapabilities.js 一致）。

use std::collections::HashSet;

use serde_json::{Value, json};

use crate::models::PlatformMetaMap;

fn unique_strings<I, S>(values: I) -> Vec<String>
where
    I: IntoIterator<Item = S>,
    S: AsRef<str>,
{
    let mut out = Vec::new();
    let mut seen = HashSet::new();
    for raw in values {
        let trimmed = raw.as_ref().trim();
        if trimmed.is_empty() {
            continue;
        }
        if seen.insert(trimmed.to_string()) {
            out.push(trimmed.to_string());
        }
    }
    out
}

pub fn parse_keyword_input(value: &str) -> Vec<String> {
    unique_strings(
        value
            .split(|c: char| matches!(c, ',' | '，' | ';' | '；' | '\n' | '\r'))
            .map(str::trim),
    )
}

pub fn supported_cities_for_platform(platform: &[String], meta_map: &PlatformMetaMap) -> Vec<String> {
    let sources = unique_strings(platform.iter().map(|s| s.to_ascii_lowercase()));
    let mut result = Vec::new();
    let mut seen = HashSet::new();
    for source in sources {
        if let Some(entry) = meta_map.get(&source) {
            for city in &entry.cities {
                let name = city.name.trim();
                if !name.is_empty() && seen.insert(name.to_string()) {
                    result.push(name.to_string());
                }
            }
        }
    }
    result
}

pub fn resolve_sources_from_meta(selection: &str, meta_map: &PlatformMetaMap) -> Vec<String> {
    let value = selection.trim().to_ascii_lowercase();
    if value == "all" {
        return meta_map.keys().cloned().collect();
    }
    if meta_map.contains_key(&value) {
        vec![value]
    } else {
        Vec::new()
    }
}

pub fn platform_options(meta_map: &PlatformMetaMap) -> Vec<(String, String)> {
    let mut options: Vec<(i32, String, String)> = meta_map
        .iter()
        .map(|(code, entry)| {
            (
                entry.sort_order,
                code.clone(),
                if entry.name.trim().is_empty() {
                    code.clone()
                } else {
                    entry.name.clone()
                },
            )
        })
        .collect();
    options.sort_by(|a, b| a.cmp(b));
    options
        .into_iter()
        .map(|(_, code, name)| (code, name))
        .collect()
}

#[allow(dead_code)]
pub fn supported_cities_for_selection(selection: &str, meta_map: &PlatformMetaMap) -> Vec<String> {
    let sources = resolve_sources_from_meta(selection, meta_map);
    supported_cities_for_platform(&sources, meta_map)
}

pub fn reconcile_selected_cities(
    selected: &[String],
    available: &[String],
    platform_changed: bool,
) -> Vec<String> {
    if available.len() == 1 {
        return vec![available[0].clone()];
    }
    if selected.is_empty() {
        return Vec::new();
    }
    if !platform_changed && selected.iter().any(|c| c == "全部") && !available.is_empty() {
        return vec!["全部".to_string()];
    }
    let allowed: HashSet<&str> = available.iter().map(String::as_str).collect();
    let matched: Vec<String> = selected
        .iter()
        .filter(|c| allowed.contains(c.as_str()))
        .cloned()
        .collect();
    if !matched.is_empty() {
        matched
    } else if allowed.contains("北京") {
        vec!["北京".to_string()]
    } else {
        Vec::new()
    }
}

fn normalized_max_pages(value: &str) -> Result<u32, String> {
    let raw = value.trim();
    if raw.is_empty() {
        return Ok(0);
    }
    if !raw.chars().all(|c| c.is_ascii_digit()) {
        return Err("采集页数请留空（全部）或填写 1–9999 的整数".to_string());
    }
    let number: u32 = raw
        .parse()
        .map_err(|_| "采集页数请留空（全部）或填写 1–9999 的整数".to_string())?;
    if number > 9999 {
        return Err("采集页数请留空（全部）或填写 1–9999 的整数".to_string());
    }
    Ok(number)
}

fn normalized_detail_limit(value: &str, label: &str) -> Result<u32, String> {
    let raw = value.trim();
    if raw.is_empty() {
        return Ok(0);
    }
    if !raw.chars().all(|c| c.is_ascii_digit()) {
        return Err(format!("{label}请留空（不限）或填写 0–5000 的整数"));
    }
    let number: u32 = raw
        .parse()
        .map_err(|_| format!("{label}请留空（不限）或填写 0–5000 的整数"))?;
    if number > 5000 {
        return Err(format!("{label}请留空（不限）或填写 0–5000 的整数"));
    }
    Ok(number)
}

#[derive(Debug, Clone)]
pub struct CrawlPayloadInput {
    pub platforms: Vec<String>,
    pub cities: Vec<String>,
    pub keywords: Vec<String>,
    pub category: String,
    pub subcategory: String,
    pub site_id: String,
    pub showstart_date: String,
    pub max_pages: String,
    pub headed: bool,
    pub incremental_detail: bool,
    pub detail_max_requests: String,
    pub pace_profile: String,
}

pub fn build_crawl_payload(input: &CrawlPayloadInput) -> Result<Value, String> {
    let sources = unique_strings(input.platforms.iter().map(|s| s.to_ascii_lowercase()));
    let selected_cities = unique_strings(&input.cities);
    if sources.is_empty() {
        return Err("请至少选择一个平台".to_string());
    }
    if selected_cities.is_empty() {
        return Err("请至少选择一个城市".to_string());
    }

    let single_showstart = sources.len() == 1 && sources[0] == "showstart";
    let single_damai = sources.len() == 1 && sources[0] == "damai";
    let supports_category =
        sources.len() == 1 && matches!(sources[0].as_str(), "damai" | "maoyan" | "showstart");

    let max_pages = normalized_max_pages(&input.max_pages)?;

    let mut map = serde_json::Map::new();
    map.insert("sources".to_string(), json!(sources));
    map.insert("cities".to_string(), json!(selected_cities));
    map.insert("keywords".to_string(), json!(unique_strings(&input.keywords)));
    map.insert(
        "category".to_string(),
        json!(if supports_category {
            input.category.trim()
        } else {
            ""
        }),
    );
    map.insert(
        "subcategory".to_string(),
        json!(if single_damai {
            input.subcategory.trim()
        } else {
            ""
        }),
    );
    map.insert(
        "site_id".to_string(),
        json!(if single_showstart {
            input.site_id.trim()
        } else {
            ""
        }),
    );
    map.insert(
        "time_range".to_string(),
        json!(if single_showstart {
            input.showstart_date.trim()
        } else {
            ""
        }),
    );
    map.insert("max_pages".to_string(), json!(max_pages));
    map.insert("headed".to_string(), json!(input.headed));
    map.insert("scope_to_platform_cities".to_string(), json!(true));

    if sources.iter().any(|s| s == "damai") {
        let max_req = normalized_detail_limit(&input.detail_max_requests, "单批请求配额")?;
        let pace = input.pace_profile.trim().to_ascii_lowercase();
        if !pace.is_empty() && !matches!(pace.as_str(), "safe" | "gentle" | "standard") {
            return Err("采集节拍仅支持超稳防封控（safe）、稳妥（gentle）或标准（standard）".to_string());
        }
        map.insert("incremental_detail".to_string(), json!(input.incremental_detail));
        map.insert("detail_batch_limit".to_string(), json!(0));
        map.insert("detail_max_requests".to_string(), json!(max_req));
        map.insert("pace_profile".to_string(), json!(pace));
    }

    Ok(Value::Object(map))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_multilingual_keywords() {
        assert_eq!(
            parse_keyword_input("晋剧，欢乐颂, 话剧; 晋剧\n音乐会"),
            vec!["晋剧", "欢乐颂", "话剧", "音乐会"]
        );
    }

    #[test]
    fn reconciles_cities_on_platform_change() {
        let avail = vec!["北京".to_string()];
        assert_eq!(
            reconcile_selected_cities(&[], &avail, true),
            vec!["北京".to_string()]
        );
        let multi = vec!["北京".to_string(), "上海".to_string()];
        assert_eq!(
            reconcile_selected_cities(&["杭州".to_string()], &multi, true),
            vec!["北京".to_string()]
        );
        assert_eq!(
            reconcile_selected_cities(&["全部".to_string()], &multi, false),
            vec!["全部".to_string()]
        );
    }

    #[test]
    fn builds_damai_payload_with_anti_risk_fields() {
        let payload = build_crawl_payload(&CrawlPayloadInput {
            platforms: vec!["damai".to_string()],
            cities: vec!["北京".to_string()],
            keywords: vec!["话剧".to_string()],
            category: "话剧歌剧".to_string(),
            subcategory: "话剧".to_string(),
            site_id: "123".to_string(),
            showstart_date: "2026-12-21".to_string(),
            max_pages: "10".to_string(),
            headed: true,
            incremental_detail: true,
            detail_max_requests: "45".to_string(),
            pace_profile: "safe".to_string(),
        })
        .unwrap();
        assert_eq!(payload["category"], "话剧歌剧");
        assert_eq!(payload["subcategory"], "话剧");
        assert_eq!(payload["site_id"], "");
        assert_eq!(payload["detail_max_requests"], 45);
        assert_eq!(payload["pace_profile"], "safe");
    }
}
