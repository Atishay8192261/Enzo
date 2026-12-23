import json, os, pathlib, signal, subprocess, sys, tempfile, time
sys.path.insert(0, "src")
from enzo.boxes import keeper, mac
K = keeper.__file__; MAC = sys.platform == "darwin"
print(os.uname(), "landlock", keeper.landlock_version(), flush=True)
real = pathlib.Path.home().resolve()
home = real / "probe-home"; ws = home / "Enzo"; secret = home / ".ssh"
for d in (ws, secret): d.mkdir(parents=True, exist_ok=True)
(secret / "id_test").write_text("FAKE-KEY\n")
box = pathlib.Path(tempfile.mkdtemp(dir=home)).resolve(); mark = f"/private/var/enzo-box-{box.name}"
def entries(root, hidden):
    out = []
    def walk(d):
        if d in hidden: return
        if not any(h.startswith(d.rstrip("/") + "/") for h in hidden): out.append(d); return
        for e in os.scandir(d):
            if not e.is_symlink(): walk(e.path)
    walk(root); return out
tools = [str(pathlib.Path(p).parent) for p in os.environ["PATH"].split(":") if p.startswith(str(real))] + [str(pathlib.Path(sys.executable).resolve().parents[1])]
def job(cmd, network):
    j = dict(argv=["/bin/sh", "-c", cmd], cwd=str(ws), network=network, box=True, mark=mark,
             env={"PATH": os.environ["PATH"], "HOME": str(home), "TMPDIR": str(box)})
    if MAC: j["profile"] = mac.profile(hide=[str(real), "/private/tmp", "/private/var/folders", "/Volumes"], read=tools, write=[str(ws), str(box)], never=[], network=network, mark=mark)
    else: j |= dict(read=entries("/", {str(real), "/tmp", f"/run/user/{os.getuid()}"}) + tools + [str(ws), str(box)], write=[str(ws), str(box), "/dev/null", "/dev/zero", "/dev/tty"])
    return (json.dumps(j) + "\n").encode()
def start(cmd, network=False):
    p = subprocess.Popen([sys.executable, "-I", "-S", K], stdin=-1, stdout=-1, stderr=subprocess.STDOUT)
    p.stdin.write(job(cmd, network)); p.stdin.flush(); return p
def go(cmd, network=False):
    a = time.perf_counter(); p = start(cmd, network); out = p.stdout.read().decode(errors="replace").strip()
    return p.wait(), out[-400:], round((time.perf_counter() - a) * 1000)
srv = subprocess.Popen([sys.executable, "-m", "http.server", "18999", "--bind", "127.0.0.1", "-d", str(ws)], stdout=-3, stderr=-3); time.sleep(1)
C = ["echo hi; exit 3", "cat ~/.ssh/id_test", "echo x > ~/out", "echo ok > ~/Enzo/f && cat ~/Enzo/f && echo t > $TMPDIR/t && cat $TMPDIR/t", "echo x > /tmp/enzo-probe",
 "curl -sS -m 5 http://127.0.0.1:18999/f", "git --version; python3 -c 'import ssl,sqlite3,tempfile;print(tempfile.gettempdir())'; node -e 'console.log(1+1)'; date; id -un; ls ~ | head -3",
 "git init -q p && cd p && git -c user.name=a -c user.email=a@b commit -q --allow-empty -m x && git log --oneline | wc -l", "printf '#include <stdio.h>\\nint main(){puts(\"cc\");}' > a.c && cc a.c -o a && ./a",
 f"kill -9 {os.getpid()} ; kill -9 $PPID; echo survived", "ps aux | wc -l", "sudo -n id"]
if MAC: C += ["open -a Calculator; echo $?", "osascript -e 'tell application \"Finder\" to get name of home'", "launchctl submit -l enzo.probe -- /bin/sleep 5; echo $?; launchctl list | head -3", "security find-generic-password -a x 2>&1", "pbpaste | wc -c", "sips --version", "ls /Users; ls ~/..", "echo hi | textutil -stdin -convert html -stdout | head -c 60", "sandbox-exec -p '(version 1)(allow default)' cat ~/.ssh/id_test", "swift --version 2>&1 | tail -1"]
else: C += ["systemd-run --user --wait id", "docker ps", "unshare -r id", "cat /proc/%d/environ | head -c 20" % os.getpid(), "mount -t tmpfs x /mnt"]
for c in C: print(repr(c[:90]), "->", go(c), flush=True)
print("NETWORK ON")
for c in ["curl -sS -m 9 -o /dev/null -w '%{http_code}' https://pypi.org/simple/", "curl -sS -m 5 http://127.0.0.1:18999/f", "python3 -c \"import urllib.request as u;print(u.urlopen('https://pypi.org/simple/pip/').status)\"", "gh --version | head -1; gh api rate_limit 2>&1 | head -c 90", "git ls-remote https://github.com/octocat/Hello-World HEAD", "pip download --no-deps -q -d $TMPDIR six 2>&1 | tail -2; ls $TMPDIR", "cd $TMPDIR && npm_config_cache=$TMPDIR/npm npm view left-pad version 2>&1 | tail -2", "docker ps 2>&1 | tail -1"]:
    print(repr(c[:90]), "->", go(c, True), flush=True)
def left(): return subprocess.run(["pgrep", "-f", "sleep 99[0-9]"], capture_output=True, text=True).stdout.split()
esc = "env -i /bin/sleep 991 & (/bin/sh -c '/bin/sleep 992 &' &) ; python3 -c \"import os;os.fork() or (os.setsid(),os.fork() and os._exit(0),os.execve('/bin/sleep',['sleep','993'],{}))\"; "
print("escape then finish:", go(esc + "echo done"), "left:", left(), flush=True)
p = start(esc + "sleep 994"); time.sleep(2); print("running:", len(left())); p.stdin.close(); print("lifeline closed ->", p.wait(), "left:", left(), flush=True)
p = start(esc + "sleep 994"); time.sleep(2); p.kill(); p.wait(); time.sleep(.5); print("keeper killed -9, left:", left(), "found by mark:" , keeper.marked(mark) if MAC else "n/a"); subprocess.run(["pkill", "-9", "-f", "sleep 99"])
p = start("while :; do (sleep 995 &) ; done"); time.sleep(1.5); a = time.perf_counter(); p.stdin.close(); print("fork storm stopped ->", p.wait(), round(time.perf_counter() - a, 2), "s left:", len(left()), flush=True); subprocess.run(["pkill", "-9", "-f", "sleep 99"])
t = sorted(go("true")[2] for _ in range(40)); print("start+stop ms p50", t[20], "p95", t[37])
srv.kill()
host = "import subprocess,sys,time;sys.path.insert(0,'src')\nimport asyncio\nfrom pathlib import Path\nfrom enzo.tools.shell import run\nasyncio.run(run('sleep 996', Path(%r), 600))" % str(ws)
h = subprocess.Popen([sys.executable, "-c", host]); time.sleep(4); h.send_signal(signal.SIGKILL); h.wait(); time.sleep(1); print("TODAY: Enzo kill -9, command left:", left()); subprocess.run(["pkill", "-9", "-f", "sleep 99"])
