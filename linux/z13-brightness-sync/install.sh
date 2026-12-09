#!/usr/bin/env bash
# Installs (or removes) the brightness sync helper for your user. Run it as your normal user, never with sudo.
# Usage: bash install.sh [--dry-run]   installs the helper and starts its user service; changes nothing else
#        bash install.sh --uninstall [--dry-run]   removes the service and helper, and keeps your PowerDevil settings
#        bash install.sh -h|--help   prints this help
set -euo pipefail

DRY_RUN=0
UNINSTALL=0
while [ "$#" -gt 0 ]; do
    case "$1" in
        --dry-run) DRY_RUN=1; shift ;;
        --uninstall) UNINSTALL=1; shift ;;
        -h|--help) sed -n '2,5p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "error: unknown option: $1" >&2; exit 2 ;;
    esac
done

if [ "$(id -u)" -eq 0 ]; then
    echo "error: run this as your normal user, not as root or with sudo" >&2
    exit 1
fi

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
UNIT_DIR="$HOME/.config/systemd/user"
SCRIPT_DST="$HOME/.local/bin/z13-brightness-sync"
CONFIG_FILE="$HOME/.config/powerdevilrc"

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
    run systemctl --user disable --now z13-brightness-sync.service || true
    run rm -f "$UNIT_DIR/z13-brightness-sync.service" "$SCRIPT_DST"
    run systemctl --user daemon-reload
    echo "Nothing else was changed: your PowerDevil settings in $CONFIG_FILE were kept, and the screen keeps its current level."
    exit 0
fi

missing=""
command -v busctl >/dev/null 2>&1 || missing="$missing busctl (systemd)"
command -v gdbus >/dev/null 2>&1 || missing="$missing gdbus (glib2)"
if [ -n "$missing" ]; then
    if [ "$DRY_RUN" -eq 1 ]; then
        echo "warning: missing:$missing"
    else
        echo "error: missing:$missing; install them first" >&2
        exit 1
    fi
fi

run install -Dm755 "$HERE/z13-brightness-sync.py" "$SCRIPT_DST"
run install -Dm644 "$HERE/z13-brightness-sync.service" "$UNIT_DIR/z13-brightness-sync.service"

run systemctl --user daemon-reload
run systemctl --user enable z13-brightness-sync.service
run systemctl --user restart z13-brightness-sync.service

echo "The service sets the screen once now, as a login pass, and again after each wake."
echo "Check with: journalctl --user -u z13-brightness-sync.service -n 20"
if [ "$DRY_RUN" -eq 1 ]; then
    echo "Dry run: nothing was changed."
fi
