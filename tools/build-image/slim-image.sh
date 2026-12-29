# shellcheck shell=bash disable=SC2154
# Removes what an Oradio on a 3A+/Zero 2 W does not need. Sourced by make-image.sh
# while the chroot is ready. To skip: AB_FULL=1.
REMOVE='^(gcc|g\+\+|cpp|gdb|make|build-essential|dpkg-dev|binutils.*|linux-headers-.*|linux-kbuild-.*|gcc-[0-9]+.*|g\+\+-[0-9]+.*|cpp-[0-9]+.*|libstdc\+\+-[0-9]+-dev|libgcc-[0-9]+-dev|libc6-dev|linux-libc-dev|firmware-atheros|firmware-mediatek|firmware-libertas|rpi-eeprom|rpi-connect-lite|rpi-connect|mkvtoolnix|python3-typeshed|python-babel-localedata|sq|iso-codes|manpages.*|man-db|cloud-init|bluez|bluez-firmware|pi-bluetooth|rpicam-apps-lite|cifs-utils|ntfs-3g|network-manager-l10n|v4l-utils|strace)$'
# These must never disappear, not even as a consequence of something else
KEEP='^(network-manager|openssh-server|swupdate|raspi-firmware|firmware-brcm80211|firmware-realtek|linux-image-.*v8|systemd|udev|sudo|python3|avahi-daemon|raspi-config|raspberrypi-sys-mods|wpasupplicant|e2fsprogs|fdisk|util-linux|dosfstools|curl|raspi-utils.*|wireless-regdb|alsa-utils|dnsmasq-base|iw|rfkill|logrotate|raspi-utils-core|libnss-mdns|python3-(jinja2|requests|rpi-lgpio|venv|gi|dbus|socks|watchdog|smbus2)|mpd|mpc|caps|jq|lsof|iptables|parted|zstd|ca-certificates|systemd-timesyncd|kmod|procps|iproute2)$'
if [ -n "${ORADIO_REF:-}" ]; then REMOVE="${REMOVE%)\$}|git|git-man|python3-dev|python3\\.[0-9]+-dev|libpython3.*-dev|zlib1g-dev|libexpat1-dev)\$"; fi
BEFORE=$(du -sxm "$r" | cut -f1)
echo "Slimming..."
"${AC[@]}" dpkg-query -W -f '${db:Status-Abbrev} ${Package}\n' | sed -n 's/^ii  *//p' | sort > "$W/before.txt"
mapfile -t CANDIDATES < <(grep -E "$REMOVE" "$W/before.txt" | grep -v -- "-base$")
# mark essential packages as 'manual', so autoremove never cleans them up
# (removing cloud-init would otherwise take python3-jinja2 along, for example)
mapfile -t STAY < <(grep -E "$KEEP" "$W/before.txt")
"${AC[@]}" apt-mark manual "${STAY[@]}" >/dev/null
# affected PACKAGE... -> essential packages that would be removed along with them
affected() { "${AC[@]}" apt-get -s purge --autoremove "$@" 2>/dev/null | sed -nE 's/^(Purg|Remv) ([^ :]+).*/\2/p' | grep -E "$KEEP" || true; }
if [ ${#CANDIDATES[@]} -gt 0 ]; then
  if [ -n "$(affected "${CANDIDATES[@]}")" ]; then
    # only then find out per package (slow under emulation)
    GOOD=()
    for p in "${CANDIDATES[@]}"; do
      hit=$(affected "$p")
      if [ -n "$hit" ]; then echo "  $p stays (needed for: ${hit//$'\n'/ })"; else GOOD+=("$p"); fi
    done
    CANDIDATES=("${GOOD[@]}")
    [ -z "$(affected "${CANDIDATES[@]}")" ] || CANDIDATES=()
  fi
  if [ ${#CANDIDATES[@]} -gt 0 ]; then
    "${AC[@]}" apt-get -q -y purge --autoremove "${CANDIDATES[@]}" > "$W/purge.txt" 2>&1 || { tail -n 15 "$W/purge.txt"; fail "slimming failed; build with AB_FULL=1 to skip this"; }
  fi
fi
"${AC[@]}" dpkg-query -W -f '${db:Status-Abbrev} ${Package}\n' | sed -n 's/^ii  *//p' | sort > "$W/after.txt"
echo "  removed: $(comm -23 "$W/before.txt" "$W/after.txt" | tr '\n' ' ')"
if comm -23 "$W/before.txt" "$W/after.txt" | grep -qE "$KEEP"; then fail "slimming removed an essential package"; fi
rm -f "$W/before.txt" "$W/after.txt" "$W/purge.txt"
# Libraries for 3D graphics: tied to mpd through SDL, but loaded only when a window is
# opened. Remove only the files, and only when mpd does not load them itself.
if [ -x "$r/usr/bin/mpd" ]; then
  loads=$("${AC[@]}" ldd /usr/bin/mpd)
  while read -r p; do
    while read -r f; do
      if [ -f "$r$f" ] && [ ! -L "$r$f" ]; then
        if [[ $loads == *"${f##*/}"* ]]; then echo "  $p stays (mpd loads ${f##*/})"; else rm -f "${r:?}$f"; echo "  $p: ${f##*/} removed"; fi
      fi
    done < <("${AC[@]}" dpkg -L "$p" | grep -E '/(libLLVM|libgallium|libz3|libvulkan_|dri/)[^/]*\.so')
  done < <("${AC[@]}" dpkg-query -W -f '${db:Status-Abbrev} ${Package}\n' | sed -n 's/^ii  *//p' | grep -E '^(libllvm[0-9]+(t64)?|mesa-libgallium|libz3-4|mesa-vulkan-drivers|mesa-va-drivers)$')
fi
# Pi 5 kernel, documentation, translations and caches
find "${r:?}/usr/lib/modules" -mindepth 1 -maxdepth 1 -name '*2712' -exec rm -r {} + 2>/dev/null || true
find "$b" -maxdepth 1 \( -name 'kernel_2712.img' -o -name 'initramfs_2712' \) -delete
find "${r:?}/boot" -xdev -maxdepth 1 -name '*2712' -delete
find "${r:?}/usr/share/doc" "${r:?}/usr/share/man" "${r:?}/usr/share/info" "${r:?}/var/lib/apt/lists" "${r:?}/var/cache/apt" "${r:?}/var/log" -xdev -type f ! -name oradio_sw_version.log -delete 2>/dev/null || true
if [ -d "$r/usr/share/locale" ]; then find "${r:?}/usr/share/locale" -mindepth 1 -maxdepth 1 -type d ! -name 'en*' ! -name 'nl*' -exec rm -r {} +; fi
echo "  rootfs: from $BEFORE to $(du -sxm "$r" | cut -f1) MB"
