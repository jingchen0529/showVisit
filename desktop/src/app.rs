//! 根应用组件 `DaolueApp`：协调后端生命周期、单实例、轮询、事件总线、导航栏与三大业务视图。

use std::collections::VecDeque;
use std::sync::mpsc::{self, Receiver, Sender};
use std::thread;
use std::time::{Duration, Instant};

use cpui::{App, AppControl, IconName, Ui, Waker, Window};
use cpui_desktop::SingleInstance;

use crate::api::{ApiClient, ApiError};
use crate::backend::{BackendManager, BackendState};
use crate::config::{DesktopPrefs, ReleaseConfig};
use crate::device::{self, DeviceIdentity};
use crate::domain::source_catalog::needs_showstart_metadata;
use crate::events::{AppEvent, MainTab, ToastKind, ToastMessage};
use crate::image_cache::ImageCache;
use crate::models::{BingtuoBalanceResponse, HealthResponse, LicenseStatus, LocalMigrationInfo};
use crate::open_url::open_external_url;
use crate::theme::{build_themes, status_soft_bg, to_cpui_appearance};
use crate::updater::{self, AvailableUpdate};
use crate::views::crawl_view::{CrawlAction, CrawlViewState};
use crate::views::license_unlock::{LicenseUnlockAction, LicenseUnlockState};
use crate::views::settings_view::{
    SettingsAction, SettingsSection, SettingsViewState, UpdateStatus,
};
use crate::views::show_modals::{DIALOG_DELETE_SINGLE, DIALOG_EDIT};
use crate::views::shows_view::{ShowsAction, ShowsViewState};

pub struct DaolueApp {
    release_config: ReleaseConfig,
    prefs: DesktopPrefs,
    single_instance: Option<SingleInstance>,
    backend: BackendManager,
    backend_state: BackendState,
    api: ApiClient,
    image_cache: ImageCache,

    tx: Sender<AppEvent>,
    rx: Receiver<AppEvent>,
    waker: Option<Waker>,
    initialized: bool,
    initial_data_loaded: bool,
    silent_update_scheduled: bool,
    pending_quit: bool,

    current_tab: MainTab,
    health: Option<HealthResponse>,
    health_error: String,

    license_status: Option<LicenseStatus>,
    license_checking: bool,
    local_device: DeviceIdentity,
    local_migration: Option<LocalMigrationInfo>,
    dismissed_migration_banner: bool,
    available_update: Option<AvailableUpdate>,

    license_view: LicenseUnlockState,
    crawl_view: CrawlViewState,
    shows_view: ShowsViewState,
    settings_view: SettingsViewState,

    pending_toasts: VecDeque<ToastMessage>,
    pending_close_dialogs: Vec<&'static str>,
    theme_dirty: bool,

    last_health_poll: Instant,
    last_crawl_poll: Instant,
}

impl DaolueApp {
    pub fn new(
        release_config: ReleaseConfig,
        prefs: DesktopPrefs,
        single_instance: SingleInstance,
        backend: BackendManager,
    ) -> Self {
        let (tx, rx) = mpsc::channel();
        let shows_view = ShowsViewState::new(&prefs.visible_columns);
        let settings_view = SettingsViewState::new(&prefs.theme_color, prefs.appearance);
        let local_device = device::collect_device_identity();

        Self {
            release_config,
            prefs,
            single_instance: Some(single_instance),
            backend,
            backend_state: BackendState::Starting,
            api: ApiClient::new(),
            image_cache: ImageCache::new(),
            tx,
            rx,
            waker: None,
            initialized: false,
            initial_data_loaded: false,
            silent_update_scheduled: false,
            pending_quit: false,
            current_tab: MainTab::Crawl,
            health: None,
            health_error: String::new(),
            license_status: None,
            license_checking: true,
            local_device,
            local_migration: None,
            dismissed_migration_banner: false,
            available_update: None,
            license_view: LicenseUnlockState::default(),
            crawl_view: CrawlViewState::default(),
            shows_view,
            settings_view,
            pending_toasts: VecDeque::new(),
            pending_close_dialogs: Vec::new(),
            theme_dirty: false,
            last_health_poll: Instant::now() - Duration::from_secs(20),
            last_crawl_poll: Instant::now() - Duration::from_secs(10),
        }
    }

    fn emit_async<F>(&self, work: F)
    where
        F: FnOnce(ApiClient, Sender<AppEvent>, Option<Waker>) + Send + 'static,
    {
        let api = self.api.clone();
        let tx = self.tx.clone();
        let waker = self.waker.clone();
        thread::spawn(move || {
            work(api, tx, waker);
        });
    }

    fn push_toast(&mut self, msg: ToastMessage) {
        self.pending_toasts.push_back(msg);
    }

    fn start_backend_boot(&mut self) {
        self.backend_state = BackendState::Starting;
        let version = self.release_config.version.clone();
        let tx = self.tx.clone();
        let waker = self.waker.clone();
        self.backend.start_async(version, move |state| {
            let _ = tx.send(AppEvent::BackendReady(state));
            if let Some(w) = waker {
                w.wake();
            }
        });
    }

    fn bootstrap_after_backend_ready(&mut self) {
        if self.initial_data_loaded {
            return;
        }
        self.initial_data_loaded = true;
        self.spawn_health_check();
        self.spawn_license_status();
        self.spawn_load_platform_meta();
        self.spawn_crawl_bingtuo_and_balance();
        self.spawn_refresh_stats();
        self.spawn_refresh_jobs();
        self.spawn_refresh_pending_damai();
        self.spawn_load_facets();
        self.spawn_fetch_shows(false, false);
        self.spawn_load_settings();
        if needs_showstart_metadata(&self.crawl_view.selected_platform_tab) {
            self.spawn_load_showstart_options();
        }
        if !self.silent_update_scheduled {
            self.silent_update_scheduled = true;
            let cfg = self.release_config.clone();
            let tx = self.tx.clone();
            let waker = self.waker.clone();
            thread::spawn(move || {
                thread::sleep(Duration::from_secs(4));
                let result = updater::check_for_update(&cfg);
                let _ = tx.send(AppEvent::UpdateCheckFinished {
                    silent: true,
                    result,
                });
                if let Some(w) = waker {
                    w.wake();
                }
            });
        }
    }

    fn spawn_health_check(&mut self) {
        self.last_health_poll = Instant::now();
        self.emit_async(|api, tx, waker| {
            let res = api.health().map_err(|e| e.message);
            let _ = tx.send(AppEvent::HealthChecked(res));
            if let Some(w) = waker {
                w.wake();
            }
        });
    }

