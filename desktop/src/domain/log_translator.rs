//! 引擎日志汉化与 TXT 导出构建（与原 logTranslator.js 及 CrawlView 导出逻辑保持一致）。

use std::sync::LazyLock;

use chrono::{DateTime, Local};
use regex::{Captures, Regex};

use crate::domain::source_catalog::{format_datetime_full, source_label_owned};
use crate::models::{CrawlJobRecord, CrawlJobResult};

fn platform_label(value: &str) -> &'static str {
    match value.trim().to_ascii_lowercase().as_str() {
        "damai" => "大麦网",
        "maoyan" => "猫眼",
        "showstart" => "秀动",
        _ => "采集平台",
    }
}

macro_rules! re {
    ($pat:expr) => {
        LazyLock::new(|| Regex::new($pat).expect("valid log translation regex"))
    };
}

static R_SUB_INVALID: LazyLock<Regex> = re!(r"(?i)subpage invalid response item=(\w+).*");
static R_SUB_EMPTY: LazyLock<Regex> = re!(r"(?i)subpage empty response item=(\w+).*");
static R_SUB_FAIL: LazyLock<Regex> = re!(r"(?i)subpage request failed item=(\w+).*");
static R_SUB_RESP_FAIL: LazyLock<Regex> = re!(r"(?i)subpage response fail item=(\w+).*");
static R_SUB_HTTP: LazyLock<Regex> = re!(r"(?i)subpage http (\d+) item=(\w+).*");
static R_SUB_PARSE: LazyLock<Regex> = re!(r"(?i)subpage parse failed item=(\w+).*");
static R_SUB_RETRY: LazyLock<Regex> =
    re!(r"(?i)subpage retry scheduled item=(\w+) label=(\S+) attempt=(\d+/\d+) retry_in=([\d.]+)s");
static R_SUB_MISMATCH: LazyLock<Regex> =
    re!(r"(?i)subpage semantic mismatch item=(\w+) label=(\S+).*");
static R_SUB_EXHAUSTED: LazyLock<Regex> =
    re!(r"(?i)subpage retries exhausted item=(\w+) label=(\S+).*");
static R_MOBILE_FALLBACK: LazyLock<Regex> =
    re!(r"(?i)damai mobile detail fallback item=(\w+) url=(\S+) reason=.*");
static R_MOBILE_SUCCESS: LazyLock<Regex> =
    re!(r"(?i)damai mobile detail success item=(\w+) url=(\S+) sessions=(\d+)");
static R_MOBILE_FAILED: LazyLock<Regex> =
    re!(r"(?i)damai mobile detail failed item=(\w+) attempt=(\d+/\d+) reason=.*");
static R_MOBILE_RETRY: LazyLock<Regex> =
    re!(r"(?i)damai mobile detail retry item=(\w+) attempt=(\d+/\d+) retry_in=([\d.]+)s");
static R_MOBILE_EXHAUSTED: LazyLock<Regex> =
    re!(r"(?i)damai mobile detail exhausted item=(\w+) attempts=(\d+) reason=.*");
static R_DETAIL_SKIPPED: LazyLock<Regex> = re!(r"(?i)damai detail skipped item=(\w+) reason=.*");
static R_DETAIL_BATCH_DONE: LazyLock<Regex> =
    re!(r"(?i)damai detail batch done success=(\d+) skipped=(\d+) total=(\d+)");
static R_DETAIL_PROCESSING: LazyLock<Regex> =
    re!(r"(?i)damai detail processing (\d+/\d+) id=(\w+)");
static R_DETAIL_PROJ_RETRY: LazyLock<Regex> =
    re!(r"(?i)damai detail project retry item=(\w+) attempt=(\d+/\d+) cooldown=([\d.]+)s reason=.*");
static R_DETAIL_REJECTED: LazyLock<Regex> =
    re!(r"(?i)damai detail rejected item=(\w+) attempts=(\d+) reason=.*");
