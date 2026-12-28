#!/usr/bin/env bash
# Maakt een ondertekende .swu van slot A uit een A/B-testimage.
# Gebruik:  sudo bash maak-swu.sh ab-test.img VERSIE uitvoer.swu [--fout SOORT]
#   --fout app           de applicatie start niet       -> moet worden afgekeurd
#   --fout boot          rootfs wordt niet gevonden     -> watchdog moet ingrijpen
#   --fout handtekening  ondertekend met vreemde sleutel -> moet worden geweigerd
set -euo pipefail
HIER=$(cd "$(dirname "$(readlink -f "$0")")" && pwd)
. "$HIER/gedeeld.sh"
G="gebruik: sudo bash $0 ab-test.img VERSIE uitvoer.swu [--fout app|boot|handtekening]"
IMG=${1:?$G}; VERSIE=${2:?$G}; OUT=${3:?$G}; SOORT=
if [ "${4:-}" = --fout ]; then SOORT=${5:?$G}; fi
case $SOORT in ''|app|boot|handtekening) ;; *) fout "$G" ;; esac
[[ $VERSIE =~ ^[0-9]+(\.[0-9]+)*$ ]] || fout "versie moet eruitzien als 1.1"
[ "$(id -u)" = 0 ] || fout "start dit script met sudo"
[ -f "$IMG" ] || fout "image niet gevonden: $IMG"
nodig sfdisk losetup openssl cpio gzip zstd resize2fs
UITMAP=$(cd "$(dirname "$OUT")" && pwd); OUT=$UITMAP/$(basename "$OUT")
if opwin "$UITMAP" || opwin "$IMG"; then fout "werk in je Linux-map (bijv. ~/abtest), niet onder /mnt"; fi
S=$(cd "$(dirname "$IMG")" && pwd)/sleutels
[ -f "$S/swu-prive.pem" ] || fout "geen sleutels in $S"
DISK=${AB_DISK:-/dev/mmcblk0p}

W=$(mktemp -d "$UITMAP/swu.XXXXXX")
cleanup() {
  set +e
  mountpoint -q "${W:?}/m" && umount "${W:?}/m"
  for l in "${LOOPS[@]}"; do losetup -d "$l"; done
  rm -r --one-file-system "${W:?}"
}
trap cleanup EXIT
mkdir "$W/m" "$W/swu"

haal() { local s z; read -r s z < <(part "$IMG" "$1"); dd if="$IMG" of="$2" bs=1M iflag=skip_bytes,count_bytes skip=$((s*512)) count=$((z*512)) conv=sparse status=none; }
echo "Partities uitlezen..."
haal 2 "$W/boot.vfat"; haal 5 "$W/rootfs.ext4"
LO=$(losetup -f --show "$W/rootfs.ext4"); LOOPS+=("$LO"); mount "$LO" "$W/m"
# altijd het nieuwste A/B-gereedschap meenemen, ook als de image ouder is
gereedschap "$W/m"
C=$(cat "$W/m/etc/oradio-ab/compressie" 2>/dev/null || echo zlib)
echo "$VERSIE" > "$W/m/etc/oradio-ab/versie"
if [ "$SOORT" = app ]; then
  if [ "$(cat "$W/m/etc/oradio-ab/service")" = oradio.service ]; then
    printf 'raise SystemExit("kapotte versie")\n' > "$W/m/home/pi/Oradio4/Main/oradio_control.py"
  else
    printf '#!/bin/sh\necho "kapotte versie"; exit 1\n' > "$W/m/usr/local/sbin/ab-demo"
  fi
fi
umount "$W/m"; krimp "$LO"; losetup -d "$LO"; LOOPS=()
truncate -s "${FSMB}M" "$W/rootfs.ext4"
echo "Inpakken (duurt enkele minuten)..."
pak() { if [ "$C" = zstd ]; then zstd -q -T0 -19 -c "$1"; else gzip -9 -c "$1"; fi; }
pak "$W/boot.vfat"   > "$W/swu/boot.img.z"
pak "$W/rootfs.ext4" > "$W/swu/rootfs.img.z"

