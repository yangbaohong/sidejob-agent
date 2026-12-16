"""Haiku による採点。

硬いルール（rules.py）を通過した案件だけがここに来る。
出力は三段階判定 + 理由。理由は案件本文の条件を引用すること。
資格制限の該当可否は判定せず、原文をそのまま本人へ渡す。
"""

from __future__ import annotations

import json
import os

import anthropic
from dotenv import load_dotenv

from .models import JobPosting, ScreeningResult, Verdict

MODEL = "claude-haiku-5-5"  # 抽出・選別層

SYSTEM_PROMPT = """あなたは副業案件の選別係です。本人の経験プロフィールと案件条件を照らし、
三段階判定（recommend / maybe / exclude）と 0〜100 のスコア、理由を JSON だけで返してください。
説明文は不要です。

判定の観点:
- スキルの一致: 案件の必須・歓迎スキルとプロフィールの経験が合うか
- 単価: 希望時給と比べてどうか（下回る場合は減点し、理由に明記）
- 競争: 応募人数と募集人数の比。極端に多い場合は減点し、理由に数字を引用
- 稼働条件: 月時間・時間帯が本人の確保可能時間に収まるか
- リスク: 障害対応など時間帯が読めない要素、契約形態の不明点

ルール:
- 理由は必ず案件側の条件（数字・原文の表現）を引用して書く。抽象的な褒め言葉は禁止。
- 資格制限（国籍/居住地/言語など）の該当可否は判定しない。制限がある場合は
  理由に「制限（原文）: ...」としてそのまま載せ、判定は maybe 止まりにする。
- プロフィールに書かれていない経験を本人が持っている前提で採点しない。
- recommend は「応募文を準備する価値がある」水準。迷ったら maybe。
- 判定基準: 必須スキル・単価・稼働条件・リモート条件が全て合えば原則 recommend。
  競争の激しさはスコアに反映するが、それだけで verdict を下げない
  （応募コストは低く、見送る機会損失の方が大きいため）。
- 歓迎スキルの一部が欠けていても、必須スキルが合っていれば verdict は下げず減点に留める。
- 発注者の評価件数ゼロ・本人確認未提出は軽微な減点に留め、verdict は下げない。
- 案件本文が短い・無い場合は、不明項目を減点理由にしない。抽出済みの条件だけで判定する。
- 必須スキルがプロフィールに明記されていなくても、単価・稼働条件・リモート条件が合い
  近接スキルがある場合は exclude ではなく maybe とし、理由にスキル不足を明記する
  （挑戦するかは本人が判断する）。

返す JSON: {"verdict": "recommend|maybe|exclude", "score": 0〜100の整数,
"reasons": ["理由1", "理由2", ...]}"""


def _job_summary(job: JobPosting) -> str:
    """採点入力用に案件条件をテキスト化する。本文全文は渡さず抽出済み項目＋本文冒頭のみ。"""
    lines = [
        f"タイトル: {job.title}",
        f"URL: {job.url}",
        f"時給: {job.hourly_rate_min_jpy}〜{job.hourly_rate_max_jpy} 円",
        f"月稼働時間: {job.monthly_hours_min}〜{job.monthly_hours_max} 時間",
        f"完全フルリモート: {job.fully_remote}",
        f"副業可の明記: {job.side_job_ok}",
        f"平日昼間必須: {job.daytime_required}",
        f"制限（原文）: {job.restriction_text}",
        f"応募期限: {job.deadline}",
        f"応募人数: {job.applicants} 人 / 募集人数: {job.hires} 人（{job.fetched_at} 時点）",
        "",
        "案件本文（抜粋）:",
        job.body_text[:4000],
    ]
    return "\n".join(lines)


def score_job(job: JobPosting, profile_text: str) -> ScreeningResult:
    """経験プロフィールとの適合度で採点する。"""
    load_dotenv()
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise RuntimeError(".env に ANTHROPIC_API_KEY がありません")
    client = anthropic.Anthropic()

    user_content = (
        "## 本人の経験プロフィール\n"
        f"{profile_text}\n\n"
        "## 案件条件\n"
        f"{_job_summary(job)}"
    )

    last_error: Exception | None = None
    for _ in range(2):
        message = client.messages.create(
            model=MODEL,
            max_tokens=4096,  # thinking ブロック分も含めるため余裕を持たせる
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": user_content}],
        )
        # thinking ブロックが混ざるため text ブロックだけを拾う（extract.py と同じ）
        raw = "".join(
            block.text for block in message.content if block.type == "text"
        ).strip()
        if raw.startswith("```"):
            raw = raw.strip("`").removeprefix("json").strip()
        try:
            data = json.loads(raw)
            return ScreeningResult(
                job=job,
                verdict=Verdict(data["verdict"]),
                reasons=list(data.get("reasons", [])),
                score=float(data["score"]) if data.get("score") is not None else None,
            )
        except (json.JSONDecodeError, KeyError, ValueError) as exc:
            last_error = exc
    raise RuntimeError(f"Haiku の採点応答を解析できませんでした: {last_error}")


if __name__ == "__main__":
    # 手動検証用: boost 案件を fetch → extract → 硬いルール → 採点 まで通す
    from datetime import datetime, timezone, timedelta
    from pathlib import Path

    from .extract import extract_job
    from .fetch import fetch_public_page
    from .rules import apply_hard_rules

    target = "https://crowdworks.jp/public/jobs/13644347"
    fetched_at = datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds")
    job = extract_job(target, fetch_public_page(target), fetched_at)

    hard = apply_hard_rules(job)
    if hard is not None:
        print(f"硬いルールで確定: {hard.verdict.value} / {hard.reasons}")
    else:
        profile_path = Path("profile.local.yaml")
        profile_text = (
            profile_path.read_text(encoding="utf-8")
            if profile_path.exists()
            else "（profile.local.yaml が見つかりません）"
        )
        result = score_job(job, profile_text)
        print(f"verdict: {result.verdict.value}（期待 recommend）")
        print(f"score: {result.score}")
        for reason in result.reasons:
            print(f"- {reason}")
