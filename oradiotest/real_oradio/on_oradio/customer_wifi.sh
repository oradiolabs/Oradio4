# Save the customer's wifi profile S, as wifi_service.networkmanager_add does (connection name =
# SSID), without activating it. The password comes on stdin (never on the command line); empty =
# an open network. One KEY=value per line: the result and what NetworkManager stored.
IFS= read -r PW
if nmcli -t -f NAME connection show | grep -Fxq -- "$S"; then
  if [ -n "$PW" ]; then sudo -n nmcli connection modify "$S" 802-11-wireless.ssid "$S" wifi-sec.key-mgmt wpa-psk wifi-sec.psk "$PW"
  else sudo -n nmcli connection modify "$S" 802-11-wireless.ssid "$S"; fi
else
  if [ -n "$PW" ]; then sudo -n nmcli connection add type wifi ifname '*' con-name "$S" autoconnect yes ssid "$S" wifi-sec.key-mgmt wpa-psk wifi-sec.psk "$PW" >/dev/null
  else sudo -n nmcli connection add type wifi ifname '*' con-name "$S" autoconnect yes ssid "$S" >/dev/null; fi
fi
echo RC=$?
echo "AUTOCONNECT=$(sudo -n nmcli -g connection.autoconnect connection show "$S")"
echo "SSID_OPGESLAGEN=$(sudo -n nmcli --escape no -g 802-11-wireless.ssid connection show "$S")"
echo "PSK_OK=$( [ "$(sudo -n nmcli --escape no -s -g 802-11-wireless-security.psk connection show "$S")" = "$PW" ] && echo ja || echo nee)"
echo "ACTIEF=$(nmcli -t -f NAME connection show --active | head -1)"