static R_SOURCE_PERSISTED: LazyLock<Regex> =
    re!(r"(?i)source (damai|maoyan|showstart) item=(\S+) persisted sessions=(\d+) rows=(\d+)");
static R_DAMAI_DETAIL_ITEM: LazyLock<Regex> = re!(
    r"(?i)damai detail item=(\S+) venue=(.*?) addr=(.*?) sessions=(\d+)(?: complete=(\S+) dates=(\d+/\d+) ticket_sessions=(\d+/\d+))? troupe=(.*?) organizers=.*"
);
static R_DETAIL_PROGRESS: LazyLock<Regex> = re!(r"(?i)damai detail progress (\d+/\d+) id=(\w+)");
static R_LIST_CHECKPOINT: LazyLock<Regex> = re!(
    r"(?i)source (damai|maoyan|showstart) list checkpoint persisted projects=(\d+)(?:\s+pending_rows=(\d+))?"
);
static R_INC_SKIP: LazyLock<Regex> =
    re!(r"(?i)damai detail incremental skip total=(\d+) skipped=(\d+) fetch=(\d+) ttl_hours=(\S+)");
static R_BATCH_CAPPED: LazyLock<Regex> =
    re!(r"(?i)damai detail batch capped queued=(\d+) limit=(\d+) deferred=(\d+)");
static R_STAGE_COOLDOWN: LazyLock<Regex> =
    re!(r"(?i)damai detail stage cooldown wait=([\d.]+)s items=(\d+)");
static R_BATCH_REST: LazyLock<Regex> =
    re!(r"(?i)damai detail batch rest requests=(\d+) wait=([\d.]+)s");
static R_REQ_BUDGET: LazyLock<Regex> = re!(
    r"(?i)damai detail request budget reached completed=(\d+) requests=(\d+)/(\d+) remaining=(\d+)"
);
static R_ENRICH_DONE_FULL: LazyLock<Regex> =
    re!(r"(?i)damai detail enrich done success=(\d+) pending=(\d+) with_sessions=(\d+)");
static R_ENRICH_DONE_SHORT: LazyLock<Regex> =
    re!(r"(?i)damai detail enrich done with_sessions=(\d+)");
static R_DAMAI_DONE: LazyLock<Regex> = re!(r"(?i)damai done raw=(\d+)");
static R_SAVED_STORAGE_PATH: LazyLock<Regex> = re!(r"(?i)saved storage_state → .*");
static R_SAVED_STORAGE: LazyLock<Regex> = re!(r"(?i)saved storage_state");
static R_LOADED_COOKIES: LazyLock<Regex> =
    re!(r"(?i)loaded cookies for (damai|maoyan|showstart) from .*");
static R_SOURCE_DAMAI_RAW: LazyLock<Regex> = re!(r"(?i)source damai raw=(\d+)");
static R_SOURCE_MAOYAN_RAW: LazyLock<Regex> = re!(r"(?i)source maoyan raw=(\d+)");
static R_SOURCE_ANY_RAW: LazyLock<Regex> = re!(r"(?i)source (.*) raw=(\d+)");
static R_BROWSER_CLEANUP: LazyLock<Regex> = re!(r"(?i)browser cleanup complete");
static R_BROWSER_STOPPED: LazyLock<Regex> = re!(r"(?i)browser stopped");
static R_BROWSER_STARTED_ARGS: LazyLock<Regex> =
    re!(r"(?i)browser started headless=(\S+) proxy=(\S+)");
static R_BROWSER_STARTED: LazyLock<Regex> = re!(r"(?i)browser started");
static R_CRAWL_FINISHED_NEW: LazyLock<Regex> = re!(
    r"(?i)crawl finished raw=(\d+) shows=(\d+) ledger_visible=(\d+) ledger_hidden=(\d+) out=.* errors=(\d+)"
);
static R_CRAWL_FINISHED_OLD: LazyLock<Regex> =
    re!(r"(?i)crawl finished raw=(\d+) shows=(\d+) out=.* errors=(\d+)");
