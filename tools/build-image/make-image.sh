#!/usr/bin/env bash
# Makes an A/B image with SWUpdate from Raspberry Pi OS Lite (64-bit).
# Usage:  sudo bash make-image.sh raspios-lite.img[.xz] oradio.img
#   p1 firmware + autoboot.txt | p2/p3 boot A/B | p5/p6 rootfs A/B | p7 data
# The image holds only p1, p2 and p5. The Pi makes p6 and p7 itself at the first boot;
# slot B (p3 + p6) is filled by the first update. A .img.xz is written next to the .img.
# The signing keys go in the directory 'keys' next to the output.
# Building without questions (GitHub Actions), with environment variables:
#   AB_PASSWORD     password for user pi, or its hash made with 'openssl passwd -6'
#   AB_VERSION      version number the image reports (default 1.0)
#   AB_FIXED_KEY=1  stop when keys/swu-cert.pem is missing, do not make one; accept only a hash
# The build needs only swu-cert.pem; swu-private.pem is for make-swu.sh.
set -euo pipefail
HERE=$(cd "$(dirname "$(readlink -f "$0")")" && pwd)
. "$HERE/common.sh"
SRC=${1:?"usage: sudo bash $0 raspios-lite.img[.xz] oradio.img"}
OUT=${2:?"usage: sudo bash $0 raspios-lite.img[.xz] oradio.img"}
[ "$(id -u)" = 0 ] || fail "run this script with sudo"
[ -f "$SRC" ] || fail "source file not found: $SRC"
[ ! -e "$OUT" ] || fail "$OUT already exists; remove it or choose another name"
need sfdisk losetup mkfs.vfat mkfs.ext4 xz openssl ssh-keygen
AB_VERSION=${AB_VERSION:-1.0}
[[ $AB_VERSION =~ ^[0-9]+(\.[0-9]+)*$ ]] || fail "version number must look like 1.2.3"
OUTDIR=$(cd "$(dirname "$OUT")" && pwd)
if on_windows "$OUTDIR"; then fail "put the output in your Linux directory (e.g. ~/oradio-image), not under /mnt"; fi
if [[ $SRC != *.xz ]] && on_windows "$SRC"; then fail "copy $SRC to your Linux directory first"; fi
if [ -z "${AB_WITHOUT_VFAT:-}" ]; then
  modprobe vfat 2>/dev/null || true
  grep -qw vfat /proc/filesystems || fail "this kernel has no vfat (WSL2: 'wsl --update' in PowerShell)"
fi

if [ -n "${AB_PASSWORD:-}" ]; then
  PW=$AB_PASSWORD
else
  read -rsp "Choose a password for user pi: " PW; echo
