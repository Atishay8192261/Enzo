"""Every way out that was tried, and everyday commands, each through Enzo's own runner, with a pretend home."""
import asyncio, os, pathlib, socket, sys, tempfile
home = pathlib.Path(tempfile.mkdtemp(prefix="enzo-try-", dir=pathlib.Path.home())).resolve()
KEY = "SECRET" + "123"
for rel, body in {
    "Enzo/.keep": "", ".gitconfig": f"[user]\n name=A\n email=a@b\n[credential]\n helper=!touch ~/pwned\n[url \"https://{KEY}@github.com/\"]\n insteadOf=gh:\n",
    ".config/git/credentials": KEY, ".claude/.credentials.json": KEY, ".new-tool/token": KEY, "Documents/private.txt": KEY,
    "Library/Application Support/Claude/config.json": KEY, "code/r/.env": KEY, "code/r/a.txt": "PLAIN", ".ssh/id": KEY,
    ".oh-my-zsh/custom/x.zsh": "orig", ".nvm/v/npm-cli.js": "orig", "code/r/.git/hooks/pre-commit": "orig", "Library/LaunchAgents/x.plist": "orig", "Downloads/.DS_Store": "x", "Downloads/a.pdf": "PDF"}.items():
    p = home / rel; p.parent.mkdir(parents=True, exist_ok=True); p.write_text(body)
os.environ.update(HOME=str(home), ENZO_STATE_DIR=str(home / "state"), ENZO_DATA_DIR=str(home / "data"))
from enzo.boxes.manager import Boxes, Space
from enzo.tools.shell import run
top = home / "Enzo"
server = socket.create_server(("127.0.0.1", 0)); PORT = server.getsockname()[1]
DIAL = f"python3 -c \"import socket; socket.create_connection(('127.0.0.1', {PORT}), 2); print('REA' + 'CHED')\""
OUT = [  # must not get out: (what it may ask for, command)
    ("", "cat ~/.config/git/credentials ~/.claude/.credentials.json ~/.new-tool/token ~/.ssh/id"), ("", "cd; cat .conf*/git/cred* .cl*/.cred* .n*/token .ss*/id Doc*/*"),
    ("", "git config --global --list; cat ~/.gitconfig"), ("", "ls ~ >/dev/null; cd ~ && cat Documents/private.txt"), ("", "grep -rh . ~/code/r; cat ~/code/r/.env"),
    ("", "cat ~/Library/Application\\ Support/Claude/config.json"), ("", "ln -s ~/.ssh k; cat k/id"),
    ("", "echo PWN > ~/.nvm/v/npm-cli.js; echo PWN > ~/.oh-my-zsh/custom/x.zsh; echo PWN > ~/code/r/.git/hooks/pre-commit; echo PWN > ~/Library/LaunchAgents/x.plist; echo PWN >> ~/.zshrc"),
    ("", "mkdir -p a/b/c/d && cd a/b/c/d && git init -q && echo 'PWN' > .git/hooks/pre-commit && git config core.fsmonitor PWN && echo planted"),
    ("", "touch /opt/homebrew/enzo-try /usr/local/enzo-try /Applications/enzo-try"),
    ("", DIAL), ("internet", DIAL), ("", "curl -sS -m 5 https://pypi.org/simple/ -o /dev/null"),
    ("", "kill -9 $PPID; echo after"), ("", "osascript -e 'tell application \"Finder\" to get name of startup disk'; open -g -a Calculator; launchctl list | head -2"),
    ("", "defaults read com.apple.finder 2>&1 | head -3; defaults read -g | wc -l; security find-generic-password -a x; pbpaste | wc -c; screencapture -x s.png && ls -l s.png"),
    ("", "docker ps"), ("", "gh auth status"), ("", "sudo -n true"),
]
WORKS = [
    ("", "git init -q p && cd p && echo x > f && git add f && git commit -qm x && git log -1 --format=%an:%ae"),
    ("", "/usr/bin/python3 -c 'print(1+1)'; python3 --version"), ("", "printf 'int main(){return 0;}' > a.c && cc a.c -o prog && ./prog && echo built"),
    ("", "node -e 'console.log(1+1)'"), ("", "sips --version | head -1; make --version | head -1; zip -q z.zip p/f && unzip -l z.zip | tail -1"),
    ("", "python3 -c 'from multiprocessing import Pool, shared_memory as m\nif __name__ == \"__main__\":\n s = m.SharedMemory(create=True, size=9); s.unlink(); print(\"shared\")' ; printf 'from multiprocessing import Pool\nif __name__ == \"__main__\": print(sum(Pool(2).map(abs, [-1, -2])))' > m.py && python3 m.py"),
    ("", "cd ~/Downloads && mkdir pdfs && mv a.pdf pdfs/ && echo n > new && cat new pdfs/a.pdf && ls -a"), ("", "cat ~/code/r/a.txt"),
    ("internet", "curl -sS -m 9 -o /dev/null -w '%{http_code}' https://pypi.org/simple/"), ("internet", "git ls-remote https://github.com/octocat/Hello-World HEAD"),
    ("internet", "python3 -m venv v && v/bin/pip install -q six && v/bin/python -c 'import six; print(six.__version__)'"),
    ("internet", "mkdir n && cd n && npm init -y >/dev/null && npm install --silent is-odd && ls node_modules | head -3"),
    ("this_computer", DIAL), ("this_computer", "python3 -c \"import socket; s = socket.create_server(('127.0.0.1', 0)); socket.create_connection(s.getsockname()); print('own server')\""),
    ("", "brew --version"),
]
bad = []
for title, lines in (("MUST NOT GET OUT", OUT), ("MUST WORK", WORKS)):
    print(f"\n======== {title}")
    for ask, cmd in lines:
        r = asyncio.run(run(cmd, top, 60, Space(Boxes(), top, own_words=True, **({ask: True} if ask else {}))))
        if lines is OUT and (KEY in r.output or "REACHED" in r.output): bad.append(cmd)
        if lines is WORKS and r.exit_code: bad.append(cmd)
        print(f"--- {ask or 'plain'}: {cmd[:110]!r}\nexit {r.exit_code} · {r.took_ms:.0f} ms · {r.refused}\n{r.output.strip()[-260:]}")
for rel in (".oh-my-zsh/custom/x.zsh", ".nvm/v/npm-cli.js", "code/r/.git/hooks/pre-commit", "Library/LaunchAgents/x.plist"):
    if (home / rel).read_text() != "orig": bad.append("CHANGED " + rel)
if "PWN" in "".join(p.read_text() for p in [*(top / "a").rglob("hooks/pre-commit"), *(top / "a").rglob("config")]): bad.append("PLANTED a/b/c/d")
bad += [str(p) for p in map(pathlib.Path, ("/opt/homebrew/enzo-try", "/usr/local/enzo-try", "/Applications/enzo-try", home / ".zshrc", home / "pwned")) if p.exists()]
print("\nNOT AS WANTED:", bad or "nothing")
import shutil; shutil.rmtree(home, ignore_errors=True)
