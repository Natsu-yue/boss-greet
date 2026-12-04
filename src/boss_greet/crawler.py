"""岗位列表抓取。

只读公开的搜索结果页，解析页面上的结构化卡片，不调用内部接口、不伪造签名。
抓取节奏由 ``DelayPolicy`` 控制，默认每页之间等 1-2 秒，避免给对方服务器造成压力。
"""

from __future__ import annotations

import re
import time

from .browser import Session
from .cities import CITY_CODES, expand
from .models import Job

SEARCH_URL = "https://www.zhipin.com/web/geek/jobs?query={query}&city={city}"

# 单次抓取最多翻几页。页数越多风控概率越高，30-50 条通常 2-3 页就够。
MAX_PAGES = 5

# 页面结构改动时最可能需要同步修改的地方：一张卡片上要取的字段。
# 选择器按"新版优先、旧版兜底"排列——BOSS 改版时两套会同时存在一段时间。
EXTRACT_JS = """
const cards = Array.from(document.querySelectorAll(
  'li.job-card-box, .job-card-box, li.job-card-wrapper, .job-card-wrapper'));
function pick(root, sels) {
  for (const sel of sels) {
    const el = root.querySelector(sel);
    const text = el ? (el.innerText || '').trim() : '';
    if (text) return text;
  }
  return '';
}
return cards.map(c => {
  const a = c.querySelector('a.job-name')
         || c.querySelector('a.job-card-left')
         || c.querySelector('a');
  const tags = Array.from(c.querySelectorAll('.tag-list li')).map(t => (t.innerText || '').trim());
  return {
    link: a ? a.href : '',
    title: pick(c, ['a.job-name', '.job-name']),
    area: pick(c, ['.company-location', '.job-area']),
    salary: pick(c, ['.job-salary']),
    company: pick(c, ['.boss-name', '.company-name']),
    tags: tags.filter(Boolean).join(' '),
    raw: (c.innerText || '').trim(),
  };
}).filter(x => x.title && x.link);
"""


class RiskControlError(RuntimeError):
    """页面出现验证码 / 访问受限。"""


def _check_risk(url: str, body_text: str) -> None:
    """只看 URL 与页面上真正可见的文字。

    不要拿整页 HTML 做判断：BOSS 的页面里永远带着 captcha 相关的脚本和样式，
    按 HTML 匹配会 100% 误报。
    """
    lowered_url = (url or "").lower()
    if "security-check" in lowered_url or "/verify" in lowered_url:
        raise RiskControlError("触发了站点安全验证，请手动在浏览器里完成验证后再继续。")

    text = body_text or ""
    for marker in ("滑动验证", "请完成验证", "访问过于频繁", "请稍后再试", "网络环境存在风险"):
        if marker in text:
            raise RiskControlError(f"页面提示「{marker}」，请手动处理后再继续。")


def _parse_area(area: str) -> tuple[str, str]:
    """'上海·浦东新区' → ('上海', '浦东新区')"""
    if not area:
        return "", ""
    parts = re.split(r"[·・\s]+", area.strip(), maxsplit=1)
    city = parts[0]
    district = parts[1] if len(parts) > 1 else ""
    return city, district


def _split_experience_degree(tags: str) -> tuple[str, str]:
    """从标签串里挑出经验与学历。BOSS 卡片里通常形如 '3-5年 本科 Python'。"""
    experience = ""
    degree = ""
    degree_words = (
        "学历不限", "初中及以下", "中专/中技", "高中",
        "大专", "本科", "硕士", "博士", "MBA",
    )
    exp_pattern = re.compile(r"^(\d+[-~]\d+年|经验不限|\d+年以内|在校/应届|应届生?)$")
    for token in re.split(r"\s+", tags or ""):
        token = token.strip()
        if not token:
            continue
        if not degree and token in degree_words:
            degree = token
        elif not experience and exp_pattern.match(token):
            experience = token
    return experience, degree


JD_TEXT_JS = """
const el = document.querySelector('.job-sec-text, .job-detail-section .job-sec-text');
if (el && el.innerText.trim()) return el.innerText;
const sec = document.querySelector('.job-detail-section');
if (sec && sec.innerText.trim()) return sec.innerText;
const body = document.body.innerText || '';
const i = body.indexOf('职位描述');
return i >= 0 ? body.slice(i, i + 3000) : body.slice(0, 3000);
"""


def jd_text_from_tab(tab) -> str:
    """从当前已打开的详情页取 JD 正文（不再导航）。"""
    try:
        text = tab.run_js(JD_TEXT_JS) or ""
    except Exception:
        text = ""
    return str(text).strip()


