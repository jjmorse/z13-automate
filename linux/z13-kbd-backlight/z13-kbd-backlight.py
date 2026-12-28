#!/usr/bin/python3
"""Put the folio keyboard backlight back on after a resume from sleep or a lid open, when PowerDevil reads its level as 0."""

import os
import signal
import sys

from gi.repository import Gio, GLib, GLibUnix

PD = "org.kde.Solid.PowerManagement"
PD_PATH = "/org/kde/Solid/PowerManagement/Actions/KeyboardBrightnessControl"
PD_IFACE = "org.kde.Solid.PowerManagement.Actions.KeyboardBrightnessControl"
LOGIND = "org.freedesktop.login1"
LOGIND_PATH = "/org/freedesktop/login1"
LOGIND_IFACE = "org.freedesktop.login1.Manager"
PROPS = "org.freedesktop.DBus.Properties"
LEVEL_ENV = "Z13_KBD_BACKLIGHT_LEVEL"
CHECK_DELAYS_MS = (2000, 6000)  # checks after each event; the second covers PowerDevil applying its own restore
RETRY_DELAY_MS = 2000
RETRY_LIMIT = 3  # retries in a row after a failed D-Bus call


def log(msg):
    print(msg, flush=True)


def configured_level(env):
    """Return the level from Z13_KBD_BACKLIGHT_LEVEL, or None when it is unset so the maximum is used; raise ValueError on a non-integer or a value below 1."""
    text = env.get(LEVEL_ENV)
    if text is None:
        return None
    try:
        level = int(text)
    except ValueError:
        raise ValueError(f"{LEVEL_ENV} must be an integer, not {text!r}") from None
    if level < 1:
        raise ValueError(f"{LEVEL_ENV} must be at least 1, not {text!r}")
    return level


def target_level(configured, maximum):
    """Return the level to set: the maximum when none is configured, and never more than the maximum."""
    if configured is None:
        return maximum
    return min(configured, maximum)


def schedule_once(delay_ms, callback):
    """Run callback once, delay_ms from now, on the GLib main loop."""

    def fire():
        callback()
        return GLib.SOURCE_REMOVE

    GLib.timeout_add(delay_ms, fire)


class Retrier:
    """Runs attempt() now, and again delay_ms later while it returns False, up to limit retries in a row; then give_up() runs once.

    schedule(delay_ms, callback) runs callback once later; the tests pass a fake in its place.
    """

    def __init__(self, attempt, schedule, give_up, delay_ms=RETRY_DELAY_MS, limit=RETRY_LIMIT):
        self.attempt = attempt
        self.schedule = schedule
        self.give_up = give_up
        self.delay_ms = delay_ms
        self.limit = limit
        self.failures = 0

    def run(self):
        self._try()

    def _try(self):
        if self.attempt():
            return
        if self.failures < self.limit:
            self.failures += 1
            self.schedule(self.delay_ms, self._try)
        else:
            self.give_up()


def call(bus, dest, path, iface, method, params=None):
    return bus.call_sync(dest, path, iface, method, params, None, Gio.DBusCallFlags.NONE, -1, None)


def get_prop(bus, dest, path, iface, name):
    return call(bus, dest, path, PROPS, "Get", GLib.Variant("(ss)", (iface, name))).unpack()[0]


