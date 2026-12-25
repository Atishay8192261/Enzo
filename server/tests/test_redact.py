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


@pytest.mark.parametrize(
    ("text", "hidden"),
    [
        ("The wifi password for home is sunflower99", f"The wifi password for home is {HIDDEN}"),
        ("password for the router is tigerlily", f"password for the router is {HIDDEN}"),
        ("PIN for my card is 4821, chip and all", f"PIN for my card is {HIDDEN} chip and all"),
        ("CVV 123", f"CVV {HIDDEN}"),
        ("The code I got by text is 482913", f"The code I got by text is {HIDDEN}"),
        ("Recovery phrase: apple river stone cat moon", f"Recovery phrase: {HIDDEN}"),
        ("Passport number is X1234567", f"Passport number is {HIDDEN}"),
        ("Driver's licence D1234562", f"Driver's licence {HIDDEN}"),
        ("Social security number 123456789", f"Social security number {HIDDEN}"),
        ("My social is 123 45 6789", f"My social is {HIDDEN}"),
    ],
)
def test_a_secret_said_in_a_sentence_is_refused_and_hidden(text: str, hidden: str) -> None:
    """Spec 6.2: these were kept, in the database and in Memory.md (found 2026-12-23)."""
    assert secret_reason(text) is not None
    assert hide_secrets(text) == hidden


@pytest.mark.parametrize(
    "text",
    [
        "The password for the gym is in the notes app",
        "Password manager for work is 1Password",
        "The PIN for the bank is lost",
        "Forgot the password 3 times",
        "Passport expires in August 2027",
        "Passport expires 2027-08-01",
        "Renew the driver's licence in 2027",
        "Zip code is 95112",
        "Flight TP238 on 4 May",
        "Phone is 408 555 0137",
        "Works on the login code for the text app since 2024",
        "Prefers a PIN over Face ID",
    ],
)
def test_words_about_secrets_that_hold_none_are_kept(text: str) -> None:
    assert secret_reason(text) is None
    assert hide_secrets(text) == text


@pytest.mark.parametrize("text", ["password " * 20_000, "code text " * 20_000, "pin a " * 20_000])
def test_a_long_run_of_labels_is_quick(text: str) -> None:
    started = time.monotonic()
    secret_reason(text)
    hide_secrets(text)
    assert time.monotonic() - started < 5
