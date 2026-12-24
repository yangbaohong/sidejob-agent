"""reply_draft.py の約束句式チェックのテスト（API は呼ばない）。"""

from src.reply_draft import find_commitment_phrases


def test_detects_deadline_commitment():
    assert find_commitment_phrases("来週中に納品します。") == ["納品します"]


def test_detects_multiple_phrases():
    text = "その単価で対応できます。平日の昼間も問題ありません。"
    assert find_commitment_phrases(text) == ["対応できます", "問題ありません"]


def test_deferral_wording_is_clean():
    text = "価格と納期については、確認して改めてご連絡します。"
    assert find_commitment_phrases(text) == []


def test_empty_text_is_clean():
    assert find_commitment_phrases("") == []


def test_contained_phrase_not_double_counted():
    assert find_commitment_phrases("対応可能です。") == ["対応可能です"]
