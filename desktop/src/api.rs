//! 本地后端 HTTP 客户端（固定指向 127.0.0.1:8756/api）。

use std::collections::BTreeMap;
use std::io::Read;
use std::time::Duration;

use serde::de::DeserializeOwned;
use serde_json::{Map, Value};
use ureq::Agent;

use crate::backend::BACKEND_PORT;
use crate::models::*;

#[derive(Debug, Clone)]
pub struct ApiError {
    pub status: u16,
    pub code: String,
    pub message: String,
}

impl ApiError {
    pub fn is_license_required(&self) -> bool {
        self.status == 403 && self.code == "LICENSE_REQUIRED"
    }
}

impl std::fmt::Display for ApiError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "{}", self.message)
    }
}

#[derive(Clone)]
pub struct ApiClient {
    agent: Agent,
    base_url: String,
}

impl ApiClient {
    pub fn new() -> Self {
        let config = Agent::config_builder()
            .http_status_as_error(false)
            .timeout_connect(Some(Duration::from_secs(5)))
            .timeout_global(Some(Duration::from_secs(60)))
            .build();
        Self {
            agent: config.into(),
            base_url: format!("http://127.0.0.1:{BACKEND_PORT}/api"),
        }
    }

    pub fn long_running() -> Self {
        let config = Agent::config_builder()
            .http_status_as_error(false)
            .timeout_connect(Some(Duration::from_secs(5)))
            .timeout_global(Some(Duration::from_secs(300)))
            .build();
        Self {
            agent: config.into(),
            base_url: format!("http://127.0.0.1:{BACKEND_PORT}/api"),
        }
    }

    fn url(&self, path: &str) -> String {
        format!("{}{}", self.base_url, path)
    }

    fn parse_json_response<T: DeserializeOwned>(
        &self,
        mut resp: ureq::http::Response<ureq::Body>,
    ) -> Result<T, ApiError> {
        let status = resp.status().as_u16();
        let text = resp
            .body_mut()
            .with_config()
            .limit(64 * 1024 * 1024)
            .read_to_string()
            .map_err(|err| ApiError {
                status,
                code: String::new(),
                message: format!("读取响应失败: {err}"),
            })?;
        if !(200..300).contains(&status) {
            let mut detail = format!("HTTP {status}");
            let mut code = String::new();
            if let Ok(val) = serde_json::from_str::<Value>(&text) {
                if let Some(d) = val.get("detail").and_then(Value::as_str) {
                    detail = d.to_string();
                }
                if let Some(c) = val.get("code").and_then(Value::as_str) {
                    code = c.to_string();
                }
            }
            return Err(ApiError {
                status,
                code,
                message: detail,
            });
        }
        serde_json::from_str(&text).map_err(|err| ApiError {
            status,
            code: String::new(),
            message: format!("解析响应 JSON 失败: {err}"),
        })
    }

    fn get_json<T: DeserializeOwned>(&self, path: &str) -> Result<T, ApiError> {
        let resp = self
            .agent
            .get(&self.url(path))
            .header("Accept", "application/json")
            .call()
            .map_err(|err| ApiError {
                status: 0,
                code: String::new(),
                message: format!("后端连接失败: {err}"),
            })?;
        self.parse_json_response(resp)
    }

    fn post_json<T: DeserializeOwned>(&self, path: &str, body: &Value) -> Result<T, ApiError> {
        let resp = self
            .agent
            .post(&self.url(path))
            .header("Accept", "application/json")
            .send_json(body)
            .map_err(|err| ApiError {
                status: 0,
                code: String::new(),
                message: format!("后端请求失败: {err}"),
            })?;
        self.parse_json_response(resp)
    }

    fn post_empty<T: DeserializeOwned>(&self, path: &str) -> Result<T, ApiError> {
        let resp = self
            .agent
            .post(&self.url(path))
            .header("Accept", "application/json")
            .send_empty()
            .map_err(|err| ApiError {
                status: 0,
                code: String::new(),
                message: format!("后端请求失败: {err}"),
            })?;
        self.parse_json_response(resp)
    }

    pub fn health(&self) -> Result<HealthResponse, ApiError> {
        self.get_json("/health")
    }

    pub fn get_license_status(&self) -> Result<LicenseStatus, ApiError> {
        self.get_json("/license/status")
    }

    pub fn activate_license(
        &self,
        req: &ActivateLicenseRequest,
    ) -> Result<LicenseStatus, ApiError> {
        let val = serde_json::to_value(req).unwrap_or(Value::Null);
        self.post_json("/license/activate", &val)
    }

    pub fn verify_license(&self) -> Result<LicenseStatus, ApiError> {
        self.post_empty("/license/verify")
    }

    pub fn get_local_migration_info(&self) -> Result<LocalMigrationInfo, ApiError> {
        self.get_json("/license/local-data")
    }

    pub fn migrate_local_to_cloud(&self) -> Result<MigrateLocalResponse, ApiError> {
        ApiClient::long_running().post_empty("/license/migrate-local")
    }

    pub fn get_stats(&self) -> Result<StatsResponse, ApiError> {
        self.get_json("/stats")
    }

    pub fn facets(&self) -> Result<FacetsResponse, ApiError> {
        self.get_json("/facets")
    }

