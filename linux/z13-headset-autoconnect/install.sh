#!/usr/bin/env bash
# Installs (or removes) the headset auto-connect helper for your user. Run it as your normal user, never with sudo.
# Usage: bash install.sh --device <MAC> [--device <MAC>...] [--dry-run]   writes the device list, then installs and starts the service
#        bash install.sh   with no --device lists your paired audio devices and changes nothing
#        bash install.sh --uninstall [--dry-run]   removes the service and helper, and keeps the device list
#        bash install.sh -h|--help   prints this help
set -euo pipefail

DRY_RUN=0
UNINSTALL=0
DEVICES=()
while [ "$#" -gt 0 ]; do
    case "$1" in
        --dry-run) DRY_RUN=1; shift ;;
        --uninstall) UNINSTALL=1; shift ;;
        --device)
            [ "$#" -ge 2 ] || { echo "error: --device needs a Bluetooth address" >&2; exit 2; }
            DEVICES+=("${2^^}")
            shift 2
            ;;
        -h|--help) sed -n '2,6p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "error: unknown option: $1" >&2; exit 2 ;;
    esac
done

if [ "$(id -u)" -eq 0 ]; then
    echo "error: run this as your normal user, not as root or with sudo" >&2
    exit 1
fi

for mac in ${DEVICES[@]+"${DEVICES[@]}"}; do
    if [[ ! "$mac" =~ ^([0-9A-F]{2}:){5}[0-9A-F]{2}$ ]]; then
        echo "error: not a Bluetooth address: $mac (expected AA:BB:CC:DD:EE:FF)" >&2
        exit 2
    fi
done

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
UNIT_DIR="$HOME/.config/systemd/user"
SCRIPT_DST="$HOME/.local/bin/z13-headset-autoconnect"
CONFIG_FILE="$HOME/.config/z13-headset-autoconnect.conf"

# Prints the command, and runs it unless this is a dry run.
run() {
    if [ "$DRY_RUN" -eq 1 ]; then
        echo "would run: $*"
    else
        echo "+ $*"
        "$@"
    fi
}

if [ "$UNINSTALL" -eq 1 ]; then
    run systemctl --user disable --now z13-headset-autoconnect.service || true
    run rm -f "$UNIT_DIR/z13-headset-autoconnect.service" "$SCRIPT_DST"
    run systemctl --user daemon-reload
    echo "Nothing else was changed: your device list in $CONFIG_FILE was kept."
    exit 0
fi

if [ "${#DEVICES[@]}" -eq 0 ]; then
    if ! command -v bluetoothctl >/dev/null 2>&1; then
        echo "error: bluetoothctl not found; install bluez-utils first" >&2
        exit 1
    fi
    echo "Paired audio devices (read only):"
    found=0
    while read -r _ mac name; do
        icon="$(bluetoothctl info "$mac" 2>/dev/null | sed -n 's/^[[:space:]]*Icon: //p' || true)"
        case "$icon" in
            audio-*) echo "  $mac  $name"; found=1 ;;
        esac
    done < <(bluetoothctl devices Paired 2>/dev/null || true)
    if [ "$found" -eq 0 ]; then
        echo "  none found; pair the headset in your Bluetooth settings first"
    fi
    echo "Nothing was installed. Rerun with the address of your headset:"
    echo "  bash linux/z13-headset-autoconnect/install.sh --device <MAC>"
    exit 2
fi

missing=""
command -v bluetoothctl >/dev/null 2>&1 || missing="$missing bluetoothctl (bluez-utils)"
command -v gdbus >/dev/null 2>&1 || missing="$missing gdbus (glib2)"
if [ -n "$missing" ]; then
    if [ "$DRY_RUN" -eq 1 ]; then
        echo "warning: missing:$missing"
    else
        echo "error: missing:$missing; install them first" >&2
        exit 1
    fi
fi

if [ "$DRY_RUN" -eq 1 ]; then
    echo "would write $CONFIG_FILE with: ${DEVICES[*]}"
else
    mkdir -p "$(dirname "$CONFIG_FILE")"
    {
        echo "# Bluetooth headset(s) to connect; written by install.sh"
        for mac in "${DEVICES[@]}"; do
            echo "DEVICE=$mac"
        done
    } > "$CONFIG_FILE"
    echo "+ wrote $CONFIG_FILE"
fi

run install -Dm755 "$HERE/z13-headset-autoconnect.py" "$SCRIPT_DST"
run install -Dm644 "$HERE/z13-headset-autoconnect.service" "$UNIT_DIR/z13-headset-autoconnect.service"

run systemctl --user daemon-reload
run systemctl --user enable z13-headset-autoconnect.service
run systemctl --user restart z13-headset-autoconnect.service

echo "Check with: journalctl --user -u z13-headset-autoconnect.service -n 20"
if [ "$DRY_RUN" -eq 1 ]; then
    echo "Dry run: nothing was changed."
fi
