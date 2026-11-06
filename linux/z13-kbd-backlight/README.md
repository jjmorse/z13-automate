# z13-kbd-backlight

This folder puts the keyboard folio backlight back on after the laptop resumes from sleep or the lid is opened, when the backlight reads 0. It is a user service for an ASUS ROG Flow Z13 (GZ302EA) with CachyOS and KDE Plasma 6 on Wayland, and it is meant for that setup only. Its unit tests use fake buses, so they do not show how the live D-Bus services behave.

## What was wrong

On the folio keyboard the backlight is sometimes at 0 after the lid is closed and opened, or after the system resumes from sleep, and it stays off until it is turned up by hand. The kernel LED and KDE's PowerDevil both read 0, so the light is really off and PowerDevil treats 0 as the level it should have. The likely cause is PowerDevil saving 0 as the level to restore when the lid closes twice in quick succession. That is a guess: nothing logs backlight changes.

## How it works

The user service `z13-kbd-backlight` subscribes on the system bus to logind, which handles sleep and the lid. It acts on two events:

- `PrepareForSleep` with the argument false, which means the system has resumed.
- A change of the `LidClosed` property from true to false, which means the lid was opened.

At start it reads `LidClosed` once, so that the first real lid open counts as a change. The first value seen is only recorded and does not trigger anything. A change that does not include `LidClosed` is ignored.

Each event schedules two checks, 2 seconds and 6 seconds after it. The second check covers PowerDevil applying its own restore after the first one. A check asks PowerDevil, on the session bus, for the keyboard brightness:

- If the level is above 0, it does nothing and logs `keyboard backlight already on (level N)`.
- If the level is 0, it sets the configured level, or the maximum PowerDevil reports when none is configured. It logs `restored the keyboard backlight to N (<reason>, check <k> of 2)`, where the reason is `resume` or `lid opened`.
- If the maximum is 0, it logs that and does nothing.

A failed D-Bus call is retried up to 3 times, 2 seconds apart. After the last failure the check logs that it is giving up, and it waits for the next event. Checks that find the light on change nothing, so a resume and a lid open that arrive together, which schedule four checks, do no harm.

The service never acts at start-up, never writes to `/sys`, and never needs root.

## The trade-off

A light that was switched off on purpose before the sleep comes back on after a resume or a lid open whenever it reads 0. The service cannot tell a deliberate 0 from the fault. To keep the light off, stop the service as described in Turn it off.

## Configuration

`Z13_KBD_BACKLIGHT_LEVEL` sets the level to restore. It must be an integer of at least 1. When it is not set, the service restores the maximum that PowerDevil reports. A value above the maximum is clamped to it. An invalid value makes the service exit with status 2, which the unit does not restart on.

To set it, open a drop-in for the service:

```bash
systemctl --user edit z13-kbd-backlight.service
```

Add these lines in the editor, then save and close it:

```ini
[Service]
Environment=Z13_KBD_BACKLIGHT_LEVEL=2
```

Restart the service so it reads the new value:

```bash
systemctl --user restart z13-kbd-backlight.service
```

If the value is invalid, the service stays stopped until you fix the drop-in and restart it.

## Check it works

Show the service's recent log lines:

```bash
journalctl --user -u z13-kbd-backlight.service -n 20
```

Show only the restores and the checks that found the light on:

```bash
journalctl --user -u z13-kbd-backlight.service | grep -E 'restored the keyboard backlight|already on'
```

Read PowerDevil's current level. This is read-only:

```bash
qdbus6 org.kde.Solid.PowerManagement /org/kde/Solid/PowerManagement/Actions/KeyboardBrightnessControl org.kde.Solid.PowerManagement.Actions.KeyboardBrightnessControl.keyboardBrightness
```

## Install

The service needs PyGObject, which provides `gi`. Install it first:

```bash
sudo pacman -S --needed python-gobject
```

Preview the installer from the repository root. It changes nothing:

```bash
bash linux/z13-kbd-backlight/install.sh --dry-run
```

Install, as your normal user. The installer refuses to run as root:

```bash
bash linux/z13-kbd-backlight/install.sh
```

The installer copies the service to `~/.local/bin/z13-kbd-backlight`, copies the unit to `~/.config/systemd/user/`, and enables the service now and at login.

## Turn it off

Stop the service and keep it from starting at login:

```bash
systemctl --user disable --now z13-kbd-backlight.service
```

The backlight level is left as it is.

## Uninstall

Run this from the repository root:

```bash
bash linux/z13-kbd-backlight/install.sh --uninstall
```

The uninstall stops and disables the service, and removes the service script and the unit file. The backlight level is left as it is.

## Known limits

- The service needs PowerDevil's keyboard brightness interface, which KDE Plasma provides.
- The cause of the dark backlight is not known, so the service is a workaround for the symptom.
- The unit tests use fake buses. They do not cover the live D-Bus names, signal arguments or PowerDevil's replies.
