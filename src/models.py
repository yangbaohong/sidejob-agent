"""案件データモデル。

抽出（extract）・硬いルール（rules）・採点（score）・日報（report）の
全工程でこの型を共有する。欠けた項目は推測で埋めず None のままにし、
取得時刻と出典を必ず残すこと（応募人数のような数字は時点が命）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class Verdict(str, Enum):
    """三段階の判定。maybe は「人が一目見る」ための保留枠。"""

    RECOMMEND = "recommend"
    MAYBE = "maybe"
    EXCLUDE = "exclude"


@dataclass
class JobPosting:
    """1 件の案件。金額は円、時間は月あたり時間で統一する。"""

    url: str
    title: str
    fetched_at: str  # ISO 8601。いつ読んだページの数字かを明示する
    source: str = "crowdworks_public"  # 公開ページのみ。ログイン取得は禁止
    hourly_rate_min_jpy: int | None = None
    hourly_rate_max_jpy: int | None = None
    monthly_hours_min: float | None = None
    monthly_hours_max: float | None = None
    fully_remote: bool | None = None  # None = 本文で確認できていない
    side_job_ok: bool | None = None  # 副業・平日夜/土日可の明記があるか
    daytime_required: bool = False  # 平日昼間の稼働・会議が必須か
    restriction_text: str | None = None  # 国籍/居住地/言語などの制限を原文のまま
    deadline: str | None = None  # YYYY-MM-DD
    applicants: int | None = None  # fetched_at 時点の応募人数
    hires: int | None = None
    body_text: str = ""  # 抽出・採点の入力。日報には出さない
    unknown_fields: list[str] = field(default_factory=list)


@dataclass
class ScreeningResult:
    """1 件分の判定結果。理由は必ず案件側の条件を引用すること。"""

    job: JobPosting
    verdict: Verdict
    reasons: list[str] = field(default_factory=list)
    score: float | None = None  # LLM 採点（0〜100）。硬いルールで落ちたら None
