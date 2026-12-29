#!/usr/bin/env bash
# Checks a .swu the way an Oradio does: signature, version and the SHA256 of every file.
# Usage:  bash check-swu.sh package.swu swu-cert.pem VERSION
set -euo pipefail
fail() { echo "ERROR: $*" >&2; exit 1; }
G="usage: bash $0 package.swu swu-cert.pem VERSION"
SWU=$(readlink -f "${1:?$G}"); CERT=$(readlink -f "${2:?$G}"); VERSION=${3:?$G}
W=$(mktemp -d "$(dirname "$SWU")/check.XXXXXX"); trap 'rm -r "${W:?}"' EXIT
cd "$W"
cpio -i --quiet --no-absolute-filenames < "$SWU"
openssl cms -verify -binary -inform DER -in sw-description.sig -content sw-description \
  -CAfile "$CERT" -purpose any -out /dev/null 2>/dev/null || fail "signature is not valid"
grep -qxF "  version = \"$VERSION\";" sw-description || fail "version in the package is not $VERSION"
n=0
while read -r file checksum; do
  echo "$checksum  $file" | sha256sum -c --status - || fail "SHA256 of $file does not match"
  n=$((n+1))
done < <(sed -nE 's/.*filename = "([^"]+)".*sha256 = "([0-9a-f]{64})".*/\1 \2/p' sw-description)
[ "$n" = 6 ] || fail "expected 6 file lines, found: $n"
echo "Package is valid: signature, version $VERSION and $n SHA256 checks"
