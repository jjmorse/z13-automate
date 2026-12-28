# Plan: put the keyboard backlight back after sleep and lid open

Branch: `kbd-backlight-restore`. Do not mention any private repository, private paths, hostnames or personal data in any file.

## Problem

On the Z13 folio keyboard the backlight is sometimes at 0 after the lid is closed and opened, or after the system resumes from sleep, and it stays off until it is turned up by hand. Both the kernel LED (`/sys/class/leds/asus::kbd_backlight*`) and KDE's PowerDevil read 0, so the light is really off and PowerDevil believes that is the intended level. The likely cause is PowerDevil saving 0 as the level to restore when the lid closes twice in quick succession (a lid close that wakes the machine and then suspends it again). That is a guess; nothing logs backlight changes.

## Design

A new folder `linux/z13-kbd-backlight/`, a user service in the same shape as `linux/z13-vkeyboard-follow/` (Python 3 with PyGObject `Gio`/`GLib`, a `.service` unit, `install.sh` with `--dry-run` and `--uninstall`, a `README.md` and hermetic unit tests):

1. Subscribe on the system bus to logind `PrepareForSleep` (act when the argument is false, which means resume) and to `PropertiesChanged` of `org.freedesktop.login1.Manager` for the `LidClosed` property (act when it turns from true to false, which means the lid was opened).
2. On either event, check 2 seconds later and again 6 seconds later. The second check covers PowerDevil applying its own restore after the first check.
3. A check reads PowerDevil's keyboard brightness over the session bus (service `org.kde.Solid.PowerManagement`, path `/org/kde/Solid/PowerManagement/Actions/KeyboardBrightnessControl`, interface `org.kde.Solid.PowerManagement.Actions.KeyboardBrightnessControl`, methods `keyboardBrightness`, `keyboardBrightnessMax` and `setKeyboardBrightness`, all on integers). If the level reads 0 it sets the configured level through PowerDevil, so PowerDevil's own idea of the level is corrected too. If the level is above 0 it does nothing.
4. The level to restore is `Z13_KBD_BACKLIGHT_LEVEL`, an integer of at least 1, default is the maximum PowerDevil reports. A value above the maximum is clamped to it.
5. Every restore is logged with its reason (`resume` or `lid opened`), the check number and the level it set, and a check that finds the light already on logs nothing at info level beyond a one-line "already on". A failed D-Bus call is retried up to 3 times, 2 seconds apart, then logged and given up until the next event.
6. It never acts at service start, never writes to `/sys` and never needs root.

Known trade-off, to state in the README: after a resume or lid open it turns the light on whenever it reads 0, so a light that was switched off on purpose before the sleep comes back on. The service can be stopped with `systemctl --user disable --now z13-kbd-backlight.service`.

## Validation

Hermetic unit tests (fake session and system buses, fake clock and scheduler; nothing touches the real bus, `/sys` or PowerDevil), run with `python3 -m unittest` from the folder. The orchestrator then runs the installer with `--dry-run`. Installing the service on the live machine is a separate step that needs the owner's approval. Rollback: `bash linux/z13-kbd-backlight/install.sh --uninstall`.