class Restorer:
    """Restores the keyboard backlight after a resume or a lid open, when PowerDevil reads its level as 0.

    The buses and the scheduler are passed in, so the tests can use fakes; schedule(delay_ms, callback) runs callback once later.
    """

    def __init__(self, session_bus, configured, schedule=schedule_once):
        self.session_bus = session_bus
        self.configured = configured
        self.schedule = schedule
        self.lid_closed = None  # the last LidClosed value seen; None until there is one

    def start(self, system_bus):
        """Subscribe to logind, then read LidClosed once so that the first real lid open counts as a change."""
        system_bus.signal_subscribe(LOGIND, LOGIND_IFACE, "PrepareForSleep", LOGIND_PATH, None,
                                    Gio.DBusSignalFlags.NONE, self.on_prepare_for_sleep)
        system_bus.signal_subscribe(LOGIND, PROPS, "PropertiesChanged", LOGIND_PATH, LOGIND_IFACE,
                                    Gio.DBusSignalFlags.NONE, self.on_properties_changed)
        self._read_lid_state(system_bus)

    def _read_lid_state(self, system_bus):
        """Read LidClosed with the usual retries. A value that arrives by signal first is kept, not overwritten."""

        def attempt():
            try:
                value = get_prop(system_bus, LOGIND, LOGIND_PATH, LOGIND_IFACE, "LidClosed")
            except GLib.Error as err:
                log(f"z13-kbd-backlight: cannot read LidClosed: {err.message}")
                return False
            if self.lid_closed is None:
                self.lid_closed = value
            return True

        def give_up():
            log("z13-kbd-backlight: giving up on reading LidClosed; the first lid change will set the state")

        Retrier(attempt, self.schedule, give_up=give_up).run()

    def on_prepare_for_sleep(self, _conn, _sender, _path, _iface, _signal, params, *_):
        """On resume (the argument is false), schedule the checks. Going to sleep does nothing."""
        (going_to_sleep,) = params.unpack()
        if not going_to_sleep:
            self.start_checks("resume")

    def on_properties_changed(self, _conn, _sender, _path, _iface, _signal, params, *_):
        """When LidClosed turns from true to false (the lid was opened), schedule the checks. The first value seen is only recorded."""
        _changed_iface, changed, _invalidated = params.unpack()
        if "LidClosed" not in changed:
            return
        was_closed = self.lid_closed
        self.lid_closed = changed["LidClosed"]
        if was_closed and not self.lid_closed:
            self.start_checks("lid opened")

    def start_checks(self, reason):
        """Schedule one check per entry in CHECK_DELAYS_MS, each counted from this event."""
        for number, delay_ms in enumerate(CHECK_DELAYS_MS, start=1):
            self.schedule(delay_ms, lambda number=number: self.run_check(number, reason))

    def run_check(self, number, reason):
        """Run one check with its own retry streak, so checks from different events never share a streak."""
        total = len(CHECK_DELAYS_MS)

        def give_up():
            log(f"z13-kbd-backlight: giving up on check {number} of {total} ({reason}) until the next event")

        Retrier(lambda: self.check_once(number, reason), self.schedule, give_up=give_up).run()

    def check_once(self, number, reason):
        """Read the level, and set the configured level if it is 0. Returns False when a D-Bus call fails, so the retrier tries again."""
        where = f"{reason}, check {number} of {len(CHECK_DELAYS_MS)}"
        try:
            level = call(self.session_bus, PD, PD_PATH, PD_IFACE, "keyboardBrightness").unpack()[0]
        except GLib.Error as err:
            log(f"z13-kbd-backlight: cannot read the keyboard backlight ({where}): {err.message}")
            return False
        if level > 0:
            log(f"keyboard backlight already on (level {level})")
            return True
        try:
            maximum = call(self.session_bus, PD, PD_PATH, PD_IFACE, "keyboardBrightnessMax").unpack()[0]
        except GLib.Error as err:
            log(f"z13-kbd-backlight: cannot read the keyboard backlight maximum ({where}): {err.message}")
            return False
        if maximum < 1:
            log(f"keyboard backlight is 0 and PowerDevil reports a maximum of {maximum}, so there is nothing to restore ({where})")
            return True
        target = target_level(self.configured, maximum)
        try:
            call(self.session_bus, PD, PD_PATH, PD_IFACE, "setKeyboardBrightness", GLib.Variant("(i)", (target,)))
        except GLib.Error as err:
            log(f"z13-kbd-backlight: cannot set the keyboard backlight to {target} ({where}): {err.message}")
            return False
        log(f"restored the keyboard backlight to {target} ({where})")
        return True


def quit_loop(loop):
    loop.quit()
    return GLib.SOURCE_REMOVE


def main():
    try:
        configured = configured_level(os.environ)
    except ValueError as err:
        log(f"z13-kbd-backlight: {err}")
        return 2
    try:
        session_bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    except GLib.Error as err:
        log(f"z13-kbd-backlight: no session bus: {err.message}")
        return 1
    try:
        system_bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
    except GLib.Error as err:
        log(f"z13-kbd-backlight: no system bus: {err.message}")
        return 1
    loop = GLib.MainLoop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        GLibUnix.signal_add(GLib.PRIORITY_DEFAULT, sig, quit_loop, loop)
    Restorer(session_bus, configured).start(system_bus)
    loop.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
