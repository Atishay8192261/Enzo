#!/bin/sh
# Build pgvector for the bundled Postgres so that it runs on any processor (ADR 0016 decision 8).
#
# pixeltable-pgserver builds pgvector with its Makefile's default -march=native: the library in
# each wheel needs the build machine's CPU (AVX-512 on Linux x64), and Postgres dies with SIGILL
# elsewhere. This builds the same pgvector release with OPTFLAGS="" against the exact
# pixeltable-pgserver in server/uv.lock. On Linux, run it inside the manylinux_2_28 container the
# wheel was built in, so the library needs no newer glibc than Postgres itself.
#
# Usage, from the repository root:
#   build_pgvector.sh <python 3.13> <target> <out folder> <work folder>
# It writes <out folder>/enzo-pgvector-<version>-<target>.so (.dylib on macOS) and leaves the
# installed pixeltable-pgserver in <work folder>/venv for the checks that follow.
set -eu

PGVECTOR_VERSION=0.8.7
# git ls-remote https://github.com/pgvector/pgvector refs/tags/v0.8.7 (read 2026-11-28)
PGVECTOR_COMMIT=f37c13f68b57d2c3472b2214fbcff699d6d34876

python=$1
target=$2
out=$3
work=$4

fail() {
  printf '::error::%s\n' "$*" >&2
  exit 1
}

mkdir -p "$out" "$work"
"$python" .github/release/pgserver_requirement.py server/uv.lock >"$work/requirements.txt"
"$python" -m venv "$work/venv"
"$work/venv/bin/python" -m pip install --quiet --disable-pip-version-check --no-deps \
  --require-hashes -r "$work/requirements.txt"
package=$("$work/venv/bin/python" -I -c \
  'import importlib.util, pathlib; print(pathlib.Path(importlib.util.find_spec("pixeltable_pgserver").origin).parent)')
pginstall=$package/pginstall

"$pginstall/bin/pg_config" --version | grep -q '^PostgreSQL 16\.' ||
  fail "the bundled Postgres is not 16: $("$pginstall/bin/pg_config" --version)"
control=$pginstall/share/postgresql/extension/vector.control
bundled=$(sed -n "s/^default_version = '\(.*\)'$/\1/p" "$control")
[ "$bundled" = "$PGVECTOR_VERSION" ] ||
  fail "pixeltable-pgserver bundles pgvector $bundled, this builds $PGVECTOR_VERSION: update both pins here"

rm -rf "$work/pgvector"
git -c advice.detachedHead=false clone --quiet --depth 1 --branch "v$PGVECTOR_VERSION" \
  https://github.com/pgvector/pgvector.git "$work/pgvector"
commit=$(git -C "$work/pgvector" rev-parse HEAD)
[ "$commit" = "$PGVECTOR_COMMIT" ] || fail "pgvector v$PGVECTOR_VERSION is $commit, not the pinned $PGVECTOR_COMMIT"

# OPTFLAGS="": no -march=native (pgvector's own advice for portable builds). rpath=: no library
# search path of this machine inside the library. On macOS, PG_SYSROOT: the bundled Postgres names
# the SDK of the machine that built it (an Xcode path that this runner may not have).
sysroot=""
case "$target" in darwin-*) sysroot="PG_SYSROOT=$(xcrun --show-sdk-path)" ;; esac
# shellcheck disable=SC2086 # $sysroot is one word or none
if ! make -C "$work/pgvector" OPTFLAGS="" rpath= $sysroot PG_CONFIG="$pginstall/bin/pg_config" >"$work/build.log" 2>&1; then
  cat "$work/build.log"
  fail "pgvector did not build"
fi
cat "$work/build.log"
if grep -q -e '-march=native' -e '-mcpu=native' -e '-mtune=native' "$work/build.log"; then
  fail "the build used flags for this machine's processor"
fi

if [ -f "$work/pgvector/vector.dylib" ]; then
  built=$work/pgvector/vector.dylib
  suffix=.dylib
else
  built=$work/pgvector/vector.so
  suffix=.so
fi
library=$out/enzo-pgvector-$PGVECTOR_VERSION-$target$suffix
cp "$built" "$library"

case "$target" in
  linux-*)
    newest() { objdump -T "$1" | grep -o 'GLIBC_[0-9.]*' | sed 's/GLIBC_//' | sort -uV | tail -1; }
    ours=$(newest "$library")
    theirs=$(newest "$pginstall/bin/postgres")
    [ "$(printf '%s\n%s\n' "$ours" "$theirs" | sort -V | tail -1)" = "$theirs" ] ||
      fail "the library needs glibc $ours, newer than Postgres itself ($theirs)"
    if readelf -d "$library" | grep -q -e RPATH -e RUNPATH; then fail "the library has a search path"; fi
    echo "glibc: needs $ours (Postgres needs $theirs)"
    ;;
  darwin-*)
    arch=$(lipo -archs "$library")
    want=$([ "$target" = darwin-x64 ] && echo x86_64 || echo arm64)
    [ "$arch" = "$want" ] || fail "built for $arch, not $want"
    codesign --force --sign - "$library"
    codesign --verify --verbose "$library"
    ;;
esac
shasum -a 256 "$library" 2>/dev/null || sha256sum "$library"