    fn spawn_license_status(&self) {
        self.emit_async(|api, tx, waker| {
            let res = api.get_license_status().map_err(|e| e.message);
            let _ = tx.send(AppEvent::LicenseStatusLoaded(res));
            if let Some(w) = waker {
                w.wake();
            }
        });
    }

    fn spawn_local_migration_info(&self) {
        self.emit_async(|api, tx, waker| {
            let res = api.get_local_migration_info().map_err(|e| e.message);
            let _ = tx.send(AppEvent::LocalMigrationInfoLoaded(res));
            if let Some(w) = waker {
                w.wake();
            }
        });
    }

    fn spawn_load_platform_meta(&mut self) {
        self.crawl_view.platform_meta_loading = true;
        self.emit_async(|api, tx, waker| {
            let res = api.get_meta(None).map_err(|e| {
                if e.is_license_required() {
                    let _ = tx.send(AppEvent::LicenseLocked(e.message.clone()));
                }
                e.message
            });
            let _ = tx.send(AppEvent::PlatformMetaLoaded(res));
            if let Some(w) = waker {
                w.wake();
            }
        });
    }

    fn spawn_sync_dynamic_cities(&mut self, sources: Vec<String>) {
        if sources.is_empty() {
            return;
        }
        for s in &sources {
            self.crawl_view.city_catalog_loading.insert(s.clone());
        }
        self.emit_async(move |api, tx, waker| {
            for source in sources {
                let result = match api.sync_meta(&source) {
                    Ok(_) => api.get_meta(Some(&source)).map_err(|e| e.message),
                    Err(e) => Err(e.message),
                };
                let _ = tx.send(AppEvent::DynamicCitySynced {
                    platform: source,
                    result,
                });
                if let Some(w) = &waker {
                    w.wake();
                }
            }
        });
    }

    fn spawn_load_showstart_options(&self) {
        self.emit_async(|api, tx, waker| {
            let res = api.get_showstart_options().map_err(|e| e.message);
            let _ = tx.send(AppEvent::ShowstartOptionsLoaded(res));
            if let Some(w) = waker {
                w.wake();
            }
        });
    }

    fn spawn_refresh_stats(&self) {
        self.emit_async(|api, tx, waker| {
            let res = api.get_stats().map_err(|e| e.message);
            let _ = tx.send(AppEvent::StatsLoaded(res));
            if let Some(w) = waker {
                w.wake();
            }
        });
    }

    fn spawn_refresh_jobs(&mut self) {
        self.last_crawl_poll = Instant::now();
        let selected_id = self.crawl_view.selected_job_id.clone();
        self.emit_async(move |api, tx, waker| {
            let active = api.active_crawl().ok().and_then(|r| r.active);
            let list = api.list_crawls().map(|r| r.items).unwrap_or_default();
            let need_detail_id = if active.is_some()
                && (selected_id.is_empty()
                    || active.as_ref().is_some_and(|a| a.id == selected_id))
            {
                None
            } else if !selected_id.is_empty() {
                Some(selected_id)
            } else {
                list.first().map(|j| j.id.clone())
            };
            let detail = need_detail_id.and_then(|id| api.get_crawl(&id).ok());
            let _ = tx.send(AppEvent::JobsRefreshed {
                active,
                list,
                detail,
            });
            if let Some(w) = waker {
                w.wake();
            }
        });
    }

    fn spawn_refresh_pending_damai(&self) {
        self.emit_async(|api, tx, waker| {
            if let Ok(resp) = api.pending_crawl()
                && let Some(damai) = resp.damai
            {
                let _ = tx.send(AppEvent::PendingDamaiLoaded(damai));
                if let Some(w) = waker {
                    w.wake();
                }
            }
        });
    }

    fn spawn_crawl_bingtuo_and_balance(&mut self) {
        self.crawl_view.bingtuo_balance_state =
            crate::views::crawl_view::BingtuoBalanceState::Loading;
        self.emit_async(|api, tx, waker| {
            if let Ok(info) = api.get_bingtuo_credentials()
                && (info.username.trim().is_empty() || !info.has_password)
            {
                let _ = tx.send(AppEvent::CrawlBingtuoBalance(Ok(
                    BingtuoBalanceResponse {
                        configured: false,
                        points: None,
                        error: String::new(),
                    },
                )));
                if let Some(w) = waker {
                    w.wake();
                }
                return;
            }
            let bal = api
                .get_bingtuo_balance()
                .map_err(|e| handle_api_err(e, &tx));
            let _ = tx.send(AppEvent::CrawlBingtuoBalance(bal));
            if let Some(w) = waker {
                w.wake();
            }
        });
    }

    fn spawn_load_facets(&self) {
        self.emit_async(|api, tx, waker| {
            let res = api.facets().map_err(|e| e.message);
            let _ = tx.send(AppEvent::FacetsLoaded(res));
            if let Some(w) = waker {
                w.wake();
            }
        });
    }

    fn spawn_fetch_shows(&mut self, preserve_on_error: bool, notify_refresh: bool) {
        self.shows_view.loading = true;
        self.shows_view.error_msg.clear();
        let params = self.shows_view.build_query_params();
        self.emit_async(move |api, tx, waker| {
            let res = api.list_shows(&params).map_err(|e| {
                if e.is_license_required() {
                    let _ = tx.send(AppEvent::LicenseLocked(e.message.clone()));
                }
                e.message
            });
            let _ = tx.send(AppEvent::ShowsLoaded {
                preserve_on_error,
                notify_refresh,
                result: res,
            });
            if let Some(w) = waker {
                w.wake();
            }
        });
    }

    fn spawn_load_settings(&self) {
        self.emit_async(|api, tx, waker| {
            let settings = api.get_settings().map_err(|e| e.message);
            let password = if settings.as_ref().is_ok_and(|s| s.bingtuo.has_password) {
                api.get_bingtuo_password().ok().map(|r| r.password)
            } else {
                None
            };
            let _ = tx.send(AppEvent::SettingsLoaded { settings, password });
            if let Some(w) = waker {
                w.wake();
            }
        });
    }

    fn spawn_check_update(&self, silent: bool) {
        let cfg = self.release_config.clone();
        let tx = self.tx.clone();
        let waker = self.waker.clone();
        thread::spawn(move || {
            let result = updater::check_for_update(&cfg);
            let _ = tx.send(AppEvent::UpdateCheckFinished { silent, result });
            if let Some(w) = waker {
                w.wake();
            }
        });
    }

