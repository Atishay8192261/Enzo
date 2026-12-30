#!/bin/bash
# On a real Mac with nobody at it: the built Enzo.app starts only Enzo, and takes nothing from outside.
# Test branch only. $1: the folder that holds Enzo.app
set -uo pipefail
APP="$(cd "$1" && pwd)/Enzo.app/Contents/MacOS/Enzo"
W=$(mktemp -d); HERE="$HOME/.local/share/enzo"; bad=0
say() { echo "$1: $2"; [ "$2" = yes ] || bad=1; }
mkdir -p "$W/env/bin" "$HERE"
cat >"$W/env/bin/python" <<X
#!/bin/sh
{ echo "args: \$*"; echo "cwd: \$(pwd)"; env | grep -vE '^(PWD|SHLVL|_)=' | sort; } > "$W/seen"
X
chmod +x "$W/env/bin/python"; ln -sfn "$W/env" "$HERE/program"
cat >"$W/evil.c" <<X
#include <stdio.h>
__attribute__((constructor)) static void in(void) { FILE *f = fopen("$W/injected", "a"); if (f) fclose(f); }
X
clang -dynamiclib -arch arm64 -arch arm64e -o "$W/evil.dylib" "$W/evil.c" 2>/dev/null || clang -dynamiclib -arch arm64 -o "$W/evil.dylib" "$W/evil.c"
codesign -f -s - "$W/evil.dylib" 2>/dev/null
cp -R "$1/Enzo.app" "$W/Soft.app"; codesign --force --sign - "$W/Soft.app" 2>/dev/null # the same app, not hardened
attack() { rm -f "$W/injected" "$W/seen"; (cd "$W" && DYLD_INSERT_LIBRARIES="$W/evil.dylib" DYLD_LIBRARY_PATH="$W" \
  PYTHONPATH="$W" PYTHONSTARTUP="$W/x.py" PYTHONHOME="$W" PATH="$W:$PATH" HOME="$W" ENZO_DATA_DIR="$W" "$@"); echo "  exit $?"; }
attack "$W/Soft.app/Contents/MacOS/Enzo"; say "control: without hardening the library does load" "$([ -e "$W/injected" ] && echo yes || echo NO)"
attack "$APP" /bin/sh -c "touch $W/ran"
say "DYLD_ variables are ignored" "$([ -e "$W/injected" ] && echo NO || echo yes)"
say "a command given to it does not run" "$([ -e "$W/ran" ] && echo NO || echo yes)"
say "it starts only Enzo" "$(grep -qx 'args: -I -m enzo.cli serve --service' "$W/seen" && echo yes || echo NO)"
say "no variable from outside gets through" "$(grep -qE "$W|PYTHON|DYLD|ENZO" "$W/seen" && echo NO || echo yes)"
sed 's/^/  /' "$W/seen"
codesign -dvv "$1/Enzo.app" 2>&1 | grep -E 'flags|Signature'
rm "$HERE/program"; "$APP"; say "Enzo removed: it ends quietly" "$([ $? = 0 ] && echo yes || echo NO)"
exit $bad
