"""公開ページの読み取り。

制約（設計メモ docs/設計メモ.md 参照）:
- 未ログインの公開ページのみ。本人のアカウントでログインして取得しない
- 低頻度（1 日 1〜2 回）、リクエスト間隔は数秒、キャッシュを使う
- robots.txt を尊重する。アクセス制限に当たったら即停止し、手動入力へ切替
- 迂回・身分偽装・複数アカウントは禁止
"""

from __future__ import annotations

import hashlib
import re
import time
from datetime import date
from pathlib import Path
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import httpx
from bs4 import BeautifulSoup

# 身分を偽らない正直な User-Agent。AI 学習用クローラー（ClaudeBot 等）とは別物であることを明示する
USER_AGENT = "sidejob-agent/0.1 (personal job screening tool; low frequency, public pages only)"

CACHE_DIR = Path(".cache")
REQUEST_INTERVAL_SEC = 3.0  # リクエスト間隔（低頻度の担保）
TIMEOUT_SEC = 15.0

_last_request_at: float = 0.0


class FetchError(RuntimeError):
    """取得を中止すべき状況（robots 禁止・アクセス制限など）。迂回せず呼び出し側で手動入力へ切替える。"""


def _check_robots(url: str) -> None:
    """robots.txt で許可されていない URL は取得しない。"""
    parsed = urlparse(url)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    parser = RobotFileParser()
    parser.set_url(robots_url)
    try:
        parser.read()
    except Exception as exc:  # robots.txt が読めない場合は安全側に倒して中止
        raise FetchError(f"robots.txt を読めなかったため中止: {robots_url} ({exc})") from exc
    if not parser.can_fetch(USER_AGENT, url):
        raise FetchError(f"robots.txt により取得禁止: {url}")


def _cache_path(url: str) -> Path:
    digest = hashlib.sha1(url.encode("utf-8")).hexdigest()
    return CACHE_DIR / f"{digest}.html"


def _fetch_html(url: str) -> str:
    """HTML を取得する。当日キャッシュがあればネットワークに出ない。"""
    cache = _cache_path(url)
    if cache.exists() and date.fromtimestamp(cache.stat().st_mtime) == date.today():
        return cache.read_text(encoding="utf-8")

    _check_robots(url)

    global _last_request_at
    wait = REQUEST_INTERVAL_SEC - (time.monotonic() - _last_request_at)
    if wait > 0:
        time.sleep(wait)

    response = httpx.get(
        url,
        headers={"User-Agent": USER_AGENT},
        timeout=TIMEOUT_SEC,
        follow_redirects=True,
    )
    _last_request_at = time.monotonic()

    if response.status_code != 200:
        # 403/429 などはアクセス制限のサイン。リトライや身分変更で迂回しない
        raise FetchError(f"取得失敗 HTTP {response.status_code}: {url}（手動入力へ切替えること）")

    html = response.text
    CACHE_DIR.mkdir(exist_ok=True)
    cache.write_text(html, encoding="utf-8")
    return html


def _extract_text(html: str) -> str:
    """HTML から本文テキストだけを抜く。"""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "nav", "footer", "header", "noscript"]):
        tag.decompose()
    text = soup.get_text(separator="\n")
    # 空行と行頭・行末の空白を圧縮する
    lines = [line.strip() for line in text.splitlines()]
    text = "\n".join(line for line in lines if line)
    return re.sub(r"\n{3,}", "\n\n", text)


def fetch_public_page(url: str) -> str:
    """公開案件ページの本文テキストを返す。

    取得時刻は呼び出し側で JobPosting.fetched_at に記録すること。
    """
    return _extract_text(_fetch_html(url))


if __name__ == "__main__":
    # 手動検証用: boost の Python 案件で本文が取れるか確認する
    target = "https://crowdworks.jp/public/jobs/13644347"
    body = fetch_public_page(target)
    print(body[:2000])
    print("----")
    for keyword in ("フルリモート", "時給", "応募"):
        print(keyword, "あり" if keyword in body else "なし")
