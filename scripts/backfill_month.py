#!/usr/bin/env python3
"""Backfill the ``月份`` field of a Feishu transaction table in batches.

The script no longer hardcodes a developer path or table id:

    python3 scripts/backfill_month.py --verify
    python3 scripts/backfill_month.py --table-id tblxxxx
    FAMILY_CFO_ROOT=/path/to/family-cfo python3 scripts/backfill_month.py

If ``--table-id`` is omitted, exactly one remote table whose name starts with
``FamilyCFO_交易明细`` must exist; otherwise the script stops and lists the
candidates instead of guessing.
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if (PROJECT_ROOT / "src" / "family_cfo").is_dir():
    sys.path.insert(0, str(PROJECT_ROOT / "src"))

from family_cfo.core.config import load_config  # noqa: E402
from family_cfo.integrations.feishu.client import FeishuClient  # noqa: E402

BATCH = 500


def text_of(value) -> str:
    if value is None:
        return ""
    if isinstance(value, list):
        return "".join(
            p.get("text", "") if isinstance(p, dict) else str(p) for p in value
        ).strip()
    return str(value).strip()


def month_of(ms) -> str | None:
    if not ms:
        return None
    try:
        return datetime.fromtimestamp(int(ms) / 1000).strftime("%Y-%m")
    except (ValueError, OSError, TypeError, OverflowError):
        return None


def fetch_all(client: FeishuClient, table_id: str) -> list[dict]:
    out: list[dict] = []
    token = None
    while True:
        res = client.list_records(table_id, page_token=token, page_size=BATCH)
        out.extend(res.get("items") or [])
        token = res.get("page_token")
        if not res.get("has_more"):
            break
    return out


def resolve_table_id(client: FeishuClient, requested: str | None) -> str:
    if requested:
        return requested
    tables = client.list_tables()
    candidates = [
        t for t in tables if str(t.get("name", "")).startswith("FamilyCFO_交易明细")
    ]
    if len(candidates) == 1:
        table_id = candidates[0].get("table_id") or candidates[0].get("id")
        if table_id:
            return str(table_id)
    names = ", ".join(f"{t.get('name')}({t.get('table_id') or t.get('id')})" for t in candidates)
    raise SystemExit(
        "无法唯一确定交易表，请用 --table-id 指定。候选: "
        + (names or "未找到 FamilyCFO_交易明细*")
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="批量回填飞书交易明细的月份字段")
    parser.add_argument("--root", type=Path, default=None, help="项目根目录")
    parser.add_argument("--table-id", default=None, help="飞书数据表 ID")
    parser.add_argument("--verify", action="store_true", help="只校验，不写入")
    args = parser.parse_args()

    settings = load_config(root=args.root or PROJECT_ROOT)
    client = FeishuClient(settings)
    try:
        table_id = resolve_table_id(client, args.table_id)
        records = fetch_all(client, table_id)
        print(f"表 {table_id} 共 {len(records)} 条")

        pending: list[dict] = []
        unknown = 0
        for rec in records:
            fields = rec.get("fields") or {}
            if text_of(fields.get("月份")):
                continue
            month = month_of(fields.get("日期"))
            if not month:
                unknown += 1
                continue
            pending.append({"record_id": rec["record_id"], "fields": {"月份": month}})

        print(f"待补月份: {len(pending)} 条（无日期无法判定: {unknown} 条）")
        if args.verify:
            return 0

        done = 0
        for i in range(0, len(pending), BATCH):
            chunk = pending[i : i + BATCH]
            client.batch_update(table_id, chunk)
            done += len(chunk)
            print(f"  已更新 {done}/{len(pending)}")

        records = fetch_all(client, table_id)
        tagged = sum(1 for r in records if text_of((r.get("fields") or {}).get("月份")))
        print(f"\n复核: {tagged}/{len(records)} 条已带月份标记")
        return 0
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
