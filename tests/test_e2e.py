"""e2e の純粋関数テスト（LLM・ネットワーク不要）。"""

from src.e2e import edit_ratio, job_text_for_check, should_draft
from src.models import JobPosting, Verdict


def test_exclude_does_not_draft():
    assert should_draft(Verdict.EXCLUDE) is False
    assert should_draft(Verdict.MAYBE) is True
    assert should_draft(Verdict.RECOMMEND) is True


def test_edit_ratio_zero_when_unchanged():
    text = "Python の経験は10年です。"
    assert edit_ratio(text, text) == 0.0


def test_edit_ratio_small_fix_under_20_percent():
    orig = "はじめまして。Python の経験は10年です。月40時間まで稼働できます。"
    edited = "はじめまして。Python の経験は10年です。月40時間まで稼働可能です。"
    assert 0.0 < edit_ratio(orig, edited) < 0.2


def test_edit_ratio_full_rewrite_is_high():
    assert edit_ratio("あ" * 100, "い" * 100) > 0.8


def test_job_text_includes_rate_band_and_body():
    job = JobPosting(url="https://example.com/jobs/1", title="t",
                     fetched_at="2026-12-17T22:00:00+09:00",
                     hourly_rate_min_jpy=4000, hourly_rate_max_jpy=5000,
                     monthly_hours_min=20, monthly_hours_max=40,
                     body_text="本文")
    text = job_text_for_check(job)
    assert "4000" in text and "5000" in text and "本文" in text
