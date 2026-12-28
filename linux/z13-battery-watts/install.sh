#!/usr/bin/env bash
# Installs (or removes) the battery watts panel widget for your user. Run it as your normal user, never with sudo.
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

if ! command -v kpackagetool6 >/dev/null 2>&1; then
    echo "error: kpackagetool6 not found; it comes with Plasma 6" >&2
    exit 1
fi

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PKG_ID="org.z13.batterywatts"
PKG_DIR="$HERE/$PKG_ID"
INSTALLED_DIR="$HOME/.local/share/plasma/plasmoids/$PKG_ID"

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
    run kpackagetool6 --type=Plasma/Applet --remove "$PKG_ID" || echo "warning: the widget was not installed, so nothing was removed"
    echo "Nothing else was changed. If the widget is still on a panel, remove it there: right-click it and choose Remove."
    if [ "$DRY_RUN" -eq 1 ]; then
        echo "Dry run: nothing was changed."
    fi
    exit 0
fi

if [ ! -f "$PKG_DIR/metadata.json" ]; then
    echo "error: $PKG_DIR/metadata.json is missing; run this from the z13-automate checkout" >&2
    exit 1
fi

if [ -d "$INSTALLED_DIR" ]; then
    ACTION="--upgrade"
else
    ACTION="--install"
fi

run kpackagetool6 --type=Plasma/Applet "$ACTION" "$PKG_DIR"

echo "Check with: kpackagetool6 --type=Plasma/Applet --list"
echo "Add the widget to a panel yourself: right-click the panel, choose Add Widgets, and search for Battery Watts."
if [ "$DRY_RUN" -eq 1 ]; then
    echo "Dry run: nothing was changed."
fi
