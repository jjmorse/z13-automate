# Block Steam on metered networks

Goal: when the active network is metered (NetworkManager `GENERAL.METERED` is `yes` or `yes (guessed)`), stop the Steam client from downloading by blocking its network traffic, so Steam falls back to offline mode. Lift the block when the network is no longer metered. Steam has no command to pause downloads, so this works at the firewall.

## Design

- Folder `linux/z13-steam-metered/`, same layout and style as the other `linux/` tools.
- Script `z13-steam-metered` (bash, run as root), installed to `/usr/local/bin/`:
  - Metered check: primary device from `nmcli -t -f DEVICE,STATE device` (first `connected`), then `nmcli -g GENERAL.METERED device show <dev>`; `yes*` counts as metered.
  - Steam cgroups: find processes whose comm is `steam`, `steamwebhelper` or whose exe is under the user's Steam folder; read each `/proc/<pid>/cgroup` (cgroup v2 line `0::/...`), dedupe paths.
  - Metered: create nft table `inet z13_steam_metered` with an output chain (hook output, priority 0, policy accept) holding one rule per Steam cgroup: `oifname != "lo" socket cgroupv2 level <depth> "<path without leading slash>" counter drop`. Rebuild the table each run (delete then add) so it matches current Steam processes. Games launched by Steam share its cgroup and lose network too; that is accepted.
  - Not metered: delete the table if present.
  - Notifications to the desktop user (the desktop user, overridable) via runuser + notify-send, only on state change (state file in `/run/z13-steam-metered/`): "Steam offline: metered network" / "Steam back online". Skip quietly without a session bus.
  - `--status` prints metered state, Steam cgroups found and whether the table exists; `--dry-run` prints the nft script instead of loading it.
  - Never touches other nft tables. Exit 0 when Steam is not running (nothing to block; table removed or left empty).
- NetworkManager dispatcher `90-z13-steam-metered`: on up/down/connectivity-change/dhcp4-change, `systemctl start --no-block z13-steam-metered.service`.
- `z13-steam-metered.service` (oneshot) + `.timer` every 1 min (so Steam started while metered gets blocked within a minute).
- `install.sh` (sudo, refuses non-root, `--dry-run`), README (install, how it decides, undo), entry in the top-level README table.
- Hermetic tests with fake nmcli, nft, proc tree, runuser/notify-send; no real firewall changes.

## Done when

Tests pass; installed; on the metered hotspot Steam shows offline and `nft list table inet z13_steam_metered` shows the rule; on a non-metered network the table is gone and Steam reconnects.