static R_JOB_DONE_STOCK: LazyLock<Regex> = re!(
    r"(?i)crawl job done id=(\w+) shows=(\d+) ledger_visible=(\d+) ledger_hidden=(\d+) errors=(\d+) duplicates=(\d+) new=(\d+) db_before=(\d+) db_after=(\d+) db_visible_before=(\d+) db_visible_after=(\d+)"
);
static R_JOB_DONE_VIS: LazyLock<Regex> = re!(
    r"(?i)crawl job done id=(\w+) shows=(\d+) ledger_visible=(\d+) ledger_hidden=(\d+) errors=(\d+)"
);
static R_JOB_DONE_OLD: LazyLock<Regex> =
    re!(r"(?i)crawl job done id=(\w+) shows=(\d+) errors=(\d+)");
static R_FETCHING_PAGE: LazyLock<Regex> = re!(r"(?i)fetching page (\d+)");
static R_FETCHING_LIST: LazyLock<Regex> = re!(r"(?i)fetching list");
static R_INIT_BROWSER: LazyLock<Regex> = re!(r"(?i)initializing browser");
static R_MAOYAN_FETCH: LazyLock<Regex> = re!(r"(?i)maoyan fetching page=(\d+)");
static R_MAOYAN_CRAWL: LazyLock<Regex> =
    re!(r"(?i)maoyan crawl city=(\S+) keyword=(\S+) pages=(\S+)");
static R_MAOYAN_PAGE: LazyLock<Regex> =
    re!(r"(?i)maoyan page=(\d+) records=(\d+) new_items=(\d+)");
static R_MAOYAN_MOBILE: LazyLock<Regex> = re!(
    r"(?i)maoyan mobile API crawl: city=(\S+) cityId=(\S+)(?: category=.*? categoryId=\S+)? keyword=(.*)"
);
static R_MAOYAN_FIN: LazyLock<Regex> =
    re!(r"(?i)maoyan crawl finished: city=(\S+) total_items=(\d+)");
static R_MAOYAN_DONE: LazyLock<Regex> = re!(r"(?i)maoyan done raw=(\d+)");
static R_BINGTOP_CREDS: LazyLock<Regex> = re!(r"(?i)bingtop needs username \+ password");
static R_MAOYAN_CONGESTED: LazyLock<Regex> = re!(r"(?i)maoyan detail (?:congested|blocked) id=\S+.*");
static R_MAOYAN_FAILED_500: LazyLock<Regex> =
    re!(r"(?i)maoyan detail failed id=\S+ error=.*?(?:500|前方拥堵).*");
static R_MAOYAN_ZH_500: LazyLock<Regex> = re!(r".*猫眼.*?（(?:网络)?状态码：500）.*");

