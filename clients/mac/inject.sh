#!/bin/bash
# Which signatures keep a DYLD_ library out on this Mac? Harmless: the library only leaves an empty file.
APP="$1/Enzo.app"; W=$(mktemp -d); csrutil status; sw_vers -productVersion
printf '#include <stdio.h>\n__attribute__((constructor)) static void in(void) { FILE *f = fopen("%s/injected", "a"); if (f) fclose(f); }\n' "$W" > "$W/e.c"
clang -dynamiclib -arch arm64 -o "$W/evil.dylib" "$W/e.c"; codesign -f -s - "$W/evil.dylib" 2>/dev/null
try() { rm -f "$W/injected"; DYLD_INSERT_LIBRARIES="$W/evil.dylib" "$2" --version >/dev/null 2>&1 & p=$!; sleep 1; kill $p 2>/dev/null; echo "$1: $([ -e "$W/injected" ] && echo LOADED || echo kept out)"; }
for o in none runtime library restrict runtime,library runtime,library,restrict,hard,kill; do
  cp -R "$APP" "$W/$o.app"
  if [ $o = none ]; then codesign -f -s - "$W/$o.app" 2>/dev/null; else codesign -f -s - --options $o "$W/$o.app" 2>/dev/null; fi
  try "$o" "$W/$o.app/Contents/MacOS/Enzo"
done
try "a paid, hardened app (Chrome)" "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
try "Apple's own (/bin/ls)" /bin/ls
