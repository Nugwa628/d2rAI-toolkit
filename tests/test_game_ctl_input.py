"""game_ctl hold (click with a long press) and the clipboard-preserving Combat Log copy, with the low level mocked."""
from __future__ import annotations

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "testing"))

import game_ctl  # noqa: E402


class FakeHarness:
    def __init__(self):
        self.calls = []

    def activate(self): self.calls.append("activate")
    def move(self, x, y): self.calls.append(("move", x, y))
    def set_mods(self, mods): self.calls.append(("mods", tuple(mods)))
    def buttons(self, bit): self.calls.append(("buttons", bit))


def fake_game(hn):
    g = game_ctl.Game.__new__(game_ctl.Game)
    g.cfg = game_ctl.tc.Config({})
    g.need_window = lambda wait=20.0: 1
    g.need_harness = lambda: hn
    return g


class Hold(unittest.TestCase):
    def run_click(self, **kw):
        hn, sleeps, posts = FakeHarness(), [], []
        with mock.patch.object(game_ctl, "client_size", return_value=(1000, 500)), \
                mock.patch.object(game_ctl, "post", lambda h, m, w, l: posts.append(m)), \
                mock.patch.object(game_ctl.time, "sleep", sleeps.append):
            fake_game(hn).click(0.5, 0.5, **kw)
        return hn.calls, sleeps, posts

    def test_hold_keeps_button_down_for_the_time_given(self):
        calls, sleeps, posts = self.run_click(button="right", mods=["shift"], hold=1.5)
        self.assertIn(1.5, sleeps)
        self.assertEqual(calls[calls.index(("mods", ("shift",))) + 1], ("buttons", game_ctl.BUTTON_BITS["right"]))
        self.assertEqual(calls[-2:], [("buttons", 0), ("mods", ())])
        self.assertEqual(posts[-2:], [game_ctl.WM_RBUTTONDOWN, game_ctl.WM_RBUTTONUP])

    def test_error_mid_hold_still_releases(self):
        hn, posts = FakeHarness(), []

        def boom(sec):
            if sec == 1.5:
                raise KeyboardInterrupt
        with mock.patch.object(game_ctl, "client_size", return_value=(1000, 500)),                 mock.patch.object(game_ctl, "post", lambda h, m, w, l: posts.append(m)),                 mock.patch.object(game_ctl.time, "sleep", boom):
            with self.assertRaises(KeyboardInterrupt):
                fake_game(hn).click(0.5, 0.5, mods=["shift"], hold=1.5)
        self.assertEqual(hn.calls[-2:], [("buttons", 0), ("mods", ())])
        self.assertEqual(posts[-1], game_ctl.WM_LBUTTONUP)

    def test_plain_click_still_taps(self):
        self.assertEqual(self.run_click()[1], [0.016, 0.05, 0.03, 0.10])

    def test_click_timing_can_be_overridden(self):
        hn, sleeps = FakeHarness(), []
        game = fake_game(hn)
        game.cfg = game_ctl.tc.Config({"input": {"hover": 0.40, "button_hold": 0.08}})
        with mock.patch.object(game_ctl, "client_size", return_value=(100, 100)), \
                mock.patch.object(game_ctl, "post"), mock.patch.object(game_ctl.time, "sleep", sleeps.append):
            game.click(0.5, 0.5)
        self.assertEqual(sleeps, [0.016, 0.40, 0.08, 0.10])


