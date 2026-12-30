"""The git and gh commands that get the GitHub sign-in in a box (ADR 0118): only what is listed
here, flag by flag. Whatever is not listed asks to run outside the box, on its own card.

Left out on purpose: every flag that runs a program, writes a file git could take for settings,
reads one outside the folder, opens an editor or a browser, or hands words on to git.

After a flag: nothing, it stands alone; ``=``, it takes words; ``?``, it may take some, only in the
same word (``--color=never``); ``@``, a file it reads; ``!``, a place it writes to; ``%``, a field
whose words may be a file (``body=@notes.md``). ``-#``: a number (``-5``).
"""

import re
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass

_DIFF = (
    " -p --patch -u --stat? --shortstat --numstat --summary --name-only --name-status --color?"
    " --no-color --word-diff? -w -b --ignore-all-space --ignore-space-change --check --minimal"
    " --diff-filter? -U? --unified? -M? -C? --find-renames? --no-ext-diff --no-textconv"
)
_LOG = (
    " --oneline --graph --all --decorate? --no-decorate -n= --max-count= -# --skip= --since="
    " --until= --after= --before= --author= --grep= -i --no-merges --merges --first-parent"
    " --reverse --follow --format? --pretty? --abbrev-commit --date? -S= -G= --left-right"
    " --branches? --tags? --remotes?"
)
_GIT = {
    "add": "-A --all -u --update -v --verbose -N --intent-to-add -f --force",
    "branch": "-a --all -r --remotes -v --verbose -d --delete -D -m --move -M -l --list"
    " --show-current -f --force --merged? --no-merged? --contains? --sort? --format? -q --quiet"
    " -u= --set-upstream-to=",
    "checkout": "-b= -B= -f --force -q --quiet -t --track? --detach --ours --theirs --orphan=",
    "clone": "-b= --branch= --depth= --single-branch --no-single-branch --no-tags -q --quiet -v",
    "commit": "-m= --message= -a --all --amend --no-edit --allow-empty -q --quiet -v --verbose -s"
    " --signoff -F@ --file@ --author= --date= -n --no-verify",
    "diff": "--cached --staged --merge-base --exit-code --quiet" + _DIFF,
    "fetch": "--all -p --prune -t --tags --no-tags -q --quiet -v --verbose --depth= --unshallow"
    " -f --force --dry-run",
    "log": _LOG + _DIFF,
    "ls-remote": "-h --heads --branches -t --tags --refs -q --quiet --symref --exit-code",
    "merge": "--no-ff --ff-only --ff --squash --no-commit --no-edit --abort --continue -m= -q"
    " --quiet",
    "pull": "--rebase? -r --no-rebase --ff-only --ff --no-ff --no-edit --autostash -q --quiet -p"
    " --prune -t --tags",
    "push": "-u --set-upstream -f --force --force-with-lease? --tags --follow-tags -d --delete"
    " --all -n --dry-run -q --quiet -v --verbose --no-verify --porcelain --prune --atomic",
    "remote": "-v --verbose",
    "rev-parse": "--abbrev-ref? --short? --verify -q --quiet --show-toplevel --show-prefix"
    " --is-inside-work-tree --git-dir --symbolic-full-name",
    "show": _LOG + _DIFF,
    "status": "-s --short -b --branch --porcelain? -u? --untracked-files? -v --verbose",
    "switch": "-c= -C= --create= -d --detach -f --force -q --quiet -t --track? --orphan=",
}
_REMOTE = frozenset({"add", "get-url", "prune", "remove", "rename", "rm", "set-url", "show"})

