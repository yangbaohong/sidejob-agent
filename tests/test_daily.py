"""daily.py のテスト（ネットワーク・LLM 不要。発見と審査は注入する）。"""

import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.daily import acquire_lock, lock_is_stale, release_lock, report_path_for, run_daily
from src.discover import cache_is_fresh, load_seen
from src.fetch import FetchError

JST = timezone(timedelta(hours=9))
NOW = datetime(2026, 12, 19, 8, 0, tzinfo=JST)
URLS = [f"https://crowdworks.jp/public/jobs/{i}" for i in (1, 2, 3)]


def _run(tmp_path, screen_fn, max_new=10):
    return run_daily(
        "https://crowdworks.jp/public/jobs?category=system",
        "profile",
        discover_fn=lambda url, seen_path, mark_seen: list(URLS),
        screen_fn=screen_fn,
        render_fn=lambda results: f"審査 {len(results)} 件\n",
        seen_path=tmp_path / "seen.json",
        reports_dir=tmp_path / "reports",
        log_path=tmp_path / "daily.log",
        max_new=max_new,
        now=NOW,
    )


def test_marks_seen_only_after_screening(tmp_path):
    summary = _run(tmp_path, screen_fn=lambda url, profile: object())
    assert summary.screened == 3 and summary.error is None
    assert load_seen(tmp_path / "seen.json") == set(URLS)
    assert summary.report_path.exists()


def test_restriction_stops_and_keeps_unscreened_unseen(tmp_path):
    def screen(url, profile):
        if url.endswith("/2"):
            raise FetchError("HTTP 429")
        return object()

    summary = _run(tmp_path, screen_fn=screen)
    assert summary.screened == 1 and summary.error is not None
    # 審査済みの1件だけ既出。残り2件は次回実行で拾い直される
    assert load_seen(tmp_path / "seen.json") == {URLS[0]}
    assert "次回" in summary.report_path.read_text(encoding="utf-8")


def test_max_new_defers_the_rest(tmp_path):
    summary = _run(tmp_path, screen_fn=lambda url, profile: object(), max_new=2)
    assert summary.screened == 2 and summary.deferred == 1
    assert load_seen(tmp_path / "seen.json") == set(URLS[:2])


def test_report_path_does_not_overwrite_same_day(tmp_path):
    morning = report_path_for(NOW, tmp_path)
    evening = report_path_for(NOW.replace(hour=20), tmp_path)
    assert morning != evening and morning.name == "2026-12-19-0800.md"


def test_lock_blocks_overlap_but_stale_lock_is_taken_over(tmp_path):
    lock = tmp_path / "daily.lock"
    assert acquire_lock(lock) is True
    assert acquire_lock(lock) is False  # 実行中は二重起動しない
    old = time.time() - 3 * 60 * 60
    os.utime(lock, (old, old))
    assert lock_is_stale(lock, time.time()) is True
    assert acquire_lock(lock) is True  # 異常終了の残骸は引き継ぐ
    release_lock(lock)
    assert not lock.exists()


def test_list_cache_expires_after_ttl(tmp_path):
    cache = tmp_path / "list.html"
    cache.write_text("<html></html>", encoding="utf-8")
    mtime = cache.stat().st_mtime
    assert cache_is_fresh(cache, now_ts=mtime + 60) is True
    assert cache_is_fresh(cache, now_ts=mtime + 7 * 60 * 60) is False
    assert cache_is_fresh(tmp_path / "missing.html") is False
