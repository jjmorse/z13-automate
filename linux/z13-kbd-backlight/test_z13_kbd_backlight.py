"""Hermetic unit tests for z13-kbd-backlight.py: fake session and system buses and a fake scheduler only, so nothing here touches the real bus, PowerDevil or logind."""

import contextlib
import importlib.machinery
import importlib.util
import io
import math
import os
import unittest
from unittest import mock

from gi.repository import Gio, GLib, GLibUnix

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "z13-kbd-backlight.py")
LEVEL = "Z13_KBD_BACKLIGHT_LEVEL"
PD = "org.kde.Solid.PowerManagement"
PD_PATH = "/org/kde/Solid/PowerManagement/Actions/KeyboardBrightnessControl"
PD_IFACE = "org.kde.Solid.PowerManagement.Actions.KeyboardBrightnessControl"
LOGIND = "org.freedesktop.login1"
LOGIND_PATH = "/org/freedesktop/login1"
LOGIND_IFACE = "org.freedesktop.login1.Manager"
PROPS = "org.freedesktop.DBus.Properties"
ALWAYS = math.inf  # fail() count for a method that fails on every call


def load_module(name):
    loader = importlib.machinery.SourceFileLoader(name, PATH)
    spec = importlib.util.spec_from_loader(name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


kbd = load_module("z13_kbd_backlight")


class FakePowerDevil:
    """Answers the three KeyboardBrightnessControl methods from a level and a maximum; fail() makes the next calls to a method raise. A real bus is never touched."""

    def __init__(self, level=0, maximum=4):
        self.level = level
        self.maximum = maximum
        self.failing = {}  # method name -> how many more calls raise
        self.calls = []  # method name of every call, failed or not
        self.set_calls = []  # level of every successful setKeyboardBrightness call

    def fail(self, method, times):
        self.failing[method] = times

    def call_sync(self, dest, path, iface, method, params, reply_type, flags, timeout, cancellable):
        self.calls.append(method)
        if self.failing.get(method, 0) > 0:
            self.failing[method] -= 1
            raise GLib.Error(f"{method} failed")
        if method == "keyboardBrightness":
            return GLib.Variant("(i)", (self.level,))
        if method == "keyboardBrightnessMax":
            return GLib.Variant("(i)", (self.maximum,))
        if method == "setKeyboardBrightness":
            (value,) = params.unpack()
            self.set_calls.append(value)
            self.level = value
            return GLib.Variant("()", ())
        raise AssertionError(f"unexpected method {method}")


class FakeLogind:
    """Answers the LidClosed Get on the system bus from a fixed value or error, and records subscriptions; a real bus is never touched."""

    def __init__(self, lid_closed=False, error=None):
        self.lid_closed = lid_closed
        self.error = error
        self.calls = []
        self.subscriptions = []

    def call_sync(self, dest, path, iface, method, params, reply_type, flags, timeout, cancellable):
        self.calls.append((dest, path, iface, method, params.unpack()))
        if self.error is not None:
            raise self.error
        return GLib.Variant("(v)", (GLib.Variant("b", self.lid_closed),))

    def signal_subscribe(self, sender, iface, member, path, arg0, flags, callback):
        self.subscriptions.append((sender, iface, member, path, arg0, callback))


class FakeScheduler:
    """Collects scheduled callbacks instead of using a GLib main loop; delays records every delay asked for, and fire_next() runs the oldest pending callback."""

    def __init__(self):
        self.calls = []
        self.delays = []

    def __call__(self, delay_ms, callback):
        self.calls.append((delay_ms, callback))
        self.delays.append(delay_ms)

    def fire_next(self):
        _delay_ms, callback = self.calls.pop(0)
        callback()


class Attempt:
    """Returns the scripted results in order, then default, and counts the calls."""

    def __init__(self, results, default=False):
        self.results = list(results)
        self.default = default
        self.count = 0

    def __call__(self):
        self.count += 1
        return self.results.pop(0) if self.results else self.default


def run_logged(action):
    """Run action with stdout captured, and return what it logged."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        action()
    return out.getvalue()


def drain(scheduler):
    """Run every pending callback, including the retries they schedule."""
    while scheduler.calls:
        scheduler.fire_next()


def prepare_for_sleep(going_to_sleep):
    return GLib.Variant("(b)", (going_to_sleep,))


def properties_changed(changed):
    """Build the (sa{sv}as) parameters that logind's PropertiesChanged signal carries."""
    values = {name: GLib.Variant("b", value) for name, value in changed.items()}
    return GLib.Variant("(sa{sv}as)", (LOGIND_IFACE, values, []))


def send_sleep(restorer, going_to_sleep):
    restorer.on_prepare_for_sleep(None, LOGIND, LOGIND_PATH, LOGIND_IFACE, "PrepareForSleep",
                                  prepare_for_sleep(going_to_sleep))


def send_lid(restorer, changed):
    restorer.on_properties_changed(None, LOGIND, LOGIND_PATH, PROPS, "PropertiesChanged",
                                   properties_changed(changed))


def make_restorer(power, configured=None):
    """Build a Restorer on a fake session bus with a fake scheduler, and return both."""
    scheduler = FakeScheduler()
    return kbd.Restorer(power, configured, schedule=scheduler), scheduler


class ConfigTest(unittest.TestCase):
    def test_unset_leaves_the_level_to_the_maximum(self):
        self.assertIsNone(kbd.configured_level({}))
        self.assertEqual(kbd.target_level(None, 4), 4)

    def test_valid_integer_is_used(self):
        self.assertEqual(kbd.configured_level({LEVEL: "3"}), 3)
        self.assertEqual(kbd.configured_level({LEVEL: "1"}), 1)

    def test_configured_level_below_the_maximum_is_used_as_it_is(self):
        self.assertEqual(kbd.target_level(2, 4), 2)

    def test_value_above_the_maximum_is_clamped_to_it(self):
        self.assertEqual(kbd.target_level(9, 4), 4)
        self.assertEqual(kbd.target_level(4, 4), 4)

    def test_non_integer_is_rejected_and_names_the_variable(self):
        for bad in ("", "on", "1.5", "0x1", "two"):
            with self.subTest(value=bad):
                with self.assertRaises(ValueError) as ctx:
                    kbd.configured_level({LEVEL: bad})
                self.assertIn(LEVEL, str(ctx.exception))

    def test_below_one_is_rejected_and_names_the_variable(self):
        for bad in ("0", "-1"):
            with self.subTest(value=bad):
                with self.assertRaises(ValueError) as ctx:
                    kbd.configured_level({LEVEL: bad})
                self.assertIn(LEVEL, str(ctx.exception))
                self.assertIn("at least 1", str(ctx.exception))


class RetrierTest(unittest.TestCase):
    def make(self, attempt):
        scheduler = FakeScheduler()
        gave_up = []
        retrier = kbd.Retrier(attempt, scheduler, give_up=lambda: gave_up.append(True))
        return retrier, scheduler, gave_up

    def test_a_failed_attempt_schedules_one_retry_two_seconds_later(self):
        attempt = Attempt([False], default=True)
        retrier, scheduler, gave_up = self.make(attempt)
        retrier.run()
        self.assertEqual(attempt.count, 1)
        self.assertEqual(scheduler.delays, [2000])
        self.assertEqual(gave_up, [])

    def test_a_successful_attempt_schedules_nothing(self):
        attempt = Attempt([True], default=False)
        retrier, scheduler, gave_up = self.make(attempt)
        retrier.run()
        self.assertEqual(attempt.count, 1)
        self.assertEqual(scheduler.calls, [])
        self.assertEqual(gave_up, [])

    def test_gives_up_after_three_retries_two_seconds_apart(self):
        attempt = Attempt([], default=False)
        retrier, scheduler, gave_up = self.make(attempt)
        retrier.run()
        drain(scheduler)
        self.assertEqual(attempt.count, 4)  # the first attempt plus three retries
        self.assertEqual(scheduler.delays, [2000, 2000, 2000])
        self.assertEqual(gave_up, [True])

    def test_success_on_a_retry_stops_the_streak(self):
        attempt = Attempt([False, False, True], default=False)
        retrier, scheduler, gave_up = self.make(attempt)
        retrier.run()
        drain(scheduler)
        self.assertEqual(attempt.count, 3)
        self.assertEqual(gave_up, [])


class StartUpTest(unittest.TestCase):
    def test_start_reads_the_lid_state_and_does_nothing_else(self):
        power = FakePowerDevil(level=0)
        logind = FakeLogind(lid_closed=True)
        restorer, scheduler = make_restorer(power)
        out = run_logged(lambda: restorer.start(logind))
        self.assertEqual(out, "")
        self.assertIs(restorer.lid_closed, True)
        self.assertEqual(logind.calls, [(LOGIND, LOGIND_PATH, PROPS, "Get", (LOGIND_IFACE, "LidClosed"))])
        self.assertEqual(power.calls, [])
        self.assertEqual(power.set_calls, [])
        self.assertEqual(scheduler.calls, [])

    def test_a_failing_initial_read_is_retried_then_given_up(self):
        power = FakePowerDevil(level=0)
        logind = FakeLogind(error=GLib.Error("not running"))
        restorer, scheduler = make_restorer(power)

        def start_and_drain():
            restorer.start(logind)
            drain(scheduler)

        out = run_logged(start_and_drain)
        self.assertEqual(len(logind.calls), 4)  # the first read plus three retries
        self.assertEqual(out.count("cannot read LidClosed: not running"), 4)
        self.assertIn("giving up on reading LidClosed", out)
        self.assertIsNone(restorer.lid_closed)
        self.assertEqual(power.calls, [])

    def test_a_lid_opened_after_starting_with_the_lid_closed_schedules_the_checks(self):
        logind = FakeLogind(lid_closed=True)
        restorer, scheduler = make_restorer(FakePowerDevil(level=0))
        run_logged(lambda: restorer.start(logind))
        self.assertEqual(scheduler.calls, [])
        send_lid(restorer, {"LidClosed": False})
        self.assertEqual(scheduler.delays, [2000, 6000])

    def test_start_listens_for_prepare_for_sleep_and_lid_changes_on_logind(self):
        logind = FakeLogind()
        restorer, _scheduler = make_restorer(FakePowerDevil())
        run_logged(lambda: restorer.start(logind))
        self.assertEqual(logind.subscriptions, [
            (LOGIND, LOGIND_IFACE, "PrepareForSleep", LOGIND_PATH, None, restorer.on_prepare_for_sleep),
            (LOGIND, PROPS, "PropertiesChanged", LOGIND_PATH, LOGIND_IFACE, restorer.on_properties_changed),
        ])


class SleepTest(unittest.TestCase):
    def test_resume_schedules_checks_at_2000_and_6000_ms(self):
        restorer, scheduler = make_restorer(FakePowerDevil())
        send_sleep(restorer, False)
        self.assertEqual(scheduler.delays, [2000, 6000])

    def test_going_to_sleep_schedules_nothing(self):
        power = FakePowerDevil(level=0)
        restorer, scheduler = make_restorer(power)
        send_sleep(restorer, True)
        self.assertEqual(scheduler.calls, [])
        self.assertEqual(power.calls, [])


class LidTest(unittest.TestCase):
    def setUp(self):
        self.power = FakePowerDevil(level=0)
        self.restorer, self.scheduler = make_restorer(self.power)

    def test_the_first_sighting_is_only_recorded(self):
        send_lid(self.restorer, {"LidClosed": False})
        self.assertIs(self.restorer.lid_closed, False)
        self.assertEqual(self.scheduler.calls, [])

    def test_true_to_false_schedules_the_checks(self):
        send_lid(self.restorer, {"LidClosed": True})
        send_lid(self.restorer, {"LidClosed": False})
        self.assertEqual(self.scheduler.delays, [2000, 6000])

    def test_false_to_true_schedules_nothing(self):
        send_lid(self.restorer, {"LidClosed": False})
        send_lid(self.restorer, {"LidClosed": True})
        self.assertEqual(self.scheduler.calls, [])
        self.assertIs(self.restorer.lid_closed, True)

    def test_a_change_without_lid_closed_is_ignored_and_keeps_the_last_value(self):
        send_lid(self.restorer, {"LidClosed": True})
        send_lid(self.restorer, {"Docked": False})
        self.assertIs(self.restorer.lid_closed, True)
        self.assertEqual(self.scheduler.calls, [])
        send_lid(self.restorer, {"LidClosed": False})
        self.assertEqual(self.scheduler.delays, [2000, 6000])

    def test_the_same_value_again_does_not_schedule_again(self):
        send_lid(self.restorer, {"LidClosed": True})
        send_lid(self.restorer, {"LidClosed": False})
        send_lid(self.restorer, {"LidClosed": False})
        self.assertEqual(self.scheduler.delays, [2000, 6000])

    def test_a_lid_open_after_a_failed_initial_read_is_only_recorded(self):
        logind = FakeLogind(error=GLib.Error("not running"))
        restorer, scheduler = make_restorer(FakePowerDevil(level=0))

        def start_and_drain():
            restorer.start(logind)
            drain(scheduler)

        run_logged(start_and_drain)
        send_lid(restorer, {"LidClosed": False})
        self.assertIs(restorer.lid_closed, False)
        self.assertEqual(scheduler.calls, [])


class RestoreTest(unittest.TestCase):
    def test_level_zero_is_restored_to_the_maximum_by_default(self):
        power = FakePowerDevil(level=0, maximum=4)
        restorer, scheduler = make_restorer(power)
        send_sleep(restorer, False)
        out = run_logged(lambda: drain(scheduler))
        self.assertEqual(power.set_calls, [4])
        self.assertEqual(out, "restored the keyboard backlight to 4 (resume, check 1 of 2)\n"
                              "keyboard backlight already on (level 4)\n")

    def test_a_configured_level_below_the_maximum_is_set(self):
        power = FakePowerDevil(level=0, maximum=4)
        restorer, scheduler = make_restorer(power, configured=2)
        send_lid(restorer, {"LidClosed": True})
        send_lid(restorer, {"LidClosed": False})
        out = run_logged(lambda: drain(scheduler))
        self.assertEqual(power.set_calls, [2])
        self.assertEqual(out, "restored the keyboard backlight to 2 (lid opened, check 1 of 2)\n"
                              "keyboard backlight already on (level 2)\n")

    def test_a_configured_level_above_the_maximum_is_clamped_when_restoring(self):
        power = FakePowerDevil(level=0, maximum=4)
        restorer, scheduler = make_restorer(power, configured=9)
        send_sleep(restorer, False)
        run_logged(lambda: drain(scheduler))
        self.assertEqual(power.set_calls, [4])

    def test_a_level_above_zero_is_left_alone_and_only_logged(self):
        power = FakePowerDevil(level=2, maximum=4)
        restorer, scheduler = make_restorer(power)
        send_sleep(restorer, False)
        out = run_logged(lambda: drain(scheduler))
        self.assertEqual(power.set_calls, [])
        self.assertNotIn("keyboardBrightnessMax", power.calls)
        self.assertEqual(out, "keyboard backlight already on (level 2)\n" * 2)

    def test_a_maximum_of_zero_skips_the_restore_without_a_retry(self):
        power = FakePowerDevil(level=0, maximum=0)
        restorer, scheduler = make_restorer(power)
        send_sleep(restorer, False)
        out = run_logged(lambda: drain(scheduler))
        self.assertEqual(power.set_calls, [])
        self.assertEqual(power.calls, ["keyboardBrightness", "keyboardBrightnessMax"] * 2)
        self.assertEqual(scheduler.delays, [2000, 6000])  # no retry was scheduled
        self.assertEqual(out,
                         "keyboard backlight is 0 and PowerDevil reports a maximum of 0, so there is nothing to restore (resume, check 1 of 2)\n"
                         "keyboard backlight is 0 and PowerDevil reports a maximum of 0, so there is nothing to restore (resume, check 2 of 2)\n")

    def test_a_failing_read_is_retried_three_times_and_then_given_up(self):
        power = FakePowerDevil(level=0, maximum=4)
        power.fail("keyboardBrightness", ALWAYS)
        restorer, scheduler = make_restorer(power)
        send_sleep(restorer, False)
        out = run_logged(lambda: drain(scheduler))
        self.assertEqual(power.calls.count("keyboardBrightness"), 8)  # each of the two checks: first attempt plus three retries
        self.assertEqual(power.set_calls, [])
        self.assertEqual(out.count("cannot read the keyboard backlight"), 8)
        self.assertIn("giving up on check 1 of 2 (resume) until the next event\n", out)
        self.assertIn("giving up on check 2 of 2 (resume) until the next event\n", out)

    def test_a_retry_that_succeeds_restores_the_level(self):
        power = FakePowerDevil(level=0, maximum=4)
        power.fail("keyboardBrightness", 2)
        restorer, scheduler = make_restorer(power)

        def check_and_drain():
            restorer.run_check(1, "resume")
            drain(scheduler)

        out = run_logged(check_and_drain)
        self.assertEqual(power.calls.count("keyboardBrightness"), 3)
        self.assertEqual(power.set_calls, [4])
        self.assertIn("restored the keyboard backlight to 4 (resume, check 1 of 2)\n", out)

    def test_a_failing_set_is_retried_and_then_succeeds(self):
        power = FakePowerDevil(level=0, maximum=4)
        power.fail("setKeyboardBrightness", 1)
        restorer, scheduler = make_restorer(power)

        def check_and_drain():
            restorer.run_check(1, "lid opened")
            drain(scheduler)

        out = run_logged(check_and_drain)
        self.assertEqual(power.calls.count("setKeyboardBrightness"), 2)
        self.assertEqual(power.set_calls, [4])
        self.assertIn("cannot set the keyboard backlight to 4 (lid opened, check 1 of 2)", out)
        self.assertIn("restored the keyboard backlight to 4 (lid opened, check 1 of 2)\n", out)

    def test_an_event_during_pending_checks_does_not_crash_and_restores_once(self):
        power = FakePowerDevil(level=0, maximum=4)
        restorer, scheduler = make_restorer(power)
        send_sleep(restorer, False)
        send_lid(restorer, {"LidClosed": True})
        send_lid(restorer, {"LidClosed": False})
        out = run_logged(lambda: drain(scheduler))
        self.assertEqual(power.set_calls, [4])
        self.assertEqual(out.count("restored the keyboard backlight"), 1)
        self.assertEqual(out.count("keyboard backlight already on (level 4)"), 3)


class MainTest(unittest.TestCase):
    def test_an_invalid_level_exits_with_2_before_any_bus_is_opened(self):
        out = io.StringIO()
        with mock.patch.dict(os.environ, {LEVEL: "0"}), \
                mock.patch.object(Gio, "bus_get_sync") as get_sync, \
                contextlib.redirect_stdout(out):
            code = kbd.main()
        self.assertEqual(code, 2)
        get_sync.assert_not_called()
        self.assertIn(f"{LEVEL} must be at least 1", out.getvalue())


class ImportTest(unittest.TestCase):
    def test_importing_the_module_does_not_touch_the_bus(self):
        with mock.patch.object(Gio, "bus_get_sync") as get_sync, \
                mock.patch.object(Gio, "bus_get") as get_async, \
                mock.patch.object(GLibUnix, "signal_add") as signal_add, \
                mock.patch.object(GLib, "timeout_add") as timeout_add:
            load_module("z13_kbd_backlight_import_check")
        for fake in (get_sync, get_async, signal_add, timeout_add):
            fake.assert_not_called()


if __name__ == "__main__":
    unittest.main()
