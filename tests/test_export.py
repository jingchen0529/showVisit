"""导出模板规范字段测试。"""

from __future__ import annotations

import csv
import io
from datetime import datetime

from openpyxl import load_workbook

from app.services.export import _norm_title, to_csv, to_xlsx


EXPECTED_HEADERS = [
    "id",
    "序号",
    "城市",
    "原始剧场",
    "规范剧场",
    "场馆综合体",
    "场馆座位数",
    "所在区",
    "场馆类型\n（新标准）",
    "区号",
    "演艺集聚区",
    "原名称",
    "规范剧目名称",
    "演出时间",
    "年份",
    "月份",
    "季度",
    "日",
    "星期",
    "节假日",
    "演出团体",
    "团体城市",
    "港澳台",
    "主办方名称",
    "主办方城市",
    "演出大类",
    "演出二级分类",
    "演出三级分类",
    "演艺之都分类",
    "类型顺序",
    "场次\n（筛选的时候注意0为取消的演出）",
    "状态\n1. 状态为2的信息是对的信息 只是节庆文旅局不想对外，周报数据依旧统计；\n2. 状态3是有问题的数据",
    "院团属性",
    "演员",
    "规范价格",
    "url",
]


def test_norm_title_keeps_all_bracketed_titles():
    """原名称里有多个书名号剧目时全部保留（曲苑杂坛多剧目连演场景）。"""
    assert (
        _norm_title("《天空之城》《龙猫》《悬崖上的金鱼姬》宫崎骏经典动漫视听音乐会")
        == "《天空之城》《龙猫》《悬崖上的金鱼姬》"
    )


def test_norm_title_single_bracket():
    assert _norm_title("《茶馆》老舍经典话剧") == "《茶馆》"


def test_norm_title_brackets_with_gap_keep_order():
    assert _norm_title("《A》经典名段《B》专场") == "《A》《B》"


def test_norm_title_without_brackets_stays_empty():
    """无书名号留空待人工规范（原有行为）。"""
    assert _norm_title("某某音乐节") == ""
    assert _norm_title("") == ""


def test_csv_header_is_exact_beijing_36_column_template():
    rows = list(csv.reader(io.StringIO(to_csv([]).decode("utf-8-sig"))))

    assert rows == [EXPECTED_HEADERS]
    assert len(rows[0]) == 36


def test_xlsx_header_is_exact_beijing_36_column_template():
    workbook = load_workbook(io.BytesIO(to_xlsx([])), read_only=True)
    try:
        headers = [cell.value for cell in workbook.active[1]]
    finally:
        workbook.close()

    assert headers == EXPECTED_HEADERS
    assert len(headers) == 36


def test_csv_restored_columns_keep_flattening_and_title_price_fixes():
    show = {
        "id": "showstart:101",
        "title": "《天空之城》经典名段《龙猫》专场",
        "category": "音乐会",
        "artists": ["甲乐团", "乙演员"],
        "venue": {"name": "原场馆", "city": "北京"},
        "start_time": "2020-06-03T19:30:00",
        "status": "onsale",
        "url": "https://example.test/show/101",
        "sessions": [
            {"ticket_tiers": [{"price": 280}, {"price": 80}]},
            {"ticket_tiers": [{"price": 180}, {"price": 80}]},
        ],
        "extras": {
            "norm_venue": "规范场馆",
            "district": "朝阳区",
            "troupe": "测试院团",
            "group_city": "北京",
            "hk_mo_tw": "否",
            "organizer": "测试主办方",
            "organizer_city": "北京",
            "subcategory": "交响乐",
            "troupe_attr": "民营",
            "performers": ["甲演员", "乙演员"],
        },
    }

    rows = list(csv.reader(io.StringIO(to_csv([show]).decode("utf-8-sig"))))
    headers, values = rows
    row = dict(zip(headers, values, strict=True))

    assert len(values) == 36
    assert row["序号"] == "1"
    assert row["城市"] == "北京"
    assert row["原始剧场"] == "原场馆"
    assert row["规范剧场"] == "规范场馆"
    assert row["所在区"] == "朝阳区"
    assert row["规范剧目名称"] == "《天空之城》《龙猫》"
    assert row["演出时间"] == "2020-06-03 19:30:00"
    assert (row["年份"], row["月份"], row["季度"], row["日"], row["星期"]) == (
        "2020", "6", "Q2", "3", "星期三"
    )
    assert row["演出团体"] == "测试院团"
    assert row["主办方名称"] == "测试主办方"
    assert row["场次\n（筛选的时候注意0为取消的演出）"] == "2"
    assert row["院团属性"] == "民营"
    assert row["演员"] == "甲演员、乙演员"
    assert row["规范价格"] == "80|180|280"
    assert row["url"] == "https://example.test/show/101"
    for empty_header in (
        "场馆综合体",
        "场馆座位数",
        "场馆类型\n（新标准）",
        "区号",
        "演艺集聚区",
        "演出三级分类",
        "演艺之都分类",
        "类型顺序",
    ):
        assert row[empty_header] == ""


def test_xlsx_keeps_show_time_as_datetime():
    payload = to_xlsx(
        [
            {
                "id": "damai:1",
                "title": "《茶馆》",
                "start_time": "2026-10-01T19:30:00+08:00",
            }
        ]
    )
    workbook = load_workbook(io.BytesIO(payload), read_only=True)
    try:
        row = next(workbook.active.iter_rows(min_row=2, values_only=True))
    finally:
        workbook.close()

    assert row[EXPECTED_HEADERS.index("演出时间")] == datetime(2026, 10, 1, 19, 30)


def test_export_leaves_price_empty_when_public_session_has_no_ticket_tiers():
    """Spec 3：无票档场次（含历史已落库但曾继承项目价的行）导出规范价格必须留空。"""
    historical_row = {
        "id": "daeyes:100:s:abcd",
        "source": "daeyes",
        "title": "《未开票场次》",
        "start_time": "2026-12-21T19:30:00",
        "status": "unknown",
        "price": {"min_price": 80, "max_price": 280, "raw": "80|280"},
        "sessions": [{"session_id": "s2", "start_time": "2026-12-21T19:30:00", "ticket_tiers": []}],
        "extras": {"price_ladder": "80|280"},
    }
    rows = list(csv.reader(io.StringIO(to_csv([historical_row]).decode("utf-8-sig"))))
    record = dict(zip(rows[0], rows[1], strict=True))
    assert record["规范价格"] == ""
