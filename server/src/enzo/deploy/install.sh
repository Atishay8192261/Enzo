#!/bin/sh
# Install Enzo, your private personal AI agent:
#
#   curl -fsSL https://github.com/Atishay8192261/Enzo/releases/latest/download/install.sh | sh
#
# What it does, all inside your home folder and without sudo:
#   1. installs uv (Astral's Python tool manager) if you don't have it, or yours is older than
#      UV_MIN_VERSION: a pinned version whose installer is checked against the SHA-256 below
#      before it runs; uv brings Python itself
#   2. downloads Enzo and every package it needs, each checked against the SHA-256 the release
#      pins (enzo-requirements.txt, attached to the release), before any of it is installed
#   3. installs Enzo with `uv tool install` (running this again updates it) from exactly those
#      checked downloads: the release's own version, with every dependency at the version that
#      release was tested with
# The database and the terminal app come with Enzo: the terminal app is downloaded and checked
# the first time you run `enzo`.
#
# Run it as yourself, not with sudo: under sudo it stops, since Enzo would install for root.
#
# ENZO_PACKAGE installs something else instead (a wheel file, or e.g. enzo-agent==0.1.0);
# ENZO_CONSTRAINTS names a constraints file to install it with, and ENZO_REQUIREMENTS a file of
# SHA-256 hashes to check every download against first (unchecked without one).
set -eu

# The release stamps its version here (the copy attached to each GitHub release). Empty in the
# repository: the newest enzo-agent, without pinned dependencies.
RELEASE=""
REPO="Atishay8192261/Enzo"
UV_VERSION="0.11.32"
# The oldest uv used as found: an older one gets UV_VERSION installed next to it. The series
# Enzo's installs are tested with.
UV_MIN_VERSION="0.11.0"
UV_INSTALLER_SHA256="43aff33a967fe40e8c17949d8c85c65bc43f3b5c94742393c957f56ab5ba80f4"
# The oldest macOS that every package Enzo needs is built for (PyAV and ONNX Runtime: 14).
MACOS_MIN=14

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

say() { printf '%s\n' "$*"; }
fail() {
  printf 'Enzo could not be installed: %s\n' "$*" >&2
  exit 1
}

check_platform() {
  os=$(uname -s)
  arch=$(uname -m)
  case "$os" in
    Darwin | Linux) ;;
    MINGW* | MSYS* | CYGWIN*) fail "Windows isn't supported yet. Install WSL, then run this inside it." ;;
    *) fail "$os isn't supported yet (macOS and Linux are)." ;;
  esac
  case "$arch" in
    x86_64 | amd64 | arm64 | aarch64) ;;
    *) fail "$arch processors aren't supported yet (x64 and arm64 are)." ;;
  esac
  if [ "$os" = Darwin ]; then
    # Where sysctl is, for the checks here and in uv's own installer (some shells leave it out).
    PATH="$PATH:/usr/sbin:/sbin"
    apple_silicon || fail "Enzo needs a Mac with Apple silicon (M1 or newer), and this one has an Intel processor. Nothing was downloaded."
    macos=$(SYSTEM_VERSION_COMPAT=0 sw_vers -productVersion 2>/dev/null || true)
    case "${macos%%.*}" in
      "" | *[!0-9]*) ;;
      *) [ "${macos%%.*}" -ge "$MACOS_MIN" ] ||
        fail "Enzo needs macOS $MACOS_MIN or newer, and this Mac has $macos. Update macOS, then run this again. Nothing was downloaded." ;;
    esac
  fi
}

# The hardware decides, not the shell: under Rosetta (an Intel terminal or Homebrew) `uname -m`
# says x86_64 on an Apple silicon Mac too.
apple_silicon() {
  [ "$(uname -m)" = arm64 ] || [ "$(sysctl -n hw.optional.arm64 2>/dev/null)" = 1 ]
}

# Enzo installs for whoever runs this. Under sudo that is root, not you: the files would belong to
# root (some in your own home folder, where sudo keeps HOME), and Enzo would run its tools and its
# browser as root, the browser without Chrome's sandbox. Plain root (a server you sign in to as
# root) still installs, with a warning.
check_user() {
  [ "$(id -u)" = 0 ] || return 0
  if [ -n "${SUDO_USER:-}" ]; then
    fail "run it without sudo: Enzo installs for you, in your home folder, and needs no root."
  fi
  say "Warning: you're root, so Enzo installs for root and runs its tools and browser as root." >&2
  say "A normal user account is safer: create one and run this there." >&2
}

# The Python to ask uv for. On a Mac, a native arm64 one, even when an Intel
# (x86_64) Python is on PATH (Intel Homebrew) or this shell runs under Rosetta: Enzo would
# otherwise run under Rosetta, where search by meaning cannot run (no ONNX Runtime build, #84).
# uv downloads that Python if the Mac has none.
python_request() {
  if [ "$(uname -s)" = Darwin ]; then
    echo cpython-3.13-macos-aarch64
  else
    echo 3.13
  fi
}

