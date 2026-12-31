# shellcheck shell=bash disable=SC2154
# Installs Oradio4 in the image by running the normal oradio_install.sh in the
# chroot. Sourced by make-image.sh; start it through make-oradio-image.sh.
# Commands that need a running Pi are replaced temporarily (STUBS).
echo "Installing Oradio4 in the image: $ORADIO_REF from $ORADIO_SOURCE"
HOMEDIR=home/pi; OR=$HOMEDIR/Oradio4

# --- under emulation sudo only works when qemu takes over the program's rights (flag C) ---
if [ "$(uname -m)" != aarch64 ]; then
  Q=$(command -v qemu-aarch64-static)
  printf '%s' ':ab-aarch64:M::\x7f\x45\x4c\x46\x02\x01\x01\x00\x00\x00\x00\x00\x00\x00\x00\x00\x02\x00\xb7\x00:\xff\xff\xff\xff\xff\xff\xff\x00\xff\xff\xff\xff\xff\xff\xff\xff\xfe\xff\xff\xff:'"$Q"':OCF' > /proc/sys/fs/binfmt_misc/register || fail "cannot set up the emulation"
  OWN_BINFMT=1
fi
hostline=$(cat "$r/etc/hostname" 2>/dev/null || echo raspberrypi)
grep -q "[[:space:]]$hostline" "$r/etc/hosts" || echo "127.0.1.1	$hostline" >> "$r/etc/hosts"
chroot "$r" runuser -u pi -- sudo -n true || fail "sudo does not work in the image"

# --- source code ---
K=$(mktemp -d); printf '[safe]\n\tdirectory = *\n' > "$K/.gitconfig"
HOME=$K git clone -q "$ORADIO_SOURCE" "$K/source" || fail "cannot fetch $ORADIO_SOURCE"
# a branch that exists in the source only as origin/NAME does not come along with clone
if ! HOME=$K git -C "$K/source" checkout -q "$ORADIO_REF" 2>/dev/null; then
  HOME=$K git -C "$K/source" fetch -q "$ORADIO_SOURCE" "refs/remotes/origin/$ORADIO_REF:refs/heads/$ORADIO_REF" 2>/dev/null || true
fi
HOME=$K git -C "$K/source" checkout -q "$ORADIO_REF" 2>/dev/null || fail "version '$ORADIO_REF' does not exist in $ORADIO_SOURCE"
echo "  commit: $(HOME=$K git -C "$K/source" log -1 --format='%h %ad %s' --date=short)"
# without a branch the version log cannot show a name
HOME=$K git -C "$K/source" symbolic-ref -q HEAD >/dev/null || HOME=$K git -C "$K/source" checkout -q -B "image-${ORADIO_REF//\//-}"
[ -f "$K/source/oradio_install.sh" ] || fail "no oradio_install.sh in this version"
[ ! -e "$r/$OR" ] || fail "$OR already exists in the image"
mv "$K/source" "$r/$OR"; rm -r "${K:?}"
chroot "$r" chown -R pi:pi "/$OR"

# --- STUBS: replacements in /usr/local/sbin, which comes first in sudo's search path ---
KVER=$(find "$r/usr/lib/modules" -mindepth 1 -maxdepth 1 -name '*v8' -printf '%f\n' 2>/dev/null | head -n 1)
STUBS=(systemctl hostnamectl udevadm amixer aplay modprobe modinfo dtparam)
for n in "${STUBS[@]}"; do [ ! -e "$r/usr/local/sbin/$n" ] || fail "/usr/local/sbin/$n already exists"; done
for n in udevadm amixer aplay modprobe dtparam; do printf '#!/bin/sh\nexit 0\n' > "$r/usr/local/sbin/$n"; done
printf '#!/bin/sh\n[ "$1" = set-hostname ] && echo "$2" > /etc/hostname\nexit 0\n' > "$r/usr/local/sbin/hostnamectl"
printf '#!/bin/sh\nexec /usr/sbin/modinfo -k "%s" "$@"\n' "${KVER:-none}" > "$r/usr/local/sbin/modinfo"
cat > "$r/usr/local/sbin/systemctl" <<'STUB_EOF'
#!/bin/bash
# Build version: enabling and disabling is real, starting and stopping is not
export SYSTEMD_OFFLINE=1
arg=(); verb=''; rest=()
for a in "$@"; do
  [ "$a" = --now ] && continue
  arg+=("$a")
  case $a in -*) ;; *) if [ -z "$verb" ]; then verb=$a; else rest+=("$a"); fi ;; esac
