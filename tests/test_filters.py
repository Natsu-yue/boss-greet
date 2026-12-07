from boss_greet.filters import (
    FilterOptions,
    apply_filters,
    clean_title,
    degree_rank,
    direction_hits,
    excluded_domain,
    has_ai_signal,
    rank,
    rejection_reason,
    salary_floor,
)
from boss_greet.models import Job


def make_job(**kwargs) -> Job:
    base = dict(
        link="https://www.zhipin.com/job_detail/1.html",
        title="大模型应用开发工程师",
        company="示例科技有限公司",
        salary="20-40K·14薪",
        city="上海",
        experience="经验不限",
        degree="本科",
        tags="Python 大模型",
    )
    base.update(kwargs)
    return Job(**base)


def test_salary_floor_parses_k_range():
    assert salary_floor(make_job(salary="20-40K·14薪")) == 20.0
    assert salary_floor(make_job(salary="15-25K")) == 15.0


def test_salary_floor_ignores_daily_rate():
    assert salary_floor(make_job(salary="300-400元/天")) == 0.0


def test_degree_rank_and_threshold():
    assert degree_rank(make_job(degree="学历不限")) == 0
    assert degree_rank(make_job(degree="本科")) == 3
    assert degree_rank(make_job(degree="硕士")) == 4


def test_master_requirement_rejected_for_bachelor():
    job = make_job(degree="硕士")
    assert rejection_reason(job, FilterOptions(degree="本科")) == "要求硕士"
    assert rejection_reason(job, FilterOptions(degree="硕士")) is None


def test_daily_rate_rejected_unless_intern_mode():
    job = make_job(title="大模型应用开发", salary="300-400元/天")
    assert "日薪" in (rejection_reason(job, FilterOptions()) or "")
    assert rejection_reason(job, FilterOptions(intern=True)) is None


def test_intern_mode_keeps_intern_title():
    job = make_job(title="AI产品实习生", salary="200-300元/天")
    assert rejection_reason(job, FilterOptions(intern=True)) is None
    assert "标题含「实习」" in (rejection_reason(job, FilterOptions()) or "")


def test_anonymous_company_rejected():
    job = make_job(company="某大型互联网公司")
    assert rejection_reason(job, FilterOptions()) == "匿名雇主"

    job2 = make_job(company="石家庄某中型生物/制药公司")
    assert rejection_reason(job2, FilterOptions()) == "匿名雇主"


def test_fresh_filter_rejects_senior_experience():
    job = make_job(experience="5-10年")
    assert "5-10年" in (rejection_reason(job, FilterOptions(for_fresh=True)) or "")
    assert rejection_reason(job, FilterOptions(for_fresh=False)) is None


def test_sales_title_rejected():
    job = make_job(title="AI产品电话销售")
    assert "销售" in (rejection_reason(job, FilterOptions()) or "")


def test_direction_hits():
    job = make_job(title="低代码平台开发", tags="低代码 Java")
    assert "低代码" in direction_hits(job)


def test_unmatched_direction_rejected_but_all_keeps():
    job = make_job(title="行政前台", tags="", salary="5-8K")
    assert rejection_reason(job, FilterOptions()) == "方向不匹配"
    assert rejection_reason(job, FilterOptions(require_direction=False)) is None


def test_apply_filters_and_rank_prefers_higher_salary():
    low = make_job(link="a", salary="10-15K")
    high = make_job(link="b", salary="30-40K")
    jobs = apply_filters([low, high], FilterOptions())
    assert len(jobs) == 2
    assert rank(jobs)[0].link == "b"


def test_min_salary_rejects_low_ball():
    job = make_job(salary="8-12K")
    assert "薪资低于" in (rejection_reason(job, FilterOptions(min_salary=15)) or "")


def test_clean_title_strips_noise():
    assert clean_title("AI产品运营（J12749）") == "AI产品运营"
    assert clean_title("AI 模型评测----应届生") == "AI 模型评测"
    assert clean_title("【2027届秋招】Agent开发工程师（平台）") == "Agent开发工程师（平台）"
    assert clean_title("大模型应用开发实习生-base上海") == "大模型应用开发实习生"
    assert clean_title("AI智能应用（FDE）工程师-上市公司-包三餐") == "AI智能应用（FDE）工程师"


def test_clean_title_keeps_plain_title():
    assert clean_title("后端开发工程师") == "后端开发工程师"

# ---- 方向过滤：AI 信号 + 排除领域（2026-12-04 新增）----

def make(title: str, tags: str = "") -> Job:
    return Job(
        link="https://x/1", title=title, company="测试科技",
        tags=tags, salary="200-300元/天",
    )


def test_ai_signal_present_for_real_ai_jobs():
    assert has_ai_signal(make("AI应用开发实习生"))
    assert has_ai_signal(make("大模型产品经理"))
    assert has_ai_signal(make("AIGC提示词工程师"))
    assert has_ai_signal(make("算法工程师", tags="大模型"))


