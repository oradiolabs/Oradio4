# shellcheck shell=bash disable=SC2154
# Installeert Oradio4 in de image door het gewone oradio_install.sh te draaien in de
# chroot. Wordt ingelezen door maak-testimage.sh; start via maak-oradio-image.sh.
# Opdrachten die een draaiende Pi nodig hebben worden tijdelijk vervangen (NEP).
echo "Oradio4 inbouwen: $ORADIO_REF uit $ORADIO_BRON"
HUIS=home/pi; OR=$HUIS/Oradio4

# --- sudo werkt onder emulatie alleen als qemu de rechten van het programma overneemt (vlag C) ---
if [ "$(uname -m)" != aarch64 ]; then
  Q=$(command -v qemu-aarch64-static)
  printf '%s' ':ab-aarch64:M::\x7f\x45\x4c\x46\x02\x01\x01\x00\x00\x00\x00\x00\x00\x00\x00\x00\x02\x00\xb7\x00:\xff\xff\xff\xff\xff\xff\xff\x00\xff\xff\xff\xff\xff\xff\xff\xff\xfe\xff\xff\xff:'"$Q"':OCF' > /proc/sys/fs/binfmt_misc/register || fout "kan de emulatie niet instellen"
  BINFMT_EIGEN=1
fi
hostregel=$(cat "$r/etc/hostname" 2>/dev/null || echo raspberrypi)
grep -q "[[:space:]]$hostregel" "$r/etc/hosts" || echo "127.0.1.1	$hostregel" >> "$r/etc/hosts"
chroot "$r" runuser -u pi -- sudo -n true || fout "sudo werkt niet in de image"

# --- broncode ---
K=$(mktemp -d); printf '[safe]\n\tdirectory = *\n' > "$K/.gitconfig"
HOME=$K git clone -q "$ORADIO_BRON" "$K/bron" || fout "kan $ORADIO_BRON niet ophalen"
HOME=$K git -C "$K/bron" checkout -q "$ORADIO_REF" 2>/dev/null || HOME=$K git -C "$K/bron" checkout -q "origin/$ORADIO_REF" || fout "versie '$ORADIO_REF' bestaat niet in $ORADIO_BRON"
echo "  commit: $(HOME=$K git -C "$K/bron" log -1 --format='%h %ad %s' --date=short)"
# zonder branch kan het versielog geen naam tonen
HOME=$K git -C "$K/bron" symbolic-ref -q HEAD >/dev/null || HOME=$K git -C "$K/bron" checkout -q -B "image-${ORADIO_REF//\//-}"
[ -f "$K/bron/oradio_install.sh" ] || fout "geen oradio_install.sh in deze versie"
[ ! -e "$r/$OR" ] || fout "$OR bestaat al in de image"
mv "$K/bron" "$r/$OR"; rm -r "${K:?}"
chroot "$r" chown -R pi:pi "/$OR"

# --- NEP: vervangers in /usr/local/sbin, dat vooraan staat in het zoekpad van sudo ---
KVER=$(find "$r/usr/lib/modules" -mindepth 1 -maxdepth 1 -name '*v8' -printf '%f\n' 2>/dev/null | head -n 1)
NEP=(systemctl hostnamectl udevadm amixer aplay modprobe modinfo dtparam)
for n in "${NEP[@]}"; do [ ! -e "$r/usr/local/sbin/$n" ] || fout "/usr/local/sbin/$n bestaat al"; done
for n in udevadm amixer aplay modprobe dtparam; do printf '#!/bin/sh\nexit 0\n' > "$r/usr/local/sbin/$n"; done
printf '#!/bin/sh\n[ "$1" = set-hostname ] && echo "$2" > /etc/hostname\nexit 0\n' > "$r/usr/local/sbin/hostnamectl"
printf '#!/bin/sh\nexec /usr/sbin/modinfo -k "%s" "$@"\n' "${KVER:-geen}" > "$r/usr/local/sbin/modinfo"
cat > "$r/usr/local/sbin/systemctl" <<'NEPSC'
#!/bin/bash
# Bouwversie: in- en uitschakelen gebeurt echt, starten en stoppen niet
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
         gevonden=''
         for d in /etc /usr/lib; do [ -f "$d/systemd/system/$u" ] && { cat "$d/systemd/system/$u"; gevonden=1; break; }; done
         [ -n "$gevonden" ] || exit 1
       done ;;
  is-active) if [ "${rest[0]:-}" = ssh.socket ]; then echo active; else echo inactive; exit 3; fi ;;
  is-system-running) echo running ;;
