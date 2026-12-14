"""Tests for assetkit.signoff.backend: the backend interface, plug-in backends and the seat/budget hook (no game needed)."""
from __future__ import annotations

import sys
import types
import unittest
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "testing"))
sys.path.insert(0, str(ROOT / "tests"))

from assetkit.signoff import backend as B  # noqa: E402
from assetkit.signoff import config  # noqa: E402


def req(**kw):
    d = dict(tag="t1", slot=2, token="zm", id="zombie1", overlay=Path("ov"), ev=Path("ev"), holder="signoff-test")
    d.update(kw)
    return B.RunRequest(**d)


class FakeBackend(B.Backend):
    name = "fake"
    calls: list = []

    def run(self, r, log=print):
        FakeBackend.calls.append(r.tag)
        if r.tag == "boom":
            raise RuntimeError("the run failed")
        return 0


class FakeSeats:
    def __init__(self, settings):
        self.ok = settings.get("fake_ok", True)
        self.events = []
        FakeSeats.last = self

    def acquire(self, r, wait_s=0, log=print):
        self.events.append(("acquire", r.slot, wait_s))
        return self.ok

    def release(self, r):
        self.events.append(("release", r.slot))


def plugin_module():
    m = types.ModuleType("signoff_test_plugin")
    m.FakeBackend, m.FakeSeats = FakeBackend, FakeSeats
    return m


class BackendTests(unittest.TestCase):
    def setUp(self):
        sys.modules["signoff_test_plugin"] = plugin_module()
        self.addCleanup(sys.modules.pop, "signoff_test_plugin", None)
        FakeBackend.calls = []

    def settings(self, **kw):
        return config.merge(config.DEFAULTS, kw)

    def test_builtin_by_platform(self):
        self.assertIsInstance(B.get(self.settings(), platform="linux"), B.LinuxBackend)
        self.assertIsInstance(B.get(self.settings(), platform="win32"), B.WindowsBackend)
        self.assertIsInstance(B.get(self.settings(backend="windows"), platform="linux"), B.WindowsBackend)

    def test_plugin_backend(self):
        b = B.get(self.settings(backend="signoff_test_plugin:FakeBackend"))
        self.assertEqual(b.name, "fake")
        self.assertEqual(B.run(self.settings(backend="signoff_test_plugin:FakeBackend"), req(), log=lambda m: None), 0)
        self.assertEqual(FakeBackend.calls, ["t1"])

    def test_bad_spec(self):
        with self.assertRaises(SystemExit):
            B.get(self.settings(backend="nocolon:"))

    def test_seat_refused_no_run(self):
        s = self.settings(backend="signoff_test_plugin:FakeBackend", seats="signoff_test_plugin:FakeSeats", fake_ok=False,
                          seat_wait=7)
        self.assertEqual(B.run(s, req(), log=lambda m: None), 5)
        self.assertEqual(FakeBackend.calls, [])
        self.assertEqual(FakeSeats.last.events, [("acquire", 2, 7.0)])

    def test_seat_released_after_failed_run(self):
        s = self.settings(backend="signoff_test_plugin:FakeBackend", seats="signoff_test_plugin:FakeSeats")
        with self.assertRaises(RuntimeError):
            B.run(s, req(tag="boom"), log=lambda m: None)
        self.assertEqual(FakeSeats.last.events, [("acquire", 2, 0.0), ("release", 2)])

    def test_default_is_no_seats(self):
        self.assertIsInstance(B.seat_hook(self.settings()), B.NoSeats)
        self.assertEqual(config.DEFAULTS["seats"], "none")

    def test_windows_command(self):
        s = self.settings(windows={"heavy_lock": "lock.py", "worktree_root": "."}, lock_holder="h")
        cmd = B.WindowsBackend(s).command(req(env={"ASSETKIT_SIGNOFF_AREA": "1"}))
        self.assertEqual(cmd[:6], ["py", "-3", "lock.py", "game", "h", "--"])
        self.assertIn("--overlay", cmd)
        self.assertEqual(cmd[-1], "ASSETKIT_SIGNOFF_AREA=1")


class TestingSeatsTests(unittest.TestCase):
    """The "testing" hook takes one machine-wide seat from testing/game_slots.py for the run and gives it back."""

    def setUp(self):
        self.held = set()
        self.want = False
        self.cfg = {"seats": {"wait": 0}}
        self.gs = types.SimpleNamespace(take_seat=self.take_seat, release_seat=self.release_seat,
                                        budget=lambda cfg: 1, publish_want=self.publish_want,
                                        withdraw_want=self.withdraw_want)
        self.h = B.TestingSeats({})
        self.h._cfg = self.cfg
        patcher = mock.patch.dict(sys.modules, {"game_slots": self.gs})
        patcher.start()
        self.addCleanup(patcher.stop)

    def take_seat(self, cfg, slot, holder, pid):
        if self.held:
            return None, "busy"
        self.held.add((slot, holder))
        return 1, "taken"

    def release_seat(self, cfg, slot, holder):
        self.held.remove((slot, holder))

    def publish_want(self, cfg, count):
        self.want = True
        return True

    def withdraw_want(self, cfg):
        self.want = False

    def test_missing_api_refuses(self):
        with mock.patch.dict(sys.modules, {"game_slots": types.SimpleNamespace()}):
            with self.assertRaisesRegex(SystemExit, "no shared seat API"):
                self.h.acquire(req())

    def test_seat_for_the_run(self):
        h = self.h
        self.assertTrue(h.acquire(req(slot=2), 0, log=lambda m: None))
        self.assertEqual(self.held, {(2, req().holder)})
        # the budget is 1: a second run on another slot gets no seat, and its want is withdrawn again
        self.assertFalse(h.acquire(req(slot=3, holder="other"), 0, log=lambda m: None))
        self.assertFalse(self.want)
        h.release(req(slot=2))
        self.assertEqual(self.held, set())

    def test_waits_for_a_seat(self):
        h = self.h
        self.assertTrue(h.acquire(req(slot=2), 0, log=lambda m: None))
        waits = []

        def sleep(s):            # the first run ends while the second waits
            waits.append(s)
            h.release(req(slot=2))

        self.assertTrue(h.acquire(req(slot=3, holder="other"), 30, log=lambda m: None, poll_s=1, sleep=sleep))
        self.assertEqual(waits, [1])
        h.release(req(slot=3, holder="other"))


if __name__ == "__main__":
    unittest.main()