def test_ai_signal_absent_for_generic_dev():
    assert not has_ai_signal(make("全栈工程师"))
    assert not has_ai_signal(make("后端开发工程师"))
    assert not has_ai_signal(make("单片机全栈工程师"))


def test_excluded_domain_catches_robot_and_design():
    assert excluded_domain(make("四足机器人巡检开发工程师")) == "机器人"
    assert excluded_domain(make("具身解决方案实习生")) == "具身"
    assert excluded_domain(make("AIGC平面设计师（实习生）")) == "平面设计"
    assert excluded_domain(make("AI应用开发实习生")) == ""


def test_robot_job_is_rejected():
    reason = rejection_reason(make("四足机器人巡检开发工程师"), FilterOptions(intern=True))
    assert reason and "排除" in reason


def test_aigc_designer_is_rejected():
    reason = rejection_reason(make("AIGC平面设计师（实习生）"), FilterOptions(intern=True))
    assert reason and "排除" in reason


def test_generic_dev_kept_by_default():
    """默认口径：全栈/后端这类通用开发岗保留（只是不占 AI 优先位）。"""
    assert rejection_reason(make("后端开发工程师"), FilterOptions(intern=True)) is None
    assert rejection_reason(make("全栈工程师"), FilterOptions(intern=True)) is None


def test_generic_dev_rejected_when_ai_required():
    opts = FilterOptions(intern=True, require_ai_signal=True)
    reason = rejection_reason(make("后端开发工程师"), opts)
    assert reason and "AI" in reason


def test_content_production_rejected_by_default():
    reason = rejection_reason(make("AIGC制作（小白友好/包食宿）"), FilterOptions(intern=True))
    assert reason and "内容" in reason


def test_content_jobs_can_be_allowed():
    opts = FilterOptions(intern=True, allow_content_jobs=True)
    assert rejection_reason(make("AIGC制作（小白友好/包食宿）"), opts) is None


def test_real_ai_job_passes():
    opts = FilterOptions(intern=True)
    assert rejection_reason(make("AI应用开发实习生"), opts) is None
    assert rejection_reason(make("大模型产品实习生"), opts) is None
    assert rejection_reason(make("AIGC提示词工程师"), opts) is None


def test_direction_filter_can_be_disabled():
    opts = FilterOptions(intern=True, require_direction=False)
    assert rejection_reason(make("单片机全栈工程师"), opts) is None


def test_rank_puts_priority_city_first():
    from boss_greet.filters import rank

    jobs = [
        Job(link="a", title="AI产品经理", company="甲公司", city="上海", salary="20-30K"),
        Job(link="b", title="AI产品经理", company="乙公司", city="泰州", salary="10-15K"),
        Job(link="c", title="AI产品经理", company="丙公司", city="杭州", salary="25-35K"),
    ]
    ordered = rank(jobs, priority_cities=("泰州",))
    assert ordered[0].city == "泰州"


def test_degree_words_in_title_are_rejected():
    opts = FilterOptions(intern=True)
    for title in ("AI产品经理（研究生）", "大模型算法工程师-硕士", "AI研究员（博士）"):
        reason = rejection_reason(make(title), opts)
        assert reason and "学历门槛" in reason, title


def test_bachelor_titles_not_rejected_by_degree_word():
    opts = FilterOptions(intern=True)
    assert rejection_reason(make("AI产品实习生（本科及以上）"), opts) is None


def test_manufacturing_rnd_is_rejected():
    """真实误投案例：调味料研发员曾被当成开发岗发出去。"""
    opts = FilterOptions(intern=True)
    for title in (
        "调味料研发员",
        "食品研发工程师",
        "化工材料研发员",
        "制药工艺工程师",
    ):
        reason = rejection_reason(make(title), opts)
        assert reason and "排除" in reason, title


def test_software_dev_still_passes():
    opts = FilterOptions(intern=True)
    for title in ("AI应用研发实习生", "大模型研发工程师", "Java开发工程师"):
        assert rejection_reason(make(title), opts) is None, title


def test_factory_line_titles_rejected():
    """今天真实误投的第二批：抛光工程师、整车测评这类也能命中「工程师/测评」。"""
    opts = FilterOptions(intern=True)
    for title in ("抛光工程师", "助理整车测评工程师（电动车）", "注塑工艺工程师", "产线质检员"):
        reason = rejection_reason(make(title), opts)
        assert reason and "排除" in reason, title


def test_generic_software_still_passes_under_option_c():
    """C 口径：通用开发岗保留，只挡制造业。"""
    opts = FilterOptions(intern=True)
    for title in ("全栈工程师", "后端开发工程师", "系统工程师", "游戏开发工程师"):
        assert rejection_reason(make(title), opts) is None, title
