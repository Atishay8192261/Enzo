#!/bin/sh
# Wait until enzo-agent==VERSION can be downloaded from PyPI's index, with no cache, so the
# release is marked latest only once a new install can get it. PyPI's index can lag the upload
# by a minute or more; marking the release latest before that breaks every new install.
# --ignore-requires-python: this only asks whether the file is there, and the runner's own Python
# (3.12) is older than the one Enzo needs, which made pip pass over every version.
#   sh .github/release/wait_installable.sh VERSION [TRIES] [PAUSE_SECONDS]
set -eu
version=$1
tries=${2:-40}
pause=${3:-15}
index=${ENZO_INDEX_URL:-https://pypi.org/simple/}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
try=1
while :; do
  if python3 -m pip download --quiet --no-deps --no-cache-dir --only-binary=:all: \
    --ignore-requires-python \
    --index-url "$index" --dest "$work/dl" "enzo-agent==$version" 2>"$work/err"; then
    echo "enzo-agent $version can be downloaded from $index (try $try of $tries)"
    exit 0
  fi
  if [ "$try" -ge "$tries" ]; then
    cat "$work/err" >&2
    echo "enzo-agent $version still can't be downloaded from $index after $tries tries" >&2
    exit 1
  fi
  echo "enzo-agent $version not on $index yet (try $try of $tries), waiting ${pause}s"
  try=$((try + 1))
  sleep "$pause"
done
