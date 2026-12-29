#!/usr/bin/env bash
# Makes a signed .swu from slot A of an A/B image.
# Usage:  sudo bash make-swu.sh oradio.img VERSION output.swu [--fault KIND]
#   --fault app        the application does not start -> must be rejected
#   --fault boot       rootfs is not found            -> the watchdog must step in
#   --fault signature  signed with a foreign key      -> must be refused
set -euo pipefail
HERE=$(cd "$(dirname "$(readlink -f "$0")")" && pwd)
. "$HERE/common.sh"
G="usage: sudo bash $0 oradio.img VERSION output.swu [--fault app|boot|signature]"
IMG=${1:?$G}; VERSION=${2:?$G}; OUT=${3:?$G}; FAULT=
if [ "${4:-}" = --fault ]; then FAULT=${5:?$G}; fi
case $FAULT in ''|app|boot|signature) ;; *) fail "$G" ;; esac
[[ $VERSION =~ ^[0-9]+(\.[0-9]+)*$ ]] || fail "version must look like 1.1"
[ "$(id -u)" = 0 ] || fail "run this script with sudo"
[ -f "$IMG" ] || fail "image not found: $IMG"
need sfdisk losetup openssl cpio gzip zstd resize2fs
OUTDIR=$(cd "$(dirname "$OUT")" && pwd); OUT=$OUTDIR/$(basename "$OUT")
if on_windows "$OUTDIR" || on_windows "$IMG"; then fail "work in your Linux directory (e.g. ~/oradio-image), not under /mnt"; fi
S=$(cd "$(dirname "$IMG")" && pwd)/keys
[ -f "$S/swu-private.pem" ] || fail "no keys in $S"
DISK=${AB_DISK:-/dev/mmcblk0p}

W=$(mktemp -d "$OUTDIR/swu.XXXXXX")
cleanup() {
  set +e
  mountpoint -q "${W:?}/m" && umount "${W:?}/m"
  for l in "${LOOPS[@]}"; do losetup -d "$l"; done
  rm -r --one-file-system "${W:?}"
}
trap cleanup EXIT
mkdir "$W/m" "$W/swu"

extract() { local s z; read -r s z < <(part "$IMG" "$1"); dd if="$IMG" of="$2" bs=1M iflag=skip_bytes,count_bytes skip=$((s*512)) count=$((z*512)) conv=sparse status=none; }
echo "Reading partitions..."
extract 2 "$W/boot.vfat"; extract 5 "$W/rootfs.ext4"
LO=$(losetup -f --show "$W/rootfs.ext4"); LOOPS+=("$LO"); mount "$LO" "$W/m"
# always take the latest A/B tools along, also when the image is older
install_tools "$W/m"
C=$(cat "$W/m/etc/oradio-ab/compression" 2>/dev/null || echo zlib)
echo "$VERSION" > "$W/m/etc/oradio-ab/version"
if [ "$FAULT" = app ]; then
  if [ "$(cat "$W/m/etc/oradio-ab/service")" = oradio.service ]; then
    printf 'raise SystemExit("broken version")\n' > "$W/m/home/pi/Oradio4/Main/oradio_control.py"
  else
    printf '#!/bin/sh\necho "broken version"; exit 1\n' > "$W/m/usr/local/sbin/ab-demo"
  fi
fi
umount "$W/m"; shrink "$LO"; losetup -d "$LO"; LOOPS=()
truncate -s "${FSMB}M" "$W/rootfs.ext4"
echo "Packing (takes a few minutes)..."
pack() { if [ "$C" = zstd ]; then zstd -q -T0 -19 -c "$1"; else gzip -9 -c "$1"; fi; }
pack "$W/boot.vfat"   > "$W/swu/boot.img.z"
pack "$W/rootfs.ext4" > "$W/swu/rootfs.img.z"