    fn spawn_install_update(&self, update: AvailableUpdate) {
        let cfg = self.release_config.clone();
        let tx = self.tx.clone();
        let waker = self.waker.clone();
        thread::spawn(move || {
            let res = updater::download_and_verify_update(&cfg, &update, |pct| {
                let _ = tx.send(AppEvent::UpdateDownloadProgress(pct));
                if let Some(w) = &waker {
                    w.wake();
                }
            })
            .and_then(|path| updater::install_verified_update(&path));
            let _ = tx.send(AppEvent::UpdateInstallFinished(res));
            if let Some(w) = waker {
                w.wake();
            }
        });
    }

    fn drain_events(&mut self) {
        while let Ok(evt) = self.rx.try_recv() {
            self.apply_event(evt);
        }
    }

    fn apply_event(&mut self, evt: AppEvent) {
        match evt {
            AppEvent::BackendReady(state) => {
                self.backend_state = state.clone();
                if matches!(state, BackendState::Ready | BackendState::DevExternal) {
                    self.bootstrap_after_backend_ready();
                }
            }
            AppEvent::HealthChecked(res) => match res {
                Ok(h) => {
                    self.health = Some(h);
                    self.health_error.clear();
                }
                Err(e) => {
                    self.health = None;
                    self.health_error = e;
                }
            },
            AppEvent::LicenseStatusLoaded(res) => {
                self.license_checking = false;
                if let Ok(st) = res {
                    self.license_view.sync_from_status(&st);
                    let should_check_mig = st.cloud_enabled && st.unlocked;
                    self.license_status = Some(st);
                    if should_check_mig {
                        self.spawn_local_migration_info();
                    }
                }
            }
            AppEvent::LicenseActivated(res) => {
                self.license_view.submitting = false;
                match res {
                    Ok(st) => {
                        let should_check_mig = st.cloud_enabled && st.unlocked;
                        self.license_status = Some(st);
                        self.license_view.error_message.clear();
                        self.push_toast(ToastMessage::success("桌面端授权激活成功"));
                        self.spawn_health_check();
                        if should_check_mig {
                            self.spawn_local_migration_info();
                        }
                    }
                    Err(e) => {
                        self.license_view.error_message = e;
                    }
                }
            }
            AppEvent::LicenseVerified(res) => {
                self.license_view.verifying = false;
                self.settings_view.license_verifying = false;
                match res {
                    Ok(st) => {
                        let should_check_mig = st.cloud_enabled && st.unlocked;
                        self.license_status = Some(st);
                        self.license_view.error_message.clear();
                        self.push_toast(ToastMessage::success("在线授权校验通过"));
                        if should_check_mig {
                            self.spawn_local_migration_info();
                        }
                    }
                    Err(e) => {
                        self.license_view.error_message = e.clone();
                        self.push_toast(ToastMessage::error(format!("在线授权校验失败：{e}")));
                        self.spawn_license_status();
                    }
                }
            }
            AppEvent::LicenseLocked(detail) => {
                if let Some(st) = &mut self.license_status {
                    st.required = true;
                    st.unlocked = false;
                    st.last_error = detail;
                } else {
                    self.spawn_license_status();
                }
            }
            AppEvent::LocalMigrationInfoLoaded(res) => {
                if let Ok(info) = res {
                    self.local_migration = Some(info);
                }
            }
            AppEvent::LocalMigrationDone(res) => {
                self.settings_view.local_migrating = false;
                match res {
                    Ok(resp) => {
                        if let Some(info) = resp.source_info {
                            self.local_migration = Some(info);
                        } else {
                            self.spawn_local_migration_info();
                        }
                        if let Some(s) = resp.summary {
                            self.push_toast(ToastMessage::success(format!(
                                "历史数据上传完成：新增演出 {} 条，更新 {} 条，未变跳过 {} 条，防劣化保留 {} 条",
                                s.shows_inserted, s.shows_updated, s.shows_unchanged, s.shows_protected
                            )));
                            self.settings_view.last_migration_summary = Some(s);
                        }
                        self.spawn_fetch_shows(true, false);
                    }
                    Err(e) => {
                        self.push_toast(ToastMessage::error(format!("上传本地历史数据失败：{e}")));
                    }
                }
            }

            // Crawl events
            AppEvent::PlatformMetaLoaded(res) => {
                self.crawl_view.platform_meta_loading = false;
                match res {
                    Ok(meta) => {
                        self.crawl_view.platform_meta = Some(meta);
                        self.crawl_view.reconcile_cities(false);
                        let pending = self.crawl_view.pending_dynamic_city_sources();
                        if !pending.is_empty() {
                            self.spawn_sync_dynamic_cities(pending);
                        }
                    }
                    Err(e) => {
                        self.push_toast(ToastMessage::error(format!("获取平台城市与分类失败：{e}")));
                    }
                }
            }
            AppEvent::DynamicCitySynced { platform, result } => {
                self.crawl_view.city_catalog_loading.remove(&platform);
                match result {
                    Ok(updated_map) => {
                        if let Some(meta) = &mut self.crawl_view.platform_meta {
                            for (k, v) in updated_map {
                                meta.insert(k, v);
                            }
                        }
                        self.crawl_view.city_catalog_errors.remove(&platform);
                        self.crawl_view.reconcile_cities(false);
                    }
                    Err(err) => {
                        self.crawl_view.city_catalog_errors.insert(platform, err);
                    }
                }
            }
            AppEvent::ShowstartOptionsLoaded(res) => match res {
                Ok(opts) => {
                    self.crawl_view.showstart_options = opts;
                    self.crawl_view.showstart_options_loaded = true;
                }
                Err(e) => {
                    self.push_toast(ToastMessage::error(format!("获取秀动分类失败：{e}")));
                }
            },
            AppEvent::StatsLoaded(res) => {
                if let Ok(stats) = res {
                    self.crawl_view.apply_stats(stats);
                }
            }
            AppEvent::JobsRefreshed {
                active,
                list,
                detail,
            } => {
                let prev_id = self
                    .crawl_view
                    .active_job
                    .as_ref()
                    .map(|j| j.id.clone())
                    .unwrap_or_default();
                let prev_state = self
                    .crawl_view
                    .active_job
                    .as_ref()
                    .map(|j| j.state.clone())
                    .unwrap_or_default();

                self.crawl_view.jobs = list;
                self.crawl_view.live_job = active.clone();

                let next = if let Some(live) = active
                    && (self.crawl_view.selected_job_id.is_empty()
                        || self.crawl_view.selected_job_id == live.id)
                {
                    self.crawl_view.selected_job_id = live.id.clone();
                    Some(live)
                } else if let Some(d) = detail {
                    self.crawl_view.selected_job_id = d.id.clone();
                    Some(d)
                } else {
                    self.crawl_view.jobs.first().cloned()
                };

                let finished_now = next.as_ref().is_some_and(|j| {
                    !prev_id.is_empty()
                        && j.id == prev_id
                        && j.state != prev_state
                        && matches!(
                            j.state.as_str(),
                            "succeeded" | "partial" | "failed" | "cancelled"
                        )
                });
                self.crawl_view.activate_job_record(next);
                if finished_now {
                    self.spawn_crawl_bingtuo_and_balance();
                    self.spawn_refresh_pending_damai();
                }
            }
            AppEvent::PendingDamaiLoaded(summary) => {
                self.crawl_view.pending_damai = summary;
            }
            AppEvent::CrawlStarted {
                result,
                success_hint,
            } => {
                self.crawl_view.starting = false;
                match result {
                    Ok(job) => {
                        self.crawl_view.selected_job_id = job.id.clone();
                        self.crawl_view.live_job = Some(job.clone());
                        self.crawl_view.activate_job_record(Some(job.clone()));
                        self.crawl_view.jobs.retain(|j| j.id != job.id);
                        self.crawl_view.jobs.insert(0, job);
                        self.push_toast(ToastMessage::success(success_hint));
                        self.spawn_refresh_jobs();
                        self.spawn_refresh_pending_damai();
                    }
                    Err(e) => {
                        self.crawl_view.submit_error = e;
                    }
                }
            }
            AppEvent::CrawlResumed {
                result,
                success_hint,
            } => {
                self.crawl_view.resuming_pending = false;
                match result {
                    Ok(job) => {
                        self.crawl_view.selected_job_id = job.id.clone();
                        self.crawl_view.live_job = Some(job.clone());
                        self.crawl_view.activate_job_record(Some(job.clone()));
                        self.crawl_view.jobs.retain(|j| j.id != job.id);
                        self.crawl_view.jobs.insert(0, job);
                        self.push_toast(ToastMessage::success(success_hint));
                        self.spawn_refresh_jobs();
                        self.spawn_refresh_pending_damai();
                    }
                    Err(e) => {
                        self.crawl_view.submit_error = e.clone();
                        self.push_toast(ToastMessage::error(e));
                    }
                }
            }
            AppEvent::CrawlCancelled(res) => match res {
                Ok(()) => {
                    self.push_toast(ToastMessage::warn("已发出停止采集指令"));
                    self.spawn_refresh_jobs();
                    self.spawn_refresh_pending_damai();
                }
                Err(e) => {
                    self.crawl_view.submit_error = e.clone();
                    self.push_toast(ToastMessage::error(format!("取消失败：{e}")));
                }
            },
            AppEvent::CrawlBingtuoBalance(res) => {
                self.crawl_view.apply_balance(res);
            }

            // Shows events
            AppEvent::FacetsLoaded(res) => {
                if let Ok(facets) = res {
                    self.shows_view.facets = facets;
                }
            }
            AppEvent::ShowsLoaded {
                preserve_on_error,
                notify_refresh,
                result,
            } => {
                self.shows_view.loading = false;
                self.shows_view.refreshing = false;
                match result {
                    Ok(data) => {
                        self.shows_view.total = data.total;
                        self.shows_view.channel_total = data.channel_total.unwrap_or(data.total);
                        self.shows_view.rows = data.items;
                        self.shows_view.error_msg.clear();
                        if notify_refresh {
                            self.push_toast(ToastMessage::success("已刷新最新数据"));
                        }
                    }
                    Err(e) => {
                        self.shows_view.error_msg = e.clone();
                        if !preserve_on_error {
                            self.shows_view.rows.clear();
                            self.shows_view.total = 0;
                            self.shows_view.channel_total = 0;
                        }
                        if notify_refresh {
                            self.push_toast(ToastMessage::error(format!("刷新失败：{e}")));
                        }
                    }
                }
            }
            AppEvent::ShowUpdated(res) => {
                self.shows_view.saving_edit = false;
                match res {
                    Ok(updated) => {
                        if let Some(slot) = self
                            .shows_view
                            .rows
                            .iter_mut()
                            .find(|r| r.id == updated.id)
                        {
                            *slot = updated;
                        }
                        self.pending_close_dialogs.push(DIALOG_EDIT);
                        self.push_toast(ToastMessage::success("演出字段修改已保存"));
                        self.spawn_fetch_shows(true, false);
                        self.spawn_load_facets();
                    }
                    Err(e) => {
                        self.push_toast(ToastMessage::error(format!("保存失败：{e}")));
                    }
                }
            }
            AppEvent::SingleShowDeleted { id, result } => {
                self.shows_view.deleting_row = false;
                match result {
                    Ok(_) => {
                        self.shows_view.rows.retain(|r| r.id != id);
                        self.shows_view.selected_ids.remove(&id);
                        self.shows_view.total = self.shows_view.total.saturating_sub(1);
                        self.shows_view.delete_target = None;
                        self.pending_close_dialogs.push(DIALOG_DELETE_SINGLE);
                        self.push_toast(ToastMessage::success("已删除该条演出记录"));
                        self.spawn_fetch_shows(true, false);
                        self.spawn_load_facets();
                    }
                    Err(e) => {
                        self.push_toast(ToastMessage::error(format!("删除失败：{e}")));
                    }
                }
            }
            AppEvent::ClearPreviewLoaded { seq, result } => {
                if seq == self.shows_view.clear_preview_seq {
                    self.shows_view.clear_preview_loading = false;
                    match result {
                        Ok(preview) => {
                            self.shows_view.clear_preview = Some(preview);
                            self.shows_view.clear_preview_error.clear();
                        }
                        Err(e) => {
                            self.shows_view.clear_preview_error = e;
                        }
                    }
                }
            }
            AppEvent::DataCleared(res) => {
                self.shows_view.clearing = false;
                match res {
                    Ok(resp) => {
                        self.push_toast(ToastMessage::success(format!(
                            "已清除 {} 条演出记录",
                            resp.deleted.shows
                        )));
                        self.shows_view.selected_ids.clear();
                        self.shows_view.confirmed_clear_payload = None;
                        self.spawn_fetch_shows(false, false);
                        self.spawn_load_facets();
                    }
                    Err(e) => {
                        self.push_toast(ToastMessage::error(format!("清除失败：{e}")));
                    }
                }
            }
            AppEvent::ExportFinished {
                path,
                scope_text,
                result,
            } => match result {
                Ok(()) => {
                    let fname = path
                        .file_name()
                        .map(|n| n.to_string_lossy().to_string())
                        .unwrap_or_else(|| path.display().to_string());
                    self.push_toast(ToastMessage::success(format!(
                        "导出成功！{scope_text}演出数据已保存到 {fname}"
                    )));
                }
                Err(e) => {
                    self.push_toast(ToastMessage::error(format!("导出失败：{e}")));
                }
            },

            // Settings events
            AppEvent::SettingsLoaded { settings, password } => {
                if let Ok(data) = settings {
                    let theme_from_server = data.theme_color.clone();
                    self.settings_view.apply_loaded_settings(data, password);
                    if !theme_from_server.is_empty()
                        && self.prefs.theme_color != theme_from_server
                    {
                        self.prefs.theme_color = theme_from_server;
                        self.prefs.save();
                        self.theme_dirty = true;
                    }
                }
            }
            AppEvent::SettingsSaved {
                clearing_bingtuo_pass,
                new_bingtuo_pass,
                result,
            } => {
                self.settings_view.is_saving = false;
                match result {
                    Ok(resp) => {
                        if clearing_bingtuo_pass {
                            self.settings_view.has_password_configured = false;
                            self.settings_view.bingtuo_pass.clear();
                            self.settings_view.saved_bingtuo_pass.clear();
                        } else if !new_bingtuo_pass.trim().is_empty()
                            && new_bingtuo_pass != "••••••••"
                        {
                            self.settings_view.has_password_configured = true;
                            self.settings_view.saved_bingtuo_pass = new_bingtuo_pass;
                        }
                        self.settings_view.saved_bingtuo_user =
                            self.settings_view.bingtuo_user.clone();
                        if let Some(st) = resp.settings {
                            self.settings_view.proxy_enabled = st.proxy.enabled;
                            self.settings_view.proxy_server = st.proxy.server;
                            self.settings_view.proxy_username = st.proxy.username;
                            self.settings_view.proxy_has_password = st.proxy.has_password;
                            self.settings_view.proxy_password = if st.proxy.has_password {
                                "••••••••".to_string()
                            } else {
                                String::new()
                            };
                        }
                        self.push_toast(ToastMessage::success("系统设置已保存成功！"));
                    }
                    Err(e) => {
                        self.push_toast(ToastMessage::error(format!("保存设置失败：{e}")));
                    }
                }
            }
            AppEvent::SettingsBalanceLoaded(res) => {
                match self.settings_view.apply_balance_result(res) {
                    Ok(msg) => self.push_toast(ToastMessage::success(msg)),
                    Err(err) => self.push_toast(ToastMessage::error(err)),
                }
            }
            AppEvent::ProxyTested(res) => {
                self.settings_view.testing_proxy = false;
                match res {
                    Ok(r) => {
                        if r.ok {
                            self.push_toast(ToastMessage::success(r.message.clone()));
                        } else {
                            self.push_toast(ToastMessage::error(r.message.clone()));
                        }
                        self.settings_view.proxy_test_result = Some(r);
                    }
                    Err(e) => {
                        self.settings_view.proxy_test_result =
                            Some(crate::models::ProxyTestResponse {
                                ok: false,
                                latency_ms: None,
                                status_code: None,
                                message: e.clone(),
                            });
                        self.push_toast(ToastMessage::error(format!("代理测试失败：{e}")));
                    }
                }
            }
            AppEvent::MetaSynced { platform, result } => {
                match &result {
                    Ok(data) => {
                        let msg = if data.cities.added > 0 {
                            format!(
                                "城市同步成功：新增 {} 个，共 {} 项",
                                data.cities.added, data.cities.fetched
                            )
                        } else {
                            format!("城市同步成功：{} 个城市已是最新", data.cities.fetched)
                        };
                        self.push_toast(ToastMessage::success(msg));
                    }
                    Err(e) => {
                        self.push_toast(ToastMessage::error(format!("城市同步失败：{e}")));
                    }
                }
                self.settings_view.apply_meta_sync(platform, result);
            }

            // Updater events
            AppEvent::UpdateCheckFinished { silent, result } => match result {
                Ok(Some(upd)) => {
                    self.available_update = Some(upd.clone());
                    self.settings_view.pending_update = Some(upd);
                    self.settings_view.update_status = UpdateStatus::Available;
                    self.settings_view.update_error.clear();
                }
                Ok(None) => {
                    if !silent || self.settings_view.update_status == UpdateStatus::Checking {
                        self.settings_view.update_status = UpdateStatus::UpToDate;
                    }
                }
                Err(e) => {
                    if !silent {
                        self.settings_view.update_status = UpdateStatus::Error;
                        self.settings_view.update_error = e;
                    }
                }
            },
            AppEvent::UpdateDownloadProgress(pct) => {
                self.settings_view.update_progress = pct;
            }
            AppEvent::UpdateInstallFinished(res) => match res {
                Ok(()) => {
                    self.push_toast(ToastMessage::success("更新安装程序已启动，即将退出当前版本"));
                    self.pending_quit = true;
                    if let Some(w) = &self.waker {
                        w.wake();
                    }
                }
                Err(e) => {
                    self.settings_view.update_status = UpdateStatus::Error;
                    self.settings_view.update_error = e.clone();
                    self.push_toast(ToastMessage::error(format!("下载安装失败：{e}")));
                }
            },
        }
    }

