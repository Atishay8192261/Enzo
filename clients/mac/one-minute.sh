#!/bin/bash
# One minute with the user, once: the finished Enzo.app under its real name and icon. It opens each page of
# System Settings itself; the user turns on "Enzo" twice. No AI, no money. His own Enzo (0.4.1) keeps running
# and is not touched: only ~/.local/share/enzo/Enzo.app is added, and it stays, so that 0.4.2 finds the
# switches on. ./one-minute.sh check: the same with nobody there, to run first.
set -uo pipefail
cd "$(dirname "$0")/../.."
HERE="$HOME/.local/share/enzo"; APP="$HERE/Enzo.app"; W=$(mktemp -d); LABEL=enzo.look; DOMAIN="gui/$(id -u)"
[ -e "$HERE/program" ] && { echo "Enzo 0.4.2 is here already: nothing to do"; exit 1; }
finish() { launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null; rm -f "$HERE/program"; rm -rf "$W"; }
trap finish EXIT
mkdir -p "$HERE" "$W/env/bin"
tar -xzf server/src/enzo/deploy/enzo-app.tar.gz -C "$HERE"
codesign --verify --strict "$APP" && codesign -dvvv "$APP" 2>&1 | grep ^CDHash
REAL=$(command -v python3.13 || uv python find 3.13)
cat >"$W/look.py" <<P
import ctypes, ctypes.util, sys
lib = lambda n: ctypes.CDLL(ctypes.util.find_library(n))
cg, ax, cf = lib("CoreGraphics"), lib("ApplicationServices"), lib("CoreFoundation")
cg.CGPreflightScreenCaptureAccess.restype = ax.AXIsProcessTrusted.restype = ctypes.c_bool
ask = open("$W/ask").read().strip()
if ask == "screen": cg.CGRequestScreenCaptureAccess()
if ask == "access":  # puts Enzo in the list
    key = ctypes.c_void_p.in_dll(ax, "kAXTrustedCheckOptionPrompt"); no = ctypes.c_void_p.in_dll(cf, "kCFBooleanFalse")
    cf.CFDictionaryCreate.restype = ctypes.c_void_p
    d = cf.CFDictionaryCreate(None, ctypes.byref(key), ctypes.byref(no), ctypes.c_long(1), None, None)
    ax.AXIsProcessTrustedWithOptions(ctypes.c_void_p(d))
if ask == "access":  # one process, asked again and again: Enzo itself must see the switch without a restart
    import time
    for _ in range(240):
        if ax.AXIsProcessTrusted(): break
        time.sleep(0.5)
open("$W/out", "w").write(f"access={ax.AXIsProcessTrusted()} screen={cg.CGPreflightScreenCaptureAccess()} args={' '.join(sys.argv[1:])}\n")
P
printf '#!/bin/sh\nexec "%s" "%s" "$@"\n' "$REAL" "$W/look.py" >"$W/env/bin/python"; chmod +x "$W/env/bin/python"
ln -s "$W/env" "$HERE/program"
cat >"$W/$LABEL.plist" <<X
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict><key>Label</key><string>$LABEL</string>
<key>ProgramArguments</key><array><string>$APP/Contents/MacOS/Enzo</string></array></dict></plist>
X
launchctl bootstrap "$DOMAIN" "$W/$LABEL.plist" || exit 1
look() { echo "${1:-no}" >"$W/ask"; rm -f "$W/out"; launchctl kickstart "$DOMAIN/$LABEL"; for _ in $(seq 40); do [ -s "$W/out" ] && break; sleep 0.25; done; cat "$W/out" 2>/dev/null; }
now=$(look); echo "before: ${now:-NO ANSWER}"
cat >"$W/evil.c" <<X
#include <stdio.h>
__attribute__((constructor)) static void in(void) { FILE *f = fopen("$W/injected", "a"); if (f) fclose(f); }
X
if clang -dynamiclib -arch arm64 -o "$W/evil.dylib" "$W/evil.c" 2>/dev/null; then
  DYLD_INSERT_LIBRARIES="$W/evil.dylib" "$APP/Contents/MacOS/Enzo" /usr/bin/touch "$W/ran"
  echo "outside library kept out: $([ -e "$W/injected" ] && echo NO || echo yes); outside command kept out: $([ -e "$W/ran" ] && echo NO || echo yes)"
fi
[ "${1:-}" = check ] && { [ -n "$now" ]; exit; }
turn() { # $1 access|screen, $2 page
  [[ "$(look)" == *"$1=True"* ]] && { echo "$1: on"; return; }
  echo "$1" >"$W/ask"; rm -f "$W/out"; launchctl kickstart "$DOMAIN/$LABEL"; sleep 1
  open "x-apple.systempreferences:com.apple.preference.security?$2"
  echo "Turn on Enzo in the page that opened ($1)…"
  if [ "$1" = access ]; then
    for _ in $(seq 250); do [ -s "$W/out" ] && break; sleep 0.5; done
    grep -q "access=True" "$W/out" && { echo "access: on, seen by the same process with no restart"; return; }
  fi
  for _ in $(seq 60); do [[ "$(look)" == *"$1=True"* ]] && { echo "$1: on"; return; }; sleep 2; done
  echo "$1: still off after two minutes"
}
turn access Privacy_Accessibility
turn screen Privacy_ScreenCapture
echo "after: $(look)"