sha256_of() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" | cut -d ' ' -f 1
  elif command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "$1" | cut -d ' ' -f 1
  else
    return 1
  fi
}

# Whether the uv at $1 is UV_MIN_VERSION or newer ("uv 0.11.32 (…)").
uv_new_enough() {
  "$1" --version 2>/dev/null | awk -v min="$UV_MIN_VERSION" '
    NR == 1 {
      split($2, have, "."); split(min, need, "."); ok = 1
      for (i = 1; i <= 3; i++) if (have[i] + 0 != need[i] + 0) { ok = have[i] + 0 > need[i] + 0; break }
    }
    END { exit !ok }'
}

find_uv() {
  OLD_UV=""
  for candidate in "$(command -v uv 2>/dev/null || true)" "$HOME/.local/bin/uv" "$HOME/.cargo/bin/uv"; do
    if [ -n "$candidate" ] && [ -x "$candidate" ]; then
      if uv_new_enough "$candidate"; then
        UV=$candidate
        return 0
      fi
      OLD_UV=$candidate
    fi
  done
  return 1
}

ensure_uv() {
  if find_uv; then
    say "Using uv at $UV"
    return
  fi
  if [ -n "$OLD_UV" ]; then
    say "The uv at $OLD_UV is older than $UV_MIN_VERSION, which Enzo needs."
  fi
  command -v curl >/dev/null 2>&1 || fail "curl is needed to download uv."
  say "Installing uv $UV_VERSION (https://docs.astral.sh/uv/)…"
  installer="$WORK/uv-installer.sh"
  curl -fsSL -o "$installer" "https://github.com/astral-sh/uv/releases/download/$UV_VERSION/uv-installer.sh" ||
    fail "uv's installer could not be downloaded."
  got=$(sha256_of "$installer") || fail "sha256sum or shasum is needed to check uv's installer."
  [ "$got" = "$UV_INSTALLER_SHA256" ] ||
    fail "uv's installer is not the one Enzo pins (its SHA-256 differs), so it was not run."
  sh "$installer" --quiet || fail "the uv installer failed (see above)."
  find_uv || fail "uv was installed but can't be found. Open a new terminal and run this again."
}

# Download Enzo and everything it needs into uv's cache, checking each file against the SHA-256
# in $1, into a throwaway environment: nothing is installed for real unless every file matches,
# and no package's own code runs (wheels only, nothing built). `uv tool install` doesn't check
# hashes itself, so the real install below then uses only these checked files (--offline).
check_downloads() {
  say "Downloading Enzo and checking every file against the SHA-256 this release pins…"
  "$UV" venv -q --python "$python" "$WORK/check" || fail "uv could not set up Python $python."
  "$UV" pip install -q --python "$WORK/check" --require-hashes --no-build -r "$1" ||
    fail "a download failed or did not match the SHA-256 this release pins (see above), so nothing was installed."
}

main() {
  say "Installing Enzo…"
  check_platform
  check_user
  ensure_uv
  package=${ENZO_PACKAGE:-}
  constraints=${ENZO_CONSTRAINTS:-}
  requirements=${ENZO_REQUIREMENTS:-}
  if [ -z "$package" ] && [ -n "$RELEASE" ]; then
    package="enzo-agent==$RELEASE"
    base="https://github.com/$REPO/releases/download/v$RELEASE"
    if [ -z "$constraints" ]; then
      constraints="$WORK/constraints.txt"
      curl -fsSL -o "$constraints" "$base/enzo-constraints.txt" ||
        fail "the dependency versions Enzo $RELEASE was tested with could not be downloaded."
    fi
    if [ -z "$requirements" ]; then
      requirements="$WORK/requirements.txt"
      curl -fsSL -o "$requirements" "$base/enzo-requirements.txt" ||
        fail "the SHA-256 hashes of Enzo $RELEASE's packages could not be downloaded."
    fi
  fi
  package=${package:-enzo-agent}
  python=$(python_request)
  # Quiet: a list of a hundred packages hides the lines that matter. Errors still show.
  set -- tool install --quiet --upgrade --python "$python"
  if [ -n "$requirements" ]; then
    check_downloads "$requirements"
    set -- "$@" --offline --no-build
  fi
  if [ -n "$constraints" ]; then
    set -- "$@" --constraints "$constraints"
  fi
  "$UV" "$@" "$package" || fail "uv could not install $package."
  bin=$("$UV" tool dir --bin)
  say ""
  if command -v enzo >/dev/null 2>&1; then
    say "Enzo is installed. Start it with:  enzo"
  else
    # uv's installer does this too, but a uv from Homebrew never did: without it a new terminal
    # would not find enzo either. It fails when the shell's files are right already.
    "$UV" --quiet tool update-shell 2>/dev/null || true
    say "Enzo is installed in $bin."
    say "Open a new terminal (or run: export PATH=\"$bin:\$PATH\"), then start it with:  enzo"
  fi
  say "Enzo runs while you use it, and stays on for the reminders you set."
  say "Optional, to keep it on all the time while this computer is awake:  enzo service install"
  say "Check everything with:  enzo doctor"
}

main "$@"
