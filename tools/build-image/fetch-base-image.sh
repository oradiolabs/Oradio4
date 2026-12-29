#!/usr/bin/env bash
# Downloads the fixed Raspberry Pi OS image and checks its SHA256.
# Usage:  bash fetch-base-image.sh raspios-lite.img.xz
# A newer base image is a deliberate change: update URL and SHA256 together.
# Both are on https://www.raspberrypi.com/software/operating-systems/ (Lite, 64-bit).
set -euo pipefail
URL=https://downloads.raspberrypi.com/raspios_lite_arm64/images/raspios_lite_arm64-2026-12-24/2026-12-24-raspios-trixie-arm64-lite.img.xz
SHA256=32c714792587ada27dc9fb56fce9fe6f5232705d2321635ee6866078427e8e34
OUT=${1:?"usage: bash $0 raspios-lite.img.xz"}
valid() { echo "$SHA256  $1" | sha256sum -c --status -; }
if [ -f "$OUT" ]; then
  if valid "$OUT"; then echo "Base image is already there and valid: $OUT"; exit 0; fi
  echo "ERROR: $OUT already exists, but has a different SHA256" >&2; exit 1
fi
curl -fL --retry 3 --retry-delay 5 -o "$OUT.part" "${AB_BASE_URL:-$URL}"
valid "$OUT.part" || { rm -f "$OUT.part"; echo "ERROR: SHA256 of the download does not match" >&2; exit 1; }
mv "$OUT.part" "$OUT"
echo "Base image downloaded and checked: $OUT"