# Draait op de Pi, na het schrijven van de images
cat > "$W/na-installatie.sh" <<'POST'
#!/bin/sh
# Maakt cmdline.txt en fstab passend voor het slot en neemt de identiteit van de Pi mee
[ "$1" = postinst ] || exit 0
set -e
DISK=@DISK@
BOOT=@BOOT@; ROOT=@ROOT@; ROOTARG=@ROOTARG@
M=$(mktemp -d)
opruimen() { sync; umount "$M/b" 2>/dev/null; umount "$M/r" 2>/dev/null; rmdir "$M/b" "$M/r" "$M" 2>/dev/null; return 0; }
trap opruimen EXIT
mkdir "$M/b" "$M/r"
# rootfs is zo klein mogelijk verzonden: eerst laten groeien tot de hele partitie
e2fsck -fy "$DISK$ROOT" >/dev/null 2>&1 || [ $? -le 1 ]
resize2fs "$DISK$ROOT" >/dev/null 2>&1
mount "$DISK$BOOT" "$M/b"; mount "$DISK$ROOT" "$M/r"
sed -i "s|root=[^ ]*|root=/dev/mmcblk0p$ROOTARG|" "$M/b/cmdline.txt"
grep -q "root=/dev/mmcblk0p$ROOTARG " "$M/b/cmdline.txt"
# spaties of tabs: optimize_boot_time.sh schrijft de /boot/firmware-regel met tabs
sed -i -E "s|^/dev/mmcblk0p[0-9]+([[:space:]]+/[[:space:]])|/dev/mmcblk0p$ROOT\1|; s|^/dev/mmcblk0p[0-9]+([[:space:]]+/boot/firmware[[:space:]])|/dev/mmcblk0p$BOOT\1|" "$M/r/etc/fstab"
grep -qE "^/dev/mmcblk0p$ROOT[[:space:]]+/[[:space:]]" "$M/r/etc/fstab"
grep -qE "^/dev/mmcblk0p$BOOT[[:space:]]+/boot/firmware[[:space:]]" "$M/r/etc/fstab"
cp -p /etc/ssh/ssh_host_* "$M/r/etc/ssh/"
cp -p /etc/machine-id "$M/r/etc/machine-id"
if [ -d /etc/NetworkManager/system-connections ]; then cp -a /etc/NetworkManager/system-connections/. "$M/r/etc/NetworkManager/system-connections/"; fi
POST
for s in a b; do
  if [ $s = a ]; then B=2 R=5; else B=3 R=6; fi
  A=$R; if [ "$SOORT" = boot ]; then A=9; fi
  sed "s|@DISK@|$DISK|; s|@BOOT@|$B|; s|@ROOT@|$R|; s|@ROOTARG@|$A|" "$W/na-installatie.sh" > "$W/swu/na-installatie-$s.sh"
done

cd "$W/swu"
som() { sha256sum "$1" | cut -d' ' -f1; }
SB=$(som boot.img.z); SR=$(som rootfs.img.z)
slot() { cat <<SLOT
    slot-$1: {
      images: (
        { filename = "boot.img.z"; device = "$DISK$2"; type = "raw"; compressed = "$C"; installed-directly = true; sha256 = "$SB"; },
        { filename = "rootfs.img.z"; device = "$DISK$3"; type = "raw"; compressed = "$C"; installed-directly = true; sha256 = "$SR"; }
      );
      scripts: ( { filename = "na-installatie-$1.sh"; type = "shellscript"; sha256 = "$(som "na-installatie-$1.sh")"; } );
    };
SLOT
}
cat > sw-description <<SW
software =
{
  version = "$VERSIE";
  bootloader_transaction_marker = false;
  bootloader_state_marker = false;
  hardware-compatibility: [ "1.0" ];
  stable = {
$(slot a 2 5)
$(slot b 3 6)
  };
}
SW
PRIV=$S/swu-prive.pem; PUB=$S/swu-publiek.pem
if [ "$SOORT" = handtekening ]; then
  PRIV=$W/x.pem; PUB=$W/x.crt
  openssl req -x509 -newkey rsa:3072 -nodes -days 3650 -subj "/CN=Vreemd" -addext extendedKeyUsage=emailProtection -keyout "$PRIV" -out "$PUB" 2>/dev/null
fi
openssl cms -sign -in sw-description -out sw-description.sig -signer "$PUB" -inkey "$PRIV" -outform DER -nosmimecap -binary
printf '%s\n' sw-description sw-description.sig na-installatie-a.sh na-installatie-b.sh boot.img.z rootfs.img.z | cpio -o -H crc --quiet > "$OUT"
cd /
if [ -n "${SUDO_UID:-}" ]; then chown "$SUDO_UID:$SUDO_GID" "$OUT"; fi
echo "Klaar: $OUT ($C, $(du -h "$OUT" | cut -f1), versie $VERSIE${SOORT:+, FOUT: $SOORT})"
