# z13-steam-metered

This helper blocks Steam's network traffic while the active network is metered, so Steam falls back to offline mode. Steam has no command to pause downloads, so the block is a firewall rule on Steam's systemd cgroup. It needs systemd, NetworkManager and nftables, and it runs as root.

## What it does

- While the network is metered, it loads the nftables table `inet z13_steam_metered` with one rule per Steam cgroup. The rule drops outgoing traffic from that cgroup, except traffic to `lo`.
- When the network is not metered, it removes the table, so Steam reconnects.
- Steam, its web helper and its runtime normally share one cgroup, so games that Steam starts share it too and lose network while the block is on. That is accepted.
- It sends a desktop notification only when the block state changes: "Steam offline: metered network" when the block starts, and "Steam back online" when the network stops being metered while Steam is still running.
- It never touches other nftables tables.

## How it decides

1. The network: the first `connected` device in `nmcli -t -f DEVICE,STATE device` is the primary device. Its `GENERAL.METERED` from `nmcli -g GENERAL.METERED device show <device>` decides. A value starting with `yes` is metered, which covers `yes (guessed)`. If nmcli cannot answer, nothing changes.
2. The Steam processes: a process whose name is `steam` or `steamwebhelper`, or whose executable is under the desktop user's Steam folder (`~/.local/share/Steam`). Games are found this way too.
3. The cgroups: each Steam process's cgroup, read from its `0::/...` line in `/proc/<pid>/cgroup`. Each cgroup becomes one rule. The path has no leading slash, and the level is its number of components, for example `oifname != "lo" socket cgroupv2 level 5 "user.slice/.../app-steam@autostart.service" counter drop`.
4. Cgroups that cannot be blocked are skipped with a warning. The root cgroup is skipped because blocking it would cut off the whole system. A name with a quote or a backslash is skipped because nft cannot quote it.
5. When it runs: every minute from a timer, and when a connection goes up, down, changes connectivity or gets a new DHCP lease, from a NetworkManager dispatcher.

## Desktop user

Notifications and the Steam folder use the passwd entry for uid 1000, which is normally the first user account. Set `Z13_STEAM_METERED_UID` to use another user. If no user has that uid, notifications are off and Steam is matched by process name only.

A notification runs as that user through `runuser`, with the session bus at `/run/user/<uid>/bus`. If that bus socket is missing, the helper skips the notification without an error.

## Requirements

- nftables (`nft`), NetworkManager (`nmcli`), libnotify (`notify-send`) and util-linux (`runuser`).
- On Arch: `sudo pacman -S --needed nftables networkmanager libnotify`.

## Install

Preview the install. It changes nothing:

```bash
bash linux/z13-steam-metered/install.sh --dry-run
```

Install with sudo from the repository root:

```bash
sudo bash linux/z13-steam-metered/install.sh
```

The installer copies the helper to `/usr/local/bin/z13-steam-metered`, copies the service and timer to `/etc/systemd/system/`, and copies the dispatcher to `/etc/NetworkManager/dispatcher.d/90-z13-steam-metered`. It then enables and starts the timer. It refuses to run without sudo.

## Check it works

Show the network state, the Steam cgroups, what each would do, and whether the table is loaded. It changes nothing. Without sudo the table line says "unknown":

```bash
sudo /usr/local/bin/z13-steam-metered --status
```

Print the nft script that a run would load, without loading it:

```bash
/usr/local/bin/z13-steam-metered --dry-run
```

While the block is on, show the rules:

```bash
sudo nft list table inet z13_steam_metered
```

Show the helper's recent log lines and when the timer runs next:

```bash
journalctl -u z13-steam-metered.service -n 20
systemctl list-timers z13-steam-metered.timer
```

## Options

The helper reads these environment variables. To change one for the service, run `sudo systemctl edit z13-steam-metered.service` and add an `Environment=` line under `[Service]`.

| Variable | Default | Meaning |
| --- | --- | --- |
| `Z13_STEAM_METERED_UID` | `1000` | uid of the desktop user |
| `Z13_STEAM_METERED_STEAM_DIR` | `<home>/.local/share/Steam` | Steam folder for matching by executable |
| `Z13_STEAM_METERED_STATE_DIR` | `/run/z13-steam-metered` | where the saved state (`blocked` or `open`) is kept |
| `Z13_STEAM_METERED_PROC` | `/proc` | proc filesystem to scan |
| `Z13_STEAM_METERED_PASSWD` | `/etc/passwd` | passwd file to find the desktop user |
| `Z13_STEAM_METERED_RUNTIME_ROOT` | `/run/user` | where session buses are looked for |
| `Z13_STEAM_METERED_NMCLI` | `nmcli` | NetworkManager command |
| `Z13_STEAM_METERED_NFT` | `nft` | nftables command |
| `Z13_STEAM_METERED_RUNUSER` | `runuser` | command that runs the notification as the desktop user |
| `Z13_STEAM_METERED_NOTIFY` | `notify-send` | notification command |
| `Z13_STEAM_METERED_EUID` | the real uid | uid used for the root check; the tests set it |

## Tests

Run the hermetic tests from the repository root. They use a fake proc tree, a fake passwd file and stub `nmcli`, `nft`, `runuser` and `notify-send` commands, so nothing touches the firewall, NetworkManager or systemd:

```bash
python3 -I -m unittest discover -v -s linux/z13-steam-metered -p 'test_*.py'
```

## Uninstall

Run this from the repository root with sudo:

```bash
sudo bash linux/z13-steam-metered/install.sh --uninstall
```

It disables the timer, removes the helper, the units and the dispatcher, and deletes the table, which lifts any block that is on. NetworkManager and the rest of the firewall are not changed.

## Known limits

- The primary device is the first connected device that nmcli lists. A VPN or a bridge that is also connected can be picked instead of the Wi-Fi, and then the metered flag is read from the wrong device.
- Games that Steam starts share its cgroup, so they lose network while the block is on.
- If Steam runs in a cgroup shared with other programs, for example when it is started from a terminal, those programs lose network too while the block is on.
- A change takes effect within a minute, or at the next connection change.
- Only cgroup v2 (the unified hierarchy) is supported.
- The tests use stub commands. The nft rule was checked by reading the script's dry-run output, not by loading it into the kernel.
