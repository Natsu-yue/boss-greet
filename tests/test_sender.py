from boss_greet.models import Job
from boss_greet.sender import (
    PAGE_STATE_CLOSED,
    PAGE_STATE_NO_BUTTON,
    PAGE_STATE_OPEN,
    SendResult,
    _input_value,
    classify_job_page,
    looks_delivered,
    marker_in,
)


class FakeBox:
    """模拟 DrissionPage 元素：contenteditable 的 div 没有 value，只有文本。"""

    def __init__(self, value=None, text=""):
        self._value = value
        self._text = text

    def property(self, name):
        if name == "value":
            return self._value
        raise KeyError(name)

    def attr(self, name):
        return self._value if name == "value" else None


# 类体里 property 被上面的方法遮蔽了，所以在类外挂上真正的 property
FakeBox.text = property(lambda self: self._text)


def test_send_result_has_status_default():
    # 回归：0.1.0 里 status 没有默认值，send_one 构造时直接 TypeError
    result = SendResult(link="x", company="c", title="t")
    assert result.status == "unknown"


def test_input_value_reads_contenteditable_text():
    box = FakeBox(value=None, text="您好，看到贵司在招")
    assert _input_value(box) == "您好，看到贵司在招"


def test_input_value_prefers_value_for_textarea():
    box = FakeBox(value="文本", text="")
    assert _input_value(box) == "文本"


def test_marker_in_ignores_whitespace():
    text = "您好，看到贵司在招「大模型应用开发实习生」，方便聊聊吗？"
    haystack = "您好， 看到贵司在招「大模型应用开发实习生」，方便聊聊吗？"
    assert marker_in(haystack, text)


def test_marker_in_rejects_unrelated_text():
    text = "您好，看到贵司在招「大模型应用开发实习生」，方便聊聊吗？"
    assert not marker_in("聊天记录里只有别的内容", text)


def test_marker_in_handles_empty_haystack():
    assert not marker_in("", "您好")


def test_looks_delivered_rejects_text_still_in_input():
    # 聊天框是 contenteditable，草稿文字会算进 body.innerText，必须靠"输入框已空"排除
    text = "您好，看到贵司在招「AI 产品经理实习生」，方便聊聊吗？"
    page = "马女士SenseTime招聘HR " + text
    assert not looks_delivered(text, page, text)


def test_looks_delivered_accepts_when_input_empty():
    text = "您好，看到贵司在招「AI 产品经理实习生」，方便聊聊吗？"
    page = "09:22 马女士SenseTime招聘HR [送达] " + text
    assert looks_delivered("", page, text)


def test_classify_open_when_button_exists_even_if_text_mentions_closed():
    # 详情页底部的「相似职位」可能带已关闭岗位，不能因此把正常岗位判掉
    page = "AI产品实习生 立即沟通 ... 相似职位：某岗位 职位已关闭"
    assert classify_job_page(1, page) == PAGE_STATE_OPEN


def test_classify_closed_when_no_button_and_closed_marker():
    assert classify_job_page(0, "职位已关闭 中数智模") == PAGE_STATE_CLOSED
    assert classify_job_page(0, "该职位已下线") == PAGE_STATE_CLOSED


def test_classify_no_button_when_text_has_no_marker():
    assert classify_job_page(0, "正常岗位描述，没有按钮") == PAGE_STATE_NO_BUTTON
    assert classify_job_page(0, "") == PAGE_STATE_NO_BUTTON


def test_skip_reason_closed_job(tmp_path):
    from boss_greet.config import Config
    from boss_greet.sender import skip_reason
    from boss_greet.storage import State

    state = State(tmp_path / "state.json")
    state.mark_closed("x", {"company": "X"})
    cfg = Config()
    assert skip_reason(Job(link="x", title="t"), state, cfg) == "岗位已关闭"


def test_skip_reason_respects_max_attempts(tmp_path):
    from boss_greet.config import Config
    from boss_greet.sender import skip_reason
    from boss_greet.storage import State

    state = State(tmp_path / "state.json")
    state.mark_failed("y", "no_chat")
    cfg = Config(max_attempts=1)
    assert skip_reason(Job(link="y", title="t"), state, cfg) == "已失败 1 次"
    assert skip_reason(Job(link="y", title="t"), state, cfg, retry_failed=True) == ""


def test_skip_reason_allows_fresh_job(tmp_path):
    from boss_greet.config import Config
    from boss_greet.sender import skip_reason
    from boss_greet.storage import State

    state = State(tmp_path / "state.json")
    assert skip_reason(Job(link="z", title="t"), state, Config()) == ""


