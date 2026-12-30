#!/bin/bash
# The whole thing on a real Mac with nobody at it, no AI and no money. Test branch only, on GitHub's Macs:
# it turns the two switches on by itself, which only works there.
set -uo pipefail
PY="$HOME/.local/share/uv/tools/enzo-agent/bin/python"; APP="$HOME/.local/share/enzo/Enzo.app"; bad=0
say() { echo "RESULT $1: $2"; [ "$2" = yes ] || bad=1; }
is() { "$@" >/dev/null 2>&1 && echo yes || echo NO; }
up() { for _ in $(seq "${1:-30}"); do curl -fs localhost:8787/healthz >/dev/null && return 0; sleep 1; done; return 1; }
gw() { pgrep -f 'enzo.cli serve --service' | xargs; }
open_app() { "$PY" -c 'from enzo import cli
with cli._gateway(): pass'; }
sw_vers -productVersion
"$PY" -c 'from enzo.deploy import stay_on; stay_on.ensure(); stay_on.tell()'
say "the first app turns it on" "$(is up 60)"
ps -o pid,ppid,command -p "$(pgrep -f 'Enzo.app/Contents/MacOS/Enzo' | head -1),$(gw | tr ' ' ',')"
say "launchd starts the app, the app starts Enzo" "$([ "$(ps -o ppid= -p "$(gw)" | xargs)" = "$(pgrep -f 'Enzo.app/Contents/MacOS/Enzo')" ] && echo yes || echo NO)"
launchctl print "gui/$(id -u)/enzo.gateway" | grep -E '^\s(state|program|runs) ='
grep -v '^$' <(ps eww -p "$(gw)" | tr ' ' '\n' | grep -E '^(PATH|HOME|SSH_AUTH_SOCK|LANG|ENZO_[A-Z]*)=' | sed 's/^/  /')
enzo doctor | grep -E 'Desktop|lways|vault'
say "both switches are asked for Enzo, by name" "$([ "$(enzo doctor | grep -c 'turn on Enzo (not')" = 2 ] && echo yes || echo NO)"
codesign -dr - "$APP" 2>/dev/null | sed -n 's/^.*designated => //p' > /tmp/req.txt; csreq -r /tmp/req.txt -b /tmp/req.bin
hex=$(xxd -p /tmp/req.bin | tr -d '\n'); before=$(gw)
for s in kTCCServiceAccessibility kTCCServiceScreenCapture; do
  sudo sqlite3 "/Library/Application Support/com.apple.TCC/TCC.db" "INSERT OR REPLACE INTO access (service,client,client_type,auth_value,auth_reason,auth_version,csreq,indirect_object_identifier_type,indirect_object_identifier,flags) VALUES('$s','dev.atie.enzo',0,2,4,1,X'$hex',0,'UNUSED',0);"
done; sudo pkill tccd; sleep 2
on() { [ "$(enzo doctor | grep -c 'allowed (Enzo)')" = 2 ]; }
say "Screen Recording turned on: seen at once, with no restart" "$(enzo doctor | grep -q 'Screen Recording: allowed (Enzo)' && echo yes || echo NO)"
enzo doctor | grep -E 'Desktop'; say "still the same Enzo" "$([ "$(gw)" = "$before" ] && echo yes || echo NO)"
kill -9 "$(gw)"; sleep 2; say "after a crash it is back by itself" "$(is up 40)"; say "one Enzo, not two" "$([ "$(gw | wc -w | xargs)" = 1 ] && echo yes || echo NO)"
"$(dirname "$0")/picture.sh"
first=$(codesign -dvvv "$APP" 2>&1 | grep ^CDHash)
uv tool install --python 3.13 -q --force "$1"; enzo stop; open_app
say "after a new install the app is the same" "$([ "$first" = "$(codesign -dvvv "$APP" 2>&1 | grep ^CDHash)" ] && echo yes || echo NO)"
say "and both switches still count" "$(is on)"
enzo stop; sleep 13; say "enzo stop: it stays closed" "$(curl -fs localhost:8787/healthz >/dev/null && echo NO || echo yes)"
open_app; say "and comes back when Enzo is opened" "$(is up 5)"
rm -rf "$APP"; enzo stop; SECONDS=0; open_app; echo "mended in $SECONDS s"; say "with the app deleted, opening Enzo mends it" "$(is test -x "$APP/Contents/MacOS/Enzo")"
enzo service remove; say "removed: nothing is left running or set to start" "$([ -z "$(gw)" ] && [ ! -e "$APP" ] && [ ! -e "$HOME/Library/LaunchAgents/enzo.gateway.plist" ] && echo yes || echo NO)"
"$PY" -c 'from enzo.deploy import stay_on; print("on again?", stay_on.ensure())'
exit $bad
