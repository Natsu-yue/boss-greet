import json
from pathlib import Path

from boss_greet.cli import main
from boss_greet.models import Job
from boss_greet.storage import State, write_jobs_csv


def make_job(link: str, **kwargs) -> Job:
    base = dict(
        title="大模型应用开发工程师",
        company="示例科技",
        salary="20-40K",
        city="上海",
        experience="经验不限",
        degree="本科",
        tags="大模型 Python",
    )
    base.update(kwargs)
    return Job(link=link, **base)


def seed(tmp_path: Path, jobs: list[Job]) -> None:
    write_jobs_csv(tmp_path / "jobs" / "crawl-test.csv", jobs)


def test_list_skips_already_contacted(tmp_path: Path, capsys):
    seed(tmp_path, [make_job("https://x/1", company="甲公司"),
                    make_job("https://x/2", company="乙公司")])
    state = State(tmp_path / "state.json")
    state.mark_sent("https://x/1", {"company": "甲公司"})

    code = main(["--data-dir", str(tmp_path), "list", "--for-fresh"])
    out = capsys.readouterr().out

    assert code == 0
    assert "已经打过招呼" in out
    rows = json.loads((tmp_path / "shortlist.json").read_text(encoding="utf-8"))
    assert len(rows) == 1
    assert rows[0]["link"] == "https://x/2"


def test_list_include_sent_shows_everything(tmp_path: Path, capsys):
    seed(tmp_path, [make_job("https://x/1", company="甲公司"),
                    make_job("https://x/2", company="乙公司")])
    state = State(tmp_path / "state.json")
    state.mark_sent("https://x/1", {"company": "甲公司"})

    code = main(["--data-dir", str(tmp_path), "list", "--for-fresh",
                 "--include-sent", "--allow-same-company"])

    assert code == 0
    rows = json.loads((tmp_path / "shortlist.json").read_text(encoding="utf-8"))
    assert len(rows) == 2


def test_list_without_data_returns_error(tmp_path: Path, capsys):
    code = main(["--data-dir", str(tmp_path), "list"])
    assert code == 1
    assert "先跑" in capsys.readouterr().out


def test_list_skips_same_company_by_default(tmp_path: Path, capsys):
    seed(tmp_path, [make_job("https://x/1", company="甲公司"),
                    make_job("https://x/2", company="甲公司"),
                    make_job("https://x/3", company="丙公司")])
    state = State(tmp_path / "state.json")
    state.mark_sent("https://x/1", {"company": "甲公司"})

    code = main(["--data-dir", str(tmp_path), "list", "--for-fresh"])
    out = capsys.readouterr().out

    assert code == 0
    assert "属于已打过招呼的公司" in out
    rows = json.loads((tmp_path / "shortlist.json").read_text(encoding="utf-8"))
    assert [r["company"] for r in rows] == ["丙公司"]


def test_list_allow_same_company_keeps_them(tmp_path: Path):
    seed(tmp_path, [make_job("https://x/1", company="甲公司"),
                    make_job("https://x/2", company="甲公司")])
    state = State(tmp_path / "state.json")
    state.mark_sent("https://x/1", {"company": "甲公司"})

    code = main(["--data-dir", str(tmp_path), "list", "--for-fresh",
                 "--allow-same-company"])

    assert code == 0
    rows = json.loads((tmp_path / "shortlist.json").read_text(encoding="utf-8"))
    assert [r["link"] for r in rows] == ["https://x/2"]


def test_row_index_accepts_both_keys():
    from boss_greet.cli import row_index
    assert row_index({"index": 3}) == 3
    assert row_index({"_index": 4}) == 4


def test_parse_max_accepts_all_and_numbers():
    from boss_greet.cli import parse_max

    assert parse_max(None) is None
    assert parse_max("all") == 10**6
    assert parse_max("0") == 10**6
    assert parse_max("12") == 12
