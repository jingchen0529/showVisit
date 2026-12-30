//! 后端 REST API（127.0.0.1:8756）数据结构定义。
#![allow(dead_code)]

use std::collections::BTreeMap;

use serde::{Deserialize, Serialize};
use serde_json::Value;

use crate::device::DeviceIdentity;

#[derive(Debug, Clone, Default, Deserialize)]
pub struct HealthResponse {
    #[serde(default)]
    pub status: String,
    #[serde(default)]
    pub service_id: String,
    #[serde(default)]
    pub api_protocol: u32,
    #[serde(default)]
    pub version: String,
    #[serde(default)]
    pub backend_version: String,
    #[serde(default)]
    pub backend_build_id: String,
    #[serde(default)]
    pub pid: u32,
    #[serde(default)]
    pub parent_pid: Option<u32>,
    #[serde(default)]
    pub instance_id: String,
    #[serde(default)]
    pub storage_mode: String,
    #[serde(default)]
    pub db: String,
    #[serde(default)]
    pub db_exists: bool,
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct LicenseStatus {
    #[serde(default)]
    pub required: bool,
    #[serde(default)]
    pub unlocked: bool,
    #[serde(default)]
    pub cloud_enabled: bool,
    #[serde(default)]
    pub has_saved_key: bool,
    #[serde(default)]
    pub server_url: String,
    #[serde(default)]
    pub key_mask: String,
    #[serde(default)]
    pub last_error: String,
    #[serde(default)]
    pub device: Option<DeviceIdentity>,
}

#[derive(Debug, Clone, Serialize)]
pub struct ActivateLicenseRequest {
    pub server_url: String,
    pub license_key: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub device_name: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub device_os: Option<String>,
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct MigrationSummary {
    #[serde(default)]
    pub conflicts: u64,
    #[serde(default)]
    pub manual_prices: u64,
    #[serde(default)]
    pub shows_invalid: u64,
    #[serde(default)]
    pub raw_invalid: u64,
    #[serde(default)]
    pub runs_invalid: u64,
    #[serde(default)]
    pub shows_inserted: u64,
    #[serde(default)]
    pub shows_updated: u64,
    #[serde(default)]
    pub shows_unchanged: u64,
    #[serde(default)]
    pub shows_protected: u64,
    #[serde(default)]
    pub raw_written: u64,
    #[serde(default)]
    pub runs_inserted: u64,
}

impl MigrationSummary {
    pub fn invalid_count(&self) -> u64 {
        self.shows_invalid + self.raw_invalid + self.runs_invalid
    }
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct LocalMigrationInfo {
    #[serde(default)]
    pub source_key: String,
    #[serde(default)]
    pub restart: bool,
    #[serde(default)]
    pub job_id: Option<String>,
    #[serde(default)]
    pub path: String,
    #[serde(default)]
    pub error: Option<String>,
    #[serde(default)]
    pub confirmed_batches: u64,
    #[serde(default)]
    pub has_data: bool,
    #[serde(default)]
    pub already_migrated: bool,
    #[serde(default)]
    pub shows: u64,
    #[serde(default)]
    pub raw_items: u64,
    #[serde(default)]
    pub crawl_runs: u64,
    #[serde(default)]
    pub last_summary: Option<MigrationSummary>,
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct MigrateLocalResponse {
    #[serde(default)]
    pub source_info: Option<LocalMigrationInfo>,
    #[serde(default)]
    pub summary: Option<MigrationSummary>,
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct StatsResponse {
    #[serde(default)]
    pub total_shows: u64,
    #[serde(default)]
    pub today_shows: u64,
    #[serde(default)]
    pub today_confirmed_shows: Option<u64>,
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct FacetsResponse {
    #[serde(default)]
    pub source: Vec<String>,
    #[serde(default)]
    pub city: Vec<String>,
    #[serde(default)]
    pub category: Vec<String>,
    #[serde(default)]
    pub status: Vec<String>,
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct MetaCity {
    #[serde(default)]
    pub name: String,
    #[serde(default)]
    pub hot: bool,
    #[serde(default)]
    pub letter: String,
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct MetaCategory {
    #[serde(default)]
    pub name: String,
    #[serde(default)]
    pub parent: Option<String>,
    #[serde(default)]
    pub param: Option<String>,
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct PlatformMetaEntry {
    #[serde(default)]
    pub name: String,
    #[serde(default)]
    pub sort_order: i32,
    #[serde(default)]
    pub cities: Vec<MetaCity>,
    #[serde(default)]
    pub categories: Vec<MetaCategory>,
    #[serde(default)]
    pub cities_synced_at: Option<String>,
}

pub type PlatformMetaMap = BTreeMap<String, PlatformMetaEntry>;

#[derive(Debug, Clone, Default, Deserialize)]
pub struct ShowstartSite {
    #[serde(default)]
    pub id: String,
    #[serde(default)]
    pub name: String,
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct ShowstartCityOption {
    #[serde(default)]
    pub code: String,
    #[serde(default)]
    pub name: String,
    #[serde(default)]
    pub hot: bool,
    #[serde(default)]
    pub letter: String,
    #[serde(default)]
    pub sites: Vec<ShowstartSite>,
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct ShowstartStyleOption {
    #[serde(default)]
    pub key: String,
    #[serde(default)]
    pub name: String,
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct ShowstartOptionsResponse {
    #[serde(default)]
    pub cities: Vec<ShowstartCityOption>,
    #[serde(default)]
    pub styles: Vec<ShowstartStyleOption>,
}

#[derive(Debug, Clone, Default, Deserialize, Serialize)]
pub struct VenueInfo {
    #[serde(default)]
    pub name: Option<String>,
    #[serde(default)]
    pub city: Option<String>,
    #[serde(default)]
    pub address: Option<String>,
    #[serde(default)]
    pub lat: Option<f64>,
    #[serde(default)]
    pub lng: Option<f64>,
}

#[derive(Debug, Clone, Default, Deserialize, Serialize)]
pub struct PriceInfo {
    #[serde(default)]
    pub currency: Option<String>,
    #[serde(default)]
    pub min_price: Option<f64>,
    #[serde(default)]
    pub max_price: Option<f64>,
    #[serde(default)]
    pub raw: Option<String>,
}

#[derive(Debug, Clone, Default, Deserialize, Serialize)]
pub struct TicketTier {
    #[serde(default)]
    pub id: Option<String>,
    #[serde(default)]
    pub sku_id: Option<String>,
    #[serde(default)]
    pub name: Option<String>,
    #[serde(default)]
    pub price: Option<f64>,
    #[serde(default)]
    pub original_price: Option<f64>,
    #[serde(default)]
    pub status: Option<String>,
    #[serde(default)]
    pub price_kind: Option<String>,
    #[serde(default)]
    pub ticket_count: Option<i64>,
    #[serde(default)]
    pub salable: Option<bool>,
    #[serde(default)]
    pub sale_start_time: Option<String>,
    #[serde(default)]
    pub sale_end_time: Option<String>,
    #[serde(default)]
    pub instruction: Option<String>,
}

#[derive(Debug, Clone, Default, Deserialize, Serialize)]
pub struct ShowSession {
    #[serde(default)]
    pub id: Option<String>,
    #[serde(default)]
    pub session_id: Option<String>,
    #[serde(default)]
    pub name: Option<String>,
    #[serde(default)]
    pub start_time: Option<String>,
    #[serde(default)]
    pub end_time: Option<String>,
    #[serde(default)]
    pub ticket_tiers: Vec<TicketTier>,
}

#[derive(Debug, Clone, Default, Deserialize, Serialize)]
pub struct ChannelOffer {
    #[serde(default)]
    pub id: Option<String>,
    #[serde(default)]
    pub source: String,
    #[serde(default)]
    pub source_id: Option<String>,
    #[serde(default)]
    pub url: Option<String>,
    #[serde(default)]
    pub crawled_at: Option<String>,
    #[serde(default)]
    pub last_confirmed_at: Option<String>,
    #[serde(default)]
    pub sessions: Vec<ShowSession>,
}

#[derive(Debug, Clone, Default, Deserialize, Serialize)]
pub struct ShowItem {
    #[serde(default)]
    pub id: String,
    #[serde(default)]
    pub source: String,
    #[serde(default)]
    pub source_id: Option<String>,
    #[serde(default)]
    pub title: String,
    #[serde(default)]
    pub subtitle: Option<String>,
    #[serde(default)]
    pub category: Option<String>,
    #[serde(default)]
    pub url: Option<String>,
    #[serde(default)]
    pub poster_url: Option<String>,
    #[serde(default)]
    pub start_time: Option<String>,
    #[serde(default)]
    pub end_time: Option<String>,
    #[serde(default)]
    pub description: Option<String>,
    #[serde(default)]
    pub status: Option<String>,
    #[serde(default)]
    pub perf_state: Option<String>,
    #[serde(default)]
    pub holiday: Option<String>,
    #[serde(default)]
    pub crawled_at: Option<String>,
    #[serde(default)]
    pub last_confirmed_at: Option<String>,
    #[serde(default)]
    pub artists: Vec<String>,
    #[serde(default)]
    pub venue: Option<VenueInfo>,
    #[serde(default)]
    pub price: Option<PriceInfo>,
    #[serde(default)]
    pub sessions: Vec<ShowSession>,
    #[serde(default)]
    pub channel_offers: Vec<ChannelOffer>,
    #[serde(default)]
    pub extras: serde_json::Map<String, Value>,
}

impl ShowItem {
    pub fn extra_str(&self, key: &str) -> String {
        match self.extras.get(key) {
            Some(Value::String(s)) => s.clone(),
            Some(Value::Number(n)) => n.to_string(),
            Some(Value::Bool(b)) => b.to_string(),
            _ => String::new(),
        }
    }

    pub fn extra_bool(&self, key: &str) -> bool {
        self.extras
            .get(key)
            .and_then(Value::as_bool)
            .unwrap_or(false)
    }

    pub fn extra_string_list(&self, key: &str) -> Vec<String> {
        self.extras
            .get(key)
            .and_then(Value::as_array)
            .map(|arr| {
                arr.iter()
                    .filter_map(|v| v.as_str().map(|s| s.trim().to_string()))
                    .filter(|s| !s.is_empty())
                    .collect()
            })
            .unwrap_or_default()
    }
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct ShowsListResponse {
    #[serde(default)]
    pub total: usize,
    #[serde(default)]
    pub channel_total: Option<usize>,
    #[serde(default)]
    pub items: Vec<ShowItem>,
    #[serde(default)]
    pub limit: usize,
    #[serde(default)]
    pub offset: usize,
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct ClearPreviewResponse {
    #[serde(default)]
    pub events: usize,
    #[serde(default)]
    pub channel_rows: usize,
    #[serde(default)]
    pub raw_items: usize,
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct ClearDeletedCounts {
    #[serde(default)]
    pub shows: usize,
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct ClearDataResponse {
    #[serde(default)]
    pub success: bool,
    #[serde(default)]
    pub deleted: ClearDeletedCounts,
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct CrawlJobSpec {
    #[serde(default)]
    pub sources: Vec<String>,
    #[serde(default)]
    pub cities: Vec<String>,
    #[serde(default)]
    pub category: String,
    #[serde(default)]
    pub subcategory: String,
    #[serde(default)]
    pub max_pages: Option<u32>,
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct CrawlJobResult {
    #[serde(default)]
    pub raw_count: u64,
    #[serde(default)]
    pub show_count: u64,
    #[serde(default)]
    pub ledger_visible_count: Option<u64>,
    #[serde(default)]
    pub ledger_hidden_count: Option<u64>,
    #[serde(default)]
    pub ledger_hidden_by_category: BTreeMap<String, u64>,
    #[serde(default)]
    pub duplicate_count: Option<u64>,
    #[serde(default)]
    pub new_count: Option<u64>,
    #[serde(default)]
    pub db_rows_before: Option<u64>,
    #[serde(default)]
    pub db_rows_after: Option<u64>,
    #[serde(default)]
    pub db_visible_before: Option<u64>,
    #[serde(default)]
    pub db_visible_after: Option<u64>,
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct CrawlLogEntry {
    #[serde(default)]
    pub ts: String,
    #[serde(default)]
    pub level: String,
    #[serde(default)]
    pub text: String,
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct ManualCaptchaAlert {
    #[serde(default)]
    pub required: bool,
    #[serde(default)]
    pub provider: String,
    #[serde(default)]
    pub reason: String,
    #[serde(default)]
    pub updated_at: String,
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct CrawlJobRecord {
    #[serde(default)]
    pub id: String,
    #[serde(default)]
    pub state: String,
    #[serde(default)]
    pub created_at: Option<String>,
    #[serde(default)]
    pub started_at: Option<String>,
    #[serde(default)]
    pub finished_at: Option<String>,
    #[serde(default)]
    pub error: Option<String>,
    #[serde(default)]
    pub job: Option<CrawlJobSpec>,
    #[serde(default)]
    pub result: Option<CrawlJobResult>,
    #[serde(default)]
    pub logs: Option<Vec<CrawlLogEntry>>,
    #[serde(default)]
    pub manual_captcha_required: Option<ManualCaptchaAlert>,
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct ActiveCrawlResponse {
    #[serde(default)]
    pub active: Option<CrawlJobRecord>,
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct CrawlListResponse {
    #[serde(default)]
    pub items: Vec<CrawlJobRecord>,
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct PendingDamaiSummary {
    #[serde(default)]
    pub pending_count: u64,
    #[serde(default)]
    pub checkpoint_count: u64,
    #[serde(default)]
    pub db_pending_count: u64,
    #[serde(default)]
    pub state: String,
    #[serde(default)]
    pub deferred: bool,
    #[serde(default)]
    pub resume_after: Option<String>,
    #[serde(default)]
    pub updated_at: Option<String>,
    #[serde(default)]
    pub last_block_summary: String,
    #[serde(default)]
    pub cities: Vec<String>,
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct PendingCrawlResponse {
    #[serde(default)]
    pub damai: Option<PendingDamaiSummary>,
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct BingtuoPublicSettings {
    #[serde(default)]
    pub username: String,
    #[serde(default)]
    pub has_password: bool,
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct ProxyPublicSettings {
    #[serde(default)]
    pub enabled: bool,
    #[serde(default)]
    pub server: String,
    #[serde(default)]
    pub username: String,
    #[serde(default)]
    pub has_password: bool,
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct PublicSettings {
    #[serde(default)]
    pub bingtuo: BingtuoPublicSettings,
    #[serde(default)]
    pub theme_color: String,
    #[serde(default)]
    pub fruit_captcha_type: i64,
    #[serde(default)]
    pub captcha_mode: String,
    #[serde(default)]
    pub proxy: ProxyPublicSettings,
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct UpdateSettingsResponse {
    #[serde(default)]
    pub success: bool,
    #[serde(default)]
    pub settings: Option<PublicSettings>,
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct BingtuoBalanceResponse {
    #[serde(default)]
    pub configured: bool,
    #[serde(default)]
    pub points: Option<Value>,
    #[serde(default)]
    pub error: String,
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct ProxyTestResponse {
    #[serde(default)]
    pub ok: bool,
    #[serde(default)]
    pub latency_ms: Option<u64>,
    #[serde(default)]
    pub status_code: Option<u16>,
    #[serde(default)]
    pub message: String,
}
