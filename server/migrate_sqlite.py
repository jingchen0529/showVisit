"""服务端命令行批量导入客户历史 SQLite 数据库至云端 PostgreSQL。

示例：
    DAXI_SERVER_DATABASE_URL="postgresql+psycopg://postgres@localhost:5432/daxi" \\
      .venv/bin/python -m server.migrate_sqlite --sqlite /path/to/daxi.sqlite3
"""

from __future__ import annotations

import argparse
from pathlib import Path

from rich.console import Console
from rich.table import Table

from app.services.migration_records import invalid_count
from server.db import DatabaseManager, set_db_manager
from server.deps import get_default_superuser_id, resolve_license_owner_id
from server.models import AdminUser, LicenseKey
from server.services.migration_service import (
    empty_migration_summary,
    import_sqlite_file,
    inspect_sqlite_file,
    merge_summary,
)


def _expand_targets(inputs: list[str]) -> list[Path]:
    files: list[Path] = []
    for raw in inputs:
        p = Path(raw).expanduser().resolve()
        if p.is_dir():
            for ext in ("*.sqlite3", "*.sqlite", "*.db"):
                files.extend(sorted(p.glob(ext)))
        else:
            files.append(p)
    return list(dict.fromkeys(files))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="将客户历史 SQLite 数据分批合入中央数据库并核对回执"
    )
    parser.add_argument(
        "--sqlite",
        nargs="+",
        required=True,
        help="一个或多个 .sqlite3 文件路径或包含 .sqlite3 的目录",
    )
    parser.add_argument(
        "--database-url",
        default=None,
        help="覆盖 DAXI_SERVER_DATABASE_URL 目标数据库连接串",
    )
    parser.add_argument(
        "--license-id", type=int, help="该批旧库所属客户的授权编号，省略时按文件独立保存",
    )
    parser.add_argument(
        "--owner-user-id",
        type=int,
        help="归属后台账号 ID（未提供 --license-id 时用于指定归属账号，默认归入超级管理员）",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=150,
        help="每批合入条数（默认 150）",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="仅检查本地 SQLite 数据量，不写入目标库",
    )
    args = parser.parse_args(argv)
    console = Console()

    targets = _expand_targets(args.sqlite)
    if not targets:
        console.print("[red]未找到任何可导入的 SQLite 文件[/red]")
        return 1

    if args.dry_run:
        table = Table(title="待迁移本地 SQLite 检查（Dry Run）")
        table.add_column("文件")
        table.add_column("演出数", justify="right")
        table.add_column("原始详情", justify="right")
        table.add_column("采集记录", justify="right")
        for f in targets:
            info = inspect_sqlite_file(f)
            table.add_row(
                str(f),
                str(info["shows"]),
                str(info["raw_items"]),
                str(info["crawl_runs"]),
            )
        console.print(table)
        return 0

    mgr = DatabaseManager(args.database_url)
    set_db_manager(mgr)
    mgr.init_and_seed()

    grand_total = empty_migration_summary()
    with mgr.session_factory() as db:
        target_owner_id: int | None
        if args.license_id is not None:
            lic = db.get(LicenseKey, args.license_id)
            if lic is None:
                console.print("[red]未找到对应的客户授权编号[/red]")
                return 1
            target_owner_id = resolve_license_owner_id(db, lic)
        elif args.owner_user_id is not None:
            if db.get(AdminUser, args.owner_user_id) is None:
                console.print("[red]未找到对应的归属账号 ID[/red]")
                return 1
            target_owner_id = args.owner_user_id
        else:
            target_owner_id = get_default_superuser_id(db)
        for f in targets:
            console.print(f"[cyan]正在导入:[/cyan] {f}")
            res = import_sqlite_file(
                db,
                f,
                batch_size=args.batch_size,
                owner_user_id=target_owner_id,
                license_id=args.license_id,
            )
            console.print(f"  迁移任务 {res['job_id']}")
            merge_summary(grand_total, res["summary"])
            s = res["summary"]
            invalid = invalid_count(s)
            status = f"[yellow]有 {invalid} 条无效记录[/yellow]" if invalid else "[green]完成[/green]"
            console.print(
                f"  {status} 演出 新增 {s['shows_inserted']} / 更新 {s['shows_updated']} / "
                f"未变 {s['shows_unchanged']} / 防劣化保留 {s['shows_protected']} | "
                f"原始详情 写入 {s['raw_written']} / 保留 {s['raw_protected']} | "
                f"采集记录 新增 {s['runs_inserted']} / 跳过 {s['runs_skipped']} | "
                f"人工改价 {s['manual_prices']} / 待审核 {s['conflicts']}"
            )

    if invalid_count(grand_total):
        console.print("\n[yellow]部分记录未导入，请检查原库后补传。[/yellow]", grand_total)
        return 1
    console.print("\n[bold green]全部导入完成！汇总：[/bold green]", grand_total)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
