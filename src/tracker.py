"""段階3 第3日: 応募結果の記録（SQLite・手動登記CLI）。

使い方:
    uv run python -m src.tracker add <案件URL> --title "案件名" --rate 4000
    uv run python -m src.tracker update <job_id> replied --note "面談調整中"
    uv run python -m src.tracker update <job_id> rejected --reason "他候補者で決定"
    uv run python -m src.tracker list [--status applied]
    uv run python -m src.tracker stats

設計の要点:
- 記録先は data/tracker.db（SQLite）。応募履歴は個人情報なので
  公開リポジトリには入れない（.gitignore に data/*.db を追加すること）。
- 状態は applied → replied → contracted / rejected / withdrawn の
  一方向だけを許可する。逆戻りや終端状態からの遷移はエラーにして、
  打ち間違いで履歴が壊れないようにする。
- 状態変更は applications（現在値）と events（履歴）の両方に書く。
  第5日の週次レビューは events の日時と理由を使って集計する。
- 登記は手動のみ。応募・返信そのものは今まで通り人間が行う。
"""

from __future__ import annotations

import argparse
import re
import sqlite3
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

JST = timezone(timedelta(hours=9))
DB_PATH = Path("data/tracker.db")

STATUS_LABELS = {
    "applied": "応募済み",
    "replied": "返信あり",
    "contracted": "契約",
    "rejected": "不採用",
    "withdrawn": "辞退",
    "skipped": "見送り",
}
# 許可する遷移。終端状態（contracted/rejected/withdrawn/skipped）からは動かせない。
ALLOWED_TRANSITIONS = {
    "applied": {"replied", "rejected", "withdrawn"},
    "replied": {"contracted", "rejected", "withdrawn"},
    "contracted": set(),
    "rejected": set(),
    "withdrawn": set(),
    "skipped": set(),
}


class TrackerError(Exception):
    """登記・遷移の入力ミス。CLI はメッセージを表示して終了コード1。"""


@dataclass
class Application:
    job_id: str
    url: str
    title: str
    status: str
    rate_yen: int | None
    note: str
    created_at: str
    updated_at: str


def extract_job_id(url: str) -> str:
    """CrowdWorks の /public/jobs/<id> から id を取る。取れなければ URL 自体をキーにする。"""
    m = re.search(r"/public/jobs/(\d+)", url)
    return m.group(1) if m else url.strip()


def _now_iso(now: datetime | None = None) -> str:
    return (now or datetime.now(JST)).isoformat(timespec="seconds")


