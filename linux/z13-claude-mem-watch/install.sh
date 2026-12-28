#!/usr/bin/env bash
# Installs (or removes) the Claude Desktop memory warning for your user. Run it as your normal user, never with sudo.
# Usage: bash install.sh [--dry-run] [--uninstall]   --dry-run prints each step and changes nothing
#        bash install.sh -h|--help   prints this help
set -euo pipefail

DRY_RUN=0
UNINSTALL=0
for arg in "$@"; do
    case "$arg" in
        --dry-run) DRY_RUN=1 ;;
        --uninstall) UNINSTALL=1 ;;
        -h|--help) sed -n '2,4p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "error: unknown option: $arg" >&2; exit 2 ;;
    esac
done

if [ "$(id -u)" -eq 0 ]; then
    echo "error: run this as your normal user, not as root or with sudo" >&2
    exit 1
fi

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
UNIT_DIR="$HOME/.config/systemd/user"
SCRIPT_DST="$HOME/.local/bin/z13-claude-mem-watch"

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
    run systemctl --user disable --now z13-claude-mem-watch.timer || true
    run rm -f "$UNIT_DIR/z13-claude-mem-watch.timer" "$UNIT_DIR/z13-claude-mem-watch.service" "$SCRIPT_DST"
    run systemctl --user daemon-reload
    echo "Nothing else was changed. The state file under ~/.local/state/z13-claude-mem-watch/ is kept; delete it by hand if you want."
    exit 0
fi

if ! command -v notify-send >/dev/null 2>&1; then
    if [ "$DRY_RUN" -eq 1 ]; then
        echo "warning: notify-send not found; install libnotify first: sudo pacman -S --needed libnotify"
    else
        echo "error: notify-send not found; install libnotify first: sudo pacman -S --needed libnotify" >&2
        exit 1
    fi
fi

run install -Dm755 "$HERE/z13-claude-mem-watch.py" "$SCRIPT_DST"
run install -Dm644 "$HERE/z13-claude-mem-watch.service" "$UNIT_DIR/z13-claude-mem-watch.service"
run install -Dm644 "$HERE/z13-claude-mem-watch.timer" "$UNIT_DIR/z13-claude-mem-watch.timer"

run systemctl --user daemon-reload
run systemctl --user enable --now z13-claude-mem-watch.timer

echo "Check with: systemctl --user list-timers z13-claude-mem-watch.timer"
echo "Log with: journalctl --user -u z13-claude-mem-watch.service -n 20"
if [ "$DRY_RUN" -eq 1 ]; then
    echo "Dry run: nothing was changed."
fi
