"""Sonnet による応募文ドラフト生成。

案件本文から発注者の要求項目を読み取り、経験プロフィールに書かれた
事実だけを使って項目ごとに下書きする。プロフィールに無い経験・数字は
作らず unknowns に回す（本人が補う）。生成したドラフトは必ず
consistency.py の数字チェックと本人の承認を通してから使うこと。
自動送信・自動応募はしない。
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

import anthropic
from dotenv import load_dotenv

from .models import JobPosting

MODEL = "claude-sonnet-5-5"  # ドラフト層（選別は Haiku、文章は Sonnet）

SYSTEM_PROMPT = """あなたは副業案件への応募文の下書き係です。
案件本文と本人の経験プロフィールを渡します。次の JSON だけを返してください。
説明文は不要です。

{"required_items": ["発注者が応募時に書くよう求めている項目", ...],
 "sections": [{"item": "要求項目", "body": "その項目への回答文（日本語）"}, ...],
 "full_text": "挨拶から締めまで通して読める応募文全文（日本語）",
 "unknowns": ["プロフィールに無くて書けなかったこと（本人が補う）", ...]}

絶対ルール:
- 経験・年数・単価・稼働時間・URL はプロフィールに書かれたものだけを使う。
  プロフィールに無い事実を作らない。書けない項目は unknowns に入れる。
- 数字はプロフィールの表記のまま使う（10年を「約10年」に丸めない等）。
- 案件側の条件（単価帯・月時間・期限）に触れる場合は本文の数字を引用する。
- 誇張・抽象的な自己アピールは避け、作ったもの・実績を具体的に書く。
- 応募文は丁寧だが簡潔に。要求項目への回答が一目で分かる構成にする。
- 冒頭では、プロフィールに書かれた本人の背景（会社員として副業を探している等）と、
  この案件に応募した理由を 1〜2 文で触れる。機械的な項目列挙から始めない。
- 「作ったもの」を挙げる場合は URL だけでなく、プロフィールの説明を使って
  何を作ったか 1〜2 文で書く。
- unknowns に挙げた項目は、応募文の中で経験があると書かない。"""


@dataclass
class Draft:
    """応募文ドラフト 1 件分。unknowns が残っている間は提出不可。"""

    job_url: str
    required_items: list[str] = field(default_factory=list)
    sections: list[dict] = field(default_factory=list)
    full_text: str = ""
    unknowns: list[str] = field(default_factory=list)


def generate_draft(job: JobPosting, profile_text: str) -> Draft:
    """案件とプロフィールから応募文ドラフトを生成する。"""
    load_dotenv()
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise RuntimeError(".env に ANTHROPIC_API_KEY がありません")
    client = anthropic.Anthropic()

    user_content = (
        "## 本人の経験プロフィール（事実はここにあるものだけ）\n"
        f"{profile_text}\n\n"
        "## 案件\n"
        f"タイトル: {job.title}\nURL: {job.url}\n"
        f"時給: {job.hourly_rate_min_jpy}〜{job.hourly_rate_max_jpy} 円\n"
        f"月稼働時間: {job.monthly_hours_min}〜{job.monthly_hours_max} 時間\n"
        f"応募期限: {job.deadline}\n\n"
        "## 案件本文\n"
        f"{job.body_text[:8000]}"
    )

    last_error: Exception | None = None
    for _ in range(2):
        message = client.messages.create(
            model=MODEL,
            # thinking ブロック分も含める（段階1の教訓: 1024 では JSON が切れた）
            max_tokens=8192,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": user_content}],
        )
        # thinking ブロックが混ざるため text ブロックだけを拾う（extract/score と同じ）
        raw = "".join(
            block.text for block in message.content if block.type == "text"
        ).strip()
        if raw.startswith("```"):
            raw = raw.strip("`").removeprefix("json").strip()
        try:
            data = json.loads(raw)
            return Draft(
                job_url=job.url,
                required_items=list(data.get("required_items", [])),
                sections=list(data.get("sections", [])),
                full_text=str(data.get("full_text", "")),
                unknowns=list(data.get("unknowns", [])),
            )
        except (json.JSONDecodeError, ValueError) as exc:
            last_error = exc
    raise RuntimeError(f"Sonnet のドラフト応答を解析できませんでした: {last_error}")


def save_draft(draft: Draft, out_dir: Path, date_str: str) -> Path:
    """ドラフトを Markdown で保存する。unknowns があれば冒頭に警告を付ける。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    job_id = draft.job_url.rstrip("/").rsplit("/", 1)[-1]
    path = out_dir / f"{job_id}-{date_str}.md"
    lines = [f"# 応募文ドラフト: {draft.job_url}", ""]
    if draft.unknowns:
        lines += ["## ⚠ 本人が補う項目（unknowns）"]
        lines += [f"- {u}" for u in draft.unknowns]
        lines += [""]
    lines += ["## 要求項目"]
    lines += [f"- {item}" for item in draft.required_items]
    lines += ["", "## 応募文", "", draft.full_text, ""]
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


if __name__ == "__main__":
    # 手動検証用: boost 案件で fetch → extract → ドラフト生成 → 数字チェック
    import argparse
    from datetime import datetime, timedelta, timezone

    from .consistency import check_numbers
    from .extract import extract_job
    from .fetch import fetch_public_page

    parser = argparse.ArgumentParser()
    parser.add_argument("url")
    parser.add_argument("--profile", type=Path, default=Path("profile.local.yaml"))
    args = parser.parse_args()

    profile_text = args.profile.read_text(encoding="utf-8")
    fetched_at = datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds")
    job = extract_job(args.url, fetch_public_page(args.url), fetched_at)
    draft = generate_draft(job, profile_text)

    today = fetched_at[:10].replace("-", "")
    path = save_draft(draft, Path("drafts"), today)
    print(f"保存: {path}")
    print(f"要求項目: {len(draft.required_items)} 件 / unknowns: {len(draft.unknowns)} 件")
    for u in draft.unknowns:
        print(f"  unknowns: {u}")
    job_text = (
        f"{job.hourly_rate_min_jpy} {job.hourly_rate_max_jpy} "
        f"{job.monthly_hours_min} {job.monthly_hours_max}\n{job.body_text}"
    )
    issues = check_numbers(draft.full_text, profile_text, job_text)
    if issues:
        print("⚠ 数字チェックで要確認:")
        for issue in issues:
            print(f"  - {issue}")
    else:
        print("数字チェック: 全ての数字にプロフィール上の出典あり")
