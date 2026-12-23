import ctypes, os, subprocess, tempfile, time, pathlib
lib = ctypes.CDLL(None, use_errno=True); c = lib.sandbox_check
c.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int]; c.restype = ctypes.c_int
d = pathlib.Path(tempfile.mkdtemp()).resolve(); (d / "own").mkdir(); (d / "own/x").write_text("x"); (d / "secret").write_text("x")
prof = f'(version 1)(allow default)(deny file-read-data (subpath "{d}"))(allow file-read-data (subpath "{d}/own"))(deny file-read-data (literal "/private/var/enzo-box/abc"))(deny mach-lookup (global-name "com.enzo.box.abc"))'
p = subprocess.Popen(["/usr/bin/sandbox-exec", "-p", prof, "/bin/sleep", "20"]); time.sleep(1)
print("cat denied:", subprocess.run(["/usr/bin/sandbox-exec", "-p", prof, "/bin/cat", str(d / "secret")], capture_output=True, text=True).stderr.strip())
for name, pid in (("boxed", p.pid), ("me", os.getpid()), ("init", 1)):
    print(name, "sandboxed at all:", c(pid, None, 0))
    for path in ("/private/var/enzo-box/abc", "/private/var/enzo-no-box", str(d / "secret"), str(d), str(d / "own"), str(d / "own/x"), "/etc/hosts"):
        out = []
        for flag in (0, 0x40000000):
            ctypes.set_errno(0); r = c(pid, b"file-read-data", 1 | flag, ctypes.c_char_p(path.encode())); out.append((r, ctypes.get_errno()))
        print("  ", path[-30:], out)
    for g in ("com.enzo.box.abc", "com.enzo.box.zzz"):
        print("   mach", g, [(c(pid, b"mach-lookup", 2 | f, ctypes.c_char_p(g.encode())), ctypes.get_errno()) for f in (0, 0x40000000)])
n = lib.proc_listallpids(None, 0); buf = (ctypes.c_int * (n + 256))(); got = lib.proc_listallpids(buf, ctypes.sizeof(buf)); print("pids", n, got, p.pid in list(buf[:got]))
print("tmp", os.confstr(65537)); p.kill()
