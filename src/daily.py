"""段階3 第2日: 定時実行の入口（discover → 新着だけ審査 → 日報）。

使い方（手動確認も定時実行も同じコマンド）:
    uv run python -m src.daily <分類一覧ページURL>
    # URL は環境変数 SIDEJOB_LIST_URL でも渡せる（タスクスケジューラ用）

設計の要点:
- 既出マークは「審査が終わった案件」だけに付ける。discover の時点で
  先にマークすると、途中で制限（403/429等）に当たった新着が
  未審査のまま二度と出てこなくなるため、順序は
  発見（マークなし）→ 審査 → 日報保存 → 審査済みだけマーク。
- 取得制限に当たったらその場で止める。再試行はしない。未審査分は
  既出に入っていないので、次回の定時実行で自然に拾い直される。
- 1回の審査件数に上限（既定10件）を置く。LLM 費用とリクエスト量の
  上限を決めておくため。あふれた分は次回に回る（日報に明記）。
- 多重起動防止のロックファイル（data/daily.lock）。前回が2時間以上
  残っていたら異常終了とみなして引き継ぐ。
- 成否は logs/daily.log に1行ずつ追記。日報は reports/ に
  日時入りファイル名で保存し、1日2回実行でも上書きしない。
- 送信・応募は一切しない。半自動の原則はそのまま。
"""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .discover import DiscoverError, discover, load_seen, save_seen

JST = timezone(timedelta(hours=9))
SEEN_PATH = Path("data/seen_jobs.json")
LOCK_PATH = Path("data/daily.lock")
LOG_PATH = Path("logs/daily.log")
REPORTS_DIR = Path("reports")
DEFAULT_MAX_NEW = 10
LOCK_STALE_SEC = 2 * 60 * 60


@dataclass
class DailySummary:
    started_at: str
    new_found: int = 0
    screened: int = 0
    deferred: int = 0  # 上限超過で次回に回した件数
    report_path: Path | None = None
    error: str | None = None
    screened_urls: list[str] = field(default_factory=list)


def _now() -> datetime:
    return datetime.now(JST)


def report_path_for(now: datetime, reports_dir: Path = REPORTS_DIR) -> Path:
    """1日2回実行でも上書きしない日時入り日報パス。"""
    return reports_dir / f"{now:%Y-%m-%d-%H%M}.md"


def lock_is_stale(lock_path: Path, now_ts: float) -> bool:
    if not lock_path.exists():
        return False
    return now_ts - lock_path.stat().st_mtime > LOCK_STALE_SEC


def acquire_lock(lock_path: Path = LOCK_PATH) -> bool:
    """ロックを取得できたら True。実行中なら False（呼び出し側は静かに終了）。"""
    import time

    if lock_path.exists() and not lock_is_stale(lock_path, time.time()):
        return False
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path.write_text(
        f"pid={os.getpid()} started={_now().isoformat(timespec='seconds')}\n",
        encoding="utf-8",
    )
    return True


def release_lock(lock_path: Path = LOCK_PATH) -> None:
    lock_path.unlink(missing_ok=True)


def append_log(line: str, log_path: Path = LOG_PATH) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def render_daily_header(summary: DailySummary, list_url: str) -> str:
    lines = [
        f"実行日時: {summary.started_at}（JST）",
        f"一覧ページ: {list_url}",
        f"新着 {summary.new_found} 件 / 審査 {summary.screened} 件"
        + (f" / 上限超過で次回へ {summary.deferred} 件" if summary.deferred else ""),
    ]
    if summary.error:
        lines.append(f"⚠ 途中で中止: {summary.error}")
        lines.append("未審査の新着は既出に入れていないため、次回実行で拾い直されます。")
    return "\n".join(lines)


def run_daily(
    list_url: str,
    profile_text: str,
    *,
    discover_fn=discover,
    screen_fn=None,
    render_fn=None,
    seen_path: Path = SEEN_PATH,
    reports_dir: Path = REPORTS_DIR,
    log_path: Path = LOG_PATH,
    max_new: int = DEFAULT_MAX_NEW,
    now: datetime | None = None,
) -> DailySummary:
    """発見→審査→日報→審査済みだけ既出マーク。screen/render は注入可能（テスト用）。"""
    if screen_fn is None or render_fn is None:
        # 重い依存（anthropic 等）は実行時だけ読み込む
        from .pipeline import screen_url
        from .report import render_report

        screen_fn = screen_fn or screen_url
        render_fn = render_fn or render_report
    from .fetch import FetchError

    now = now or _now()
    summary = DailySummary(started_at=now.isoformat(timespec="seconds"))
    results = []
    try:
        new_urls = discover_fn(list_url, seen_path=seen_path, mark_seen=False)
    except DiscoverError as exc:
        summary.error = f"発見層で中止: {exc}"
        append_log(f"{summary.started_at} ERROR {summary.error}", log_path)
        return summary

    summary.new_found = len(new_urls)
    targets = new_urls[:max_new]
    summary.deferred = len(new_urls) - len(targets)
    for url in targets:
        try:
            results.append(screen_fn(url, profile_text))
            summary.screened_urls.append(url)
        except FetchError as exc:
            # 制限に当たったら止める。残りは既出に入れず次回へ。
            summary.error = f"取得制限のため中止（{url}）: {exc}"
            break
    summary.screened = len(results)

    # 日報を先に保存してから既出マーク（日報が書けなければマークしない）
    header = render_daily_header(summary, list_url)
    body = render_fn(results) if results else "新着の審査結果はありません。\n"
    out_path = report_path_for(now, reports_dir)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(header + "\n\n" + body, encoding="utf-8")
    summary.report_path = out_path

    if summary.screened_urls:
        save_seen(load_seen(seen_path) | set(summary.screened_urls), seen_path)

    status = "ERROR" if summary.error else "OK"
    append_log(
        f"{summary.started_at} {status} new={summary.new_found} "
        f"screened={summary.screened} deferred={summary.deferred} "
        f"report={out_path}" + (f" error={summary.error}" if summary.error else ""),
        log_path,
    )
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="新着案件の定時審査（半自動・送信なし）")
    parser.add_argument(
        "list_url",
        nargs="?",
        default=os.environ.get("SIDEJOB_LIST_URL"),
        help="分類一覧ページの URL（環境変数 SIDEJOB_LIST_URL でも可）",
    )
    parser.add_argument("--profile", type=Path, default=Path("profile.local.yaml"))
    parser.add_argument("--max-new", type=int, default=DEFAULT_MAX_NEW,
                        help="1回に審査する新着の上限（既定10件）")
    args = parser.parse_args()
    if not args.list_url:
        parser.error("list_url か環境変数 SIDEJOB_LIST_URL が必要です")
    if not args.profile.exists():
        raise SystemExit(f"{args.profile} が見つかりません。")

    if not acquire_lock():
        print("前回の実行がまだ動いているため、今回はスキップします。")
        return
    try:
        summary = run_daily(
            args.list_url,
            args.profile.read_text(encoding="utf-8"),
            max_new=args.max_new,
        )
    finally:
        release_lock()

    print(render_daily_header(summary, args.list_url))
    if summary.report_path:
        print(f"日報: {summary.report_path}")
    if summary.error:
        print("再試行はしません。次回の定時実行で未審査分を拾い直します。", file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