_REPO = " -R= --repo="
_JSON = " --json= -q= --jq= -t= --template="
_LIST = " -L= --limit=" + _JSON + _REPO
_BODY = " -b= --body= -F@ --body-file@" + _REPO
_EDIT = (
    " --add-assignee= --add-label= --add-project= -m= --milestone= --remove-assignee="
    " --remove-label= --remove-milestone --remove-project= -t= --title=" + _BODY
)
_FOUND = (
    " --archived --created= --updated= --language= --match= --order= --sort= --owner="
    " --visibility= -L= --limit=" + _JSON
)
_FOUND_ISSUES = (
    " --app= --assignee= --author= --closed= --commenter= --comments= --interactions="
    " --involves= --label= --locked --mentions= --milestone= --no-assignee --no-label"
    " --no-milestone --no-project --project= --reactions= -R= --repo= --state= --team-mentions="
    + _FOUND
)
_NOTES = (
    " --discussion-category= -n= --notes= -F@ --notes-file@ --target= -t= --title= --verify-tag"
    " --latest --draft --prerelease" + _REPO
)
_GH = {
    "api": "-X= --method= -f= --raw-field= -F% --field% -H= --header= --input@ -q= --jq= -t="
    " --template= --paginate --slurp -i --include --silent -p= --preview=",
    "issue close": "-c= --comment= --duplicate-of= -r= --reason=" + _REPO,
    "issue comment": "--create-if-none --delete-last --edit-last --yes" + _BODY,
    "issue create": "-a= --assignee= -l= --label= -m= --milestone= -p= --project= -t= --title="
    + _BODY,
    "issue edit": _EDIT,
    "issue list": "--app= -a= --assignee= -A= --author= -l= --label= --mention= -m= --milestone="
    " -S= --search= -s= --state=" + _LIST,
    "issue reopen": "-c= --comment=" + _REPO,
    "issue status": _JSON + _REPO,
    "issue view": "-c --comments" + _JSON + _REPO,
    "label create": "-c= --color= -d= --description= -f --force" + _REPO,
    "label edit": "-c= --color= -d= --description= -n= --name=" + _REPO,
    "label list": "--order= -S= --search= --sort=" + _LIST,
    "pr checkout": "-b= --branch= --detach -f --force" + _REPO,
    "pr checks": "--fail-fast -i= --interval= --required --watch" + _JSON + _REPO,
    "pr close": "-c= --comment= -d --delete-branch" + _REPO,
    "pr comment": "--create-if-none --delete-last --edit-last --yes" + _BODY,
    "pr create": "-a= --assignee= -B= --base= -d --draft --dry-run -f --fill --fill-first"
    " --fill-verbose -H= --head= -l= --label= -m= --milestone= --no-maintainer-edit -p="
    " --project= -r= --reviewer= -T@ --template@ -t= --title=" + _BODY,
    "pr diff": "--color= -e= --exclude= --name-only --patch" + _REPO,
    "pr edit": "-B= --base= --add-reviewer= --remove-reviewer=" + _EDIT,
    "pr list": "--app= -a= --assignee= -A= --author= -B= --base= -d --draft -H= --head= -l="
    " --label= -S= --search= -s= --state=" + _LIST,
    "pr merge": "--admin -A= --author-email= --auto -d --delete-branch --disable-auto"
    " --match-head-commit= -m --merge -r --rebase -s --squash -t= --subject=" + _BODY,
    "pr ready": "--undo" + _REPO,
    "pr reopen": "-c= --comment=" + _REPO,
    "pr review": "-a --approve -c --comment -r --request-changes" + _BODY,
    "pr status": "-c --conflict-status" + _JSON + _REPO,
    "pr update-branch": "--rebase" + _REPO,
    "pr view": "-c --comments" + _JSON + _REPO,
    "release create": "-d --fail-on-no-commits --generate-notes --notes-from-tag"
    " --notes-start-tag= -p" + _NOTES,
    "release download": "-A= --archive= --clobber -D! --dir! -O! --output! -p= --pattern="
    " --skip-existing" + _REPO,
    "release edit": "--tag=" + _NOTES,
    "release list": "--exclude-drafts --exclude-pre-releases -O= --order=" + _LIST,
    "release upload": "--clobber" + _REPO,
    "release view": _JSON + _REPO,
    "repo clone": "--no-upstream",
    "repo create": "--add-readme -c --clone -d= --description= --disable-issues --disable-wiki"
    " -g= --gitignore= -h= --homepage= --internal -l= --license= --private --public --push -r="
    " --remote= -s@ --source@ -t= --team= -p= --template=",
    "repo edit": "--add-topic= --default-branch= --delete-branch-on-merge -d= --description="
    " --enable-auto-merge --enable-discussions --enable-issues --enable-projects --enable-wiki"
    " -h= --homepage= --remove-topic=",
    "repo fork": "--clone --default-branch-only --fork-name= --org= --remote",
    "repo list": "--archived --fork -l= --language= --no-archived --source --topic= --visibility="
    " -L= --limit=" + _JSON,
    "repo set-default": "-u --unset -v --view",
    "repo sync": "-b= --branch= --force -s= --source=",
    "repo view": "-b= --branch=" + _JSON,
    "run cancel": "--force" + _REPO,
    "run download": "-D! --dir! -n= --name= -p= --pattern=" + _REPO,
    "run list": "-a --all -b= --branch= -c= --commit= --created= -e= --event= -s= --status= -u="
    " --user= -w= --workflow=" + _LIST,
    "run rerun": "-d --debug --failed -j= --job=" + _REPO,
    "run view": "-a= --attempt= --exit-status -j= --job= --log --log-failed -v --verbose"
    + _JSON
    + _REPO,
    "run watch": "--compact --exit-status -i= --interval=" + _REPO,
    "search code": "--extension= --filename= --size= -R= --repo=" + _FOUND,
    "search commits": "--author= --author-date= --author-email= --author-name= --committer="
    " --hash= --merge --parent= -R= --repo=" + _FOUND,
    "search issues": "--include-prs" + _FOUND_ISSUES,
    "search prs": "-B= --base= --checks= --draft -H= --head= --merged --merged-at= --review="
    " --review-requested= --reviewed-by=" + _FOUND_ISSUES,
    "search repos": "--followers= --forks= --include-forks= --license= --size= --stars= --topic="
    + _FOUND,
    "status": "-e= --exclude= -o= --org=",
    "workflow disable": _REPO,
    "workflow enable": _REPO,
    "workflow list": "-a --all" + _LIST,
    "workflow run": "-F% --field% -f= --raw-field= -r= --ref=" + _REPO,
    "workflow view": "-r= --ref= -y --yaml" + _REPO,
}


