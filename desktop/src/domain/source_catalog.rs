//! 平台身份、渠道标签、票价档与富文本清洗工具（与原 sourceCatalog.js 与 ShowsView 保持一致）。

use std::collections::BTreeSet;

use chrono::{DateTime, Local, NaiveDateTime, TimeZone};
use regex::Regex;
use std::sync::LazyLock;

use crate::models::{ChannelOffer, ShowItem, TicketTier};

pub const PUBLIC_SOURCES: &[&str] = &[
    "ncpa",
    "bjry",
    "cadxy",
    "bjjxxys",
    "bjmlfdjy",
    "chinaopera",
    "fcchbj",
    "poly",
    "daeyes",
    "tqpac",
    "bjyyt",
    "zgmoys",
    "bjetysjy",
    "cntc",
    "bjrmjc",
    "mahua",
    "ailehui",
    "tongminghu",
];

pub const ALL_SOURCES: &[&str] = &[
    "damai",
    "maoyan",
    "showstart",
    "ncpa",
    "bjry",
    "cadxy",
    "bjjxxys",
    "bjmlfdjy",
    "chinaopera",
    "fcchbj",
    "poly",
    "daeyes",
    "tqpac",
    "bjyyt",
    "zgmoys",
    "bjetysjy",
    "cntc",
    "bjrmjc",
    "mahua",
    "ailehui",
    "tongminghu",
];

pub const PRICE_UNAVAILABLE_TEXT: &str = "该渠道不支持购买";
pub const PRICE_PENDING_TEXT: &str = "票价待公布";

pub fn source_label(source: &str) -> &'static str {
    match source.trim().to_ascii_lowercase().as_str() {
        "damai" => "大麦网",
        "maoyan" => "猫眼演出",
        "showstart" => "秀动 ShowStart",
        "ncpa" => "国家大剧院",
        "bjry" => "北京人艺",
        "cadxy" => "长安大戏院",
        "bjjxxys" => "吉祥大戏院",
        "bjmlfdjy" => "北京梅兰芳大剧院",
        "chinaopera" => "中央歌剧院",
        "fcchbj" => "中山公园音乐堂",
        "poly" => "保利票务",
        "daeyes" => "大眼睛票务",
        "tqpac" => "北京天桥艺术中心",
        "bjyyt" => "北京音乐厅",
        "zgmoys" => "中国木偶艺术剧院",
        "bjetysjy" => "北京儿童艺术剧院",
        "cntc" => "中国儿童艺术剧院",
        "bjrmjc" => "北京人民剧场",
        "mahua" => "开心麻花",
        "ailehui" => "爱乐汇",
        "tongminghu" => "通明湖中演大剧院",
        _ => "",
    }
}

pub fn source_label_owned(source: &str) -> String {
    let known = source_label(source);
    if !known.is_empty() {
        known.to_string()
    } else if source.trim().is_empty() {
        "未知来源".to_string()
    } else {
        source.trim().to_string()
    }
}

pub fn resolve_sources(selection: &str) -> Vec<String> {
    let value = selection.trim().to_ascii_lowercase();
    if value == "all" {
        return ALL_SOURCES.iter().map(|s| (*s).to_string()).collect();
    }
    if ALL_SOURCES.contains(&value.as_str()) {
        vec![value]
    } else {
        Vec::new()
    }
}

#[derive(Debug, Clone)]
pub struct TicketPresentation {
    pub status_label: &'static str,
    pub kind_label: &'static str,
    pub count_label: String,
    pub price_label: String,
    #[allow(dead_code)]
    pub salable_label: &'static str,
}

pub fn ticket_view(tier: &TicketTier) -> TicketPresentation {
    let status_label = match tier.status.as_deref().unwrap_or("") {
        "onsale" => "在售",
        "sold_out" => "已售罄",
        "presale" => "预售",
        "off_sale" => "停售",
        _ => "状态待确认",
    };
    let kind_label = match tier.price_kind.as_deref().unwrap_or("") {
        "standard" => "标准票",
        "student" => "学生票",
        "package" => "套票",
        "promotion" => "优惠票",
        _ => "票档",
    };
    let count_label = match tier.ticket_count {
        Some(n) if n > 1 => format!("套票含 {n} 张"),
        Some(1) => "单张票".to_string(),
        _ => String::new(),
    };
    let price_label = match tier.price {
        Some(p) if p.is_finite() => format!("¥{}", fmt_price_number(p)),
        _ => "票价待确认".to_string(),
    };
    let salable_label = match tier.salable {
        Some(true) => "当前可售",
        Some(false) => "当前不可售",
        None => "可售状态待确认",
    };
    TicketPresentation {
        status_label,
        kind_label,
        count_label,
        price_label,
        salable_label,
    }
}