    pub fn get_meta(&self, platform: Option<&str>) -> Result<PlatformMetaMap, ApiError> {
        let path = match platform {
            Some(p) if !p.is_empty() => format!("/meta?platform={}", urlencoding::encode(p)),
            _ => "/meta".to_string(),
        };
        let raw: Value = self.get_json(&path)?;
        let mut map = BTreeMap::new();
        if let Some(obj) = raw.as_object() {
            for (k, v) in obj {
                let has_dynamic = v
                    .as_object()
                    .is_some_and(|inner| inner.contains_key("cities_synced_at"));
                if let Ok(mut entry) = serde_json::from_value::<PlatformMetaEntry>(v.clone()) {
                    entry.has_dynamic_cities = has_dynamic;
                    map.insert(k.clone(), entry);
                }
            }
        }
        Ok(map)
    }

    pub fn sync_meta(&self, platform: &str) -> Result<MetaSyncResponse, ApiError> {
        let path = format!("/meta/sync/{}", urlencoding::encode(platform));
        self.post_empty(&path)
    }

    pub fn get_showstart_options(&self) -> Result<ShowstartOptionsResponse, ApiError> {
        self.get_json("/sources/showstart/options")
    }

    pub fn list_shows(&self, params: &Map<String, Value>) -> Result<ShowsListResponse, ApiError> {
        let qs = encode_query(params);
        self.get_json(&format!("/shows{qs}"))
    }

    pub fn update_show(&self, id: &str, patch: &Value) -> Result<ShowItem, ApiError> {
        let path = format!("/shows/{}/update", urlencoding::encode(id));
        self.post_json(&path, patch)
    }

    pub fn preview_clear_data(&self, payload: &Value) -> Result<ClearPreviewResponse, ApiError> {
        self.post_json("/data/clear/preview", payload)
    }

    pub fn clear_data(&self, payload: &Value) -> Result<ClearDataResponse, ApiError> {
        self.post_json("/data/clear", payload)
    }

    pub fn download_export(
        &self,
        fmt: &str,
        params: &Map<String, Value>,
    ) -> Result<Vec<u8>, ApiError> {
        let mut full = params.clone();
        full.insert("fmt".to_string(), Value::String(fmt.to_string()));
        let qs = encode_query(&full);
        let mut resp = self
            .agent
            .get(&self.url(&format!("/export{qs}")))
            .call()
            .map_err(|err| ApiError {
                status: 0,
                code: String::new(),
                message: format!("导出请求失败: {err}"),
            })?;
        let status = resp.status().as_u16();
        if !(200..300).contains(&status) {
            return Err(ApiError {
                status,
                code: String::new(),
                message: format!("导出接口返回 HTTP {status}"),
            });
        }
        let mut out = Vec::new();
        resp.body_mut()
            .as_reader()
            .read_to_end(&mut out)
            .map_err(|err| ApiError {
                status,
                code: String::new(),
                message: format!("读取导出数据失败: {err}"),
            })?;
        Ok(out)
    }

    pub fn start_crawl(&self, payload: &Value) -> Result<CrawlJobRecord, ApiError> {
        self.post_json("/crawl", payload)
    }

    pub fn active_crawl(&self) -> Result<ActiveCrawlResponse, ApiError> {
        self.get_json("/crawl/active")
    }

    pub fn list_crawls(&self) -> Result<CrawlListResponse, ApiError> {
        self.get_json("/crawl")
    }

    pub fn get_crawl(&self, id: &str) -> Result<CrawlJobRecord, ApiError> {
        self.get_json(&format!("/crawl/{}", urlencoding::encode(id)))
    }

    pub fn cancel_crawl(&self, id: &str) -> Result<Value, ApiError> {
        self.post_empty(&format!("/crawl/{}/cancel", urlencoding::encode(id)))
    }

    pub fn pending_crawl(&self) -> Result<PendingCrawlResponse, ApiError> {
        self.get_json("/crawl/pending")
    }

    pub fn resume_pending_crawl(&self, payload: &Value) -> Result<CrawlJobRecord, ApiError> {
        self.post_json("/crawl/resume-pending", payload)
    }

    pub fn get_settings(&self) -> Result<PublicSettings, ApiError> {
        self.get_json("/settings")
    }

    pub fn update_settings(&self, payload: &Value) -> Result<UpdateSettingsResponse, ApiError> {
        self.post_json("/settings", payload)
    }

    pub fn get_bingtuo_credentials(&self) -> Result<BingtuoPublicSettings, ApiError> {
        self.get_json("/settings/bingtuo")
    }

    pub fn get_bingtuo_password(&self) -> Result<BingtuoPasswordResponse, ApiError> {
        self.get_json("/settings/bingtuo/password")
    }

    pub fn get_bingtuo_balance(&self) -> Result<BingtuoBalanceResponse, ApiError> {
        self.get_json("/settings/bingtuo/balance")
    }

    pub fn test_proxy(&self, payload: &Value) -> Result<ProxyTestResponse, ApiError> {
        self.post_json("/settings/proxy/test", payload)
    }
}

impl Default for ApiClient {
    fn default() -> Self {
        Self::new()
    }
}

fn encode_query(params: &Map<String, Value>) -> String {
    let mut pairs = Vec::new();
    for (k, v) in params {
        let val_str = match v {
            Value::Null => continue,
            Value::String(s) if s.is_empty() => continue,
            Value::String(s) => s.clone(),
            Value::Bool(b) => b.to_string(),
            Value::Number(n) => n.to_string(),
            other => other.to_string(),
        };
        pairs.push(format!(
            "{}={}",
            urlencoding::encode(k),
            urlencoding::encode(&val_str)
        ));
    }
    if pairs.is_empty() {
        String::new()
    } else {
        format!("?{}", pairs.join("&"))
    }
}