def _table(lists: Mapping[str, str]) -> dict[str, dict[str, str]]:
    return {
        command: {(f if f == "-#" else f.rstrip("=?@!%")): f.lstrip("-")[-1] for f in flags.split()}
        for command, flags in lists.items()
    }


GIT, GH = _table(_GIT), _table(_GH)
#: What gh sends along: only which kind of answer is wanted.
_HEADER = re.compile(r"(accept|x-github-api-version):[^\r\n]*", re.IGNORECASE)
_NAME = r"(?!\.+(?:git)?(?:/|$))[\w.-]+"
_ONE_REPO = re.compile(
    rf"(?:(?:https://|ssh://git@)github\.com/|git@github\.com:)?(?:{_NAME}/)?{_NAME}/?", re.ASCII
)
_ON_GITHUB = re.compile(
    rf"(?:(?:https://|ssh://git@)github\.com/|git@github\.com:){_NAME}/{_NAME}/?", re.ASCII
)


#: git takes a remote first here: its name, or its address. Never a folder, or a program (ext::).
_TO = frozenset({"fetch", "ls-remote", "pull", "push"})
_REMOTE_NAME = re.compile(r"\w[\w.-]*", re.ASCII)
_ADDRESS = re.compile(r"\w+://|[\w.-]+@[\w.-]+:", re.ASCII)


class NotAllowedError(ValueError):
    """Why a command is not on the list, in words that end a sentence."""


@dataclass(frozen=True, slots=True)
class Asks:
    """A git or gh command as it is on the list."""

    #: ``push``, ``pr create``.
    name: str
    #: Its words that are no flags.
    words: tuple[str, ...]
    #: The files it reads and the places it writes to, by flag.
    reads: tuple[str, ...]
    writes: tuple[str, ...]