pub fn other_channel_offers(row: &ShowItem) -> Vec<&ChannelOffer> {
    let source = row.source.as_str();
    let id = if !row.id.is_empty() {
        row.id.as_str()
    } else {
        row.source_id.as_deref().unwrap_or("")
    };
    row.channel_offers
        .iter()
        .filter(|offer| {
            let offer_id = offer
                .id
                .as_deref()
                .or(offer.source_id.as_deref())
                .unwrap_or("");
            offer.source.as_str() != source || offer_id != id
        })
        .collect()
}

pub fn fmt_price_number(value: f64) -> String {
    if !value.is_finite() {
        return String::new();
    }
    if (value.fract()).abs() < f64::EPSILON {
        format!("{}", value as i64)
    } else {
        format!("{value}")
    }
}

pub fn is_session_price_missing(row: &ShowItem) -> bool {
    if row.extra_bool("price_edited") {
        return false;
    }
    if row.extra_bool("session_price_missing") {
        return true;
    }
    if row.sessions.is_empty() {
        return false;
    }
    let has_tier_price = row.sessions.iter().any(|s| {
        s.ticket_tiers
            .iter()
            .any(|t| t.price.is_some_and(f64::is_finite))
    });
    if has_tier_price {
        return false;
    }
    let src = row.source.trim().to_ascii_lowercase();
    PUBLIC_SOURCES.contains(&src.as_str()) || row.extra_bool("has_explicit_sessions")
}

