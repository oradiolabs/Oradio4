#!/bin/bash
# Run one PN7160 test with a single service stop/start pair.
set -euo pipefail
usage() {
    echo 'Usage: bash e01.sh {poll|listen|ndef-url|session} [--url URL]'
}
case "${1:-}" in
    -h|--help) usage; exit 0 ;;
    poll|listen|ndef-url|session) mode="$1"; shift ;;
    *) usage >&2; exit 2 ;;
esac
case "$mode" in
    poll|listen)
        (( $# == 0 )) || { usage >&2; exit 2; }
        ;;
    ndef-url|session)
        if (( $# != 0 )) && { (( $# != 2 )) || [[ "$1" != --url ]]; }; then
            usage >&2
            exit 2
        fi
        ;;
esac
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
if ! systemctl is-active --quiet "$unit"; then
    echo 'Oradio is not active. Check systemctl status oradio.service before running E01.' >&2
    exit 1
fi
[[ "$(systemctl show -p User --value "$unit")" == "$(id -un)" ]] || exit 1
connections=$(nmcli -g NAME connection show --active)
if grep -Fxq OradioAP <<<"$connections"; then
    echo 'OradioAP active. Use normal LAN access.' >&2
    exit 1
fi
sudo -v
stopped_for_test=false
restore_oradio() {
    trap - EXIT
    trap '' HUP TERM INT
    if sudo systemctl start "$unit" && systemctl is-active "$unit"; then
        return 0
    fi
    if "$stopped_for_test" && [[ "$(systemctl show -p Result --value "$unit")" == start-limit-hit ]]; then
        echo 'Restore hit the systemd start limit. Resetting the counter and retrying once.' >&2
        if sudo systemctl reset-failed "$unit" && sudo systemctl start "$unit" &&
            systemctl is-active "$unit"; then
            return 0
        fi
    fi
    echo 'Restore failed. Check sudo systemctl status oradio.service' >&2
    exit 1
}
trap restore_oradio EXIT
trap 'exit 130' INT TERM HUP
sudo systemctl stop "$unit"
[[ "$(systemctl show -p ActiveState --value "$unit")" == inactive ]]
stopped_for_test=true
umask 077
file=$(mktemp "$HOME/e01-$mode-$(date -u +%Y%m%dT%H%M%SZ)-XXXXXX")
mv -- "$file" "$file.jsonl"
file="$file.jsonl"
echo "Mode: $mode. Ctrl-C ends the test and restores Oradio."
echo "Log: $file"
"$python" -u e01.py "$mode" "$@" | (trap '' INT; exec tee "$file")
