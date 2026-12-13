# z13-battery-watts

This package adds a Battery Watts widget to the KDE Plasma 6 panel. It shows the battery's power flow as a short number, for example `42 W` while charging and `-16 W` while draining, so a charger that delivers less than expected shows up at a glance. It is written for an ASUS ROG Flow Z13 (GZ302EA) running KDE Plasma 6; other setups are untested.

## What it does

Every 2 seconds the widget runs one `cat` of four files in `/sys/class/power_supply/BAT0/`: `power_now` (microwatts, unsigned), `energy_now` (microwatt-hours), `status` and `capacity`. The magnitude comes from `power_now`, rounded to whole watts. The sign comes from the last change in `energy_now`, and that direction is held while `energy_now` stays flat. Until `energy_now` has changed once after the widget starts, the sign comes from `status`: `Charging` counts as charging, and any other status counts as draining. A magnitude that rounds to 0 W shows `0 W` with no sign and an Idle tooltip. The tooltip shows the battery percentage, Charging or Draining, and the watts.

## Why `cat` and not `XMLHttpRequest`

Qt 6 blocks `XMLHttpRequest` on local files unless the environment variable `QML_XHR_ALLOW_FILE_READ` is set, and plasmashell does not set it. The widget uses Plasma's executable data engine instead. That engine runs the `cat` without a shell.

## Known limits

- `energy_now` changes in steps of about 16 mWh on this machine, so a reversal shows only after the next step. At about 16 W that is about four seconds, and longer at lower draw. A failed read clears the held direction, so the first good read after it uses `status` again.
- Only `BAT0` is read. The path is set by `BATTERY_DIR` in `org.z13.batterywatts/contents/code/watts.js`. Change it there and reinstall if the battery has another name.
- The widget has no popup. The tooltip carries the battery percentage and the direction.
- When a read fails, the label shows `-- W` and the tooltip says the readings are unavailable.

## Requirements

- KDE Plasma 6, with `kpackagetool6` from the Plasma install.
- Node.js, only to run the tests.

## Install

Preview the installer from the repository root. It changes nothing:

```bash
bash linux/z13-battery-watts/install.sh --dry-run
```

Install as your normal user. The installer refuses to run as root:

```bash
bash linux/z13-battery-watts/install.sh
```

The installer installs the package with `kpackagetool6` into `~/.local/share/plasma/plasmoids/`. It uses `--upgrade` when the package is already installed. It does not add the widget to a panel and does not change any Plasma config file.

## Add it to the panel

1. Right-click the panel and choose Add Widgets.
2. Search for `Battery Watts`.
3. Drag the widget onto the panel.

If `Battery Watts` does not appear in the list, restart Plasma with `systemctl --user restart plasma-plasmashell.service`, or log out and back in.

## Check it works

List the installed applet packages. The package should appear as `org.z13.batterywatts`:

```bash
kpackagetool6 --type=Plasma/Applet --list
```

Show the user journal lines that mention the widget. QML errors from the widget appear here once it is on a panel:

```bash
journalctl --user -b | grep -i batterywatts
```

## Uninstall

Run this from the repository root:

```bash
bash linux/z13-battery-watts/install.sh --uninstall
```

Remove the widget from the panel as well, by right-clicking it and choosing Remove. Plasma shows it as missing until you do.

## Tests

Run the unit tests from this folder. They use sample readings only and never read `/sys`:

```bash
cd linux/z13-battery-watts && node --test tests/watts.test.js
```

## Options

| Option | Meaning |
| --- | --- |
| `--dry-run` | Print each command and change nothing |
| `--uninstall` | Remove the widget package with `kpackagetool6` |
| `-h`, `--help` | Show the help and exit |
