"""review.py のテスト。tracker のスキーマで一時DBを作って集計を検証する。"""

import sqlite3
from datetime import datetime, timedelta, timezone

from src.review import build_review

JST = timezone(timedelta(hours=9))
NOW = datetime(2026, 12, 27, 20, 0, tzinfo=JST)


def make_conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE applications (
            job_id TEXT PRIMARY KEY, url TEXT NOT NULL,
            title TEXT NOT NULL DEFAULT '', status TEXT NOT NULL,
            rate_yen INTEGER, note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
        CREATE TABLE events (
            id INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT NOT NULL,
            from_status TEXT, to_status TEXT NOT NULL,
            reason TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL);
        """
    )
    return conn


def add(conn, job_id, status, created_days_ago, title="案件"):
    ts = (NOW - timedelta(days=created_days_ago)).isoformat(timespec="seconds")
    conn.execute(
        "INSERT INTO applications VALUES (?,?,?,?,NULL,'',?,?)",
        (job_id, f"https://crowdworks.jp/public/jobs/{job_id}", title, status, ts, ts),
    )
    conn.execute(
        "INSERT INTO events (job_id, from_status, to_status, created_at) VALUES (?,NULL,?,?)",
        (job_id, status, ts),
    )


def test_empty_db():
    text = build_review(make_conn(), now=NOW)
    assert "動きなし" in text and "返信率: -" in text


def test_weekly_moves_only_count_recent_events():
    conn = make_conn()
    add(conn, "1", "applied", 2)
    add(conn, "2", "applied", 20)  # 先週より前は今週の動きに入らない
    text = build_review(conn, days=7, now=NOW)
    assert "応募済み: 1件" in text


def test_rates_exclude_skipped():
    conn = make_conn()
    add(conn, "1", "contracted", 3)
    add(conn, "2", "applied", 3)
    add(conn, "3", "skipped", 3)
    text = build_review(conn, now=NOW)
    assert "応募した案件: 2件" in text and "契約率: 50%" in text


def test_rejection_reasons_listed():
    conn = make_conn()
    add(conn, "1", "rejected", 1)
    conn.execute("UPDATE events SET reason='他候補者で決定' WHERE job_id='1'")
    assert "他候補者で決定" in build_review(conn, now=NOW)


def test_stale_applied_listed():
    conn = make_conn()
    add(conn, "1", "applied", 10, title="古い案件")
    add(conn, "2", "applied", 1, title="新しい案件")
    text = build_review(conn, now=NOW)
    assert "古い案件" in text and "新しい案件" not in text.split("滞留")[1]


def test_review_does_not_modify_db():
    conn = make_conn()
    add(conn, "1", "applied", 1)
    before = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    build_review(conn, now=NOW)
    assert conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == before
