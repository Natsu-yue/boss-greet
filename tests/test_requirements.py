from boss_greet.requirements import (
    CandidateProfile,
    analyze,
    evaluate,
    parse_requirements,
)

JD_PRODUCT = """
岗位职责：
1. 协助进行AI产品的用户需求调研与功能设计；
2. 协同技术与算法团队推动落地。
任职要求：
1. 本科及以上学历，计算机相关专业；
2. 对人工智能技术有基本认知；
3. 熟悉 Axure、Sketch 等原型工具。
"""

JD_MASTER = """
任职要求：
1. 硕士及以上学历，仅限 985/211 院校；
2. 3 年以上大模型应用开发经验；
3. 有 CPA 证书者优先。
"""

JD_ANY = """
要求：
1. 学历不限，专业不限；
2. 有热情即可，接受应届毕业生。
"""

JD_FINANCE = """
任职要求：
1. 本科以上，会计、财务管理相关专业；
2. 持有 CPA 证书。
"""


def test_parse_product_jd():
    report = parse_requirements(JD_PRODUCT)
    assert report.degree == "本科"
    assert report.major_kind == "计算机相关"
    assert report.min_years == 0


def test_parse_master_jd_flags_degree_and_years():
    report = parse_requirements(JD_MASTER)
    assert report.degree == "硕士"
    assert report.degree_hard is True
    assert report.min_years == 3
    assert "CPA" in report.certificates


def test_parse_unrestricted_jd():
    report = parse_requirements(JD_ANY)
    assert report.degree == "不限"
    assert report.major_kind == "不限"
    assert report.fresh_friendly is True


def test_parse_specific_major():
    report = parse_requirements(JD_FINANCE)
    assert report.major_kind == "特定专业"
    assert "会计" in report.majors


def test_evaluate_ok_for_related_major():
    verdict, reasons = evaluate(parse_requirements(JD_PRODUCT), CandidateProfile())
    assert verdict == "ok"
    assert reasons == []


def test_evaluate_mismatch_for_master_degree():
    verdict, reasons = evaluate(parse_requirements(JD_MASTER), CandidateProfile())
    assert verdict == "mismatch"
    assert any("硕士" in r for r in reasons)


def test_evaluate_mismatch_for_unrelated_major():
    verdict, reasons = evaluate(parse_requirements(JD_FINANCE), CandidateProfile())
    assert verdict == "mismatch"
    assert any("专业" in r for r in reasons)


def test_evaluate_warn_for_experience_and_cert():
    jd = "任职要求：本科及以上，计算机相关专业，2 年以上经验，有 PMP 证书。"
    verdict, reasons = evaluate(parse_requirements(jd), CandidateProfile())
    assert verdict == "warn"
    assert any("经验" in r for r in reasons)
    assert any("证书" in r for r in reasons)


def test_evaluate_strict_related_flag():
    profile = CandidateProfile(accept_related=False)
    verdict, _ = evaluate(parse_requirements(JD_PRODUCT), profile)
    assert verdict == "mismatch"


def test_empty_jd_is_neutral():
    report = parse_requirements("")
    assert report.summary() == "JD 未提取到明确门槛"
    verdict, _ = evaluate(report, CandidateProfile())
    assert verdict == "ok"


def test_analyze_empty_jd_is_unknown():
    verdict, reasons, summary = analyze("", CandidateProfile())
    assert verdict == "unknown"
    assert "未取到" in reasons[0]
    assert summary == "JD 不可读"


def test_analyze_short_jd_is_unknown():
    verdict, _, _ = analyze("本科", CandidateProfile())
    assert verdict == "unknown"


def test_analyze_normal_jd_passes():
    verdict, reasons, summary = analyze(JD_PRODUCT, CandidateProfile())
    assert verdict == "ok"
    assert reasons == []
    assert "本科" in summary


JD_SCHOOL_HARD = "任职要求：仅限 985 院校，本科及以上，计算机相关专业。"
JD_SCHOOL_SOFT = "任职要求：双一流院校优先，本科及以上。"


def test_parse_school_hard_requirement():
    report = parse_requirements(JD_SCHOOL_HARD)
    assert report.school_tier == "985/211"
    assert report.school_soft is False


def test_parse_school_soft_requirement():
    report = parse_requirements(JD_SCHOOL_SOFT)
    assert report.school_tier == "双一流"
    assert report.school_soft is True


def test_evaluate_mismatch_when_school_hard():
    verdict, reasons = evaluate(parse_requirements(JD_SCHOOL_HARD), CandidateProfile())
    assert verdict == "mismatch"
    assert any("院校" in r for r in reasons)


def test_evaluate_warn_when_school_soft():
    verdict, _ = evaluate(parse_requirements(JD_SCHOOL_SOFT), CandidateProfile())
    assert verdict == "warn"


def test_evaluate_ok_when_candidate_has_985():
    profile = CandidateProfile(school_tier="985")
    verdict, _ = evaluate(parse_requirements(JD_SCHOOL_HARD), profile)
    assert verdict == "ok"


def test_soft_degree_is_warn_not_mismatch():
    """「硕士优先」只是加分项，不该判死。"""
    verdict, reasons = evaluate(parse_requirements("硕士优先，专业不限"), CandidateProfile())
    assert verdict == "warn"
    assert any("优先" in r for r in reasons)


def test_hard_degree_is_mismatch():
    for text in ("研究生及以上学历", "仅限硕士研究生", "统招硕士"):
        verdict, _ = evaluate(parse_requirements(text), CandidateProfile())
        assert verdict == "mismatch", text
