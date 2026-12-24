"""approval.py のテスト。キューは一時ファイルで検証し、送信はしない。"""

from pathlib import Path

from src.approval import add_to_queue, load_queue, render_email


def test_add_and_load(tmp_path: Path):
    queue = tmp_path / "queue.jsonl"
    draft = tmp_path / "13644347-20261217.md"
    draft.write_text("応募文本文", encoding="utf-8")
    rec = add_to_queue("https://crowdworks.jp/public/jobs/13644347", draft, queue)
    assert rec["status"] == "pending"
    loaded = load_queue(queue)
    assert len(loaded) == 1
    assert loaded[0]["job_url"].endswith("13644347")


def test_render_email_contains_draft_and_no_autosend_note(tmp_path: Path):
    queue = tmp_path / "queue.jsonl"
    draft = tmp_path / "d.md"
    draft.write_text("ドラフト本文です", encoding="utf-8")
    rec = add_to_queue("https://example.com/jobs/1", draft, queue)
    email = render_email(rec, "ドラフト本文です")
    assert "ドラフト本文です" in email
    assert "自動送信はしません" in email
