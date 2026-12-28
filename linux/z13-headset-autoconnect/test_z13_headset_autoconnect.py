"""Hermetic unit tests for z13-headset-autoconnect.py and its install.sh: a fake bluetoothctl runner, a fake sleep, fake monitors and a temporary config file, and an installer run in an empty temporary home with fake systemctl, bluetoothctl and gdbus; nothing touches Bluetooth, systemd, the system bus or the home directory."""

import contextlib
import importlib.machinery
import importlib.util
import io
import os
import queue
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "z13-headset-autoconnect.py")
INSTALLER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "install.sh")
FAKE_TOOLS = ("systemctl", "bluetoothctl", "gdbus")
# A fake tool: it records its name and arguments in the log file named by Z13_FAKE_LOG and does nothing else.
FAKE_TOOL_SCRIPT = '#!/bin/sh\necho "$(basename "$0") $*" >> "$Z13_FAKE_LOG"\n'


def load_module(name):
    loader = importlib.machinery.SourceFileLoader(name, PATH)
    spec = importlib.util.spec_from_loader(name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


helper = load_module("z13_headset_autoconnect")
ConfigError = helper.ConfigError
Event = helper.Event
MAC = "00:11:22:33:44:55"
OTHER = "66:77:88:99:AA:BB"
LOGIN_RESUME = "/org/freedesktop/login1: org.freedesktop.login1.Manager.PrepareForSleep (false,)\n"
LOGIN_SUSPEND = "/org/freedesktop/login1: org.freedesktop.login1.Manager.PrepareForSleep (true,)\n"
BLUEZ_POWERED = ("/org/bluez/hci0: org.freedesktop.DBus.Properties.PropertiesChanged "
                 "('org.bluez.Adapter1', {'Powered': <true>}, @as [])\n")
BLUEZ_POWERED_MIXED = ("/org/bluez/hci0: org.freedesktop.DBus.Properties.PropertiesChanged "
                       "('org.bluez.Adapter1', {'Discovering': <true>, 'Powered': <true>}, @as [])\n")
BLUEZ_POWERED_OFF = ("/org/bluez/hci0: org.freedesktop.DBus.Properties.PropertiesChanged "
                     "('org.bluez.Adapter1', {'Powered': <false>}, @as [])\n")
BLUEZ_DEVICE_POWERED = ("/org/bluez/hci0/dev_00_11_22_33_44_55: org.freedesktop.DBus.Properties.PropertiesChanged "
                        "('org.bluez.Device1', {'Powered': <true>}, @as [])\n")
BLUEZ_RSSI = ("/org/bluez/hci0/dev_00_11_22_33_44_55: org.freedesktop.DBus.Properties.PropertiesChanged "
              "('org.bluez.Device1', {'RSSI': <-60>}, @as [])\n")


def show_text(powered):
    return ("Controller 00:11:22:33:44:AA (public)\n"
            "\tName: Test Controller\n"
            f"\tPowered: {powered}\n"
            "\tPairable: yes\n")


def info_text(mac, connected, trusted="yes"):
    return (f"Device {mac} (public)\n"
            "\tName: Test Headset\n"
            "\tIcon: audio-headset\n"
            "\tPaired: yes\n"
            f"\tTrusted: {trusted}\n"
            "\tBlocked: no\n"
            f"\tConnected: {connected}\n"
            f"\tBREDR.Connected: {connected}\n"
            "DBG: cs_proxies is empty\n")


class FakeRunner:
    """Answers bluetoothctl from a script; each connect pops one outcome: True connects, False exits 1, None times out."""

    def __init__(self, powered="yes", known=(MAC,), connected=(), attempts=(), log=None, on_call=None):
        self.powered = powered
        self.known = set(known)
        self.connected = set(connected)
        self.attempts = list(attempts)
        self.calls = []
        self.timeouts = []
        self.log = log if log is not None else []
        self.on_call = on_call

    def __call__(self, argv, timeout):
        args = argv[1:]
        self.calls.append(args)
        self.timeouts.append(timeout)
        self.log.append(("run", args))
        if self.on_call is not None:
            self.on_call(args)
        if args[0] == "show":
            if self.powered is None:
                return 0, "No default controller available\n"
            return 0, show_text(self.powered)
        mac = args[1]
        if args[0] == "info":
            if mac in self.known:
                return 0, info_text(mac, "yes" if mac in self.connected else "no")
            return 1, f"Device {mac} not available\n"
        if args[0] == "connect":
            outcome = self.attempts.pop(0) if self.attempts else False
            if outcome is None:
                return None, ""
            if outcome:
                self.connected.add(mac)
                return 0, "Connection successful\n"
            return 1, "Failed to connect\n"
        raise AssertionError(f"unexpected bluetoothctl call: {args}")

    def connects(self):
        return [args for args in self.calls if args[0] == "connect"]


class FakeSleep:
    """Records each sleep in the same ordered log as the runner calls, so tests can check ordering."""

    def __init__(self, log):
        self.log = log
        self.seconds = []

    def __call__(self, seconds):
        self.seconds.append(seconds)
        self.log.append(("sleep", seconds))


class FakeMonitor:
    def __init__(self):
        self.stopped = False

    def stop(self):
        self.stopped = True


class FakeEvents:
    """A stand-in for the event queue: get() returns the scripted events in order; events the test adds with put_during_pass() are returned by get_nowait(), which is how a pass's absorb step sees them."""

    def __init__(self, scripted=()):
        self.scripted = list(scripted)
        self.during = []

    def put_during_pass(self, event):
        self.during.append(event)

    def get_nowait(self):
        if self.during:
            return self.during.pop(0)
        raise queue.Empty

    def get(self):
        return self.scripted.pop(0)


class ServiceCase(unittest.TestCase):
    def setUp(self):
        self.lines = []
        self.log = []
        self.sleep = FakeSleep(self.log)

    def out(self, message):
        self.lines.append(message)

    def headset(self, runner, devices=(MAC,)):
        bluetooth = helper.Bluetooth(runner)
        return helper.Headset(list(devices), bluetooth, self.sleep, self.out)


class ConfigTests(unittest.TestCase):
    def test_device_lines_are_normalised_to_upper_case(self):
        devices, messages = helper.parse_config("DEVICE=00:11:22:33:44:aa\n")
        self.assertEqual(devices, ["00:11:22:33:44:AA"])
        self.assertEqual(messages, [])

    def test_several_devices_on_one_line_and_repeated_lines_keep_order_without_duplicates(self):
        devices, _ = helper.parse_config(f"DEVICE={MAC} {OTHER}\nDEVICE={MAC}\n")
        self.assertEqual(devices, [MAC, OTHER])

    def test_comments_and_blank_lines_are_skipped_silently(self):
        devices, messages = helper.parse_config(f"# headset\n\n   \nDEVICE={MAC}\n# end\n")
        self.assertEqual(devices, [MAC])
        self.assertEqual(messages, [])

    def test_unknown_keys_are_reported(self):
        devices, messages = helper.parse_config(f"VOLUME=3\nDEVICE={MAC}\n")
        self.assertEqual(devices, [MAC])
        self.assertEqual(messages, ["ignored config line 1: VOLUME=3"])

    def test_invalid_address_is_reported_and_skipped(self):
        devices, messages = helper.parse_config(f"DEVICE=not-a-mac {MAC}\n")
        self.assertEqual(devices, [MAC])
        self.assertEqual(messages, ["ignored invalid address 'not-a-mac' on config line 1"])

    def test_load_config_reads_the_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "headset.conf")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(f"DEVICE={MAC}\n")
            self.assertEqual(helper.load_config(path), ([MAC], []))

    def test_load_config_missing_file_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ConfigError):
                helper.load_config(os.path.join(tmp, "absent.conf"))

    def test_load_config_without_a_valid_device_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "headset.conf")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("DEVICE=nonsense\n")
            with self.assertRaises(ConfigError):
                helper.load_config(path)


