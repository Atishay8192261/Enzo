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
#: A label, as people also say it: "the wifi password for home is …", "PIN for my card is …".
_WORD = (
    r"\b(?:password|passcode|passphrase|pin(?: code)?|cvv|cvc|security code|api key|secret key|"
    r"access token|recovery code)s?\b"
)
#: What may follow "the password for the gym is" without being the password.
_NOT_A_VALUE = (
    r"(?!(?:lost|wrong|old|new|changed|unknown|saved|weak|strong|forgotten|expired|the same|"
    r"different|missing|needed|required|secret|private|safe|not|in|on|at|with)\b)"
)
#: Secrets said in a sentence: (what comes before the value, kept; then the value) and why.
_SAID = tuple(
    (re.compile(pattern, re.IGNORECASE), why)
    for pattern, why in (
        # "… for home is sunflower99"; without a digit only as the last word: "… is tigerlily."
        (
            rf"({_WORD}(?!\s+manager)(?:[ \t]+[^\s:=]+){{1,6}}?\s*(?:\bis|\bwas|:|=)\s*)"
            rf"(?:(?=\S*\d)\S+|{_NOT_A_VALUE}\S+(?=\s*$))",
            "it looks like a password or code",
        ),
        (rf"({_WORD}\s+)(?=\S*\d)\S{{3,}}", "it looks like a password or code"),  # "CVV 123"
        (
            r"(\bcode\b[^.\n]{0,40}\b(?:text|sms|e-?mail|authenticator|log-?in|sign-?in)\b"
            r"[^.\n\d]{0,20}(?:\bis|\bwas|:|=)\s*)\d{4,8}\b",
            "it looks like a password or code",
        ),
        (
            r"(\b(?:recovery|seed|backup) (?:phrase|words)\b\s*(?:is|are|:|=)\s*)"
            r"\S+(?:\s+\S+){3,}",
            "it looks like a password or code",
        ),
        (
            r"(\b(?:ssn|social(?: security)?(?: number| no\.?)?)\b\D{0,15})"
            r"\d{3}[ -]?\d{2}[ -]?\d{4}\b",
            "it looks like a government ID number",
        ),
        (
            r"(\b(?:passport|driv(?:er|ing)(?:['\u2019]?s)? licen[cs]e|national id(?:entity)?|"
            r"identity card|id card|national insurance|tax(?:payer)? id|green card|aadhaar)\b"
            r"(?:\s+(?:card|number|no\.?|#))*\s*(?:is|was|:|=|#)?\s*)"
            r"(?!\d{4}-\d\d-\d\d)(?=[A-Z0-9-]*\d{4})[A-Z0-9][A-Z0-9-]{5,}\b",
            "it looks like a government ID number",
        ),
    )
)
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
    plain = _MARKUP.sub("", text)
    for said, why in _SAID:
        if said.search(plain):
            return why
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
    for said, _why in _SAID:
        text = said.sub(lambda m: m.group(1) + HIDDEN, text)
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
