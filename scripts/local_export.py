#!/usr/bin/env python3
"""Export the local SQLite ledger to CSV/XLSX and check Feishu row capacity.

This is the local fallback when a Feishu free plan hits its 2,000-row table
limit.  It no longer hardcodes a machine path:

    python3 scripts/local_export.py
    python3 scripts/local_export.py --check
    FAMILY_CFO_ROOT=/path/to/family-cfo python3 scripts/local_export.py
    python3 scripts/local_export.py --db /path/to/family_cfo.db --out ./exports
"""

from __future__ import annotations

import argparse
import csv
import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if (PROJECT_ROOT / "src" / "family_cfo").is_dir():
    sys.path.insert(0, str(PROJECT_ROOT / "src"))

from family_cfo.core.config import load_config  # noqa: E402
from family_cfo.core.money import from_minor  # noqa: E402

FEISHU_LIMIT = 2000


def connect(db_path: Path) -> sqlite3.Connection:
    if not db_path.exists():
        raise SystemExit(f"数据库不存在: {db_path}")
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def query(con: sqlite3.Connection, sql: str, args=()) -> list[sqlite3.Row]:
    return con.execute(sql, args).fetchall()


def fetch_transactions(con: sqlite3.Connection) -> list[sqlite3.Row]:
    return query(
        con,
        """
        SELECT t.id             AS txn_id,
               t.occurred_at    AS occurred_at,
               t.direction      AS direction,
               t.txn_type       AS txn_type,
               t.amount_minor   AS amount_minor,
               t.amount_base_minor AS amount_base_minor,
               t.currency       AS currency,
               COALESCE(c.name, '未分类')  AS category,
               COALESCE(a.name, '')        AS account,
               COALESCE(t.counterparty, '') AS counterparty,
               COALESCE(t.description, '')  AS description,
               t.status         AS status,
               COALESCE(t.source_platform, '') AS source,
               t.stats_included  AS stats_included,
               t.balance_included AS balance_included,
               t.is_deleted     AS is_deleted
        FROM transactions t
        LEFT JOIN transaction_categories c ON c.id = t.category_id
        LEFT JOIN accounts a              ON a.id = t.account_id
        ORDER BY t.occurred_at, t.id
        """,
    )


def base_currency(con: sqlite3.Connection) -> str:
    row = con.execute("SELECT base_currency FROM households LIMIT 1").fetchone()
    return row[0] if row else "CNY"


HEADERS = [
    "日期", "方向", "类型", "金额", "币种", "分类", "账户",
    "对方", "说明", "状态", "来源", "纳入统计", "纳入余额", "业务ID",
]


def row_view(r: sqlite3.Row) -> list:
    amount = from_minor(r["amount_minor"], r["currency"])
    return [
        r["occurred_at"][:10] if r["occurred_at"] else "",
        "收入" if r["direction"] == "inflow" else "支出",
        r["txn_type"],
        f"{amount:.2f}",
        r["currency"],
        r["category"],
        r["account"],
        r["counterparty"],
        r["description"],
        r["status"],
        r["source"],
        "是" if r["stats_included"] else "否",
        "是" if r["balance_included"] else "否",
        r["txn_id"],
    ]


