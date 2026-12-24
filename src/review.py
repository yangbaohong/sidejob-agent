"""段階3 第5日: 週次レビューレポート（tracker.db の集計）。

使い方:
    uv run python -m src.review            # 直近7日を標準出力へ
    uv run python -m src.review --days 30 --out reports/review.md

設計の要点:
- 読み取り専用。tracker.db は一切書き換えない（集計だけ）。
- 数字は events の日時で数える。「今週応募した件数」と
  「今週返信が来た件数」を混ぜないための区別。
- 返信率・契約率は分母0のとき「-」と表示し、0%と誤読させない。
- 7日以上 applied のまま返信なしの案件を「滞留」として挙げる。
  追うか見送るかは人間が決める（自動で状態は変えない）。
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

JST = timezone(timedelta(hours=9))
DB_PATH = Path("data/tracker.db")
STALE_DAYS = 7

STATUS_LABELS = {
    "applied": "応募済み",
    "replied": "返信あり",
    "contracted": "契約",
    "rejected": "不採用",
    "withdrawn": "辞退",
    "skipped": "見送り",
}


def _rate(numer: int, denom: int) -> str:
    return "-" if denom == 0 else f"{numer / denom:.0%}"


def build_review(
    conn: sqlite3.Connection,
    *,
    days: int = 7,
    now: datetime | None = None,
) -> str:
    now = now or datetime.now(JST)
    since = (now - timedelta(days=days)).isoformat(timespec="seconds")
    stale_before = (now - timedelta(days=STALE_DAYS)).isoformat(timespec="seconds")

    events = conn.execute(
        "SELECT job_id, from_status, to_status, reason, created_at "
        "FROM events WHERE created_at >= ? ORDER BY created_at",
        (since,),
    ).fetchall()
    moved = Counter(e["to_status"] for e in events)
    reasons = [e["reason"] for e in events if e["to_status"] == "rejected" and e["reason"]]

    totals = Counter(
        r["status"]
        for r in conn.execute("SELECT status FROM applications").fetchall()
    )
    ever_applied = sum(
        totals[s] for s in ("applied", "replied", "contracted", "rejected", "withdrawn")
    )
    ever_replied = totals["replied"] + totals["contracted"]

    stale = conn.execute(
        "SELECT job_id, title, created_at FROM applications "
        "WHERE status = 'applied' AND created_at < ? ORDER BY created_at",
        (stale_before,),
    ).fetchall()

    lines = [
        f"# 週次レビュー（直近{days}日・{now:%Y-%m-%d}時点）",
        "",
        "## 今週の動き",
    ]
    if events:
        for status, label in STATUS_LABELS.items():
            if moved[status]:
                lines.append(f"- {label}: {moved[status]}件")
    else:
        lines.append("- 動きなし")
    lines += [
        "",
        "## 累計",
        f"- 応募した案件: {ever_applied}件（見送り {totals['skipped']}件は除く）",
        f"- 返信率: {_rate(ever_replied, ever_applied)}"
        f"（{ever_replied}/{ever_applied}）",
        f"- 契約率: {_rate(totals['contracted'], ever_applied)}"
        f"（{totals['contracted']}/{ever_applied}）",
        "",
        "## 不採用の理由（今週）",
    ]
    lines += [f"- {r}" for r in reasons] or ["- なし"]
    lines += ["", f"## 滞留（応募から{STALE_DAYS}日以上・返信なし）"]
    lines += [
        f"- {r['title'] or r['job_id']}（{r['created_at'][:10]} 応募）" for r in stale
    ] or ["- なし"]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="週次レビューレポート")
    p.add_argument("--days", type=int, default=7)
    p.add_argument("--db", type=Path, default=DB_PATH)
    p.add_argument("--out", type=Path, default=None, help="書き出し先（省略時は標準出力）")
    args = p.parse_args(argv)
    if not args.db.exists():
        print(f"tracker.db がありません: {args.db}（先に第3日の登記を）", file=sys.stderr)
        return 1
    conn = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    text = build_review(conn, days=args.days)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
        print(f"書き出しました: {args.out}")
    else:
        print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