done
case $verb in
  enable|disable|mask|unmask|is-enabled|list-unit-files) exec /usr/bin/systemctl "${arg[@]}" ;;
  cat) for u in "${rest[@]}"; do
         found=''
         for d in /etc /usr/lib; do [ -f "$d/systemd/system/$u" ] && { cat "$d/systemd/system/$u"; found=1; break; }; done
         [ -n "$found" ] || exit 1
       done ;;
  is-active) if [ "${rest[0]:-}" = ssh.socket ]; then echo active; else echo inactive; exit 3; fi ;;
  is-system-running) echo running ;;
esac
exit 0
STUB_EOF
for n in "${STUBS[@]}"; do chmod 755 "$r/usr/local/sbin/$n"; done

# only what is really needed: mpd recommends a desktop, video drivers and speech models
echo 'APT::Install-Recommends "false";' > "$r/etc/apt/apt.conf.d/99ab-build"

# --- install: the first part, and the part that normally runs after the reboot ---
BUILD_ENV=(HOME=/home/pi USER=pi LOGNAME=pi SHELL=/bin/bash TERM=dumb LANG=C.UTF-8 PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin)
for v in http_proxy https_proxy HTTP_PROXY HTTPS_PROXY SSL_CERT_FILE; do if [ -n "${!v:-}" ]; then BUILD_ENV+=("$v=${!v}"); fi; done
CONTINUE_UNIT=$r/etc/systemd/system/oradio-install-continue.service
BUILD_LOG=$OUTDIR/oradio-install.log; : > "$BUILD_LOG"
run_install() {
  chroot "$r" runuser -u pi -- env -i "${BUILD_ENV[@]}" bash "/$OR/oradio_install.sh" "$@" < /dev/null >> "$BUILD_LOG" 2>&1 ||
    { tail -n 30 "$BUILD_LOG"; fail "oradio_install.sh failed; see $BUILD_LOG"; }
}
# sudo looks up the name of the build machine; without this line every command waits for that
echo "127.0.0.1	$(hostname) # build" >> "$r/etc/hosts"
echo "  oradio_install.sh is running (can take 10 to 30 minutes; follow with: tail -f $BUILD_LOG)"
run_install
if [ -f "$CONTINUE_UNIT" ]; then run_install --continue; fi
grep -q 'Installation completed\. Rebooting' "$BUILD_LOG" || { tail -n 30 "$BUILD_LOG"; fail "the installation did not reach the end; see $BUILD_LOG"; }
grep -aE 'Failed|failed to|incomplete|ABORT' "$BUILD_LOG" | sed 's/\x1b\[[0-9;]*m//g; s/^/  NOTE: /' || true

sed -i '/# build$/d' "$r/etc/hosts"
rm -f "$r/etc/apt/apt.conf.d/99ab-build"
for n in "${STUBS[@]}"; do rm "$r/usr/local/sbin/$n"; done
if [ -n "${OWN_BINFMT:-}" ]; then echo -1 > /proc/sys/fs/binfmt_misc/ab-aarch64; OWN_BINFMT=; fi

# --- changes for A/B ---
rm -f "$r/etc/rc.local"                       # could grow slot A over the whole card
grep -q '^kernel_watchdog_timeout=' "$b/config.txt" || printf '\n[all]\n# A/B updates: hang during boot -> back to the previous slot\nkernel_watchdog_timeout=60\n' >> "$b/config.txt"
if grep -q '^auto_initramfs=0' "$b/config.txt"; then rm -f "$b"/initramfs*; fi
mkdir -p "$r/var/lib/systemd/rfkill"; echo 0 > "$r/var/lib/systemd/rfkill/platform-3f300000.mmcnr:wlan"
# stays on /data, for both slots; .ssh holds the SSH keys someone added with ssh-copy-id
chroot "$r" install -d -m 700 -o pi -g pi "/$HOMEDIR/.ssh"
printf '%s\n' /etc/NetworkManager/system-connections /var/lib/mpd /var/lib/alsa "/$OR/logging" "/$OR/state" "/$HOMEDIR/.ssh" > "$r/etc/oradio-ab/keep"
echo oradio > "$r/etc/oradio-ab/kind"
if [ -n "${ORADIO_BARE:-}" ]; then
  echo ab-demo.service > "$r/etc/oradio-ab/service"
  rm -f "$r/etc/systemd/system/multi-user.target.wants/oradio.service"
  ln -sf /dev/null "$r/etc/systemd/system/oradio-crash.service"    # no crash reports to RMS from a test board
