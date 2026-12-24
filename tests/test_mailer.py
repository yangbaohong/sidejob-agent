"""mailer.py のテスト。SMTP は偽物に差し替え、実送信はしない。"""

import json
from pathlib import Path

import pytest

from src.approval import add_to_queue
from src.mailer import send_pending, split_rendered

ENV = {"SMTP_USER": "me@example.com", "SMTP_PASSWORD": "app-password"}


class FakeSMTP:
    instances: list["FakeSMTP"] = []

    def __init__(self, host, port):
        self.host, self.port = host, port
        self.sent = []
        FakeSMTP.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def login(self, user, password):
        self.user = user

    def send_message(self, msg):
        self.sent.append(msg)


def _queue_with_draft(tmp_path: Path) -> Path:
    queue = tmp_path / "queue.jsonl"
    draft = tmp_path / "d.md"
    draft.write_text("ドラフト本文です", encoding="utf-8")
    add_to_queue("https://crowdworks.jp/public/jobs/1", draft, queue)
    return queue


def test_split_rendered():
    subject, body = split_rendered("件名: テスト\n\n本文です")
    assert subject == "テスト"
    assert body == "本文です"


def test_dry_run_sends_nothing_and_marks_nothing(tmp_path: Path):
    FakeSMTP.instances.clear()
    queue = _queue_with_draft(tmp_path)
    ids = send_pending(queue, send=False, smtp_factory=FakeSMTP, env=ENV)
    assert len(ids) == 1
    assert FakeSMTP.instances == []
    record = json.loads(queue.read_text(encoding="utf-8"))
    assert "emailed_at" not in record


def test_send_marks_emailed_and_skips_second_run(tmp_path: Path):
    FakeSMTP.instances.clear()
    queue = _queue_with_draft(tmp_path)
    ids = send_pending(queue, send=True, smtp_factory=FakeSMTP, env=ENV)
    assert len(ids) == 1
    msg = FakeSMTP.instances[0].sent[0]
    assert msg["To"] == "me@example.com"
    assert "ドラフト本文です" in msg.get_content()
    record = json.loads(queue.read_text(encoding="utf-8"))
    assert record["emailed_at"]
    # 二回目は対象なし（二重送信しない）
    assert send_pending(queue, send=True, smtp_factory=FakeSMTP, env=ENV) == []


def test_refuses_recipient_other_than_self(tmp_path: Path):
    queue = _queue_with_draft(tmp_path)
    env = {**ENV, "APPROVAL_TO": "client@example.com"}
    with pytest.raises(SystemExit):
        send_pending(queue, send=True, smtp_factory=FakeSMTP, env=env)


def test_refuses_send_without_password(tmp_path: Path):
    queue = _queue_with_draft(tmp_path)
    with pytest.raises(SystemExit):
        send_pending(queue, send=True, smtp_factory=FakeSMTP,
                     env={"SMTP_USER": "me@example.com"})


def test_decided_records_are_not_sent(tmp_path: Path):
    queue = _queue_with_draft(tmp_path)
    record = json.loads(queue.read_text(encoding="utf-8"))
    record["status"] = "approved"
    queue.write_text(json.dumps(record, ensure_ascii=False) + "\n",
                     encoding="utf-8")
    assert send_pending(queue, send=False, smtp_factory=FakeSMTP, env=ENV) == []
