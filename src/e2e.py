"""段階2第5日: URL 1件を fetch→extract→採点→ドラフト→数字チェック→承認キューまで通す。

使い方:
    uv run python -m src.e2e https://crowdworks.jp/public/jobs/13644347

    # 本人がドラフトを手直しした後、修正量を測る（受入基準: 20%未満）
    uv run python -m src.e2e --edit-ratio drafts/13644347-20261217.orig.md drafts/13644347-20261217.md

原則（半自動）:
- 判定が exclude の案件ではドラフトを作らない（無駄な生成と誤応募の防止）。
- unknowns が残るドラフトもキューには積むが、警告を大きく出す。提出可否は本人。
- 承認メールの送信・応募の送信はしない。render 結果をファイルに残すだけ。
- 取得で制限に当たったら止める（pipeline と同じ）。
"""

from __future__ import annotations

import argparse
import difflib
import shutil
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .models import JobPosting, Verdict

JST = timezone(timedelta(hours=9))


def job_text_for_check(job: JobPosting) -> str:
    """consistency チェック用の案件側数字（時給帯・月時間＋本文）。"""
    return (
        f"{job.hourly_rate_min_jpy} {job.hourly_rate_max_jpy} "
        f"{job.monthly_hours_min} {job.monthly_hours_max}\n{job.body_text}"
    )


def should_draft(verdict: Verdict) -> bool:
    """exclude では作らない。maybe は本人が見る前提で作ってよい。"""
    return verdict is not Verdict.EXCLUDE


def edit_ratio(original: str, edited: str) -> float:
    """手直し量 = 1 - 類似度。0.0=無修正、0.2=2割修正。"""
    if not original:
        return 0.0 if not edited else 1.0
    return 1.0 - difflib.SequenceMatcher(None, original, edited).ratio()


def run_e2e(url: str, profile_path: Path) -> int:
    # 重い依存（anthropic 等）は実行時だけ読み込む。テストは純粋関数だけ触る。
    from .approval import add_to_queue, render_email
    from .consistency import check_numbers
    from .draft import generate_draft, save_draft
    from .extract import extract_job
    from .fetch import FetchError, fetch_public_page
    from .rules import apply_hard_rules
    from .score import score_job

    profile_text = profile_path.read_text(encoding="utf-8")
    fetched_at = datetime.now(JST).isoformat(timespec="seconds")
    try:
        page_text = fetch_public_page(url)
    except FetchError as exc:
        print(f"取得を中止しました: {exc}", file=sys.stderr)
        return 1
    job = extract_job(url, page_text, fetched_at)
    print(f"案件: {job.title}")
    print(f"時給: {job.hourly_rate_min_jpy}〜{job.hourly_rate_max_jpy} 円 / "
          f"月 {job.monthly_hours_min}〜{job.monthly_hours_max} 時間 / 期限: {job.deadline}")

    ruled = apply_hard_rules(job)
    result = ruled if ruled is not None else score_job(job, profile_text)
    print(f"判定: {result.verdict.value}"
          + (f"（{result.score:.0f}点）" if result.score is not None else "（硬いルール）"))
    for reason in result.reasons:
        print(f"  - {reason}")
    if not should_draft(result.verdict):
        print("exclude のためドラフトは作りません。")
        return 0

    draft = generate_draft(job, profile_text)
    today = fetched_at[:10].replace("-", "")
    path = save_draft(draft, Path("drafts"), today)
    # 手直し量を測れるよう、生成直後の原文を .orig.md に残す
    orig_path = path.with_suffix(".orig.md")
    shutil.copyfile(path, orig_path)
    print(f"保存: {path}（原文: {orig_path}）")
    print(f"要求項目: {len(draft.required_items)} 件 / unknowns: {len(draft.unknowns)} 件")
    for u in draft.unknowns:
        print(f"  ⚠ unknowns: {u}")

    issues = check_numbers(draft.full_text, profile_text, job_text_for_check(job))
    if issues:
        print("⚠ 数字チェックで要確認:")
        for issue in issues:
            print(f"  - {issue}")
    else:
        print("数字チェック: 出典の無い数字なし")

    record = add_to_queue(url, path)
    email_path = Path("drafts") / f"{path.stem}-approval.txt"
    email_path.write_text(render_email(record, path.read_text(encoding="utf-8")),
                          encoding="utf-8")
    print(f"承認キュー追加: {record['id']}")
    print(f"承認メール本文（手動送信用）: {email_path}")
    print("次: ドラフトを手直しして --edit-ratio で修正量を測る（基準 20%未満）。")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="段階2 端到端演習（半自動・送信なし）")
    parser.add_argument("url", nargs="?", help="案件詳細ページのURL（公開ページのみ）")
    parser.add_argument("--profile", type=Path, default=Path("profile.local.yaml"))
    parser.add_argument("--edit-ratio", nargs=2, type=Path, metavar=("ORIG", "EDITED"),
                        help="原文と手直し後の修正量を測る")
    args = parser.parse_args()

    if args.edit_ratio:
        orig, edited = (p.read_text(encoding="utf-8") for p in args.edit_ratio)
        ratio = edit_ratio(orig, edited)
        print(f"修正量: {ratio:.1%}（受入基準 20%未満: {'合格' if ratio < 0.2 else '未達'}）")
        raise SystemExit(0 if ratio < 0.2 else 1)
    if not args.url:
        parser.error("url か --edit-ratio のどちらかが必要です")
    raise SystemExit(run_e2e(args.url, args.profile))


if __name__ == "__main__":
    main()
