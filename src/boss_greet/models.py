"""岗位数据模型：一处定义，过滤/存储/发送都用它。"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

CSV_FIELDS = [
    "link", "title", "company", "salary", "city", "area",
    "experience", "degree", "tags", "source", "welfare",
]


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
        return cls(
            link=str(row.get("link", "") or "").strip(),
            title=str(row.get("title", "") or "").strip(),
            company=str(row.get("company", "") or "").strip(),
            salary=str(row.get("salary", "") or "").strip(),
            city=str(row.get("city", "") or "").strip(),
            area=str(row.get("area", "") or "").strip(),
            experience=str(row.get("experience", "") or "").strip(),
            degree=str(row.get("degree", "") or "").strip(),
            tags=str(row.get("tags", "") or "").strip(),
            welfare=str(row.get("welfare", "") or "").strip(),
            source=str(row.get("source", "") or "").strip(),
        )

    def searchable(self) -> str:
        return f"{self.title} {self.tags} {self.welfare}"

    def display(self) -> str:
        return f"{self.company} | {self.title} | {self.salary} | {self.city}"
