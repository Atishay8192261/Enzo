"""Commands that always ask, even after "Approve for this session" (ADR 0049).

A session approval covers the exact same command again. A command that deletes, sends or posts,
pushes, merges, publishes or runs as another user is never covered: each run asks with its text,
and the card says why ("always asks: deletes").

The check reads the words of the command, not how a shell would run it, so it errs towards
asking: any word anywhere that names such a program or step counts (``grep rm notes.txt``
asks every time too). Quoted text that is itself a command (``sh -c "rm x"``) is read the same
way. The user still sees every command's exact text the first time; this only decides whether
a repeat may run without a card.
"""

import shlex
from pathlib import PurePosixPath

_REASONS = {
    "deletes": (
        "rm rmdir unlink shred srm trash trash-put rimraf del truncate dd mkfs wipefs delete "
        "remove destroy purge drop clean -delete --delete --hard"
    ),
    "sends something": (
        "curl wget mail mailx sendmail mutt ssh scp sftp rsync ftp nc ncat netcat telnet gh hub "
        "send send-email post"
    ),
    "pushes": "push",
    "merges": "pull merge",
    "publishes": "publish upload deploy release",
    "runs as another user": "sudo su doas",
}
#: Each word that makes a command always ask, and the reason the card gives.
RISKY_WORDS = {word: why for why, words in _REASONS.items() for word in words.split()}
#: Characters around a word that are shell syntax, not part of the program's name.
_SYNTAX = "`'\"$(){}<>;&|!"
_MAX_DEPTH = 3


def risk(command: str) -> str | None:
    """Why ``command`` always asks ("deletes", "pushes", …), as far as its words show; None:
    it may be approved for the session (ADR 0049)."""
    return _risk(command, 0)


def always_asks(command: str) -> bool:
    return risk(command) is not None


def _risk(command: str, depth: int) -> str | None:
    if depth > _MAX_DEPTH:
        return "too nested to read"
    for word in _words(command):
        # A quoted command (sh -c "rm x") is read as a command too.
        if len(_words(word)) > 1 and (why := _risk(word, depth + 1)):
            return why
        bare = word.strip(_SYNTAX).lower()
        why = RISKY_WORDS.get(PurePosixPath(bare).name) or RISKY_WORDS.get(bare)
        if why:
            return why
    return None


def _words(command: str) -> list[str]:
    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        return list(lexer)
    except ValueError:  # unbalanced quotes: read the plain words
        return command.split()
