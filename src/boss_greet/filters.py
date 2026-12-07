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

# AI 信号词：标题/标签里出现任意一个，才算"和 AI 有关"。
# 是否**必须**命中由 ``FilterOptions.require_ai_signal`` 决定，默认不强制
# ——纯全栈/后端岗也保留，只是不占 AI 优先位。
AI_TERMS: tuple[str, ...] = (
    "AI", "人工智能", "大模型", "大语言模型", "LLM", "GPT", "AIGC", "智能体", "Agent",
    "RAG", "检索增强", "知识库", "Prompt", "提示词", "多模态", "生成式",
    "机器学习", "深度学习", "模型", "微调", "预训练", "推理", "向量", "语料",
    "智能问答", "智能客服", "数字人", "OpenAI", "ChatGPT", "Claude", "CV", "NLP", "OCR",
)

# 明确不要的方向：机器人/具身/硬件/设计，以及**制造业研发**。
# 最后这组是被真实误投逼出来的：「调味料研发员」命中方向词「研发」，
# 又因为不强制 AI 信号，一路通过，最后真发出去了。
EXCLUDED_DOMAIN_TERMS: tuple[str, ...] = (
    "机器人", "具身", "四足", "巡检", "硬件", "单片机", "嵌入式", "电路", "机械",
    "平面设计", "视觉设计", "美工", "插画",
    # 制造业 / 化验 / 工艺类
    "食品", "调味料", "化工", "化学", "制药", "医药", "生物", "材料", "纺织",
    "模具", "焊接", "铸造", "工艺", "研发员", "研究员",
    # 车间/产线类（"抛光工程师""整车测评"这类也能命中「工程师」「测评」）
    "抛光", "整车", "质检", "装配", "注塑", "电芯", "机加工", "数控",
    "冲压", "涂装", "总装", "化验", "供应商质量", "产线",
)

# 内容制作类岗位：默认排除，``allow_content_jobs=True`` 时保留
CONTENT_TERMS: tuple[str, ...] = (
    "制作", "短剧", "动画", "配音", "文案", "编剧", "漫剧", "编导", "主播", "剪辑", "摄影",
)

# 明显不是"正经实习/校招"的措辞
BAD_SOURCE_TERMS: tuple[str, ...] = (
    "众包", "实训", "学徒", "讲师", "教师", "课程顾问", "招生", "直播", "带货",
    "电商运营", "外包", "驻场",
)

# 标题/标签里直接写学历门槛的：你是本科，看到这些直接跳过。
# 列表卡片的 degree 字段也会挡（`degree_too_high`），这里是补标题里的漏网之鱼。
DEGREE_GATE_TERMS: tuple[str, ...] = (
    "研究生", "硕士", "博士", "硕博", "MBA", "博士后",
)


@dataclass
class FilterOptions:
    intern: bool = False
    for_fresh: bool = False
    min_salary: float = 0.0
    degree: str = "本科"
    require_direction: bool = True
    extra_bad_title: tuple[str, ...] = field(default_factory=tuple)
    # 三个开关默认都从宽：全栈/后端这类通用开发岗保留，内容岗和杂项来源排除
    require_ai_signal: bool = False
    allow_content_jobs: bool = False
    ai_terms: tuple[str, ...] = field(default_factory=lambda: AI_TERMS)
    exclude_terms: tuple[str, ...] = field(default_factory=lambda: EXCLUDED_DOMAIN_TERMS)
    content_terms: tuple[str, ...] = field(default_factory=lambda: CONTENT_TERMS)
    bad_source_terms: tuple[str, ...] = field(default_factory=lambda: BAD_SOURCE_TERMS)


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


def degree_too_high(card_degree: str, my_degree: str = "本科") -> bool:
    """卡片上的学历要求是否已经高于你。

    列表卡片就带学历标签，能提前挡掉「硕士起」的岗位，省一次详情页加载。
    """
    need = DEGREE_ORDER.get((card_degree or "").strip() or "学历不限", 0)
    have = DEGREE_ORDER.get((my_degree or "本科").strip(), 3)
    return need > have


def is_daily_rate(job: Job) -> bool:
    return any(unit in (job.salary or "") for unit in DAILY_UNITS)


def is_anonymous(job: Job) -> bool:
    """「某大型互联网公司」这类匿名雇主基本都是猎头，聊下去拿不到公司名。"""
    return "某" in (job.company or "")


def direction_hits(job: Job) -> list[str]:
    text = job.searchable()
    return [name for name, words in DIRECTIONS.items() if any(w in text for w in words)]


def has_ai_signal(job: Job, terms: tuple[str, ...] | None = None) -> bool:
    """标题/标签里有没有 AI 相关词。"""
    text = job.searchable().lower()
    return any(word.lower() in text for word in (terms or AI_TERMS))


def excluded_domain(job: Job, terms: tuple[str, ...] | None = None) -> str:
    """命中排除词时返回那个词，否则空串。"""
    text = job.searchable()
    for word in (terms or EXCLUDED_DOMAIN_TERMS):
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

    # 卡片学历字段没写、但标题/标签里写着「研究生」「硕士」的，也要挡
    degree_word = excluded_domain(job, DEGREE_GATE_TERMS)
    if degree_word:
        return f"学历门槛（含「{degree_word}」）"

    if salary_floor(job) < opts.min_salary:
        return f"薪资低于 {opts.min_salary:.0f}K"

    if opts.require_direction:
        domain = excluded_domain(job, opts.exclude_terms)
        if domain:
            return f"明确排除的方向（含「{domain}」）"
        if not opts.allow_content_jobs:
            content = excluded_domain(job, opts.content_terms)
            if content:
                return f"内容制作类岗位（含「{content}」）"
        bad = excluded_domain(job, opts.bad_source_terms)
        if bad:
            return f"不像正经实习/校招（含「{bad}」）"
        if not direction_hits(job):
            return "方向不匹配"
        if opts.require_ai_signal and not has_ai_signal(job, opts.ai_terms):
            return "没有 AI 相关信号（纯通用开发岗）"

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


def rank(jobs: list[Job], priority_cities: tuple[str, ...] = ()) -> list[Job]:
    """优先城市 > HR 活跃度 > 薪资下限。

    ``priority_cities`` 用来把"离家近"的城市顶到最前——比如泰州。
    """

    def key(job: Job):
        hr = job.extra.get("hr_activity", "") if job.extra else ""
        hr_rank = 0 if "在线" in hr else 1 if "刚刚" in hr else 2 if "今日" in hr else 3
        city_rank = 0 if (job.city or "") in priority_cities else 1
        return (city_rank, hr_rank, -salary_floor(job), job.company)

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