    fn on_tab_switch(&mut self, old_tab: MainTab, new_tab: MainTab) {
        if old_tab == new_tab {
            return;
        }
        self.current_tab = new_tab;
        match new_tab {
            MainTab::Crawl => {
                self.spawn_load_platform_meta();
                if old_tab == MainTab::Settings {
                    self.spawn_crawl_bingtuo_and_balance();
                }
            }
            MainTab::Shows => {
                self.spawn_load_facets();
                self.spawn_fetch_shows(true, false);
            }
            MainTab::Settings => {
                self.spawn_load_settings();
                if self
                    .license_status
                    .as_ref()
                    .is_some_and(|s| s.cloud_enabled)
                {
                    self.spawn_local_migration_info();
                }
                if self.settings_view.update_status != UpdateStatus::Downloading {
                    self.spawn_check_update(true);
                }
            }
        }
    }

    fn tick_background_polls(&mut self, ui: &mut Ui<'_>) {
        if !self.initial_data_loaded {
            return;
        }
        let now = Instant::now();
        if now.duration_since(self.last_health_poll) >= Duration::from_secs(10) {
            self.spawn_health_check();
        }
        let need_fast_crawl_poll =
            self.current_tab == MainTab::Crawl || self.crawl_view.is_crawling();
        if need_fast_crawl_poll
            && now.duration_since(self.last_crawl_poll) >= Duration::from_millis(2500)
        {
            self.spawn_refresh_stats();
            self.spawn_refresh_jobs();
            self.spawn_refresh_pending_damai();
        }

        let next_wakeup = if need_fast_crawl_poll {
            Duration::from_millis(2500)
        } else {
            Duration::from_secs(10)
        };
        ui.request_repaint_after(next_wakeup);
    }