class ParsingTests(unittest.TestCase):
    def test_adapter_powered_reads_yes_no_and_missing(self):
        self.assertTrue(helper.Bluetooth(FakeRunner(powered="yes")).adapter_powered())
        self.assertFalse(helper.Bluetooth(FakeRunner(powered="no")).adapter_powered())
        self.assertIsNone(helper.Bluetooth(FakeRunner(powered=None)).adapter_powered())

    def test_adapter_powered_is_none_when_bluetoothctl_fails(self):
        def failing(argv, timeout):
            return 1, ""
        self.assertIsNone(helper.Bluetooth(failing).adapter_powered())

    def test_device_reads_fields_and_ignores_unindented_lines(self):
        def runner(argv, timeout):
            return 0, info_text(MAC, "yes", trusted="no")
        info = helper.Bluetooth(runner).device(MAC)
        self.assertEqual(info["Connected"], "yes")
        self.assertEqual(info["Trusted"], "no")
        self.assertEqual(info["Name"], "Test Headset")
        self.assertNotIn("DBG", info)

    def test_device_is_none_when_bluetoothctl_does_not_know_it(self):
        self.assertIsNone(helper.Bluetooth(FakeRunner(known=())).device(MAC))

    def test_event_lines_map_to_resume_and_adapter_on_only(self):
        self.assertEqual(helper.event_from_line("login1", LOGIN_RESUME), Event("resume", "resume"))
        self.assertIsNone(helper.event_from_line("login1", LOGIN_SUSPEND))
        self.assertEqual(helper.event_from_line("bluez", BLUEZ_POWERED), Event("adapter on", "adapter on"))
        self.assertEqual(helper.event_from_line("bluez", BLUEZ_POWERED_MIXED), Event("adapter on", "adapter on"))
        self.assertIsNone(helper.event_from_line("bluez", BLUEZ_POWERED_OFF))
        self.assertIsNone(helper.event_from_line("bluez", BLUEZ_DEVICE_POWERED))
        self.assertIsNone(helper.event_from_line("bluez", BLUEZ_RSSI))
        self.assertIsNone(helper.event_from_line("bluez", LOGIN_RESUME))
        self.assertIsNone(helper.event_from_line("login1", BLUEZ_POWERED))


