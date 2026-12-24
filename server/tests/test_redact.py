"""Key shapes the security review found unredacted, and a slow pattern (review, lows)."""

import time

import pytest

from enzo.memory.guard import HIDDEN, hide_secrets, secret_reason
from enzo.redact import REDACTED, redact

# Made-up values in each provider's published shape.
SHAPES = [
    "ya29.a0AfH6SMBx3abcdefghijklmnopqrstuvwxyz0123",  # Google access token
    "1//0gLmNoPqRsTuVwXyZaBcDeFgHiJkLmNoPqRsTuV",  # Google refresh token
    "GOCSPX-AbCdEfGhIjKlMnOpQrStUvWxYz12",  # Google client secret
    "AQ.Ab8RN6AbCdEfGhIjKlMnOpQrStUvWxYz0123456789_-abc",  # Google's newer API keys
    "gsk_AbCdEfGhIjKlMnOpQrStUvWxYz0123456789",  # Groq
    "hf_AbCdEfGhIjKlMnOpQrStUvWxYz0123456789",  # Hugging Face
]


@pytest.mark.parametrize("key", SHAPES)
def test_provider_key_shapes_are_redacted_and_refused(key: str) -> None:
    assert key not in redact(f"the error said {key} was wrong")
    assert REDACTED in redact(f"the error said {key} was wrong")
    assert key not in hide_secrets(f"saved {key} here")
    assert secret_reason(f"my token {key}") == "it looks like a key or token"


@pytest.mark.parametrize("header", ["x-api-key", "X-Goog-Api-Key", "api-key"])
def test_an_api_key_header_is_redacted(header: str) -> None:
    out = redact(f"{header}: abcd1234efgh\nnext line")
    assert out == f"{header}: {REDACTED}\nnext line"


def test_a_long_run_of_marks_after_a_label_is_quick() -> None:
    text = "password: " + "*" * 200_000
    started = time.monotonic()
    hide_secrets(text)
    assert time.monotonic() - started < 2  # took minutes before


@pytest.mark.parametrize(
    ("text", "hidden"),
    [
        ("password: hunter22", f"password: {HIDDEN}"),
        ("**PIN**: 1234", f"**PIN**: {HIDDEN}"),
        ("`pin = 12*34`", f"`pin = {HIDDEN}`"),
        ("pin: **12_34**", f"pin: **{HIDDEN}**"),
    ],
)
def test_labelled_values_still_hide_with_their_marks_kept(text: str, hidden: str) -> None:
    assert hide_secrets(text) == hidden
