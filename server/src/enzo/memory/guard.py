"""Memory never keeps secrets (spec §6.2): passwords, API keys, one-time codes, card numbers,
government IDs. A fact that looks like one is refused before it is written anywhere.

The check errs on the side of refusing: a memory that is wrongly refused can be reworded ("uses a
password manager"); a secret that is wrongly kept would sit in the database and Memory.md.
"""

import re

_LABELS = (
    r"\b(password|passcode|passphrase|pin|otp|one[- ]time (?:code|password)|verification code|"
    r"security code|2fa code|cvv|cvc|api key|secret key|access token|recovery code)s?\b"
)
_SEPARATOR = r"\s*(?:is|was|:|=|-)\s*"
_SECRET_WORDS = re.compile(_LABELS + _SEPARATOR + r"\S+", re.IGNORECASE)
#: The same label and separator, found in text that still has its Markdown marks ("**PIN**: 1",
#: "`password = x`"): marks may sit around the separator, and the value stops before a closing
#: mark so the mark stays. The value's parts and the marks between them never overlap, so a long
#: run of marks costs one pass, not one per mark (it took minutes on a long input).
_LABELLED = re.compile(
    "(" + _LABELS + r"[*_`~]*" + _SEPARATOR + r"[*_`~]*)[^\s`*_~]+(?:[*_~]+[^\s`*_~]+)*",
    re.IGNORECASE,
)
#: Markdown emphasis and code marks, which can sit between a label and its value ("**PIN**: 1").
_MARKUP = re.compile(r"[*_`~]")
# Shapes of keys and tokens providers issue, by their published prefixes.
KEY_SHAPES = re.compile(
    r"\b(?:sk-[A-Za-z0-9_-]{16,}|sk_(?:live|test)_[A-Za-z0-9]{16,}|xai-[A-Za-z0-9]{16,}|"
    r"gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|AKIA[0-9A-Z]{16}|"
    r"AIza[0-9A-Za-z_-]{30,}|xox[abprs]-[A-Za-z0-9-]{10,}|tvly-[A-Za-z0-9-]{16,}|"
    r"AQ\.[A-Za-z0-9_-]{20,}|ya29\.[A-Za-z0-9_-]{20,}|1//[A-Za-z0-9_-]{30,}|"  # Google
    r"GOCSPX-[A-Za-z0-9_-]{20,}|"  # Google
    r"gsk_[A-Za-z0-9]{20,}|hf_[A-Za-z0-9]{30,})"  # Groq, Hugging Face
    r"|\b\d{6,12}:[A-Za-z0-9_-]{30,}"  # a Telegram bot token
    r"|eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"  # a JSON web token
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----"
)
# A long run of letters and digits mixed, like a generated key, with no spaces.
_TOKEN = re.compile(r"(?<![\w/.-])(?=[A-Za-z0-9_-]*\d)(?=[A-Za-z0-9_-]*[A-Za-z])[A-Za-z0-9_-]{32,}")
_SSN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_DIGITS = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")


def secret_reason(text: str) -> str | None:
    """Why ``text`` must not be kept, or None when it is fine."""
    if KEY_SHAPES.search(text) or _TOKEN.search(text):
        return "it looks like a key or token"
    if _SECRET_WORDS.search(text) or _SECRET_WORDS.search(_MARKUP.sub("", text)):
        return "it looks like a password or code"
    if _SSN.search(text):
        return "it looks like a government ID number"
    for match in _DIGITS.finditer(text):
        if _luhn(re.sub(r"\D", "", match.group())):
            return "it looks like a card number"
    return None


HIDDEN = "[hidden]"


def hide_secrets(text: str) -> str:
    """``text`` with every secret value replaced by ``[hidden]``, the label kept.

    The same shapes memory refuses (``secret_reason``): a value after a label ("password: x",
    "**PIN** = 1", "my api key is x"), key and token shapes, government IDs and card numbers. Used
    where text leaves Enzo for people to keep (an exported chat); the words around stay as they are.
    """
    text = _LABELLED.sub(lambda m: m.group(1) + HIDDEN, text)
    text = KEY_SHAPES.sub(HIDDEN, text)
    text = _TOKEN.sub(HIDDEN, text)
    text = _SSN.sub(HIDDEN, text)
    return _DIGITS.sub(lambda m: HIDDEN if _luhn(re.sub(r"\D", "", m.group())) else m.group(), text)


def _luhn(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        n = int(ch)
        if i % 2:
            n = n * 2 - 9 if n > 4 else n * 2  # the Luhn rule: double, then add the digits
        total += n
    return total % 10 == 0
