"""给单个岗位点「立即沟通」并发送招呼语。

每一步都带校验：找不到按钮、输入框没落地、消息没出现在聊天记录里，都会如实报告
`partial` / `error`，绝不假装成功。发送是不可撤销的动作，宁可失败也不要错发。
"""

from __future__ import annotations

import contextlib
import json
import re
import time
from collections.abc import Iterable
from dataclasses import dataclass, field

from . import greeting as greet
from .browser import Session
from .config import Config
from .crawler import RiskControlError, _check_risk
from .models import Job
from .storage import State, append_log, company_key, partition_by_company

CHAT_INPUT_SELECTORS = ("css:#chat-input", "css:.chat-input", "css:textarea.input-area")

# 「立即沟通」和「继续沟通」共用同一个 class，文本不同
START_CHAT_SELECTORS = ("css:a.btn-startchat", "css:.btn-startchat")

START_CHAT_TEXTS = ("立即沟通", "继续沟通", "投递简历")

# 岗位下线的几种说法。BOSS 不同入口文案不一致，都收进来。
CLOSED_MARKERS = (
    "职位已关闭",
    "该职位已关闭",
    "职位已下线",
    "该职位已下线",
    "职位不存在",
    "已停止招聘",
    "该职位已停止招聘",
)

PAGE_STATE_OPEN = "open"
PAGE_STATE_CLOSED = "closed"
PAGE_STATE_NO_BUTTON = "no_button"


def classify_job_page(button_count: int, page_text: str) -> str:
    """判断岗位页当前能不能沟通。

    不能只用文案：BOSS 详情页下方常带「相似职位」推荐卡片，里面可能有已关闭的岗位，
    整页文本匹配会把正常岗位误判成关闭。所以先看有没有沟通按钮——有按钮就是能沟通；
    没按钮才去看文案，区分「已关闭」与「页面异常/未加载」。
    """
    if button_count > 0:
        return PAGE_STATE_OPEN
    text = page_text or ""
    if any(marker in text for marker in CLOSED_MARKERS):
        return PAGE_STATE_CLOSED
    return PAGE_STATE_NO_BUTTON


def job_page_state(tab) -> str:
    try:
        count = int(tab.run_js("return document.querySelectorAll('a.btn-startchat').length") or 0)
    except Exception:
        count = 0
    try:
        text = tab.run_js("return document.body.innerText") or ""
    except Exception:
        text = ""
    return classify_job_page(count, text)

SEND_BUTTON_SELECTORS = ("css:.btn-send", "css:.send-message", "css:.chat-op .btn-send")

CLOSE_SELECTORS = (
    "css:.dialog-container .close",
    "css:.dialog-close",
    "css:.icon-close",
    "css:.boss-popup__close",
)


@dataclass
class SendResult:
    link: str
    company: str
    title: str
    status: str = "unknown"  # applied / rehearsed / partial / error / skipped
    greeting: str = ""
    error: str = ""
    at: str = field(default_factory=lambda: time.strftime("%Y-%m-%d %H:%M:%S"))

    def record(self) -> dict:
        return {
            "at": self.at,
            "link": self.link,
            "company": self.company,
            "title": self.title,
            "status": self.status,
            "error": self.error,
            "greeting": self.greeting,
        }


def _first(tab, selectors: Iterable[str], timeout: float = 1.5):
    for selector in selectors:
        try:
            element = tab.ele(selector, timeout=timeout)
        except Exception:
            continue
        if element:
            return element
    return None


def _click_text(tab, text: str, timeout: float = 2.0) -> bool:
    xpaths = (
        f'xpath://a[contains(normalize-space(.), "{text}")]',
        f'xpath://button[contains(normalize-space(.), "{text}")]',
        f'xpath://*[contains(@class, "btn") and contains(normalize-space(.), "{text}")]',
    )
    element = _first(tab, xpaths, timeout=timeout)
    if not element:
        return False
    try:
        element.click()
        return True
    except Exception:
        return False