def test_split_by_cap_reports_overflow():
    from boss_greet.sender import split_by_cap

    jobs = [Job(link=str(i), title="t") for i in range(13)]
    send, rest = split_by_cap(jobs, 10)
    assert len(send) == 10
    assert len(rest) == 3


def test_split_by_cap_no_overflow():
    from boss_greet.sender import split_by_cap

    jobs = [Job(link=str(i), title="t") for i in range(3)]
    send, rest = split_by_cap(jobs, 10)
    assert len(send) == 3
    assert rest == []


def test_send_batch_announces_cap_truncation(tmp_path, monkeypatch, capsys):
    """选了 5 个、上限 2 个时，必须明确说只发前 2 个——不能再静默截断。"""
    from boss_greet import sender as sender_mod
    from boss_greet.config import Config
    from boss_greet.storage import State

    calls = []

    def fake_send_one(session, job, text, dry_run=False, rehearse=False):
        calls.append(job.link)
        return sender_mod.SendResult(link=job.link, company="c", title="t", status="skipped")

    monkeypatch.setattr(sender_mod, "send_one", fake_send_one)
    monkeypatch.setattr(sender_mod.time, "sleep", lambda *_: None)

    cfg = Config(max_per_batch=2, daily_cap=10)
    cfg.delay.base = 0
    cfg.delay.jitter = 0
    state = State(tmp_path / "state.json")
    jobs = [Job(link=f"https://x/{i}", title="t", company=f"c{i}") for i in range(5)]

    sender_mod.send_batch(None, jobs, cfg, state)  # session 不会被用到

    out = capsys.readouterr().out
    assert "单次上限 2 个" in out
    assert "剩下 3 个留到下一批" in out
    assert len(calls) == 2


def _fake_batch_env(monkeypatch):
    from boss_greet import sender as sender_mod

    calls = []

    def fake_send_one(session, job, text, dry_run=False, rehearse=False):
        calls.append(job.company)
        return sender_mod.SendResult(link=job.link, company=job.company,
                                     title=job.title, status="applied")

    monkeypatch.setattr(sender_mod, "send_one", fake_send_one)
    monkeypatch.setattr(sender_mod.time, "sleep", lambda *_: None)
    return sender_mod, calls


def test_send_batch_dedupes_same_company_within_batch(tmp_path, monkeypatch):
    from boss_greet.config import Config
    from boss_greet.storage import State

    sender_mod, calls = _fake_batch_env(monkeypatch)
    cfg = Config(max_per_batch=10, daily_cap=10)
    cfg.delay.base = 0
    cfg.delay.jitter = 0
    jobs = [
        Job(link="https://x/1", title="Ai应用开发", company="森域星禾"),
        Job(link="https://x/2", title="agent开发", company="森域星禾"),
        Job(link="https://x/3", title="产品经理", company="别的公司"),
    ]
    sender_mod.send_batch(None, jobs, cfg, State(tmp_path / "s.json"))
    assert calls == ["森域星禾", "别的公司"]


def test_send_batch_skips_company_already_contacted(tmp_path, monkeypatch):
    from boss_greet.config import Config
    from boss_greet.storage import State

    sender_mod, calls = _fake_batch_env(monkeypatch)
    cfg = Config(max_per_batch=10, daily_cap=10)
    cfg.delay.base = 0
    cfg.delay.jitter = 0
    state = State(tmp_path / "s.json")
    state.mark_sent("https://x/old", {"company": "森域星禾科技", "title": "旧岗位"})
    jobs = [Job(link="https://x/1", title="Ai应用开发", company="森域星禾")]
    sender_mod.send_batch(None, jobs, cfg, state)
    assert calls == []


def test_send_batch_allow_same_company_bypasses_check(tmp_path, monkeypatch):
    from boss_greet.config import Config
    from boss_greet.storage import State

    sender_mod, calls = _fake_batch_env(monkeypatch)
    cfg = Config(max_per_batch=10, daily_cap=10)
    cfg.delay.base = 0
    cfg.delay.jitter = 0
    state = State(tmp_path / "s.json")
    state.mark_sent("https://x/old", {"company": "森域星禾科技", "title": "旧岗位"})
    jobs = [Job(link="https://x/1", title="Ai应用开发", company="森域星禾")]
    sender_mod.send_batch(None, jobs, cfg, state, allow_same_company=True)
    assert calls == ["森域星禾"]
