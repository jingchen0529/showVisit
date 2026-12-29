"""任务日志客户可读中文转换。"""

from __future__ import annotations

import pytest

from app.utils.task_log_translation import translate_task_error, translate_task_log


@pytest.mark.parametrize("source,label", [
    ("ncpa", "国家大剧院"), ("bjry", "北京人民艺术剧院"),
    ("cadxy", "长安大戏院"), ("bjjxxys", "吉祥大戏院"),
    ("bjmlfdjy", "梅兰芳大剧院"), ("chinaopera", "中央歌剧院"),
    ("fcchbj", "中山公园音乐堂"), ("poly", "保利票务"),
    ("daeyes", "大眼睛票务"), ("tqpac", "北京天桥艺术中心"),
    ("bjyyt", "北京音乐厅"), ("zgmoys", "中国木偶艺术剧院"),
    ("bjetysjy", "北京儿童艺术剧院"), ("cntc", "中国儿童艺术剧院"),
    ("bjrmjc", "北京人民剧场"),
    ("ailehui", "爱乐汇"), ("tongminghu", "通明湖中演大剧院"),
])
def test_public_source_checkpoint_describes_saved_results_without_fake_resume(source, label):
    translated = translate_task_log(
        f"source {source} list checkpoint persisted projects=1 pending_rows=3"
    )
    assert translated == f"{label}本批采集结果已保存：项目 1 个，数据 3 条；未完整项目可重新采集补全"
    assert "待补详情 3" not in translated
    assert "断点" not in translated


def test_public_source_checkpoint_without_row_count_and_error_identify_source():
    assert translate_task_log("source bjry list checkpoint persisted projects=2") == (
        "北京人民艺术剧院本批采集结果已保存：项目 2 个；未完整项目可重新采集补全"
    )
    assert translate_task_error("bjry: 部分场次或票档未完整获取") == (
        "北京人民艺术剧院：部分场次或票档未完整获取"
    )
    assert translate_task_log("[poly] 票档请求失败 source_id=10") == (
        "【保利票务】票档请求失败 来源项目编号：10"
    )


def test_public_source_unknown_error_uses_source_module_name():
    assert translate_task_log("TimeoutError item=10", level="ERROR", logger_name="crawler.fcchbj") == (
        "中山公园音乐堂采集发生错误，详细原因已记录在服务端日志（项目编号：10）"
    )


