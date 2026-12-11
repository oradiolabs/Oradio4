# Blink the LEDs on pins P (comma-separated) until the stop file F appears, at most 60 s, then
# put every pin back as it was. pinctrl writes the GPIO registers directly, as
# install_resources/oradio-crash.sh does for the STOP LED; Oradio code is not touched.
SAVED=$(sudo -n pinctrl get "$P")
end=$((SECONDS + 60))
while [ ! -e "$F" ] && [ $SECONDS -lt $end ]; do
  sudo -n pinctrl set "$P" op dh; sleep 0.3
  sudo -n pinctrl set "$P" op dl; sleep 0.3
done
rm -f "$F"
echo "$SAVED" | while IFS= read -r line; do
  pin=${line%%:*}; pin=${pin// /}
  [ -n "$pin" ] || continue
  case "$line" in
    *" op "*"| hi"*) sudo -n pinctrl set "$pin" op dh ;;
    *" op "*) sudo -n pinctrl set "$pin" op dl ;;
    *) sudo -n pinctrl set "$pin" ip ;;
  esac
done
