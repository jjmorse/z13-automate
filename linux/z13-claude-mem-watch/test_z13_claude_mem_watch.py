"""Hermetic unit tests for z13-claude-mem-watch.py: temporary cgroup and state dirs, a fake notifier and a fake clock only."""

import contextlib
import datetime
import importlib.machinery
import importlib.util
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "z13-claude-mem-watch.py")


def load_module(name):
    loader = importlib.machinery.SourceFileLoader(name, PATH)
    spec = importlib.util.spec_from_loader(name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


helper = load_module("z13_claude_mem_watch")
GIB = helper.GIB
UID = 1000
CLAUDE = "app-com.anthropic.Claude-111.scope"
CLAUDE_2 = "app-com.anthropic.Claude-222.scope"
CLOCK_TIME = datetime.datetime(2026, 12, 2, 10, 0, 0, tzinfo=datetime.timezone.utc)


def gib(value):
    return int(value * GIB)


def write(path, text):
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


class Recorder:
    """Fake notifier and output sink that record what the script would have sent or printed."""

    def __init__(self, ok=True):
        self.ok = ok
        self.sent = []
        self.lines = []

    def notify(self, title, body):
        self.sent.append((title, body))
        return self.ok


class TempDirTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = self._tmp.name
        self.root = os.path.join(self.dir, "cgroup")
        self.state_dir = os.path.join(self.dir, "state")
        self.state_file = os.path.join(self.state_dir, "state.json")

    def tearDown(self):
        self._tmp.cleanup()

    def scope_dir(self, name, uid=UID):
        return os.path.join(self.root, "user.slice", f"user-{uid}.slice", f"user@{uid}.service",
                            "app.slice", name)

    def add_scope(self, name, ram=None, swap=None, uid=UID):
        path = self.scope_dir(name, uid)
        os.makedirs(path, exist_ok=True)
        if ram is not None:
            write(os.path.join(path, "memory.current"), f"{ram}\n")
        if swap is not None:
            write(os.path.join(path, "memory.swap.current"), f"{swap}\n")
        return path

    def remove_scope(self, name):
        shutil.rmtree(self.scope_dir(name))

    def read_state(self):
        with open(self.state_file, encoding="utf-8") as handle:
            return json.load(handle)

    def run_main(self, argv=(), recorder=None, uid=UID, clock=None):
        recorder = recorder or Recorder()
        deps = helper.Deps(self.root, uid, self.state_dir, clock or (lambda: CLOCK_TIME),
                           recorder.notify, recorder.lines.append)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = helper.main(list(argv), deps)
        self.stderr = err.getvalue()
        self.stdout = out.getvalue()
        return code, recorder


class ReadingTest(TempDirTest):
    def test_missing_swap_file_counts_as_zero(self):
        self.add_scope(CLAUDE, ram=gib(16))
        code, rec = self.run_main()
        self.assertEqual(code, 0)
        self.assertEqual(rec.sent[0][0], "Claude Desktop is using 16.0 GiB")

    def test_unreadable_swap_file_counts_as_zero(self):
        self.add_scope(CLAUDE, ram=gib(16), swap="junk")
        _, rec = self.run_main()
        self.assertEqual(rec.sent[0][0], "Claude Desktop is using 16.0 GiB")

    def test_ram_and_swap_are_added_for_one_scope(self):
        self.add_scope(CLAUDE, ram=gib(10), swap=gib(2))
        _, rec = self.run_main()
        self.assertEqual(rec.sent, [])
        _, rec = self.run_main(["--threshold-gib", "12"])
        self.assertEqual(rec.sent[0][0], "Claude Desktop is using 12.0 GiB")

    def test_each_scope_is_checked_on_its_own(self):
        self.add_scope(CLAUDE, ram=gib(10), swap=0)
        self.add_scope(CLAUDE_2, ram=gib(10), swap=0)
        code, rec = self.run_main()
        self.assertEqual(code, 0)
        self.assertEqual(rec.sent, [])

    def test_non_claude_and_other_user_scopes_are_ignored(self):
        self.add_scope("app-firefox-1234.scope", ram=gib(30), swap=0)
        self.add_scope(CLAUDE, ram=gib(30), swap=0, uid=1001)
        _, rec = self.run_main()
        self.assertEqual(rec.sent, [])

    def test_unreadable_memory_current_is_skipped(self):
        self.add_scope(CLAUDE, ram="junk")
        _, rec = self.run_main()
        self.assertEqual(rec.sent, [])
        _, status = self.run_main(["--status"])
        self.assertEqual(status.lines, [f"{CLAUDE}  unreadable"])

    def test_missing_slice_is_treated_as_no_scope(self):
        code, rec = self.run_main()
        self.assertEqual(code, 0)
        self.assertEqual(rec.sent, [])


class ThresholdTest(TempDirTest):
    def test_below_threshold_sends_nothing(self):
        self.add_scope(CLAUDE, ram=gib(14.9), swap=0)
        code, rec = self.run_main()
        self.assertEqual(code, 0)
        self.assertEqual(rec.sent, [])
        self.assertEqual(rec.lines, [])

    def test_at_threshold_sends_one_with_plan_text(self):
        self.add_scope(CLAUDE, ram=gib(15), swap=0)
        _, rec = self.run_main()
        self.assertEqual(rec.sent, [("Claude Desktop is using 15.0 GiB",
                                     "RAM + swap. Restart Claude Desktop soon to avoid an out-of-memory kill.")])

    def test_same_step_again_sends_nothing(self):
        self.add_scope(CLAUDE, ram=gib(16), swap=0)
        _, rec = self.run_main()
        self.run_main(recorder=rec)
        self.assertEqual(len(rec.sent), 1)

    def test_next_five_gib_step_sends_one_more(self):
        path = self.add_scope(CLAUDE, ram=gib(15.5), swap=0)
        _, rec = self.run_main()
        write(os.path.join(path, "memory.current"), f"{gib(20.5)}\n")
        self.run_main(recorder=rec)
        self.assertEqual([title for title, _ in rec.sent],
                         ["Claude Desktop is using 15.5 GiB", "Claude Desktop is using 20.5 GiB"])

    def test_step_boundary_is_inclusive(self):
        path = self.add_scope(CLAUDE, ram=gib(19.99), swap=0)
        _, rec = self.run_main()
        self.assertEqual(len(rec.sent), 1)
        write(os.path.join(path, "memory.current"), f"{gib(20)}\n")
        self.run_main(recorder=rec)
        self.assertEqual(len(rec.sent), 2)

    def test_jump_over_several_steps_sends_once(self):
        self.add_scope(CLAUDE, ram=gib(27), swap=0)
        _, rec = self.run_main()
        self.assertEqual(len(rec.sent), 1)
        self.assertEqual(self.read_state(), {CLAUDE: 25.0})

    def test_new_scope_name_warns_again(self):
        self.add_scope(CLAUDE, ram=gib(16), swap=0)
        _, rec = self.run_main()
        self.add_scope(CLAUDE_2, ram=gib(16), swap=0)
        self.run_main(recorder=rec)
        self.assertEqual(len(rec.sent), 2)

    def test_gone_scope_is_dropped_from_state(self):
        self.add_scope(CLAUDE, ram=gib(16), swap=0)
        _, rec = self.run_main()
        self.assertEqual(self.read_state(), {CLAUDE: 15.0})
        self.remove_scope(CLAUDE)
        self.run_main(recorder=rec)
        self.assertEqual(self.read_state(), {})
        self.add_scope(CLAUDE, ram=gib(16), swap=0)
        self.run_main(recorder=rec)
        self.assertEqual(len(rec.sent), 2)

    def test_state_is_keyed_by_scope_name(self):
        self.add_scope(CLAUDE, ram=gib(16), swap=0)
        self.run_main()
        self.assertEqual(self.read_state(), {CLAUDE: 15.0})

    def test_threshold_option_changes_the_outcome(self):
        self.add_scope(CLAUDE, ram=gib(16), swap=0)
        _, rec = self.run_main(["--threshold-gib", "20"])
        self.assertEqual(rec.sent, [])
        _, rec = self.run_main(["--threshold-gib", "10"])
        self.assertEqual(rec.sent[0][0], "Claude Desktop is using 16.0 GiB")

    def test_fractional_threshold_uses_its_own_steps(self):
        self.add_scope(CLAUDE, ram=gib(17.5), swap=0)
        _, rec = self.run_main(["--threshold-gib", "12.5"])
        self.assertEqual(rec.sent[0][0], "Claude Desktop is using 17.5 GiB")
        self.assertEqual(self.read_state(), {CLAUDE: 17.5})


class StepMathTest(unittest.TestCase):
    def test_step_levels(self):
        cases = [(14.9, 15, None), (15, 15, 15), (19.99, 15, 15), (20, 15, 20),
                 (25.5, 15, 25), (17.49, 12.5, 12.5), (17.5, 12.5, 17.5)]
        for gib_value, threshold, expected in cases:
            with self.subTest(gib=gib_value, threshold=threshold):
                self.assertEqual(helper.step_level(gib_value, threshold), expected)


class StateFileTest(TempDirTest):
    def test_corrupt_state_still_warns_and_is_rewritten(self):
        os.makedirs(self.state_dir)
        write(self.state_file, "{not json")
        self.add_scope(CLAUDE, ram=gib(16), swap=0)
        _, rec = self.run_main()
        self.assertEqual(len(rec.sent), 1)
        self.assertEqual(self.read_state(), {CLAUDE: 15.0})

    def test_non_object_state_counts_as_empty(self):
        os.makedirs(self.state_dir)
        write(self.state_file, "[1, 2]")
        self.add_scope(CLAUDE, ram=gib(16), swap=0)
        _, rec = self.run_main()
        self.assertEqual(len(rec.sent), 1)
        self.assertEqual(self.read_state(), {CLAUDE: 15.0})

    def test_non_numeric_entries_are_ignored(self):
        os.makedirs(self.state_dir)
        write(self.state_file, json.dumps({CLAUDE: "junk", CLAUDE_2: True}))
        self.add_scope(CLAUDE, ram=gib(16), swap=0)
        _, rec = self.run_main()
        self.assertEqual(len(rec.sent), 1)

    def test_unwritable_state_dir_still_warns_and_exits_0(self):
        blocker = os.path.join(self.dir, "blocker")
        write(blocker, "not a directory")
        self.state_dir = os.path.join(blocker, "state")
        self.add_scope(CLAUDE, ram=gib(16), swap=0)
        code, rec = self.run_main()
        self.assertEqual(code, 0)
        self.assertEqual(len(rec.sent), 1)
        self.assertIn("could not write", self.stderr)

    def test_failed_notification_is_retried_on_the_next_run(self):
        self.add_scope(CLAUDE, ram=gib(16), swap=0)
        _, rec = self.run_main(recorder=Recorder(ok=False))
        self.assertEqual(self.read_state(), {})
        _, rec = self.run_main(recorder=Recorder(ok=True))
        self.assertEqual(len(rec.sent), 1)

    def test_default_state_dir_follows_xdg_state_home(self):
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": os.path.join(self.dir, "xdg")}, clear=True):
            self.assertEqual(helper.default_state_dir(),
                             os.path.join(self.dir, "xdg", "z13-claude-mem-watch"))

    def test_relative_or_unset_xdg_falls_back_to_local_state(self):
        for env in ({"XDG_STATE_HOME": "relative/path", "HOME": self.dir}, {"HOME": self.dir}):
            with self.subTest(env=env), mock.patch.dict(os.environ, env, clear=True):
                self.assertEqual(helper.default_state_dir(),
                                 os.path.join(self.dir, ".local", "state", "z13-claude-mem-watch"))


class OutputTest(TempDirTest):
    def test_one_log_line_for_two_warnings_in_one_run(self):
        self.add_scope(CLAUDE, ram=gib(16), swap=0)
        self.add_scope(CLAUDE_2, ram=gib(16), swap=0)
        _, rec = self.run_main()
        self.assertEqual(len(rec.sent), 2)
        self.assertEqual(len(rec.lines), 1)
        self.assertIn(CLAUDE, rec.lines[0])
        self.assertIn(CLAUDE_2, rec.lines[0])

    def test_no_log_line_without_a_warning(self):
        self.add_scope(CLAUDE, ram=gib(1), swap=0)
        _, rec = self.run_main()
        self.assertEqual(rec.lines, [])

    def test_log_line_uses_the_clock(self):
        self.add_scope(CLAUDE, ram=gib(16), swap=0)
        _, rec = self.run_main()
        self.assertTrue(rec.lines[0].startswith("2026-12-02T10:00:00+00:00 warned: "))


class DryRunTest(TempDirTest):
    def test_dry_run_prints_and_sends_nothing(self):
        self.add_scope(CLAUDE, ram=gib(16), swap=0)
        code, rec = self.run_main(["--dry-run"])
        self.assertEqual(code, 0)
        self.assertEqual(rec.sent, [])
        self.assertFalse(os.path.exists(self.state_file))
        self.assertEqual(len(rec.lines), 1)
        self.assertIn("dry run: would send 'Claude Desktop is using 16.0 GiB'", rec.lines[0])

    def test_dry_run_with_nothing_to_send(self):
        self.add_scope(CLAUDE, ram=gib(1), swap=0)
        _, rec = self.run_main(["--dry-run"])
        self.assertEqual(rec.lines, ["dry run: nothing to send"])

    def test_real_run_after_dry_run_still_warns(self):
        self.add_scope(CLAUDE, ram=gib(16), swap=0)
        self.run_main(["--dry-run"])
        _, rec = self.run_main()
        self.assertEqual(len(rec.sent), 1)


class StatusTest(TempDirTest):
    def test_status_lists_each_scope_and_a_total(self):
        self.add_scope(CLAUDE, ram=gib(2), swap=gib(1))
        self.add_scope(CLAUDE_2, ram=gib(3))
        self.add_scope("app-firefox-1234.scope", ram=gib(30), swap=0)
        code, rec = self.run_main(["--status"])
        self.assertEqual(code, 0)
        self.assertEqual(rec.lines, [
            f"{CLAUDE}  RAM 2.0 GiB  swap 1.0 GiB  total 3.0 GiB",
            f"{CLAUDE_2}  RAM 3.0 GiB  swap 0.0 GiB  total 3.0 GiB",
            "all scopes  RAM 5.0 GiB  swap 1.0 GiB  total 6.0 GiB",
        ])
        self.assertEqual(rec.sent, [])
        self.assertFalse(os.path.exists(self.state_file))

    def test_status_with_no_scope(self):
        code, rec = self.run_main(["--status"])
        self.assertEqual(code, 0)
        self.assertEqual(rec.lines, ["No Claude Desktop scope found."])


class ArgumentTest(TempDirTest):
    def test_invalid_arguments_exit_2_and_send_nothing(self):
        self.add_scope(CLAUDE, ram=gib(16), swap=0)
        for argv in (["--threshold-gib", "abc"], ["--threshold-gib", "0"], ["--threshold-gib", "-3"],
                     ["--threshold-gib", "nan"], ["--threshold-gib", "inf"], ["--bogus"]):
            with self.subTest(argv=argv):
                code, rec = self.run_main(argv)
                self.assertEqual(code, 2)
                self.assertEqual(rec.sent, [])

    def test_help_exits_0(self):
        code, _ = self.run_main(["--help"])
        self.assertEqual(code, 0)

    def test_parser_defaults(self):
        args = helper.build_parser().parse_args([])
        self.assertEqual(args.threshold_gib, 15.0)
        self.assertFalse(args.dry_run)
        self.assertFalse(args.status)


class NeverRaisesTest(TempDirTest):
    def test_unexpected_error_returns_0(self):
        self.add_scope(CLAUDE, ram=gib(16), swap=0)

        def broken_clock():
            raise RuntimeError("clock broke")

        code, rec = self.run_main(clock=broken_clock)
        self.assertEqual(code, 0)
        self.assertEqual(len(rec.sent), 1)
        self.assertIn("unexpected error", self.stderr)


class NotifySendTest(unittest.TestCase):
    def test_command_line_matches_the_plan(self):
        done = subprocess.CompletedProcess(args=[], returncode=0)
        with mock.patch.object(helper.subprocess, "run", return_value=done) as run:
            self.assertTrue(helper.notify_send("Claude Desktop is using 15.0 GiB", "RAM + swap."))
        command = run.call_args[0][0]
        self.assertEqual(command, ["notify-send", "-u", "critical", "-a", "Claude memory",
                                   "Claude Desktop is using 15.0 GiB", "RAM + swap."])

    def test_failures_return_false(self):
        failed = subprocess.CompletedProcess(args=[], returncode=1)
        with mock.patch.object(helper.subprocess, "run", return_value=failed):
            self.assertFalse(helper.notify_send("t", "b"))
        with mock.patch.object(helper.subprocess, "run", side_effect=FileNotFoundError("notify-send")):
            self.assertFalse(helper.notify_send("t", "b"))


if __name__ == "__main__":
    unittest.main()
