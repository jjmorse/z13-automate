# Battery watts panel widget

Goal: a Plasma 6 panel widget that shows only the battery's current power flow as a short number, for example `42 W` while charging and `-16 W` while draining, so charger problems are visible at a glance.

## Design

- Folder `linux/z13-battery-watts/` holding a Plasma 6 plasmoid package `org.z13.batterywatts/` (`metadata.json` with `X-Plasma-API-Minimum-Version: "6.0"`, `contents/ui/main.qml`), an `install.sh` (no root; `kpackagetool6 --type Plasma/Applet --install` or `--upgrade`), a README, and tests.
- Data: every 2 s read `/sys/class/power_supply/BAT0/power_now` (µW) and `energy_now` (µWh). Sign: do not trust `status` (it said Charging while the level fell). Use the change in `energy_now` between reads when it changed; otherwise use `status` (Discharging → negative). Show the magnitude from `power_now`, rounded to whole watts, with a minus sign when draining.
- Reading files: use `Plasma5Support.DataSource` with the `executable` engine running a single `cat` of both files (no shell features needed), or `XMLHttpRequest` on `file://` if that works in Plasma 6 without extra settings. Pick the one that works and say which.
- Display: compact representation is just the text, panel font, no icon, no label; tooltip shows charging/draining, battery %, and watts. Battery name `BAT0` configurable in `contents/config/main.xml` with a minimal config page, or hardcoded with a README note if config adds a lot of code.
- Tests: the sign/format logic lives in a small JS file (`contents/code/watts.js`) imported by main.qml, tested with `node` (if installed) or `qmltestrunner`, using sample readings.
- README: install, add to panel (right-click panel, Add Widgets, search "Battery Watts"), uninstall. Never hard-wrap prose. Add a row to the top-level README table.