class Batch(unittest.TestCase):
    def test_file_and_stdin_dispatch_the_same_actions(self):
        for stdin in (False, True):
            with self.subTest(stdin=stdin), tempfile.TemporaryDirectory() as directory:
                script = '# open inventory\nkey i\n\nclick .5 .3 right shift\nshot "item grid"\n'
                path = Path(directory, "actions.txt")
                path.write_text(script, encoding="utf-8-sig")
                game = mock.Mock()
                output = io.StringIO()
                with mock.patch.object(game_ctl.tc, "load"), mock.patch.object(game_ctl, "Game", return_value=game), \
                        mock.patch.object(game_ctl, "run_screens_dir", return_value=directory), \
                        mock.patch.object(sys, "stdin", io.StringIO(script)), contextlib.redirect_stdout(output):
                    self.assertEqual(game_ctl.main(["--slot", "2", "--owner", "lane", "run",
                                                    "-" if stdin else str(path)]), 0)
                game.key.assert_called_once_with("i")
                game.click.assert_called_once_with(0.5, 0.3, "right", mods=["shift"])
                game.shot.assert_called_once_with(str(Path(directory, "item grid")))
                self.assertEqual(game.require_lock.call_count, 4)  # entry plus one check per action
                self.assertRegex(output.getvalue(), r"line 5 \(\d+\.\d{3} s\)")

    def test_batch_stops_on_unhandled_console(self):
        game = mock.Mock()
        game._console_capture.return_value = ("rejected", False)
        with contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(game_ctl.GameCtlError, "batch line 2"):
                game_ctl.run_lines(game, ["key i", "console invalid", "key esc"])
        game.key.assert_called_once_with("i")


class ConditionWaits(unittest.TestCase):
    def test_stability_needs_a_nonblank_frame_and_a_stable_interval(self):
        blank = game_ctl.Image(1, 1, b"\0\0\0")
        first = game_ctl.Image(1, 1, b"\x01\x01\x01")
        drawn = game_ctl.Image(1, 1, b"\x02\x02\x02")
        game = fake_game(FakeHarness())
        now = [0.0]
        with mock.patch.object(game_ctl, "grab_window", side_effect=[blank, first, drawn, drawn, drawn, drawn, drawn]), \
                mock.patch.object(game_ctl.time, "monotonic", lambda: now[0]), \
                mock.patch.object(game_ctl, "wait_for", wraps=lambda fn, timeout, interval, desc: real_wait(
                    fn, timeout, interval, desc, clock=lambda: now[0],
                    sleep=lambda seconds: now.__setitem__(0, now[0] + seconds))):
            self.assertIs(game.wait_stable(), drawn)
        self.assertGreaterEqual(now[0], 0.25)


real_wait = game_ctl.wait_for


class Clipboard(unittest.TestCase):
    def test_copy_log_restores_the_old_text(self):
        board = ["owner text"]
        g = fake_game(FakeHarness())
        g.click = lambda fx, fy: board.__setitem__(0, "dmg=5 hp=10")
        seen = []
        with mock.patch.object(game_ctl, "clipboard_get", lambda: board[0]), \
                mock.patch.object(game_ctl, "clipboard_set", lambda t: (seen.append(t), board.__setitem__(0, t))), \
                mock.patch.object(game_ctl.time, "sleep", lambda s: None):
            self.assertEqual(g.copy_log(0.1, 0.2), "dmg=5 hp=10")
        self.assertEqual(board[0], "owner text")

    def test_set_frees_the_buffer_when_the_system_refuses_it(self):
        import ctypes
        u, k = mock.MagicMock(), mock.MagicMock()
        u.OpenClipboard.return_value = 1
        u.SetClipboardData.return_value = 0
        k.GlobalAlloc.return_value = 0x1000
        buf = ctypes.create_string_buffer(64)  # kept alive: memmove writes into it
        k.GlobalLock.return_value = ctypes.addressof(buf)
        with mock.patch.object(game_ctl, "need_windows", lambda what: None),                 mock.patch.object(ctypes, "windll", mock.Mock(user32=u, kernel32=k), create=True):
            with self.assertRaises(game_ctl.GameCtlError):
                game_ctl.clipboard_set("x")
        k.GlobalFree.assert_called_once()
        u.CloseClipboard.assert_called_once()

    def test_restored_on_error(self):
        board = ["keep"]
        with self.assertRaises(RuntimeError), game_ctl.clipboard_restored(lambda: board[0], lambda t: board.__setitem__(0, t)):
            board[0] = "changed"
            raise RuntimeError
        self.assertEqual(board[0], "keep")


if __name__ == "__main__":
    unittest.main()
