# z13-brightness-sync

This package sets the built-in screen's brightness to the level that KDE PowerDevil's current power profile asks for, at login and after each wake from sleep. It fixes a level that stays wrong after a profile change. PowerDevil sets the screen only when the profile changes, so a low level from one profile can stick: for example, 30% from the LowBattery profile can remain after the charger is plugged in and the laptop wakes. It is written for an ASUS ROG Flow Z13 (GZ302EA) running KDE Plasma 6 on Wayland; other setups are untested.

## How it works

A user service runs one pass when you log in, and one more each time the laptop resumes from sleep (logind's `PrepareForSleep` signal with `false`). A login pass does not wait. A resume pass waits 3 seconds first, so PowerDevil can finish its own change.

Each pass does the following:

- Reads the current profile (`AC`, `Battery` or `LowBattery`) from PowerDevil.
- Reads that profile's level from `[<profile>][Display]` in `~/.config/powerdevilrc`. It uses the level only when `UseProfileSpecificDisplayBrightness=true` and `DisplayBrightness` is a number from 0 to 100.
- Finds the built-in display through ScreenBrightness and converts the level to that display's maximum brightness.
- Calls `SetBrightness` only when the value differs from the current one.

External displays are never set. The helper reads an external display's `IsInternal` flag only when that display is listed before the built-in one, and it never reads an external display's brightness. The config file is read on each pass, so an edit applies at the next login or wake without a restart.

If the profile sets no level, the helper does nothing for that pass, and the screen keeps its current level. This is the case for LowBattery when the file has no keys for it. If PowerDevil or ScreenBrightness does not answer, the helper retries 3 times, 5 seconds apart, and then does nothing for that pass. The next login or wake tries again. Each action is written to the journal as one line.

## Set the levels

The helper only reads `~/.config/powerdevilrc`. It never writes that file. Set the per-profile levels by hand, for example:

```
[AC][Display]
DisplayBrightness=100
UseProfileSpecificDisplayBrightness=true

[Battery][Display]
DisplayBrightness=40
UseProfileSpecificDisplayBrightness=true
```

## Requirements

It needs `busctl` (part of systemd) and `gdbus` (part of GLib). A KDE Plasma 6 system normally has both. Check:

```bash
command -v busctl gdbus
```

## Install

Preview the install. It changes nothing:

```bash
bash linux/z13-brightness-sync/install.sh --dry-run
```

Install, as your normal user. The installer refuses to run as root:

```bash
bash linux/z13-brightness-sync/install.sh
```

The installer copies the helper to `~/.local/bin/z13-brightness-sync`, copies the unit to `~/.config/systemd/user/`, and enables and starts the service. Starting the service runs a login pass at once, so the built-in screen moves to the current profile's level straight away.

## Check it works

Show what one pass would do now. It reads only and never sets brightness:

```bash
~/.local/bin/z13-brightness-sync once --dry-run
```

Run one real pass now, then exit:

```bash
~/.local/bin/z13-brightness-sync once
```

Show the service's recent log lines:

```bash
journalctl --user -u z13-brightness-sync.service -n 20
```

To test the wake path, change the built-in screen's brightness by hand so it differs from the level in `powerdevilrc`, suspend and resume the laptop, then read the journal. The log shows `pass: resume` and the level that was set.

## Options

| Option | Default | Meaning |
| --- | --- | --- |
| `--config PATH` | `~/.config/powerdevilrc` | PowerDevil config file to read |
| `--settle SECONDS` | `3` | Wait this long after a wake before setting the level |
| `watch` | default | Run a login pass, then one settled pass per wake. This is what the service runs |
| `once` | not set | Run one pass and exit |
| `once --dry-run` | not set | Print what one pass would do; reads only, never sets brightness |

## Uninstall

Run this from the repository root:

```bash
bash linux/z13-brightness-sync/install.sh --uninstall
```

It stops and disables the service, and removes the helper and the unit file. It keeps `~/.config/powerdevilrc`. The screen keeps its current level after uninstall.

## Known limits

- It sets the level only at login and after a wake. It does not react to a profile change, because PowerDevil already does that.
- It uses only the first built-in display it finds.
- If `gdbus` is missing, the service exits with status 2 and systemd does not restart it. Install `glib2`, then run `systemctl --user restart z13-brightness-sync.service`.
- It reads the reply text that `busctl` prints. A systemd change to that text would show up as `did not answer` in the journal.