fi
unset AB_PASSWORD    # do not pass it on to the programs that run after this
PW=${PW//[$'\r\n']/}    # a line end copied along with the hash
[ -n "$PW" ] || fail "an empty password is not allowed"
if [[ $PW =~ ^\$6\$[./A-Za-z0-9]{1,16}\$[./A-Za-z0-9]{86}$ ]]; then
  HASH=$PW
elif [ -n "${AB_FIXED_KEY:-}" ]; then
  # GitHub hides the text of a secret everywhere, also inside file names: a plain word breaks the build
  fail "PI_PASSWORD must be a hash that starts with \$6\$; make it with: openssl passwd -6"
else
  HASH=$(printf '%s' "$PW" | openssl passwd -6 -stdin)
fi
unset PW

W=$(mktemp -d "$OUTDIR/image.XXXXXX"); DONE=
DIRS=(ctl bootA rootA sboot sroot)
cleanup() {
  set +e
  local m l
  for m in rootA/boot/firmware rootA/dev/pts rootA/dev rootA/sys rootA/proc "${DIRS[@]}"; do
    mountpoint -q "${W:?}/$m" && umount "${W:?}/$m"
  done
  [ -z "${OWN_BINFMT:-}" ] || echo -1 > /proc/sys/fs/binfmt_misc/ab-aarch64
  for l in "${LOOPS[@]}"; do losetup -d "$l"; done
  rm -f "${W:?}/src.img" "${W:?}/before.txt" "${W:?}/after.txt" "${W:?}/purge.txt"
  for m in "${DIRS[@]}"; do [ -d "${W:?}/$m" ] && rmdir "${W:?}/$m"; done
  rmdir "${W:?}"
  [ -n "$DONE" ] || { rm -f "${OUT:?}"; echo "Aborted; incomplete image removed." >&2; }
}
trap cleanup EXIT

# --- keys: made once and then reused, so older .swu packages stay valid ---
S=$OUTDIR/keys
if [ ! -f "$S/swu-cert.pem" ]; then
  [ -z "${AB_FIXED_KEY:-}" ] || fail "no swu-cert.pem in $S"
  [ ! -f "$S/swu-private.pem" ] || fail "$S has swu-private.pem but no swu-cert.pem"
  echo "Making keys in $S..."
  mkdir -p "$S"; chmod 700 "$S"
  # valid from 2020: a Pi without clock and network must be able to check the signature too
  CA=$(mktemp -d); : > "$CA/index"; echo 01 > "$CA/serial"
  openssl req -newkey rsa:3072 -nodes -keyout "$CA/private.pem" -out "$CA/csr" -subj "/CN=Oradio update signing" 2>/dev/null
  cat > "$CA/cnf" <<CNF
[ca]
default_ca=c
[c]
database=$CA/index
serial=$CA/serial
new_certs_dir=$CA
default_md=sha256
policy=p
x509_extensions=e
[p]
commonName=supplied
[e]
basicConstraints=critical,CA:TRUE
keyUsage=critical,digitalSignature,keyCertSign
extendedKeyUsage=emailProtection
subjectKeyIdentifier=hash
CNF
  openssl ca -batch -notext -selfsign -config "$CA/cnf" -keyfile "$CA/private.pem" -in "$CA/csr" \
    -startdate 20200101000000Z -enddate 20491231235959Z -out "$S/swu-cert.pem" 2>/dev/null || fail "making the certificate failed"
  install -m 600 "$CA/private.pem" "$S/swu-private.pem"
  rm -r "${CA:?}"
fi
if [ ! -d "$S/ssh/etc/ssh" ]; then mkdir -p "$S/ssh/etc/ssh"; ssh-keygen -A -f "$S/ssh" >/dev/null; fi

case "$SRC" in
  *.xz) echo "Unpacking..."; xz -dc "$SRC" > "$W/src.img"; IMG=$W/src.img ;;
  *)    IMG=$SRC ;;
esac
for m in "${DIRS[@]}"; do mkdir "$W/$m"; done
lo "$IMG" 1 -r; mount -o ro "$LO" "$W/sboot"
lo "$IMG" 2 -r; mount -o ro,noload "$LO" "$W/sroot"
[ -f "$W/sboot/bootcode.bin" ] || fail "no bootcode.bin: is this really Raspberry Pi OS?"

M=2048
# The card layout is fixed once an Oradio is delivered: an update cannot change it, only
# writing the card again can. 5 GB leaves about 19 GB for /data on 32 GB, 4 GB on 16 GB.
SLOTMB=${AB_SLOT_MB:-5120}
CTL=$((64*M)); BOOT=$((256*M)); ROOT=$((SLOTMB*M))
P1=$((4*M)); P2=$((P1+CTL)); P3=$((P2+BOOT)); P4=$((P3+BOOT))
P5=$((P4+M)); END=$((P5+ROOT))
echo "Creating the image..."
truncate -s $(((END+M)*512)) "$OUT"
sfdisk -q "$OUT" <<PT
label: dos
unit: sectors
start=$P1, size=$CTL, type=c, bootable
start=$P2, size=$BOOT, type=c
start=$P3, size=$BOOT, type=c
start=$P4, size=$((END-P4)), type=f
start=$P5, size=$ROOT, type=83
PT
lo "$OUT" 1; mkfs.vfat -F 32 -n ABCTL "$LO" >/dev/null; mount "$LO" "$W/ctl"
lo "$OUT" 2; mkfs.vfat -F 32 -n BOOTA "$LO" >/dev/null; mount "$LO" "$W/bootA"
lo "$OUT" 5; ROOTLO=$LO; mkfs.ext4 -q -L rootfs "$LO"; mount "$LO" "$W/rootA"