class PassTests(ServiceCase):
    def test_connected_device_is_left_alone(self):
        runner = FakeRunner(connected=(MAC,))
        self.headset(runner).run_pass("login", settle=False)
        self.assertEqual(runner.connects(), [])
        self.assertIn(f"{MAC}: already connected", self.lines)

    def test_adapter_off_skips_every_device(self):
        runner = FakeRunner(powered="no", attempts=[True])
        self.headset(runner, devices=(MAC, OTHER)).run_pass("login", settle=False)
        self.assertEqual(runner.connects(), [])
        self.assertIn("adapter is off; skipping this pass", self.lines)

    def test_unreadable_adapter_skips_every_device(self):
        runner = FakeRunner(powered=None, attempts=[True])
        self.headset(runner).run_pass("login", settle=False)
        self.assertEqual(runner.connects(), [])
        self.assertIn("adapter state unknown; skipping this pass", self.lines)

    def test_unknown_device_is_skipped(self):
        runner = FakeRunner(known=(), attempts=[True])
        self.headset(runner).run_pass("login", settle=False)
        self.assertEqual(runner.connects(), [])
        self.assertIn(f"{MAC}: not known to BlueZ; skipped", self.lines)

    def test_first_attempt_success_stops_and_waits_for_nothing(self):
        runner = FakeRunner(attempts=[True])
        self.headset(runner).run_pass("login", settle=False)
        self.assertEqual(runner.connects(), [["connect", MAC]])
        self.assertEqual(self.sleep.seconds, [])
        self.assertIn(f"{MAC}: connected on attempt 1 of 3", self.lines)

    def test_second_attempt_success_waits_five_seconds_between(self):
        runner = FakeRunner(attempts=[False, True])
        self.headset(runner).run_pass("login", settle=False)
        self.assertEqual(len(runner.connects()), 2)
        self.assertEqual(self.sleep.seconds, [5])
        self.assertIn(f"{MAC}: connected on attempt 2 of 3", self.lines)

    def test_three_failures_give_up_with_a_timeout_and_a_message(self):
        runner = FakeRunner(attempts=[False, None, False])
        self.headset(runner).run_pass("login", settle=False)
        self.assertEqual(len(runner.connects()), 3)
        self.assertEqual(self.sleep.seconds, [5, 5])
        self.assertIn(f"{MAC}: attempt 2 of 3 failed (timed out or could not run)", self.lines)
        self.assertIn(f"{MAC}: not connected after 3 attempts", self.lines)

    def test_connect_uses_the_connect_timeout_and_exact_arguments(self):
        runner = FakeRunner(attempts=[True])
        self.headset(runner).run_pass("login", settle=False)
        self.assertEqual(runner.calls, [["show"], ["info", MAC], ["connect", MAC], ["info", MAC]])
        self.assertEqual(runner.timeouts, [5, 5, 10, 5])

    def test_each_device_gets_its_own_connect(self):
        runner = FakeRunner(known=(MAC, OTHER), attempts=[True, True])
        self.headset(runner, devices=(MAC, OTHER)).run_pass("login", settle=False)
        self.assertEqual(runner.connects(), [["connect", MAC], ["connect", OTHER]])

    def test_resume_waits_before_the_first_try(self):
        runner = FakeRunner(attempts=[True], log=self.log)
        self.headset(runner).run_pass("resume", settle=True)
        self.assertEqual(self.log[0], ("sleep", 5))
        self.assertEqual(self.log[1], ("run", ["show"]))

    def test_login_pass_does_not_wait(self):
        runner = FakeRunner(attempts=[True], log=self.log)
        self.headset(runner).run_pass("login", settle=False)
        self.assertEqual(self.sleep.seconds, [])
        self.assertEqual(self.log[0], ("run", ["show"]))

    def test_dry_run_reads_only_and_never_connects(self):
        runner = FakeRunner(attempts=[True])
        self.headset(runner).run_pass("dry run", settle=False, dry_run=True)
        self.assertEqual(runner.connects(), [])
        self.assertEqual({args[0] for args in runner.calls}, {"show", "info"})
        self.assertTrue(any("would connect" in line for line in self.lines))


