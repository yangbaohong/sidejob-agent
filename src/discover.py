"""新着案件の発見層（段階3 第1日）。

分類一覧ページ（未ログイン公開ページ）から案件 URL を抽出し、
既に見た案件（data/seen_jobs.json）と差分を取って新着だけを返す。

制約は fetch.py と同じ:
- 未ログイン公開ページのみ、正直な User-Agent
- robots.txt を確認し、禁止・取得失敗なら中止（fail-safe）
- キャッシュ（.cache/、有効期限6時間）、リクエスト間隔を空ける。
  1日2回の定時実行でも、夜の実行が朝の一覧を読み続けないための期限
- 403/429 等の制限応答では即中止、再試行や偽装はしない
- 一覧は 1 ページのみ。全件走査やページ送りの自動化はしない
"""

from __future__ import annotations

import argparse
import html as html_lib
import hashlib
import json
import re
import time
import urllib.robotparser
from pathlib import Path
from urllib.parse import urlparse

import httpx

USER_AGENT = "sidejob-agent/0.1 (personal job screening tool; low frequency, public pages only)"
CACHE_DIR = Path(".cache")
SEEN_PATH = Path("data/seen_jobs.json")
REQUEST_INTERVAL_SEC = 3.0
CACHE_TTL_SEC = 6 * 60 * 60  # 一覧キャッシュの有効期限（定時実行2回/日を想定）
JOB_URL_RE = re.compile(r"/public/jobs/(\d+)")


class DiscoverError(RuntimeError):
    """発見層の失敗。呼び出し側はその日の実行を止めること。"""


VUE_DATA_RE = re.compile(r'id="vue-container" data="({&quot;.*?})">', re.S)


def extract_job_urls(html: str, base: str = "https://crowdworks.jp") -> list[str]:
    """HTML から案件 URL を出現順・重複なしで抽出する。

    一覧ページの案件はリンクではなく、vue-container の data 属性に
    HTML エスケープされた JSON（searchResult.job_offers）として埋め込まれる。
    まずそれを読み、無ければ通常リンクの正規表現にフォールバックする。
    """
    job_ids: list[str] = []
    match = VUE_DATA_RE.search(html)
    if match:
        try:
            data = json.loads(html_lib.unescape(match.group(1)))
            offers = data.get("searchResult", {}).get("job_offers", [])
            job_ids = [str(o["job_offer"]["id"]) for o in offers if o.get("job_offer")]
        except (json.JSONDecodeError, KeyError, TypeError):
            job_ids = []
    if not job_ids:
        job_ids = JOB_URL_RE.findall(html)
    seen: set[str] = set()
    urls: list[str] = []
    for job_id in job_ids:
        url = f"{base}/public/jobs/{job_id}"
        if url not in seen:
            seen.add(url)
            urls.append(url)
    return urls


def load_seen(path: Path = SEEN_PATH) -> set[str]:
    if not path.exists():
        return set()
    return set(json.loads(path.read_text(encoding="utf-8")))


def save_seen(seen: set[str], path: Path = SEEN_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(sorted(seen), ensure_ascii=False, indent=2), encoding="utf-8"
    )


def filter_new(urls: list[str], seen: set[str]) -> list[str]:
    """既出を除いた新着 URL（出現順を保つ）。"""
    return [u for u in urls if u not in seen]


def _cache_path(url: str) -> Path:
    digest = hashlib.sha1(url.encode()).hexdigest()
    today = time.strftime("%Y%m%d")
    return CACHE_DIR / f"{today}-{digest}.html"


def _check_robots(url: str) -> None:
    parsed = urlparse(url)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    parser = urllib.robotparser.RobotFileParser()
    try:
        resp = httpx.get(robots_url, headers={"User-Agent": USER_AGENT}, timeout=15)
        resp.raise_for_status()
    except httpx.HTTPError as exc:
        raise DiscoverError(f"robots.txt を取得できないため中止: {exc}") from exc
    parser.parse(resp.text.splitlines())
    if not parser.can_fetch(USER_AGENT, url):
        raise DiscoverError(f"robots.txt で禁止されているため中止: {url}")


def cache_is_fresh(cache: Path, now_ts: float | None = None) -> bool:
    """キャッシュが有効期限内か。期限切れなら取り直す（低頻度の範囲内）。"""
    if not cache.exists():
        return False
    age = (time.time() if now_ts is None else now_ts) - cache.stat().st_mtime
    return age < CACHE_TTL_SEC


def fetch_list_html(url: str) -> str:
    """一覧ページの HTML を取得する（6時間キャッシュあり）。"""
    cache = _cache_path(url)
    if cache_is_fresh(cache):
        return cache.read_text(encoding="utf-8")
    _check_robots(url)
    time.sleep(REQUEST_INTERVAL_SEC)
    try:
        resp = httpx.get(
            url, headers={"User-Agent": USER_AGENT}, timeout=15, follow_redirects=True
        )
    except httpx.HTTPError as exc:
        raise DiscoverError(f"一覧ページ取得に失敗: {exc}") from exc
    if resp.status_code != 200:
        raise DiscoverError(
            f"一覧ページが HTTP {resp.status_code} を返したため中止（再試行しない）"
        )
    CACHE_DIR.mkdir(exist_ok=True)
    cache.write_text(resp.text, encoding="utf-8")
    return resp.text


def discover(list_url: str, seen_path: Path = SEEN_PATH, mark_seen: bool = True) -> list[str]:
    """一覧ページから新着案件 URL を返し、既出リストを更新する。"""
    html = fetch_list_html(list_url)
    urls = extract_job_urls(html)
    seen = load_seen(seen_path)
    new = filter_new(urls, seen)
    if mark_seen:
        save_seen(seen | set(urls), seen_path)
    return new


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="分類一覧ページから新着案件 URL を発見する")
    ap.add_argument("list_url", help="分類一覧ページの URL（未ログインで見えるもの）")
    ap.add_argument("--no-mark", action="store_true", help="既出リストを更新しない（確認用）")
    args = ap.parse_args()
    try:
        new_urls = discover(args.list_url, mark_seen=not args.no_mark)
    except DiscoverError as exc:
        raise SystemExit(f"中止: {exc}")
    print(f"新着 {len(new_urls)} 件")
    for u in new_urls:
        print(u)
