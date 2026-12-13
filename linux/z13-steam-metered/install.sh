#!/usr/bin/env bash
# Installs (or removes) the Steam metered-network block. Run it with sudo.
# Usage: sudo bash install.sh [--dry-run] [--uninstall]   --dry-run prints each step and changes nothing
#        bash install.sh -h|--help   prints this help
set -euo pipefail

DRY_RUN=0
UNINSTALL=0
for arg in "$@"; do
    case "$arg" in
        --dry-run) DRY_RUN=1 ;;
        --uninstall) UNINSTALL=1 ;;
        -h|--help) sed -n '2,3p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "error: unknown option: $arg" >&2; exit 2 ;;
    esac
done

if [ "$DRY_RUN" -eq 0 ] && [ "$(id -u)" -ne 0 ]; then
    echo "error: run this with sudo (or use --dry-run to preview)" >&2
    exit 1
fi

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
UNIT_DIR=/etc/systemd/system
SCRIPT_DST=/usr/local/bin/z13-steam-metered
DISPATCHER_DST=/etc/NetworkManager/dispatcher.d/90-z13-steam-metered

# Missing commands only warn: the helper logs the failure and leaves the block as it is.
for cmd in ip nft nmcli runuser notify-send; do
    if ! command -v "$cmd" >/dev/null 2>&1; then
        echo "warning: $cmd not found; the helper needs it (Arch: sudo pacman -S --needed nftables networkmanager iproute2 libnotify)"
    fi
done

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
    run systemctl disable --now z13-steam-metered.timer || true
    run rm -f "$UNIT_DIR/z13-steam-metered.service" "$UNIT_DIR/z13-steam-metered.timer" "$SCRIPT_DST" "$DISPATCHER_DST"
    run systemctl daemon-reload
    run nft delete table inet z13_steam_metered 2>/dev/null || true
    echo "Steam's block is lifted. NetworkManager and the rest of the firewall were not changed."
    exit 0
fi

run install -Dm755 "$HERE/z13-steam-metered" "$SCRIPT_DST"
run install -Dm644 "$HERE/z13-steam-metered.service" "$UNIT_DIR/z13-steam-metered.service"
run install -Dm644 "$HERE/z13-steam-metered.timer" "$UNIT_DIR/z13-steam-metered.timer"
run install -Dm755 "$HERE/90-z13-steam-metered" "$DISPATCHER_DST"
run systemctl daemon-reload
run systemctl enable --now z13-steam-metered.timer

echo "Check with: sudo $SCRIPT_DST --status   and   journalctl -u z13-steam-metered.service -n 20"
if [ "$DRY_RUN" -eq 1 ]; then
    echo "Dry run: nothing was changed."
fi
