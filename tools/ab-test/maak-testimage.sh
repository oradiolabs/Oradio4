#!/usr/bin/env bash
# Maakt van Raspberry Pi OS Lite (64-bit) een A/B-testimage met SWUpdate.
# Gebruik:  sudo bash maak-testimage.sh raspios-lite.img[.xz] ab-test.img
#   p1 firmware + autoboot.txt | p2/p3 boot A/B | p5/p6 rootfs A/B | p7 data
# De image bevat alleen p1, p2 en p5. De Pi maakt p6 en p7 bij de eerste start zelf
# aan; slot B (p3 + p6) wordt gevuld door de eerste update. Naast de .img komt een .img.xz.
# Sleutels voor het ondertekenen komen in de map 'sleutels' naast de uitvoer.
set -euo pipefail
HIER=$(cd "$(dirname "$(readlink -f "$0")")" && pwd)
. "$HIER/gedeeld.sh"
SRC=${1:?"gebruik: sudo bash $0 raspios-lite.img[.xz] ab-test.img"}
OUT=${2:?"gebruik: sudo bash $0 raspios-lite.img[.xz] ab-test.img"}
[ "$(id -u)" = 0 ] || fout "start dit script met sudo"
[ -f "$SRC" ] || fout "bronbestand niet gevonden: $SRC"
[ ! -e "$OUT" ] || fout "$OUT bestaat al; verwijder het of kies een andere naam"
nodig sfdisk losetup mkfs.vfat mkfs.ext4 xz openssl ssh-keygen
UITMAP=$(cd "$(dirname "$OUT")" && pwd)
if opwin "$UITMAP"; then fout "zet de uitvoer in je Linux-map (bijv. ~/abtest), niet onder /mnt"; fi
if [[ $SRC != *.xz ]] && opwin "$SRC"; then fout "kopieer $SRC eerst naar je Linux-map"; fi
if [ -z "${AB_TEST_ZONDER_VFAT:-}" ]; then
  modprobe vfat 2>/dev/null || true
  grep -qw vfat /proc/filesystems || fout "deze kernel kent geen vfat (WSL2: 'wsl --update' in PowerShell)"
fi

read -rsp "Kies een wachtwoord voor gebruiker pi op de testkaart: " PW; echo
[ -n "$PW" ] || fout "leeg wachtwoord is niet toegestaan"
HASH=$(printf '%s' "$PW" | openssl passwd -6 -stdin); unset PW

W=$(mktemp -d "$UITMAP/abtest.XXXXXX"); KLAAR=
MAPPEN=(ctl bootA rootA sboot sroot)
cleanup() {
  set +e
  local m l
  for m in rootA/boot/firmware rootA/dev/pts rootA/dev rootA/sys rootA/proc "${MAPPEN[@]}"; do
    mountpoint -q "${W:?}/$m" && umount "${W:?}/$m"
  done
  [ -z "${BINFMT_EIGEN:-}" ] || echo -1 > /proc/sys/fs/binfmt_misc/ab-aarch64
  for l in "${LOOPS[@]}"; do losetup -d "$l"; done
  rm -f "${W:?}/src.img" "${W:?}/voor.txt" "${W:?}/na.txt" "${W:?}/purge.txt"
  for m in "${MAPPEN[@]}"; do [ -d "${W:?}/$m" ] && rmdir "${W:?}/$m"; done
  rmdir "${W:?}"
  [ -n "$KLAAR" ] || { rm -f "${OUT:?}"; echo "Afgebroken; onvolledige image verwijderd." >&2; }
}
trap cleanup EXIT

# --- sleutels: eenmalig, daarna hergebruikt zodat oude .swu's geldig blijven ---
S=$UITMAP/sleutels
if [ ! -f "$S/swu-prive.pem" ]; then
  echo "Sleutels aanmaken in $S..."
  mkdir -p "$S/ssh/etc/ssh"; chmod 700 "$S"
  # geldig vanaf 2020: een Pi zonder klok en netwerk moet de handtekening ook kunnen controleren
  CA=$(mktemp -d); : > "$CA/index"; echo 01 > "$CA/serial"
  openssl req -newkey rsa:3072 -nodes -keyout "$CA/prive.pem" -out "$CA/csr" -subj "/CN=Oradio AB test" 2>/dev/null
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
  openssl ca -batch -notext -selfsign -config "$CA/cnf" -keyfile "$CA/prive.pem" -in "$CA/csr" \
    -startdate 20200101000000Z -enddate 20491231235959Z -out "$S/swu-publiek.pem" 2>/dev/null || fout "certificaat maken mislukt"
  ssh-keygen -A -f "$S/ssh" >/dev/null
  install -m 600 "$CA/prive.pem" "$S/swu-prive.pem"
  rm -r "${CA:?}"
fi

case "$SRC" in
  *.xz) echo "Uitpakken..."; xz -dc "$SRC" > "$W/src.img"; IMG=$W/src.img ;;
  *)    IMG=$SRC ;;
esac
for m in "${MAPPEN[@]}"; do mkdir "$W/$m"; done
lo "$IMG" 1 -r; mount -o ro "$LO" "$W/sboot"
lo "$IMG" 2 -r; mount -o ro,noload "$LO" "$W/sroot"
[ -f "$W/sboot/bootcode.bin" ] || fout "geen bootcode.bin: is dit wel Raspberry Pi OS?"

M=2048
CTL=$((64*M)); BOOT=$((256*M)); ROOT=$((${AB_SLOT_MB:-4096}*M))   # slotgrootte ligt daarna vast
P1=$((4*M)); P2=$((P1+CTL)); P3=$((P2+BOOT)); P4=$((P3+BOOT))
P5=$((P4+M)); END=$((P5+ROOT))
echo "Image aanmaken..."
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

