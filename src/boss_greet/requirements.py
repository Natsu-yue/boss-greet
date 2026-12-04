"""从 JD 正文里抽硬性门槛：学历、专业、经验、证书。

为什么需要：列表页卡片只有「经验/学历」两个标签，而真正的门槛常常写在 JD 正文里——
"仅限 985/211"、"计算机相关专业"、"3 年以上"、"需持 CPA"。只看卡片会误判。

设计原则：
- **只做可解释的抽取**，不上模型。抽不到就明确返回"未提及"，而不是猜一个。
- **区分硬门槛与软偏好**：`优先/加分/熟悉` 不算门槛；`仅限/必须/要求` 才算。
- 判断结果分三档：ok / warn / mismatch，默认只标记不拦截。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

DEGREE_LEVELS = {
    "不限": 0,
    "学历不限": 0,
    "大专": 2,
    "本科": 3,
    "硕士": 4,
    "研究生": 4,
    "博士": 5,
}

# 「本科及以上」「统招本科」这类表达里的学历词
DEGREE_PATTERN = re.compile(
    r"(学历不限|不限学历|大专及以上|大专以上|统招(?:本科|硕士|研究生|博士)|"
    r"全日制本科|本科及以上|本科以上|"
    r"硕士及以上|硕士以上|研究生及以上|博士|"
    r"硕士优先|研究生优先|博士优先|硕士研究生|博士研究生)"
)

# 硬性语气词：出现在学历词附近时，视为硬门槛。
# 注意别放裸的「限」——「专业不限」里也有「限」，会把软性要求误判成硬门槛。
HARD_WORDS = ("仅限", "只限", "只招", "必须", "要求", "须")

# 软性语气词：只写「优先」的，不该判死
SOFT_WORDS = ("优先", "加分", "者优")

MAJOR_UNRESTRICTED = ("专业不限", "不限专业", "专业不作限制")
MAJOR_RELATED = (
    "计算机", "软件工程", "人工智能", "电子信息", "通信", "自动化", "数学", "统计",
    "数据科学", "信息安全", "网络工程", "智能科学",
)
MAJOR_SCIENCE = ("理工科", "工科", "理科", "理工类")
MAJOR_SPECIFIC = (
    "会计", "财务", "审计", "医学", "临床", "药学", "法学", "法律", "市场营销",
    "人力资源", "汉语言", "新闻传播", "金融学", "经济学",
)

EXP_PATTERN = re.compile(r"(\d+)\s*[-~到至]\s*(\d+)\s*年|(\d+)\s*年以上|(\d+)\s*年经验")
FRESH_WORDS = ("应届", "在校", "实习", "无经验", "经验不限")

CERT_PATTERN = re.compile(r"(CPA|CFA|ACCA|司法考试|法律职业资格|教师资格证?|执业医师|PMP|软考)")

# 院校门槛：「仅限 985/211」「双一流优先」
SCHOOL_PATTERN = re.compile(r"(985|211|双一流|重点大学|重点院校)")
SCHOOL_SOFT_WORDS = ("优先", "加分", "者优")

# JD 少于这个字数视为没取到（正常 JD 都在几百字以上）
MIN_JD_CHARS = 40


@dataclass
class CandidateProfile:
    """求职者画像。默认按"人工智能本科、应届、宽口径"来判。"""

    degree: str = "本科"
    major_keywords: tuple[str, ...] = ("人工智能", "计算机", "软件", "电子信息", "自动化", "数据")
    years: float = 0.0
    accept_science: bool = True       # 接受「理工科」这种宽泛要求
    accept_related: bool = True       # 接受「计算机相关专业」
    school_tier: str = ""             # 985 / 211 / 双一流；空 = 双非


@dataclass
class RequirementReport:
    degree: str = "未提及"
    degree_hard: bool = False
    degree_soft: bool = False         # True = 只是「优先」，不是硬门槛
    major_kind: str = "未提及"        # 未提及 / 不限 / 计算机相关 / 理工科 / 特定专业
    majors: list[str] = field(default_factory=list)
    min_years: float = 0.0
    fresh_friendly: bool = False
    certificates: list[str] = field(default_factory=list)
    school_tier: str = ""             # 要求 985 / 211 / 双一流
    school_soft: bool = False         # True = 只是「优先」，不是硬门槛

    def summary(self) -> str:
        parts = []
        if self.degree != "未提及":
            tag = "（硬性）" if self.degree_hard else ("（优先）" if self.degree_soft else "")
            parts.append(f"学历{self.degree}{tag}")
        if self.major_kind != "未提及":
            extra = f"：{'、'.join(self.majors[:3])}" if self.majors else ""
            parts.append(f"专业{self.major_kind}{extra}")
        if self.min_years > 0:
            parts.append(f"经验{self.min_years:g}年以上")
        if self.fresh_friendly:
            parts.append("接受应届")
        if self.school_tier:
            kind = "优先" if self.school_soft else "硬性"
            parts.append(f"院校{self.school_tier}（{kind}）")
        if self.certificates:
            parts.append("证书：" + "、".join(self.certificates))
        return "；".join(parts) or "JD 未提取到明确门槛"


def _school_ok(required: str, have: str) -> bool:
    """院校门槛是否满足。空字符串表示「没有名校背景」。"""
    have = (have or "").strip()
    required = (required or "").strip()
    if not required:
        return True
    if required in ("985", "985/211"):
        return have in ("985", "211")
    if required == "211":
        return have in ("211", "985")
    if required == "双一流":
        return have in ("双一流", "985", "211")
    return True


def _degree_level(name: str) -> int:
    for key, level in DEGREE_LEVELS.items():
        if key in name:
            return level
    return 0


def parse_requirements(jd_text: str) -> RequirementReport:
    text = (jd_text or "").replace("\u3000", " ")
    report = RequirementReport()
    if not text.strip():
        return report

    # ---- 学历 ----
    match = DEGREE_PATTERN.search(text)
    if match:
        raw = match.group(1)
        if "不限" in raw:
            report.degree = "不限"
        else:
            for key in ("博士", "研究生", "硕士", "本科", "大专"):
                if key in raw:
                    report.degree = key
                    break
        window = text[max(0, match.start() - 6): match.end() + 6]
        report.degree_hard = any(word in window for word in HARD_WORDS)
        # 「硕士优先」「研究生优先」只是加分项，不该当硬门槛判死
        report.degree_soft = (not report.degree_hard) and any(
            word in window for word in SOFT_WORDS)

    # ---- 专业 ----
    if any(word in text for word in MAJOR_UNRESTRICTED):
        report.major_kind = "不限"
    else:
        related = [word for word in MAJOR_RELATED if word in text]
        specific = [word for word in MAJOR_SPECIFIC if word in text]
        if specific and not related:
            report.major_kind = "特定专业"
            report.majors = specific
        elif related:
            report.major_kind = "计算机相关"
            report.majors = related
        elif any(word in text for word in MAJOR_SCIENCE):
            report.major_kind = "理工科"
            report.majors = [w for w in MAJOR_SCIENCE if w in text]

    # ---- 经验 ----
    years = 0.0
    for m in EXP_PATTERN.finditer(text):
        if m.group(3):
            years = max(years, float(m.group(3)))
        elif m.group(4):
            years = max(years, float(m.group(4)))
        elif m.group(1):
            years = max(years, float(m.group(1)))
    report.min_years = years
    report.fresh_friendly = any(word in text for word in FRESH_WORDS)

    # ---- 院校 ----
    school = SCHOOL_PATTERN.search(text)
    if school:
        window = text[max(0, school.start() - 10): school.end() + 10]
        report.school_soft = any(word in window for word in SCHOOL_SOFT_WORDS)
        tier = school.group(1)
        report.school_tier = "985/211" if tier in ("985", "211", "重点大学", "重点院校") else tier

    # ---- 证书 ----
    report.certificates = sorted({m.group(1) for m in CERT_PATTERN.finditer(text)})

    return report


def analyze(
    jd_text: str,
    profile: CandidateProfile,
    min_chars: int = MIN_JD_CHARS,
) -> tuple[str, list[str], str]:
    """一把梭：判断 + 原因 + 摘要。

    JD 没取到（空或过短）时返回 ``unknown`` 而不是 ``ok``。这一点很关键：
    "没读到门槛"和"没有门槛"是两件事，混在一起会让人误以为扫过了。
    """
    text = (jd_text or "").strip()
    if len(text) < min_chars:
        return "unknown", [f"JD 正文未取到（仅 {len(text)} 字）"], "JD 不可读"

    report = parse_requirements(text)
    verdict, reasons = evaluate(report, profile)
    return verdict, reasons, report.summary()


def evaluate(report: RequirementReport, profile: CandidateProfile) -> tuple[str, list[str]]:
    """返回 (verdict, reasons)。verdict: ok / warn / mismatch。

    只有**学历不够**和**专业明确不符**算 mismatch；经验年限、未写明的偏好算 warn。
    这个取舍是有意的：JD 里的"X 年经验"经常可谈，学历和专业则多是硬卡。
    """
    reasons: list[str] = []
    verdict = "ok"

    if report.degree not in ("未提及", "不限"):
        need = _degree_level(report.degree)
        have = _degree_level(profile.degree)
        if need > have:
            if report.degree_soft and not report.degree_hard:
                verdict = "warn" if verdict == "ok" else verdict
                reasons.append(f"{report.degree}优先（你是{profile.degree}）")
            else:
                verdict = "mismatch"
                reasons.append(f"要求{report.degree}，你是{profile.degree}")

    if report.major_kind == "特定专业":
        hit = [m for m in report.majors if any(k in m for k in profile.major_keywords)]
        if not hit:
            verdict = "mismatch"
            reasons.append(f"限定专业（{'、'.join(report.majors[:3])}），与你的专业不符")
    elif report.major_kind == "计算机相关":
        if not profile.accept_related:
            verdict = "mismatch"
            reasons.append("要求计算机相关专业（你设为严格匹配）")
    elif report.major_kind == "理工科" and not profile.accept_science:
        verdict = "mismatch"
        reasons.append("要求理工科背景（你设为严格匹配）")

    if report.min_years > profile.years:
        if verdict == "ok":
            verdict = "warn"
        reasons.append(f"要求 {report.min_years:g} 年经验，你是应届")

    if report.school_tier and not _school_ok(report.school_tier, profile.school_tier):
        if report.school_soft:
            verdict = "warn" if verdict == "ok" else verdict
            reasons.append(f"{report.school_tier}院校优先（你是{profile.school_tier or '双非'}）")
        else:
            verdict = "mismatch"
            reasons.append(f"要求{report.school_tier}院校（你是{profile.school_tier or '双非'}）")

    if report.certificates:
        verdict = "warn" if verdict == "ok" else verdict
        reasons.append("要求证书：" + "、".join(report.certificates))

    return verdict, reasons
