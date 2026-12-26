#!/bin/bash
# Install or remove the temporary E03 service override on the Pi.
set -euo pipefail

case "${1:-}" in
    enable|restore) action="$1" ;;
    *) echo 'Usage: bash e03_service.sh {enable|restore}' >&2; exit 2 ;;
esac

unit=oradio.service
dropin_dir=/run/systemd/system/oradio.service.d
dropin="$dropin_dir/99-e03-touch-connect.conf"
python="$HOME/.venv/bin/python3"
script_dir=$(cd "$(dirname "$0")" && pwd -P)
if [[ ! "$python" =~ ^/[a-zA-Z0-9._/-]+$ || ! "$script_dir" =~ ^/[a-zA-Z0-9._/-]+$ ]]; then
    echo 'E03 requires a deployment path without spaces or systemd specifiers.' >&2
    exit 1
fi

if [[ "$(systemctl show -p User --value "$unit")" != "$(id -un)" ]]; then
    echo 'Run E03 as the Oradio service user.' >&2
    exit 1
fi
connections=$(nmcli -g NAME connection show --active)
if grep -Fxq OradioAP <<<"$connections"; then
    echo 'Close OradioAP before changing the service configuration.' >&2
    exit 1
fi

if [[ "$action" == enable ]]; then
    systemctl is-active --quiet "$unit"
    if [[ -e "$dropin" || -e "$dropin_dir/99-e02-no-nfc.conf" ]]; then
        echo 'A previous NFC experiment override is still present.' >&2
        exit 1
    fi
    "$python" "$script_dir/e03.py" --check
    sudo install -d "$dropin_dir"
    printf '[Unit]\nOnFailure=\n[Service]\nUnsetEnvironment=ORADIO_NFC_ENABLED\nRestart=no\nExecStart=\nExecStart=%s -u %s/e03.py\n' \
        "$python" "$script_dir" |
        sudo bash -c 'set -o noclobber; cat > "$1"' e03 "$dropin"
else
    sudo rm -- "$dropin"
fi

sudo systemctl daemon-reload
if ! sudo systemctl restart "$unit"; then
    if [[ "$(systemctl show -p Result --value "$unit")" != start-limit-hit ]]; then
        exit 1
    fi
    sudo systemctl reset-failed "$unit"
    sudo systemctl start "$unit"
fi
systemctl is-active "$unit"