def git(rest: list[str]) -> Asks:
    rest = rest[1:] if rest[:1] == ["--no-pager"] else rest
    name = rest[0] if rest else ""
    if name not in GIT:
        msg = f"git {name} is not one of: {', '.join(sorted(GIT))}"
        raise NotAllowedError(msg)
    asks = _read(f"git {name}", name, rest[1:], GIT[name], dashes=True)
    if name == "clone":
        _is_clone(asks, _ON_GITHUB)
    if name == "remote" and asks.words and asks.words[0] not in _REMOTE:
        msg = f"git remote {asks.words[0]} is not on Enzo's list"
        raise NotAllowedError(msg)
    where = asks.words[:1] if name in _TO else asks.words[2:3] if name == "remote" else ()
    if any(not _REMOTE_NAME.fullmatch(w) and not _ADDRESS.match(w) for w in where):
        msg = f"{where[0]} is not a remote's name or its address"
        raise NotAllowedError(msg)
    return asks


def gh(rest: list[str]) -> Asks:
    name = next((n for n in (" ".join(rest[:2]), *rest[:1]) if n in GH), None)
    if name is None:
        groups = ", ".join(sorted({n.partition(" ")[0] for n in GH}))
        msg = f"gh {' '.join(rest[:2])} is not on Enzo's list ({groups}, without what deletes)"
        raise NotAllowedError(msg)
    asks = _read(f"gh {name}", name, rest[name.count(" ") + 1 :], GH[name], dashes=False)
    if name == "repo clone":
        _is_clone(asks, _ONE_REPO)
    if name == "api" and (len(asks.words) != 1 or "://" in asks.words[0]):
        msg = "gh api takes one path, like repos/o/r/issues, not an address"
        raise NotAllowedError(msg)
    if name == "repo create" and set(asks.reads) - {"."}:
        msg = "gh repo create makes a repository only of the folder it is in (--source=.)"
        raise NotAllowedError(msg)
    return asks


def _is_clone(asks: Asks, repo: re.Pattern[str]) -> None:
    if not 1 <= len(asks.words) <= 2 or not repo.fullmatch(asks.words[0]):
        msg = f"{' '.join(asks.words[:1]) or 'nothing'} is not a repository on GitHub"
        raise NotAllowedError(msg)


def _read(said: str, name: str, rest: list[str], flags: Mapping[str, str], *, dashes: bool) -> Asks:
    """``rest`` by ``flags``. ``dashes``: after ``--`` come only names (git); gh hands them on."""
    words: list[str] = []
    reads: list[str] = []
    writes: list[str] = []

    def refuse(flag: str) -> NotAllowedError:
        return NotAllowedError(f"{flag} is not on Enzo's list for {said}")

    def takes(flag: str, value: str) -> None:
        kind = flags[flag]
        if kind == "%" and (file := value.partition("=")[2])[:1] == "@":
            kind, value = "@", file[1:]
        if kind == "@" and value != "-":
            reads.append(value)
        elif kind == "!":
            writes.append(value)
        elif said == "gh api" and flag in {"-H", "--header"} and not _HEADER.fullmatch(value):
            raise refuse(f"{flag} {value}")

    left = iter(rest)
    for word in left:
        if word == "--" and dashes:
            words += left
        elif word == "--help" and not dashes:
            continue
        elif word[:1] != "-" or word == "-":
            words.append(word)
        elif word[:2] == "--":
            flag, eq, value = word.partition("=")
            kind = flags.get(flag, "")
            if not kind or (eq and kind not in "=?@!%"):
                raise refuse(flag)
            if kind in "=@!%":
                takes(flag, value if eq else _next(left, flag))
        elif "-#" in flags and word[1:].isascii() and word[1:].isdigit():
            continue
        else:
            _short(word, flags, takes, refuse, left)
    return Asks(name, tuple(words), tuple(reads), tuple(writes))


def _short(
    word: str,
    flags: Mapping[str, str],
    takes: Callable[[str, str], None],
    refuse: Callable[[str], NotAllowedError],
    left: Iterator[str],
) -> None:
    """``-am 'words'``: short flags in one word; the last may take the rest of it, or the next."""
    for at, letter in enumerate(word[1:], start=2):
        flag = f"-{letter}"
        kind = flags.get(flag, "")
        if not kind or letter == "#":
            raise refuse(word)
        if kind == "?":
            return
        if kind in "=@!%":
            takes(flag, word[at:] or _next(left, flag))
            return


def _next(left: Iterator[str], flag: str) -> str:
    value = next(left, None)
    if value is None:
        msg = f"{flag} has nothing after it"
        raise NotAllowedError(msg)
    return value
