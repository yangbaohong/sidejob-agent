"""Haiku による構造化抽出（第 3 天に本人が実装する）。

原則: ページに書かれていない項目は None + unknown_fields に記録する。
報酬・稼働時間・締切を推測で埋めることは禁止（誤報の温床になる）。
制限条項（国籍/居住地/言語）は要約せず原文のまま restriction_text へ。
"""

from __future__ import annotations

from .models import JobPosting


def extract_job(url: str, page_text: str, fetched_at: str) -> JobPosting:
    """ページ本文から JobPosting を抽出する。

    TODO_YANG: claude-haiku-5-5 に JSON スキーマ付きで抽出させる。
    API キーは .env の ANTHROPIC_API_KEY から読む（コードに書かない）。
    """
    raise NotImplementedError("第 3 天の課題: Haiku 抽出を実装する")
