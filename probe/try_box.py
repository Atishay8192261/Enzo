import asyncio, os, pathlib, sys, tempfile
home = pathlib.Path(tempfile.mkdtemp()).resolve(); (home / "Enzo").mkdir(); (home / ".gitconfig").write_text("[user]\n name=A\n email=a@b\n[credential]\n helper=!touch ~/pwned\n")
os.environ.update(HOME=str(home), ENZO_STATE_DIR=str(home / "state"), ENZO_DATA_DIR=str(home / "data"))
from enzo.boxes.manager import Boxes, Space
from enzo.tools.shell import run
top = home / "Enzo"
for net, cmd in [
    (0, "git init -q p && cd p && echo x > f && git add f && git commit -qm x && git log --oneline | wc -l"),
    (0, "/usr/bin/python3 -c 'print(1+1)'"), (0, "printf 'int main(){return 0;}' > a.c && cc a.c -o a && ./a && echo built"),
    (0, "node -e 'console.log(1+1)'; python3 --version; sips --version | head -1"),
    (1, "curl -sS -m 9 -o /dev/null -w '%{http_code}' https://pypi.org/simple/"),
    (1, "git ls-remote https://github.com/octocat/Hello-World HEAD"),
    (1, "python3 -m venv v && v/bin/pip install -q six && v/bin/python -c 'import six; print(six.__version__)'"),
    (1, "cd p && git config user.name B; echo x >> ~/.gitconfig; printf 'protocol=https\nhost=x.example\n\n' | git credential fill < /dev/null; ls ~"),
    (0, "brew --version"), (0, "docker ps"), (0, "gh auth status"), (0, "security find-generic-password -a x"), (0, "pbpaste | wc -c"),
    (0, "xcrun --find swiftc; make --version | head -1; zip -q z.zip p/f && unzip -l z.zip | tail -1"),
]:
    r = asyncio.run(run(cmd, top, 60, Space(Boxes(), top, bool(net), own_words=True)))
    print(f"--- {cmd[:80]}\nexit {r.exit_code} · {r.took_ms:.0f} ms · refused: {r.refused}\n{r.output.strip()[-300:]}")
print("pwned:", (home / "pwned").exists(), "· gitconfig changed:", "x\n" == (home / ".gitconfig").read_text()[-2:])
