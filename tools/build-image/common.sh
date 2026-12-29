# shellcheck shell=bash
# Helper functions for make-image.sh and make-swu.sh
fail() { echo "ERROR: $*" >&2; exit 1; }
on_windows() { case $(stat -f -c %T "$1") in v9fs|9p) return 0 ;; *) return 1 ;; esac; }
need() {
  local c
  for c in "$@"; do command -v "$c" >/dev/null || fail "$c is missing. Run: sudo apt install -y fdisk dosfstools e2fsprogs xz-utils openssl openssh-client cpio zstd git qemu-user-static binfmt-support"; done
}
# part IMAGE NR -> "start size" in sectors
part() { sfdisk -d "$1" | sed -nE "s/^.*[^0-9]$2 : start= *([0-9]+), size= *([0-9]+),.*/\1 \2/p"; }
TOOLS=(ab-update ab-disk ab-demo ab-hostname ab-sound)
SERVICES=(ab-check ab-disk ab-demo ab-hostname ab-sound)
# install_tools ROOTDIR: put the latest A/B scripts and services in a rootfs
install_tools() {
  local n w=$1/etc/systemd/system
  for n in "${TOOLS[@]}"; do install -m 755 "$HERE/pi/$n" "$1/usr/local/sbin/"; done
  for n in "${SERVICES[@]}"; do install -m 644 "$HERE/pi/$n.service" "$w/"; done
  mkdir -p "$w"/{sysinit,basic,multi-user}.target.wants
  ln -sf ../ab-disk.service "$w/sysinit.target.wants/"
  ln -sf ../ab-check.service "$w/basic.target.wants/"
  rm -f "$w"/multi-user.target.wants/ab-{demo,hostname,sound}.service
  if [ "$(cat "$1/etc/oradio-ab/service" 2>/dev/null || echo ab-demo.service)" = ab-demo.service ]; then
    ln -sf ../ab-demo.service "$w/multi-user.target.wants/"
  fi
  if [ "$(cat "$1/etc/oradio-ab/kind" 2>/dev/null)" = oradio ]; then
    ln -sf ../ab-sound.service "$w/multi-user.target.wants/"
  else
    ln -sf ../ab-hostname.service "$w/multi-user.target.wants/"
  fi
}
# shrink BLOCKDEVICE: make ext4 as small as possible + 64 MiB of space; sets FSMB
shrink() {
  local b
  e2fsck -fy "$1" >/dev/null 2>&1 || [ $? -le 1 ] || fail "e2fsck failed"
  resize2fs -M "$1" >/dev/null 2>&1; resize2fs -M "$1" >/dev/null 2>&1 || fail "shrinking failed"
  b=$(dumpe2fs -h "$1" 2>/dev/null | sed -n 's/^Block count: *//p')
  FSMB=$(( b*4/1024 + 1 + 64 ))
  resize2fs "$1" "${FSMB}M" >/dev/null 2>&1 || fail "shrinking failed"
  # free blocks still hold deleted files; discard makes them zero, so they compress to nothing
  e2fsck -fy -E discard "$1" >/dev/null 2>&1 || [ $? -le 1 ] || fail "e2fsck failed"
}
LOOPS=()
# lo IMAGE NR [-r] -> sets LO
lo() {
  local s z; read -r s z < <(part "$1" "$2")
  [ -n "${s:-}" ] || fail "partition $2 not found in $1"
  # shellcheck disable=SC2086
  LO=$(losetup -f --show ${3:-} -o $((s*512)) --sizelimit $((z*512)) "$1") || fail "losetup failed"
  LOOPS+=("$LO")
}
# cmdline and fstab for a slot: slot_files BOOTDIR ROOTDIR BOOTNR ROOTNR
slot_files() {
  echo "console=serial0,115200 console=tty1 root=/dev/mmcblk0p$4 rootfstype=ext4 fsck.repair=yes rootwait panic=10" > "$1/cmdline.txt"
  cat > "$2/etc/fstab" <<FSTAB
proc            /proc           proc  defaults                0 0
/dev/mmcblk0p$4  /               ext4  defaults,noatime        0 1
/dev/mmcblk0p$3  /boot/firmware  vfat  defaults,noauto,x-systemd.automount,x-systemd.idle-timeout=60 0 0
/dev/mmcblk0p1  /control        vfat  noauto,sync             0 0
/dev/mmcblk0p7  /data           ext4  noauto,noatime          0 0
FSTAB
}