def _click_start_chat(tab) -> bool:
    """优先按 class 找，退回按文本找。

    BOSS 详情页同时有吸底栏和正文里两个 `a.btn-startchat`，点哪个都行；
    改版后如果 class 变了，文本兜底通常还能命中。
    """
    element = _first(tab, START_CHAT_SELECTORS, timeout=2.0)
    if element:
        try:
            element.click()
            return True
        except Exception:
            pass
    return any(_click_text(tab, label) for label in START_CHAT_TEXTS)
    return False


def _close_popups(tab) -> bool:
    closed = False
    for selector in CLOSE_SELECTORS:
        try:
            element = tab.ele(selector, timeout=0.5)
        except Exception:
            continue
        if element:
            try:
                element.click()
                closed = True
                time.sleep(0.4)
            except Exception:
                pass
    return closed


def _press_enter(tab) -> None:
    """在聊天框按回车。BOSS 的聊天框回车即发送，按钮点击不一定生效。"""
    try:
        tab.run_cdp(
            "Input.dispatchKeyEvent", type="keyDown", windowsVirtualKeyCode=13,
            nativeVirtualKeyCode=13, key="Enter", code="Enter", text="\r",
        )
        tab.run_cdp(
            "Input.dispatchKeyEvent", type="keyUp", windowsVirtualKeyCode=13,
            nativeVirtualKeyCode=13, key="Enter", code="Enter",
        )
    except Exception:
        pass


def looks_delivered(input_text: str, page_text: str, greeting: str) -> bool:
    """判断是否真的发出去了。

    关键陷阱：聊天框是 contenteditable 的 div，**它里面的文字也算进 body.innerText**。
    只判断"页面上有这句话"会把"还躺在输入框里的草稿"误判成发送成功。所以先确认
    输入框已经空了，再去页面上找这句话。
    """
    if greet.preview(input_text or ""):
        return False
    return marker_in(page_text, greeting)


def _body_text(tab) -> str:
    try:
        return tab.run_js("return document.body.innerText") or ""
    except Exception:
        return ""


def is_logged_in(tab) -> bool:
    """登录态的粗略判断：能进消息页且没被弹回登录页。"""
    host = "https://www.zhipin.com/web/user/"
    if (tab.url or "").startswith(host):
        return False
    text = _body_text(tab)
    return "登录/注册" not in text and "扫码登录" not in text


def ensure_login(session: Session, timeout: float = 300.0, poll: float = 3.0) -> bool:
    tab = session.tab
    tab.get("https://www.zhipin.com/web/geek/jobs")
    time.sleep(1.5)
    if is_logged_in(tab):
        return True

    print("需要登录：已经打开 BOSS 直聘登录页，请扫码（窗口不要关）。")
    tab.get("https://www.zhipin.com/web/user/")
    deadline = time.time() + timeout
    while time.time() < deadline:
        time.sleep(poll)
        try:
            tab.get("https://www.zhipin.com/web/geek/jobs")
            time.sleep(1.0)
            if is_logged_in(tab):
                print("登录成功，登录态已保存在 Chrome 用户目录里。")
                return True
        except Exception:
            continue
        print("  还没检测到登录，继续等待…")
    return False


def _input_value(box) -> str:
    """读输入框里现有的文字。

    BOSS 的聊天框是 ``contenteditable`` 的 div（不是 textarea），所以没有 ``value``；
    必须退到可见文本才能读到刚打进去的内容。两种形态都照顾到。
    """
    for getter in (
        lambda: box.property("value"),
        lambda: box.attr("value"),
        lambda: box.text,
    ):
        try:
            value = getter()
        except Exception:
            continue
        if value:
            return str(value)
    return ""


CONFIRM_WORDS = ("确定", "确认", "我知道了", "知道了", "同意", "继续")

DIALOG_CONFIRM_JS = """
const words = __WORDS__;
const btns = Array.from(document.querySelectorAll('a, button'));
for (const b of btns) {
  const t = (b.innerText || '').trim();
  if (!words.includes(t)) continue;
  if (/disabled/.test(String(b.className))) continue;
  const r = b.getBoundingClientRect();
  if (r.width === 0 || r.height === 0) continue;   // 只点可见的
  b.click();
  return t;
}
return '';
"""