else
  echo oradio.service > "$r/etc/oradio-ab/service"
fi
install_tools "$r"
# oradio_install.sh chooses ssh.socket; then ssh.service must not start by itself as well
if [ -L "$r/etc/systemd/system/sockets.target.wants/ssh.socket" ]; then rm -f "$r/etc/systemd/system/multi-user.target.wants/ssh.service"; fi
# unique per device: made at the first boot, and carried along by updates after that
rm -f "$r"/etc/ssh/ssh_host_*; : > "$r/etc/machine-id"

# --- only needed while building ---
for m in .git .github tests oradiotest reports Documents tools/tts_mp3 tools/build-image module_test/__pycache__; do
  if [ -e "$r/$OR/$m" ]; then rm -r "${r:?}/${OR:?}/$m"; fi
done
if [ -d "$r/$OR/logging" ]; then find "${r:?}/$OR/logging" -type f -delete; fi
if [ -d "$r/$HOMEDIR/.cache" ]; then rm -r "${r:?}/$HOMEDIR/.cache"; fi
rm -f "$r/usr/local/bin/uv" "$r/usr/local/bin/uvx" "$r/var/lib/oradio/apt-update-stamp" "$CONTINUE_UNIT"

# --- check: here and again after slimming ---
check_oradio() {
  local f
  local REQUIRED=(etc/mpd.conf etc/asound.conf etc/systemd/system/oradio.service usr/local/sbin/usb-drive.sh etc/udev/rules.d/99-local.rules var/log/oradio_sw_version.log "$OR/Main/oradio_control.py" "$OR/state")
  for f in "${REQUIRED[@]}"; do [ -s "$r/$f" ] || fail "$f is missing after the installation"; done
  grep -q 'root=/dev/mmcblk0p5 ' "$b/cmdline.txt" || fail "cmdline.txt has no valid root="
  if [ "$(wc -l < "$b/cmdline.txt")" -gt 1 ]; then fail "cmdline.txt has more than one line"; fi
  if [ -n "$KVER" ]; then grep -q 'snd_bcm2835' "$r/etc/modprobe.d/oradio-boot-blacklist.conf" || fail "module blacklist is missing"; fi
  # programs must find all their libraries, and MPD the formats Oradio needs
  local missing features
  missing=$(chroot "$r" ldd /usr/bin/mpd /usr/bin/mpc /usr/bin/aplay /usr/bin/amixer /usr/bin/swupdate /usr/bin/curl /usr/bin/jq /usr/sbin/NetworkManager /usr/sbin/avahi-daemon /usr/sbin/sshd /usr/sbin/iptables 2>&1 | grep -E 'not found|No such file' || true)
  [ -z "$missing" ] || fail "missing libraries: $missing"
  features=$(chroot "$r" mpd --version 2>&1 || true)
  for f in ' mp3' ' flac' ' aac' '\[vorbis\]' ' alsa' 'curl' 'https://'; do grep -q -- "$f" <<<"$features" || fail "MPD lacks support for '$f'"; done
  chroot "$r" runuser -u pi -- /home/pi/.venv/bin/python3 -c 'import fastapi, uvicorn, mpd, nmcli, multipart, concurrent_log_handler, jinja2, requests, socks, watchdog, dbus, gi, smbus2' || fail "Python environment is incomplete"
  echo "  $(sed -n 's/.*"gitinfo": "\(.*\)".*/version: \1/p' "$r/var/log/oradio_sw_version.log")"
}
check_oradio