class ServiceTests(ServiceCase):
    def test_several_events_during_a_pass_give_one_follow_up_pass(self):
        events = FakeEvents([Event("resume", "resume"), Event("closed", "login1 monitor ended (exit 1)")])
        shows = []

        def during_resume(args):
            if args[0] == "show":
                shows.append(args)
                if len(shows) == 2:
                    events.put_during_pass(Event("adapter on", "adapter on"))
                    events.put_during_pass(Event("resume", "resume"))

        runner = FakeRunner(connected=(MAC,), on_call=during_resume)
        self.assertEqual(helper.run_service(self.headset(runner), events, self.out), 1)
        self.assertEqual([line for line in self.lines if line.startswith("pass:")],
                         ["pass: login", "pass: resume", "pass: resume"])
        self.assertEqual(len(shows), 3)
        self.assertEqual(self.sleep.seconds, [5, 5])
        self.assertEqual(self.lines[-1], "login1 monitor ended (exit 1); exiting so systemd can restart the service")

    def test_event_during_the_login_pass_gives_a_settled_follow_up(self):
        events = FakeEvents([Event("closed", "bluez monitor ended (exit 1)")])
        shows = []

        def during_login(args):
            if args[0] == "show":
                shows.append(args)
                if len(shows) == 1:
                    events.put_during_pass(Event("adapter on", "adapter on"))

        runner = FakeRunner(connected=(MAC,), on_call=during_login)
        self.assertEqual(helper.run_service(self.headset(runner), events, self.out), 1)
        self.assertEqual([line for line in self.lines if line.startswith("pass:")], ["pass: login", "pass: adapter on"])
        self.assertEqual(self.sleep.seconds, [5])

    def test_events_during_a_follow_up_pass_give_another_follow_up(self):
        events = FakeEvents([Event("resume", "resume"), Event("closed", "login1 monitor ended (exit 1)")])
        shows = []

        def during_passes(args):
            if args[0] == "show":
                shows.append(args)
                if len(shows) == 2:
                    events.put_during_pass(Event("adapter on", "adapter on"))
                elif len(shows) == 3:
                    events.put_during_pass(Event("resume", "resume"))

        runner = FakeRunner(connected=(MAC,), on_call=during_passes)
        self.assertEqual(helper.run_service(self.headset(runner), events, self.out), 1)
        self.assertEqual([line for line in self.lines if line.startswith("pass:")],
                         ["pass: login", "pass: resume", "pass: adapter on", "pass: resume"])
        self.assertEqual(len(shows), 4)

    def test_monitor_closing_after_an_event_mid_pass_ends_without_a_follow_up(self):
        events = FakeEvents([Event("resume", "resume")])
        shows = []

        def during_resume(args):
            if args[0] == "show":
                shows.append(args)
                if len(shows) == 2:
                    events.put_during_pass(Event("adapter on", "adapter on"))
                    events.put_during_pass(Event("closed", "test monitor ended (exit 1)"))

        runner = FakeRunner(connected=(MAC,), on_call=during_resume)
        self.assertEqual(helper.run_service(self.headset(runner), events, self.out), 1)
        self.assertEqual([line for line in self.lines if line.startswith("pass:")], ["pass: login", "pass: resume"])
        self.assertEqual(len(shows), 2)
        self.assertEqual(self.lines[-1], "test monitor ended (exit 1); exiting so systemd can restart the service")

    def test_resume_event_runs_a_settled_pass(self):
        events = FakeEvents([Event("resume", "resume"), Event("closed", "login1 monitor ended (exit 1)")])
        runner = FakeRunner(connected=(MAC,), log=self.log)
        self.assertEqual(helper.run_service(self.headset(runner), events, self.out), 1)
        self.assertEqual([line for line in self.lines if line.startswith("pass:")], ["pass: login", "pass: resume"])
        self.assertEqual(self.sleep.seconds, [5])
        self.assertEqual(self.log[0], ("run", ["show"]))
        self.assertEqual(self.log[2], ("sleep", 5))
        self.assertEqual(self.log[3], ("run", ["show"]))

    def test_adapter_on_event_runs_a_settled_pass(self):
        events = FakeEvents([Event("adapter on", "adapter on"), Event("closed", "bluez monitor ended (exit 1)")])
        runner = FakeRunner(connected=(MAC,))
        self.assertEqual(helper.run_service(self.headset(runner), events, self.out), 1)
        self.assertIn("pass: adapter on", self.lines)
        self.assertEqual(self.sleep.seconds, [5])

    def test_monitor_ending_exits_nonzero_after_the_login_pass(self):
        events = FakeEvents([Event("closed", "bluez monitor ended (exit 3)")])
        runner = FakeRunner(connected=(MAC,))
        self.assertEqual(helper.run_service(self.headset(runner), events, self.out), 1)
        self.assertEqual(self.lines[-1], "bluez monitor ended (exit 3); exiting so systemd can restart the service")

    def test_monitor_ending_during_a_pass_is_not_lost(self):
        events = FakeEvents([Event("resume", "resume")])
        shows = []

        def closes_during_resume(args):
            if args[0] == "show":
                shows.append(args)
                if len(shows) == 2:
                    events.put_during_pass(Event("closed", "login1 monitor ended (exit 1)"))

        runner = FakeRunner(connected=(MAC,), on_call=closes_during_resume)
        self.assertEqual(helper.run_service(self.headset(runner), events, self.out), 1)
        self.assertEqual(self.lines[-1], "login1 monitor ended (exit 1); exiting so systemd can restart the service")


