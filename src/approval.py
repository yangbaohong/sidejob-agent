"""承認キュー（ローカル記録＋メール本文生成まで。送信はしない）。

ドラフトを JSONL に積み、本人のメール宛て本文を生成するところまでが
このモジュールの仕事。実際に送る手段（Gmail SMTP 等）と資格情報の
置き場所は段階2第4日に本人が決める。資格情報は .env のみ、
リポジトリには絶対に入れない。

承認が記録されても応募・返信の送信は本人が手で行う（半自動の原則）。
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

QUEUE_PATH = Path("data/approval_queue.jsonl")
JST = timezone(timedelta(hours=9))


def _now() -> str:
    return datetime.now(JST).isoformat(timespec="seconds")


def add_to_queue(job_url: str, draft_path: Path, queue_path: Path = QUEUE_PATH) -> dict:
    """ドラフトを承認待ちとしてキューに積む。"""
    record = {
        "id": f"{_now()}-{draft_path.stem}",
        "job_url": job_url,
        "draft_path": str(draft_path),
        "status": "pending",  # pending / approved / rejected
        "created_at": _now(),
        "decided_at": None,
        "note": "",
    }
    queue_path.parent.mkdir(parents=True, exist_ok=True)
    with queue_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    return record


def load_queue(queue_path: Path = QUEUE_PATH) -> list[dict]:
    if not queue_path.exists():
        return []
    return [
        json.loads(line)
        for line in queue_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def render_email(record: dict, draft_text: str) -> str:
    """本人宛て承認メールの件名＋本文を組み立てる（送信はしない）。"""
    subject = f"[承認待ち] 応募文ドラフト {record['job_url']}"
    body = (
        "以下のドラフトを確認してください。\n"
        "承認する場合はこのメールに「承認」と返信、修正があれば修正箇所を返信。\n"
        "※ 応募の送信は本人が手で行います（自動送信はしません）。\n\n"
        f"案件: {record['job_url']}\n"
        f"ドラフト: {record['draft_path']}\n"
        f"作成: {record['created_at']}\n\n"
        "----- ドラフト本文 -----\n"
        f"{draft_text}\n"
    )
    return f"件名: {subject}\n\n{body}"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_add = sub.add_parser("add")
    p_add.add_argument("job_url")
    p_add.add_argument("draft_path", type=Path)
    sub.add_parser("list")
    p_render = sub.add_parser("render")
    p_render.add_argument("index", type=int, help="list の番号（0始まり）")
    args = parser.parse_args()

    if args.cmd == "add":
        rec = add_to_queue(args.job_url, args.draft_path)
        print(f"追加: {rec['id']}（{rec['status']}）")
    elif args.cmd == "list":
        for i, rec in enumerate(load_queue()):
            print(f"{i}: [{rec['status']}] {rec['job_url']} ← {rec['draft_path']}")
    elif args.cmd == "render":
        rec = load_queue()[args.index]
        print(render_email(rec, Path(rec["draft_path"]).read_text(encoding="utf-8")))
