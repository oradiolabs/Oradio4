#!/usr/bin/env bash
# Determines what .github/workflows/build-image.yml builds and what it is called.
# Usage:  bash get-version.sh release|push|workflow_dispatch|pull_request REF RUNNUMBER
# Output (key=value): ref, number and name. Runs in a checkout with all branches and tags.
#   release vX.Y.Z  -> number X.Y.Z, only for a commit that is on main
#   anything else   -> number RUNNUMBER, without dots: a test build, not a release
set -euo pipefail
fail() { echo "ERROR: $*" >&2; exit 1; }
G="usage: bash $0 release|push|workflow_dispatch|pull_request REF RUNNUMBER"
EVENT=${1:?$G}; REF=${2:?$G}; RUN=${3:?$G}
git check-ref-format --allow-onelevel "$REF" || fail "invalid name '$REF'"
[[ $REF != -* ]] || fail "invalid name '$REF'"
# first the branch on GitHub, then a tag or commit
SHA=$(git rev-parse -q --verify "refs/remotes/origin/$REF^{commit}" ||
      git rev-parse -q --verify "refs/tags/$REF^{commit}" ||
      git rev-parse -q --verify "$REF^{commit}") || fail "'$REF' does not exist"
if [ "$EVENT" = release ]; then
  [[ $REF =~ ^v([0-9]+\.[0-9]+\.[0-9]+)$ ]] || fail "release tag '$REF' must look like v1.2.3"
  NUMBER=${BASH_REMATCH[1]}
  SHA=$(git rev-parse -q --verify "refs/tags/$REF^{commit}") || fail "tag '$REF' does not exist"
  git merge-base --is-ancestor "$SHA" refs/remotes/origin/main || fail "tag '$REF' is not on main"
  NAME=oradio4-$REF
else
  [[ $RUN =~ ^[0-9]+$ ]] || fail "invalid run number '$RUN'"
  # a push builds the commit it is about, also when main has moved on in the meantime
  if [ "$EVENT" = push ]; then SHA=$(git rev-parse HEAD); fi
  NUMBER=$RUN
  NAME=oradio4-$(tr -c 'A-Za-z0-9._\n-' '-' <<<"$REF")-${SHA::7}-$NUMBER
fi
echo "Building $REF ($SHA) as version $NUMBER" >&2
printf 'ref=%s\nnumber=%s\nname=%s\n' "$REF" "$NUMBER" "$NAME"
