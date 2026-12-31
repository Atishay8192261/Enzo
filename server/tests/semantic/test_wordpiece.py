"""Enzo's WordPiece gives the search model exactly the numbers the ``tokenizers`` package did, so
every stored vector still fits (ADR 0030). Compared on a small vocabulary in CI, and on the real
one when ``ENZO_TEST_MODEL_DIR`` is set."""

import json
import os
import random
import unicodedata
from pathlib import Path

import pytest
from tokenizers import Tokenizer

from enzo.semantic.wordpiece import WordPiece

SPECIAL = {"[PAD]": 0, "[UNK]": 100, "[CLS]": 101, "[SEP]": 102, "[MASK]": 103}
WORDS = (
    *("the", "seat", "aisle", "prefer", "wash", "un", "cafe", "tokyo"),
    *("##s", "##ed", "##able", "##ing", "##ash"),
)
#: Letters, accents, capitals with odd lower cases, several scripts, punctuation, emoji, controls.
CHARS = (
    "abcxyzABC éèñÅßİΣςσ 0123 .,!?$+<=>^`|~'\"-—…“”  \t\n\r\0\u00a0\u200b\u200d\ufeff\ufffd\ue000"
    "中文字日本語かなカナ한국어Русскийالعربيةहिन्दीไทย😀🤔🥰👩🏽🇺🇸ﬁ№①½²\u0301\uf900\ua000"
)
MAX = 32


def config(vocabulary: dict[str, int]) -> str:
    """What the model's own ``tokenizer.json`` says, with another vocabulary."""
    return json.dumps(
        {
            "version": "1.0",
            "added_tokens": [],
            "normalizer": {
                "type": "BertNormalizer",
                "clean_text": True,
                "handle_chinese_chars": True,
                "strip_accents": None,
                "lowercase": True,
            },
            "pre_tokenizer": {"type": "BertPreTokenizer"},
            "post_processor": {
                "type": "TemplateProcessing",
                "single": [
                    {"SpecialToken": {"id": "[CLS]", "type_id": 0}},
                    {"Sequence": {"id": "A", "type_id": 0}},
                    {"SpecialToken": {"id": "[SEP]", "type_id": 0}},
                ],
                "pair": [],
                "special_tokens": {
                    t: {"id": t, "ids": [vocabulary[t]], "tokens": [t]} for t in ("[CLS]", "[SEP]")
                },
            },
            "model": {
                "type": "WordPiece",
                "unk_token": "[UNK]",
                "continuing_subword_prefix": "##",
                "max_input_chars_per_word": 100,
                "vocab": vocabulary,
            },
        }
    )


@pytest.fixture
def both(tmp_path: Path) -> tuple[Tokenizer, WordPiece]:
    if models := os.environ.get("ENZO_TEST_MODEL_DIR"):
        file = Path(models) / "all-MiniLM-L6-v2" / "tokenizer.json"
    else:
        # Every character here is also a word and a piece: a wrong split shows in the numbers.
        pieces = [p for c in sorted({*CHARS.lower()}) if c.strip() for p in (c, f"##{c}")]
        words = dict.fromkeys([*WORDS, *pieces])
        file = tmp_path / "tokenizer.json"
        vocabulary = SPECIAL | {word: 200 + i for i, word in enumerate(words)}
        file.write_text(config(vocabulary), encoding="utf-8")
    theirs = Tokenizer.from_file(str(file))
    theirs.enable_truncation(max_length=MAX)
    theirs.enable_padding(pad_id=0, pad_token="[PAD]")
    return theirs, WordPiece.from_file(file, max_tokens=MAX)


def test_the_same_numbers_for_every_kind_of_text(both: tuple[Tokenizer, WordPiece]) -> None:
    theirs, ours = both
    draw = random.Random(7)  # noqa: S311 - test texts, not secrets
    texts = ["", "   ", "Prefers the aisle SEAT, washed.", "Café in 東京!", "a" * 100, "a" * 101]
    texts += ["".join(draw.choices(CHARS, k=draw.randint(0, 80))) for _ in range(3000)]
    for text in texts:
        assert ours.encode(text) == theirs.encode(text).ids, ascii(text)


def test_the_same_numbers_for_every_character_old_enough_for_both(
    both: tuple[Tokenizer, WordPiece],
) -> None:
    """The package's tables stop at an older Unicode: a character added since (or not given out
    yet) can differ, and only there."""
    theirs, ours = both
    old = unicodedata.ucd_3_2_0
    for code in range(0x110000):
        char = chr(code)
        category = old.category(char)
        if category in ("Cs", "Cn") or category != unicodedata.category(char):
            continue
        text = f"a{char}b"
        assert ours.encode(text) == theirs.encode(text).ids, hex(code)


def test_a_batch_is_cut_and_padded_the_same(both: tuple[Tokenizer, WordPiece]) -> None:
    theirs, ours = both
    texts = ["the seat", "wash " * 100, "", "unwashable, the aisle"]
    ids, mask = ours.encode_batch(texts)
    expected = theirs.encode_batch(texts)
    assert ids == [e.ids for e in expected]
    assert mask == [e.attention_mask for e in expected]
    assert {len(row) for row in ids} == {MAX}


def test_a_mark_written_in_a_text_is_text(both: tuple[Tokenizer, WordPiece]) -> None:
    """Unlike the package, "[SEP]" typed by someone never becomes the model's own end mark."""
    _, ours = both
    assert ours.encode("a [SEP] b").count(SPECIAL["[SEP]"]) == 1