pub fn format_price_ladder(row: &ShowItem) -> String {
    if row.extra_bool("price_edited")
        && let Some(p) = &row.price
    {
        return match (p.min_price, p.max_price) {
            (Some(a), Some(b)) if a != b => format!("{}|{}", fmt_price_number(a), fmt_price_number(b)),
            (Some(v), _) | (_, Some(v)) => fmt_price_number(v),
            _ => p.raw.clone().unwrap_or_default(),
        };
    }
    let raw_direct = row
        .price
        .as_ref()
        .and_then(|p| p.raw.as_deref())
        .unwrap_or("")
        .trim();
    if raw_direct == PRICE_UNAVAILABLE_TEXT || row.extra_bool("price_unavailable") {
        return PRICE_UNAVAILABLE_TEXT.to_string();
    }
    let raw_extra = row.extra_str("price_raw");
    if raw_extra.trim() == PRICE_UNAVAILABLE_TEXT {
        return PRICE_UNAVAILABLE_TEXT.to_string();
    }

    let mut cents: BTreeSet<i64> = BTreeSet::new();
    let mut vals: Vec<f64> = Vec::new();
    for s in &row.sessions {
        for t in &s.ticket_tiers {
            if let Some(p) = t.price
                && p.is_finite()
            {
                let key = (p * 100.0).round() as i64;
                if cents.insert(key) {
                    vals.push(p);
                }
            }
        }
    }
    if !vals.is_empty() {
        vals.sort_by(|a, b| a.total_cmp(b));
        return vals
            .into_iter()
            .map(fmt_price_number)
            .collect::<Vec<_>>()
            .join("|");
    }
    if is_session_price_missing(row) {
        return PRICE_PENDING_TEXT.to_string();
    }

    let raw = if !raw_direct.is_empty() {
        raw_direct.to_string()
    } else {
        row.extra_str("price_ladder").trim().to_string()
    };
    if raw == PRICE_UNAVAILABLE_TEXT {
        return PRICE_UNAVAILABLE_TEXT.to_string();
    }
    if raw.contains('|') {
        return raw;
    }
    if let Some(price) = &row.price {
        match (price.min_price, price.max_price) {
            (Some(min), Some(max)) if min.is_finite() && max.is_finite() => {
                if (min - max).abs() < f64::EPSILON {
                    return fmt_price_number(min);
                }
                return format!("{}|{}", fmt_price_number(min), fmt_price_number(max));
            }
            (Some(min), None) if min.is_finite() => return fmt_price_number(min),
            _ => {}
        }
    }
    raw
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PriceChip {
    pub text: String,
    pub tag: String,
    pub is_soldout: bool,
    pub is_hui: bool,
    pub raw: bool,
}

fn format_single_chip(val: &str) -> Option<PriceChip> {
    let mut text = val.trim().to_string();
    if text.is_empty() {
        return None;
    }
    let mut tag = String::new();
    let mut is_soldout = false;
    let mut is_hui = false;

    if text.contains("缺货") || text.contains("无票") {
        tag = "缺货登记".to_string();
        is_soldout = true;
        text = text
            .replace("缺货登记", "")
            .replace("缺货", "")
            .replace("无票", "")
            .trim()
            .to_string();
    } else if text.contains('惠') || text.contains("早鸟") {
        tag = "惠".to_string();
        is_hui = true;
        text = text
            .replace("早鸟", "")
            .replace('惠', "")
            .trim()
            .to_string();
    }

    let num_str: String = text
        .chars()
        .filter(|c| c.is_ascii_digit() || *c == '.')
        .collect();
    if let Ok(num) = num_str.parse::<f64>()
        && !num_str.is_empty()
    {
        if num.fract().abs() < f64::EPSILON {
            text = format!("{}元", num as i64);
        } else {
            text = format!("{num:.1}元");
        }
    } else if !text.contains('元') && !text.is_empty() {
        text.push('元');
    }

    Some(PriceChip {
        text,
        tag,
        is_soldout,
        is_hui,
        raw: false,
    })
}

pub fn parse_price_chips(price_val: &str) -> Vec<PriceChip> {
    let trimmed = price_val.trim();
    if trimmed == PRICE_UNAVAILABLE_TEXT {
        return vec![PriceChip {
            text: PRICE_UNAVAILABLE_TEXT.to_string(),
            tag: String::new(),
            is_soldout: false,
            is_hui: false,
            raw: true,
        }];
    }
    if trimmed == PRICE_PENDING_TEXT {
        return vec![PriceChip {
            text: PRICE_PENDING_TEXT.to_string(),
            tag: String::new(),
            is_soldout: false,
            is_hui: false,
            raw: true,
        }];
    }
    if trimmed.is_empty() || trimmed == "null" || trimmed == "undefined" {
        return vec![PriceChip {
            text: "暂无票价数据".to_string(),
            tag: String::new(),
            is_soldout: false,
            is_hui: false,
            raw: true,
        }];
    }
    if trimmed.contains('|') {
        let pipe_part = trimmed
            .split('/')
            .find(|p| p.contains('|'))
            .unwrap_or(trimmed);
        let list: Vec<PriceChip> = pipe_part
            .split('|')
            .filter_map(format_single_chip)
            .collect();
        if !list.is_empty() {
            return list;
        }
        return vec![PriceChip {
            text: trimmed.to_string(),
            tag: String::new(),
            is_soldout: false,
            is_hui: false,
            raw: true,
        }];
    }
    if trimmed.starts_with("CNY") {
        return vec![PriceChip {
            text: trimmed.to_string(),
            tag: String::new(),
            is_soldout: false,
            is_hui: false,
            raw: true,
        }];
    }
    let parts: Vec<&str> = trimmed
        .split(|c: char| matches!(c, '/' | ',' | '、' | ';') || c.is_whitespace())
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .collect();
    let list: Vec<PriceChip> = parts.into_iter().filter_map(format_single_chip).collect();
    if !list.is_empty() {
        list
    } else {
        vec![PriceChip {
            text: trimmed.to_string(),
            tag: String::new(),
            is_soldout: false,
            is_hui: false,
            raw: true,
        }]
    }
}

/// 海报 URL 清洗：处理大麦双拼 URL 与协议相对地址。
pub fn clean_poster_url(url: &str) -> String {
    let mut s = url.trim().to_string();
    if s.is_empty() {
        return String::new();
    }
    let last_http = s.rfind("http://");
    let last_https = s.rfind("https://");
    if let Some(idx) = last_http.max(last_https)
        && idx > 0
    {
        s = s[idx..].to_string();
    }
    if s.starts_with("//") {
        s = format!("https:{s}");
    }
    s
}

static HTML_TAG_RE: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"<[^>]*>").unwrap());
static NUM_ENTITY_RE: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"&#(\d+);").unwrap());
static WHITESPACE_RE: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"[\u{00A0}\s]+").unwrap());
static BOOK_TITLE_RE: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"《[^》]+》").unwrap());

