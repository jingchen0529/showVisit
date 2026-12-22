//! 后台异步线程与 CPUI 主线程之间的消息总线。

use std::path::PathBuf;

use crate::backend::BackendState;
use crate::models::*;
use crate::updater::AvailableUpdate;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum MainTab {
    Crawl,
    Shows,
    Settings,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
#[allow(dead_code)]
pub enum ToastKind {
    Info,
    Success,
    Warning,
    Error,
}

#[derive(Debug, Clone)]
pub struct ToastMessage {
    pub kind: ToastKind,
    pub text: String,
}

impl ToastMessage {
    #[allow(dead_code)]
    pub fn info(text: impl Into<String>) -> Self {
        Self { kind: ToastKind::Info, text: text.into() }
    }
    pub fn success(text: impl Into<String>) -> Self {
        Self { kind: ToastKind::Success, text: text.into() }
    }
    pub fn warn(text: impl Into<String>) -> Self {
        Self { kind: ToastKind::Warning, text: text.into() }
    }
    pub fn error(text: impl Into<String>) -> Self {
        Self { kind: ToastKind::Error, text: text.into() }
    }
}

#[derive(Debug, Clone)]
pub enum AppEvent {
    BackendReady(BackendState),
    HealthChecked(Result<HealthResponse, String>),
    LicenseStatusLoaded(Result<LicenseStatus, String>),
    LicenseActivated(Result<LicenseStatus, String>),
    LicenseVerified(Result<LicenseStatus, String>),
    LicenseLocked(String),
    LocalMigrationInfoLoaded(Result<LocalMigrationInfo, String>),
    LocalMigrationDone(Result<MigrateLocalResponse, String>),

    // Crawl view
    PlatformMetaLoaded(Result<PlatformMetaMap, String>),
    DynamicCitySynced {
        platform: String,
        result: Result<PlatformMetaMap, String>,
    },
    ShowstartOptionsLoaded(Result<ShowstartOptionsResponse, String>),
    StatsLoaded(Result<StatsResponse, String>),
    JobsRefreshed {
        active: Option<CrawlJobRecord>,
        list: Vec<CrawlJobRecord>,
        detail: Option<CrawlJobRecord>,
    },
    PendingDamaiLoaded(PendingDamaiSummary),
    CrawlStarted {
        result: Result<CrawlJobRecord, String>,
        success_hint: String,
    },
    CrawlResumed {
        result: Result<CrawlJobRecord, String>,
        success_hint: String,
    },
    CrawlCancelled(Result<(), String>),
    CrawlBingtuoBalance(Result<BingtuoBalanceResponse, String>),

    // Shows view
    FacetsLoaded(Result<FacetsResponse, String>),
    ShowsLoaded {
        preserve_on_error: bool,
        notify_refresh: bool,
        result: Result<ShowsListResponse, String>,
    },
    ShowUpdated(Result<ShowItem, String>),
    SingleShowDeleted {
        id: String,
        result: Result<ClearDataResponse, String>,
    },
    ClearPreviewLoaded {
        seq: u64,
        result: Result<ClearPreviewResponse, String>,
    },
    DataCleared(Result<ClearDataResponse, String>),
    ExportFinished {
        path: PathBuf,
        scope_text: String,
        result: Result<(), String>,
    },

    // Settings view
    SettingsLoaded {
        settings: Result<PublicSettings, String>,
        password: Option<String>,
    },
    SettingsSaved {
        clearing_bingtuo_pass: bool,
        new_bingtuo_pass: String,
        result: Result<UpdateSettingsResponse, String>,
    },
    SettingsBalanceLoaded(Result<BingtuoBalanceResponse, String>),
    ProxyTested(Result<ProxyTestResponse, String>),
    MetaSynced {
        platform: String,
        result: Result<MetaSyncResponse, String>,
    },

    // Updater
    UpdateCheckFinished {
        silent: bool,
        result: Result<Option<AvailableUpdate>, String>,
    },
    UpdateDownloadProgress(u8),
    UpdateInstallFinished(Result<(), String>),
}
