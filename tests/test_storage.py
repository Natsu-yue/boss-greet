import json
from pathlib import Path

from boss_greet.models import Job
from boss_greet.storage import (
    State,
    append_log,
    contacted_companies,
    load_all_jobs,
    load_shortlist,
    partition_by_company,
    partition_sent,
    save_shortlist,
    write_jobs_csv,
)


def make_job(link: str, **kwargs) -> Job:
    base = dict(title="大模型应用开发工程师", company="公司", salary="20-40K", city="上海")
    base.update(kwargs)
    return Job(link=link, **base)


def test_csv_roundtrip(tmp_path: Path):
    path = tmp_path / "jobs.csv"
    jobs = [make_job("a"), make_job("b")]
    write_jobs_csv(path, jobs)
    loaded = load_all_jobs(tmp_path)
    assert [j.link for j in loaded] == ["a", "b"]
    assert loaded[0].title == "大模型应用开发工程师"


def test_load_all_jobs_dedupes_by_link(tmp_path: Path):
    write_jobs_csv(tmp_path / "one.csv", [make_job("a")])
    write_jobs_csv(tmp_path / "two.csv", [make_job("a"), make_job("b")])
    assert len(load_all_jobs(tmp_path)) == 2


def test_shortlist_roundtrip_keeps_index(tmp_path: Path):
    path = tmp_path / "shortlist.json"
    save_shortlist(path, [make_job("a"), make_job("b")])
    rows = load_shortlist(path)
    assert rows[0]["index"] == 1
    assert rows[1]["link"] == "b"


def test_state_tracks_sent_and_daily_count(tmp_path: Path):
    state = State(tmp_path / "state.json")
    assert state.sent_today() == 0
    state.mark_sent("a", {"company": "A"})
    state.mark_sent("a", {"company": "A"})
    assert state.was_sent("a")
    assert state.sent_today() == 2

    reloaded = State(tmp_path / "state.json")
    assert reloaded.sent_today() == 2
    assert "a" in reloaded.data["sent"]


def test_append_log_writes_jsonl(tmp_path: Path):
    path = append_log(tmp_path, {"status": "applied", "link": "a"})
    lines = path.read_text(encoding="utf-8").strip().splitlines()
    assert json.loads(lines[0])["status"] == "applied"


def test_partition_sent_splits_already_contacted(tmp_path: Path):
    state = State(tmp_path / "state.json")
    state.mark_sent("a", {"company": "A公司"})
    unsent, sent = partition_sent([make_job("a"), make_job("b")], state)
    assert [j.link for j in unsent] == ["b"]
    assert [j.link for j in sent] == ["a"]


def test_contacted_companies_reads_state(tmp_path: Path):
    state = State(tmp_path / "state.json")
    state.mark_sent("a", {"company": "甲公司"})
    state.mark_sent("b", {"company": "乙公司"})
    # 返回的是归一化后的键（去掉了「公司」这类后缀）
    assert contacted_companies(state) == {"甲", "乙"}


def test_partition_by_company_skips_same_employer(tmp_path: Path):
    state = State(tmp_path / "state.json")
    state.mark_sent("a", {"company": "甲公司"})
    jobs = [make_job("a", company="甲公司"), make_job("b", company="甲公司"),
            make_job("c", company="丙公司")]
    fresh, skipped = partition_by_company(jobs, state)
    assert [j.link for j in fresh] == ["c"]
    assert [j.link for j in skipped] == ["a", "b"]


def test_job_from_row_accepts_chinese_headers():
    # 外部抓取工具普遍用中文列名，不能因为表头不同就静默读成空值
    row = {"link": "https://x/1", "公司": "甲公司", "职位": "AI产品实习生",
           "薪资": "200-250元/天", "城市": "上海", "学历": "本科"}
    job = Job.from_row(row)
    assert job.company == "甲公司"
    assert job.title == "AI产品实习生"
    assert job.salary == "200-250元/天"
    assert job.city == "上海"
    assert job.degree == "本科"


def test_job_from_row_prefers_english_headers():
    row = {"link": "https://x/1", "company": "英文", "公司": "中文", "title": "T"}
    job = Job.from_row(row)
    assert job.company == "英文"


def test_state_tracks_failures_and_closed(tmp_path: Path):
    state = State(tmp_path / "state.json")
    assert state.failure_count("a") == 0

    state.mark_failed("a", "聊天输入框没出现")
    state.mark_failed("a", "聊天输入框没出现")
    assert state.failure_count("a") == 2

    state.mark_closed("b", {"company": "乙公司"})
    assert state.is_closed("b")
    assert not state.is_closed("a")

    reloaded = State(tmp_path / "state.json")
    assert reloaded.failure_count("a") == 2
    assert reloaded.is_closed("b")
    assert reloaded.data["attempts"]["a"]["last_error"] == "聊天输入框没出现"


def test_company_key_ignores_suffixes_and_spaces():
    from boss_greet.storage import company_key

    assert company_key("森域星禾") == company_key("森域星禾科技有限公司")
    assert company_key("森域星禾（上海）有限公司") == company_key("森域星禾")
    assert company_key("北京字节跳动科技有限公司") != company_key("上海字节跳动科技有限公司")


def test_partition_by_company_matches_normalized_names(tmp_path: Path):
    from boss_greet.models import Job
    from boss_greet.storage import partition_by_company

    state = State(tmp_path / "state.json")
    state.mark_sent("https://x/old", {"company": "森域星禾科技", "title": "Ai应用开发"})
    jobs = [
        Job(link="https://x/new1", title="agent开发", company="森域星禾"),
        Job(link="https://x/new2", title="产品经理", company="另一家公司"),
    ]
    fresh, skipped = partition_by_company(jobs, state)
    assert [j.link for j in fresh] == ["https://x/new2"]
    assert [j.link for j in skipped] == ["https://x/new1"]
