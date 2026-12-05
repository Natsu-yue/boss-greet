"""命令行入口。

设计原则：**危险动作必须显式确认**。``send`` 不带 ``--yes`` 只打印，不会碰浏览器。
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from . import __version__
from .cities import all_cities, expand
from .config import Config, default_data_dir
from .crawler import RiskControlError, crawl
from .filters import (
    AI_TERMS,
    EXCLUDED_DOMAIN_TERMS,
    FilterOptions,
    apply_filters,
    explain,
    rank,
    summarize_by_direction,
)
from .models import Job
from .storage import (
    State,
    load_all_jobs,
    load_shortlist,
    partition_by_company,
    partition_sent,
    save_shortlist,
    write_jobs_csv,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="boss-greet",
        description="BOSS 直聘自动打招呼 CLI（本地运行、限速、可审计）",
    )
    parser.add_argument("--version", action="version", version=f"boss-greet {__version__}")
    parser.add_argument("--data-dir", type=Path, default=None, help="数据目录，默认 ~/.boss-greet")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init", help="初始化数据目录与配置样例")
    sub.add_parser("cities", help="列出支持的城市")
    sub.add_parser("status", help="查看已发送统计与今日配额")

    login = sub.add_parser("login", help="打开浏览器扫码登录（登录态本地持久化）")
    login.add_argument("--timeout", type=float, default=300.0, help="等待扫码的秒数")

    crawl_cmd = sub.add_parser("crawl", help="按关键词+城市抓岗位到本地 CSV")
    crawl_cmd.add_argument("-p", "--position", action="append", required=True,
                           help="关键词，可重复或用逗号分隔")
    crawl_cmd.add_argument("-c", "--city", required=True, help="城市名，支持「江浙沪」这类大区")
    crawl_cmd.add_argument("-n", "--count", type=int, default=15, help="每个关键词×城市抓多少条")
    crawl_cmd.add_argument("--headless", action="store_true", help="无头模式（可能更容易被识别）")

    list_cmd = sub.add_parser("list", help="过滤本地 CSV，生成候选清单")
    list_cmd.add_argument("--intern", action="store_true", help="找实习：保留日薪与实习/助理岗")
    list_cmd.add_argument("--for-fresh", action="store_true", help="只要应届/在校/经验不限")
    list_cmd.add_argument("--min-salary", type=float, default=0.0, help="月薪下限（K）")
    list_cmd.add_argument("--degree", default=None, help="你的学历：大专/本科/硕士/博士")
    list_cmd.add_argument("--all", action="store_true", help="不按方向过滤")
    list_cmd.add_argument(
        "--require-ai", action="store_true",
        help="只保留有 AI 相关词的岗位（纯全栈/后端会被剔除）",
    )
    list_cmd.add_argument("--limit", type=int, default=40, help="最多显示多少条")
    list_cmd.add_argument("--explain", action="store_true", help="同时打印被剔除岗位的原因")
    list_cmd.add_argument(
        "--include-sent", action="store_true",
        help="把已经打过招呼的岗位也列出来（默认跳过）",
    )
    list_cmd.add_argument(
        "--allow-same-company", action="store_true",
        help="允许同一家公司的其他岗位（默认公司打过招呼就跳过）",
    )

    send_cmd = sub.add_parser("send", help="给候选清单里的岗位点「立即沟通」并发招呼语")
    send_cmd.add_argument("--only", required=True, help="序号，如 1,3,5 或 2-8")
    send_cmd.add_argument("--max", default=None,
                          help="本次最多发多少（默认取配置；all = 不限制）")
    send_cmd.add_argument("--target", type=int, default=None,
                          help="一直发到成功 N 条为止（自动跨批，配合单次上限使用）")
    send_cmd.add_argument("--yes", action="store_true", help="确认真的发送（不加只打印）")
    send_cmd.add_argument("--dry-run", action="store_true", help="只打印，不碰浏览器")
    send_cmd.add_argument(
        "--rehearse", action="store_true",
        help="演练：打开聊天、输入招呼语、校验落点，然后清空——不发送任何消息",
    )
    send_cmd.add_argument("--headless", action="store_true", help="无头模式")
    send_cmd.add_argument(
        "--skip-mismatch", action="store_true",
        help="跳过 scan 判定为门槛不符（学历/专业）的岗位",
    )
    send_cmd.add_argument(
        "--retry-failed", action="store_true",
        help="允许重试失败过的岗位（已确认关闭的仍然跳过）",
    )
    send_cmd.add_argument(
        "--allow-same-company", action="store_true",
        help="允许给已打过招呼的公司发它的其他岗位（默认跳过）",
    )

    check_cmd = sub.add_parser(
        "check", help="逐个打开候选链接，检查岗位是否还开着（发之前先跑一遍）")
    check_cmd.add_argument("--only", default=None, help="只检查这些序号，如 1,3,5")
    check_cmd.add_argument(
        "--no-prune", action="store_true",
        help="保留已关闭的岗位（默认直接删掉）",
    )
    check_cmd.add_argument("--headless", action="store_true", help="无头模式")

    scan_cmd = sub.add_parser(
        "scan", help="逐个读 JD 正文，标注学历/专业/经验/证书门槛")
    scan_cmd.add_argument("--only", default=None, help="只扫描这些序号，如 1,3,5")
    scan_cmd.add_argument("--limit", type=int, default=0, help="最多扫多少条（0 = 全部）")
    scan_cmd.add_argument("--no-write", action="store_true", help="不把结果写回候选清单")
    scan_cmd.add_argument("--headless", action="store_true", help="无头模式")

    run_cmd = sub.add_parser(
        "run", help="一条命令跑完：抓取 → 筛选 → 校验/读 JD → 发送")
    run_cmd.add_argument("-p", "--position", action="append", default=None,
                         help="关键词，可重复或用逗号分隔")
    run_cmd.add_argument("-c", "--city", default="江浙沪",
                         help="城市或大区（默认江浙沪，含泰州）")
    run_cmd.add_argument("-n", "--count", type=int, default=15, help="每个关键词×城市抓多少")
    run_cmd.add_argument("--target", type=int, default=20, help="本次想发多少条")
    run_cmd.add_argument("--buffer", type=float, default=2.0,
                         help="候选池倍数（默认备 2 倍，校验会掉一批）")
    run_cmd.add_argument("--for-fresh", action="store_true", help="只要应届/在校/经验不限")
    run_cmd.add_argument("--min-salary", type=float, default=0.0, help="月薪下限（K）")
    run_cmd.add_argument("--degree", default=None, help="你的学历：大专/本科/硕士/博士")
    run_cmd.add_argument("--require-ai", action="store_true", help="只留有 AI 相关词的岗位")
    run_cmd.add_argument("--yes", action="store_true", help="确认真的发送（不加只准备清单）")
    run_cmd.add_argument("--headless", action="store_true", help="无头模式")

    export_cmd = sub.add_parser("export", help="把投递记录导出成表格（md / csv）")
    export_cmd.add_argument("--since", default=None, help="只看这天以后，格式 2026-12-01")
    export_cmd.add_argument("--format", choices=("md", "csv"), default="md", help="输出格式")
    export_cmd.add_argument("--out", default=None, help="写到文件；不给就打印到屏幕")

    return parser


def _expand_keywords(values: list[str]) -> list[str]:
    out: list[str] = []
    for value in values:
        for part in value.replace("，", ",").split(","):
            part = part.strip()
            if part:
                out.append(part)
    return out


def cmd_init(cfg: Config) -> int:
    cfg.ensure_dirs()
    path = cfg.write_sample_config()
    print(f"数据目录：{cfg.data_dir}")
    print(f"配置样例：{path}")
    print("\n下一步：")
    print("  1) boss-greet login")
    print('  2) boss-greet crawl -p "大模型应用开发" -c 上海 -n 15')
    print("  3) boss-greet list --for-fresh --intern")
    print("  4) boss-greet send --only 1,2,3 --yes")
    return 0


def cmd_cities() -> int:
    names = all_cities()
    print(f"支持 {len(names)} 个城市（也可以用 --city 传「江浙沪」这类大区）：\n")
    width = 6
    for i in range(0, len(names), width):
        print("  " + "  ".join(f"{n:<4}" for n in names[i: i + width]))
    return 0


def cmd_status(cfg: Config) -> int:
    state = State(cfg.state_path)
    total = len(state.data["sent"])
    today = state.sent_today()
    print(f"今日已发：{today} / {cfg.daily_cap}")
    print(f"累计已发：{total}")
    if state.data["sent"]:
        recent = sorted(state.data["sent"].items(), key=lambda kv: kv[1].get("at", ""))[-5:]
        print("\n最近 5 条：")
        for link, meta in recent:
            print(f"  {meta.get('at', '')}  {meta.get('company', '')} | {meta.get('title', '')}")
            print(f"    {link}")
    return 0


def cmd_login(cfg: Config, args) -> int:
    from .browser import Session
    from .sender import ensure_login

    cfg.ensure_dirs()
    with Session(cfg.browser_port, cfg.profile_dir, headless=False) as session:
        if ensure_login(session, timeout=args.timeout):
            return 0
    print("没等到登录。浏览器窗口保持打开的话，扫码后重跑 `boss-greet login` 即可。")
    return 1


def cmd_crawl(cfg: Config, args) -> int:
    from .browser import Session

    cfg.ensure_dirs()
    keywords = _expand_keywords(args.position)
    cities = expand(args.city)
    if not cities:
        print(f"没收录城市「{args.city}」，用 `boss-greet cities` 查看支持的城市")
        return 2

    print(f"关键词：{', '.join(keywords)}")
    print(f"城市：{', '.join(cities)}")
    print(f"每格抓取：{args.count} 条\n")

    try:
        with Session(cfg.browser_port, cfg.profile_dir, headless=args.headless) as session:
            jobs = crawl(session, keywords, cities, count=args.count, on_progress=print)
    except RiskControlError as exc:
        print(f"\n停止：{exc}")
        return 3

    if not jobs:
        print("一条都没抓到。先确认登录态：boss-greet login")
        return 1

    stamp = ""
    import time as _time

    stamp = _time.strftime("%Y%m%d-%H%M")
    out = cfg.jobs_dir / f"crawl-{stamp}.csv"
    write_jobs_csv(out, jobs)
    print(f"\n共 {len(jobs)} 条，已写入 {out}")
    print("下一步：boss-greet list --for-fresh  （找实习加 --intern）")
    return 0


def cmd_list(cfg: Config, args) -> int:
    cfg.ensure_dirs()
    jobs = load_all_jobs(cfg.jobs_dir)
    if not jobs:
        print("本地还没有岗位数据，先跑 `boss-greet crawl`")
        return 1

    opts = FilterOptions(
        intern=args.intern or cfg.intern_mode,
        for_fresh=args.for_fresh,
        min_salary=args.min_salary,
        degree=args.degree or cfg.degree,
        require_direction=not args.all,
        require_ai_signal=cfg.require_ai_signal or getattr(args, "require_ai", False),
        allow_content_jobs=cfg.allow_content_jobs,
        ai_terms=AI_TERMS + tuple(cfg.extra_ai_terms),
        exclude_terms=EXCLUDED_DOMAIN_TERMS + tuple(cfg.extra_exclude_terms),
    )
    passed = rank(apply_filters(jobs, opts), cfg.priority_cities)

    state = State(cfg.state_path)
    if args.include_sent:
        unsent, already = passed, []
    else:
        unsent, already = partition_sent(passed, state)

    same_company: list[Job] = []
    if not args.allow_same_company:
        unsent, same_company = partition_by_company(unsent, state)

    print(f"原始 {len(jobs)} 条 → 通过 {len(passed)} 条")
    if already:
        print(f"其中 {len(already)} 条已经打过招呼，默认跳过"
              "（要看它们加 --include-sent）")
    if same_company:
        print(f"另有 {len(same_company)} 条属于已打过招呼的公司，默认跳过"
              "（要投同公司其他岗位加 --allow-same-company）")
        for job in same_company[:5]:
            print(f"   · {job.company} | {job.title}")
    print(f"可选 {len(unsent)} 条")
    if unsent:
        counts = summarize_by_direction(unsent)
        print("方向分布：" + "、".join(f"{k}{v}" for k, v in counts.items() if v))
    print()

    shown = unsent[: args.limit]
    for index, job in enumerate(shown, 1):
        print(f"{index:3d}. {job.company} | {job.title} | {job.salary} | {job.city} | "
              f"{job.experience} | {job.degree}")

    save_shortlist(cfg.shortlist_path, shown)
    print(f"\n候选清单已写入 {cfg.shortlist_path}（共 {len(shown)} 条，send 的序号依据它）")

    if args.explain:
        print("\n被剔除的部分岗位（前 15 条）：")
        for line in explain(jobs, opts):
            print(f"  {line}")
    return 0


def cmd_export(cfg: Config, args) -> int:
    from .report import collect_rows, render_csv, render_markdown

    state = State(cfg.state_path)
    rows = collect_rows(state, cfg.logs_dir, cfg.shortlist_path, since=args.since)
    if not rows:
        print("没有可导出的记录")
        # 返回 0：没记录不是错误，脚本里调用不该被当成失败
        return 0

    if args.format == "csv":
        text = render_csv(rows)
    else:
        title = f"# 投递记录（{args.since} 起）" if args.since else "# 投递记录"
        text = render_markdown(rows, title=title)

    if args.out:
        path = Path(args.out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8-sig")
        print(f"已导出 {len(rows)} 条到 {path}")
        return 0

    print(text)
    return 0


def cmd_run(cfg: Config, args) -> int:
    """一条命令跑完：抓取 → 筛选 → 校验/读 JD → 分批发送。"""
    from .browser import Session
    from .crawler import crawl
    from .requirements import CandidateProfile
    from .sender import send_until

    cfg.ensure_dirs()
    keywords = _expand_keywords(args.position)
    cities = expand(args.city)
    if not cities:
        print(f"没收录城市「{args.city}」，用 `boss-greet cities` 查看支持的城市")
        return 2

    budget = cfg.daily_cap - State(cfg.state_path).sent_today()
    target = min(args.target, budget)
    if target <= 0:
        print(f"今天已发满 {cfg.daily_cap} 条，明天再来。")
        return 1

    # 候选池要留缓冲：校验会掉一批关闭岗位、扫描会掉一批门槛不符
    wanted = max(int(target * args.buffer), target + 10)
    print(f"目标 {target} 条，候选池按 {wanted} 条准备")
    print(f"关键词：{', '.join(keywords)}")
    print(f"城市：{', '.join(cities)}\n")

    with Session(cfg.browser_port, cfg.profile_dir, headless=args.headless) as session:
        jobs = crawl(session, keywords, cities, count=args.count, on_progress=print)
        if not jobs:
            print("一条都没抓到。先确认登录态：boss-greet login")
            return 1

        opts = FilterOptions(
            intern=True,          # run 是"投实习"流程，日薪岗保留
            for_fresh=args.for_fresh,
            min_salary=args.min_salary,
            degree=args.degree or cfg.degree,
            require_direction=True,
            require_ai_signal=cfg.require_ai_signal or args.require_ai,
            allow_content_jobs=cfg.allow_content_jobs,
            ai_terms=AI_TERMS + tuple(cfg.extra_ai_terms),
            exclude_terms=EXCLUDED_DOMAIN_TERMS + tuple(cfg.extra_exclude_terms),
        )
        passed = rank(apply_filters(jobs, opts), cfg.priority_cities)
        state = State(cfg.state_path)
        unsent, already = partition_sent(passed, state)
        unsent, contacted = partition_by_company(unsent, state)
        print(f"\n筛完：通过 {len(passed)} 条，已投过 {len(already)} 条，"
              f"公司已联系 {len(contacted)} 条")

        picked = unsent[:wanted]
        shortlist_rows: list[dict] = []
        for i, job in enumerate(picked, 1):
            row = job.to_row()
            row["index"] = i
            shortlist_rows.append(row)
        if not picked:
            print("没有可投的岗位了，换个关键词试试。")
            return 1
        print(f"候选清单：{len(picked)} 条\n")

        closed_links, stats = _scan_rows(
            session, cfg, shortlist_rows, CandidateProfile(degree=cfg.degree), quiet=False)
        print(f"\n校验完成：已关闭 {stats['closed']}、门槛不符 {stats['mismatch']}"
              f"（其中 {stats['by_degree']} 条按学历直接跳过）")

        keep = prune_closed(shortlist_rows, closed_links)
        cfg.shortlist_path.write_text(
            json.dumps(keep, ensure_ascii=False, indent=2), encoding="utf-8")

        if not args.yes:
            print(f"\n预览模式：以上 {len(keep)} 条已写进 {cfg.shortlist_path}，什么都没发。")
            print("确认后加 --yes 真正发送，或 `boss-greet send --only 1-10 --yes`")
            return 0

        jobs_to_send = [Job.from_row(r) for r in keep if r.get("jd_verdict") != "mismatch"]
        results = send_until(
            session, jobs_to_send, cfg, state, target,
            dry_run=False, retry_failed=False, allow_same_company=False,
        )

    applied = sum(1 for r in results if r.status == "applied")
    print(f"\n完成：目标 {target} 条，实际发出 {applied} 条")
    return 0 if applied else 1


def cmd_check(cfg: Config, args) -> int:
    from .browser import Session
    from .sender import PAGE_STATE_CLOSED, PAGE_STATE_OPEN, job_page_state

    try:
        rows = load_shortlist(cfg.shortlist_path)
    except FileNotFoundError as exc:
        print(exc)
        return 1

    by_index = {row_index(row): row for row in rows}
    if args.only:
        wanted = _parse_indices(args.only)
        picked = [by_index[i] for i in wanted if i in by_index]
    else:
        picked = list(rows)
    if not picked:
        print("没有要检查的岗位")
        return 1

    labels = {
        PAGE_STATE_OPEN: "可沟通",
        PAGE_STATE_CLOSED: "已关闭",
        "no_button": "无按钮",
    }

    checked: list[tuple[dict, str]] = []
    with Session(cfg.browser_port, cfg.profile_dir, headless=args.headless) as session:
        tab = session.tab
        for row in picked:
            job = Job.from_row(row)
            tab.get(job.link)
            time.sleep(2.0)
            state = job_page_state(tab)
            checked.append((row, state))
            print(f"{row_index(row):3d}. {job.company} | {job.title} → {labels.get(state, state)}")

    closed = [row for row, state in checked if state != PAGE_STATE_OPEN]
    print(f"\n检查 {len(checked)} 条：可沟通 {len(checked) - len(closed)}，异常 {len(closed)}")

    # 把「已关闭」记进 state：下次 list/send 会直接跳过，不用再验证一遍
    truly_closed = [row for row, state in checked if state == PAGE_STATE_CLOSED]
    if truly_closed:
        state_store = State(cfg.state_path)
        for row in truly_closed:
            state_store.mark_closed(
                row.get("link") or "",
                {"company": row.get("company") or "", "title": row.get("title") or ""},
            )
        print(f"已记下 {len(truly_closed)} 个已关闭岗位，之后不会再尝试")

    # 默认直接删掉：留在清单里只会每天重新验证一次，纯浪费
    if closed and not getattr(args, "no_prune", False):
        closed_links = {row.get("link") or "" for row in closed}
        keep_rows = prune_closed(rows, closed_links)
        cfg.shortlist_path.write_text(
            json.dumps(keep_rows, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"已从候选清单里删掉 {len(closed)} 条，剩 {len(keep_rows)} 条（序号已重排）")
    elif closed:
        print("（--no-prune：已关闭的岗位保留在清单里）")

    return 0 if not closed else 1


def prune_closed(rows: list[dict], closed_links: set[str]) -> list[dict]:
    """删掉已关闭的岗位并重排序号。

    已关闭的岗位留在清单里只会每天重验一遍，纯浪费；所以默认直接删掉。
    """
    keep = [r for r in rows if (r.get("link") or "") not in closed_links]
    for i, row in enumerate(keep, 1):
        row["index"] = i
    return keep


def _scan_rows(
    session,
    cfg: Config,
    rows: list[dict],
    profile,
    *,
    quiet: bool = False,
) -> tuple[set[str], dict[str, int]]:
    """打开每个候选页，一次完成「判关闭 + 读 JD 门槛」。

    以前 check 和 scan 各开一遍页面（43 条 = 86 次加载），现在合并成一次。
    已关闭的岗位会写进 state 并从候选清单里删掉——留着只会每天重验一遍。
    """
    from .crawler import jd_text_from_tab
    from .filters import degree_too_high
    from .requirements import analyze
    from .sender import PAGE_STATE_CLOSED, job_page_state

    state_store = State(cfg.state_path)
    stats = {"ok": 0, "warn": 0, "mismatch": 0, "unknown": 0, "closed": 0, "by_degree": 0}
    closed_links: set[str] = set()
    tab = session.tab

    for row in rows:
        job = Job.from_row(row)
        card_degree = row.get("degree") or job.degree or ""

        # 卡片上就写着「硕士」的，没必要打开详情页
        if degree_too_high(card_degree, profile.degree):
            row["jd_verdict"] = "mismatch"
            row["jd_reason"] = f"卡片学历要求{card_degree}"
            row["jd_summary"] = "未打开详情页（列表页学历已不符）"
            stats["mismatch"] += 1
            stats["by_degree"] += 1
            if not quiet:
                print(f"{row_index(row):3d}. {job.company} | {job.title} → 跳过：要求{card_degree}")
            continue

        tab.get(job.link)
        time.sleep(1.6)

        if job_page_state(tab) == PAGE_STATE_CLOSED:
            state_store.mark_closed(job.link, {"company": job.company, "title": job.title})
            closed_links.add(job.link)
            stats["closed"] += 1
            if not quiet:
                print(f"{row_index(row):3d}. {job.company} | {job.title} → 已关闭，从清单删除")
            continue

        verdict, reasons, jd_summary = analyze(jd_text_from_tab(tab), profile)
        stats[verdict] = stats.get(verdict, 0) + 1
        row["jd_verdict"] = verdict
        row["jd_reason"] = "；".join(reasons)
        row["jd_summary"] = jd_summary
        if not quiet:
            print(f"{row_index(row):3d}. {job.company} | {job.title}")
            print(f"     JD: {jd_summary}")
            print(f"     → {verdict}：{'；'.join(reasons)}" if reasons else "     → ok")

    return closed_links, stats


def cmd_scan(cfg: Config, args) -> int:
    """读 JD 正文，标注每个岗位的门槛与匹配结论（顺带剔除已关闭岗位）。"""
    from .browser import Session
    from .requirements import CandidateProfile

    try:
        rows = load_shortlist(cfg.shortlist_path)
    except FileNotFoundError as exc:
        print(exc)
        return 1

    by_index = {row_index(row): row for row in rows}
    if args.only:
        wanted = _parse_indices(args.only)
        picked = [by_index[i] for i in wanted if i in by_index]
    else:
        picked = list(rows)
    if args.limit:
        picked = picked[: args.limit]
    if not picked:
        print("没有要扫描的岗位")
        return 1

    profile = CandidateProfile(degree=cfg.degree)
    with Session(cfg.browser_port, cfg.profile_dir, headless=args.headless) as session:
        closed_links, stats = _scan_rows(session, cfg, picked, profile)

    print(f"\n扫描 {len(picked)} 条：ok {stats['ok']}、warn {stats['warn']}、"
          f"mismatch {stats['mismatch']}（其中 {stats['by_degree']} 条按列表页学历直接跳过）、"
          f"unknown {stats['unknown']}、已关闭 {stats['closed']}")
    if stats["unknown"]:
        print(f"注意：{stats['unknown']} 条没读到 JD 正文，它们的门槛**未经验证**，"
              "不要当成「没有限制」")

    if closed_links:
        keep = prune_closed(rows, closed_links)
        cfg.shortlist_path.write_text(
            json.dumps(keep, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"已删掉 {len(closed_links)} 个已关闭岗位，清单剩 {len(keep)} 条（序号已重排）")
    elif not args.no_write:
        cfg.shortlist_path.write_text(
            json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"结果已写回 {cfg.shortlist_path}（send --skip-mismatch 会用到）")

    return 0


def row_index(row: dict) -> int:
    """候选清单里的序号。

    历史上有两种写法：``index``（本工具 save_shortlist 写的）和 ``_index``
    （早期脚本/外部工具写的）。两种都认，免得读到别人的清单直接 KeyError。
    """
    for key in ("index", "_index"):
        if key in row:
            return int(row[key])
    raise KeyError("候选清单缺少 index/_index 字段")


def parse_max(value) -> int | None:
    """解析 ``--max``。``all``/``0`` 表示不限制（给一个足够大的数）。"""
    if value is None:
        return None
    text = str(value).strip().lower()
    if text in ("all", "0", "none", ""):
        return 10**6
    try:
        return int(text)
    except ValueError as exc:
        raise SystemExit(f"--max 需要整数或 all，收到 {value!r}") from exc


def _parse_indices(spec: str) -> list[int]:
    out: list[int] = []
    for part in spec.replace("，", ",").split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            start, end = part.split("-", 1)
            out.extend(range(int(start), int(end) + 1))
        else:
            out.append(int(part))
    return out


def cmd_send(cfg: Config, args) -> int:
    from .browser import Session
    from .sender import send_batch, send_until

    cfg.ensure_dirs()
    try:
        rows = load_shortlist(cfg.shortlist_path)
    except FileNotFoundError as exc:
        print(exc)
        return 1

    by_index = {row_index(row): row for row in rows}
    wanted = _parse_indices(args.only)
    picked = [by_index[i] for i in wanted if i in by_index]
    if not picked:
        print("没选中任何岗位，检查 --only 的序号")
        return 1

    if args.skip_mismatch:
        blocked = [row for row in picked if row.get("jd_verdict") == "mismatch"]
        if blocked:
            print(f"跳过 {len(blocked)} 个 JD 门槛不符的岗位（scan 的结论）：")
            for row in blocked[:8]:
                print(f"   · {row.get('company') or ''} | {row.get('title') or ''}"
                      f" —— {row.get('jd_reason') or row.get('jd_verdict')}")
            picked = [row for row in picked if row.get("jd_verdict") != "mismatch"]
        if not picked:
            print("没有符合条件的岗位了")
            return 1
        if not any(row.get("jd_verdict") for row in picked):
            print("提示：这条清单没有 JD 结论，先跑 `boss-greet scan` 才有过滤依据")

    jobs = [Job.from_row(row) for row in picked]

    cap = parse_max(args.max)
    if cap is not None:
        cfg.max_per_batch = cap

    from . import greeting as greet

    print(f"选中 {len(jobs)} 个岗位：\n")
    for row, job in zip(picked, jobs, strict=True):
        verdict = row.get("jd_verdict")
        tag = ""
        if verdict == "warn":
            tag = f"  ⚠ {row.get('jd_reason') or ''}"
        elif verdict == "mismatch":
            tag = f"  ✗ {row.get('jd_reason') or ''}"
        print(f"  {job.display()}{tag}")
        print(f"    {greet.render(cfg.template, job)}\n")

    if args.dry_run or (not args.yes and not args.rehearse):
        print("以上只是预览，什么都没发。")
        if not args.rehearse:
            print("确认无误后加 --yes 真正发送：boss-greet send --only ... --yes")
            print("想先验证选择器还能用，加 --rehearse（会打字但不会发送）")
        return 0

    state = State(cfg.state_path)
    with Session(cfg.browser_port, cfg.profile_dir, headless=args.headless) as session:
        if args.target:
            results = send_until(
                session, jobs, cfg, state, args.target,
                dry_run=False, rehearse=args.rehearse, retry_failed=args.retry_failed,
                allow_same_company=args.allow_same_company,
            )
        else:
            results = send_batch(
                session, jobs, cfg, state,
                dry_run=False, rehearse=args.rehearse, retry_failed=args.retry_failed,
                allow_same_company=args.allow_same_company,
            )

    if args.rehearse:
        ok = sum(1 for r in results if r.status == "rehearsed")
        return 0 if ok else 1

    applied = sum(1 for r in results if r.status == "applied")
    return 0 if applied else 1


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    cfg = Config.load(args.data_dir or default_data_dir())

    if args.command == "init":
        return cmd_init(cfg)
    if args.command == "cities":
        return cmd_cities()
    if args.command == "status":
        return cmd_status(cfg)
    if args.command == "login":
        return cmd_login(cfg, args)
    if args.command == "crawl":
        return cmd_crawl(cfg, args)
    if args.command == "list":
        return cmd_list(cfg, args)
    if args.command == "scan":
        return cmd_scan(cfg, args)
    if args.command == "run":
        return cmd_run(cfg, args)
    if args.command == "export":
        return cmd_export(cfg, args)
    if args.command == "check":
        return cmd_check(cfg, args)
    if args.command == "send":
        return cmd_send(cfg, args)
    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
