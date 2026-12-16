"""硬いルールのテスト。評価セットの既知結論と一致するかもここで守る。"""

import json
from pathlib import Path

from src.models import JobPosting, Verdict
from src.rules import apply_hard_rules


def _job(**overrides) -> JobPosting:
    base = dict(
        url="https://example.com/jobs/1",
        title="テスト案件",
        fetched_at="2026-12-15T23:00:00+09:00",
        fully_remote=True,
        monthly_hours_min=20,
        monthly_hours_max=40,
    )
    base.update(overrides)
    return JobPosting(**base)


def test_fully_remote_side_job_passes_to_scoring():
    assert apply_hard_rules(_job()) is None


def test_not_fully_remote_is_excluded():
    result = apply_hard_rules(_job(fully_remote=False))
    assert result.verdict is Verdict.EXCLUDE


def test_daytime_required_is_excluded():
    result = apply_hard_rules(_job(daytime_required=True))
    assert result.verdict is Verdict.EXCLUDE


def test_full_time_scale_is_excluded():
    result = apply_hard_rules(_job(monthly_hours_min=140, monthly_hours_max=180))
    assert result.verdict is Verdict.EXCLUDE


def test_unknown_remote_condition_is_maybe_not_recommend():
    result = apply_hard_rules(_job(fully_remote=None))
    assert result.verdict is Verdict.MAYBE


def test_eval_set_hard_rule_cases_match_expected():
    data = json.loads(
        (Path(__file__).parent.parent / "data" / "eval_set.json").read_text(
            encoding="utf-8"
        )
    )
    assert len(data["cases"]) == 20
    for case in data["cases"]:
        case.pop("expected")  # 最終結論は採点層まで含めた判定
        hard_expected = case.pop("hard_rule_expected")
        result = apply_hard_rules(JobPosting(**case))
        if hard_expected is None:
            # 硬いルールを通過し、採点層へ回る案件
            assert result is None, case["url"]
        else:
            assert result is not None, case["url"]
            assert result.verdict.value == hard_expected, case["url"]
