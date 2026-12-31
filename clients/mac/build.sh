#!/bin/bash
# Builds Enzo.app into $1 (default: build), on a Mac with Xcode's command line tools. No Apple account:
# the signature is a local one. Not part of a release: the app in the package is built once and kept.
set -euo pipefail
cd "$(dirname "$0")"
APP="${1:-build}/Enzo.app"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp Info.plist "$APP/Contents/Info.plist"
cp Enzo.icns "$APP/Contents/Resources/Enzo.icns"
clang -O2 -Wall -Wextra -Werror -arch arm64 -mmacosx-version-min=13.0 -o "$APP/Contents/MacOS/Enzo" enzo.c
# macOS then ignores DYLD_ variables ("runtime") and loads only Apple's own libraries into it ("library",
# which holds on a Mac with its System Integrity Protection off too).
codesign --force --sign - --options runtime,library --timestamp=none --entitlements entitlements.plist "$APP"
codesign --verify --strict "$APP"
codesign -dvvv "$APP" 2>&1 | grep -E '^(Identifier|CDHash|CodeDirectory|Signature)'