# Runs on the Pi, after the images are written
cat > "$W/post-install.sh" <<'POST'
#!/bin/sh
# Makes cmdline.txt and fstab fit the slot and carries over the identity of the Pi
[ "$1" = postinst ] || exit 0
set -e
DISK=@DISK@
BOOT=@BOOT@; ROOT=@ROOT@; ROOTARG=@ROOTARG@
M=$(mktemp -d)
cleanup() { sync; umount "$M/b" 2>/dev/null; umount "$M/r" 2>/dev/null; rmdir "$M/b" "$M/r" "$M" 2>/dev/null; return 0; }
trap cleanup EXIT
mkdir "$M/b" "$M/r"
# rootfs is shipped as small as possible: first grow it to the whole partition
e2fsck -fy "$DISK$ROOT" >/dev/null 2>&1 || [ $? -le 1 ]
resize2fs "$DISK$ROOT" >/dev/null 2>&1
mount "$DISK$BOOT" "$M/b"; mount "$DISK$ROOT" "$M/r"
sed -i "s|root=[^ ]*|root=/dev/mmcblk0p$ROOTARG|" "$M/b/cmdline.txt"
grep -q "root=/dev/mmcblk0p$ROOTARG " "$M/b/cmdline.txt"
# spaces or tabs: optimize_boot_time.sh writes the /boot/firmware line with tabs
sed -i -E "s|^/dev/mmcblk0p[0-9]+([[:space:]]+/[[:space:]])|/dev/mmcblk0p$ROOT\1|; s|^/dev/mmcblk0p[0-9]+([[:space:]]+/boot/firmware[[:space:]])|/dev/mmcblk0p$BOOT\1|" "$M/r/etc/fstab"
grep -qE "^/dev/mmcblk0p$ROOT[[:space:]]+/[[:space:]]" "$M/r/etc/fstab"
grep -qE "^/dev/mmcblk0p$BOOT[[:space:]]+/boot/firmware[[:space:]]" "$M/r/etc/fstab"
cp -p /etc/ssh/ssh_host_* "$M/r/etc/ssh/"
cp -p /etc/machine-id "$M/r/etc/machine-id"
# wifi profiles live on /data when both versions keep them there. A copy in the slot would then
# only stay behind, with its password, after someone removes the network.
NM=/etc/NetworkManager/system-connections
if ! { mountpoint -q "$NM" && grep -qxF "$NM" "$M/r/etc/oradio-ab/keep" 2>/dev/null; } && [ -d "$NM" ]; then
  cp -a "$NM/." "$M/r$NM/"
fi
POST
for s in a b; do
  if [ $s = a ]; then B=2 R=5; else B=3 R=6; fi
  A=$R; if [ "$FAULT" = boot ]; then A=9; fi
  sed "s|@DISK@|$DISK|; s|@BOOT@|$B|; s|@ROOT@|$R|; s|@ROOTARG@|$A|" "$W/post-install.sh" > "$W/swu/post-install-$s.sh"
done

cd "$W/swu"
checksum() { sha256sum "$1" | cut -d' ' -f1; }
SB=$(checksum boot.img.z); SR=$(checksum rootfs.img.z)
slot() { cat <<SLOT
    slot-$1: {
      images: (
        { filename = "boot.img.z"; device = "$DISK$2"; type = "raw"; compressed = "$C"; installed-directly = true; sha256 = "$SB"; },
        { filename = "rootfs.img.z"; device = "$DISK$3"; type = "raw"; compressed = "$C"; installed-directly = true; sha256 = "$SR"; }
      );
      scripts: ( { filename = "post-install-$1.sh"; type = "shellscript"; sha256 = "$(checksum "post-install-$1.sh")"; } );
    };
SLOT
}
cat > sw-description <<SW
software =
{
  version = "$VERSION";
  bootloader_transaction_marker = false;
  bootloader_state_marker = false;
  hardware-compatibility: [ "1.0" ];
  stable = {
$(slot a 2 5)
$(slot b 3 6)
  };
}
SW
PRIV=$S/swu-private.pem; PUB=$S/swu-cert.pem
if [ "$FAULT" = signature ]; then
  PRIV=$W/x.pem; PUB=$W/x.crt
  openssl req -x509 -newkey rsa:3072 -nodes -days 3650 -subj "/CN=Foreign" -addext extendedKeyUsage=emailProtection -keyout "$PRIV" -out "$PUB" 2>/dev/null
fi
openssl cms -sign -in sw-description -out sw-description.sig -signer "$PUB" -inkey "$PRIV" -outform DER -nosmimecap -binary
printf '%s\n' sw-description sw-description.sig post-install-a.sh post-install-b.sh boot.img.z rootfs.img.z | cpio -o -H crc --quiet > "$OUT"
cd /
if [ -n "${SUDO_UID:-}" ]; then chown "$SUDO_UID:$SUDO_GID" "$OUT"; fi
echo "Done: $OUT ($C, $(du -h "$OUT" | cut -f1), version $VERSION${FAULT:+, FAULT: $FAULT})"
