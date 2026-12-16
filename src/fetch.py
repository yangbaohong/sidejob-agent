"""公開ページの読み取り（第 2 天に本人が実装する）。

制約（設計メモ docs/設計メモ.md 参照）:
- 未ログインの公開ページのみ。本人のアカウントでログインして取得しない
- 低頻度（1 日 1〜2 回）、リクエスト間隔は数秒、キャッシュを使う
- robots.txt を尊重する。アクセス制限に当たったら即停止し、手動入力へ切替
- 迂回・身分偽装・複数アカウントは禁止
"""

from __future__ import annotations


def fetch_public_page(url: str) -> str:
    """公開案件ページの本文テキストを返す。

    TODO_YANG: httpx 等で取得し、HTML から本文だけを抜く。
    取得時刻は呼び出し側で JobPosting.fetched_at に記録すること。
    """
    raise NotImplementedError("第 2 天の課題: 公開ページ読み取りを実装する")