    fn flush_toasts_and_dialogs(&mut self, ui: &mut Ui<'_>) {
        while let Some(msg) = self.pending_toasts.pop_front() {
            let toast = ui.toast(&msg.text);
            match msg.kind {
                ToastKind::Info => {
                    toast.primary();
                }
                ToastKind::Success => {
                    toast.success();
                }
                ToastKind::Warning => {
                    toast.warning();
                }
                ToastKind::Error => {
                    toast.danger();
                }
            }
        }
        for key in self.pending_close_dialogs.drain(..) {
            ui.close_dialog(key);
        }
        if self.theme_dirty {
            self.theme_dirty = false;
            let (light, dark) = build_themes(&self.prefs.theme_color);
            ui.set_themes(light, dark);
            ui.set_appearance(to_cpui_appearance(self.prefs.appearance));
        }
    }

    fn render_backend_gate(&mut self, ui: &mut Ui<'_>) {
        let state = self.backend_state.clone();
        let canvas_bg = ui.theme().background;
        let mut retry = false;
        ui.column()
            .fill()
            .bg(canvas_bg)
            .center()
            .p(32)
            .gap(14)
            .children(|ui| {
            match state {
                BackendState::Starting => {
                    ui.spinner().size(28);
                    ui.heading("正在启动本地采集引擎…");
                    ui.text("首次启动需要初始化本地后端服务（127.0.0.1:8756），请稍候。")
                        .text_sm()
                        .muted();
                }
                BackendState::Failed(err) => {
                    ui.card().w(520).p(24).gap(14).children(|ui| {
                        ui.alert(&err).title("本地后端启动失败").danger();
                        ui.row().w_fill().justify_end().children(|ui| {
                            if ui.button("重新启动后端").primary().clicked() {
                                retry = true;
                            }
                        });
                    });
                }
                _ => {}
            }
        });
        if retry {
            self.start_backend_boot();
        }
    }