def connect(db_path: Path = DB_PATH) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS applications (
            job_id TEXT PRIMARY KEY,
            url TEXT NOT NULL,
            title TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL,
            rate_yen INTEGER,
            note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            job_id TEXT NOT NULL,
            from_status TEXT,
            to_status TEXT NOT NULL,
            reason TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );
        """
    )
    return conn


def add_application(
    conn: sqlite3.Connection,
    url: str,
    *,
    title: str = "",
    rate_yen: int | None = None,
    note: str = "",
    status: str = "applied",
    now: datetime | None = None,
) -> Application:
    if status not in STATUS_LABELS:
        raise TrackerError(f"未知の状態です: {status}（{'/'.join(STATUS_LABELS)}）")
    job_id = extract_job_id(url)
    ts = _now_iso(now)
    try:
        conn.execute(
            "INSERT INTO applications VALUES (?,?,?,?,?,?,?,?)",
            (job_id, url, title, status, rate_yen, note, ts, ts),
        )
    except sqlite3.IntegrityError:
        raise TrackerError(
            f"job_id={job_id} は登記済みです。状態変更は update を使ってください。"
        ) from None
    conn.execute(
        "INSERT INTO events (job_id, from_status, to_status, reason, created_at)"
        " VALUES (?,?,?,?,?)",
        (job_id, None, status, note, ts),
    )
    conn.commit()
    return get_application(conn, job_id)


def get_application(conn: sqlite3.Connection, job_id: str) -> Application:
    row = conn.execute(
        "SELECT * FROM applications WHERE job_id = ?", (job_id,)
    ).fetchone()
    if row is None:
        raise TrackerError(f"job_id={job_id} の記録がありません。先に add してください。")
    return Application(**dict(row))


def update_status(
    conn: sqlite3.Connection,
    job_id: str,
    new_status: str,
    *,
    reason: str = "",
    note: str = "",
    now: datetime | None = None,
) -> Application:
    if new_status not in STATUS_LABELS:
        raise TrackerError(f"未知の状態です: {new_status}（{'/'.join(STATUS_LABELS)}）")
    app = get_application(conn, job_id)
    if new_status not in ALLOWED_TRANSITIONS[app.status]:
        allowed = "、".join(sorted(ALLOWED_TRANSITIONS[app.status])) or "なし（終端状態）"
        raise TrackerError(
            f"{app.status} → {new_status} は許可されていません。遷移先: {allowed}"
        )
    ts = _now_iso(now)
    conn.execute(
        "UPDATE applications SET status = ?, note = ?, updated_at = ? WHERE job_id = ?",
        (new_status, note or app.note, ts, job_id),
    )
    conn.execute(
        "INSERT INTO events (job_id, from_status, to_status, reason, created_at)"
        " VALUES (?,?,?,?,?)",
        (job_id, app.status, new_status, reason or note, ts),
    )
    conn.commit()
    return get_application(conn, job_id)


def list_applications(
    conn: sqlite3.Connection, status: str | None = None
) -> list[Application]:
    if status is not None and status not in STATUS_LABELS:
        raise TrackerError(f"未知の状態です: {status}（{'/'.join(STATUS_LABELS)}）")
    sql = "SELECT * FROM applications"
    params: tuple = ()
    if status:
        sql += " WHERE status = ?"
        params = (status,)
    rows = conn.execute(sql + " ORDER BY created_at", params).fetchall()
    return [Application(**dict(r)) for r in rows]


def stats(conn: sqlite3.Connection) -> dict:
    """状態別件数と返信率。返信率 = (返信あり+契約) / 応募した総数（見送り除く）。"""
    counts = {s: 0 for s in STATUS_LABELS}
    for row in conn.execute(
        "SELECT status, COUNT(*) AS n FROM applications GROUP BY status"
    ):
        counts[row["status"]] = row["n"]
    applied_total = sum(n for s, n in counts.items() if s != "skipped")
    responded = counts["replied"] + counts["contracted"]
    return {
        "counts": counts,
        "applied_total": applied_total,
        "response_rate": (responded / applied_total) if applied_total else None,
    }


def render_stats(s: dict) -> str:
    lines = [
        f"{STATUS_LABELS[k]}（{k}）: {v} 件" for k, v in s["counts"].items() if v
    ] or ["記録はまだありません。"]
    if s["response_rate"] is not None:
        lines.append(
            f"返信率: {s['response_rate']:.0%}"
            f"（返信あり+契約 ÷ 応募総数 {s['applied_total']} 件、見送り除く）"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="応募結果の記録（手動登記）")
    parser.add_argument("--db", type=Path, default=DB_PATH)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_add = sub.add_parser("add", help="応募（または見送り）を登記する")
    p_add.add_argument("url")
    p_add.add_argument("--title", default="")
    p_add.add_argument("--rate", type=int, default=None, help="希望単価（円/時）")
    p_add.add_argument("--note", default="")
    p_add.add_argument("--status", default="applied", choices=list(STATUS_LABELS))
    p_up = sub.add_parser("update", help="状態を変更する")
    p_up.add_argument("job_id")
    p_up.add_argument("status", choices=list(STATUS_LABELS))
    p_up.add_argument("--reason", default="", help="不採用・辞退の理由（レビュー用）")
    p_up.add_argument("--note", default="")
    p_list = sub.add_parser("list", help="一覧を表示する")
    p_list.add_argument("--status", default=None, choices=list(STATUS_LABELS))
    sub.add_parser("stats", help="状態別件数と返信率")
    args = parser.parse_args(argv)

    conn = connect(args.db)
    try:
        if args.cmd == "add":
            app = add_application(
                conn, args.url, title=args.title, rate_yen=args.rate,
                note=args.note, status=args.status,
            )
            print(f"登記しました: {app.job_id} {STATUS_LABELS[app.status]} {app.title}")
        elif args.cmd == "update":
            app = update_status(
                conn, args.job_id, args.status, reason=args.reason, note=args.note
            )
            print(f"更新しました: {app.job_id} → {STATUS_LABELS[app.status]}")
        elif args.cmd == "list":
            for app in list_applications(conn, args.status):
                rate = f" ¥{app.rate_yen:,}/時" if app.rate_yen else ""
                print(
                    f"{app.job_id} [{STATUS_LABELS[app.status]}]{rate} "
                    f"{app.title} {app.url}"
                )
        elif args.cmd == "stats":
            print(render_stats(stats(conn)))
    except TrackerError as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
