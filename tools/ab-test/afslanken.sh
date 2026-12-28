# shellcheck shell=bash disable=SC2154
# Haalt weg wat een Oradio op 3A+/Zero 2 W niet nodig heeft. Wordt door maak-testimage.sh
# ingelezen terwijl de chroot klaarstaat. Overslaan: AB_VOLLEDIG=1.
WEG='^(gcc|g\+\+|cpp|gdb|make|build-essential|dpkg-dev|binutils.*|linux-headers-.*|linux-kbuild-.*|gcc-[0-9]+.*|g\+\+-[0-9]+.*|cpp-[0-9]+.*|libstdc\+\+-[0-9]+-dev|libgcc-[0-9]+-dev|libc6-dev|linux-libc-dev|firmware-atheros|firmware-mediatek|firmware-libertas|rpi-eeprom|rpi-connect-lite|rpi-connect|mkvtoolnix|python3-typeshed|python-babel-localedata|sq|iso-codes|manpages.*|man-db|cloud-init|bluez|bluez-firmware|pi-bluetooth|rpicam-apps-lite|cifs-utils|ntfs-3g|network-manager-l10n|v4l-utils|strace)$'
# Deze mogen nooit verdwijnen, ook niet als gevolg van iets anders
HOUD='^(network-manager|openssh-server|swupdate|raspi-firmware|firmware-brcm80211|firmware-realtek|linux-image-.*v8|systemd|udev|sudo|python3|avahi-daemon|raspi-config|raspberrypi-sys-mods|wpasupplicant|e2fsprogs|fdisk|util-linux|dosfstools|curl|raspi-utils.*|wireless-regdb|alsa-utils|dnsmasq-base|iw|rfkill|logrotate|raspi-utils-core|libnss-mdns|python3-(jinja2|requests|rpi-lgpio|venv|gi|dbus|socks|watchdog)|mpd|mpc|caps|jq|lsof|iptables|parted|zstd|ca-certificates|systemd-timesyncd|kmod|procps|iproute2)$'
if [ -n "${ORADIO_REF:-}" ]; then WEG="${WEG%)\$}|git|git-man|python3-dev|python3\\.[0-9]+-dev|libpython3.*-dev|zlib1g-dev|libexpat1-dev)\$"; fi
VOOR=$(du -sxm "$r" | cut -f1)
echo "Afslanken..."
"${AC[@]}" dpkg-query -W -f '${db:Status-Abbrev} ${Package}\n' | sed -n 's/^ii  *//p' | sort > "$W/voor.txt"
mapfile -t KAND < <(grep -E "$WEG" "$W/voor.txt" | grep -v -- "-base$")
# onmisbare pakketten als 'handmatig' markeren, dan ruimt autoremove ze nooit op
# (cloud-init verwijderen zou anders bijvoorbeeld python3-jinja2 meenemen)
mapfile -t BLIJF < <(grep -E "$HOUD" "$W/voor.txt")
"${AC[@]}" apt-mark manual "${BLIJF[@]}" >/dev/null
# geraakt PAKKET... -> onmisbare pakketten die mee verwijderd zouden worden
geraakt() { "${AC[@]}" apt-get -s purge --autoremove "$@" 2>/dev/null | sed -nE 's/^(Purg|Remv) ([^ :]+).*/\2/p' | grep -E "$HOUD" || true; }
if [ ${#KAND[@]} -gt 0 ]; then
  if [ -n "$(geraakt "${KAND[@]}")" ]; then
    # alleen dan per pakket uitzoeken (traag onder emulatie)
    GOED=()
    for p in "${KAND[@]}"; do
      raakt=$(geraakt "$p")
      if [ -n "$raakt" ]; then echo "  $p blijft (nodig voor: ${raakt//$'\n'/ })"; else GOED+=("$p"); fi
    done
    KAND=("${GOED[@]}")
    [ -z "$(geraakt "${KAND[@]}")" ] || KAND=()
  fi
  if [ ${#KAND[@]} -gt 0 ]; then
    "${AC[@]}" apt-get -q -y purge --autoremove "${KAND[@]}" > "$W/purge.txt" 2>&1 || { tail -n 15 "$W/purge.txt"; fout "afslanken mislukt; bouw met AB_VOLLEDIG=1 om dit over te slaan"; }
  fi
fi
"${AC[@]}" dpkg-query -W -f '${db:Status-Abbrev} ${Package}\n' | sed -n 's/^ii  *//p' | sort > "$W/na.txt"
echo "  verwijderd: $(comm -23 "$W/voor.txt" "$W/na.txt" | tr '\n' ' ')"
if comm -23 "$W/voor.txt" "$W/na.txt" | grep -qE "$HOUD"; then fout "afslanken verwijderde een onmisbaar pakket"; fi
rm -f "$W/voor.txt" "$W/na.txt" "$W/purge.txt"
# Bibliotheken voor 3D-beeld: hangen via SDL aan mpd vast, maar worden pas geladen als er
# een venster wordt geopend. Alleen de bestanden weg, en alleen als mpd ze niet zelf laadt.
if [ -x "$r/usr/bin/mpd" ]; then
  laadt=$("${AC[@]}" ldd /usr/bin/mpd)
  while read -r p; do
    while read -r f; do
      if [ -f "$r$f" ] && [ ! -L "$r$f" ]; then
        if [[ $laadt == *"${f##*/}"* ]]; then echo "  $p blijft (mpd laadt ${f##*/})"; else rm -f "${r:?}$f"; echo "  $p: ${f##*/} verwijderd"; fi
      fi
    done < <("${AC[@]}" dpkg -L "$p" | grep -E '/(libLLVM|libgallium|libz3|libvulkan_|dri/)[^/]*\.so')
  done < <("${AC[@]}" dpkg-query -W -f '${db:Status-Abbrev} ${Package}\n' | sed -n 's/^ii  *//p' | grep -E '^(libllvm[0-9]+(t64)?|mesa-libgallium|libz3-4|mesa-vulkan-drivers|mesa-va-drivers)$')
fi
# Pi 5-kernel, documentatie, vertalingen en caches
find "${r:?}/usr/lib/modules" -mindepth 1 -maxdepth 1 -name '*2712' -exec rm -r {} + 2>/dev/null || true
find "$b" -maxdepth 1 \( -name 'kernel_2712.img' -o -name 'initramfs_2712' \) -delete
find "${r:?}/boot" -xdev -maxdepth 1 -name '*2712' -delete
find "${r:?}/usr/share/doc" "${r:?}/usr/share/man" "${r:?}/usr/share/info" "${r:?}/var/lib/apt/lists" "${r:?}/var/cache/apt" "${r:?}/var/log" -xdev -type f ! -name oradio_sw_version.log -delete 2>/dev/null || true
if [ -d "$r/usr/share/locale" ]; then find "${r:?}/usr/share/locale" -mindepth 1 -maxdepth 1 -type d ! -name 'en*' ! -name 'nl*' -exec rm -r {} +; fi
echo "  rootfs: van $VOOR naar $(du -sxm "$r" | cut -f1) MB"
