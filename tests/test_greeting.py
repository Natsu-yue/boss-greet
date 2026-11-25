from boss_greet.greeting import MAX_LEN, preview, render, shorten, validate
from boss_greet.models import Job

TEMPLATE = "您好，看到贵司在招「{title}」，我的方向和这个岗位比较契合。方便聊聊吗？"


def make_job(**kwargs) -> Job:
    base = dict(link="x", title="大模型应用开发工程师", company="某公司")
    base.update(kwargs)
    return Job(**base)


def test_render_substitutes_cleaned_title():
    text = render(TEMPLATE, make_job(title="AI产品运营（J12749）"))
    assert "AI产品运营" in text
    assert "J12749" not in text
    assert "{" not in text


def test_validate_flags_unreplaced_placeholder():
    assert validate("您好，招的是{title}吗") != []
    assert validate("") != []


def test_validate_accepts_normal_text():
    assert validate(render(TEMPLATE, make_job())) == []


def test_shorten_caps_length():
    long_text = "好" * (MAX_LEN + 50)
    out = shorten(long_text)
    assert len(out) <= MAX_LEN
    assert out.endswith("…")


def test_preview_strips_whitespace():
    assert preview("您好，看到 贵司在招") == "您好，看到贵司在招"[:14]