pub fn clean_text(val: &str) -> String {
    if val.is_empty() {
        return String::new();
    }
    let s = HTML_TAG_RE.replace_all(val, " ");
    let s = s
        .replace("&nbsp;", " ")
        .replace("&NBSP;", " ")
        .replace("&amp;", "&")
        .replace("&AMP;", "&")
        .replace("&lt;", "<")
        .replace("&gt;", ">")
        .replace("&quot;", "\"")
        .replace("&#39;", "'")
        .replace("&apos;", "'");
    let s = NUM_ENTITY_RE.replace_all(&s, |caps: &regex::Captures<'_>| {
        caps.get(1)
            .and_then(|m| m.as_str().parse::<u32>().ok())
            .and_then(char::from_u32)
            .map(|c| c.to_string())
            .unwrap_or_default()
    });
    WHITESPACE_RE.replace_all(&s, " ").trim().to_string()
}

pub fn normalize_title(title: &str) -> String {
    if let Some(m) = BOOK_TITLE_RE.find(title) {
        m.as_str().to_string()
    } else {
        title.to_string()
    }
}

pub fn format_artists(artists: &[String]) -> String {
    artists
        .iter()
        .map(|a| {
            let trimmed = a.trim();
            trimmed
                .strip_prefix("艺人：")
                .or_else(|| trimmed.strip_prefix("艺人:"))
                .unwrap_or(trimmed)
                .trim()
        })
        .filter(|s| !s.is_empty())
        .collect::<Vec<_>>()
        .join("、")
}

pub fn format_performers(row: &ShowItem) -> String {
    let list = row.extra_string_list("performers");
    if !list.is_empty() {
        return list.join("、");
    }
    format_artists(&row.artists)
}

pub fn format_show_time(raw: Option<&str>) -> String {
    let Some(t) = raw.map(str::trim).filter(|s| !s.is_empty()) else {
        return String::new();
    };
    let replaced = t.replace('T', " ");
    if replaced.len() >= 16 {
        replaced[..16].to_string()
    } else {
        replaced
    }
}

/// 后端 naive UTC ISO 字符串 → 本地时间 `YYYY-MM-DD HH:MM`。
pub fn format_utc_to_local(raw: Option<&str>) -> String {
    let Some(t) = raw.map(str::trim).filter(|s| !s.is_empty()) else {
        return String::new();
    };
    if let Ok(dt) = DateTime::parse_from_rfc3339(t) {
        return dt
            .with_timezone(&Local)
            .format("%Y-%m-%d %H:%M")
            .to_string();
    }
    let normalized = t.replace(' ', "T");
    if let Ok(dt) = DateTime::parse_from_rfc3339(&format!("{normalized}Z")) {
        return dt
            .with_timezone(&Local)
            .format("%Y-%m-%d %H:%M")
            .to_string();
    }
    for fmt in [
        "%Y-%m-%dT%H:%M:%S%.f",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%d %H:%M:%S",
    ] {
        if let Ok(naive) = NaiveDateTime::parse_from_str(t, fmt) {
            let utc = chrono::Utc.from_utc_datetime(&naive);
            return utc
                .with_timezone(&Local)
                .format("%Y-%m-%d %H:%M")
                .to_string();
        }
    }
    format_show_time(Some(t))
}

/// 后端 UTC ISO 字符串 → 本地 `YYYY-MM-DD HH:MM:SS`。
pub fn format_datetime_full(raw: Option<&str>) -> String {
    let Some(t) = raw.map(str::trim).filter(|s| !s.is_empty()) else {
        return "-".to_string();
    };
    if let Ok(dt) = DateTime::parse_from_rfc3339(t) {
        return dt
            .with_timezone(&Local)
            .format("%Y-%m-%d %H:%M:%S")
            .to_string();
    }
    let normalized = t.replace(' ', "T");
    if let Ok(dt) = DateTime::parse_from_rfc3339(&format!("{normalized}Z")) {
        return dt
            .with_timezone(&Local)
            .format("%Y-%m-%d %H:%M:%S")
            .to_string();
    }
    t.to_string()
}

