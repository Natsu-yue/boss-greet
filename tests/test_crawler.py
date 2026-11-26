from boss_greet.crawler import _parse_area, _split_experience_degree


def test_parse_area_splits_city_and_district():
    assert _parse_area("上海·浦东新区") == ("上海", "浦东新区")
    assert _parse_area("杭州") == ("杭州", "")
    assert _parse_area("") == ("", "")


def test_parse_area_handles_whitespace_separator():
    city, district = _parse_area("南京 江宁区")
    assert city == "南京"
    assert district == "江宁区"


def test_split_experience_degree_picks_tags():
    exp, deg = _split_experience_degree("3-5年 本科 Python")
    assert exp == "3-5年"
    assert deg == "本科"


def test_split_experience_degree_ignores_intern_duration():
    # 实习卡片的标签是「5天/周 3个月 本科」，不能被误读成经验要求
    exp, deg = _split_experience_degree("5天/周 3个月 本科")
    assert deg == "本科"
    assert exp == ""


def test_split_experience_degree_recognises_fresh_grad():
    exp, _ = _split_experience_degree("在校/应届 本科")
    assert exp == "在校/应届"