pub fn translate_log_text(raw: &str) -> String {
    if raw.is_empty() {
        return String::new();
    }
    let mut text = raw.to_string();

    text = R_SUB_INVALID
        .replace_all(&text, "详情响应暂不可用，已进入自动重试（项目编号：$1）")
        .into_owned();
    text = R_SUB_EMPTY
        .replace_all(&text, "详情响应暂时为空，已进入自动重试（项目编号：$1）")
        .into_owned();
    text = R_SUB_FAIL
        .replace_all(&text, "详情请求暂时不可用，已进入自动重试（项目编号：$1）")
        .into_owned();
    text = R_SUB_RESP_FAIL
        .replace_all(&text, "详情业务响应暂时不可用，已进入自动重试（项目编号：$1）")
        .into_owned();
    text = R_SUB_HTTP
        .replace_all(
            &text,
            "详情请求收到网络状态码 $1，已进入自动重试（项目编号：$2）",
        )
        .into_owned();
    text = R_SUB_PARSE
        .replace_all(&text, "详情响应格式曾暂不可用（项目编号：$1，旧日志）")
        .into_owned();
    text = R_SUB_RETRY
        .replace_all(&text, "详情自动重试：ID $1，子项 $2，第 $3 次，等待 $4 秒")
        .into_owned();
    text = R_SUB_MISMATCH
        .replace_all(&text, "详情子项内容不匹配，已进入自动重试 (ID: $1，子项: $2)")
        .into_owned();
    text = R_SUB_EXHAUSTED
        .replace_all(
            &text,
            "子请求重试已耗尽，将切换大麦移动端详情 (ID: $1，子项: $2)",
        )
        .into_owned();
    text = R_MOBILE_FALLBACK
        .replace_all(&text, "PC 详情不可用，已切换大麦移动端（项目编号：$1，地址：$2）")
        .into_owned();
    text = R_MOBILE_SUCCESS
        .replace_all(
            &text,
            "大麦移动端详情获取成功（项目编号：$1，场次：$3 个，地址：$2）",
        )
        .into_owned();
    text = R_MOBILE_FAILED
        .replace_all(&text, "大麦移动端详情暂时失败（项目编号：$1，尝试：$2）")
        .into_owned();
    text = R_MOBILE_RETRY
        .replace_all(
            &text,
            "大麦移动端详情自动重试（项目编号：$1，第 $2 次，等待 $3 秒）",
        )
        .into_owned();
    text = R_MOBILE_EXHAUSTED
        .replace_all(&text, "大麦移动端详情重试已耗尽（项目编号：$1，已尝试 $2 次）")
        .into_owned();
    text = R_DETAIL_SKIPPED
        .replace_all(&text, "大麦网详情获取失败，已跳过项目 $1 并继续下一个")
        .into_owned();
    text = R_DETAIL_BATCH_DONE
        .replace_all(&text, "大麦网详情批次完成：成功 $1 个，跳过 $2 个，共 $3 个")
        .into_owned();
    text = R_DETAIL_PROCESSING
        .replace_all(&text, "正在处理大麦网详情：$1（项目编号：$2）")
        .into_owned();
    text = R_DETAIL_PROJ_RETRY
        .replace_all(&text, "项目详情整体重试：ID $1，第 $2 次，冷却 $3 秒")
        .into_owned();
    text = R_DETAIL_REJECTED
        .replace_all(&text, "项目详情完整性校验未通过，已拒绝入库 (ID: $1，尝试 $2 轮)")
        .into_owned();
    text = R_SOURCE_PERSISTED
        .replace_all(&text, |caps: &Captures<'_>| {
            format!(
                "{}项目已入库：项目编号 {}，场次 {} 个，数据 {} 条",
                platform_label(&caps[1]),
                &caps[2],
                &caps[3],
                &caps[4]
            )
        })
        .into_owned();
    text = R_DAMAI_DETAIL_ITEM
        .replace_all(&text, |caps: &Captures<'_>| {
            let venue = if caps[2].trim().is_empty() {
                "未提供"
            } else {
                &caps[2]
            };
            let suffix = if let Some(complete) = caps.get(5) {
                let dates = caps.get(6).map(|m| m.as_str()).unwrap_or("");
                let tickets = caps.get(7).map(|m| m.as_str()).unwrap_or("");
                let ok = if complete.as_str().eq_ignore_ascii_case("true") {
                    "是"
                } else {
                    "否"
                };
                format!("，日期 {dates}，票档场次 {tickets}，完整性：{ok}")
            } else {
                String::new()
            };
            format!(
                "大麦网项目详情处理完成：项目编号 {}，场馆 {}，场次 {} 个{}",
                &caps[1], venue, &caps[4], suffix
            )
        })
        .into_owned();
    text = R_DETAIL_PROGRESS
        .replace_all(&text, "大麦网演出详情页抓取进度: $1 (当前ID: $2)")
        .into_owned();
    text = R_LIST_CHECKPOINT
        .replace_all(&text, |caps: &Captures<'_>| {
            let plat = platform_label(&caps[1]);
            if let Some(pending) = caps.get(3) {
                format!(
                    "{plat}列表已落库保存：项目 {} 个（写入待补详情 {} 条），详情中断后可断点续采",
                    &caps[2],
                    pending.as_str()
                )
            } else {
                format!("{plat}列表已保存断点：项目 {} 个，详情中断后可重新补跑", &caps[2])
            }
        })
        .into_owned();
    text = R_INC_SKIP
        .replace_all(
            &text,
            "大麦网增量过滤：共 $1 个项目，跳过库内近期完整项目 $2 个，本次需补全详情 $3 个（有效期 $4 小时）",
        )
        .into_owned();
    text = R_BATCH_CAPPED
        .replace_all(
            &text,
            "大麦网详情按单批上限执行：待补 $1 个，本批处理 $2 个，其余 $3 个已保留断点，稍后可一键续采",
        )
        .into_owned();
    text = R_STAGE_COOLDOWN
        .replace_all(&text, "大麦网列表采集完成，缓冲等待 $1 秒后开始补全 $2 个项目详情")
        .into_owned();
    text = R_BATCH_REST
        .replace_all(&text, "大麦网详情节流休眠：已连续请求 $1 次，暂停 $2 秒以降低风控触发风险")
        .into_owned();
    text = R_REQ_BUDGET
        .replace_all(
            &text,
            "大麦网本批详情已达安全请求配额：已完成 $1 个项目（累计请求 $2/$3 次），剩余 $4 个待补项目已保存断点，建议休整几分钟后再继续补全",
        )
        .into_owned();
    text = R_ENRICH_DONE_FULL
        .replace_all(&text, "大麦网项目详情补全完成：成功 $1 个，待续补 $2 个，含场次 $3 个")
        .into_owned();
    text = R_ENRICH_DONE_SHORT
        .replace_all(&text, "大麦网演出详情丰富完成，成功提取 $1 个场次")
        .into_owned();
    text = R_DAMAI_DONE
        .replace_all(&text, "大麦网演出列表解析完成，累计获取原始记录 $1 条")
        .into_owned();
    text = R_SAVED_STORAGE_PATH
        .replace_all(&text, "登录凭据和 Cookie 已安全保存")
        .into_owned();
    text = R_SAVED_STORAGE
        .replace_all(&text, "平台登录凭据已安全保存")
        .into_owned();
    text = R_LOADED_COOKIES
        .replace_all(&text, |caps: &Captures<'_>| {
            format!("已加载{}登录凭据", platform_label(&caps[1]))
        })
        .into_owned();
    text = R_SOURCE_DAMAI_RAW
        .replace_all(&text, "大麦网原始数据采集完成：$1 条")
        .into_owned();
    text = R_SOURCE_MAOYAN_RAW
        .replace_all(&text, "猫眼原始数据采集完成：$1 条")
        .into_owned();
    text = R_SOURCE_ANY_RAW
        .replace_all(&text, "采集平台原始数据采集完成：$2 条")
        .into_owned();
    text = R_BROWSER_CLEANUP
        .replace_all(&text, "自动化采集浏览器资源清理完成")
        .into_owned();
    text = R_BROWSER_STOPPED
        .replace_all(&text, "自动化采集浏览器已安全平滑退出")
        .into_owned();
    text = R_BROWSER_STARTED_ARGS
        .replace_all(&text, |caps: &Captures<'_>| {
            let mode = if caps[1].eq_ignore_ascii_case("true") {
                "无界面"
            } else {
                "有界面"
            };
            let proxy = if caps[2].eq_ignore_ascii_case("true") {
                "是"
            } else {
                "否"
            };
            format!("自动化采集浏览器已启动（{mode}，代理：{proxy}）")
        })
        .into_owned();
    text = R_BROWSER_STARTED
        .replace_all(&text, "自动化采集浏览器已成功启动")
        .into_owned();
    text = R_CRAWL_FINISHED_NEW
        .replace_all(&text, |caps: &Captures<'_>| {
            let errors: u64 = caps[5].parse().unwrap_or(0);
            if errors > 0 {
                format!(
                    "数据采集结束（含异常）：原始 {} 条，入库 {} 条、台账可见 {} 条、隐藏展览休闲/体育 {} 条，异常 {} 条",
                    &caps[1], &caps[2], &caps[3], &caps[4], &caps[5]
                )
            } else {
                format!(
                    "数据采集成功结束：原始 {} 条，入库 {} 条、台账可见 {} 条、隐藏展览休闲/体育 {} 条，异常 0 条",
                    &caps[1], &caps[2], &caps[3], &caps[4]
                )
            }
        })
        .into_owned();
    text = R_CRAWL_FINISHED_OLD
        .replace_all(&text, |caps: &Captures<'_>| {
            let errors: u64 = caps[3].parse().unwrap_or(0);
            if errors > 0 {
                format!(
                    "数据采集结束（含异常）：原始 {} 条，规范化入库 {} 条，异常 {} 条",
                    &caps[1], &caps[2], &caps[3]
                )
            } else {
                format!(
                    "数据采集成功结束：原始 {} 条，规范化入库 {} 条，异常 0 条",
                    &caps[1], &caps[2]
                )
            }
        })
        .into_owned();
    text = R_JOB_DONE_STOCK
        .replace_all(&text, |caps: &Captures<'_>| {
            let errors: u64 = caps[5].parse().unwrap_or(0);
            let mut stock = format!(
                "其中与库内数据重复 {} 条、新增 {} 条；库内数据采集前 {} 条、现在 {} 条",
                &caps[6], &caps[7], &caps[8], &caps[9]
            );
            if &caps[10] != &caps[8] || &caps[11] != &caps[9] {
                stock.push_str(&format!("（台账可见 {} → {} 条）", &caps[10], &caps[11]));
            }
            let head = if errors > 0 {
                format!(
                    "采集任务失败（任务编号：{}），入库 {} 条、台账可见 {} 条、隐藏展览休闲/体育 {} 条，异常 {} 条",
                    &caps[1], &caps[2], &caps[3], &caps[4], &caps[5]
                )
            } else {
                format!(
                    "采集任务执行完毕（任务编号：{}），入库 {} 条、台账可见 {} 条、隐藏展览休闲/体育 {} 条",
                    &caps[1], &caps[2], &caps[3], &caps[4]
                )
            };
            format!("{head}；{stock}")
        })
        .into_owned();
    text = R_JOB_DONE_VIS
        .replace_all(&text, |caps: &Captures<'_>| {
            let errors: u64 = caps[5].parse().unwrap_or(0);
            if errors > 0 {
                format!(
                    "采集任务失败（任务编号：{}），入库 {} 条、台账可见 {} 条、隐藏展览休闲/体育 {} 条，异常 {} 条",
                    &caps[1], &caps[2], &caps[3], &caps[4], &caps[5]
                )
            } else {
                format!(
                    "采集任务执行完毕（任务编号：{}），入库 {} 条、台账可见 {} 条、隐藏展览休闲/体育 {} 条",
                    &caps[1], &caps[2], &caps[3], &caps[4]
                )
            }
        })
        .into_owned();
    text = R_JOB_DONE_OLD
        .replace_all(&text, |caps: &Captures<'_>| {
            let errors: u64 = caps[3].parse().unwrap_or(0);
            if errors > 0 {
                format!(
                    "采集任务失败（任务编号：{}），入库 {} 条，异常 {} 条",
                    &caps[1], &caps[2], &caps[3]
                )
            } else {
                format!(
                    "采集任务执行完毕（任务编号：{}），成功入库 {} 条",
                    &caps[1], &caps[2]
                )
            }
        })
        .into_owned();
    text = R_FETCHING_PAGE
        .replace_all(&text, "正在抓取第 $1 页数据...")
        .into_owned();
    text = R_FETCHING_LIST
        .replace_all(&text, "正在获取演出列表页面...")
        .into_owned();
    text = R_INIT_BROWSER
        .replace_all(&text, "正在初始化自动化引擎环境...")
        .into_owned();
    text = R_MAOYAN_FETCH
        .replace_all(&text, "正在采集猫眼第 $1 页")
        .into_owned();
    text = R_MAOYAN_CRAWL
        .replace_all(&text, "开始采集猫眼：城市 $1，关键词 $2，页数 $3")
        .into_owned();
    text = R_MAOYAN_PAGE
        .replace_all(&text, "猫眼第 $1 页采集完成：返回 $2 条，新增 $3 条")
        .into_owned();
    text = R_MAOYAN_MOBILE
        .replace_all(&text, "猫眼列表接口已就绪：城市 $1，关键词 $3")
        .into_owned();
    text = R_MAOYAN_FIN
        .replace_all(&text, "猫眼城市采集完成：$1，共 $2 个项目")
        .into_owned();
    text = R_MAOYAN_DONE
        .replace_all(&text, "猫眼列表采集完成：原始项目 $1 个")
        .into_owned();
    text = R_BINGTOP_CREDS
        .replace_all(&text, "冰拓验证码服务配置不完整：请填写用户名和密码")
        .into_owned();
    text = R_MAOYAN_CONGESTED
        .replace_all(&text, "猫眼方提示前方拥堵 请稍后重试")
        .into_owned();
    text = R_MAOYAN_FAILED_500
        .replace_all(&text, "猫眼方提示前方拥堵 请稍后重试")
        .into_owned();
    text = R_MAOYAN_ZH_500
        .replace_all(&text, "猫眼方提示前方拥堵 请稍后重试")
        .into_owned();

    text
}

