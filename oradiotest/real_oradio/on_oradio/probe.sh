# Per address found: can we log in, and is it an Oradio4? Every Oradio version has its own folder
# in the home directory (Oradio3, Oradio4, ...), so only the folder tells. The source files the
# LED pins come from follow this script (device.read_sources_sh).

echo "ORADIO4=$([ -d ~/Oradio4 ] && echo ja || echo nee)"
echo "ORADIO_DIRS=$(find ~ -maxdepth 1 -type d -name 'Oradio*' -printf '%f\n' | sort | tr '\n' ' ')"
echo "SERIAL=$(vcgencmd otp_dump 2>/dev/null | sed -n 's/^28://p')"
echo "HOSTNAME=$(hostname)"
echo "PINCTRL=$(command -v pinctrl >/dev/null && sudo -n pinctrl get >/dev/null 2>&1 && echo ja || echo nee)"
