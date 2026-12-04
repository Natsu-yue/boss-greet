"""配置与路径。

所有状态都落在 ``data_dir`` 下，默认 ``~/.boss-greet``（可用 ``BOSS_GREET_HOME`` 覆盖）：

    ~/.boss-greet/
      config.toml          # 可选，用户配置
      chrome-profile/      # 持久化登录态的 Chrome 用户目录
      jobs/                # 每次爬取的 CSV
      shortlist.json       # 最近一次 list 的候选清单
      state.json           # 已打招呼的 link、当日计数
      logs/apply-*.jsonl   # 每次发送的一行一条记录
"""

from __future__ import annotations

import os
import random
import sys
from dataclasses import dataclass, field
from pathlib import Path

APP_NAME = "boss-greet"

DEFAULT_TEMPLATE = (
    "您好，看到贵司在招「{title}」，我的方向和这个岗位比较契合，"
    "想向您了解一下团队目前最看重的能力。方便聊聊吗？"
)


def default_data_dir() -> Path:
    env = os.environ.get("BOSS_GREET_HOME")
    if env:
        return Path(env).expanduser().resolve()
    return (Path.home() / ".boss-greet").resolve()


@dataclass
class DelayPolicy:
    """人类化节奏：每步之间 base + uniform(0, jitter)。"""

    base: float = 3.0
    jitter: float = 5.0
    page_load: float = 2.0

    def between_jobs(self) -> float:
        return self.base + random.uniform(0, self.jitter)

    def after_load(self) -> float:
        return self.page_load + random.uniform(0, 0.6)


@dataclass
class Config:
    data_dir: Path = field(default_factory=default_data_dir)
    template: str = DEFAULT_TEMPLATE
    browser_port: int = 9222
    daily_cap: int = 20
    max_per_batch: int = 10
    max_attempts: int = 2
    # 过滤口径（词表见 filters.py，这里只放开关和追加词）
    require_ai_signal: bool = False
    allow_content_jobs: bool = False
    extra_ai_terms: tuple[str, ...] = ()
    extra_exclude_terms: tuple[str, ...] = ()
    priority_cities: tuple[str, ...] = ("泰州",)
    headless: bool = False
    delay: DelayPolicy = field(default_factory=DelayPolicy)
    # 过滤默认值
    degree: str = "本科"
    intern_mode: bool = False

    # ---- 目录 ----
    @property
    def jobs_dir(self) -> Path:
        return self.data_dir / "jobs"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    @property
    def profile_dir(self) -> Path:
        override = os.environ.get("BOSS_GREET_PROFILE")
        if override:
            return Path(override).expanduser().resolve()
        return self.data_dir / "chrome-profile"

    @property
    def shortlist_path(self) -> Path:
        return self.data_dir / "shortlist.json"

    @property
    def state_path(self) -> Path:
        return self.data_dir / "state.json"

    @property
    def config_path(self) -> Path:
        return self.data_dir / "config.toml"

    def ensure_dirs(self) -> None:
        for p in (self.data_dir, self.jobs_dir, self.logs_dir, self.profile_dir):
            p.mkdir(parents=True, exist_ok=True)

    # ---- 载入 ----
    @classmethod
    def load(cls, data_dir: Path | None = None) -> Config:
        # 允许传字符串（脚本里很常见），否则 self.data_dir / "config.toml" 会炸
        cfg = cls(data_dir=Path(data_dir) if data_dir else default_data_dir())
        cfg._merge_file()
        return cfg

    def _merge_file(self) -> None:
        path = self.config_path
        if not path.is_file():
            return
        try:
            import tomllib as _toml
        except ModuleNotFoundError:
            # Python 3.10 没有 tomllib；有 tomli 就用它，否则如实告知配置被忽略。
            # 静默回落到默认值是最难排查的失败方式，尤其用户明明写了配置。
            try:
                import tomli as _toml  # type: ignore[no-redef]
            except ModuleNotFoundError:
                print(
                    f"[warn] 读 {path} 需要 tomli（Python 3.10），本次用默认配置。"
                    " 修复：pip install tomli",
                    file=sys.stderr,
                )
                return
        try:
            # utf-8-sig：Windows 记事本保存的配置常带 BOM，tomllib 会直接报错
            raw = _toml.loads(path.read_text(encoding="utf-8-sig"))
        except Exception as exc:
            print(f"[warn] 读不了 {path}：{exc}，用默认配置", file=sys.stderr)
            return

        if tpl := raw.get("template"):
            self.template = tpl
        for key in ("browser_port", "daily_cap", "max_per_batch", "max_attempts", "headless"):
            if key in raw:
                setattr(self, key, raw[key])
        if deg := raw.get("degree"):
            self.degree = deg
        if "intern_mode" in raw:
            self.intern_mode = bool(raw["intern_mode"])
        if isinstance(pc := raw.get("priority_cities"), list):
            self.priority_cities = tuple(str(x) for x in pc)

        if isinstance(flt := raw.get("filter"), dict):
            self.require_ai_signal = bool(flt.get("require_ai_signal", self.require_ai_signal))
            self.allow_content_jobs = bool(flt.get("allow_content_jobs", self.allow_content_jobs))
            self.extra_ai_terms = tuple(flt.get("extra_ai_terms", self.extra_ai_terms))
            self.extra_exclude_terms = tuple(
                flt.get("extra_exclude_terms", self.extra_exclude_terms))

        if isinstance(delay := raw.get("delay"), dict):
            self.delay = DelayPolicy(
                base=float(delay.get("base", self.delay.base)),
                jitter=float(delay.get("jitter", self.delay.jitter)),
                page_load=float(delay.get("page_load", self.delay.page_load)),
            )

    def write_sample_config(self, force: bool = False) -> Path:
        path = self.config_path
        if path.exists() and not force:
            return path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(SAMPLE_CONFIG, encoding="utf-8")
        return path


SAMPLE_CONFIG = """# boss-greet 配置（全部可选，删除本文件即回到默认值）

# 招呼语模板，{title} 会被替换成岗位名
template = "您好，看到贵司在招「{title}」，想了解一下团队目前最看重的能力。方便聊聊吗？"

browser_port = 9222
headless = false

# 单日最多发多少条（防御风控的第一道闸）
daily_cap = 20
# 单次 send 最多发多少条
max_per_batch = 10

# 同一个岗位最多试几次：失败两次就不再碰，避免对同一个 HR 反复触发
max_attempts = 2

# 你本人的学历，用于过滤「要求硕士」的岗位：大专 / 本科 / 硕士 / 博士
degree = "本科"

# 找实习时设为 true，会保留「实习/助理/标注」和日薪岗位
intern_mode = false

# 优先城市：这些城市的岗位排在最前（离家近优先）
priority_cities = ["泰州"]

[filter]
# true = 只保留标题/标签里有 AI 相关词的岗位（纯全栈、纯后端会被剔除）
require_ai_signal = false
# true = 保留「AIGC制作 / 剪辑 / 文案」这类内容岗
allow_content_jobs = false
# 追加自己的 AI 信号词（会并到内置词表里）
extra_ai_terms = []
# 追加自己想排除的方向
extra_exclude_terms = []

[delay]
# 两个岗位之间的等待 = base + random(0, jitter) 秒
base = 3.0
jitter = 5.0
page_load = 2.0
"""