pub fn state_label(state: &str) -> &'static str {
    match state {
        "pending" => "排队中",
        "running" => "抓取中",
        "succeeded" => "已完成",
        "partial" => "部分完成",
        "failed" => "异常",
        "cancelled" => "已取消",
        _ => "未知",
    }
}

pub fn map_log_level(level: &str) -> &'static str {
    match level.trim().to_ascii_uppercase().as_str() {
        "WARNING" | "WARN" => "WARN",
        "ERROR" | "CRITICAL" => "ERROR",
        "DEBUG" => "DEBUG",
        "SUCCESS" => "SUCCESS",
        _ => "INFO",
    }
}

pub fn map_log_level_label(level: &str) -> &'static str {
    match map_log_level(level) {
        "ERROR" => "错误",
        "WARN" => "警告",
        "DEBUG" => "调试",
        "SUCCESS" => "成功",
        _ => "信息",
    }
}

pub fn task_log_filename(job: &CrawlJobRecord) -> String {
    let id: String = job.id.chars().take(8).collect::<String>().to_uppercase();
    let id = if id.is_empty() { "未知" } else { &id };
    let stamp = job
        .started_at
        .as_deref()
        .or(job.created_at.as_deref())
        .and_then(|s| DateTime::parse_from_rfc3339(s).ok())
        .map(|dt| dt.with_timezone(&Local).format("%Y%m%d_%H%M%S").to_string())
        .unwrap_or_else(|| Local::now().format("%Y%m%d_%H%M%S").to_string());
    let state = state_label(&job.state);
    format!("任务-{id}_{stamp}_{state}.txt")
}