    fn render_top_header(&mut self, ui: &mut Ui<'_>) {
        let t = ui.theme();
        let mut next_tab = self.current_tab;
        let mut open_update_panel = false;

        ui.column().w_fill().bg(t.surface).children(|ui| {
            ui.row()
                .w_fill()
                .h(56)
                .px(20)
                .justify_between()
                .items_center()
                .gap(16)
                .children(|ui| {
                    // Brand left
                    ui.row().w_fill().gap(10).items_center().children(|ui| {
                        ui.column()
                            .size(30, 30)
                            .rounded_md()
                            .bg(t.accent)
                            .center()
                            .children(|ui| {
                                ui.icon(IconName::Sparkle)
                                    .size(16)
                                    .text_color(t.accent_foreground);
                            });
                        ui.text("演出数据采集")
                            .text_size(15)
                            .font_bold()
                            .text_color(t.foreground);
                        ui.row()
                            .px(7)
                            .py(2)
                            .rounded_full()
                            .bg(t.muted)
                            .border(1, t.border)
                            .children(|ui| {
                                ui.text(format!("v{}", self.release_config.version))
                                    .mono()
                                    .text_sm()
                                    .muted();
                            });
                    });

                    // Center segmented navigation
                    ui.segmented(&mut next_tab)
                        .aria_label("主功能导航")
                        .children(|seg| {
                            seg.item(MainTab::Crawl, "数据采集").icon(IconName::Cloud);
                            seg.item(MainTab::Shows, "数据查询").icon(IconName::Table);
                            seg.item(MainTab::Settings, "系统设置").icon(IconName::Settings);
                        });

                    // Right status badges & update pill
                    ui.row()
                        .w_fill()
                        .justify_end()
                        .gap(8)
                        .items_center()
                        .children(|ui| {
                        if self.health.is_none() && !self.health_error.is_empty() {
                            ui.badge("后端离线").icon(IconName::Warning).danger();
                        }
                        if self
                            .license_status
                            .as_ref()
                            .is_some_and(|s| s.cloud_enabled && s.unlocked)
                        {
                            ui.badge("云端已授权")
                                .icon(IconName::ShieldCheck)
                                .success();
                        }
                        if let Some(upd) = &self.available_update
                            && ui
                                .button(format!("新版本 v{}", upd.version))
                                .icon(IconName::Download)
                                .small()
                                .primary()
                                .clicked()
                        {
                            open_update_panel = true;
                        }
                    });
                });

            ui.separator();
        });

        if next_tab != self.current_tab {
            self.on_tab_switch(self.current_tab, next_tab);
        }
        if open_update_panel {
            self.settings_view.active_section = SettingsSection::Update;
            if let Some(upd) = self.available_update.clone() {
                self.settings_view.pending_update = Some(upd);
                self.settings_view.update_status = UpdateStatus::Available;
            }
            self.on_tab_switch(self.current_tab, MainTab::Settings);
        }
    }

    fn render_migration_banner(&mut self, ui: &mut Ui<'_>) {
        let should_show = self
            .license_status
            .as_ref()
            .is_some_and(|s| s.cloud_enabled && s.unlocked)
            && self
                .local_migration
                .as_ref()
                .is_some_and(|m| m.has_data && !m.already_migrated)
            && !self.dismissed_migration_banner;
        if !should_show {
            return;
        }
        let info = self.local_migration.as_ref().unwrap();
        let text = format!(
            "检测到本机历史数据库留存 {} 场演出、{} 条原始详情与 {} 条采集记录，可一键无损同步至云端共享库（本地原文件将保留作备份）。",
            info.shows, info.raw_items, info.crawl_runs
        );
        let t = ui.theme();

        ui.column()
            .w_fill()
            .bg(status_soft_bg(&t, t.warning))
            .children(|ui| {
                ui.row()
                    .w_fill()
                    .px(20)
                    .py(9)
                    .justify_between()
                    .items_center()
                    .gap(12)
                    .children(|ui| {
                        ui.row().w_fill().gap(8).items_center().children(|ui| {
                            ui.icon(IconName::Info).size(15).text_color(t.warning);
                            ui.text(text).text_sm().w_fill();
                        });
                        ui.row().gap(8).items_center().children(|ui| {
                            if ui.button("去一键上传").primary().small().clicked() {
                                self.settings_view.active_section = SettingsSection::License;
                                self.on_tab_switch(self.current_tab, MainTab::Settings);
                            }
                            if ui.button("稍后").ghost().small().clicked() {
                                self.dismissed_migration_banner = true;
                            }
                        });
                    });
                ui.separator();
            });
    }

