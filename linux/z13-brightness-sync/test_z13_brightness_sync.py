"""Hermetic unit tests for z13-brightness-sync.py: a fake busctl runner, a fake sleep, a fake gdbus monitor and a temporary PowerDevil config; nothing touches the session bus, the real brightness or the home directory."""

import contextlib
import importlib.machinery
import importlib.util
import io
import os
import queue
import subprocess
import tempfile
import unittest
from unittest import mock

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "z13-brightness-sync.py")


def load_module(name):
    loader = importlib.machinery.SourceFileLoader(name, PATH)
    spec = importlib.util.spec_from_loader(name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


helper = load_module("z13_brightness_sync")
Event = helper.Event
MonitorError = helper.MonitorError
INTERNAL = "display74"
EXTERNAL = "display76"
INTERNAL_PATH = "/org/kde/ScreenBrightness/display74"
EXTERNAL_PATH = "/org/kde/ScreenBrightness/display76"
LOGIN_RESUME = "/org/freedesktop/login1: org.freedesktop.login1.Manager.PrepareForSleep (false,)\n"
LOGIN_SUSPEND = "/org/freedesktop/login1: org.freedesktop.login1.Manager.PrepareForSleep (true,)\n"
CLOSED_REASON = "login1 monitor ended (exit 1)"
CONFIG_TEXT = """[AC][Display]
DisplayBrightness=100
UseProfileSpecificDisplayBrightness=true

[AC][Performance]
PowerProfile=power-saver

[Battery][Display]
DisplayBrightness=40
UseProfileSpecificDisplayBrightness=true
"""
ALLOWED_MEMBERS = {"currentProfile", "DisplaysDBusNames", "IsInternal", "Brightness", "MaxBrightness",
                   "SetBrightness"}


def make_displays(internal_brightness=5000, internal_max=10000):
    return {
        INTERNAL: {"IsInternal": "b true", "Brightness": f"i {internal_brightness}",
                   "MaxBrightness": f"i {internal_max}"},
        EXTERNAL: {"IsInternal": "b false", "Brightness": "i 10000", "MaxBrightness": "i 10000"},
    }


class FakeBusctl:
    """Answers busctl --user from a script and records every call; a set changes the stored brightness, like the real display. Any call it does not expect raises, so a test notices stray D-Bus traffic."""

    def __init__(self, profile="AC", names=(INTERNAL, EXTERNAL), displays=None, set_ok=True):
        self.profile = profile
        self.names = names
        self.displays = displays if displays is not None else make_displays()
        self.set_ok = set_ok
        self.calls = []
        self.sets = []

    def __call__(self, argv, timeout):
        self.calls.append(argv)
        if argv[:2] != ["busctl", "--user"]:
            raise AssertionError(f"not a busctl --user call: {argv}")
        args = argv[2:]
        if args == ["call", helper.POWERDEVIL, helper.POWERDEVIL_PATH, helper.POWERDEVIL, "currentProfile"]:
            if self.profile is None:
                return 1, ""
            return 0, f's "{self.profile}"\n'
        if args == ["get-property", helper.BRIGHTNESS, helper.BRIGHTNESS_PATH, helper.BRIGHTNESS,
                    "DisplaysDBusNames"]:
            if self.names is None:
                return 1, ""
            quoted = "".join(f' "{name}"' for name in self.names)
            return 0, f"as {len(self.names)}{quoted}\n"
        if args[0] == "get-property" and args[3] == helper.DISPLAY_IFACE:
            path, prop = args[2], args[4]
            name = path.rsplit("/", 1)[-1]
            if not path.startswith(helper.BRIGHTNESS_PATH + "/") or name not in self.displays:
                return 1, ""
            value = self.displays[name].get(prop)
            return (1, "") if value is None else (0, value + "\n")
        if args[0] == "call" and args[1] == helper.BRIGHTNESS and args[4] == "SetBrightness":
            path, signature, value, flags = args[2], args[5], args[6], args[7]
            self.sets.append((path, signature, value, flags))
            if not self.set_ok:
                return 1, ""
            self.displays[path.rsplit("/", 1)[-1]]["Brightness"] = f"i {value}"
            return 0, ""
        raise AssertionError(f"unexpected busctl call: {args}")

    def touched(self, path):
        """Return every call argv that names the given display path."""
        return [argv for argv in self.calls if path in argv]


class FakeSleep:
    """Records each sleep in the same ordered log as the bus calls; an optional hook runs at each sleep, to simulate PowerDevil changing the level."""

    def __init__(self, log, on_sleep=None):
        self.log = log
        self.seconds = []
        self.on_sleep = on_sleep

    def __call__(self, seconds):
        self.seconds.append(seconds)
        self.log.append(("sleep", seconds))
        if self.on_sleep is not None:
            self.on_sleep()


class FakeMonitor:
    def __init__(self):
        self.stopped = False

    def stop(self):
        self.stopped = True


class FakeProcess:
    """Stands in for a gdbus monitor process: its stdout is fixed text and wait() and poll() return a fixed exit code."""

    def __init__(self, text, code=1):
        self.stdout = io.StringIO(text)
        self.code = code

    def wait(self):
        return self.code

    def poll(self):
        return self.code


class SyncCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.config = os.path.join(self.tmp.name, "powerdevilrc")
        self.write_config(CONFIG_TEXT)
        self.lines = []
        self.log = []
        self.sleep = FakeSleep(self.log)

    def write_config(self, text):
        with open(self.config, "w", encoding="utf-8") as handle:
            handle.write(text)

    def make_sync(self, bus, settle=3):
        return helper.Sync(helper.Bus(bus), self.config, self.sleep, self.lines.append, settle)

    def deps(self, bus, start_monitor=None):
        return helper.Deps(helper.Bus(bus), self.sleep, self.lines.append, start_monitor)


class ConfigTests(unittest.TestCase):
    def test_parses_nested_kde_groups(self):
        groups = helper.parse_kde_config(CONFIG_TEXT)
        self.assertEqual(groups[("AC", "Display")],
                         {"DisplayBrightness": "100", "UseProfileSpecificDisplayBrightness": "true"})
        self.assertEqual(groups[("AC", "Performance")], {"PowerProfile": "power-saver"})

    def test_skips_comments_and_blank_lines(self):
        groups = helper.parse_kde_config("# a comment\n\n[Display]\nKey=value\n")
        self.assertEqual(groups, {("Display",): {"Key": "value"}})

    def test_target_level_reads_profile_percent(self):
        groups = helper.parse_kde_config(CONFIG_TEXT)
        self.assertEqual(helper.target_level(groups, "AC"), (100, None))
        self.assertEqual(helper.target_level(groups, "Battery"), (40, None))

    def test_low_battery_without_keys_sets_nothing(self):
        groups = helper.parse_kde_config(CONFIG_TEXT)
        percent, why = helper.target_level(groups, "LowBattery")
        self.assertIsNone(percent)
        self.assertEqual(why, "LowBattery sets no profile-specific brightness")

    def test_profile_without_profile_specific_flag_sets_nothing(self):
        text = "[AC][Display]\nDisplayBrightness=60\nUseProfileSpecificDisplayBrightness=false\n"
        percent, why = helper.target_level(helper.parse_kde_config(text), "AC")
        self.assertIsNone(percent)
        self.assertEqual(why, "AC does not use its own brightness level")

    def test_out_of_range_level_sets_nothing(self):
        for value in ("150", "-5", "abc", ""):
            text = f"[AC][Display]\nDisplayBrightness={value}\nUseProfileSpecificDisplayBrightness=true\n"
            percent, _ = helper.target_level(helper.parse_kde_config(text), "AC")
            self.assertIsNone(percent, value)


class ParsingTests(unittest.TestCase):
    def test_brightness_rounds_to_nearest_step(self):
        self.assertEqual(helper.brightness_for(40, 10000), 4000)
        self.assertEqual(helper.brightness_for(100, 10000), 10000)
        self.assertEqual(helper.brightness_for(50, 7), 4)

    def test_brightness_stays_in_range(self):
        self.assertEqual(helper.brightness_for(100, 0), 0)
        self.assertEqual(helper.brightness_for(0, 10000), 0)

    def test_busctl_replies(self):
        self.assertEqual(helper.reply_string('s "AC"\n'), "AC")
        self.assertIs(helper.reply_bool("b true\n"), True)
        self.assertIs(helper.reply_bool("b false\n"), False)
        self.assertIsNone(helper.reply_bool("i 1\n"))
        self.assertEqual(helper.reply_int("i 10000\n"), 10000)
        self.assertEqual(helper.reply_strings('as 2 "display74" "display76"\n'), ["display74", "display76"])
        self.assertEqual(helper.reply_strings("as 0\n"), [])

    def test_malformed_replies_are_none(self):
        self.assertIsNone(helper.reply_string("garbage"))
        self.assertIsNone(helper.reply_int('s "5"'))
        self.assertIsNone(helper.reply_strings('as 3 "a" "b"'))


class PassTests(SyncCase):
    def test_sets_internal_display_to_profile_level(self):
        bus = FakeBusctl(profile="AC")
        self.make_sync(bus).run_pass("once", settle=False)
        self.assertEqual(bus.sets, [(INTERNAL_PATH, "iu", "10000", "0")])
        self.assertIn("pass: once", self.lines)
        self.assertIn("AC: set built-in screen to 100% (10000 of 10000, was 5000)", self.lines)

    def test_battery_profile_uses_its_own_level(self):
        bus = FakeBusctl(profile="Battery")
        self.make_sync(bus).run_pass("once", settle=False)
        self.assertEqual(bus.sets, [(INTERNAL_PATH, "iu", "4000", "0")])

    def test_external_display_listed_first_is_only_checked_for_is_internal(self):
        bus = FakeBusctl(profile="AC", names=(EXTERNAL, INTERNAL))
        self.make_sync(bus).run_pass("once", settle=False)
        self.assertEqual([argv[6] for argv in bus.touched(EXTERNAL_PATH)], ["IsInternal"])
        self.assertFalse(any(path == EXTERNAL_PATH for path, *_ in bus.sets))
        self.assertEqual(bus.sets, [(INTERNAL_PATH, "iu", "10000", "0")])

    def test_external_display_is_not_queried_when_built_in_comes_first(self):
        bus = FakeBusctl(profile="AC")
        self.make_sync(bus).run_pass("once", settle=False)
        self.assertEqual(bus.touched(EXTERNAL_PATH), [])
        self.assertEqual(bus.sets, [(INTERNAL_PATH, "iu", "10000", "0")])

    def test_already_at_level_sets_nothing(self):
        bus = FakeBusctl(profile="AC", displays=make_displays(internal_brightness=10000))
        self.make_sync(bus).run_pass("once", settle=False)
        self.assertEqual(bus.sets, [])
        self.assertIn("AC: built-in screen already at 100%", self.lines)

    def test_dry_run_reads_but_never_sets(self):
        bus = FakeBusctl(profile="AC")
        self.make_sync(bus).run_pass("once", settle=False, dry_run=True)
        self.assertEqual(bus.sets, [])
        self.assertTrue(any("would set built-in screen to 100%" in line for line in self.lines))

    def test_low_battery_with_no_keys_changes_nothing(self):
        bus = FakeBusctl(profile="LowBattery")
        self.make_sync(bus).run_pass("login", settle=False)
        self.assertEqual(bus.sets, [])
        self.assertIn("LowBattery sets no profile-specific brightness; nothing changed", self.lines)

    def test_failed_set_is_logged_not_raised(self):
        bus = FakeBusctl(profile="AC", set_ok=False)
        self.make_sync(bus).run_pass("once", settle=False)
        self.assertEqual(len(bus.sets), 1)
        self.assertIn("AC: could not set built-in screen to 100%", self.lines)

    def test_missing_config_changes_nothing(self):
        os.remove(self.config)
        bus = FakeBusctl(profile="AC")
        self.make_sync(bus).run_pass("once", settle=False)
        self.assertEqual(bus.sets, [])
        self.assertTrue(any(line.startswith("cannot read ") for line in self.lines))

    def test_no_built_in_display_changes_nothing(self):
        bus = FakeBusctl(profile="AC", names=(EXTERNAL,), displays={EXTERNAL: make_displays()[EXTERNAL]})
        self.make_sync(bus).run_pass("once", settle=False)
        self.assertEqual(bus.sets, [])
        self.assertIn("no built-in display answered; nothing changed", self.lines)

    def test_powerdevil_missing_retries_then_gives_up(self):
        bus = FakeBusctl(profile=None)
        self.make_sync(bus).run_pass("login", settle=False)
        profile_calls = [argv for argv in bus.calls if "currentProfile" in argv]
        self.assertEqual(len(profile_calls), helper.ATTEMPTS)
        self.assertEqual(self.sleep.seconds, [helper.ATTEMPT_GAP_SECONDS] * (helper.ATTEMPTS - 1))
        self.assertEqual(bus.sets, [])
        self.assertIn("PowerDevil did not answer after 3 attempts", self.lines)

    def test_screen_brightness_missing_retries_then_gives_up(self):
        bus = FakeBusctl(profile="AC", names=None)
        self.make_sync(bus).run_pass("login", settle=False)
        self.assertEqual(bus.sets, [])
        self.assertIn("ScreenBrightness did not answer after 3 attempts", self.lines)

    def test_settle_waits_before_the_pass(self):
        bus = FakeBusctl(profile="AC")
        self.make_sync(bus, settle=3).run_pass("resume", settle=True)
        self.assertEqual(self.sleep.seconds, [3])
        self.assertIn("waiting 3 s for PowerDevil to settle", self.lines)

    def test_only_known_methods_are_called(self):
        bus = FakeBusctl(profile="AC")
        self.make_sync(bus).run_pass("once", settle=False)
        self.assertLessEqual({argv[6] for argv in bus.calls}, ALLOWED_MEMBERS)


class ServiceTests(SyncCase):
    def test_resume_reapplies_level_after_powerdevil_resets_it(self):
        bus = FakeBusctl(profile="AC", displays=make_displays(internal_brightness=4000))

        def powerdevil_restores_other_level():
            bus.displays[INTERNAL]["Brightness"] = "i 3000"

        self.sleep.on_sleep = powerdevil_restores_other_level
        sync = self.make_sync(bus, settle=3)
        events = queue.Queue()
        events.put(Event(helper.RESUME, helper.RESUME))
        events.put(Event(helper.CLOSED, CLOSED_REASON))
        code = helper.run_service(sync, events, self.lines.append)
        self.assertEqual(code, 1)
        self.assertEqual(self.sleep.seconds, [3])
        self.assertLess(self.lines.index("pass: login"), self.lines.index("pass: resume"))
        self.assertEqual([entry[1:] for entry in bus.sets], [("iu", "10000", "0"), ("iu", "10000", "0")])
        self.assertIn(f"{CLOSED_REASON}; exiting so systemd can restart the service", self.lines)

    def test_login_pass_runs_without_waiting(self):
        bus = FakeBusctl(profile="AC")
        events = queue.Queue()
        events.put(Event(helper.CLOSED, CLOSED_REASON))
        helper.run_service(self.make_sync(bus, settle=3), events, self.lines.append)
        self.assertEqual(self.sleep.seconds, [])
        self.assertEqual(len(bus.sets), 1)

    def test_event_line_parsing(self):
        self.assertEqual(helper.event_from_line(LOGIN_RESUME), Event(helper.RESUME, helper.RESUME))
        self.assertIsNone(helper.event_from_line(LOGIN_SUSPEND))
        self.assertIsNone(helper.event_from_line("/some/other: unrelated signal\n"))

    def test_sleep_monitor_queues_resume_then_closed(self):
        events = queue.Queue()
        process = FakeProcess(LOGIN_SUSPEND + LOGIN_RESUME, code=1)
        with mock.patch.object(helper.subprocess, "Popen", return_value=process) as popen:
            monitor = helper.SleepMonitor(events)
            monitor.start()
        self.assertEqual(popen.call_args.args[0], helper.LOGIN_ARGV)
        self.assertEqual(events.get(timeout=5), Event(helper.RESUME, helper.RESUME))
        closed = events.get(timeout=5)
        self.assertEqual(closed.kind, helper.CLOSED)
        self.assertEqual(closed.reason, CLOSED_REASON)
        monitor.stop()

    def test_missing_gdbus_is_a_monitor_error(self):
        with mock.patch.object(helper.shutil, "which", return_value=None):
            with self.assertRaises(MonitorError):
                helper.start_monitor(queue.Queue())


class MainTests(SyncCase):
    def test_once_runs_one_pass_and_exits_zero(self):
        bus = FakeBusctl(profile="AC")
        code = helper.main(["--config", self.config, "once"], self.deps(bus))
        self.assertEqual(code, 0)
        self.assertEqual(len(bus.sets), 1)

    def test_once_dry_run_sets_nothing(self):
        bus = FakeBusctl(profile="AC")
        code = helper.main(["--config", self.config, "once", "--dry-run"], self.deps(bus))
        self.assertEqual(code, 0)
        self.assertEqual(bus.sets, [])

    def test_no_subcommand_runs_watch(self):
        bus = FakeBusctl(profile="AC")
        monitor = FakeMonitor()

        def start(events):
            events.put(Event(helper.CLOSED, CLOSED_REASON))
            return monitor

        code = helper.main(["--config", self.config], self.deps(bus, start_monitor=start))
        self.assertEqual(code, 1)
        self.assertTrue(monitor.stopped)
        self.assertEqual(len(bus.sets), 1)

    def test_monitor_failure_exits_two_without_bus_calls(self):
        bus = FakeBusctl(profile="AC")

        def refuse(events):
            raise MonitorError("gdbus not found; it comes with glib2")

        code = helper.main(["--config", self.config], self.deps(bus, start_monitor=refuse))
        self.assertEqual(code, 2)
        self.assertEqual(bus.calls, [])
        self.assertIn("error: gdbus not found; it comes with glib2", self.lines)

    def test_bad_option_exits_two(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as ctx:
                helper.main(["--no-such-option"], self.deps(FakeBusctl()))
        self.assertEqual(ctx.exception.code, 2)

    def test_run_command_reports_failures_without_raising(self):
        self.assertEqual(helper.run_command(["/nonexistent/z13-brightness-sync-test-program"], 1), (None, ""))
        with mock.patch.object(helper.subprocess, "run", side_effect=subprocess.TimeoutExpired("busctl", 1)):
            self.assertEqual(helper.run_command(["busctl"], 1), (None, ""))


if __name__ == "__main__":
    unittest.main()