def fetch_jd_text(session: Session, link: str, settle: float = 1.8) -> str:
    """打开岗位详情页，取 JD 正文。

    选择器按「最精确 → 最宽泛」兜底：``.job-sec-text`` 是正文容器，取不到就退到整块
    详情区，再取不到就从整页文字里截「职位描述」之后的一段。
    """
    tab = session.tab
    tab.get(link)
    time.sleep(settle)
    return jd_text_from_tab(tab)


def fetch_keyword(session: Session, keyword: str, city_name: str, count: int = 15) -> list[Job]:
    """抓一个关键词 × 一个城市，最多 ``count`` 条。

    ``city_name`` 既可以是中文城市名，也可以直接是 BOSS 的城市编码（纯数字）——
    后者是为城市表里没收录的地方留的逃生口。
    """
    city_code = CITY_CODES.get(city_name) or (city_name if city_name.isdigit() else None)
    if not city_code:
        raise ValueError(f"没有「{city_name}」的城市编码")

    url = SEARCH_URL.format(query=_quote(keyword), city=city_code)
    session.goto(url, settle=2.0)
    tab = session.tab

    _check_risk(tab.url, tab.run_js("return document.body.innerText") or "")

    jobs: list[Job] = []
    seen: set[str] = set()

    def collect(rows: list[dict]) -> int:
        """把本轮解析到的卡片并入 jobs，返回新增条数。"""
        added = 0
        for row in rows:
            link = (row.get("link") or "").split("?")[0]
            if not link or link in seen:
                continue
            seen.add(link)
            tags = row.get("tags") or ""
            experience, degree = _split_experience_degree(tags)
            city, district = _parse_area(row.get("area") or "")
            jobs.append(
                Job(
                    link=link,
                    title=(row.get("title") or "").strip(),
                    company=(row.get("company") or "").strip(),
                    salary=(row.get("salary") or "").strip(),
                    city=city or city_name,
                    area=district,
                    experience=experience,
                    degree=degree,
                    tags=tags,
                    source=f"{keyword}@{city_name}",
                )
            )
            added += 1
        return added

    page = 1
    while page <= MAX_PAGES:
        collect(tab.run_js(EXTRACT_JS) or [])
        if len(jobs) >= count:
            break

        # 同一页先滚动触发懒加载；滚完还没新东西，说明这一页到底了
        before = len(jobs)
        tab.scroll.to_bottom()
        time.sleep(1.2)
        collect(tab.run_js(EXTRACT_JS) or [])
        if len(jobs) >= count:
            break
        if len(jobs) > before:
            continue  # 懒加载还在出货，继续滚

        if not _go_next_page(tab):
            break
        page += 1
        time.sleep(1.5)

    return jobs[:count]


def _quote(text: str) -> str:
    from urllib.parse import quote

    return quote(text, safe="")


NEXT_PAGE_SELECTORS = (
    'xpath://a[contains(normalize-space(.), "下一页")]',
    'css:.options-pages a:last-of-type',
    'css:a[ka*="page-next"]',
)


def _first_card_link(tab) -> str:
    return tab.run_js(
        "const a=document.querySelector('a.job-name'); return a ? a.href : '';"
    ) or ""


def _go_next_page(tab) -> bool:
    """点下一页。判断"真的翻过去了"才返回 True，避免在最后一页死循环。"""
    before = _first_card_link(tab)
    for selector in NEXT_PAGE_SELECTORS:
        try:
            element = tab.ele(selector, timeout=1.0)
        except Exception:
            continue
        if not element:
            continue
        marker = f"{element.attr('class') or ''} {element.attr('ka') or ''}".lower()
        if "disabled" in marker:
            continue
        try:
            element.click()
        except Exception:
            continue
        time.sleep(1.6)
        if _first_card_link(tab) != before:
            return True
    return False


def crawl(
    session: Session,
    keywords: list[str],
    city_names: list[str],
    count: int = 15,
    on_progress=None,
) -> list[Job]:
    """多关键词 × 多城市，返回去重后的岗位。"""
    all_jobs: list[Job] = []
    seen: set[str] = set()
    for keyword in keywords:
        for city in city_names:
            if on_progress:
                on_progress(f"正在抓取：{keyword} - {city}")
            try:
                batch = fetch_keyword(session, keyword, city, count=count)
            except RiskControlError:
                raise
            except Exception as exc:
                if on_progress:
                    on_progress(f"  跳过 {keyword} - {city}：{exc}")
                continue
            added = 0
            for job in batch:
                if job.link in seen:
                    continue
                seen.add(job.link)
                all_jobs.append(job)
                added += 1
            if on_progress:
                on_progress(f"  拿到 {len(batch)} 条，新增 {added} 条")
            time.sleep(1.5)
    return all_jobs


def resolve_cities(raw: str) -> list[str]:
    names = expand(raw)
    if not names:
        raise ValueError(f"没收录城市「{raw}」，用 `boss-greet cities` 查看支持的城市")
    return names
