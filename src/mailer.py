"""承認メール送信（本人宛てのみ。クライアントへは絶対に送らない）。

approval.py が積んだ pending レコードを、render_email の本文のまま
本人のメールへ SMTP 送信する。応募・返信の送信は本人が手で行う
（半自動の原則）は不変で、ここで送るのは「承認待ちのお知らせ」だけ。

安全側の設計:
- 既定は dry-run。実際に送るのは --send を明示したときだけ。
- 宛先は SMTP_USER 本人のみ許可（APPROVAL_TO が別人なら拒否）。
  設定ミスでクライアントへドラフトが飛ぶ事故を構造的に防ぐ。
- 送信済みレコードには emailed_at を記録し、二重送信しない。
- 資格情報は .env のみ（SMTP_PASSWORD は Gmail のアプリパスワード）。
  リポジトリには絶対に入れない。
"""

from __future__ import annotations

import argparse
import json
import os
import smtplib
import ssl
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Callable

from src.approval import QUEUE_PATH, load_queue, render_email

JST = timezone(timedelta(hours=9))


def _now() -> str:
    return datetime.now(JST).isoformat(timespec="seconds")


def load_env(env_path: Path = Path(".env")) -> dict[str, str]:
    """依存なしの最小 .env パーサ（KEY=VALUE、# コメントと空行は無視）。

    既に環境変数にある値は上書きしない。
    """
    values: dict[str, str] = {}
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip().strip('"').strip("'")
    for key, value in values.items():
        os.environ.setdefault(key, value)
    return values


def split_rendered(rendered: str) -> tuple[str, str]:
    """render_email の「件名: ...\\n\\n本文」を (件名, 本文) に分ける。"""
    head, sep, body = rendered.partition("\n\n")
    if sep and head.startswith("件名: "):
        return head[len("件名: "):].strip(), body
    return "[承認待ち] 応募文ドラフト", rendered


def build_message(record: dict, draft_text: str, sender: str, to: str) -> EmailMessage:
    subject, body = split_rendered(render_email(record, draft_text))
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = to
    msg.set_content(body)
    return msg


def _save_queue(records: list[dict], queue_path: Path) -> None:
    tmp = queue_path.with_suffix(".jsonl.tmp")
    tmp.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records),
        encoding="utf-8",
    )
    tmp.replace(queue_path)


def send_pending(
    queue_path: Path = QUEUE_PATH,
    *,
    send: bool = False,
    smtp_factory: Callable[..., smtplib.SMTP] | None = None,
    env: dict[str, str] | None = None,
) -> list[str]:
    """pending かつ未送信のレコードを本人へ送る（send=False は dry-run）。

    戻り値は処理したレコード id の一覧。dry-run では何も記録しない。
    """
    env = dict(os.environ) if env is None else env
    user = env.get("SMTP_USER", "")
    password = env.get("SMTP_PASSWORD", "")
    to = env.get("APPROVAL_TO", "") or user
    host = env.get("SMTP_HOST", "smtp.gmail.com")
    port = int(env.get("SMTP_PORT", "465"))

    if not user:
        raise SystemExit("SMTP_USER が未設定です（.env に書いてください）")
    if to != user:
        raise SystemExit(
            f"宛先 {to} は本人（{user}）ではありません。"
            "承認メールは本人宛てのみ許可しています"
        )
    if send and not password:
        raise SystemExit(
            "SMTP_PASSWORD が未設定です（Gmail のアプリパスワードを .env へ）"
        )

    records = load_queue(queue_path)
    targets = [
        r for r in records
        if r.get("status") == "pending" and not r.get("emailed_at")
    ]
    if not targets:
        return []
    if not send:
        return [r["id"] for r in targets]

    factory = smtp_factory or (
        lambda h, p: smtplib.SMTP_SSL(h, p, context=ssl.create_default_context())
    )
    sent_ids: list[str] = []
    with factory(host, port) as smtp:
        smtp.login(user, password)
        for record in targets:
            draft_text = Path(record["draft_path"]).read_text(encoding="utf-8")
            smtp.send_message(build_message(record, draft_text, user, to))
            record["emailed_at"] = _now()
            sent_ids.append(record["id"])
            # 1件送るごとに記録する。途中で落ちても二重送信しない。
            _save_queue(records, queue_path)
    return sent_ids


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="承認待ちドラフトを本人へメール送信（既定は dry-run）"
    )
    parser.add_argument(
        "--send", action="store_true",
        help="実際に送信する（付けなければ送信対象の表示のみ）",
    )
    args = parser.parse_args()

    load_env()
    ids = send_pending(send=args.send)
    if not ids:
        print("送信対象なし（pending かつ未送信のレコードがありません）")
    elif args.send:
        print(f"送信完了: {len(ids)} 件（本人宛て）")
    else:
        print(f"dry-run: 送信対象 {len(ids)} 件。実際に送るには --send を付けてください")
        for rid in ids:
            print(f"  - {rid}")
