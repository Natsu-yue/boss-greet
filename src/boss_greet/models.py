"""岗位数据模型：一处定义，过滤/存储/发送都用它。"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

CSV_FIELDS = [
    "link", "title", "company", "salary", "city", "area",
    "experience", "degree", "tags", "source", "welfare",
]

# 兼容外部 CSV 的中文表头（BOSS 抓取工具普遍用中文列名）。
# 只认英文键会让"喂进来的数据静默变成空值"，比直接报错更难查。
FIELD_ALIASES: dict[str, tuple[str, ...]] = {
    "link": ("link", "链接", "url"),
    "title": ("title", "职位", "岗位"),
    "company": ("company", "公司", "公司名称"),
    "salary": ("salary", "薪资"),
    "city": ("city", "城市"),
    "area": ("area", "区域"),
    "experience": ("experience", "经验", "工作经验"),
    "degree": ("degree", "学历"),
    "tags": ("tags", "技能标签"),
    "welfare": ("welfare", "福利标签", "福利"),
    "source": ("source",),
}


def _pick(row: dict, field: str) -> str:
    for key in FIELD_ALIASES.get(field, (field,)):
        value = row.get(key)
        if value not in (None, ""):
            return str(value).strip()
    return ""


@dataclass
class Job:
    link: str
    title: str
    company: str = ""
    salary: str = ""
    city: str = ""
    area: str = ""
    experience: str = ""
    degree: str = ""
    tags: str = ""
    welfare: str = ""
    source: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    def to_row(self) -> dict[str, str]:
        data = asdict(self)
        data.pop("extra", None)
        return {k: str(data.get(k, "") or "") for k in CSV_FIELDS}

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> Job:
        kwargs = {field: _pick(row, field) for field in CSV_FIELDS}
        return cls(**kwargs)

    def searchable(self) -> str:
        return f"{self.title} {self.tags} {self.welfare}"

    def display(self) -> str:
        return f"{self.company} | {self.title} | {self.salary} | {self.city}"
