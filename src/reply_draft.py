"""発注者メッセージへの返信ドラフト生成。

返信文そのものより「約束に当たる箇所」を本人に明示することが本体。
価格・期限・範囲・稼働時間に触れる文は commitment_points に摘出し、
本人が確認するまで送信しない（自動返信は禁止）。

注意: 実クライアントの非公開情報を外部 LLM に渡す前に、許可と
範囲を確認すること。演習は自作の仮メッセージで行う。
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

MODEL = "claude-sonnet-5-5"  # ドラフト層

SYSTEM_PROMPT = """あなたは副業案件の発注者メッセージへの返信下書き係です。
発注者のメッセージと本人の経験プロフィールを渡します。次の JSON だけを
返してください。説明文は不要です。

{"reply_text": "返信ドラフト全文（日本語）",
 "commitment_points": ["価格・期限・範囲・稼働時間など、約束に当たる箇所と、
   本人が確認すべき点", ...],
 "unknowns": ["プロフィールに無くて答えられなかったこと", ...]}

絶対ルール:
- 価格・納期・対応範囲・稼働時間を新たに約束する文を書かない。
  触れる必要がある場合は「確認して改めてご連絡します」の形にし、
  その箇所を commitment_points に必ず載せる。
- 経験・数字はプロフィールにあるものだけを使う。無ければ unknowns へ。
- 丁寧だが簡潔に。質問には項目ごとに対応する。"""


@dataclass
class ReplyDraft:
    """返信ドラフト。commitment_points の確認が終わるまで送信不可。"""

    reply_text: str = ""
    commitment_points: list[str] = field(default_factory=list)
    unknowns: list[str] = field(default_factory=list)


# 返信本文に現れたら要確認とする約束句式。検出は警告であり、
# 文脈上問題ない場合もある（最終判断は本人）。プロンプト側の禁止と
# 二重に掛けることで、モデルが約束文を書いても送信前に気づける。
COMMITMENT_PHRASES = (
    "納品します",
    "納品いたします",
    "対応できます",
    "対応可能です",
    "可能です",
    "お受けします",
    "お引き受けします",
    "までに完了",
    "円で対応",
    "円でお受け",
    "問題ありません",
    "大丈夫です",
)


def find_commitment_phrases(reply_text: str) -> list[str]:
    """返信本文中の約束句式を、出現順・重複なしで返す。"""
    found: list[str] = []
    for phrase in COMMITMENT_PHRASES:
        if phrase not in reply_text:
            continue
        # 「対応可能です」の中の「可能です」のような包含関係は長い方だけ残す
        if any(phrase in longer for longer in found):
            continue
        found = [p for p in found if p not in phrase]
        found.append(phrase)
    return found


def generate_reply(client_message: str, profile_text: str) -> ReplyDraft:
    """発注者メッセージへの返信ドラフトと約束箇所リストを生成する。"""
    # SDK は生成時にだけ読む。約束句式チェックとテストは SDK なしで動く。
    import anthropic
    from dotenv import load_dotenv

    load_dotenv()
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise RuntimeError(".env に ANTHROPIC_API_KEY がありません")
    client = anthropic.Anthropic()

    user_content = (
        "## 本人の経験プロフィール（事実はここにあるものだけ）\n"
        f"{profile_text}\n\n"
        "## 発注者のメッセージ\n"
        f"{client_message}"
    )

    last_error: Exception | None = None
    for _ in range(2):
        message = client.messages.create(
            model=MODEL,
            max_tokens=8192,  # thinking ブロック分を含む
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": user_content}],
        )
        raw = "".join(
            block.text for block in message.content if block.type == "text"
        ).strip()
        if raw.startswith("```"):
            raw = raw.strip("`").removeprefix("json").strip()
        try:
            data = json.loads(raw)
            return ReplyDraft(
                reply_text=str(data.get("reply_text", "")),
                commitment_points=list(data.get("commitment_points", [])),
                unknowns=list(data.get("unknowns", [])),
            )
        except (json.JSONDecodeError, ValueError) as exc:
            last_error = exc
    raise RuntimeError(f"Sonnet の返信応答を解析できませんでした: {last_error}")


def save_reply(draft: ReplyDraft, client_message: str, out_dir: Path) -> Path:
    """返信ドラフトと確認事項を Markdown で保存する（送信はしない）。"""
    from datetime import datetime, timedelta, timezone

    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone(timedelta(hours=9))).strftime("%Y%m%d-%H%M%S")
    path = out_dir / f"reply-{stamp}.md"
    lines = [
        "# 返信ドラフト（未送信・本人確認待ち）",
        "",
        "## 発注者メッセージ",
        "",
        client_message.strip(),
        "",
        "## 返信ドラフト",
        "",
        draft.reply_text,
        "",
        "## 要確認の約束点（commitment_points）",
        "",
    ]
    lines += [f"- {p}" for p in draft.commitment_points] or ["- なし"]
    lines += ["", "## unknowns", ""]
    lines += [f"- {u}" for u in draft.unknowns] or ["- なし"]
    phrases = find_commitment_phrases(draft.reply_text)
    lines += ["", "## 約束句式チェック", ""]
    if phrases:
        lines += [f"- ⚠ 「{p}」が本文にあります。約束になっていないか確認" for p in phrases]
    else:
        lines += ["- 約束句式は検出されませんでした"]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


if __name__ == "__main__":
    # 手動検証用: 仮の発注者メッセージ（テキストファイル）から返信ドラフト生成。
    # 例: uv run python -m src.reply_draft samples/reply-case1.txt
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("message_file", type=Path, help="発注者メッセージのテキストファイル")
    parser.add_argument("--profile", type=Path, default=Path("profile.local.yaml"))
    args = parser.parse_args()

    client_message = args.message_file.read_text(encoding="utf-8")
    profile_text = args.profile.read_text(encoding="utf-8")
    draft = generate_reply(client_message, profile_text)
    path = save_reply(draft, client_message, Path("drafts"))

    print(f"保存: {path}")
    print(f"要確認の約束点: {len(draft.commitment_points)} 件 / unknowns: {len(draft.unknowns)} 件")
    for p in draft.commitment_points:
        print(f"  約束点: {p}")
    for u in draft.unknowns:
        print(f"  unknowns: {u}")
    phrases = find_commitment_phrases(draft.reply_text)
    if phrases:
        print("⚠ 本文に約束句式があります（送信前に必ず確認）:")
        for p in phrases:
            print(f"  - 「{p}」")
    else:
        print("約束句式チェック: 検出なし")