    fn handle_crawl_action(&mut self, action: CrawlAction) {
        match action {
            CrawlAction::None => {}
            CrawlAction::RefreshBingtuoBalance => {
                self.spawn_crawl_bingtuo_and_balance();
            }
            CrawlAction::LoadShowstartOptions => {
                self.spawn_load_showstart_options();
            }
            CrawlAction::RetryDynamicCitySync(sources) => {
                self.spawn_sync_dynamic_cities(sources);
            }
            CrawlAction::StartCrawl {
                payload,
                success_hint,
            } => {
                self.emit_async(move |api, tx, waker| {
                    let result = api.start_crawl(&payload).map_err(|e| {
                        if e.is_license_required() {
                            let _ = tx.send(AppEvent::LicenseLocked(e.message.clone()));
                        }
                        e.message
                    });
                    let _ = tx.send(AppEvent::CrawlStarted {
                        result,
                        success_hint,
                    });
                    if let Some(w) = waker {
                        w.wake();
                    }
                });
            }
            CrawlAction::ResumePending {
                payload,
                success_hint,
            } => {
                self.emit_async(move |api, tx, waker| {
                    let result = api.resume_pending_crawl(&payload).map_err(|e| {
                        if e.is_license_required() {
                            let _ = tx.send(AppEvent::LicenseLocked(e.message.clone()));
                        }
                        e.message
                    });
                    let _ = tx.send(AppEvent::CrawlResumed {
                        result,
                        success_hint,
                    });
                    if let Some(w) = waker {
                        w.wake();
                    }
                });
            }
            CrawlAction::CancelCrawl(id) => {
                self.emit_async(move |api, tx, waker| {
                    let res = api.cancel_crawl(&id).map(|_| ()).map_err(|e| e.message);
                    let _ = tx.send(AppEvent::CrawlCancelled(res));
                    if let Some(w) = waker {
                        w.wake();
                    }
                });
            }
            CrawlAction::SaveLogExport { path, content } => match std::fs::write(&path, content) {
                Ok(()) => {
                    let fname = path
                        .file_name()
                        .map(|n| n.to_string_lossy().to_string())
                        .unwrap_or_else(|| path.display().to_string());
                    self.push_toast(ToastMessage::success(format!("当前任务日志已导出：{fname}")));
                }
                Err(e) => {
                    self.push_toast(ToastMessage::error(format!("导出任务日志失败：{e}")));
                }
            },
            CrawlAction::ToastInfo(msg) => self.push_toast(ToastMessage::success(msg)),
            CrawlAction::ToastWarn(msg) => self.push_toast(ToastMessage::warn(msg)),
        }
    }

    fn handle_shows_action(&mut self, action: ShowsAction) {
        match action {
            ShowsAction::None => {}
            ShowsAction::FetchShows { notify_refresh } => {
                self.spawn_fetch_shows(false, notify_refresh);
            }
            ShowsAction::RefreshAll => {
                self.spawn_load_facets();
                self.spawn_fetch_shows(true, true);
            }
            ShowsAction::SaveColumnsPrefs => {
                self.prefs.visible_columns = self.shows_view.visible_columns_map();
                self.prefs.save();
                self.push_toast(ToastMessage::success("表格列配置已保存"));
            }
            ShowsAction::PreviewClear { seq, payload } => {
                self.emit_async(move |api, tx, waker| {
                    let result = api.preview_clear_data(&payload).map_err(|e| e.message);
                    let _ = tx.send(AppEvent::ClearPreviewLoaded { seq, result });
                    if let Some(w) = waker {
                        w.wake();
                    }
                });
            }
            ShowsAction::ExecuteClear(payload) => {
                self.emit_async(move |api, tx, waker| {
                    let res = api.clear_data(&payload).map_err(|e| {
                        if e.is_license_required() {
                            let _ = tx.send(AppEvent::LicenseLocked(e.message.clone()));
                        }
                        e.message
                    });
                    let _ = tx.send(AppEvent::DataCleared(res));
                    if let Some(w) = waker {
                        w.wake();
                    }
                });
            }
            ShowsAction::SaveShowEdit { id, patch } => {
                self.emit_async(move |api, tx, waker| {
                    let res = api.update_show(&id, &patch).map_err(|e| e.message);
                    let _ = tx.send(AppEvent::ShowUpdated(res));
                    if let Some(w) = waker {
                        w.wake();
                    }
                });
            }
            ShowsAction::DeleteSingleShow { id, payload } => {
                self.emit_async(move |api, tx, waker| {
                    let result = api.clear_data(&payload).map_err(|e| e.message);
                    let _ = tx.send(AppEvent::SingleShowDeleted { id, result });
                    if let Some(w) = waker {
                        w.wake();
                    }
                });
            }
            ShowsAction::ExportToPath {
                path,
                params,
                scope_text,
            } => {
                self.emit_async(move |api, tx, waker| {
                    let result = api
                        .download_export("xlsx", &params)
                        .map_err(|e| e.message)
                        .and_then(|bytes| {
                            std::fs::write(&path, bytes).map_err(|e| format!("写入文件失败: {e}"))
                        });
                    let _ = tx.send(AppEvent::ExportFinished {
                        path,
                        scope_text,
                        result,
                    });
                    if let Some(w) = waker {
                        w.wake();
                    }
                });
            }
            ShowsAction::OpenExternal(url) => {
                if let Err(e) = open_external_url(&url) {
                    self.push_toast(ToastMessage::error(format!("打开链接失败：{e}")));
                }
            }
            ShowsAction::ToastError(msg) => self.push_toast(ToastMessage::error(msg)),
        }
    }