pub fn format_log_time(raw: &str) -> String {
    let t = raw.trim();
    if t.is_empty() {
        return Local::now().format("%H:%M:%S").to_string();
    }
    if let Ok(dt) = DateTime::parse_from_rfc3339(t) {
        return dt.with_timezone(&Local).format("%H:%M:%S").to_string();
    }
    let normalized = t.replace(' ', "T");
    if let Ok(dt) = DateTime::parse_from_rfc3339(&format!("{normalized}Z")) {
        return dt.with_timezone(&Local).format("%H:%M:%S").to_string();
    }
    if t.len() >= 19 {
        t[11..19].to_string()
    } else {
        t.to_string()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::models::{PriceInfo, ShowSession, TicketTier};

    #[test]
    fn cleans_double_damai_poster_url() {
        let dirty = "https://img.alicdn.com/bao/uploaded/https://img.alicdn.com/imgextra/a.jpg";
        assert_eq!(
            clean_poster_url(dirty),
            "https://img.alicdn.com/imgextra/a.jpg"
        );
        assert_eq!(clean_poster_url("//cdn.test/x.png"), "https://cdn.test/x.png");
    }

    #[test]
    fn normalizes_book_title() {
        assert_eq!(normalize_title("北京站 话剧《茶馆》巡演"), "《茶馆》");
        assert_eq!(normalize_title("普通演出"), "普通演出");
    }

    #[test]
    fn formats_price_ladder_from_sessions_and_missing_public() {
        let mut show = ShowItem {
            source: "poly".to_string(),
            sessions: vec![ShowSession {
                ticket_tiers: vec![
                    TicketTier {
                        price: Some(280.0),
                        ..Default::default()
                    },
                    TicketTier {
                        price: Some(180.0),
                        ..Default::default()
                    },
                ],
                ..Default::default()
            }],
            ..Default::default()
        };
        assert_eq!(format_price_ladder(&show), "180|280");
        show.extras.insert("price_edited".into(), true.into());
        show.price = Some(PriceInfo {
            min_price: Some(320.0),
            max_price: Some(320.0),
            raw: Some("180|280".into()),
            ..Default::default()
        });
        assert_eq!(format_price_ladder(&show), "320");
        show.extras.remove("price_edited");

        show.sessions = vec![ShowSession::default()];
        show.price = Some(PriceInfo {
            min_price: Some(100.0),
            ..Default::default()
        });
        assert_eq!(format_price_ladder(&show), PRICE_PENDING_TEXT);
    }

    #[test]
    fn lists_maitix_hall_puppet_and_children_sources_with_labels() {
        for code in ["bjyyt", "zgmoys", "bjetysjy", "cntc", "bjrmjc"] {
            assert!(PUBLIC_SOURCES.contains(&code));
            assert!(ALL_SOURCES.contains(&code));
            assert!(!source_label(code).is_empty());
        }
        assert_eq!(source_label("bjyyt"), "北京音乐厅");
        assert_eq!(source_label("zgmoys"), "中国木偶艺术剧院");
        assert_eq!(source_label("bjetysjy"), "北京儿童艺术剧院");
        assert_eq!(source_label("cntc"), "中国儿童艺术剧院");
        assert_eq!(source_label("bjrmjc"), "北京人民剧场");
        assert!(PUBLIC_SOURCES.iter().all(|s| ALL_SOURCES.contains(s)));
        assert_eq!(ALL_SOURCES.len(), 21);
        assert_eq!(resolve_sources("all").len(), 21);
    }

    #[test]
    fn parses_price_chips_with_tags() {
        let chips = parse_price_chips("180|380缺货|580早鸟");
        assert_eq!(chips.len(), 3);
        assert_eq!(chips[0].text, "180元");
        assert!(chips[1].is_soldout);
        assert_eq!(chips[1].tag, "缺货登记");
        assert!(chips[2].is_hui);
        assert_eq!(chips[2].tag, "惠");
    }
}
