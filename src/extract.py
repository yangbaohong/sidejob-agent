"""Haiku による構造化抽出。

原則: ページに書かれていない項目は None + unknown_fields に記録する。
報酬・稼働時間・締切を推測で埋めることは禁止（誤報の温床になる）。
制限条項（国籍/居住地/言語）は要約せず原文のまま restriction_text へ。
"""

from __future__ import annotations

import json
import os

import anthropic
from dotenv import load_dotenv

from .models import JobPosting

MODEL = "claude-haiku-5-5"  # 抽出・選別層。草稿層（Sonnet）とは分ける

# 抽出対象フィールド。JobPosting の属性名と一致させる
FIELDS = [
    "title",
    "hourly_rate_min_jpy",
    "hourly_rate_max_jpy",
    "monthly_hours_min",
    "monthly_hours_max",
    "fully_remote",
    "side_job_ok",
    "daytime_required",
    "restriction_text",
    "deadline",
    "applicants",
    "hires",
]

SYSTEM_PROMPT = """あなたは案件ページから構造化データを抽出する係です。
与えられたページ本文だけを根拠に、指定の JSON だけを返してください。説明文は不要です。

ルール:
- 本文に書かれていない項目は null にする。推測で埋めることは禁止。
- 金額は円の整数（カンマなし）。「4,000円 〜 5,000円」なら min=4000, max=5000。
- 稼働時間は月あたり時間に統一する。本文に月時間があればそれを優先。
  週時間しかなければ 4 倍して月換算する（例: 週8時間 → 月32時間、min=max=32）。
  「月20〜40時間」なら min=20, max=40。
- fully_remote: 本文に「フルリモート」「完全リモート」等の明記があり、出社・常駐の
  可能性に触れていなければ true。「リモート中心」「出社が出来ると尚可」
  「定期的に参加」など出社の可能性があれば false。判断材料がなければ null。
- side_job_ok: 副業可・平日夜や土日の稼働歓迎の明記があれば true、
  副業不可の明記があれば false、記載がなければ null。
- daytime_required: 平日昼間の稼働・会議・チャット対応が必須と読める場合のみ true。
  それ以外（夜・土日歓迎、時間指定なし）は false。
- restriction_text: 国籍・居住地・言語レベル等の応募制限があれば原文のまま入れる。
  なければ null。要約・言い換えはしない。
- deadline: 応募期限を YYYY-MM-DD 形式で。記載がなければ null。
- applicants / hires: 応募した人数 / 募集人数の整数。記載がなければ null。
  「気になる！リスト」の人数は応募人数ではないので入れない。

返す JSON のキー: title, hourly_rate_min_jpy, hourly_rate_max_jpy,
monthly_hours_min, monthly_hours_max, fully_remote, side_job_ok,
daytime_required, restriction_text, deadline, applicants, hires"""


def _call_haiku(page_text: str) -> dict:
    """Haiku に抽出させ、JSON を dict で返す。解析に失敗したら 1 回だけ再試行する。"""
    load_dotenv()
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise RuntimeError(".env に ANTHROPIC_API_KEY がありません")
    client = anthropic.Anthropic()

    last_error: Exception | None = None
    for _ in range(2):
        message = client.messages.create(
            model=MODEL,
            max_tokens=2048,  # thinking ブロック分も含めるため余裕を持たせる
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": page_text}],
        )
        # 応答には thinking ブロックが混ざることがあるので、text ブロックだけを拾う
        raw = "".join(
            block.text for block in message.content if block.type == "text"
        ).strip()
        # コードフェンス付きで返ってきた場合に備えて剥がす
        if raw.startswith("```"):
            raw = raw.strip("`").removeprefix("json").strip()
        try:
            return json.loads(raw)
        except json.JSONDecodeError as exc:
            last_error = exc
    raise RuntimeError(f"Haiku の応答を JSON として解析できませんでした: {last_error}")


def extract_job(url: str, page_text: str, fetched_at: str) -> JobPosting:
    """ページ本文から JobPosting を抽出する。"""
    data = _call_haiku(page_text)

    job = JobPosting(
        url=url,
        title=data.get("title") or "",
        fetched_at=fetched_at,
        hourly_rate_min_jpy=data.get("hourly_rate_min_jpy"),
        hourly_rate_max_jpy=data.get("hourly_rate_max_jpy"),
        monthly_hours_min=data.get("monthly_hours_min"),
        monthly_hours_max=data.get("monthly_hours_max"),
        fully_remote=data.get("fully_remote"),
        side_job_ok=data.get("side_job_ok"),
        daytime_required=bool(data.get("daytime_required")),
        restriction_text=data.get("restriction_text"),
        deadline=data.get("deadline"),
        applicants=data.get("applicants"),
        hires=data.get("hires"),
        body_text=page_text,
    )
    # None のまま残った項目を unknown として明示する（推測で埋めていない証跡）
    job.unknown_fields = [
        name for name in FIELDS if name != "title" and getattr(job, name) is None
    ]
    return job


if __name__ == "__main__":
    # 手動検証用: boost の Python 案件を抽出し、人工記録と突き合わせる
    from datetime import datetime, timezone, timedelta

    from .fetch import fetch_public_page

    target = "https://crowdworks.jp/public/jobs/13644347"
    fetched_at = datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds")
    job = extract_job(target, fetch_public_page(target), fetched_at)

    print(f"title: {job.title}")
    print(f"時給: {job.hourly_rate_min_jpy}〜{job.hourly_rate_max_jpy} 円（期待 4000〜5000）")
    print(f"月時間: {job.monthly_hours_min}〜{job.monthly_hours_max}（期待 20〜40）")
    print(f"fully_remote: {job.fully_remote}（期待 True）")
    print(f"side_job_ok: {job.side_job_ok}（期待 True）")
    print(f"daytime_required: {job.daytime_required}（期待 False）")
    print(f"deadline: {job.deadline}（期待 2026-12-19）")
    print(f"applicants: {job.applicants} / hires: {job.hires}（期待 298前後 / 3）")
    print(f"restriction_text: {job.restriction_text}（期待 None）")
    print(f"unknown_fields: {job.unknown_fields}")