pub fn build_task_log_export(job: &CrawlJobRecord) -> String {
    let rows = job.logs.as_deref().unwrap_or(&[]);
    let task_id = if job.id.is_empty() {
        "未知任务".to_string()
    } else {
        format!(
            "任务-{}",
            job.id.chars().take(8).collect::<String>().to_uppercase()
        )
    };
    let spec = job.job.as_ref();
    let sources = spec
        .map(|s| {
            s.sources
                .iter()
                .map(|code| source_label_owned(code))
                .collect::<Vec<_>>()
                .join("/")
        })
        .filter(|s| !s.is_empty())
        .unwrap_or_else(|| "大麦网".to_string());
    let cities = spec
        .filter(|s| !s.cities.is_empty())
        .map(|s| s.cities.join("、"))
        .unwrap_or_else(|| "全国".to_string());
    let category = spec
        .map(|s| {
            [s.category.as_str(), s.subcategory.as_str()]
                .into_iter()
                .filter(|v| !v.is_empty())
                .collect::<Vec<_>>()
                .join("/")
        })
        .filter(|s| !s.is_empty())
        .unwrap_or_else(|| "全部分类".to_string());
    let pages = match spec.and_then(|s| s.max_pages) {
        Some(n) if n > 0 => n.to_string(),
        _ => "全部".to_string(),
    };
    let result: CrawlJobResult = job.result.clone().unwrap_or_default();
    let breakdown_hidden: u64 = result.ledger_hidden_by_category.values().sum();
    let hidden = result.ledger_hidden_count.unwrap_or(breakdown_hidden);
    let visible = result
        .ledger_visible_count
        .unwrap_or_else(|| result.show_count.saturating_sub(hidden));

    let mut lines = vec![
        "大喜演出数据采集 - 任务运行日志".to_string(),
        "========================================".to_string(),
        format!("任务编号：{task_id}"),
        format!("任务状态：{}", state_label(&job.state)),
        format!("目标平台：{sources}"),
        format!("目标城市：{cities}"),
        format!("采集分类：{category}"),
        format!("采集页数：{pages} 页/城"),
        format!("创建时间：{}", format_datetime_full(job.created_at.as_deref())),
        format!("开始时间：{}", format_datetime_full(job.started_at.as_deref())),
        format!("结束时间：{}", format_datetime_full(job.finished_at.as_deref())),
        format!("原始数据：{} 条", result.raw_count),
        format!("入库：{} 条", result.show_count),
    ];

    if let (Some(dup), Some(after)) = (result.duplicate_count, result.db_rows_after) {
        let added = result
            .new_count
            .unwrap_or_else(|| result.show_count.saturating_sub(dup));
        let before = result.db_rows_before.unwrap_or(0);
        lines.push(format!("与库内数据重复：{dup} 条"));
        lines.push(format!("新增：{added} 条"));
        lines.push(format!("库内数据（采集前 → 采集后）：{before} → {after} 条"));
        let vis_before = result.db_visible_before.unwrap_or(before);
        let vis_after = result.db_visible_after.unwrap_or(after);
        if vis_before != before || vis_after != after {
            lines.push(format!(
                "库内台账可见（采集前 → 采集后）：{vis_before} → {vis_after} 条"
            ));
        }
    }

    lines.push(format!("台账可见：{visible} 条"));
    lines.push(format!("隐藏展览休闲/体育：{hidden} 条"));
    lines.push(format!(
        "错误摘要：{}",
        job.error
            .as_deref()
            .filter(|s| !s.is_empty())
            .map(translate_log_text)
            .unwrap_or_else(|| "无".to_string())
    ));
    lines.push(format!("日志条数：{} 条", rows.len()));
    lines.push(String::new());
    lines.push("================ 运行日志 ================".to_string());
    lines.push(String::new());

    for row in rows {
        lines.push(format!(
            "[{}] [{}] {}",
            format_datetime_full(Some(&row.ts)),
            map_log_level_label(&row.level),
            translate_log_text(&row.text)
        ));
    }

    format!("\u{FEFF}{}", lines.join("\r\n"))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn translates_known_engine_logs() {
        assert_eq!(
            translate_log_text("browser started headless=false proxy=true"),
            "自动化采集浏览器已启动（有界面，代理：是）"
        );
        assert_eq!(
            translate_log_text("damai detail batch done success=12 skipped=1 total=13"),
            "大麦网详情批次完成：成功 12 个，跳过 1 个，共 13 个"
        );
        assert_eq!(
            translate_log_text("maoyan detail congested id=999"),
            "猫眼方提示前方拥堵 请稍后重试"
        );
    }
}
