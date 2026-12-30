#!/bin/bash
# Proves on a real Mac, with no AI and no money, that switches given to a small app reach the Python it
# starts, and outlive an update. Leaves the user's own Enzo alone (another name, label and folder).
#
#   ./prove.sh check   nobody needed: who macOS holds responsible, with the app and without it
#   ./prove.sh ask     needs a person: opens both Settings pages; turn on "EnzoProof" in each
#   ./prove.sh after   nobody needed: the switches count, and still do after an "update"
#   ./prove.sh clean   removes everything it made
set -euo pipefail
cd "$(dirname "$0")"
HERE="$HOME/Library/Application Support/EnzoProof"
APP="$HERE/EnzoProof.app"
LABEL=enzo.proof
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
DOMAIN="gui/$(id -u)"

build() { # $1: where. The same source must give the same bytes: that is what the switches hold on to
  rm -rf "$1" && mkdir -p "$1/Contents/MacOS"
  clang -O2 -arch arm64 -mmacosx-version-min=14.0 -Wl,-no_uuid -o "$1/Contents/MacOS/EnzoProof" enzo.c
  cat >"$1/Contents/Info.plist" <<X
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>enzo.proof</string>
<key>CFBundleName</key><string>EnzoProof</string>
<key>CFBundleExecutable</key><string>EnzoProof</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleVersion</key><string>1</string>
<key>LSUIElement</key><true/>
</dict></plist>
X
  codesign --force --sign - --identifier enzo.proof "$1" 2>/dev/null
}
hash_of() { codesign -dvvv "$1" 2>&1 | sed -n 's/^CDHash=//p'; }

pythons() { # two different Pythons: the second plays an update that brings a new one
  for v in 3.13 3.12; do uv python find --managed-python "$v" 2>/dev/null || { uv python install -q "$v" && uv python find --managed-python "$v"; }; done
}

run() { # $1: what to say of it, $2: ask or look, then the command launchd starts
  local what=$1 mode=$2; shift 2
  local out="$HERE/out.txt" args="" a
  for a in "$@" "$HERE/look.py" "$mode"; do args+="<string>$a</string>"; done
  rm -f "$out"
  cat >"$PLIST" <<X
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict><key>Label</key><string>$LABEL</string>
<key>ProgramArguments</key><array>$args</array>
<key>RunAtLoad</key><true/><key>StandardOutPath</key><string>$out</string>
<key>StandardErrorPath</key><string>$out</string></dict></plist>
X
  launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true
  for _ in 1 2 3 4 5; do launchctl bootstrap "$DOMAIN" "$PLIST" 2>/dev/null && break; sleep 1; done
  for _ in $(seq 40); do grep -q '^end' "$out" 2>/dev/null && break; sleep 0.25; done
  echo "$what: $(grep -v '^end' "$out" 2>/dev/null | tr '\n' ' ' || echo 'NO ANSWER')"
}

setup() {
  mkdir -p "$HERE" "$(dirname "$PLIST")"
  [ -d "$APP" ] || build "$APP"
  cat >"$HERE/look.py" <<'P'
import ctypes, ctypes.util, os, sys
lib = lambda n: ctypes.CDLL(ctypes.util.find_library(n))
system, cg, ax = lib("System"), lib("CoreGraphics"), lib("ApplicationServices")
name = ctypes.create_string_buffer(4096)
who = system.responsibility_get_pid_responsible_for_pid(os.getpid())
system.proc_pidpath(who, name, 4096)
print("responsible=" + os.path.basename(name.value.decode()))
cg.CGPreflightScreenCaptureAccess.restype = ax.AXIsProcessTrusted.restype = ctypes.c_bool
if sys.argv[1] == "ask":
    cg.CGRequestScreenCaptureAccess()
print("screen_recording=" + ("on" if cg.CGPreflightScreenCaptureAccess() else "off"))
print("accessibility=" + ("on" if ax.AXIsProcessTrusted() else "off"))
print("python=" + sys.version.split()[0])
print("end", flush=True)
P
}

case "${1:-check}" in
check)
  setup
  P1=$(pythons | sed -n 1p)
  sw_vers -productVersion
  run "with the app" look "$APP/Contents/MacOS/EnzoProof" "$P1"
  run "without it  " look "$P1"
  build "$HERE/again.app"
  echo "built twice, same identity: $([ "$(hash_of "$APP")" = "$(hash_of "$HERE/again.app")" ] && echo yes || echo NO) ($(hash_of "$APP"))"
  rm -rf "$HERE/again.app"
  ;;
ask)
  setup
  P1=$(pythons | sed -n 1p)
  run "asked without the app" ask "$P1" # is a bare Python listed at all? If it is, no app is needed
  run "asked with the app   " ask "$APP/Contents/MacOS/EnzoProof" "$P1"
  open "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture"
  echo "First say which of these two names the page lists: python3.13, EnzoProof."
  echo "Turn on EnzoProof under Screen & System Audio Recording. Then run: open 'x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility'"
  echo "and add it there with + ($APP), if it is not listed. Then: ./prove.sh after"
  ;;
after)
  setup
  all=$(pythons); P1=$(echo "$all" | sed -n 1p); P2=$(echo "$all" | sed -n 2p)
  run "switches on   " look "$APP/Contents/MacOS/EnzoProof" "$P1"
  run "after an update" look "$APP/Contents/MacOS/EnzoProof" "$P2"
  run "without the app" look "$P1"
  ;;
clean)
  launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true
  tccutil reset ScreenCapture enzo.proof >/dev/null 2>&1 || true
  tccutil reset Accessibility enzo.proof >/dev/null 2>&1 || true
  rm -rf "$HERE" "$PLIST"
  echo "removed"
  ;;
*) echo "usage: $0 check|ask|after|clean" >&2; exit 2 ;;
esac
