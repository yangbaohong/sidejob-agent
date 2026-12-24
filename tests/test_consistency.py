"""consistency.py のテスト。プロフィール値は本人の申告値（2026-12-15）。"""

from src.consistency import check_numbers, extract_numbers

PROFILE = """
python_years: 10
monthly_hours: 40
desired_hourly_rate_jpy: 4000
ratings: 8
"""


def test_extract_numbers_dedupes_and_normalizes():
    text = "Python歴10年、希望は4,000円、月40時間。改めて10年と書く。"
    assert extract_numbers(text) == [("10", "年"), ("4000", "円"), ("40", "時間")]


def test_check_passes_when_numbers_in_profile():
    draft = "Python歴は10年、月40時間ほど稼働可能で、希望単価は4000円です。"
    assert check_numbers(draft, PROFILE) == []


def test_check_flags_inflated_years():
    draft = "Python歴は15年です。"
    issues = check_numbers(draft, PROFILE)
    assert len(issues) == 1
    assert "15年" in issues[0]


def test_check_allows_job_side_numbers():
    # 2026-12-17 boost 案件の実例: 5,000円は案件の時給帯上限の引用
    draft = "希望時給は4,000円です。募集要項の時給4,000〜5,000円の範囲内です。"
    job_text = "時給: 4000〜5000 円\n月稼働時間: 20〜40 時間"
    assert check_numbers(draft, PROFILE, job_text) == []
    # job_text を渡さなければ従来どおり要確認になる
    issues = check_numbers(draft, PROFILE)
    assert len(issues) == 1
    assert "5000円" in issues[0]


def test_check_still_flags_numbers_in_neither_source():
    # 案件帯にもプロフィールにも無い単価は、job_text 付きでも捕まる
    draft = "希望時給は6,000円です。"
    job_text = "時給: 4000〜5000 円"
    issues = check_numbers(draft, PROFILE, job_text)
    assert len(issues) == 1
    assert "6000円" in issues[0]


def test_check_ignores_generic_counts():
    draft = "まず小さめの1件から、1人で進められます。"
    assert check_numbers(draft, PROFILE) == []