def _confirm_dialogs(tab) -> str:
    """点掉「确定/确认」这类确认框。

    首次给某个岗位打招呼时，BOSS 会先弹一个隐私保护提示，确认后才跳转聊天页。
    不处理这个弹窗，就会一直等不到输入框。
    """
    js = DIALOG_CONFIRM_JS.replace("__WORDS__", json.dumps(list(CONFIRM_WORDS), ensure_ascii=False))
    try:
        clicked = tab.run_js(js)
    except Exception:
        return ""
    if clicked:
        time.sleep(0.6)
    return str(clicked or "")


def _safe_input_value(box) -> str:
    """读输入框内容；元素可能因为页面重渲染而失效，读不到就当作空。"""
    try:
        return _input_value(box)
    except Exception:
        return ""


def _wait_for_chat_input(tab, timeout: float = 12.0):
    """等聊天输入框出现。

    点「立即沟通/继续沟通」后 BOSS 会把**同一个标签页**导航到 ``/web/geek/chat``，
    聊天框在新页面上渲染。这里轮询而不是一次性查找，否则会在旧文档上查空。
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        for selector in CHAT_INPUT_SELECTORS:
            try:
                element = tab.ele(selector, timeout=0.6)
            except Exception:
                continue
            if element:
                return element
        time.sleep(0.5)
    return None


def marker_in(haystack: str, text: str) -> bool:
    """页面上（或输入框里）是否已经出现这段招呼语。"""
    probe = greet.preview(text)
    return bool(probe) and probe in re.sub(r"\s+", "", haystack or "")


def send_one(
    session: Session,
    job: Job,
    text: str,
    dry_run: bool = False,
    rehearse: bool = False,
) -> SendResult:
    tab = session.tab
    result = SendResult(link=job.link, company=job.company, title=job.title, greeting=text)

    problems = greet.validate(text)
    if problems:
        result.status = "error"
        result.error = "；".join(problems)
        return result

    try:
        tab.get(job.link)
        time.sleep(2.0)
        _check_risk(tab.url, _body_text(tab))
        _close_popups(tab)

        # 点之前先判断岗位还开不开：已关闭的岗位没有沟通按钮，硬点只会白等十几秒
        page_state = job_page_state(tab)
        if page_state == PAGE_STATE_CLOSED:
            result.status = "closed"
            result.error = "职位已关闭，跳过"
            return result
        if page_state == PAGE_STATE_NO_BUTTON:
            result.status = "unavailable"
            result.error = "页面上没有沟通按钮（可能未登录、被限制或页面未加载完）"
            return result

        clicked = _click_start_chat(tab)
        if not clicked:
            result.status = "error"
            result.error = "没找到「立即沟通」按钮（可能已沟通过或被隐藏）"
            return result

        # 首次打招呼 BOSS 会弹隐私保护确认框，必须点掉才跳转聊天页
        box = _wait_for_chat_input(tab, timeout=5.0)
        if not box:
            confirmed = _confirm_dialogs(tab)
            if confirmed:
                print(f"    已确认弹窗「{confirmed}」")
            box = _wait_for_chat_input(tab, timeout=8.0)
        if not box:
            # 点完之后按钮通常会变成「继续沟通」，再点一次即可进聊天页
            _close_popups(tab)
            if _click_start_chat(tab):
                box = _wait_for_chat_input(tab, timeout=8.0)
        if not box:
            result.status = "error"
            result.error = "聊天输入框没出现（页面可能改版、弹窗未关或未跳到聊天页）"
            return result

        # 先点一下把焦点给输入框，否则后面的回车发不出去
        with contextlib.suppress(Exception):
            box.click()
        time.sleep(0.3)
        with contextlib.suppress(Exception):
            box.clear()
        box.input(text)
        time.sleep(0.4)

        if dry_run:
            result.status = "skipped"
            result.error = "dry-run"
            return result

        if rehearse:
            # 演练：确认文字真的落进了输入框，然后清掉，一个字都不发出去。
            landed = _input_value(box)
            with contextlib.suppress(Exception):
                box.clear()
            if marker_in(landed, text):
                result.status = "rehearsed"
                return result
            result.status = "error"
            result.error = "演练：招呼语没有落进输入框（选择器可能过期）"
            return result

        # 回车是聊天框的真实提交方式；按钮点击在部分账号上点不动（元素 disabled）
        _press_enter(tab)
        time.sleep(1.5)
        if looks_delivered(_safe_input_value(box), _body_text(tab), text):
            result.status = "applied"
            return result

        # 退路：回车无效时再试发送按钮
        send_button = _first(tab, SEND_BUTTON_SELECTORS, timeout=1.0)
        if send_button:
            with contextlib.suppress(Exception):
                send_button.click()
            time.sleep(1.8)
            if looks_delivered(_safe_input_value(box), _body_text(tab), text):
                result.status = "applied"
                return result

        result.status = "partial"
        result.error = (
            "招呼语还在输入框里（未确认发出），请在浏览器里手动按回车确认"
            if greet.preview(_safe_input_value(box))
            else "页面没有出现这条消息，请在聊天记录里手动确认"
        )
        return result
    except RiskControlError as exc:
        result.status = "error"
        result.error = str(exc)
        return result
    except Exception as exc:
        result.status = "error"
        result.error = f"{type(exc).__name__}: {exc}"
        return result


def split_by_cap(jobs: list[Job], cap: int) -> tuple[list[Job], list[Job]]:
    """按单次上限切分。返回 (本次要发, 被截断留下次)。

    单独抽成函数是为了显式暴露"被截断"这件事——之前直接切片，日志里只显示
    「成功 10 / 10」，用户根本看不出自己选了 13 个、只发了 10 个。
    """
    if cap <= 0:
        return [], list(jobs)
    return jobs[:cap], jobs[cap:]


def skip_reason(job: Job, state: State, cfg: Config, retry_failed: bool = False) -> str:
    """这个岗位该不该跳过。返回空串表示可以发。

    两条硬规则：
    - 已确认关闭的岗位永远跳过（页面都没有沟通按钮，重试只是浪费配额）；
    - 失败次数达到 ``max_attempts`` 就停手，别对同一个 HR 反复触发。
    """
    if state.is_closed(job.link):
        return "岗位已关闭"
    tries = state.failure_count(job.link)
    if not retry_failed and tries >= cfg.max_attempts:
        return f"已失败 {tries} 次"
    return ""


def send_until(
    session: Session,
    jobs: list[Job],
    cfg: Config,
    state: State,
    target: int,
    **kwargs,
) -> list[SendResult]:
    """一批批发，直到成功 ``target`` 条为止。

    单次上限（``max_per_batch``）是为了防手滑，但"我要发 50 个"是真实需求。
    以前只能手算区间跑五六次命令，容易漏发或重发；这里把循环收进工具里。
    """
    results: list[SendResult] = []
    sent = 0
    while sent < target:
        cfg.max_per_batch = target - sent
        batch = send_batch(session, jobs, cfg, state, **kwargs)
        if not batch:
            break
        got = sum(1 for r in batch if r.status == "applied")
        results.extend(batch)
        sent += got
        if got == 0:
            # 这一轮一个都没发出去，说明候选里剩下的都不可发，继续只会空转
            break
    print(f"\n目标 {target} 条，实际成功 {sent} 条")
    return results


def send_batch(
    session: Session,
    jobs: list[Job],
    cfg: Config,
    state: State,
    dry_run: bool = False,
    log: bool = True,
    rehearse: bool = False,
    retry_failed: bool = False,
    allow_same_company: bool = False,
) -> list[SendResult]:
    results: list[SendResult] = []
    budget = cfg.daily_cap - state.sent_today()
    if budget <= 0 and not rehearse:
        print(f"今天已经发过 {state.sent_today()} 条，达到上限 {cfg.daily_cap}。明天再来。")
        return results

    # 演练不占配额、也不跳过已投岗位——拿一个已经聊过的岗位练手最安全
    if rehearse:
        queue = list(jobs)
    else:
        queue = [j for j in jobs if not state.was_sent(j.link)]
        skipped = len(jobs) - len(queue)
        if skipped:
            print(f"跳过 {skipped} 个之前已经打过的岗位。")

        if not allow_same_company:
            queue, contacted = partition_by_company(queue, state)
            if contacted:
                print(f"跳过 {len(contacted)} 个岗位：公司已经打过招呼"
                      f"（同一家公司换岗位也算重复）")
                for job in contacted[:5]:
                    print(f"   · {job.company} | {job.title}")
                if len(contacted) > 5:
                    print(f"   · …另有 {len(contacted) - 5} 个")

            # 同一批里也别出现两家"同一家"：公司名归一化后相同的只留第一个
            seen: set[str] = set()
            deduped: list[Job] = []
            same_batch = 0
            for job in queue:
                key = company_key(job.company)
                if key and key in seen:
                    same_batch += 1
                    continue
                seen.add(key)
                deduped.append(job)
            if same_batch:
                print(f"跳过 {same_batch} 个岗位：与本批次里已选的岗位同属一家公司")
            queue = deduped

        blocked = [(j, skip_reason(j, state, cfg, retry_failed)) for j in queue]
        blocked = [(j, reason) for j, reason in blocked if reason]
        if blocked:
            print(f"跳过 {len(blocked)} 个不可发/不值得再试的岗位：")
            for job, reason in blocked[:8]:
                print(f"   · {job.company} | {job.title} —— {reason}")
            if len(blocked) > 8:
                print(f"   · …另有 {len(blocked) - 8} 个")
            drop = {job.link for job, _ in blocked}
            queue = [j for j in queue if j.link not in drop]
            if retry_failed:
                print("（--retry-failed 已开启：失败次数不再拦截，已关闭的仍然跳过）")

        cap = min(cfg.max_per_batch, budget)
        queue, overflow = split_by_cap(queue, cap)
        if overflow:
            print(f"注意：选中 {len(queue) + len(overflow)} 个，单次上限 {cap} 个，"
                  f"本次只发前 {cap} 个；剩下 {len(overflow)} 个留到下一批")
    if not queue:
        print("没有新的可发送岗位。")
        return results

    mode = "演练（不发送）" if rehearse else "发送"
    quota_note = "演练不占今日配额" if rehearse else f"今日配额剩 {budget} 条"
    print(f"本次将{mode} {len(queue)} 条（{quota_note}）\n")
    for index, job in enumerate(queue, 1):
        text = greet.render(cfg.template, job)
        print(f"[{index}/{len(queue)}] {job.display()}")
        print(f"    {text}")
        result = send_one(session, job, text, dry_run=dry_run, rehearse=rehearse)
        results.append(result)
        print(f"    → {result.status}" + (f"（{result.error}）" if result.error else ""))

        # 演练不写日志、不占配额：它没有真的发出任何东西
        if log and not rehearse:
            append_log(cfg.logs_dir, result.record())
        if rehearse:
            pass
        elif result.status == "applied":
            state.mark_sent(job.link, {"company": job.company, "title": job.title})
        elif result.status == "closed":
            state.mark_closed(job.link, {"company": job.company, "title": job.title})
        elif result.status in ("error", "partial"):
            state.mark_failed(job.link, result.error or result.status)
        # "unavailable"（页面上没有沟通按钮）不计失败：可能是临时风控、页面没加载完，
        # 或者登录态刚好失效。它不代表岗位有问题，不该消耗 max_attempts 的重试额度。

        if index < len(queue):
            wait = cfg.delay.between_jobs()
            print(f"    等待 {wait:.1f}s…\n")
            time.sleep(wait)

    applied = sum(1 for r in results if r.status == "applied")
    if rehearse:
        ok = sum(1 for r in results if r.status == "rehearsed")
        print(f"\n演练完成：{ok} / {len(results)} 条能正确落进输入框（未发送任何消息）")
    else:
        print(f"\n完成：成功 {applied} / {len(results)}")
    return results
