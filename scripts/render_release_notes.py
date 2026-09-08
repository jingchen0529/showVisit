"""渲染 GitHub Release 说明：CHANGELOG 优先，缺失时降级到 conventional commits。

发布流水线在 publish job 里调用本脚本产出 markdown，再由 action-gh-release
以 `body_path` 引用。之所以不把文案写在 workflow 的 `body:` 里：
  1. 硬编码的 body 每次发版内容都一样，客户看不出这版改了什么；
  2. CHANGELOG 常落后于 tag（v1.0.24~v1.0.27 就没记），纯读 CHANGELOG 会产出空说明。

所以两个来源都要：CHANGELOG 有该版本段落就用（人工撰写，描述最准），
没有则按 commit 前缀归类兜底，保证 Release 页面永远不空。
"""

from __future__ import annotations

import argparse
import re
import subprocess
from pathlib import Path

# 展示顺序即分组顺序；键是内部类别名，值是 Release 里的小标题。
_GROUP_TITLES: list[tuple[str, str]] = [
    ("feature", "✨ 新功能"),
    ("fix", "🐞 问题修复"),
    ("other", "🛠 其他改进"),
]

# CHANGELOG 的 `### xxx` 标题 → 内部类别。未列出的标题一律归入 other，
# 这样以后新增分类不会被静默丢掉。
_CHANGELOG_KINDS: dict[str, str] = {
    "新增": "feature",
    "功能": "feature",
    "初始版本": "feature",
    "修复": "fix",
    "变更": "other",
    "优化": "other",
    "技术栈": "other",
}

# conventional commit 前缀 → 内部类别（仅在 CHANGELOG 缺该版本时使用）。
_COMMIT_KINDS: dict[str, str] = {
    "feat": "feature",
    "fix": "fix",
    "perf": "other",
    "refactor": "other",
    "docs": "other",
    "test": "other",
    "build": "other",
    "ci": "other",
    "chore": "other",
    "style": "other",
    "release": "other",
}

_VERSION_HEADING_RE = re.compile(r"^##\s+\[([^\]]+)\]")
_SECTION_HEADING_RE = re.compile(r"^###\s+(.+?)\s*$")
_COMMIT_PREFIX_RE = re.compile(r"^(?P<kind>[a-z]+)(?:\([^)]*\))?!?:\s*(?P<subject>.+)$")

# 条目形如「标题：描述」时把标题加粗。冒号出现得太靠后就不像标题了
# （多半是正文里的冒号），此时整条原样输出，不做拆分。
_TITLE_MAX_CHARS = 60


def _bold_lead(entry: str) -> str:
    """把「标题：描述」的标题部分加粗；无法可靠识别标题时原样返回。"""
    head, sep, tail = entry.partition("：")
    if not sep or not tail.strip() or len(head) > _TITLE_MAX_CHARS:
        return entry
    # 标题自身已经带粗体标记时不再重复包裹
    if head.startswith("**") or "**" in head:
        return entry
    return f"**{head}**：{tail.lstrip()}"


def extract_changelog(text: str, version: str) -> dict[str, list[str]]:
    """取出 CHANGELOG 中该版本的条目，按内部类别归组。

    只收顶层 `- ` 条目；子条目（缩进的 `- `）挂在上一条顶层条目后面，
    保留原缩进交给 GitHub markdown 渲染成嵌套列表。
    """
    grouped: dict[str, list[str]] = {kind: [] for kind, _ in _GROUP_TITLES}
    in_version = False
    kind = "other"

    for raw in text.splitlines():
        heading = _VERSION_HEADING_RE.match(raw)
        if heading:
            # 命中目标版本则开始收集，遇到下一个版本标题即结束
            if in_version:
                break
            in_version = heading.group(1).strip() == version
            continue
        if not in_version:
            continue

        section = _SECTION_HEADING_RE.match(raw)
        if section:
            kind = _CHANGELOG_KINDS.get(section.group(1).strip(), "other")
            continue

        stripped = raw.strip()
        if stripped.startswith("- ") and not raw.startswith(" "):
            grouped[kind].append(_bold_lead(stripped[2:].strip()))
        elif stripped.startswith("- ") and grouped[kind]:
            # 子条目：连同缩进拼到父条目上，保持层级
            indent = len(raw) - len(raw.lstrip())
            grouped[kind][-1] += "\n" + " " * indent + stripped

    return grouped


def _run_git(args: list[str]) -> str:
    proc = subprocess.run(
        ["git", *args], capture_output=True, text=True, check=False
    )
    return proc.stdout.strip() if proc.returncode == 0 else ""


def previous_tag(tag: str) -> str:
    """按版本序找出 tag 的上一个 tag；没有则返回空串。"""
    tags = [t for t in _run_git(["tag", "--sort=-v:refname"]).splitlines() if t]
    if tag in tags:
        index = tags.index(tag)
        return tags[index + 1] if index + 1 < len(tags) else ""
    # tag 尚未创建（本地预览场景）：取最新的一个作为区间起点
    return tags[0] if tags else ""


