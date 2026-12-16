"""硬いルールによる一次フィルタ（LLM を呼ぶ前に落とす）。

条件は本人の確定済み方針に基づく:
- 完全フルリモートであること（リモート中心・ハイブリッドは不可）
- 本業と並行できる副業規模であること（フルタイム規模は対象外）
- 平日昼間の稼働が必須の案件は対象外

閾値は config 側で調整できるよう引数化してある。ここで exclude に
なった案件は LLM 採点に回さない（コストと誤判定の両方を抑える）。
"""

from __future__ import annotations

from .models import JobPosting, ScreeningResult, Verdict

# 副業規模の上限（月時間）。本人の申告は月 40 時間。
DEFAULT_MAX_MONTHLY_HOURS = 60.0


def apply_hard_rules(
    job: JobPosting,
    max_monthly_hours: float = DEFAULT_MAX_MONTHLY_HOURS,
) -> ScreeningResult | None:
    """硬いルールで確定する場合は結果を返し、未確定なら None（採点へ）。"""
    reasons: list[str] = []

    if job.fully_remote is False:
        reasons.append("完全フルリモートではない（出社・常駐の可能性あり）")
    if job.daytime_required:
        reasons.append("平日昼間の稼働が必須で本業と並行できない")
    if (
        job.monthly_hours_min is not None
        and job.monthly_hours_min > max_monthly_hours
    ):
        reasons.append(
            f"月 {job.monthly_hours_min:.0f} 時間〜は副業規模"
            f"（上限 {max_monthly_hours:.0f} 時間）を超える"
        )
    if reasons:
        return ScreeningResult(job=job, verdict=Verdict.EXCLUDE, reasons=reasons)

    # 確認できていない項目がある案件は recommend にせず保留へ回す。
    unknowns = []
    if job.fully_remote is None:
        unknowns.append("フルリモート条件が本文で確認できていない")
    if job.monthly_hours_min is None and job.monthly_hours_max is None:
        unknowns.append("稼働時間が不明")
    if unknowns:
        return ScreeningResult(job=job, verdict=Verdict.MAYBE, reasons=unknowns)

    return None  # 硬いルール通過。LLM 採点（score.py）へ