def export_csv(rows: list[sqlite3.Row], out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"交易明细_{datetime.now():%Y%m%d}.csv"
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(HEADERS)
        for r in rows:
            writer.writerow(row_view(r))
    return path


def export_xlsx(rows: list[sqlite3.Row], out_dir: Path, base: str = "CNY") -> Path:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"交易明细_{datetime.now():%Y%m%d}.xlsx"

    wb = Workbook()
    ws = wb.active
    ws.title = "交易明细"
    header_fill = PatternFill("solid", fgColor="1F4E78")
    header_font = Font(color="FFFFFF", bold=True)

    ws.append(HEADERS)
    for c in range(1, len(HEADERS) + 1):
        cell = ws.cell(row=1, column=c)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")

    for r in rows:
        values = row_view(r)
        values[3] = float(from_minor(r["amount_minor"], r["currency"]))
        ws.append(values)

    widths = [12, 8, 22, 14, 8, 14, 20, 20, 34, 12, 12, 10, 10, 26]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    for row in ws.iter_rows(min_row=2, min_col=4, max_col=4):
        row[0].number_format = '#,##0.00;[Red]-#,##0.00'
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions

    ws2 = wb.create_sheet("年度汇总")
    ws2.append(["年份", "笔数", "收入(元)", "支出(元)", "结余(元)"])
    for c in range(1, 6):
        cell = ws2.cell(row=1, column=c)
        cell.fill = header_fill
        cell.font = header_font
    years: dict[str, dict] = {}
    for r in rows:
        if r["is_deleted"] or r["txn_type"] not in ("expense", "income"):
            continue
        year = (r["occurred_at"] or "")[:4]
        bucket = years.setdefault(year, {"n": 0, "in": 0, "out": 0})
        bucket["n"] += 1
        amount = int(r["amount_base_minor"])
        if r["direction"] == "inflow":
            bucket["in"] += amount
        else:
            bucket["out"] += amount
    for year in sorted(years):
        bucket = years[year]
        ws2.append(
            [
                year,
                bucket["n"],
                float(from_minor(bucket["in"], base)),
                float(from_minor(bucket["out"], base)),
                float(from_minor(bucket["in"] - bucket["out"], base)),
            ]
        )
    for row in ws2.iter_rows(min_row=2, min_col=3, max_col=5):
        for cell in row:
            cell.number_format = '#,##0.00;[Red]-#,##0.00'
    for i, w in enumerate([10, 10, 16, 16, 16], start=1):
        ws2.column_dimensions[get_column_letter(i)].width = w

    wb.save(path)
    return path


def health(rows: list[sqlite3.Row]) -> dict:
    live = [r for r in rows if not r["is_deleted"]]
    counted = [
        r for r in live if r["stats_included"] and r["txn_type"] in ("expense", "income")
    ]
    years: dict[str, int] = {}
    for r in live:
        year = (r["occurred_at"] or "")[:4]
        years[year] = years.get(year, 0) + 1
    return {
        "total_rows": len(rows),
        "live_rows": len(live),
        "counted_rows": len(counted),
        "rows_by_year": dict(sorted(years.items())),
        "uncategorized": sum(1 for r in live if r["category"] == "未分类"),
        "pending_review": sum(1 for r in live if r["status"] == "pending_review"),
        "feishu_limit": FEISHU_LIMIT,
        "feishu_usage_pct": round(len(live) / FEISHU_LIMIT * 100, 1),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="导出本地账本并检查飞书行数容量")
    parser.add_argument("--root", type=Path, default=None, help="项目根目录")
    parser.add_argument("--db", type=Path, default=None, help="SQLite 数据库路径")
    parser.add_argument("--out", type=Path, default=None, help="导出目录")
    parser.add_argument("--check", action="store_true", help="只体检，不导出")
    args = parser.parse_args()

    settings = load_config(root=args.root or PROJECT_ROOT)
    db_path = args.db or settings.db_path
    out_dir = args.out or (settings.data_dir / "exports")
    con = connect(db_path)
    try:
        rows = fetch_transactions(con)
        base = base_currency(con)
        info = health(rows)
        print("=== 本地账本体检 ===")
        print(f"  有效交易   {info['live_rows']} 笔")
        print(f"  计入统计   {info['counted_rows']} 笔")
        print(f"  未分类     {info['uncategorized']} 笔")
        print(f"  待确认     {info['pending_review']} 笔")
        print(f"  飞书上限   {info['feishu_limit']} 行 → 已用 {info['feishu_usage_pct']}%")
        print("  年度分布  " + "  ".join(f"{y}:{n}" for y, n in info["rows_by_year"].items()))

        if not args.check:
            print(f"\n  CSV  → {export_csv(rows, out_dir)}")
            print(f"  XLSX → {export_xlsx(rows, out_dir, base)}")

        out_dir.mkdir(parents=True, exist_ok=True)
        report = out_dir / "health.json"
        report.write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"  体检 → {report}")
        return 0
    finally:
        con.close()


if __name__ == "__main__":
    raise SystemExit(main())