esac
exit 0
NEPSC
for n in "${NEP[@]}"; do chmod 755 "$r/usr/local/sbin/$n"; done

# alleen wat echt nodig is: mpd beveelt een grafische omgeving, videodrivers en spraakmodellen aan
echo 'APT::Install-Recommends "false";' > "$r/etc/apt/apt.conf.d/99ab-bouw"

# --- installeren: eerste deel, en het deel dat anders na de herstart draait ---
OMG=(HOME=/home/pi USER=pi LOGNAME=pi SHELL=/bin/bash TERM=dumb LANG=C.UTF-8 PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin)
for v in http_proxy https_proxy HTTP_PROXY HTTPS_PROXY SSL_CERT_FILE; do if [ -n "${!v:-}" ]; then OMG+=("$v=${!v}"); fi; done
VERVOLG=$r/etc/systemd/system/oradio-install-continue.service
LOGB=$UITMAP/oradio-install.log; : > "$LOGB"
installatie() {
  chroot "$r" runuser -u pi -- env -i "${OMG[@]}" bash "/$OR/oradio_install.sh" "$@" < /dev/null >> "$LOGB" 2>&1 ||
    { tail -n 30 "$LOGB"; fout "oradio_install.sh mislukte; zie $LOGB"; }
}
# sudo zoekt de naam van de bouwcomputer op; zonder deze regel wacht elke opdracht daarop
echo "127.0.0.1	$(hostname) # bouw" >> "$r/etc/hosts"
echo "  oradio_install.sh draait (kan 10 tot 30 minuten duren; volg met: tail -f $LOGB)"
installatie
if [ -f "$VERVOLG" ]; then installatie --continue; fi
grep -q 'Installation completed\. Rebooting' "$LOGB" || { tail -n 30 "$LOGB"; fout "de installatie is niet tot het einde gekomen; zie $LOGB"; }
grep -aE 'Failed|failed to|incomplete|ABORT' "$LOGB" | sed 's/\x1b\[[0-9;]*m//g; s/^/  LET OP: /' || true

sed -i '/# bouw$/d' "$r/etc/hosts"
rm -f "$r/etc/apt/apt.conf.d/99ab-bouw"
for n in "${NEP[@]}"; do rm "$r/usr/local/sbin/$n"; done
if [ -n "${BINFMT_EIGEN:-}" ]; then echo -1 > /proc/sys/fs/binfmt_misc/ab-aarch64; BINFMT_EIGEN=; fi

# --- aanpassingen voor A/B ---
rm -f "$r/etc/rc.local"                       # zou slot A over de hele kaart kunnen laten groeien
grep -q '^kernel_watchdog_timeout=' "$b/config.txt" || printf '\n[all]\n# A/B-updates: vastloper tijdens het opstarten -> terug naar het vorige slot\nkernel_watchdog_timeout=60\n' >> "$b/config.txt"
if grep -q '^auto_initramfs=0' "$b/config.txt"; then rm -f "$b"/initramfs*; fi
mkdir -p "$r/var/lib/systemd/rfkill"; echo 0 > "$r/var/lib/systemd/rfkill/platform-3f300000.mmcnr:wlan"
# blijft op /data staan, voor beide slots
printf '%s\n' /etc/NetworkManager/system-connections /var/lib/mpd /var/lib/alsa "/$OR/logging" > "$r/etc/oradio-ab/bewaren"
echo oradio > "$r/etc/oradio-ab/soort"
if [ -n "${ORADIO_KAAL:-}" ]; then
  echo ab-demo.service > "$r/etc/oradio-ab/service"
  rm -f "$r/etc/systemd/system/multi-user.target.wants/oradio.service"
  ln -sf /dev/null "$r/etc/systemd/system/oradio-crash.service"    # geen crashmeldingen naar RMS vanaf een testbord
