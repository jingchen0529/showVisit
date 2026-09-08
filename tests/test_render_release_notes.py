from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.render_release_notes import (  # noqa: E402
    build_notes,
    extract_changelog,
)

_CHANGELOG = """# Changelog

## [1.0.23] - 2026-08-21

### 修复
- 导出剧目名称只留第一个：改为保留所有《…》剧目名。
- 大麦跨城数据混入：新增城市校验。

### 新增
- 新增第三个数据源：秀动演出采集。
  - 列表按时间排序
  - 详情补全场馆地址

---

## [1.0.22] - 2026-08-19

### 修复
- 日期区间选择器事件传递异常
"""


def test_extract_changelog_groups_by_section(tmp_path):
    grouped = extract_changelog(_CHANGELOG, "1.0.23")

    assert len(grouped["fix"]) == 2
    assert len(grouped["feature"]) == 1
    # 「标题：描述」的标题部分应加粗
    assert grouped["fix"][0].startswith("**导出剧目名称只留第一个**：")
    # 子条目挂在父条目下，保留缩进
    assert "  - 列表按时间排序" in grouped["feature"][0]


def test_extract_changelog_stops_at_next_version():
    grouped = extract_changelog(_CHANGELOG, "1.0.23")
    joined = "\n".join(grouped["fix"])
    # 1.0.22 的条目不能混进 1.0.23
    assert "日期区间选择器" not in joined


def test_extract_changelog_missing_version_is_empty():
    grouped = extract_changelog(_CHANGELOG, "9.9.9")
    assert not any(grouped.values())


def test_build_notes_uses_changelog_when_present(tmp_path):
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text(_CHANGELOG, encoding="utf-8")

    notes, source = build_notes(
        tag="v1.0.23",
        repo="owner/repo",
        changelog_path=changelog,
        prev_tag="",
    )

    assert source == "changelog"
    assert "### ✨ 新功能" in notes
    assert "### 🐞 问题修复" in notes
    assert "本次更新 3 项改进。" in notes
    # 下载区块与既有告知事项必须保留
    assert "Daolue-v1.0.23-windows-x86_64.exe" in notes
    assert "macOS 包未做 Apple 签名和公证" in notes


def test_build_notes_falls_back_to_commits(tmp_path):
    """CHANGELOG 缺该版本时不能产出空说明 —— 降级到 commit 归类。"""
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text(_CHANGELOG, encoding="utf-8")

    notes, source = build_notes(
        tag="v9.9.9",
        repo="owner/repo",
        changelog_path=changelog,
        prev_tag="",
    )

    assert source == "commits"
    assert "Daolue-v9.9.9-windows-x86_64.exe" in notes


def test_build_notes_without_changelog_file(tmp_path):
    notes, source = build_notes(
        tag="v1.0.28",
        repo="owner/repo",
        changelog_path=tmp_path / "missing.md",
        prev_tag="",
    )

    assert source == "commits"
    assert "## Daolue v1.0.28" in notes