class MonitorTests(unittest.TestCase):
    def test_gdbus_monitor_turns_lines_into_events_then_reports_its_exit(self):
        script = ("import sys\n"
                  "sys.stdout.write('/org/bluez/hci0: unrelated.Signal ()\\n')\n"
                  "sys.stdout.write(" + repr(BLUEZ_POWERED) + ")\n"
                  "sys.stdout.flush()\n"
                  "sys.exit(3)\n")
        events = queue.Queue()
        monitor = helper.GdbusMonitor("bluez", [sys.executable, "-c", script], events)
        monitor.start()
        self.assertEqual(events.get(timeout=10), Event("adapter on", "adapter on"))
        self.assertEqual(events.get(timeout=10), Event("closed", "bluez monitor ended (exit 3)"))
        monitor.stop()

    def test_start_monitors_without_gdbus_raises(self):
        with mock.patch("shutil.which", return_value=None):
            with self.assertRaises(helper.MonitorError):
                helper.start_monitors(queue.Queue())


class MainTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.config = os.path.join(self.tmp.name, "headset.conf")
        with open(self.config, "w", encoding="utf-8") as handle:
            handle.write(f"DEVICE={MAC}\n")
        self.lines = []
        self.log = []

    def deps(self, runner, start_monitors=None):
        def no_monitors(events):
            raise AssertionError("monitors must not start in this mode")
        sleep = FakeSleep(self.log)
        return helper.Deps(helper.Bluetooth(runner), sleep, self.lines.append, start_monitors or no_monitors)

    def test_once_runs_one_pass_and_starts_no_monitors(self):
        runner = FakeRunner(attempts=[True])
        code = helper.main(["--config", self.config, "--once"], self.deps(runner))
        self.assertEqual(code, 0)
        self.assertEqual(len(runner.connects()), 1)

    def test_dry_run_never_connects(self):
        runner = FakeRunner(attempts=[True])
        code = helper.main(["--config", self.config, "--dry-run"], self.deps(runner))
        self.assertEqual(code, 0)
        self.assertEqual(runner.connects(), [])
        self.assertIn("pass: dry run", self.lines)

    def test_status_prints_adapter_and_device_flags_and_never_connects(self):
        runner = FakeRunner(connected=(MAC,), attempts=[True])
        code = helper.main(["--config", self.config, "--status"], self.deps(runner))
        self.assertEqual(code, 0)
        self.assertEqual(runner.connects(), [])
        self.assertIn("adapter: on", self.lines)
        self.assertIn(f"  {MAC} Test Headset: Connected yes, Trusted yes", self.lines)

    def test_status_reports_an_unknown_device(self):
        runner = FakeRunner(known=())
        helper.main(["--config", self.config, "--status"], self.deps(runner))
        self.assertIn(f"  {MAC}: not known to BlueZ", self.lines)

    def test_missing_config_exits_two(self):
        runner = FakeRunner()
        code = helper.main(["--config", os.path.join(self.tmp.name, "absent.conf"), "--once"], self.deps(runner))
        self.assertEqual(code, 2)
        self.assertEqual(runner.calls, [])
        self.assertTrue(self.lines[0].startswith("error: config file not found"))

    def test_monitor_start_failure_exits_two_before_any_pass(self):
        runner = FakeRunner()

        def cannot_start(events):
            raise helper.MonitorError("gdbus not found; it comes with glib2")

        code = helper.main(["--config", self.config], self.deps(runner, start_monitors=cannot_start))
        self.assertEqual(code, 2)
        self.assertEqual(runner.calls, [])
        self.assertEqual(self.lines, ["error: gdbus not found; it comes with glib2"])

    def test_service_stops_its_monitors_on_exit(self):
        monitors = []

        def start(events):
            events.put(Event("closed", "login1 monitor ended (exit 1)"))
            monitors.append(FakeMonitor())
            return list(monitors)

        runner = FakeRunner(connected=(MAC,))
        code = helper.main(["--config", self.config], self.deps(runner, start_monitors=start))
        self.assertEqual(code, 1)
        self.assertTrue(monitors[0].stopped)

    def test_bad_option_exits_two(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as ctx:
                helper.main(["--no-such-option"], self.deps(FakeRunner()))
        self.assertEqual(ctx.exception.code, 2)


class InstallerTests(unittest.TestCase):
    """Runs install.sh with an empty temporary home and fake systemctl, bluetoothctl and gdbus first on PATH, so no real systemd or Bluetooth is reached."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = os.path.join(tmp.name, "home")
        self.fake_bin = os.path.join(tmp.name, "bin")
        self.log = os.path.join(tmp.name, "calls.log")
        os.makedirs(self.home)
        os.makedirs(self.fake_bin)
        for tool in FAKE_TOOLS:
            path = os.path.join(self.fake_bin, tool)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(FAKE_TOOL_SCRIPT)
            os.chmod(path, 0o755)

    def run_installer(self, *args):
        env = dict(os.environ)
        env["HOME"] = self.home
        env["PATH"] = self.fake_bin + os.pathsep + env.get("PATH", "")
        env["Z13_FAKE_LOG"] = self.log
        return subprocess.run(["bash", INSTALLER, *args], env=env, capture_output=True, text=True, timeout=60)

    def calls(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log, encoding="utf-8") as handle:
            return handle.read().splitlines()

    def test_install_writes_the_device_file_into_an_empty_home(self):
        result = self.run_installer("--device", MAC)
        self.assertEqual(result.returncode, 0, result.stderr)
        config = os.path.join(self.home, ".config", "z13-headset-autoconnect.conf")
        with open(config, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), f"# Bluetooth headset(s) to connect; written by install.sh\nDEVICE={MAC}\n")
        self.assertIn("systemctl --user restart z13-headset-autoconnect.service", self.calls())

    def test_dry_run_writes_nothing_into_an_empty_home(self):
        result = self.run_installer("--device", MAC, "--dry-run")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(os.listdir(self.home), [])
        self.assertEqual(self.calls(), [])


if __name__ == "__main__":
    unittest.main()
