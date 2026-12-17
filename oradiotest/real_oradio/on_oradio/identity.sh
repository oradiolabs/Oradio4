# Identity of the Oradio and what the checks after it use: serial number, software and Python
# version, uptime, boot ID, active wifi, SSH host key and the RMS settings. One KEY=value per line.

echo "SERIAL=$(vcgencmd otp_dump | sed -n 's/^28://p')"
echo "VERSIE=$(cat /var/log/oradio_sw_version.log 2>/dev/null | tr -d '\n')"
echo "UPTIME=$(cut -d' ' -f1 /proc/uptime)"
echo "BOOT_ID=$(cat /proc/sys/kernel/random/boot_id)"
echo "WIFI=$(nmcli -t -f NAME,DEVICE connection show --active | grep -v ':lo$' | head -1)"
echo "WIFI_ACTIVE=$(nmcli -t -f NAME,TYPE connection show --active | awk -F: '$2 ~ /wireless/ {print $1; exit}')"
echo "HOSTKEY=$(ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub 2>/dev/null | cut -d' ' -f2)"
grep -E '^RMS_SERVER_(URL|KEY)=' ~/Oradio4/constants.env 2>/dev/null
echo "PYTHON=$(python3 --version 2>&1 | cut -d' ' -f2)"
true  # the exit code must reflect the SSH connection, not whether the last lookup found something
