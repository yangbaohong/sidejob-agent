"""ドラフト内の数字と経験プロフィールの一致チェック。

LLM が年数・単価・稼働時間を盛っていないかを機械的に確かめる層。
ドラフトから「数字＋単位」を拾い、プロフィール本文に同じ数字が
存在するかを見る。出典の無い数字は「要確認」として本人へ返す
（自動で直したり消したりはしない）。

既知の漏れ: 単位の無い数字（評価 5.0 など）は対象外。

2026-12-17 段階2第1日の実測で判明した誤検知への対処:
- 案件側の数字（時給帯の上限 5,000 円など）の引用は、プロフィールに
  出典が無くても正当。check_numbers に job_text を渡すと、案件本文・
  構造化フィールドに出てくる数字も出典として認める。
- 「1件」「1人」のような汎用的な数え方は経験の申告ではないため除外。
"""

from __future__ import annotations

import re

# 年 / 円 / 時間 / h（時間表記）/ 件 / 人 を対象にする
_NUMBER_RE = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*(年|円|時間|h|件|人)")


def _normalize(num: str) -> str:
    """カンマと末尾の .0 を落として比較しやすくする。"""
    num = num.replace(",", "")
    if num.endswith(".0"):
        num = num[:-2]
    return num


def extract_numbers(text: str) -> list[tuple[str, str]]:
    """(数字, 単位) のリストを出現順・重複なしで返す。"""
    seen: set[tuple[str, str]] = set()
    result: list[tuple[str, str]] = []
    for num, unit in _NUMBER_RE.findall(text):
        pair = (_normalize(num), unit)
        if pair not in seen:
            seen.add(pair)
            result.append(pair)
    return result


# 経験の申告ではない汎用的な数え方（「まず1件から」「1人で進める」等）
_GENERIC_COUNTS = {("1", "件"), ("1", "人")}


def _numbers_in(text: str) -> set[str]:
    return {_normalize(n) for n in re.findall(r"\d[\d,]*(?:\.\d+)?", text)}


def check_numbers(
    draft_text: str, profile_text: str, job_text: str = ""
) -> list[str]:
    """ドラフトの数字のうち、出典が無いものを返す。

    出典として認めるのは (1) プロフィール内の数字、(2) job_text
    （案件本文＋時給帯・月時間などの構造化フィールド）内の数字。
    (2) は「募集要項の時給4,000〜5,000円の範囲内です」のような
    案件条件の引用を誤検知しないため。単位までは一致を求めない
    （プロフィールは YAML で単位表記が揺れるため）。

    注意: 案件の時給帯内なら、希望単価を帯の上限で書いてもここでは
    止まらない。それは捏造ではなく本人の意思決定なので、承認時に見る。
    """
    allowed = _numbers_in(profile_text) | _numbers_in(job_text)
    issues: list[str] = []
    for num, unit in extract_numbers(draft_text):
        if (num, unit) in _GENERIC_COUNTS:
            continue
        if num not in allowed:
            issues.append(f"「{num}{unit}」の出典がプロフィールにありません")
    return issues
