"""Commands that always ask, even after "Approve for this session" (ADR 0049).

A session approval covers the exact same command again. A command that deletes, sends or posts,
pushes, merges, publishes or runs as another user is never covered: each run asks with its text.

The check reads the words of the command, not how a shell would run it, so it errs towards
asking: any word anywhere that names such a program or step counts (``grep rm notes.txt``
asks every time too). Quoted text that is itself a command (``sh -c "rm x"``) is read the same
way. The user still sees every command's exact text the first time; this only decides whether
a repeat may run without a card.
"""

import shlex
from pathlib import PurePosixPath

#: Programs and steps that delete, send, post, push, merge, publish or switch user.
RISKY_WORDS = frozenset(
    {
        # deleting
        "rm",
        "rmdir",
        "unlink",
        "shred",
        "srm",
        "trash",
        "trash-put",
        "rimraf",
        "del",
        "truncate",
        "dd",
        "mkfs",
        "wipefs",
        "delete",
        "remove",
        "destroy",
        "purge",
        "drop",
        "clean",
        "-delete",
        "--delete",
        "--hard",
        # sending, posting, reaching other machines
        "curl",
        "wget",
        "mail",
        "mailx",
        "sendmail",
        "mutt",
        "ssh",
        "scp",
        "sftp",
        "rsync",
        "ftp",
        "nc",
        "ncat",
        "netcat",
        "telnet",
        "gh",
        "hub",
        "send",
        "send-email",
        "post",
        # pushing, merging, publishing
        "push",
        "pull",
        "merge",
        "publish",
        "upload",
        "deploy",
        "release",
        # another user's rights
        "sudo",
        "su",
        "doas",
    }
)
#: Characters around a word that are shell syntax, not part of the program's name.
_SYNTAX = "`'\"$(){}<>;&|!"
_MAX_DEPTH = 3


def always_asks(command: str) -> bool:
    """True when ``command`` deletes, sends, posts, pushes, merges, publishes or switches user,
    as far as its words show: such a command asks every time (ADR 0049)."""
    return _risky(command, 0)


def _risky(command: str, depth: int) -> bool:
    if depth > _MAX_DEPTH:
        return True  # nested too deep to read: ask
    for word in _words(command):
        # A quoted command (sh -c "rm x") is read as a command too.
        if len(_words(word)) > 1 and _risky(word, depth + 1):
            return True
        name = PurePosixPath(word.strip(_SYNTAX)).name.lower()
        if name in RISKY_WORDS or word.strip(_SYNTAX).lower() in RISKY_WORDS:
            return True
    return False


def _words(command: str) -> list[str]:
    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        return list(lexer)
    except ValueError:  # unbalanced quotes: read the plain words
        return command.split()