cp "$W"/sboot/bootcode.bin "$W"/sboot/start*.elf "$W"/sboot/fixup*.dat "$W/ctl/"
: > "$W/ctl/config.txt"
printf '[all]\ntryboot_a_b=1\nboot_partition=2\n[tryboot]\nboot_partition=3\n' > "$W/ctl/autoboot.txt"

echo "Filling slot A..."
b=$W/bootA; r=$W/rootA
cp -r "$W"/sboot/. "$b/"
cp -a "$W"/sroot/. "$r/"
slot_files "$b" "$r" 2 5
grep -q '^kernel_watchdog_timeout=' "$b/config.txt" || printf '\n[all]\nkernel_watchdog_timeout=60\n' >> "$b/config.txt"
mkdir -p "$r"/{control,data,boot/firmware,etc/oradio-ab,usr/local/sbin,etc/sudoers.d,etc/ssh}
mkdir -p "$r"/etc/systemd/system/multi-user.target.wants "$r/etc/NetworkManager/system-connections"

# user pi: password, shell, sudo; no first-boot wizard or cloud-init
grep -q '^pi:' "$r/etc/shadow" || fail "user pi is missing in the base image"
sed -i "s|^pi:[^:]*:|pi:$HASH:|" "$r/etc/shadow"
sed -i -E 's|^(pi:.*:)[^:]*$|\1/bin/bash|' "$r/etc/passwd"
if [ ! -d "$r/home/pi" ]; then
  mkdir -p "$r/home/pi"
  if [ -d "$r/etc/skel" ]; then cp -r "$r/etc/skel/." "$r/home/pi/"; fi
  chown -R "$(sed -nE 's/^pi:[^:]*:([0-9]+):([0-9]+):.*/\1:\2/p' "$r/etc/passwd")" "$r/home/pi"
fi
echo 'pi ALL=(ALL) NOPASSWD: ALL' > "$r/etc/sudoers.d/010_pi-nopasswd"; chmod 440 "$r/etc/sudoers.d/010_pi-nopasswd"
ln -sf /dev/null "$r/etc/systemd/system/userconfig.service"
if [ -d "$r/etc/cloud" ]; then touch "$r/etc/cloud/cloud-init.disabled"; fi

# ssh; NetworkManager sets up a usb network adapter by itself
cp -p "$S"/ssh/etc/ssh/ssh_host_* "$r/etc/ssh/"; chown 0:0 "$r"/etc/ssh/ssh_host_*
rm -f "$r/etc/ssh/sshd_config.d/rename_user.conf"
ln -sf /dev/null "$r/etc/systemd/system/regenerate_ssh_host_keys.service"
ln -sf /usr/lib/systemd/system/ssh.service "$r/etc/systemd/system/multi-user.target.wants/ssh.service"

# A/B tools
install_tools "$r"
install -m 644 "$S/swu-cert.pem" "$r/etc/oradio-ab/swu-cert.pem"
echo ab-demo.service > "$r/etc/oradio-ab/service"
echo "$AB_VERSION" > "$r/etc/oradio-ab/version"

# --- install SWUpdate in the arm64 rootfs ---
echo "Installing SWUpdate in the image..."
if [ "$(uname -m)" != aarch64 ]; then
  need qemu-aarch64-static
  if ! chroot "$r" /bin/true 2>/dev/null; then
    mount -t binfmt_misc binfmt_misc /proc/sys/fs/binfmt_misc 2>/dev/null || true
    update-binfmts --enable qemu-aarch64 >/dev/null 2>&1 || true
    # register directly when the distribution did not (often so in WSL2)
    if ! chroot "$r" /bin/true 2>/dev/null && [ -f /usr/lib/binfmt.d/qemu-aarch64.conf ]; then
      grep '^:' /usr/lib/binfmt.d/qemu-aarch64.conf > /proc/sys/fs/binfmt_misc/register 2>/dev/null || true
    fi
  fi
  chroot "$r" /bin/true 2>/dev/null || fail "arm64 programs do not work in this Linux. Try: sudo apt install --reinstall qemu-user-static binfmt-support, then 'wsl --shutdown' in PowerShell and try again"
