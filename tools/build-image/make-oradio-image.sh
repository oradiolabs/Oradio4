#!/usr/bin/env bash
# Makes an A/B image with Oradio4 in it.
# Usage:  sudo bash make-oradio-image.sh raspios-lite.img[.xz] output.img [options]
#   --ref REF         branch, tag or commit (default: the current commit of --source)
#   --version N       version number the image reports, e.g. 1.2.3 (default 1.0)
#   --source PATH|URL Oradio4 repository (default: the repository this script is in)
#   --bare            for a Pi without Oradio hardware: Oradio does not start, the demo service
#                     is checked instead, and no crash reports go to RMS
# Only committed code goes into the image.
set -euo pipefail
HERE=$(cd "$(dirname "$(readlink -f "$0")")" && pwd)
G="usage: sudo bash $0 raspios-lite.img[.xz] output.img [--ref REF] [--version N] [--source PATH|URL] [--bare]"
SRC=${1:?$G}; OUT=${2:?$G}; shift 2
export ORADIO_REF='' ORADIO_SOURCE='' ORADIO_BARE=''
while [ $# -gt 0 ]; do
  case $1 in
    --ref)     ORADIO_REF=${2:?$G}; shift 2 ;;
    --version) export AB_VERSION=${2:?$G}; shift 2 ;;
    --source)  ORADIO_SOURCE=${2:?$G}; shift 2 ;;
    --bare)    ORADIO_BARE=1; shift ;;
    *) echo "$G"; exit 1 ;;
  esac
done
command -v git >/dev/null || { echo "ERROR: git is missing (sudo apt install -y git)" >&2; exit 1; }
[ -n "$ORADIO_SOURCE" ] || ORADIO_SOURCE=$(cd "$HERE/../.." && pwd)
if [ -z "$ORADIO_REF" ]; then
  [ -d "$ORADIO_SOURCE" ] || { echo "ERROR: give --ref with a URL" >&2; exit 1; }
  ORADIO_REF=$(git -c safe.directory='*' -C "$ORADIO_SOURCE" rev-parse --abbrev-ref HEAD) || exit 1
  if [ "$ORADIO_REF" = HEAD ]; then ORADIO_REF=$(git -c safe.directory='*' -C "$ORADIO_SOURCE" rev-parse HEAD); fi
fi
# check right away, not halfway through the build
if [ -d "$ORADIO_SOURCE" ]; then
  git -c safe.directory='*' -C "$ORADIO_SOURCE" rev-parse -q --verify "$ORADIO_REF^{commit}" >/dev/null ||
    git -c safe.directory='*' -C "$ORADIO_SOURCE" rev-parse -q --verify "origin/$ORADIO_REF^{commit}" >/dev/null ||
    { echo "ERROR: version '$ORADIO_REF' does not exist in $ORADIO_SOURCE" >&2; exit 1; }
  if [ -n "$(git -c safe.directory='*' -C "$ORADIO_SOURCE" status --porcelain -uno 2>/dev/null)" ]; then
    echo "NOTE: uncommitted changes in $ORADIO_SOURCE do not go into the image."
  fi
fi
exec bash "$HERE/make-image.sh" "$SRC" "$OUT"
