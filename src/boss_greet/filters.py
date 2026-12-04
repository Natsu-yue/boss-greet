"""岗位过滤与排序：把几百条原始结果收敛成十几条值得打招呼的。

规则都是可读的、可关掉的——没有任何"黑箱评分"。每条被剔除的岗位都能说出理由，
``explain`` 会把理由打出来，方便你按自己的判断调整。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .models import Job

# 正式岗：这些词说明不是你要的岗位类型
FORMAL_BAD_TITLE = (
    "外包", "派遣", "驻场", "实习", "兼职", "猎头", "销售",
    "合伙人", "标注", "训练师", "体验官", "助理", "客服",
)

# 实习岗：只挡销售类，保留「实习/助理/标注」
INTERN_BAD_TITLE = ("销售", "兼职", "猎头", "合伙人", "客服", "地推", "电销", "陌拜")

DAILY_UNITS = ("元/天", "元/时", "元/周", "元/小时", "/天", "/时")

DEGREE_ORDER = {
    "学历不限": 0, "不限": 0, "初中及以下": 1, "中专/中技": 1, "高中": 1,
    "大专": 2, "本科": 3, "硕士": 4, "博士": 5, "MBA": 5,
}

FRESH_EXPERIENCE = ("在校/应届", "在校", "应届", "经验不限", "1年以内", "无经验")

# 岗位方向：标题/标签命中任意一组即视为目标方向
DIRECTIONS: dict[str, tuple[str, ...]] = {
    "开发": ("开发", "工程师", "后端", "前端", "全栈", "研发"),
    "AI产品": ("AI产品", "AI 产品", "产品经理", "产品运营"),
    "LLM应用": ("大模型", "LLM", "AIGC", "AI应用", "智能体", "Agent", "RAG", "Prompt"),
    "AI评测": ("评测", "测评", "测试", "质量", "评估"),
    "低代码": ("低代码", "LowCode", "无代码", "零代码", "FDE"),
}

# 「方向命中」还不够：标题里有「开发」「工程师」的岗位太多了，单片机、机器人、
# 平面设计都会命中。所以再加两条硬规则——必须真的有 AI 信号，且不能是明确排除的领域。
AI_TERMS: tuple[str, ...] = (
    "AI", "人工智能", "大模型", "LLM", "GPT", "AIGC", "智能体", "Agent",
    "RAG", "Prompt", "提示词", "多模态", "生成式", "机器学习", "深度学习", "模型",
)

# 明确不要的方向：机器人/具身/硬件，以及 AIGC 里的设计、剪辑、内容制作岗
EXCLUDED_DOMAIN_TERMS: tuple[str, ...] = (
    "机器人", "具身", "四足", "巡检", "硬件", "单片机", "嵌入式", "电路", "机械",
    "平面设计", "视觉设计", "美工", "插画", "剪辑", "摄影", "漫剧", "编导", "主播",
    "制作", "短剧", "动画", "配音", "文案", "编剧",
)


@dataclass
class FilterOptions:
    intern: bool = False
    for_fresh: bool = False
    min_salary: float = 0.0
    degree: str = "本科"
    require_direction: bool = True
    extra_bad_title: tuple[str, ...] = field(default_factory=tuple)


def salary_floor(job: Job) -> float:
    """'20-40K·14薪' → 20.0；日薪/时薪返回 0（不是月薪口径）。"""
    raw = (job.salary or "").strip()
    if not raw or any(unit in raw for unit in DAILY_UNITS):
        return 0.0
    head = raw.split("·")[0].replace("K", "").replace("k", "").replace("元/月", "")
    for sep in ("-", "—", "~"):
        if sep in head:
            head = head.split(sep)[0]
            break
    try:
        return float(head)
    except ValueError:
        return 0.0


def degree_rank(job: Job) -> int:
    return DEGREE_ORDER.get((job.degree or "").strip() or "学历不限", 0)


def is_daily_rate(job: Job) -> bool:
    return any(unit in (job.salary or "") for unit in DAILY_UNITS)


def is_anonymous(job: Job) -> bool:
    """「某大型互联网公司」这类匿名雇主基本都是猎头，聊下去拿不到公司名。"""
    return "某" in (job.company or "")


def direction_hits(job: Job) -> list[str]:
    text = job.searchable()
    return [name for name, words in DIRECTIONS.items() if any(w in text for w in words)]


def has_ai_signal(job: Job) -> bool:
    """标题/标签里有没有 AI 相关词。

    没有就是「通用开发岗」或「AIGC 设计岗」，不该进候选。
    """
    text = job.searchable()
    return any(word.lower() in text.lower() for word in AI_TERMS)


def excluded_domain(job: Job) -> str:
    """命中排除方向时返回那个词，否则空串。"""
    text = job.searchable()
    for word in EXCLUDED_DOMAIN_TERMS:
        if word in text:
            return word
    return ""


def rejection_reason(job: Job, opts: FilterOptions) -> str | None:
    """不通过则返回原因，通过返回 None。"""
    title = job.title or ""
    if not title:
        return "无标题"
    if not job.link:
        return "无链接"

    bad_words = INTERN_BAD_TITLE if opts.intern else FORMAL_BAD_TITLE
    for word in (*bad_words, *opts.extra_bad_title):
        if word in title:
            return f"标题含「{word}」"

    if not opts.intern and is_daily_rate(job):
        return "日薪/时薪岗（找实习请加 --intern）"

    if is_anonymous(job):
        return "匿名雇主"

    if (
        opts.for_fresh
        and job.experience
        and not any(tag in job.experience for tag in FRESH_EXPERIENCE)
    ):
        return f"要求{job.experience}"

    candidate = DEGREE_ORDER.get(opts.degree, 3)
    if degree_rank(job) > candidate:
        return f"要求{job.degree}"

    if salary_floor(job) < opts.min_salary:
        return f"薪资低于 {opts.min_salary:.0f}K"

    if opts.require_direction:
        domain = excluded_domain(job)
        if domain:
            return f"明确排除的方向（含「{domain}」）"
        if not direction_hits(job):
            return "方向不匹配"
        if not has_ai_signal(job):
            return "没有 AI 相关信号（纯通用开发/设计岗）"

    return None


def apply_filters(jobs: list[Job], opts: FilterOptions) -> list[Job]:
    return [job for job in jobs if rejection_reason(job, opts) is None]


def explain(jobs: list[Job], opts: FilterOptions, limit: int = 15) -> list[str]:
    """给前 N 条被剔除的岗位列出原因，方便调规则。"""
    out = []
    for job in jobs:
        reason = rejection_reason(job, opts)
        if reason:
            out.append(f"{job.display()}  ← {reason}")
        if len(out) >= limit:
            break
    return out


def rank(jobs: list[Job]) -> list[Job]:
    """HR 越活跃越靠前，其次薪资下限高的靠前。"""

    def key(job: Job):
        hr = job.extra.get("hr_activity", "") if job.extra else ""
        hr_rank = 0 if "在线" in hr else 1 if "刚刚" in hr else 2 if "今日" in hr else 3
        return (hr_rank, -salary_floor(job), job.company)

    return sorted(jobs, key=key)


def summarize_by_direction(jobs: list[Job]) -> dict[str, int]:
    counts: dict[str, int] = {name: 0 for name in DIRECTIONS}
    for job in jobs:
        for hit in direction_hits(job):
            counts[hit] += 1
    return counts


def guess_direction(job: Job) -> str:
    hits = direction_hits(job)
    return hits[0] if hits else ""


_TITLE_NOISE = [
    (r"【[^】]*】", ""),
    (r"[（(]\s*[A-Za-z]{0,4}\d{3,}\s*[)）]", ""),
    (r"[（(]\s*(?:nb|hc|急招|高薪)\s*[)）]", ""),
    (r"[-—_]{2,}\s*.*$", ""),
    (
        r"[-—]\s*(?:base[^-\s]*|上市公司|包三餐|包食宿|包吃住|双休|五险一金|六险一金|"
        r"急招|高薪|可转正|接受无经验|有人带).*$",
        "",
    ),
]


def clean_title(title: str) -> str:
    """把岗位名里对 HR 无意义的噪声去掉，让它能自然嵌进招呼语。

    'AI 模型评测----应届生' → 'AI 模型评测'
    'AI产品运营（J12749）' → 'AI产品运营'
    '【2027届秋招】Agent开发工程师（平台）' → 'Agent开发工程师（平台）'
    """
    s = (title or "").strip()
    for pattern, repl in _TITLE_NOISE:
        s = re.sub(pattern, repl, s, flags=re.IGNORECASE)
    s = s.replace("\\", " / ")
    s = re.sub(r"\s{2,}", " ", s).strip(" -—|/")
    return s or (title or "").strip()
