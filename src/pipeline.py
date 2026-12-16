"""段階1の仕上げ: fetch → extract → rules → score → report の一本化と回帰検証。

使い方:
    # 実案件URL（複数可）から日報を生成し reports/YYYY-MM-DD.md に保存する
    uv run python -m src.pipeline https://crowdworks.jp/public/jobs/13644347

    # 評価セットで回帰検証する（硬いルール通過分だけ Haiku 採点が走る）
    uv run python -m src.pipeline --regression data/eval_set.json

原則:
- 取得で制限（403/429等）に当たったら全体を止める。次のURLへ進んで
  叩き続けることはしない（手動貼り付けへの切替は本人の判断）。
- 回帰の一致率は「最終判定（expected）」との一致で測る。硬いルール単体で
  確定する案件は LLM を呼ばないので、Haiku 呼び出しは通過分だけ。
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .extract import extract_job
from .fetch import FetchError, fetch_public_page
from .models import JobPosting, ScreeningResult, Verdict
from .report import render_report
from .rules import apply_hard_rules
from .score import score_job

JST = timezone(timedelta(hours=9))


def _now_jst() -> str:
    return datetime.now(JST).isoformat(timespec="seconds")


def _load_profile(path: Path) -> str:
    if not path.exists():
        raise SystemExit(
            f"{path} が見つかりません。経験プロフィール（ローカル専用）を用意してください。"
        )
    return path.read_text(encoding="utf-8")


def screen_url(url: str, profile_text: str) -> ScreeningResult:
    """1件の案件URLを最後まで通す。硬いルールで確定すれば採点は呼ばない。"""
    page_text = fetch_public_page(url)  # FetchError は呼び出し側で全体停止
    job = extract_job(url, page_text, _now_jst())
    ruled = apply_hard_rules(job)
    if ruled is not None:
        return ruled
    return score_job(job, profile_text)


def run_daily(urls: list[str], profile_text: str, out_path: Path) -> list[ScreeningResult]:
    results: list[ScreeningResult] = []
    for url in urls:
        try:
            results.append(screen_url(url, profile_text))
        except FetchError as exc:
            # 制限に当たったら止める。残りのURLを叩き続けない。
            print(f"取得を中止しました（{url}）: {exc}", file=sys.stderr)
            print("手動貼り付けに切り替えるか、時間を置いて再実行してください。", file=sys.stderr)
            raise SystemExit(1) from exc
    report = render_report(results)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(report, encoding="utf-8")
    print(report)
    print(f"\n保存先: {out_path}")
    return results


def run_regression(eval_path: Path, profile_text: str) -> float:
    """評価セットの最終判定（expected）との一致率を返す。

    注意: CakePHP案件のように「硬いルールでは maybe、最終判定は exclude」
    （利益相反・低単価という人間の判断）という案件は、構造上一致しない。
    20件なら上限は 19/20 = 95%。合格ライン 90% はその分を見込んだ数字。
    """
    data = json.loads(eval_path.read_text(encoding="utf-8"))
    matched = 0
    rows: list[str] = []
    for case in data["cases"]:
        case = dict(case)
        expected = Verdict(case.pop("expected")["verdict"])
        case.pop("hard_rule_expected", None)
        job = JobPosting(**case)
        ruled = apply_hard_rules(job)
        result = ruled if ruled is not None else score_job(job, profile_text)
        ok = result.verdict is expected
        matched += ok
        mark = "○" if ok else "×"
        via = "硬いルール" if ruled is not None else "Haiku採点"
        rows.append(
            f"{mark} {job.url.rsplit('/', 1)[-1]}: 判定={result.verdict.value} "
            f"期待={expected.value}（{via}） {job.title[:40]}"
        )
    total = len(data["cases"])
    rate = matched / total if total else 0.0
    print("\n".join(rows))
    print(f"\n一致率: {matched}/{total} = {rate:.0%}（合格ライン 90%）")
    print("段階1 完了 🎉" if rate >= 0.9 else "90%未満: ×の案件の理由を見てルール/プロンプトを調整")
    return rate


def main() -> None:
    parser = argparse.ArgumentParser(description="副業案件スクリーニング（段階1 MVP）")
    parser.add_argument("urls", nargs="*", help="案件詳細ページのURL（公開ページのみ）")
    parser.add_argument("--regression", type=Path, help="評価セットJSONで回帰検証する")
    parser.add_argument("--profile", type=Path, default=Path("profile.local.yaml"))
    parser.add_argument("--out", type=Path, help="日報の保存先（既定: reports/日付.md）")
    args = parser.parse_args()

    profile_text = _load_profile(args.profile)

    if args.regression:
        rate = run_regression(args.regression, profile_text)
        raise SystemExit(0 if rate >= 0.9 else 1)

    urls = args.urls or ["https://crowdworks.jp/public/jobs/13644347"]
    out_path = args.out or Path("reports") / f"{datetime.now(JST):%Y-%m-%d}.md"
    run_daily(urls, profile_text, out_path)


if __name__ == "__main__":
    main()