else
  echo oradio.service > "$r/etc/oradio-ab/service"
fi
gereedschap "$r"
# oradio_install.sh kiest voor ssh.socket; dan mag ssh.service niet ook zelf starten
if [ -L "$r/etc/systemd/system/sockets.target.wants/ssh.socket" ]; then rm -f "$r/etc/systemd/system/multi-user.target.wants/ssh.service"; fi
# uniek per apparaat: worden bij de eerste start gemaakt en gaan daarna mee met updates
rm -f "$r"/etc/ssh/ssh_host_*; : > "$r/etc/machine-id"

# --- alleen nodig bij het bouwen ---
for m in .git .github tests oradiotest reports Documents tools/tts_mp3 tools/ab-test module_test/__pycache__; do
  if [ -e "$r/$OR/$m" ]; then rm -r "${r:?}/${OR:?}/$m"; fi
done
if [ -d "$r/$OR/logging" ]; then find "${r:?}/$OR/logging" -type f -delete; fi
if [ -d "$r/$HUIS/.cache" ]; then rm -r "${r:?}/$HUIS/.cache"; fi
rm -f "$r/usr/local/bin/uv" "$r/usr/local/bin/uvx" "$r/var/lib/oradio/apt-update-stamp" "$VERVOLG"

# --- controle: hier en nog eens na het afslanken ---
controleer_oradio() {
  local f
  local CONTROLE=(etc/mpd.conf etc/asound.conf etc/systemd/system/oradio.service usr/local/sbin/usb-drive.sh etc/udev/rules.d/99-local.rules var/log/oradio_sw_version.log "$OR/Main/oradio_control.py")
  for f in "${CONTROLE[@]}"; do [ -s "$r/$f" ] || fout "$f ontbreekt na de installatie"; done
  grep -q 'root=/dev/mmcblk0p5 ' "$b/cmdline.txt" || fout "cmdline.txt heeft geen goede root="
  if [ "$(wc -l < "$b/cmdline.txt")" -gt 1 ]; then fout "cmdline.txt heeft meer dan een regel"; fi
  if [ -n "$KVER" ]; then grep -q 'snd_bcm2835' "$r/etc/modprobe.d/oradio-boot-blacklist.conf" || fout "module-blokkades ontbreken"; fi
  # programma's moeten al hun bibliotheken vinden, en MPD de formaten die Oradio nodig heeft
  local mis kan
  mis=$(chroot "$r" ldd /usr/bin/mpd /usr/bin/mpc /usr/bin/aplay /usr/bin/amixer /usr/bin/swupdate /usr/bin/curl /usr/bin/jq /usr/sbin/NetworkManager /usr/sbin/avahi-daemon /usr/sbin/sshd /usr/sbin/iptables 2>&1 | grep -E 'not found|No such file' || true)
  [ -z "$mis" ] || fout "ontbrekende bibliotheken: $mis"
  kan=$(chroot "$r" mpd --version 2>&1 || true)
  for f in ' mp3' ' flac' ' aac' '\[vorbis\]' ' alsa' 'curl' 'https://'; do grep -q -- "$f" <<<"$kan" || fout "MPD mist ondersteuning voor '$f'"; done
  chroot "$r" runuser -u pi -- /home/pi/.venv/bin/python3 -c 'import fastapi, uvicorn, mpd, nmcli, multipart, concurrent_log_handler, jinja2, requests, socks, watchdog, dbus, gi' || fout "Python-omgeving is niet compleet"
  echo "  $(sed -n 's/.*"gitinfo": "\(.*\)".*/versie: \1/p' "$r/var/log/oradio_sw_version.log")"
}
controleer_oradio
