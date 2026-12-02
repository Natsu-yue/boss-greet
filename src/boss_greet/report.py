"""把投递记录整理成表格。

数据散在三处：``state.json``（已发送）、``logs/apply-*.jsonl``（每次发送的结果）、
``shortlist.json``（薪资、城市这些岗位属性）。这个模块负责合并成一张方便看的表。
"""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path

COLUMNS = ("时间", "公司", "岗位", "城市", "日薪", "状态")

STATUS_LABELS = {
    "applied": "已送达",
    "partial": "未确认",
    "error": "失败",
    "closed": "已关闭",
    "unavailable": "无按钮",
    "rehearsed": "演练",
}


def _load_logs(logs_dir: Path) -> dict[str, dict]:
    """把 logs/*.jsonl 读成 {link: 最后一条记录}。"""
    records: dict[str, dict] = {}
    for path in sorted(logs_dir.glob("apply-*.jsonl")):
        try:
            for line in path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                item = json.loads(line)
                link = item.get("link")
                if link:
                    records[link] = item
        except Exception:
            continue
    return records


def _load_shortlist(path: Path | None) -> dict[str, dict]:
    if not path or not path.is_file():
        return {}
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return {row.get("link"): row for row in rows if row.get("link")}


def collect_rows(
    state,
    logs_dir: Path,
    shortlist_path: Path | None = None,
    since: str | None = None,
) -> list[dict]:
    """合并三处数据，按时间升序返回。"""
    logs = _load_logs(logs_dir)
    shortlist = _load_shortlist(shortlist_path)
    rows: list[dict] = []

    for link, meta in (state.data.get("sent") or {}).items():
        at = (meta.get("at") or "")
        if since and at[:10] < since:
            continue
        extra = logs.get(link) or {}
        job = shortlist.get(link) or {}
        rows.append({
            "时间": at[11:16] if len(at) >= 16 else at,
            "_date": at[:10],
            "公司": meta.get("company") or extra.get("company") or "",
            "岗位": meta.get("title") or extra.get("title") or "",
            "城市": job.get("city") or "",
            "日薪": job.get("salary") or "",
            "状态": STATUS_LABELS.get(extra.get("status", "applied"), "已送达"),
        })

    rows.sort(key=lambda r: (r["_date"], r["时间"]))
    return rows


def render_markdown(rows: list[dict], title: str = "") -> str:
    if not rows:
        return (title + "\n\n没有记录。\n") if title else "没有记录。\n"

    dates = sorted({r["_date"] for r in rows})
    out: list[str] = []
    if title:
        out.append(title)
    out.append(f"共 {len(rows)} 条，{dates[0]} 至 {dates[-1]}\n")

    # 按日期分段，读起来比一张大表清楚
    for date in dates:
        group = [r for r in rows if r["_date"] == date]
        out.append(f"\n## {date}（{len(group)} 条）\n")
        out.append("| " + " | ".join(COLUMNS) + " |")
        out.append("|" + "---|" * len(COLUMNS))
        for row in group:
            out.append("| " + " | ".join(str(row.get(c, "")) for c in COLUMNS) + " |")
    return "\n".join(out) + "\n"


def render_csv(rows: list[dict]) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(COLUMNS), extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow({c: row.get(c, "") for c in COLUMNS})
    return buffer.getvalue()