def collect_commits(prev_tag: str, tag: str) -> list[tuple[str, str]]:
    """列出区间内的 (短 sha, 标题)，已剥掉 conventional 前缀。"""
    span = f"{prev_tag}..{tag}" if prev_tag else tag
    log = _run_git(["log", "--no-merges", "--format=%h\x1f%s", span])
    commits: list[tuple[str, str]] = []
    for line in log.splitlines():
        sha, _, subject = line.partition("\x1f")
        if not sha or not subject:
            continue
        match = _COMMIT_PREFIX_RE.match(subject)
        commits.append((sha, match.group("subject") if match else subject))
    return commits


def group_commits(prev_tag: str, tag: str) -> dict[str, list[str]]:
    """CHANGELOG 缺该版本时的兜底：按 commit 前缀归类。"""
    grouped: dict[str, list[str]] = {kind: [] for kind, _ in _GROUP_TITLES}
    span = f"{prev_tag}..{tag}" if prev_tag else tag
    log = _run_git(["log", "--no-merges", "--format=%s", span])
    for subject in log.splitlines():
        match = _COMMIT_PREFIX_RE.match(subject)
        if match:
            kind = _COMMIT_KINDS.get(match.group("kind"), "other")
            grouped[kind].append(_bold_lead(match.group("subject")))
        else:
            grouped["other"].append(_bold_lead(subject))
    return grouped


def render(
    *,
    tag: str,
    grouped: dict[str, list[str]],
    commits: list[tuple[str, str]],
    repo: str,
    source: str,
) -> str:
    total = sum(len(items) for items in grouped.values())
    lines: list[str] = [f"## Daolue {tag}", "", "大麦/猫眼演出数据采集桌面客户端。", ""]

    if total:
        lines += [f"本次更新 {total} 项改进。", ""]

    for kind, title in _GROUP_TITLES:
        items = grouped.get(kind) or []
        if not items:
            continue
        lines += [f"### {title}", ""]
        lines += [f"- {item}" for item in items]
        lines.append("")

    lines += [
        "### 下载",
        "",
        f"- **Windows (x86_64)**: `Daolue-{tag}-windows-x86_64.exe`（安装版）",
        f"- **macOS (Apple Silicon)**: `Daolue-{tag}-macos-aarch64.dmg`",
        f"- **Linux (x86_64)**: `Daolue-{tag}-linux-x86_64.deb` / `.AppImage`",
        "",
        "> v1.0.14 / v1.0.15 内置了错误的 OSS 更新地址，这两个版本需手动安装",
        "> 当前版本一次；安装后，后续版本即可在应用内自动更新。",
        ">",
        "> macOS 包未做 Apple 签名和公证，首次打开需右键 → 打开，或在",
        "> 「系统设置 → 隐私与安全性」中允许运行。",
        "",
    ]

    # 技术细节只在有 CHANGELOG 时才有意义：兜底模式下上面列的就是 commit 本身。
    if commits and source == "changelog":
        lines += ["### 技术细节", ""]
        for sha, subject in commits:
            if repo:
                lines.append(f"- [{subject}](https://github.com/{repo}/commit/{sha})")
            else:
                lines.append(f"- {subject} (`{sha}`)")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def build_notes(
    *,
    tag: str,
    repo: str,
    changelog_path: Path,
    prev_tag: str | None = None,
) -> str:
    version = tag.lstrip("v")
    prev = prev_tag if prev_tag is not None else previous_tag(tag)

    grouped: dict[str, list[str]] = {}
    source = "commits"
    if changelog_path.exists():
        grouped = extract_changelog(
            changelog_path.read_text(encoding="utf-8"), version
        )
        if any(grouped.values()):
            source = "changelog"

    if source == "commits":
        # CHANGELOG 没写这一版就别让 Release 页面空着 —— CI 里会同时打 warning。
        grouped = group_commits(prev, tag)

    return render(
        tag=tag,
        grouped=grouped,
        commits=collect_commits(prev, tag),
        repo=repo,
        source=source,
    ), source


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", required=True, help="发布 tag，如 v1.0.28")
    parser.add_argument("--repo", default="", help="owner/name，用于拼 commit 链接")
    parser.add_argument("--changelog", default="CHANGELOG.md", type=Path)
    parser.add_argument("--prev-tag", default=None, help="区间起点，默认按版本序自动取")
    parser.add_argument("--output", type=Path, help="输出文件；省略则打到 stdout")
    args = parser.parse_args()

    notes, source = build_notes(
        tag=args.tag,
        repo=args.repo,
        changelog_path=args.changelog,
        prev_tag=args.prev_tag,
    )

    if source == "commits":
        version = args.tag.lstrip("v")
        print(
            f"::warning::CHANGELOG.md 缺少 [{version}] 段落，"
            "本次说明由 commit 记录生成；建议补写 CHANGELOG 以获得更准确的描述。"
        )

    if args.output:
        args.output.write_text(notes, encoding="utf-8")
        print(f"release notes written to {args.output} (source={source})")
    else:
        print(notes)


if __name__ == "__main__":
    main()
