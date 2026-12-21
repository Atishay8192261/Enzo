"""Tool checks for the one hard boundary code can see: face recognition (spec §12.6, ADR 0105).

A refusal here is final: no approval lifts it. Only what is named is checked (a library, a site);
Enzo does not guess from text whether a task is about identifying a person.
"""

import re
from urllib.parse import urlsplit

#: What the user and the brain are told.
FACE_REFUSAL = "Enzo doesn't build face-recognition templates to identify people (a hard boundary)."

#: Packages and files that build face templates. ``dlib`` alone is a general library, so only
#: its face-recognition model files are named. Written with ``-`` or ``_`` alike.
FACE_LIBRARIES = (
    "face_recognition",
    "deepface",
    "insightface",
    "facenet",
    "facenet_pytorch",
    "compreface",
    "dlib_face_recognition_resnet_model",
    "shape_predictor_68_face_landmarks",
    "cv2.face",
)

#: Face search engines that identify people from a photo. A subdomain counts.
FACE_SEARCH_SITES = ("pimeyes.com", "facecheck.id", "search4faces.com", "findclone.ru", "lenso.ai")

_LIB = "(?:" + "|".join(re.escape(n).replace("_", "[-_]") for n in FACE_LIBRARIES) + r")(?![\w])"
_INSTALLER = r"\b(?:pip3?|pipx|uv|conda|mamba|poetry|npm|pnpm|yarn|apt(?:-get)?|brew)\b"
_INSTALLS = re.compile(rf"{_INSTALLER}[^\n;&|]*\b(?:install|add)\b[^\n;&|]*(?<![\w]){_LIB}", re.I)
_RUNS = re.compile(
    rf"(?:\b(?:import|from)|\s-m)\s+['\"]?{_LIB}|(?:^|[;&|(]\s*){_LIB}|\bcv2\.face\b|"
    r"dlib_face_recognition_resnet_model|shape_predictor_68_face_landmarks",
    re.I,
)


def installs_or_runs_face_library(command: str) -> bool:
    """True when a shell command installs, imports or runs one of ``FACE_LIBRARIES``."""
    return bool(_INSTALLS.search(command) or _RUNS.search(command))


def is_face_search_site(address: str) -> bool:
    """True when a URL (or a bare site) is on one of ``FACE_SEARCH_SITES``, subdomains included."""
    raw = address.strip()
    host = (urlsplit(raw if "://" in raw else f"//{raw}").hostname or "").rstrip(".").lower()
    return any(host == s or host.endswith(f".{s}") for s in FACE_SEARCH_SITES)
