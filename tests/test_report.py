import json
from pathlib import Path

from boss_greet.models import Job
from boss_greet.report import collect_rows, render_csv, render_markdown
from boss_greet.storage import State


def make_state(tmp_path: Path) -> State:
    state = State(tmp_path / "state.json")
    state.mark_sent("https://x/1", {"company": "甲公司", "title": "AI产品实习生"})
    return state


def write_log(logs_dir: Path, **record) -> None:
    logs_dir.mkdir(parents=True, exist_ok=True)
    path = logs_dir / "apply-20261202.jsonl"
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")


def test_collect_rows_joins_state_logs_and_shortlist(tmp_path: Path):
    state = make_state(tmp_path)
    write_log(tmp_path / "logs", link="https://x/1", status="applied", company="甲公司")
    shortlist = tmp_path / "shortlist.json"
    shortlist.write_text(json.dumps([
        {"link": "https://x/1", "company": "甲公司", "title": "AI产品实习生",
         "city": "上海", "salary": "200-250元/天"},
    ], ensure_ascii=False), encoding="utf-8")

    rows = collect_rows(state, tmp_path / "logs", shortlist)

    assert len(rows) == 1
    row = rows[0]
    assert row["公司"] == "甲公司"
    assert row["城市"] == "上海"
    assert row["日薪"] == "200-250元/天"
    assert row["状态"] == "已送达"


def test_collect_rows_filters_by_since(tmp_path: Path):
    state = make_state(tmp_path)
    rows = collect_rows(state, tmp_path / "logs", None, since="2999-01-01")
    assert rows == []


def test_render_markdown_has_columns_and_counts(tmp_path: Path):
    state = make_state(tmp_path)
    rows = collect_rows(state, tmp_path / "logs", None)
    text = render_markdown(rows, title="# 投递记录")
    assert "# 投递记录" in text
    assert "公司" in text and "岗位" in text and "状态" in text
    assert "共 1 条" in text


def test_render_csv_has_header(tmp_path: Path):
    state = make_state(tmp_path)
    rows = collect_rows(state, tmp_path / "logs", None)
    text = render_csv(rows)
    header = text.splitlines()[0]
    assert header.startswith("时间,公司,岗位")


def test_render_empty_is_friendly():
    assert "没有记录" in render_markdown([])


def test_send_until_reaches_target(tmp_path, monkeypatch):
    from boss_greet import sender as sender_mod
    from boss_greet.config import Config

    rounds: list[int] = []

    def fake_batch(session, jobs, cfg, state, **kwargs):
        rounds.append(cfg.max_per_batch)
        n = min(cfg.max_per_batch, 4)
        return [
            sender_mod.SendResult(link=f"r{len(rounds)}-{i}", company="c", title="t",
                                  status="applied")
            for i in range(n)
        ]

    monkeypatch.setattr(sender_mod, "send_batch", fake_batch)
    results = sender_mod.send_until(
        None, [Job(link="x", title="t")], Config(), State(tmp_path / "s.json"), 7)

    applied = sum(1 for r in results if r.status == "applied")
    assert applied == 7
    assert rounds == [7, 3]


def test_send_until_stops_when_no_progress(tmp_path, monkeypatch):
    from boss_greet import sender as sender_mod
    from boss_greet.config import Config

    def fake_batch(session, jobs, cfg, state, **kwargs):
        return [sender_mod.SendResult(link="a", company="c", title="t", status="error")]

    monkeypatch.setattr(sender_mod, "send_batch", fake_batch)
    results = sender_mod.send_until(
        None, [Job(link="x", title="t")], Config(), State(tmp_path / "s.json"), 5)
    assert len(results) == 1