fi
mount -t proc proc "$r/proc"; mount -t sysfs sysfs "$r/sys"
mount --bind /dev "$r/dev"; mount --bind /dev/pts "$r/dev/pts"; mount --bind "$b" "$r/boot/firmware"
RESOLV=
if [ -e "$r/etc/resolv.conf" ] || [ -L "$r/etc/resolv.conf" ]; then RESOLV=1; mv "$r/etc/resolv.conf" "$r/etc/resolv.conf.ab"; fi
cat /etc/resolv.conf > "$r/etc/resolv.conf"
printf '#!/bin/sh\nexit 101\n' > "$r/usr/sbin/policy-rc.d"; chmod 755 "$r/usr/sbin/policy-rc.d"
AC=(chroot "$r" env DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8)
"${AC[@]}" apt-get -q update
"${AC[@]}" apt-get -q install -y --no-install-recommends swupdate
if [ -n "${ORADIO_REF:-}" ]; then . "$HERE/install-oradio.sh"; fi
if [ -z "${AB_FULL:-}" ]; then . "$HERE/slim-image.sh"; fi
if [ -n "${ORADIO_REF:-}" ]; then check_oradio >/dev/null; fi
"${AC[@]}" apt-get -q clean
HELP_TEXT=$("${AC[@]}" swupdate --help 2>&1 || true)
[[ $HELP_TEXT == *--no-state-marker* ]] || fail "unexpected version of swupdate"
rm -f "$r/usr/sbin/policy-rc.d" "$r/etc/resolv.conf"
if [ -n "$RESOLV" ]; then mv "$r/etc/resolv.conf.ab" "$r/etc/resolv.conf"; fi
# which compression can this SWUpdate handle?
if [[ $("${AC[@]}" ldd /usr/bin/swupdate) == *libzstd* ]]; then C=zstd; else C=zlib; fi
echo $C > "$r/etc/oradio-ab/compression"
umount "$r/boot/firmware" "$r/dev/pts" "$r/dev" "$r/sys" "$r/proc"
# we do not use SWUpdate's daemon and web interface (yet)
for u in swupdate.service swupdate.socket swupdate-progress.service; do ln -sf /dev/null "$r/etc/systemd/system/$u"; done

grep -q 'root=/dev/mmcblk0p5 ' "$b/cmdline.txt" || fail "cmdline.txt was changed unexpectedly"
[ -s "$b/kernel8.img" ] || fail "kernel8.img is missing in the boot partition"
# an early warning, long before a slot is really full
sync; USED=$(du -sxm "$r" | cut -f1); PCT=$((USED*100/SLOTMB))
echo "System: $USED MB, $PCT% of the slot of $SLOTMB MB"
if [ "$PCT" -ge 75 ]; then fail "the system fills $PCT% of a slot; the limit is 75%"; fi
if [ "$PCT" -ge 50 ]; then echo "${AB_FIXED_KEY:+::warning::}The system fills $PCT% of a slot; the build stops at 75%"; fi
umount "$r"
echo "Shrinking..."
shrink "$ROOTLO"
umount "$W/ctl" "$b"; sync
for l in "${LOOPS[@]}"; do losetup -d "$l"; done; LOOPS=()
truncate -s $((P5*512 + FSMB*1024*1024)) "$OUT"
DONE=1
echo "Compressing..."
xz -T0 -6 -k -f "$OUT"
if [ -n "${SUDO_UID:-}" ]; then chown "$SUDO_UID:$SUDO_GID" "$OUT" "$OUT.xz"; fi
echo "Done. Write to the SD card (32 GB, at least 16 GB): $OUT.xz ($(du -h "$OUT.xz" | cut -f1))"
echo "To write: $(($(stat -c %s "$OUT")/1000000)) MB. Keep $OUT for make-swu.sh and keep $S out of Git."
