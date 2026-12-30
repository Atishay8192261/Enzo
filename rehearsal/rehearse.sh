#!/bin/sh
# Try this checkout's version as an update of the released 0.4.1, in a home folder of its own.
# Your own Enzo, its data and its Keychain entry are not touched, and nothing is published.
#
#   sh rehearsal/rehearse.sh build     package this checkout as the release does, for this computer
#   sh rehearsal/rehearse.sh old       install the public 0.4.1 in the test home
#   sh rehearsal/rehearse.sh new       install the built version over it, every file checked by hash
#   sh rehearsal/rehearse.sh run CMD   run CMD in the test home (enzo, enzo web, enzo doctor, …)
#   sh rehearsal/rehearse.sh back      go back to 0.4.1 with the copy made before the update
#
# ENZO_REHEARSAL (default ~/enzo-rehearsal) is where it all goes. It needs uv, pnpm, curl and git.
set -eu
cd "$(dirname "$0")/.."
SRC=$PWD
ROOT=${ENZO_REHEARSAL:-$HOME/enzo-rehearsal}
OLD=0.4.1
VERSION=$(sed -n 's/^version = "\(.*\)"$/\1/p' server/pyproject.toml | head -1)
OUT=$ROOT/built
MIRROR=$ROOT/mirror/v$VERSION
TEST_HOME=$ROOT/home
MIRROR_PORT=8899
BASE=https://github.com/Atishay8192261/Enzo/releases/download
case "$(uname -s)-$(uname -m)" in
  Darwin-arm64) TARGET=darwin-arm64 ;;
  Linux-x86_64) TARGET=linux-x64 ;;
  Linux-aarch64) TARGET=linux-arm64 ;;
  *) echo "no build for $(uname -sm)" >&2 && exit 1 ;;
esac

build() {
  mkdir -p "$OUT/tui" "$OUT/pgvector" "$OUT/bun" "$MIRROR"
  pnpm install --frozen-lockfile >/dev/null
  pnpm --filter @enzo/web build >/dev/null
  mkdir -p server/src/enzo/webapp
  cp -R clients/web/dist/. server/src/enzo/webapp/
  (cd "$OUT/bun" && npm init -y >/dev/null && npm install --silent "bun@$(cat "$SRC/.bun-version")")
  tui=$OUT/tui/enzo-tui-$TARGET
  "$OUT/bun/node_modules/.bin/bun" build --compile --minify "--target=bun-$TARGET" \
    --external '@opentui/core-linux-*-musl' --define "ENZO_VERSION=\"$VERSION\"" \
    clients/cli/src/bin.tsx --outfile "$tui"
  if [ "$TARGET" = darwin-arm64 ]; then codesign --force --sign - "$tui"; fi
  python3 .github/release/smoke_tui.py "$tui" "$VERSION"
  python3 .github/release/pack_tui.py "$tui"
  for other in darwin-arm64 linux-x64 linux-arm64; do # only this computer's is real
    [ -e "$OUT/tui/enzo-tui-$other.xz" ] ||
      python3 -c 'import lzma, sys; open(sys.argv[1], "wb").write(lzma.compress(b"not built here"))' "$OUT/tui/enzo-tui-$other.xz"
  done
  # pgvector and the search model did not change since 0.4.1: its own files.
  for file in enzo-pgvector-0.8.7-darwin-arm64.dylib enzo-pgvector-0.8.7-linux-x64.so enzo-pgvector-0.8.7-linux-arm64.so; do
    curl -fsSL -o "$OUT/pgvector/$file" "$BASE/v$OLD/$file"
  done
  curl -fsSL -o "$MIRROR/enzo-model-all-MiniLM-L6-v2-7dbbc90.tar.gz" "$BASE/v$OLD/enzo-model-all-MiniLM-L6-v2-7dbbc90.tar.gz"
  python3 .github/release/pin_tui.py "$OUT/tui" "$VERSION"
  python3 .github/release/pin_pgvector.py "$OUT/pgvector"
  (cd server && uv build -q --out-dir "$OUT/python")
  wheel=$OUT/python/enzo_agent-$VERSION-py3-none-any.whl
  python3 .github/release/check_wheel.py "$wheel"
  python3 .github/release/install_files.py "$VERSION" "$wheel" "$OUT/install"
  sed "s/^RELEASE=\"\"\$/RELEASE=\"$VERSION\"/" install.sh >"$OUT/install/install.sh"
  cp "$OUT"/tui/*.xz "$OUT"/pgvector/* "$MIRROR/"
  echo "built $VERSION for $TARGET in $OUT"
}

# The test home: its own files, its own port, and a vault key of its own (so not the Keychain).
in_home() {
  mkdir -p "$TEST_HOME"
  [ -e "$ROOT/vault-key" ] || (umask 077 && python3 -c 'import base64, os; print(base64.b64encode(os.urandom(32)).decode())' >"$ROOT/vault-key")
  if [ -d "$ROOT/mirror" ] && ! curl -fs -o /dev/null "http://127.0.0.1:$MIRROR_PORT/"; then
    (cd "$ROOT/mirror" && nohup python3 -m http.server "$MIRROR_PORT" --bind 127.0.0.1 >/dev/null 2>&1 &)
    sleep 1
  fi
  env HOME="$TEST_HOME" PATH="$TEST_HOME/.local/bin:$PATH" ENZO_PORT="${ENZO_REHEARSAL_PORT:-8877}" \
    ENZO_VAULT_KEY="$(cat "$ROOT/vault-key")" ENZO_UPDATE_CHECK=off "$@"
}

version_now() { in_home enzo --version; }

case "${1:-}" in
  build) build ;;
  old)
    in_home sh -c "curl -fsSL $BASE/v$OLD/install.sh | sh" >"$ROOT/old.log" 2>&1 || { cat "$ROOT/old.log"; exit 1; }
    version_now
    ;;
  new)
    in_home enzo stop || true
    in_home env UV_FIND_LINKS="$OUT/python" ENZO_CONSTRAINTS="$OUT/install/enzo-constraints.txt" \
      ENZO_REQUIREMENTS="$OUT/install/enzo-requirements.txt" sh "$OUT/install/install.sh"
    version_now
    ;;
  run)
    shift
    # 0.4.1 gets its own files from GitHub; the built version gets them from the mirror.
    if [ "$(version_now)" = "enzo $VERSION" ]; then
      in_home env ENZO_RELEASE_BASE="http://127.0.0.1:$MIRROR_PORT" "$@"
    else
      in_home "$@"
    fi
    ;;
  back)
    in_home enzo stop || true
    copy=$(ls -t "$TEST_HOME"/Enzo-backups/before-updates/*.tar.gz | head -1)
    mv "$TEST_HOME/.local/share/enzo/postgres" "$ROOT/$VERSION-database-$(date +%H%M%S)"
    chmod u+w "$TEST_HOME/Enzo/Goals.md" 2>/dev/null || true
    in_home sh -c "curl -fsSL $BASE/v$OLD/install.sh | sh" >"$ROOT/back.log" 2>&1
    version_now
    in_home enzo restore --replace "$copy"
    ;;
  *) sed -n '2,12p' "$0" ;;
esac
