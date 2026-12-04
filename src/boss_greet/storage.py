"""落盘：岗位 CSV、候选清单、已发送状态、发送日志。

全部用明文文件，没有数据库——出问题时你能直接打开看，也方便进 git 忽略后备份。
"""

from __future__ import annotations

import csv
import json
import re
import time
from pathlib import Path

from .models import CSV_FIELDS, Job


def write_jobs_csv(path: Path, jobs: list[Job]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_FIELDS)
        writer.writeheader()
        for job in jobs:
            writer.writerow(job.to_row())
    return path


def read_jobs_csv(path: Path) -> list[Job]:
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        return [Job.from_row(row) for row in csv.DictReader(fh)]


def load_all_jobs(jobs_dir: Path) -> list[Job]:
    """读 jobs 目录下所有 CSV 并按 link 去重。"""
    jobs: list[Job] = []
    seen: set[str] = set()
    for path in sorted(jobs_dir.rglob("*.csv")):
        try:
            for job in read_jobs_csv(path):
                if job.link and job.link not in seen:
                    seen.add(job.link)
                    jobs.append(job)
        except Exception as exc:
            print(f"[warn] 读不了 {path}：{exc}")
    return jobs


def save_shortlist(path: Path, jobs: list[Job]) -> Path:
    payload = []
    for index, job in enumerate(jobs, 1):
        row = job.to_row()
        row["index"] = index
        payload.append(row)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def load_shortlist(path: Path) -> list[dict]:
    if not path.is_file():
        raise FileNotFoundError(f"没有候选清单 {path}，先跑 `boss-greet list`")
    return json.loads(path.read_text(encoding="utf-8"))


class State:
    """已发送过的岗位、失败次数、已确认关闭的岗位、当日计数。"""

    def __init__(self, path: Path):
        self.path = path
        self.data: dict = {"sent": {}, "daily": {}, "attempts": {}, "closed": {}}
        self.load()

    def load(self) -> None:
        if self.path.is_file():
            try:
                self.data = json.loads(self.path.read_text(encoding="utf-8"))
            except Exception:
                self.data = {"sent": {}, "daily": {}, "attempts": {}, "closed": {}}
        for key in ("sent", "daily", "attempts", "closed"):
            self.data.setdefault(key, {})

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")

    @staticmethod
    def today() -> str:
        return time.strftime("%Y-%m-%d")

    def was_sent(self, link: str) -> bool:
        return link in self.data["sent"]

    def sent_today(self) -> int:
        return int(self.data["daily"].get(self.today(), 0))

    def mark_sent(self, link: str, note: dict | None = None) -> None:
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        self.data["sent"][link] = {"at": stamp, **(note or {})}
        self.data["daily"][self.today()] = self.sent_today() + 1
        self.save()

    # ---- 失败与关闭 ----
    def failure_count(self, link: str) -> int:
        record = self.data["attempts"].get(link) or {}
        return int(record.get("count", 0))

    def mark_failed(self, link: str, reason: str) -> None:
        """记一次失败。同一岗位反复重试既浪费时间，也更容易触发风控。"""
        record = dict(self.data["attempts"].get(link) or {})
        record["count"] = int(record.get("count", 0)) + 1
        record["last_error"] = reason
        record["at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        self.data["attempts"][link] = record
        self.save()

    def is_closed(self, link: str) -> bool:
        return link in self.data["closed"]

    def mark_closed(self, link: str, note: dict | None = None) -> None:
        """岗位已关闭是硬状态：以后不再尝试，除非手动清掉 state 里的记录。"""
        self.data["closed"][link] = {
            "at": time.strftime("%Y-%m-%d %H:%M:%S"),
            **(note or {}),
        }
        self.save()


def append_log(logs_dir: Path, record: dict) -> Path:
    logs_dir.mkdir(parents=True, exist_ok=True)
    path = logs_dir / f"apply-{time.strftime('%Y%m%d')}.jsonl"
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    return path


def partition_sent(jobs: list[Job], state: State) -> tuple[list[Job], list[Job]]:
    """把候选拆成（没投过, 投过）两组。

    候选清单里混着已经打过招呼的岗位是常见情况：今天 list 一次、明天再 list 一次，
    同一批岗位还在池子里。默认把它们剔掉，避免"挑了半天序号，send 时被静默跳过"。
    """
    unsent: list[Job] = []
    sent: list[Job] = []
    for job in jobs:
        if state.was_sent(job.link):
            sent.append(job)
        else:
            unsent.append(job)
    return unsent, sent


def company_key(name: str) -> str:
    """公司名的归一化键，用于判断"是不是同一家公司"。

    BOSS 上同一家公司常以不同写法出现：``森域星禾`` / ``森域星禾科技`` /
    ``森域星禾（上海）有限公司``。按原字符串比对会把它们当成三家，于是重复打招呼。
    """
    # 先去掉括号里的内容（"森域星禾（上海）" → "森域星禾"），再清掉空白与符号
    text = re.sub(r"[（(【\[].*?[）)】\]]", "", name or "")
    text = re.sub(r"[\s\-_（）()【】\[\]·,，.。]", "", text)
    suffixes = (
        "股份有限公司", "有限责任公司", "有限公司", "集团", "科技", "技术",
        "股份", "公司", "（中国）", "网络", "信息",
    )
    changed = True
    while changed and text:
        changed = False
        for suffix in suffixes:
            if text.endswith(suffix) and len(text) > len(suffix):
                text = text[: -len(suffix)]
                changed = True
    return text


def contacted_companies(state: State) -> set[str]:
    """已经建立过聊天的公司（归一化后的键）。

    HR 是按公司算的：同一家公司挂五个岗位，背后可能是同一个招聘账号。已经打过招呼
    的公司换个岗位再发一遍，对 HR 就是重复骚扰——这跟"同一个链接发两次"是两回事，
    只按链接去重挡不住。
    """
    names = set()
    for meta in state.data.get("sent", {}).values():
        company = str(meta.get("company") or "").strip()
        if company:
            names.add(company_key(company))
    return names


def partition_by_company(
    jobs: list[Job], state: State
) -> tuple[list[Job], list[Job]]:
    """把候选拆成（公司没接触过, 公司已接触过）两组。"""
    companies = contacted_companies(state)
    fresh: list[Job] = []
    skipped: list[Job] = []
    for job in jobs:
        if job.company and company_key(job.company) in companies:
            skipped.append(job)
        else:
            fresh.append(job)
    return fresh, skipped
