"""game_ctl start-up lines (loader 1.3.1 and 1.4.0) and the stop check that the process is really gone."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "testing"))

import game_checks  # noqa: E402
import game_ctl  # noqa: E402

L131 = "[DONE]       D2R startup complete."
L140 = "[DONE] Startup complete in 8.37 s. The game is running."


def game(pids):
    g = object.__new__(game_ctl.Game)
    g.slot, g.cfg, g.owner, g.log = 4, mock.Mock(), "lane", lambda m: None
    g._harness = g._harness_pid = None
    g.exit_codes = {}
    g.pids = lambda: list(pids)
    g.is_running = lambda: bool(pids)
    g.harness_switch = lambda on: None
    return g


class StartLines(unittest.TestCase):
    def test_131_line(self):
        self.assertTrue(game_ctl.startup_seen(L131, "D2R startup complete."))

    def test_140_line(self):
        self.assertTrue(game_ctl.startup_seen(L140, "D2R startup complete."))

    def test_neither(self):
        self.assertFalse(game_ctl.startup_seen("Phase 5: Mod", "D2R startup complete."))


class Stop(unittest.TestCase):
    def run_stop(self, pids):
        g = game(pids)
        with mock.patch.object(game_ctl, "on_windows", return_value=False), \
                mock.patch.object(game_ctl.subprocess, "run"), mock.patch.object(game_ctl.time, "sleep"), \
                mock.patch.object(game_ctl.game_slots, "release") as rel:
            g.stop(timeout=0)
        return rel

    def test_gone_releases_lock(self):
        self.assertTrue(self.run_stop([]).called)

    def test_survivor_fails_and_keeps_lock(self):
        with self.assertRaisesRegex(game_ctl.GameCtlError, "still running"):
            self.run_stop([123])


class WinHttpGuard(unittest.TestCase):
    def test_local_dll_blocks_start_before_taking_a_lock(self):
        with tempfile.TemporaryDirectory() as d:
            dll = Path(d, "winhttp.dll")
            dll.touch()
            g = game([])
            g.cfg.slot_dir.return_value = d
            with mock.patch.object(game_ctl, "need_windows"), \
                    mock.patch.object(game_ctl.game_slots, "ensure_lock") as lock, \
                    mock.patch.object(game_ctl.subprocess, "Popen") as launch:
                with self.assertRaises(game_ctl.GameCtlError) as error:
                    g.start()
            self.assertIn(str(dll), str(error.exception))
            lock.assert_not_called()
            launch.assert_not_called()


class Retry(unittest.TestCase):
    def start(self, effects):
        g = game([])
        g.cfg = mock.MagicMock()
        launch = mock.Mock(side_effect=effects)
        g.launch_and_wait = launch
        with mock.patch.object(game_ctl, "need_windows"),                 mock.patch.object(game_ctl.game_slots, "ensure_lock", return_value=(True, "locked", True)),                 mock.patch.object(game_ctl.slot_registry, "load"), mock.patch.object(game_ctl.slot_registry, "env_project"),                 mock.patch.object(game_ctl, "wait_for", return_value=1), mock.patch.object(game_ctl, "send_to_back"):
            g.settle_window = lambda: None
            try:
                g.start()
            finally:
                self.calls = launch.call_count

    def test_early_exit_is_retried_once(self):
        self.start([game_ctl.EarlyExit("ended"), None])
        self.assertEqual(self.calls, 2)

    def test_second_early_exit_is_an_error(self):
        with self.assertRaises(game_ctl.EarlyExit):
            self.start([game_ctl.EarlyExit("ended"), game_ctl.EarlyExit("ended")])
        self.assertEqual(self.calls, 2)


class ExitCodes(unittest.TestCase):
    def test_run_report_records_codes_and_stop_error(self):
        with tempfile.TemporaryDirectory() as d:
            r = game_checks.RunReport("r", 4, d, "now", exit_codes={7: 0xC0000409, 8: None}, stop_error="pid 8 still running")
            r.write()
            data = json.load(open(d + "/results.json", encoding="utf-8"))
        self.assertEqual(data["exit_codes"], {"7": "0xc0000409", "8": None})
        self.assertEqual(r.exit_code, 1)
        self.assertIn("0xc0000409", r.summary())

    def test_cli_stop_writes_exit_codes_json(self):
        with tempfile.TemporaryDirectory() as d:
            g = game([])
            g.exit_codes = {7: 0}
            g.cfg.run_dir.return_value = d
            g.stop = lambda: None
            g.require_lock = lambda: None
            game_ctl._run(g, mock.Mock(cmd="stop", args=[]))
            self.assertEqual(json.load(open(d + "/exit-codes.json", encoding="utf-8")), {"7": "0x0"})


if __name__ == "__main__":
    unittest.main()
