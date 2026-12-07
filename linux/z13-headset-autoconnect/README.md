# z13-headset-autoconnect

This package connects a chosen Bluetooth headset when you log in, when the laptop wakes from sleep, and when the Bluetooth adapter is switched on, so the headset joins without opening the Bluetooth menu. It is written for an ASUS ROG Flow Z13 (GZ302EA) running KDE Plasma on Wayland with BlueZ; other setups are untested.

## Why

BlueZ reconnects a headset only after an existing link drops. Otherwise it waits for the headset to call the laptop, and a multipoint headset tends to call only the last one or two devices it used. Windows and macOS reach out to a paired headset on their own. This helper does the same, but only for the headset you choose.

## How it works

A user service runs one connect pass when you log in, and one more each time either of these happens:

- The laptop resumes from sleep (logind's `PrepareForSleep` signal with `false`).
- The Bluetooth adapter powers on (BlueZ's `Powered` property on the adapter changes to true).

A resume or adapter pass waits 5 seconds before it tries anything, so the adapter can settle. A login pass does not wait.

Each pass checks the adapter first. If the adapter is off, or its state cannot be read, the pass does nothing. For each configured device, the pass:

- skips the device if BlueZ already shows it as connected;
- skips the device if BlueZ does not know its address;
- otherwise runs `bluetoothctl connect` up to 3 times, 5 seconds apart, with a 10-second timeout for each attempt, and stops at the first attempt after which BlueZ reports the device as connected.

Success is judged by the device's `Connected` state, not by the exit code of `bluetoothctl`. Passes never overlap. Events that arrive while a pass is running are dropped. Each outcome is written to the journal.

The helper uses `bluetoothctl` and `gdbus`, and is Python 3 with the standard library only. It does not pair, trust or remove devices, and it changes no Bluetooth or power setting.

## Choose your headset

The installer lists your paired audio devices when you run it without `--device`, and changes nothing in that case. You can also run `bluetoothctl devices Paired` yourself.

The config file is `~/.config/z13-headset-autoconnect.conf`. It holds one `DEVICE=` line per address, and a line can hold several addresses separated by spaces:

```
# Bluetooth headset(s) to connect; written by install.sh
DEVICE=00:11:22:33:44:55
```

The repository holds no device address. Your address is written only to that config file on your machine.

## Requirements

It needs `bluetoothctl` (part of BlueZ) and `gdbus` (part of GLib). A KDE Plasma system with Bluetooth normally has both. Check:

```bash
command -v bluetoothctl gdbus
```

## Install

List your paired audio devices. This changes nothing:

```bash
bash linux/z13-headset-autoconnect/install.sh
```

Preview the install for your headset. It changes nothing:

```bash
bash linux/z13-headset-autoconnect/install.sh --device 00:11:22:33:44:55 --dry-run
```

Install, as your normal user. The installer refuses to run as root:

```bash
bash linux/z13-headset-autoconnect/install.sh --device 00:11:22:33:44:55
```

Replace `00:11:22:33:44:55` with your headset's address. The installer writes the config file, copies the helper to `~/.local/bin/z13-headset-autoconnect`, copies the unit to `~/.config/systemd/user/`, and enables and starts the service. Pass `--device` more than once to connect more than one headset.

## Check it works

Print the adapter state and each device's `Connected` and `Trusted` flags. It never connects:

```bash
~/.local/bin/z13-headset-autoconnect --status
```

Example output, with a placeholder address:

```
config: /home/example/.config/z13-headset-autoconnect.conf
adapter: on
devices:
  00:11:22:33:44:55 Example Headset: Connected no, Trusted yes
```

Show what a pass would do now. It reads only and never connects:

```bash
~/.local/bin/z13-headset-autoconnect --dry-run
```

Run one real connect pass now, and exit:

```bash
~/.local/bin/z13-headset-autoconnect --once
```

Show the service's recent log lines:

```bash
journalctl --user -u z13-headset-autoconnect.service -n 20
```

To test the resume path, disconnect the headset from the Bluetooth menu, suspend and resume the laptop, then read the journal. The log shows `pass: resume` and what happened to each device.

## Options

Helper options:

| Option | Default | Meaning |
| --- | --- | --- |
| `--config PATH` | `~/.config/z13-headset-autoconnect.conf` | Device file to read |
| `--once` | off | Run one connect pass and exit |
| `--dry-run` | off | Print what a pass would do; reads only, never connects, then exits |
| `--status` | off | Print the adapter state and each device's `Connected` and `Trusted` flags, then exits |

Installer options:

| Option | Meaning |
| --- | --- |
| `--device MAC` | Headset address to connect; repeat for more. Replaces the device list in the config file |
| `--dry-run` | Print each step and change nothing |
| `--uninstall` | Stop and disable the service, and remove the helper and the unit |

The service reads the config file when it starts. To change the headset, run the installer again with the new `--device` address. To edit the file by hand, then run `systemctl --user restart z13-headset-autoconnect.service`.

## Uninstall

Run this from the repository root:

```bash
bash linux/z13-headset-autoconnect/install.sh --uninstall
```

It stops and disables the service, and removes the helper and the unit file. Your device list in `~/.config/z13-headset-autoconnect.conf` is kept. Delete that file by hand if you want it gone too.

## Known limits

- It only connects. It does not pair a headset, and it does not take a headset away from another device that holds it.
- It runs passes only at login, resume and adapter power-on. A headset that drops during a session is not reconnected by this helper until one of those events, although BlueZ may reconnect it on its own.
- An event that arrives while a pass is running is dropped, so a headset that becomes ready in the middle of a pass is picked up only at the next login, resume or adapter power-on.
- If the config file is missing or `gdbus` is not installed, the service exits and systemd does not restart it. Fix the problem, then run `systemctl --user restart z13-headset-autoconnect.service`.
- It reads the text that `bluetoothctl` prints. A BlueZ update that changes that text would show up as `unknown` or `not known to BlueZ` in the journal.
- A device that BlueZ has forgotten is reported as not known and skipped until you pair it again.