def test_generic_cancellation_does_not_promise_one_click_resume_for_all_sources():
    assert translate_task_log("crawl cancelled persisted raw=2 shows=3") == (
        "采集任务已取消，已保留本轮落库数据：原始 2 条，入库 3 条；可重新发起采集补全未完成项目"
    )


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            "browser started headless=False proxy=False",
            "自动化采集浏览器已启动（有界面，代理：否）",
        ),
        (
            "source damai item=1070279743616 persisted sessions=2 rows=2",
            "大麦网项目已入库：项目编号 1070279743616，场次 2 个，数据 2 条",
        ),
        (
            "source damai list checkpoint persisted projects=389",
            "大麦网列表已保存断点：项目 389 个，详情中断后可重新补跑",
        ),
        (
            "subpage retry scheduled item=1070279743616 label=base "
            "attempt=2/5 retry_in=3.0s",
            "详情子项自动重试：项目编号 1070279743616，"
            "子项 基础信息，第 2/5 次，等待 3.0 秒",
        ),
        (
            "damai pc circuit open item=1007108168970 "
            "label=perform:280339080 dataType=2 dataId=280339080 "
            "round=1/2 cooldown=180.0s resume_at=2026-08-13T12:00:00+00:00 "
            "checkpoint_saved=true trigger=bixi",
            "大麦 PC 详情风控冷却：项目编号 1007108168970，"
            "子项 场次 280339080，第 1/2 轮，暂停 180.0 秒后重试原请求",
        ),
        (
            "damai pc circuit probe invalid item=1007108168970 "
            "label=perform:280339080 dataType=2 dataId=280339080 "
            "response=unavailable",
            "大麦 PC 详情冷却后的原请求仍未恢复：项目编号 1007108168970，"
            "子项 场次 280339080；将进入下一轮长冷却",
        ),
        (
            "damai pc circuit exhausted item=1007108168970 "
            "label=perform:280339080 dataType=2 dataId=280339080 "
            "cooldowns=2 checkpoint_saved=false trigger=probe_invalid",
            "大麦 PC 详情通道恢复失败，断点保存失败并停止本批详情："
            "项目编号 1007108168970，子项 场次 280339080；需要重新发起详情补跑",
        ),
        (
            "damai detail rejected item=1070279743616 attempts=2 reason=blocked",
            "大麦网项目详情不完整，已拒绝入库："
            "项目编号 1070279743616，已尝试 2 轮",
        ),
        (
            "damai mobile detail fallback item=1073716080825 "
            "url=https://m.damai.cn/shows/item.html?itemId=1073716080825 "
            "reason=pc_no_price",
            "PC 详情已正常返回但未显示价格，已使用大麦移动端补全："
            "项目编号 1073716080825，"
            "地址 https://m.damai.cn/shows/item.html?itemId=1073716080825",
        ),
        (
            "subpage pc unavailable item=1073716080825 dataType=2 "
            "dataId=281393778 reason=html_response status=200 "
            "content_type=text/html chars=1234",
            "大麦 PC 详情通道暂时受限：项目编号 1073716080825，"
            "子项类型 2，网络状态码 200；"
            "系统将重试原请求，不切换移动端",
        ),
        (
            "damai pc price absent item=1073716080825 sessions=3 "
            "explicit_ticket_sessions=3",
            "大麦 PC 详情已完整返回但未显示价格：项目编号 1073716080825，"
            "场次 3 个；将使用移动端补全价格",
        ),
        (
            "damai pc app only item=1055929918278 buy_status=100 buy_origin=109",
            "大麦 PC 项目页可正常访问，但当前渠道仅支持大麦 App 购买："
            "项目编号 1055929918278；将使用移动端补全场次和价格",
        ),
        (
            "damai mobile detail fallback item=1055929918278 "
            "url=https://m.damai.cn/shows/item.html?itemId=1055929918278 "
            "reason=pc_app_only",
            "PC 项目明确仅支持大麦 App 购买，已使用移动端补全："
            "项目编号 1055929918278，"
            "地址 https://m.damai.cn/shows/item.html?itemId=1055929918278",
        ),
        (
            "damai pc detail batch suspended item=1073716080825 progress=3/90 "
            "reason=channel unavailable",
            "大麦 PC 详情通道暂未恢复，已暂停本批详情：项目编号 1073716080825，"
            "进度 3/90；未切换移动端，可从断点补跑",
        ),
        (
            "item.htm pc retry scheduled item=1073716080825 reason=http_502 "
            "attempt=2/3 retry_in=2.0s",
            "大麦 PC 项目页自动重试：项目编号 1073716080825，"
            "第 2/3 次，等待 2.0 秒；不切换移动端",
        ),
        (
            "item.htm pc semantic failure item=1073716080825 "
            "reason=http_200_404_shell status=200 chars=2048",
            "大麦 PC 项目页返回错误页面：项目编号 1073716080825，"
            "未切换移动端，将跳过该项目",
        ),
        (
            "damai detail skipped item=1073716080825 reason=mobile blocked",
            "大麦网详情获取失败，已跳过项目 1073716080825 并继续下一个",
        ),
        (
            "maoyan page=2 records=10 new_items=8",
            "猫眼第 2 页采集完成：返回 10 条，新增 8 条",
        ),
        (
            "maoyan crawl city=北京 keyword='' pages=3",
            "开始采集猫眼：城市 北京，关键词 无，页数 3",
        ),
        (
            "maoyan detail congested id=123: 猫眼方提示前方拥堵 请稍后重试",
            "猫眼方提示前方拥堵 请稍后重试",
        ),
        (
            "maoyan detail failed id=123 error=code=500 message=前方拥堵 请稍后重试",
            "猫眼方提示前方拥堵 请稍后重试",
        ),
        (
            "maoyan detail failed id=123 error=status=500",
            "猫眼方提示前方拥堵 请稍后重试",
        ),
        (
            "[damai] captcha detected kind=slider reason=fruit_slider_ui "
            "url=https://example.test",
            "大麦网触发安全验证，系统正在自动处理",
        ),
        (
            "bingtop needs username + password",
            "冰拓验证码服务配置不完整：请填写用户名和密码",
        ),
        (
            "bingtop ok type=1358 url=https://www.bingtop.com/ocr/upload/ "
            "captchaId=1358-secret recognition=188",
            "冰拓识别成功：类型 1358，返回原始距离 188",
        ),
        (
            "provider fruit offset raw=188.00 logic_w=320.0 "
            "ui_x=172.0 max_slide=272.0 map=fruit_right_edge",
            "滑块距离换算：原始返回 188.00，页面拖动 172.0"
            "（题图宽 320.0，最大可滑 272.0）",
        ),
        (
            "drag_to_offset target=172.00 dist=172.00 mouse_dx=172.00 "
            "knob_dx=171.50 track_sum_dx=172.00 max_slide=272.0 start=(584.0,580.0)",
            "滑块拖动完成：目标 172.00，鼠标位移 172.00，滑块实际位移 171.50",
        ),
        (
            "fruit validate seq=2 http=200 code=300 token_match=True "
            "per=0.613 width=272.0",
            "大麦滑块校验未通过：状态码 300，网络状态码 200",
        ),
        (
            "provider drag vs bingtop: raw=188.00 ui_x=172.0 "
            "mouse_dx=172.00 knob_dx=171.50 delta_mouse=0.00 delta_knob=-0.50",
            "冰拓距离执行核对：原始 188.00，目标 172.0，"
            "鼠标位移 172.00，滑块位移 171.50",
        ),
        (
            "validate rejected code=300 but no replacement puzzle arrived",
            "大麦拒绝滑块（状态码 300），且未下发新题，自动处理停止",
        ),
        (
            "bingtop request failed: ConnectTimeout password=must-not-leak",
            "冰拓识别请求失败，未取得滑块距离（详细原因见服务端日志）",
        ),
        (
            "keep existing raw detail source=damai source_id=1067834954608 "
            "old_sessions=2 new_sessions=0",
            "当前大麦网项目 1067834954608 与已有数据重复，"
            "本次未发现有效更新，已暂时跳过",
        ),
        (
            "keep existing show detail source=damai source_id=1067977288504 "
            "because incoming detail is missing or incomplete",
            "当前大麦网项目 1067977288504 与已有数据重复，"
            "本次未发现有效更新，已暂时跳过",
        ),
        (
            "crawl job done id=d2d957f65cff468eb8d8418d485ae312 shows=60 "
            "ledger_visible=60 ledger_hidden=0 errors=0 duplicates=12 new=48 "
            "db_before=1200 db_after=1248 "
            "db_visible_before=1200 db_visible_after=1248",
            "采集任务已结束：任务编号 d2d957f65cff468eb8d8418d485ae312，"
            "入库 60 条，台账可见 60 条，隐藏 0 条，异常 0 条；"
            "其中与库内数据重复 12 条、新增 48 条；"
            "库内数据采集前 1200 条、现在 1248 条",
        ),
        (
            "crawl job done id=abc123 shows=60 ledger_visible=50 "
            "ledger_hidden=10 errors=0 duplicates=12 new=48 "
            "db_before=1200 db_after=1248 "
            "db_visible_before=1100 db_visible_after=1138",
            "采集任务已结束：任务编号 abc123，入库 60 条，台账可见 50 条，"
            "隐藏 10 条，异常 0 条；其中与库内数据重复 12 条、新增 48 条；"
            "库内数据采集前 1200 条、现在 1248 条"
            "（台账可见 1100 → 1138 条）",
        ),
        (
            "crawl job done id=abc123 shows=60 ledger_visible=60 "
            "ledger_hidden=0 errors=0",
            "采集任务已结束：任务编号 abc123，入库 60 条，"
            "台账可见 60 条，隐藏 0 条，异常 0 条",
        ),
    ],
)
def test_known_task_logs_are_translated(raw, expected):
    assert translate_task_log(raw) == expected


