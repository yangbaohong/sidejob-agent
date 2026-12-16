"""Markdown 日報の生成。

使い方: python -m src.report data/eval_set.json
評価セット形式（{"cases": [...]}) と ScreeningResult のリストの両方を受ける。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from .models import JobPosting, ScreeningResult, Verdict
from .rules import apply_hard_rules

_LABEL = {
    Verdict.RECOMMEND: "おすすめ",
    Verdict.MAYBE: "保留（要確認）",
    Verdict.EXCLUDE: "除外",
}


def render_report(results: list[ScreeningResult], title: str = "案件スクリーニング日報") -> str:
    lines = [f"# {title}", ""]
    for verdict in (Verdict.RECOMMEND, Verdict.MAYBE, Verdict.EXCLUDE):
        group = [r for r in results if r.verdict is verdict]
        lines.append(f"## {_LABEL[verdict]}（{len(group)} 件）")
        lines.append("")
        for r in group:
            job = r.job
            lines.append(f"- [{job.title}]({job.url})")
            if job.hourly_rate_min_jpy:
                lines.append(
                    f"  - 時給 {job.hourly_rate_min_jpy:,}〜"
                    f"{(job.hourly_rate_max_jpy or job.hourly_rate_min_jpy):,} 円"
                )
            if job.deadline:
                lines.append(f"  - 締切 {job.deadline}")
            if job.applicants is not None:
                lines.append(
                    f"  - 応募 {job.applicants} 人（{job.fetched_at} 時点）"
                )
            if job.restriction_text:
                lines.append(f"  - 制限（原文）: {job.restriction_text}")
            for reason in r.reasons:
                lines.append(f"  - 理由: {reason}")
        lines.append("")
    return "\n".join(lines)


def _results_from_eval_set(path: Path) -> list[ScreeningResult]:
    data = json.loads(path.read_text(encoding="utf-8"))
    results = []
    for case in data["cases"]:
        expected = case.pop("expected")
        case.pop("hard_rule_expected", None)
        job = JobPosting(**case)
        ruled = apply_hard_rules(job)
        if ruled is None:
            # 硬いルール通過分は評価セットの期待値をそのまま表示する
            ruled = ScreeningResult(
                job=job,
                verdict=Verdict(expected["verdict"]),
                reasons=expected["reasons"],
            )
        results.append(ruled)
    return results


if __name__ == "__main__":
    print(render_report(_results_from_eval_set(Path(sys.argv[1]))))
