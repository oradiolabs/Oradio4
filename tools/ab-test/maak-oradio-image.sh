#!/usr/bin/env bash
# Maakt een A/B-image met Oradio4 erin.
# Gebruik:  sudo bash maak-oradio-image.sh raspios-lite.img[.xz] uitvoer.img [opties]
#   --versie REF   branch, tag of commit (standaard: de huidige commit van --bron)
#   --bron PAD|URL Oradio4-repository (standaard: de repository waarin dit script staat)
#   --kaal         voor een Pi zonder Oradio-hardware: Oradio start niet, de demo-service
#                  wordt gekeurd en er gaan geen crashmeldingen naar RMS
# Alleen vastgelegde (gecommitte) code komt in de image.
set -euo pipefail
HIER=$(cd "$(dirname "$(readlink -f "$0")")" && pwd)
G="gebruik: sudo bash $0 raspios-lite.img[.xz] uitvoer.img [--versie REF] [--bron PAD|URL] [--kaal]"
SRC=${1:?$G}; OUT=${2:?$G}; shift 2
export ORADIO_REF='' ORADIO_BRON='' ORADIO_KAAL=''
while [ $# -gt 0 ]; do
  case $1 in
    --versie) ORADIO_REF=${2:?$G}; shift 2 ;;
    --bron)   ORADIO_BRON=${2:?$G}; shift 2 ;;
    --kaal)   ORADIO_KAAL=1; shift ;;
    *) echo "$G"; exit 1 ;;
  esac
done
command -v git >/dev/null || { echo "FOUT: git ontbreekt (sudo apt install -y git)" >&2; exit 1; }
[ -n "$ORADIO_BRON" ] || ORADIO_BRON=$(cd "$HIER/../.." && pwd)
if [ -z "$ORADIO_REF" ]; then
  [ -d "$ORADIO_BRON" ] || { echo "FOUT: geef --versie op bij een URL" >&2; exit 1; }
  ORADIO_REF=$(git -c safe.directory='*' -C "$ORADIO_BRON" rev-parse --abbrev-ref HEAD) || exit 1
  if [ "$ORADIO_REF" = HEAD ]; then ORADIO_REF=$(git -c safe.directory='*' -C "$ORADIO_BRON" rev-parse HEAD); fi
fi
# meteen controleren, niet pas halverwege de bouw
if [ -d "$ORADIO_BRON" ]; then
  git -c safe.directory='*' -C "$ORADIO_BRON" rev-parse -q --verify "$ORADIO_REF^{commit}" >/dev/null ||
    git -c safe.directory='*' -C "$ORADIO_BRON" rev-parse -q --verify "origin/$ORADIO_REF^{commit}" >/dev/null ||
    { echo "FOUT: versie '$ORADIO_REF' bestaat niet in $ORADIO_BRON" >&2; exit 1; }
  if [ -n "$(git -c safe.directory='*' -C "$ORADIO_BRON" status --porcelain -uno 2>/dev/null)" ]; then
    echo "LET OP: niet-vastgelegde wijzigingen in $ORADIO_BRON komen niet in de image."
  fi
fi
exec bash "$HIER/maak-testimage.sh" "$SRC" "$OUT"
