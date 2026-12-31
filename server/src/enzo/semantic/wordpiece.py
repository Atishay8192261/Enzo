"""Text to the search model's numbers: BERT's uncased WordPiece, the one tokenizer Enzo runs.

all-MiniLM-L6-v2 reads what ``tokenizer.json`` describes: clean the text, split it at spaces,
punctuation and Chinese characters, drop accents and capitals, then cut each word into the longest
pieces the model's vocabulary holds. The ``tokenizers`` package does this too, but brings Hugging
Face's download client with it (about 8 MB to download and 30 MB on disk), which Enzo never uses.
``tests/semantic/test_wordpiece.py`` compares the two, character by character.
"""

import json
import re
import unicodedata
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path

#: A word longer than this is one unknown piece (``max_input_chars_per_word``).
MAX_WORD = 100
#: The characters BERT treats as words of their own (Chinese, and the kanji of Japanese).
_CJK = (
    r"\u4e00-\u9fff\u3400-\u4dbf\U00020000-\U0002a6df\U0002a700-\U0002b73f\U0002b740-\U0002b81f"
    r"\U0002b920-\U0002ceaf\uf900-\ufaff\U0002f800-\U0002fa1f"
)
_ALONE = re.compile(f"([{_CJK}])")


@lru_cache(maxsize=4096)
def _clean(char: str) -> str:
    """One character as the model sees it: "" for what it never sees (controls, private use,
    accents), with spaces around what stands alone (punctuation)."""
    category = unicodedata.category(char)
    if char in "\t\n\r" or category[0] == "Z":
        return " "
    if category in ("Cc", "Cf", "Co", "Mn") or char == "\ufffd":
        return ""
    if category[0] == "P" or (char.isascii() and category[0] == "S"):
        return f" {char} "
    return char.lower()


class WordPiece:
    def __init__(self, vocabulary: dict[str, int], *, max_tokens: int) -> None:
        self._ids = vocabulary
        self._start, self._end = vocabulary["[CLS]"], vocabulary["[SEP]"]
        self._unknown, self.pad = vocabulary["[UNK]"], vocabulary["[PAD]"]
        self._longest = max(map(len, vocabulary))
        self._room = max_tokens - 2  # the start and end marks

    @classmethod
    def from_file(cls, path: Path, *, max_tokens: int) -> "WordPiece":
        """From a ``tokenizer.json`` (its hash is checked before this reads it)."""
        model = json.loads(path.read_text(encoding="utf-8"))["model"]
        return cls(model["vocab"], max_tokens=max_tokens)

    def encode(self, text: str) -> list[int]:
        """The text's piece numbers between the start and end marks, cut to what the model reads."""
        pieces: list[int] = []
        for word in self._words(text):
            pieces += self._pieces(word)
            if len(pieces) >= self._room:
                break
        return [self._start, *pieces[: self._room], self._end]

    def encode_batch(self, texts: Sequence[str]) -> tuple[list[list[int]], list[list[int]]]:
        """Each text's numbers, all padded to the longest, and which of them are real (1) or
        padding (0)."""
        rows = [self.encode(text) for text in texts]
        width = max(map(len, rows))
        return (
            [row + [self.pad] * (width - len(row)) for row in rows],
            [[1] * len(row) + [0] * (width - len(row)) for row in rows],
        )

    @staticmethod
    def _words(text: str) -> list[str]:
        apart = unicodedata.normalize("NFD", _ALONE.sub(r" \1 ", text))
        return "".join(map(_clean, apart)).split()

    def _pieces(self, word: str) -> list[int]:
        """The longest known piece at the start, then of what is left (``##`` marks a piece that
        goes on). One unknown when any of it is not known."""
        if len(word) > MAX_WORD:
            return [self._unknown]
        found: list[int] = []
        start = 0
        while start < len(word):
            prefix = "##" if start else ""
            for end in range(min(len(word), start + self._longest), start, -1):
                piece = self._ids.get(prefix + word[start:end])
                if piece is not None:
                    break
            else:
                return [self._unknown]
            found.append(piece)
            start = end
        return found
