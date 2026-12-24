"""tracker.py のテスト（ネットワーク・LLM 不要。DB は tmp_path 内）。"""

import pytest

from src.tracker import (
    TrackerError,
    add_application,
    connect,
    extract_job_id,
    list_applications,
    stats,
    update_status,
)

URL = "https://crowdworks.jp/public/jobs/13644347"


@pytest.fixture()
def conn(tmp_path):
    c = connect(tmp_path / "tracker.db")
    yield c
    c.close()


def test_extract_job_id():
    assert extract_job_id(URL) == "13644347"
    assert extract_job_id("https://example.com/x") == "https://example.com/x"


def test_add_and_duplicate_rejected(conn):
    app = add_application(conn, URL, title="Python自動化", rate_yen=4000)
    assert app.job_id == "13644347" and app.status == "applied"
    with pytest.raises(TrackerError):
        add_application(conn, URL)


def test_valid_transition_records_history(conn):
    add_application(conn, URL)
    app = update_status(conn, "13644347", "replied", note="面談調整中")
    assert app.status == "replied" and app.note == "面談調整中"
    events = conn.execute(
        "SELECT from_status, to_status FROM events ORDER BY id"
    ).fetchall()
    assert [(e["from_status"], e["to_status"]) for e in events] == [
        (None, "applied"),
        ("applied", "replied"),
    ]


def test_invalid_and_terminal_transitions_rejected(conn):
    add_application(conn, URL)
    with pytest.raises(TrackerError):  # applied から直接 contracted は不可
        update_status(conn, "13644347", "contracted")
    update_status(conn, "13644347", "rejected", reason="他候補者で決定")
    with pytest.raises(TrackerError):  # 終端状態からは動かせない
        update_status(conn, "13644347", "replied")


def test_unknown_job_rejected(conn):
    with pytest.raises(TrackerError):
        update_status(conn, "99999999", "replied")


def test_list_filter_and_stats(conn):
    add_application(conn, URL)
    add_application(conn, "https://crowdworks.jp/public/jobs/13644331")
    add_application(
        conn, "https://crowdworks.jp/public/jobs/13656417", status="skipped"
    )
    update_status(conn, "13644347", "replied")
    assert [a.job_id for a in list_applications(conn, "applied")] == ["13644331"]
    s = stats(conn)
    assert s["applied_total"] == 2  # 見送りは分母に入れない
    assert s["response_rate"] == 0.5
