from boss_greet.cities import CITY_CODES, expand, resolve
from boss_greet.config import Config


def test_resolve_known_city():
    assert resolve("上海") == "101020100"
    assert resolve("杭州") == "101210100"


def test_expand_region():
    names = expand("江浙沪")
    assert "上海" in names and "杭州" in names
    assert all(n in CITY_CODES for n in names)


def test_expand_region_includes_taizhou_first():
    """泰州是苏中城市，被并进江浙沪并排在最前（优先抓取）。"""
    names = expand("江浙沪")
    assert names[0] == "泰州"
    assert "扬州" in names and "镇江" in names and "盐城" in names


def test_expand_suzhong_region():
    assert expand("苏中") == ["泰州", "扬州", "镇江", "南通"]


def test_expand_mixed_region_and_city():
    names = expand("泰州,上海")
    assert names == ["泰州", "上海"]


def test_expand_multi_city_string():
    assert expand("上海,杭州") == ["上海", "杭州"]
    assert expand("上海，杭州") == ["上海", "杭州"]


def test_unknown_city_returns_empty():
    assert expand("不存在市") == []


def test_config_defaults_are_sane(tmp_path):
    cfg = Config.load(tmp_path)
    assert cfg.daily_cap > 0
    assert cfg.max_per_batch <= cfg.daily_cap
    assert "{title}" in cfg.template
    assert cfg.jobs_dir.parent == tmp_path


def test_config_writes_sample_file(tmp_path):
    cfg = Config.load(tmp_path)
    path = cfg.write_sample_config()
    assert path.is_file()
    # 样例必须能被自己解析回来
    loaded = Config.load(tmp_path)
    assert isinstance(loaded.template, str) and "{title}" in loaded.template
    assert loaded.daily_cap > 0


def test_config_reads_user_values(tmp_path):
    (tmp_path / "config.toml").write_text(
        'template = "自定义 {title} 招呼语"\ndaily_cap = 3\nmax_per_batch = 2\n\n'
        "[delay]\nbase = 1.5\njitter = 0.5\n",
        encoding="utf-8",
    )
    cfg = Config.load(tmp_path)
    assert cfg.template == "自定义 {title} 招呼语"
    assert cfg.daily_cap == 3
    assert cfg.max_per_batch == 2
    assert cfg.delay.base == 1.5
    assert cfg.delay.jitter == 0.5

def test_expand_numeric_city_code():
    # 城市表没收录的地方可以直接传 BOSS 编码
    assert expand("101020100") == ["101020100"]
    assert resolve("101020100") == "101020100"


def test_filter_section_is_parsed(tmp_path):
    """[filter] 段能覆盖默认口径，含中文词表和 BOM 文件。"""
    from boss_greet.config import Config

    text = (
        "[filter]\n"
        "require_ai_signal = true\n"
        "allow_content_jobs = true\n"
        'extra_ai_terms = ["具身智能"]\n'
        'extra_exclude_terms = ["保险"]\n'
    )
    (tmp_path / "config.toml").write_text(text, encoding="utf-8-sig")

    cfg = Config.load(tmp_path)

    assert cfg.require_ai_signal is True
    assert cfg.allow_content_jobs is True
    assert cfg.extra_ai_terms == ("具身智能",)
    assert cfg.extra_exclude_terms == ("保险",)


def test_config_defaults_keep_generic_dev(tmp_path):
    """没有 [filter] 段时，默认不强制 AI 信号（全栈/后端保留）。"""
    from boss_greet.config import Config

    cfg = Config.load(tmp_path)
    assert cfg.require_ai_signal is False
    assert cfg.allow_content_jobs is False