echo "Slot A vullen..."
b=$W/bootA; r=$W/rootA
cp -r "$W"/sboot/. "$b/"
cp -a "$W"/sroot/. "$r/"
slotbestanden "$b" "$r" 2 5
grep -q '^kernel_watchdog_timeout=' "$b/config.txt" || printf '\n[all]\nkernel_watchdog_timeout=60\n' >> "$b/config.txt"
mkdir -p "$r"/{control,data,boot/firmware,etc/oradio-ab,usr/local/sbin,etc/sudoers.d,etc/ssh}
mkdir -p "$r"/etc/systemd/system/multi-user.target.wants "$r/etc/NetworkManager/system-connections"

# gebruiker pi: wachtwoord, shell, sudo; geen eerste-start-wizard of cloud-init
grep -q '^pi:' "$r/etc/shadow" || fout "gebruiker pi ontbreekt in de bronimage"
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

# ssh en usb-netwerkdongle
cp -p "$S"/ssh/etc/ssh/ssh_host_* "$r/etc/ssh/"; chown 0:0 "$r"/etc/ssh/ssh_host_*
rm -f "$r/etc/ssh/sshd_config.d/rename_user.conf"
ln -sf /dev/null "$r/etc/systemd/system/regenerate_ssh_host_keys.service"
ln -sf /usr/lib/systemd/system/ssh.service "$r/etc/systemd/system/multi-user.target.wants/ssh.service"
install -m 600 "$HIER/pi/abtest-usb.nmconnection" "$r/etc/NetworkManager/system-connections/"

# A/B-gereedschap
gereedschap "$r"
install -m 644 "$S/swu-publiek.pem" "$r/etc/oradio-ab/swu-publiek.pem"
echo ab-demo.service > "$r/etc/oradio-ab/service"
echo 1.0 > "$r/etc/oradio-ab/versie"

# --- SWUpdate installeren in de arm64-rootfs ---
echo "SWUpdate installeren in de image..."
if [ "$(uname -m)" != aarch64 ]; then
  nodig qemu-aarch64-static
  if ! chroot "$r" /bin/true 2>/dev/null; then
    mount -t binfmt_misc binfmt_misc /proc/sys/fs/binfmt_misc 2>/dev/null || true
    update-binfmts --enable qemu-aarch64 >/dev/null 2>&1 || true
    # rechtstreeks aanmelden als de distributie dat niet deed (vaak zo in WSL2)
    if ! chroot "$r" /bin/true 2>/dev/null && [ -f /usr/lib/binfmt.d/qemu-aarch64.conf ]; then
      grep '^:' /usr/lib/binfmt.d/qemu-aarch64.conf > /proc/sys/fs/binfmt_misc/register 2>/dev/null || true
    fi
  fi
  chroot "$r" /bin/true 2>/dev/null || fout "arm64-programma's werken niet in deze Linux. Probeer: sudo apt install --reinstall qemu-user-static binfmt-support, dan 'wsl --shutdown' in PowerShell en opnieuw"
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
if [ -n "${ORADIO_REF:-}" ]; then . "$HIER/oradio-inbouwen.sh"; fi
if [ -z "${AB_VOLLEDIG:-}" ]; then . "$HIER/afslanken.sh"; fi
if [ -n "${ORADIO_REF:-}" ]; then controleer_oradio >/dev/null; fi
"${AC[@]}" apt-get -q clean
HULP=$("${AC[@]}" swupdate --help 2>&1 || true)
[[ $HULP == *--no-state-marker* ]] || fout "onverwachte versie van swupdate"
rm -f "$r/usr/sbin/policy-rc.d" "$r/etc/resolv.conf"
if [ -n "$RESOLV" ]; then mv "$r/etc/resolv.conf.ab" "$r/etc/resolv.conf"; fi
# welke compressie kan deze SWUpdate aan?
if [[ $("${AC[@]}" ldd /usr/bin/swupdate) == *libzstd* ]]; then C=zstd; else C=zlib; fi
echo $C > "$r/etc/oradio-ab/compressie"
umount "$r/boot/firmware" "$r/dev/pts" "$r/dev" "$r/sys" "$r/proc"
# de daemon en webinterface van SWUpdate gebruiken we (nog) niet
for u in swupdate.service swupdate.socket swupdate-progress.service; do ln -sf /dev/null "$r/etc/systemd/system/$u"; done

grep -q 'root=/dev/mmcblk0p5 ' "$b/cmdline.txt" || fout "cmdline.txt is onverwacht gewijzigd"
[ -s "$b/kernel8.img" ] || fout "kernel8.img ontbreekt in de bootpartitie"
sync; umount "$r"
echo "Verkleinen..."
krimp "$ROOTLO"
umount "$W/ctl" "$b"; sync
for l in "${LOOPS[@]}"; do losetup -d "$l"; done; LOOPS=()
truncate -s $((P5*512 + FSMB*1024*1024)) "$OUT"
KLAAR=1
echo "Comprimeren..."
xz -T0 -6 -k -f "$OUT"
if [ -n "${SUDO_UID:-}" ]; then chown "$SUDO_UID:$SUDO_GID" "$OUT" "$OUT.xz"; fi
echo "Klaar. Schrijf naar de SD-kaart (16 GB of groter): $OUT.xz ($(du -h "$OUT.xz" | cut -f1))"
echo "Te schrijven: $(($(stat -c %s "$OUT")/1000000)) MB. Bewaar $OUT voor maak-swu.sh en houd $S buiten Git."
