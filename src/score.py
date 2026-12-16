"""Haiku による採点（第 4 天に本人が実装する）。

硬いルール（rules.py）を通過した案件だけがここに来る。
出力は三段階判定 + 理由。理由は案件本文の条件を引用すること。
資格制限の該当可否は判定せず、原文をそのまま本人へ渡す。
"""

from __future__ import annotations

from .models import JobPosting, ScreeningResult


def score_job(job: JobPosting, profile_text: str) -> ScreeningResult:
    """経験プロフィールとの適合度で採点する。

    TODO_YANG: profile.local.yaml の内容と案件条件を Haiku に渡し、
    {"verdict": ..., "score": ..., "reasons": [...]} を返させる。
    """
    raise NotImplementedError("第 4 天の課題: Haiku 採点を実装する")