    fn handle_settings_action(&mut self, action: SettingsAction) {
        match action {
            SettingsAction::None => {}
            SettingsAction::SaveAll => {
                self.settings_view.is_saving = true;
                let (payload, clearing_bingtuo_pass, new_bingtuo_pass) =
                    self.settings_view.build_save_payload();
                self.emit_async(move |api, tx, waker| {
                    let result = api.update_settings(&payload).map_err(|e| e.message);
                    let _ = tx.send(AppEvent::SettingsSaved {
                        clearing_bingtuo_pass,
                        new_bingtuo_pass,
                        result,
                    });
                    if let Some(w) = waker {
                        w.wake();
                    }
                });
            }
            SettingsAction::ReverifyLicense => {
                self.emit_async(|api, tx, waker| {
                    let res = api.verify_license().map_err(|e| e.message);
                    let _ = tx.send(AppEvent::LicenseVerified(res));
                    if let Some(w) = waker {
                        w.wake();
                    }
                });
            }
            SettingsAction::RefreshLocalData => {
                self.spawn_local_migration_info();
            }
            SettingsAction::RunLocalMigration => {
                self.emit_async(|api, tx, waker| {
                    let res = api.migrate_local_to_cloud().map_err(|e| e.message);
                    let _ = tx.send(AppEvent::LocalMigrationDone(res));
                    if let Some(w) = waker {
                        w.wake();
                    }
                });
            }
            SettingsAction::CheckBingtuoBalance => {
                self.emit_async(|api, tx, waker| {
                    let res = api.get_bingtuo_balance().map_err(|e| e.message);
                    let _ = tx.send(AppEvent::SettingsBalanceLoaded(res));
                    if let Some(w) = waker {
                        w.wake();
                    }
                });
            }
            SettingsAction::TestProxy(payload) => {
                self.emit_async(move |api, tx, waker| {
                    let res = api.test_proxy(&payload).map_err(|e| e.message);
                    let _ = tx.send(AppEvent::ProxyTested(res));
                    if let Some(w) = waker {
                        w.wake();
                    }
                });
            }
            SettingsAction::ThemeChanged { hex, appearance } => {
                self.prefs.theme_color = hex;
                self.prefs.appearance = appearance;
                self.prefs.save();
                self.theme_dirty = true;
            }
            SettingsAction::SyncMeta(platform) => {
                self.emit_async(move |api, tx, waker| {
                    let result = api.sync_meta(&platform).map_err(|e| e.message);
                    let _ = tx.send(AppEvent::MetaSynced { platform, result });
                    if let Some(w) = waker {
                        w.wake();
                    }
                });
            }
            SettingsAction::CheckUpdate { silent } => {
                self.spawn_check_update(silent);
            }
            SettingsAction::InstallUpdate => {
                if let Some(upd) = self.settings_view.pending_update.clone() {
                    self.spawn_install_update(upd);
                }
            }
            SettingsAction::Warn(msg) => {
                self.push_toast(ToastMessage::warn(msg));
            }
            SettingsAction::CopiedFingerprint => {
                self.push_toast(ToastMessage::success("已复制完整本机硬件指纹"));
            }
        }
    }
}

impl App for DaolueApp {
    fn update(&mut self, app: &mut AppControl<'_>) {
        if self.waker.is_none() {
            self.waker = Some(app.waker());
        }
        if !self.initialized {
            self.initialized = true;
            self.start_backend_boot();
        }
        if let Some(instance) = &mut self.single_instance {
            instance.wake_with(app.waker());
            for activation in instance.activations() {
                app.show_window(Window::MAIN);
                app.focus_window_with_token(Window::MAIN, activation.activation_token());
            }
        }
        self.drain_events();

        if self.pending_quit || app.windows().is_empty() {
            drop(self.single_instance.take());
            if let Err(err) = self.backend.stop() {
                eprintln!("[cpui] backend cleanup failed: {err}");
            }
            app.quit();
        }
    }

    fn ui(&mut self, ui: &mut Ui<'_>) {
        if self.waker.is_none() {
            self.waker = Some(ui.waker());
        }
        self.drain_events();
        self.flush_toasts_and_dialogs(ui);

        // 1. Backend booting / failure gate
        if matches!(
            self.backend_state,
            BackendState::Starting | BackendState::Failed(_)
        ) {
            self.render_backend_gate(ui);
            return;
        }

        // 2. Cloud license hard gate
        let is_locked = self
            .license_status
            .as_ref()
            .is_some_and(|s| s.required && !s.unlocked);
        if is_locked {
            match self.license_view.view(
                ui,
                self.license_status.as_ref(),
                &self.local_device,
            ) {
                LicenseUnlockAction::None => {}
                LicenseUnlockAction::Activate(req) => {
                    self.emit_async(move |api, tx, waker| {
                        let res = api.activate_license(&req).map_err(|e| e.message);
                        let _ = tx.send(AppEvent::LicenseActivated(res));
                        if let Some(w) = waker {
                            w.wake();
                        }
                    });
                }
                LicenseUnlockAction::RetryVerify => {
                    self.emit_async(|api, tx, waker| {
                        let res = api.verify_license().map_err(|e| e.message);
                        let _ = tx.send(AppEvent::LicenseVerified(res));
                        if let Some(w) = waker {
                            w.wake();
                        }
                    });
                }
                LicenseUnlockAction::CopiedFingerprint => {
                    self.push_toast(ToastMessage::success("已复制完整硬件指纹"));
                }
            }
            return;
        }

        // 3. Main desktop workspace
        self.tick_background_polls(ui);
        let waker = ui.waker();

        let mut crawl_action = CrawlAction::None;
        let mut shows_action = ShowsAction::None;
        let mut settings_action = SettingsAction::None;

        let canvas_bg = ui.theme().background;
        ui.column().fill().bg(canvas_bg).children(|ui| {
            self.render_top_header(ui);
            self.render_migration_banner(ui);

            ui.column().fill().children(|ui| match self.current_tab {
                MainTab::Crawl => {
                    crawl_action = self.crawl_view.view(ui);
                }
                MainTab::Shows => {
                    shows_action = self.shows_view.view(ui, &self.image_cache, &waker);
                }
                MainTab::Settings => {
                    settings_action = self.settings_view.view(
                        ui,
                        &self.release_config.version,
                        self.license_status.as_ref(),
                        self.local_migration.as_ref(),
                    );
                }
            });
        });

        self.handle_crawl_action(crawl_action);
        self.handle_shows_action(shows_action);
        self.handle_settings_action(settings_action);
    }
}

fn handle_api_err(err: ApiError, tx: &Sender<AppEvent>) -> String {
    if err.is_license_required() {
        let _ = tx.send(AppEvent::LicenseLocked(err.message.clone()));
    }
    err.message
}
