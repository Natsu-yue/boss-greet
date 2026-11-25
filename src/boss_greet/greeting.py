"""招呼语模板。

刻意保持"零编造"：模板里只有岗位名这类可核实的变量，不生成任何关于用户的经历、
技能、到岗时间的断言——写错了 HR 一追问就露馅，比不发更糟。
"""

from __future__ import annotations

from .filters import clean_title
from .models import Job

MAX_LEN = 300  # BOSS 招呼语输入框对超长文本不友好，300 字足够


def render(template: str, job: Job) -> str:
    text = template.format(title=clean_title(job.title), company=job.company)
    return shorten(text)


def shorten(text: str, limit: int = MAX_LEN) -> str:
    text = " ".join((text or "").split())
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def preview(text: str, width: int = 14) -> str:
    """HR 在消息列表里先看到的前十几个字。"""
    return "".join((text or "").split())[:width]


def validate(text: str) -> list[str]:
    """发之前的自检，返回问题列表。"""
    problems = []
    if not text.strip():
        problems.append("招呼语为空")
    if len(text) > MAX_LEN:
        problems.append(f"超过 {MAX_LEN} 字")
    if "{" in text or "}" in text:
        problems.append("模板占位符没被替换（是不是写错了 {title}）")
    return problems