def test_bingtop_success_log_does_not_expose_response_identifiers():
    translated = translate_task_log(
        "bingtop ok type=1358 url=https://www.bingtop.com/ocr/upload/ "
        "captchaId=1358-secret recognition=188"
    )

    assert "188" in translated
    assert "https://" not in translated
    assert "captchaId" not in translated
    assert "1358-secret" not in translated


def test_unknown_english_log_returns_chinese_summary_with_context():
    translated = translate_task_log(
        "TimeoutError while fetching item=1070279743616 page=3",
        level="ERROR",
        logger_name="app.crawlers.damai.detail",
    )

    assert translated == (
        "大麦网采集发生错误，详细原因已记录在服务端日志"
        "（项目编号：1070279743616，页码：3）"
    )
    assert "TimeoutError" not in translated
    assert "fetching" not in translated


def test_task_error_and_mixed_fields_are_translated():
    raw = "damai: damai captcha solver failed city=北京 keyword='' page=1"
    assert translate_task_error(raw) == (
        "大麦网验证码自动处理失败（城市：北京，关键词：无，第 1 页）"
    )

    mixed = translate_task_error(
        "damai: 大麦详情最终失败 item=123 attempts=5"
    )
    assert mixed == "大麦网：大麦详情最终失败 项目编号：123 尝试次数：5"

    unknown_mixed = translate_task_error("详情请求失败：TimeoutError item=123")
    assert unknown_mixed == (
        "采集引擎发生异常，详细原因已记录在服务端日志"
        "（项目编号：123）"
    )


def test_browser_startup_failure_surfaces_real_error():
    raw = (
        "browser session startup failed: Executable doesn't exist at "
        r"C:\Program Files\Daolue\backend\ms-playwright\chromium-1228\chrome-win64\chrome.exe"
    )
    assert translate_task_log(raw) == (
        "采集浏览器启动失败：Executable doesn't exist at "
        r"C:\Program Files\Daolue\backend\ms-playwright\chromium-1228\chrome-win64\chrome.exe"
    )

    err = translate_task_error(
        "damai: Executable doesn't exist at "
        r"C:\Program Files\Daolue\backend\ms-playwright\chromium-1228\chrome-win64\chrome.exe"
    )
    assert err == (
        "大麦网：浏览器组件缺失：未找到 "
        r"C:\Program Files\Daolue\backend\ms-playwright\chromium-1228\chrome-win64\chrome.exe"
        "，请重新安装或升级到最新版"
    )

    crashed = translate_task_error(
        "damai: browser closed unexpectedly during launch"
    )
    assert crashed == (
        "大麦网：浏览器进程异常退出（可能被安全软件拦截或系统资源不足），请重试"
    )
