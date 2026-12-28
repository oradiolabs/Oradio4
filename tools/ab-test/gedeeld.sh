# shellcheck shell=bash
# Hulpfuncties voor maak-testimage.sh en maak-swu.sh
fout() { echo "FOUT: $*" >&2; exit 1; }
opwin() { case $(stat -f -c %T "$1") in v9fs|9p) return 0 ;; *) return 1 ;; esac; }
nodig() {
  local c
  for c in "$@"; do command -v "$c" >/dev/null || fout "$c ontbreekt. Voer uit: sudo apt install -y fdisk dosfstools e2fsprogs xz-utils openssl openssh-client cpio zstd git qemu-user-static binfmt-support"; done
}
# part IMAGE NR -> "start grootte" in sectoren
part() { sfdisk -d "$1" | sed -nE "s/^.*[^0-9]$2 : start= *([0-9]+), size= *([0-9]+),.*/\1 \2/p"; }
GEREEDSCHAP=(ab-update ab-schijf ab-demo ab-naam ab-geluid)
DIENSTEN=(ab-keur ab-schijf ab-demo ab-naam ab-geluid)
# gereedschap ROOTMAP: zet de nieuwste A/B-scripts en -services in een rootfs
gereedschap() {
  local n w=$1/etc/systemd/system
  for n in "${GEREEDSCHAP[@]}"; do install -m 755 "$HIER/pi/$n" "$1/usr/local/sbin/"; done
  for n in "${DIENSTEN[@]}"; do install -m 644 "$HIER/pi/$n.service" "$w/"; done
  mkdir -p "$w"/{sysinit,basic,multi-user}.target.wants
  ln -sf ../ab-schijf.service "$w/sysinit.target.wants/"
  ln -sf ../ab-keur.service "$w/basic.target.wants/"
  rm -f "$w"/multi-user.target.wants/ab-{demo,naam,geluid}.service
  if [ "$(cat "$1/etc/oradio-ab/service" 2>/dev/null || echo ab-demo.service)" = ab-demo.service ]; then
    ln -sf ../ab-demo.service "$w/multi-user.target.wants/"
  fi
  if [ "$(cat "$1/etc/oradio-ab/soort" 2>/dev/null)" = oradio ]; then
    ln -sf ../ab-geluid.service "$w/multi-user.target.wants/"
  else
    ln -sf ../ab-naam.service "$w/multi-user.target.wants/"
  fi
}
# krimp BLOKAPPARAAT: maakt ext4 zo klein mogelijk + 64 MiB ruimte; zet FSMB
krimp() {
  local b
  e2fsck -fy "$1" >/dev/null 2>&1 || [ $? -le 1 ] || fout "e2fsck mislukt"
  resize2fs -M "$1" >/dev/null 2>&1; resize2fs -M "$1" >/dev/null 2>&1 || fout "krimpen mislukt"
  b=$(dumpe2fs -h "$1" 2>/dev/null | sed -n 's/^Block count: *//p')
  FSMB=$(( b*4/1024 + 1 + 64 ))
  resize2fs "$1" "${FSMB}M" >/dev/null 2>&1 || fout "krimpen mislukt"
}
LOOPS=()
# lo IMAGE NR [-r] -> zet LO
lo() {
  local s z; read -r s z < <(part "$1" "$2")
  [ -n "${s:-}" ] || fout "partitie $2 niet gevonden in $1"
  # shellcheck disable=SC2086
  LO=$(losetup -f --show ${3:-} -o $((s*512)) --sizelimit $((z*512)) "$1") || fout "losetup mislukt"
  LOOPS+=("$LO")
}
# cmdline en fstab voor een slot: slotbestanden BOOTMAP ROOTMAP BOOTNR ROOTNR
slotbestanden() {
  echo "console=serial0,115200 console=tty1 root=/dev/mmcblk0p$4 rootfstype=ext4 fsck.repair=yes rootwait panic=10" > "$1/cmdline.txt"
  cat > "$2/etc/fstab" <<FSTAB
proc            /proc           proc  defaults                0 0
/dev/mmcblk0p$4  /               ext4  defaults,noatime        0 1
/dev/mmcblk0p$3  /boot/firmware  vfat  defaults,noauto,x-systemd.automount,x-systemd.idle-timeout=60 0 0
/dev/mmcblk0p1  /control        vfat  noauto,sync             0 0
/dev/mmcblk0p7  /data           ext4  noauto,noatime          0 0
FSTAB
}
