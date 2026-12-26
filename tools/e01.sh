#!/bin/bash
# Keep one service stop/start pair for the entire SSH session.
set -euo pipefail
cd "$(dirname "$0")"
python="$HOME/.venv/bin/python3"
export PYTHONPATH="$PWD/../Main"
"$python" -c 'import e01, gpiod, smbus2; assert callable(gpiod.request_lines)'
[[ -c /dev/i2c-8 && -c /dev/gpiochip0 && -t 0 ]] || {
    echo 'Use an interactive Pi terminal with I2C bus 8 and gpiochip0.' >&2
    exit 1
}
exec 9>"$HOME/.oradio-e01.lock"
flock -n 9 || exit 1
unit=oradio.service
systemctl is-active --quiet "$unit"
[[ "$(systemctl show -p User --value "$unit")" == "$(id -un)" ]] || exit 1
connections=$(nmcli -g NAME connection show --active)
if grep -Fxq OradioAP <<<"$connections"; then
    echo 'OradioAP active. Use normal LAN access.' >&2
    exit 1
fi
sudo -v
restore_oradio() {
    trap - EXIT
    trap '' HUP TERM INT
    sudo systemctl start "$unit" && systemctl is-active "$unit" || {
        echo 'Restore failed. Check sudo systemctl status oradio.service' >&2
        exit 1
    }
}
trap restore_oradio EXIT
trap 'exit 130' INT TERM HUP
sudo systemctl stop "$unit"
[[ "$(systemctl show -p ActiveState --value "$unit")" == inactive ]]
umask 077
file="$HOME/e01-$(date -u +%Y%m%dT%H%M%SZ).jsonl"
echo "Log: $file"
"$python" -u e01.py session "$@" | (trap '' INT; exec tee "$file")
