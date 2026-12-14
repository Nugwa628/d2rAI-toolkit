#!/usr/bin/env python
"""Control a game slot without a real mouse or keyboard (and without taking focus).

  python testing/game_ctl.py --slot N status
  python testing/game_ctl.py --slot N start | stop
  python testing/game_ctl.py --slot N shot NAME            PNG of the game's drawing area, plus a cursor line
  python testing/game_ctl.py --slot N cursor               is an item held on the cursor? (inventory open)
  python testing/game_ctl.py --slot N key esc enter ctrl+s  keys, as window messages
  python testing/game_ctl.py --slot N click 0.5 0.5 [right] [shift|ctrl]  click at a fraction of the client area
  python testing/game_ctl.py --slot N hold --button left|right --x FX --y FY --ms 1500 [--shift]  hold a button (walks)
  python testing/game_ctl.py --slot N copylog --x FX --y FY   click the Combat Log "Copy to Clipboard" button, print the
                                                              text, put the previous clipboard text back
  python testing/game_ctl.py --slot N console "some command"  a console line, run through the plugin harness
  python testing/game_ctl.py --slot N pair NAME LEVEL,X,Y  warp, light up, save a side-by-side HD|legacy (g) PNG
  python testing/game_ctl.py --slot N moved click FX FY | key KEY..   did the character move? (exit 1 = no)
  python testing/game_ctl.py --slot N release              give the mouse and keyboard back to the person at the PC
  python testing/game_ctl.py --slot N harness on|off       write / remove the plugin's harness word file
  python testing/game_ctl.py --slot N run FILE|-          run an action list from a file or stdin

The slot comes from --slot or MODKIT_SLOT. There is no default: slot 1 is the user's own game and is refused.
MODKIT_RUN names the run (screenshots go to <runs.dir>/<run>/screenshots) and is the owner of the slot lock.

How it works: the game's process is found by PID (its image lives in the slot's folder), the window by that PID
(never by title alone), screenshots with PrintWindow (works behind other windows), keys and clicks with
PostMessage. The mouse position, button state and console commands go through the plugin's harness block in shared
memory ("The harness protocol" in docs/testing.md). Everything that needs Windows is behind functions, so this
module imports everywhere and says "needs Windows" instead of crashing.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import math
import os
import shlex
import shutil
import struct
import subprocess
import sys
import time
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import game_slots  # noqa: E402
import slot_registry  # noqa: E402
import testing_config as tc  # noqa: E402


class GameCtlError(Exception):
    """Something went wrong while controlling the game (message is meant to be shown as is)."""


class GameUnavailable(GameCtlError):
    """Not possible here: not Windows, or the game is not running, or the plugin harness is off."""


class EarlyExit(GameCtlError):
    """The game ended before its start-up line (start retries once)."""


class WaitTimeout(GameCtlError):
    pass


def on_windows() -> bool:
    return os.name == "nt"


def need_windows(what: str = "this") -> None:
    if not on_windows():
        raise GameUnavailable(f"{what} needs Windows (the game and its window run only there)")


# ---------------------------------------------------------------- start-up line and exit codes

LOADER_140_STARTUP = "Startup complete"  # loader 1.4.0 logs "Startup complete in N s. The game is running."; 1.3.1 "D2R startup complete."
MONITOR_REPORT = "d2r-monitor-crash-report"  # loader 1.4.0: one per session, removed on a clean exit


def startup_seen(text: str, line: str) -> bool:
    """True when the loader log text holds the configured start-up line (loader 1.3.1) or the 1.4.0 one. An empty line waits for nothing."""
    return not line or line in text or LOADER_140_STARTUP in text


def open_for_exit_code(pids) -> dict:
    """pid -> process handle (None where it cannot be opened), taken before the game is closed so the exit code can be read after."""
    if not on_windows():
        return {}
    import ctypes
    k = ctypes.windll.kernel32
    k.OpenProcess.restype = ctypes.c_void_p
    return {pid: k.OpenProcess(0x100000 | 0x1000, False, pid) for pid in pids}  # SYNCHRONIZE | QUERY_LIMITED_INFORMATION


def read_exit_code(h) -> int | None:
    import ctypes
    if not h:
        return None
    k = ctypes.windll.kernel32
    code = ctypes.c_ulong()
    ok = k.GetExitCodeProcess(ctypes.c_void_p(h), ctypes.byref(code)) and code.value != 259  # 259 = still active
    k.CloseHandle(ctypes.c_void_p(h))
    return code.value if ok else None


# ---------------------------------------------------------------- waiting


def wait_for(fn, timeout: float = 30.0, interval: float = 0.5, desc: str = "condition",
             sleep=time.sleep, clock=time.monotonic):
    """Call fn() until it returns something truthy; return that. Raises WaitTimeout after `timeout` seconds."""
    end = clock() + timeout
    while True:
        v = fn()
        if v:
            return v
        remaining = end - clock()
        if remaining <= 0:
            raise WaitTimeout(f"timed out after {timeout:g} s waiting for {desc}")
        sleep(min(interval, remaining))


def file_size(p: str) -> int:
    try:
        return os.path.getsize(p)
    except OSError:
        return 0


def file_id(p: str):
    """Identity of file p (inode and creation time), or None when missing: changes when the file is recreated."""
    try:
        st = os.stat(p)
        return (st.st_ino, st.st_ctime_ns)
    except OSError:
        return None


def read_from(p: str, offset: int = 0, ident=None) -> str:
    """Text of file p from byte `offset` (0 again when the file was truncated, or recreated when `ident` is
    the file_id taken with the offset, since)."""
    try:
        if file_size(p) < offset or (ident is not None and file_id(p) != ident):
            offset = 0
        with open(p, "rb") as f:
            f.seek(offset)
            return f.read().decode("utf-8", "replace")
    except OSError:
        return ""


def wait_log(path: str, needle: str, timeout: float = 90, offset: int = 0, sleep=time.sleep,
             clock=time.monotonic, ident=None) -> bool:
    """True when `needle` shows up in the file after byte `offset` (False on timeout, never raises)."""
    try:
        wait_for(lambda: needle in read_from(path, offset, ident), timeout, 1.0, f"{needle!r} in {path}", sleep, clock)
        return True
    except WaitTimeout:
        return False


# ---------------------------------------------------------------- images (pure Python)


# D2R HD draws the held item as a placement preview under the cursor: the item art on a dark green cell block when
# it fits where the cursor is (measured on a slot of the port, 1920x1080, 2026-11-21: cell fill about 17,48,15). On an occupied
# cell the fill is grey-brown, so only green is a safe test, and only over an EMPTY cell: a hovered item (cursor empty)
# gets the same green fill. The shot line therefore cannot settle it; `game_ctl cursor` probes an empty cell.
GRID = (0.66, 0.42, 0.92, 0.79)  # the inventory grid, fractions of the window
GRID_FULL = (0.6604, 0.424, 0.9156, 0.787)  # exactly the 10 x 8 cells
HIGHLIGHT_MIN = 0.004  # share of the grid that must be green (one cell is about 1.2%)


def empty_block(img: "Image", cols: int = 2, rows: int = 4) -> tuple[float, float] | None:
    """Centre (fractions of the window) of a free cols x rows block of inventory cells, found by their near-black
    fill and their grid lines, or None (inventory closed, or no room). The probe of `game_ctl cursor` needs room for any held item (a staff is 2 x 4), and the grid
    changes with every swap. Scans from the bottom-right."""
    l, t, r, b = img.box(*GRID_FULL)
    cw, ch = (r - l) / 10, (b - t) / 8
    free = []
    for row in range(8):
        line = []
        for col in range(10):
            x0, y0 = int(l + col * cw + cw * 0.2), int(t + row * ch + ch * 0.2)
            m, sd = img.stats((x0, y0, int(x0 + cw * 0.6), int(y0 + ch * 0.6)))
            edge = max(img.grey_values((int(l + col * cw), y0, int(l + col * cw) + 4, y0 + int(ch * 0.6))))
            line.append(m < 25 and sd < 12 and edge > 40)  # the cell's left grid line proves the inventory is open
        free.append(line)
    for row in range(8 - rows, -1, -1):
        for col in range(10 - cols, -1, -1):
            if all(free[row + j][col + i] for j in range(rows) for i in range(cols)):
                return (l + (col + cols / 2) * cw) / img.width, (t + (row + rows / 2) * ch) / img.height
    return None


def cursor_report(img: "Image") -> str:
    """One line for every shot. A shot cannot show an empty cursor: it never proves one."""
    g = img.green_fraction(img.box(*GRID))
    if g < HIGHLIGHT_MIN:
        return "cursor: unknown (a shot cannot tell; open the inventory with I and run `game_ctl cursor`)"
    return (f"cursor: unknown, possibly held (green cell in the inventory grid, {g:.1%}: a held item or a hovered one "
            "with its tooltip). Run `game_ctl cursor` to settle it")


def probe_cursor(img: "Image") -> bool | None:
    """True when a held item's placement preview shows on a free 2 x 4 block (the cursor must already be parked
    there), None when `img` has no such block with the grid lines, so nothing can be said."""
    return img.green_fraction(img.box(*GRID)) >= HIGHLIGHT_MIN


class Image:
    """An RGB picture: width, height and w*h*3 bytes. Enough to save a PNG and compare screens."""

    def __init__(self, width: int, height: int, rgb: bytes):
        if len(rgb) != width * height * 3:
            raise ValueError("pixel data does not match the size")
        self.width, self.height, self.rgb = width, height, bytes(rgb)

    @classmethod
    def from_bgra(cls, width: int, height: int, bgra: bytes, crop: tuple[int, int, int, int] | None = None):
        """From a top-down BGRA buffer. crop = (left, top, right, bottom)."""
        l, t, r, b = crop or (0, 0, width, height)
        rows = []
        for y in range(t, b):
            row = bgra[(y * width + l) * 4:(y * width + r) * 4]
            out = bytearray(len(row) // 4 * 3)
            out[0::3], out[1::3], out[2::3] = row[2::4], row[1::4], row[0::4]
            rows.append(bytes(out))
        return cls(r - l, b - t, b"".join(rows))

    def pixel(self, x: int, y: int) -> tuple[int, int, int]:
        i = (y * self.width + x) * 3
        return self.rgb[i], self.rgb[i + 1], self.rgb[i + 2]

    def box(self, fx0: float, fy0: float, fx1: float, fy1: float) -> tuple[int, int, int, int]:
        return (int(fx0 * self.width), int(fy0 * self.height), max(int(fx1 * self.width), int(fx0 * self.width) + 1),
                max(int(fy1 * self.height), int(fy0 * self.height) + 1))

    def grey_values(self, box: tuple[int, int, int, int] | None = None) -> list[int]:
        l, t, r, b = box or (0, 0, self.width, self.height)
        out = []
        for y in range(t, b):
            base = (y * self.width) * 3
            seg = self.rgb[base + l * 3:base + r * 3]
            out.extend((seg[i] * 299 + seg[i + 1] * 587 + seg[i + 2] * 114) // 1000 for i in range(0, len(seg), 3))
        return out

    def stats(self, box: tuple[int, int, int, int] | None = None) -> tuple[float, float]:
        """(mean, standard deviation) of the grey level, 0..255."""
        v = self.grey_values(box)
        if not v:
            return 0.0, 0.0
        m = sum(v) / len(v)
        return m, (sum((x - m) ** 2 for x in v) / len(v)) ** 0.5

    def signature(self, box: tuple[int, int, int, int] | None = None, cols: int = 12, rows: int = 16,
                  *, step: int = 1) -> bytes:
        """Grey cell averages (cols x rows) of a region: a small fingerprint of fixed screen art such as a menu
        panel. Compare two with signature_distance."""
        l, t, r, b = box or (0, 0, self.width, self.height)
        w, h = max(r - l, 1), max(b - t, 1)
        if step < 1:
            raise ValueError("signature step must be positive")
        grey = self.grey_values((l, t, l + w, t + h)) if step == 1 else None
        rgb, stride = self.rgb, self.width * 3
        out = bytearray()
        for cy in range(rows):
            for cx in range(cols):
                x0, x1 = cx * w // cols, max((cx + 1) * w // cols, cx * w // cols + 1)
                y0, y1 = cy * h // rows, max((cy + 1) * h // rows, cy * h // rows + 1)
                if grey is not None:
                    cell = [grey[y * w + x] for y in range(y0, y1) for x in range(x0, x1)]
                else:
                    # Vary the grid phase by cell so a seam cannot track the same gap across the whole frame.
                    dx = min((cx + cy) % step, x1 - x0 - 1)
                    dy = min((cx + 2 * cy) % step, y1 - y0 - 1)
                    cell = [(rgb[i] * 299 + rgb[i + 1] * 587 + rgb[i + 2] * 114) // 1000
                            for y in range(t + y0 + dy, t + y1, step)
                            for i in range(y * stride + (l + x0 + dx) * 3, y * stride + (l + x1) * 3, step * 3)]
                out.append(sum(cell) // len(cell))
        return bytes(out)

    def green_fraction(self, box: tuple[int, int, int, int]) -> float:
        """Share of the pixels in a region that are dark placement-preview green."""
        l, t, r, b = box
        n = g = 0
        for y in range(t, b):
            seg = self.rgb[(y * self.width + l) * 3:(y * self.width + r) * 3]
            for i in range(0, len(seg), 3):
                n += 1
                g += seg[i + 1] >= 25 and seg[i + 1] > 1.5 * seg[i] and seg[i + 1] > 1.5 * seg[i + 2]
        return g / n if n else 0.0

    def png(self, level: int = 6) -> bytes:
        def chunk(kind: bytes, payload: bytes) -> bytes:
            return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload))
        stride = self.width * 3
        raw = b"".join(b"\x00" + self.rgb[y * stride:(y + 1) * stride] for y in range(self.height))
        ihdr = struct.pack(">IIBBBBB", self.width, self.height, 8, 2, 0, 0, 0)
        return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw, level)) + chunk(b"IEND", b"")

    def save(self, path: str) -> str:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(path, "wb") as f:
            f.write(self.png(level=1))
        return path


def signature_distance(a: bytes, b: bytes) -> float:
    """Mean absolute difference of two signatures (0 = identical)."""
    return sum(abs(x - y) for x, y in zip(a, b)) / max(len(a), 1)


# ---------------------------------------------------------------- the plugin's harness block

MOD_BITS = {"shift": 1, "ctrl": 2, "alt": 4}
BUTTON_BITS = {"left": 1, "right": 2}


class Block:
    """An int32 array plus a byte area, as the plugin shares it. Subclasses: BytesBlock (memory, for tests),
    ShmBlock (the real shared memory)."""

    def get(self, i: int) -> int:
        raise NotImplementedError

    def set(self, i: int, v: int) -> None:
        raise NotImplementedError

    def write_bytes(self, offset: int, data: bytes) -> None:
        raise NotImplementedError


class BytesBlock(Block):
    def __init__(self, size: int = 576):
        self.buf = bytearray(size)

    def get(self, i: int) -> int:
        return struct.unpack_from("<i", self.buf, 4 * i)[0]

    def set(self, i: int, v: int) -> None:
        struct.pack_into("<i", self.buf, 4 * i, int(v))

    def write_bytes(self, offset: int, data: bytes) -> None:
        self.buf[offset:offset + len(data)] = data


class ShmBlock(Block):
    """A named shared-memory block opened with OpenFileMapping (Windows)."""

    def __init__(self, name: str, size: int):
        need_windows("the harness block")
        import ctypes
        import ctypes.wintypes as wt
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenFileMappingW.restype = ctypes.c_void_p
        k32.OpenFileMappingW.argtypes = [wt.DWORD, wt.BOOL, wt.LPCWSTR]
        k32.MapViewOfFile.restype = ctypes.c_void_p
        k32.MapViewOfFile.argtypes = [ctypes.c_void_p, wt.DWORD, wt.DWORD, wt.DWORD, ctypes.c_size_t]
        hm = k32.OpenFileMappingW(0xF001F, False, name)  # FILE_MAP_ALL_ACCESS
        if not hm:
            raise GameUnavailable(f"shared memory {name} not found (is the plugin's test harness on?)")
        p = k32.MapViewOfFile(hm, 0xF001F, 0, 0, size)
        if not p:
            raise GameUnavailable(f"cannot map shared memory {name}")
        self._ctypes, self.name, self.addr, self.size = ctypes, name, p, size
        self.ints = (ctypes.c_int32 * (size // 4)).from_address(p)

    def get(self, i: int) -> int:
        return self.ints[i]

    def set(self, i: int, v: int) -> None:
        self.ints[i] = v

    def write_bytes(self, offset: int, data: bytes) -> None:
        self._ctypes.memmove(self.addr + offset, data, len(data))


class Harness:
    """The test harness protocol over a Block (see docs/testing.md). All indexes and sizes come from the config."""

    def __init__(self, cfg: tc.Config, block: Block):
        self.h = cfg["harness"]
        self.block = block

    def idx(self, name: str) -> int:
        return self.h["idx_" + name]

    def get(self, name: str) -> int:
        return self.block.get(self.idx(name))

    def set(self, name: str, v: int) -> None:
        self.block.set(self.idx(name), v)

    def magic_ok(self) -> bool:
        return self.get("magic") == self.h["magic"]

    def activate(self) -> None:
        """From now on the game reads the virtual cursor, buttons and modifiers from the block."""
        if not self.get("active"):
            self.set("flags", self.h["flag_background"])
            self.set("x", self.h["cursor_start"][0])
            self.set("y", self.h["cursor_start"][1])
            self.set("active", 1)

    def release(self) -> None:
        """The game reads the real cursor, buttons and modifiers again (until the next click)."""
        self.set("buttons", 0)
        self.set("mods", 0)
        self.set("active", 0)

    def set_mods(self, mods) -> None:
        self.set("mods", sum(MOD_BITS[m] for m in mods))

    def move(self, x: int, y: int) -> None:
        self.set("x", x)
        self.set("y", y)

    def buttons(self, bits: int) -> None:
        self.set("buttons", bits)

    def run_command(self, text: str, timeout: float = 10.0, sleep=time.sleep, clock=time.monotonic
                    ) -> tuple[bool, int]:
        """Put `text` in the command buffer, bump the command seq, wait for the ack. Returns (answered, result);
        result 1 = the console handled the line. (False, 0) when the plugin did not answer in time."""
        data = text.encode("utf-8")[:self.h["command_max"]] + b"\0"
        self.block.write_bytes(self.h["command_offset"], data)
        seq = (self.get("cmd_seq") + 1) & 0x7FFFFFFF
        self.set("cmd_seq", seq)
        end = clock() + timeout
        while clock() < end:
            if self.get("cmd_ack") == seq:
                return True, self.get("cmd_result")
            sleep(0.05)
        return False, 0


# ---------------------------------------------------------------- Windows calls (all inside functions)

VK = {"esc": 0x1B, "enter": 0x0D, "tab": 0x09, "space": 0x20, "backspace": 0x08, "ctrl": 0x11, "shift": 0x10,
      "alt": 0x12, "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28, "`": 0xC0, "-": 0xBD, "=": 0xBB,
      ".": 0xBE, ",": 0xBC, "/": 0xBF, ";": 0xBA, "'": 0xDE}
VK.update({f"f{i}": 0x6F + i for i in range(1, 13)})
VK.update({c: ord(c.upper()) for c in "abcdefghijklmnopqrstuvwxyz0123456789"})
EXTENDED = {"left", "up", "right", "down"}
WM_KEYDOWN, WM_KEYUP, WM_CHAR, WM_CLOSE = 0x100, 0x101, 0x102, 0x10
WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP, WM_RBUTTONDOWN, WM_RBUTTONUP = 0x200, 0x201, 0x202, 0x204, 0x205
_dpi_set = False


def _user32():
    need_windows("window control")
    import ctypes
    global _dpi_set
    u = ctypes.windll.user32
    if not _dpi_set:
        _dpi_set = True
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            u.SetProcessDPIAware()
    return u


def key_lparam(vk: int, extended: bool, up: bool, scan: int = 0) -> int:
    lp = 1 | (scan << 16) | ((1 if extended else 0) << 24)
    return lp | (1 << 30) | (1 << 31) if up else lp


def find_windows(pids: set[int], title_prefix: str = "") -> list[int]:
    """Visible, unowned top-level windows of these PIDs, biggest first. The title is only an extra filter."""
    if not pids:
        return []
    import ctypes
    import ctypes.wintypes as wt
    u = _user32()
    found: list[tuple[int, int]] = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def cb(h, _):
        if not u.IsWindowVisible(h) or u.GetWindow(h, 4):  # GW_OWNER
            return True
        pid = wt.DWORD()
        u.GetWindowThreadProcessId(h, ctypes.byref(pid))
        if pid.value not in pids:
            return True
        if title_prefix:
            n = u.GetWindowTextLengthW(h)
            buf = ctypes.create_unicode_buffer(n + 1)
            u.GetWindowTextW(h, buf, n + 1)
            if not game_slots.strip_slot_tag(buf.value).startswith(title_prefix):
                return True
        r = wt.RECT()
        u.GetWindowRect(h, ctypes.byref(r))
        found.append(((r.right - r.left) * (r.bottom - r.top), h))
        return True

    u.EnumWindows(cb, 0)
    return [h for _, h in sorted(found, reverse=True)]


def window_title(hwnd: int) -> str:
    import ctypes
    u = _user32()
    n = u.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    u.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def set_window_title(hwnd: int, title: str) -> bool:
    """SetWindowTextW from outside the game (a WM_SETTEXT message): no hook, nothing loaded into the game."""
    return bool(_user32().SetWindowTextW(hwnd, title))


def client_size(hwnd: int) -> tuple[int, int]:
    import ctypes
    import ctypes.wintypes as wt
    r = wt.RECT()
    _user32().GetClientRect(hwnd, ctypes.byref(r))
    return r.right, r.bottom


def grab_window(hwnd: int) -> Image:
    """Client area of a window via PrintWindow(PW_RENDERFULLCONTENT): no focus, no desktop capture."""
    import ctypes
    import ctypes.wintypes as wt
    u = _user32()
    gdi = ctypes.windll.gdi32
    if u.IsIconic(hwnd):
        restore_noactivate(hwnd)
    wr, cr, pt = wt.RECT(), wt.RECT(), wt.POINT(0, 0)
    u.GetWindowRect(hwnd, ctypes.byref(wr))
    u.GetClientRect(hwnd, ctypes.byref(cr))
    u.ClientToScreen(hwnd, ctypes.byref(pt))
    W, H = wr.right - wr.left, wr.bottom - wr.top
    ox, oy = pt.x - wr.left, pt.y - wr.top
    if W <= 0 or H <= 0 or cr.right <= 0 or u.IsIconic(hwnd):
        raise GameCtlError("the game window is minimized or has no size: cannot capture it")

    class BIH(ctypes.Structure):
        _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG), ("biPlanes", wt.WORD),
                    ("biBitCount", wt.WORD), ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD),
                    ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD),
                    ("biClrImportant", wt.DWORD)]

    gdi.CreateCompatibleDC.restype = ctypes.c_void_p
    gdi.CreateCompatibleBitmap.restype = ctypes.c_void_p
    gdi.CreateCompatibleBitmap.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
    gdi.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    gdi.GetDIBits.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wt.UINT, wt.UINT, ctypes.c_void_p, ctypes.c_void_p, wt.UINT]
    gdi.DeleteObject.argtypes = [ctypes.c_void_p]
    gdi.DeleteDC.argtypes = [ctypes.c_void_p]
    u.GetDC.restype = ctypes.c_void_p
    u.GetDC.argtypes = [ctypes.c_void_p]
    u.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    u.PrintWindow.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wt.UINT]
    dc = u.GetDC(hwnd)
    mdc = gdi.CreateCompatibleDC(ctypes.c_void_p(dc))
    bmp = gdi.CreateCompatibleBitmap(ctypes.c_void_p(dc), W, H)
    gdi.SelectObject(ctypes.c_void_p(mdc), ctypes.c_void_p(bmp))
    try:
        u.PrintWindow(hwnd, ctypes.c_void_p(mdc), 2)
        bi = BIH(40, W, -H, 1, 32, 0, 0, 0, 0, 0, 0)
        buf = ctypes.create_string_buffer(W * H * 4)
        gdi.GetDIBits(ctypes.c_void_p(mdc), ctypes.c_void_p(bmp), 0, H, buf, ctypes.byref(bi), 0)
    finally:
        gdi.DeleteObject(ctypes.c_void_p(bmp))
        gdi.DeleteDC(ctypes.c_void_p(mdc))
        u.ReleaseDC(hwnd, ctypes.c_void_p(dc))
    return Image.from_bgra(W, H, buf.raw, (ox, oy, ox + cr.right, oy + cr.bottom))


def restore_noactivate(hwnd: int) -> None:
    """Un-minimize without activating, then send the window to the bottom of the z-order."""
    u = _user32()
    u.ShowWindow(hwnd, 4)  # SW_SHOWNOACTIVATE
    u.SetWindowPos(hwnd, 1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)  # HWND_BOTTOM, NOSIZE | NOMOVE | NOACTIVATE
    time.sleep(1.0)


def send_to_back(hwnd: int) -> None:
    _user32().SetWindowPos(hwnd, 1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)


def fit_window(hwnd: int, client_w: int, client_h: int, x: int, y: int) -> tuple[int, int]:
    """Resize so the client area is client_w x client_h, at (x, y), without activating."""
    import ctypes
    import ctypes.wintypes as wt
    u = _user32()
    flags = 0x0004 | 0x0010  # SWP_NOZORDER | SWP_NOACTIVATE
    if u.IsIconic(hwnd):
        u.ShowWindow(hwnd, 4)
    u.SetWindowPos(hwnd, 0, x, y, client_w + 40, client_h + 80, flags)
    time.sleep(0.5)
    wr, cr = wt.RECT(), wt.RECT()
    u.GetWindowRect(hwnd, ctypes.byref(wr))
    u.GetClientRect(hwnd, ctypes.byref(cr))
    dw, dh = (wr.right - wr.left) - cr.right, (wr.bottom - wr.top) - cr.bottom
    u.SetWindowPos(hwnd, 0, x, y, client_w + dw, client_h + dh, flags)
    time.sleep(0.8)
    return client_size(hwnd)


def clipboard_get() -> str | None:
    """The clipboard's text, or None when it holds no text. Windows only."""
    need_windows("the clipboard")
    import ctypes
    u, k = ctypes.windll.user32, ctypes.windll.kernel32
    u.GetClipboardData.restype = ctypes.c_void_p
    k.GlobalLock.restype = ctypes.c_void_p
    if not u.OpenClipboard(None):
        raise GameCtlError("the clipboard is busy")
    try:
        h = u.GetClipboardData(13)  # CF_UNICODETEXT
        if not h:
            return None
        p = k.GlobalLock(h)
        try:
            return ctypes.wstring_at(p)
        finally:
            k.GlobalUnlock(h)
    finally:
        u.CloseClipboard()


def clipboard_set(text: str | None) -> None:
    """Put text on the clipboard; None empties it. Windows only."""
    need_windows("the clipboard")
    import ctypes
    u, k = ctypes.windll.user32, ctypes.windll.kernel32
    k.GlobalAlloc.restype = ctypes.c_void_p
    k.GlobalLock.restype = ctypes.c_void_p
    if not u.OpenClipboard(None):
        raise GameCtlError("the clipboard is busy")
    try:
        u.EmptyClipboard()
        if text is not None:
            data = text.encode("utf-16-le") + b"\0\0"
            h = k.GlobalAlloc(0x42, len(data))  # GMEM_MOVEABLE | GMEM_ZEROINIT
            p = h and k.GlobalLock(h)
            if not p:
                if h:
                    k.GlobalFree(ctypes.c_void_p(h))
                raise GameCtlError("could not allocate clipboard memory")
            ctypes.memmove(p, data, len(data))
            k.GlobalUnlock(h)
            if not u.SetClipboardData(13, ctypes.c_void_p(h)):
                k.GlobalFree(ctypes.c_void_p(h))  # the system owns the buffer only after success
                raise GameCtlError("could not set the clipboard")
    finally:
        u.CloseClipboard()


@contextlib.contextmanager
def clipboard_restored(get=None, set_=None):
    """Keep the person's clipboard: whatever the body copies, the old text is put back. shortcut: text only, an image
    or file list on the clipboard is not restored (it is emptied); upgrade if a lane needs that."""
    get, set_ = get or clipboard_get, set_ or clipboard_set
    old = get()
    try:
        yield
    finally:
        set_(old)


def post(hwnd: int, msg: int, wparam: int, lparam: int) -> None:
    _user32().PostMessageW(hwnd, msg, wparam, lparam)


def map_vk(vk: int) -> int:
    return _user32().MapVirtualKeyW(vk, 0)


# ---------------------------------------------------------------- the game of one slot


class Game:
    """One slot's game. Refuses slot 1. Every method works on this slot's processes and window only."""

    def __init__(self, cfg: tc.Config, slot: int, owner: str | None = None, block_factory=None, log=print):
        self.cfg = cfg
        self.slot = cfg.check_slot_number(slot)
        if cfg.is_slot_one(self.slot):
            raise GameCtlError(game_slots.SLOT1_MSG)
        self.owner = owner or tc.env_run() or f"run-{os.getpid()}"
        self.block_factory = block_factory
        self.log = log
        self.took_lock = False
        self._harness: Harness | None = None
        self._harness_pid: int | None = None
        self.exit_codes: dict = {}

    # ------------------------------------------------------------ process and window

    def pids(self) -> list[int]:
        return [pid for pid, _ in game_slots.slot_processes(self.cfg, self.slot)]

    def is_running(self) -> bool:
        return bool(self.pids())

    def window(self) -> int | None:
        need_windows("finding the game window")
        ws = find_windows(set(self.pids()), self.cfg["game"]["window_title_prefix"])
        return ws[0] if ws else None

    def need_window(self, wait: float = 20.0) -> int:
        if not on_windows():
            raise GameUnavailable("the game window needs Windows")
        if not self.is_running():
            raise GameUnavailable(f"the game of slot {self.slot} is not running (game_ctl start)")
        return wait_for(self.window, wait, 0.5, f"the game window of slot {self.slot}")

    # ------------------------------------------------------------ screenshots, input

    def screenshot(self) -> Image:
        return grab_window(self.need_window())

    def wait_change(self, timeout: float = 0.4) -> Image:
        """Observe a new nonblank frame. Use a separate readiness check before acting on it."""
        hwnd = self.need_window(wait=0)
        before = grab_window(hwnd)

        def changed():
            current = grab_window(hwnd)
            return current if current.rgb != before.rgb and current.rgb.strip(b"\0") else None

        return wait_for(changed, timeout, 0.05, "a changed frame")

    def wait_stable(self, region: tuple[int, int, int, int] | None = None, timeout: float = 0.4) -> Image:
        """Observe an unchanged, nonblank region for 150 ms. This does not prove level readiness."""
        hwnd = self.need_window(wait=0)
        previous = None
        since = 0.0

        def stable():
            nonlocal previous, since
            current = grab_window(hwnd)
            left, top, right, bottom = region or (0, 0, current.width, current.height)
            if not (0 <= left < right <= current.width and 0 <= top < bottom <= current.height):
                raise GameCtlError("wait_stable region must be inside the frame")
            pixels = current.rgb if region is None else b"".join(
                current.rgb[(y * current.width + left) * 3:(y * current.width + right) * 3]
                for y in range(top, bottom)
            )
            now = time.monotonic()
            if pixels != previous or not pixels.strip(b"\0"):
                previous, since = pixels, now
            elif now - since >= 0.15:
                return current
            return None

        return wait_for(stable, timeout, 0.05, "a stable frame region")

    def shot(self, path: str) -> str:
        if not path.lower().endswith(".png"):
            path += ".png"
        img = self.screenshot()
        self.log(cursor_report(img))
        return img.save(path)

    def harness(self) -> Harness | None:
        """The plugin's harness for the current game process, or None when it is off or not found."""
        pids = self.pids()
        if not pids:
            self._harness = self._harness_pid = None
            return None
        if self._harness is not None and self._harness_pid in pids:
            return self._harness
        cfg, size = self.cfg, self.cfg["harness"]["block_bytes"]
        names = [cfg.shm_name(p) for p in pids] + [cfg.shm_name()]
        for pid, name in zip(pids + [pids[0]], names):
            if not name:
                continue
            try:
                block = self.block_factory(name, size) if self.block_factory else ShmBlock(name, size)
            except GameUnavailable:
                if not on_windows():
                    raise
                continue
            hn = Harness(cfg, block)
            if hn.magic_ok():
                self._harness, self._harness_pid = hn, pid
                return hn
        return None

    def need_harness(self) -> Harness:
        h = self.harness()
        if h is None:
            raise GameUnavailable(f"the plugin harness of slot {self.slot} is not reachable "
                                  f"(is {self.cfg['harness']['word_file']} next to the plugin?)")
        return h

    def key(self, spec: str, hold: float | None = None) -> None:
        """A key press as window messages. spec: 'esc', 'i', 'f5', 'ctrl+s'. Modifier state is also given to the
        harness block, because the game asks the keyboard state, not the message."""
        *mods, name = [p.lower() for p in spec.split("+")] if len(spec) > 1 else [spec]
        if name not in VK or any(m not in MOD_BITS for m in mods):
            raise GameCtlError(f"unknown key {spec!r}")
        timing = self.cfg["input"]
        hwnd = self.need_window()
        hn = self.harness()
        if hn:
            hn.set_mods(mods)
        for m in mods:
            post(hwnd, WM_KEYDOWN, VK[m], key_lparam(VK[m], False, False, map_vk(VK[m])))
        time.sleep(timing["key_lead"])
        vk, ext = VK[name], name in EXTENDED
        post(hwnd, WM_KEYDOWN, vk, key_lparam(vk, ext, False, map_vk(vk)))
        time.sleep(timing["key_hold"] if hold is None else hold)
        post(hwnd, WM_KEYUP, vk, key_lparam(vk, ext, True, map_vk(vk)))
        for m in reversed(mods):
            post(hwnd, WM_KEYUP, VK[m], key_lparam(VK[m], False, True, map_vk(VK[m])))
        if hn:
            hn.set_mods(())
        time.sleep(timing["key_settle"])

    def type_text(self, text: str) -> None:
        hwnd = self.need_window()
        for ch in text:
            post(hwnd, WM_CHAR, ord(ch), 1)
            time.sleep(self.cfg["input"]["char_interval"])

    def click(self, fx: float, fy: float, button: str = "left", move_only: bool = False, mods=(),
              hold: float | None = None) -> None:
        """Click at a fraction (0..1) of the client area. The game reads the position and buttons from the harness
        block, so the real cursor never moves; window messages are posted as well. hold: seconds the button stays
        down (a long hold on the ground walks the character, also with shift)."""
        timing = self.cfg["input"]
        hwnd = self.need_window()
        hn = self.need_harness()
        hn.activate()  # only clicks take the virtual cursor; `release` gives it back
        w, h = client_size(hwnd)
        x, y = int(fx * w), int(fy * h)

        def lp(a, b):
            return ((b & 0xFFFF) << 16) | (a & 0xFFFF)

        hn.move(x - 4, y - 4)  # a click that arrives without a hover first is ignored by most buttons
        post(hwnd, WM_MOUSEMOVE, 0, lp(x - 4, y - 4))
        time.sleep(timing["hover_lead"])
        hn.move(x, y)
        post(hwnd, WM_MOUSEMOVE, 0, lp(x, y))
        time.sleep(timing["hover"])
        if move_only:
            return
        down, up = (WM_LBUTTONDOWN, WM_LBUTTONUP) if button == "left" else (WM_RBUTTONDOWN, WM_RBUTTONUP)
        bit = BUTTON_BITS[button]
        hn.set_mods(mods)  # shift-click equips an inventory item, ctrl-click drops it
        try:
            hn.buttons(bit)
            post(hwnd, down, bit, lp(x, y))
            time.sleep(timing["button_hold"] if hold is None else hold)
        finally:  # Ctrl+C or an error mid-hold must not leave a button or shift down
            hn.buttons(0)
            hn.set_mods(())
            post(hwnd, up, 0, lp(x, y))
        time.sleep(timing["click_settle"])

    def copy_log(self, fx: float, fy: float, settle: float = 0.5) -> str:
        """Click the Combat Log's "Copy to Clipboard" button at (fx, fy), return the text and restore the clipboard."""
        old = clipboard_get()
        text = ""
        try:
            clipboard_set(None)  # so an unchanged clipboard cannot pass for a fresh copy
            self.click(fx, fy)
            time.sleep(settle)
            text = clipboard_get() or ""
        finally:
            try:
                clipboard_set(old)
            except GameCtlError as e:  # the copied log is still worth returning
                self.log(f"warning: could not restore the clipboard: {e}")
        return text

    # ------------------------------------------------------------ console

    def console(self, cmd: str, timeout: float = 10.0) -> bool:
        """Run a console line through the harness. True when the console handled it. Raises GameUnavailable when
        the harness is not reachable; returns False when it did not answer in time."""
        answered, result = self._console_command(cmd, timeout)
        return answered and result == 1

    def _console_command(self, cmd: str, timeout: float) -> tuple[bool, int]:
        answered, result = self.need_harness().run_command(cmd, timeout)
        self.log(f"console {cmd!r} -> " + (str(result) if answered else f"no answer in {timeout:g} s"))
        return answered, result

    def console_mark(self) -> int:
        return file_size(self.cfg.console_file(self.slot))

    def console_new(self, mark: int) -> str:
        return read_from(self.cfg.console_file(self.slot), mark)

    def console_text(self, cmd: str, settle: float = 0.6) -> str:
        """console() plus the lines the plugin appended to the console output file for it."""
        return self._console_capture(cmd, settle)[0]

    def _console_capture(self, cmd: str, settle: float = 0.6) -> tuple[str, bool]:
        mark = self.console_mark()
        answered, result = self._console_command(cmd, 10.0)
        if not answered:
            time.sleep(settle)
        return self.console_new(mark), answered and result == 1

    def wait_console(self, needle: str, mark: int, timeout: float = 15.0) -> str:
        """Wait until `needle` is in the console output written after `mark`; returns that new text."""
        def seen() -> str:
            t = self.console_new(mark)
            return t if needle in t else ""
        return wait_for(seen, timeout, 0.2, f"{needle!r} in the console output")

    # ------------------------------------------------------------ logs

    def log_mark(self) -> int:
        return file_size(self.cfg.loader_log(self.slot))

    def new_crash_files(self, before: list[str]) -> list[str]:
        d = self.cfg.crash_dir(self.slot)
        now = sorted(os.listdir(d)) if os.path.isdir(d) else []
        live = self.is_running()  # 1.4.0 keeps a monitor report while the game runs; only one that survives the session is a crash
        return [c for c in now if c not in before and not (live and c.startswith(MONITOR_REPORT))]

    def crash_files(self) -> list[str]:
        d = self.cfg.crash_dir(self.slot)
        return sorted(os.listdir(d)) if os.path.isdir(d) else []

    # ------------------------------------------------------------ harness word file

    def harness_switch(self, on: bool) -> None:
        """Create / remove the harness word file next to the plugin (the plugin reads it when it loads)."""
        p = self.cfg.harness_word_file(self.slot)
        if on:
            if os.path.isdir(os.path.dirname(p)):
                with open(p, "w", encoding="utf-8", newline="\n") as f:
                    f.write(" ".join(self.cfg.harness_words(self.slot)))
        elif os.path.exists(p):
            os.remove(p)

    # ------------------------------------------------------------ start / stop

    def start(self, timeout: float | None = None) -> bool:
        """Lock the slot (unless this owner holds it: then a manual lock, pid 0, that only `unlock` removes), launch the loader, wait for the startup line and the
        window. Raises GameCtlError when something is missing; never starts slot 1."""
        need_windows("starting the game")
        local_winhttp = os.path.join(self.cfg.slot_dir(self.slot), game_slots.SLOT_WINHTTP_DLL)
        if os.path.lexists(local_winhttp):
            raise GameCtlError(f"Move {local_winhttp} out of the slot before starting. Use Windows WinHTTP.")
        timeout = timeout or self.cfg["checks"]["start_timeout"]
        ok, msg, self.took_lock = game_slots.ensure_lock(
            self.cfg, self.slot, self.owner, registry=slot_registry.load(), project=slot_registry.env_project())
        self.log(msg)
        if not ok:
            raise GameCtlError(msg)
        if not self.is_running():
            try:
                self.launch_and_wait(timeout)
            except EarlyExit as e:
                self.log(f"retry: {e}; launching once more")
                self.launch_and_wait(timeout)
        hwnd = wait_for(self.window, 60, 1.0, "the game window")
        send_to_back(hwnd)
        self.settle_window()
        return True

    def launch_and_wait(self, timeout: float) -> None:
        """Launch the loader and wait for its start-up line. Raises EarlyExit when the game ends before the line shows."""
        loader = self.owner_loader()
        off = self.log_mark()
        ident = file_id(self.cfg.loader_log(self.slot))
        self.harness_switch(True)
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 4  # SW_SHOWNOACTIVATE
        subprocess.Popen([loader], cwd=self.cfg.slot_dir(self.slot), startupinfo=si)
        self.log(f"launched {os.path.basename(loader)} in slot {self.slot}")
        line = self.cfg["logs"]["startup_line"]
        log = self.cfg.loader_log(self.slot)
        seen_running = []

        def loaded() -> bool:  # keep the window windowed and tagged while the mod loads (minutes, full screen otherwise)
            self.fit_once()
            text = read_from(log, off, ident)
            if startup_seen(text, line):
                self.log(f"start-up line matched: {line if line in text else LOADER_140_STARTUP!r}")
                return True
            if self.is_running():
                seen_running.append(1)
            elif seen_running:
                raise EarlyExit(f"the game of slot {self.slot} ended before the start-up line")
            return False
        try:
            wait_for(loaded, timeout, 1.0, f"{line!r} or {LOADER_140_STARTUP!r} in the loader log")
        except WaitTimeout:
            raise GameCtlError(f"timed out after {timeout:g} s waiting for {line!r} or {LOADER_140_STARTUP!r} in the loader log") from None

    def fit_once(self) -> bool:
        """Fit the slot window to client_size and tag its title once. True when both already held (False: no window
        yet, or it had to be fixed). D2R applies the shared Settings.json window mode (full screen) after the window
        first appears and recreates it untitled."""
        hwnd = self.window()
        if not hwnd:
            return False
        g = self.cfg["game"]
        ox, oy = g["window_origin"]
        dx, dy = g["window_step"]
        w, h = g["client_size"]
        if client_size(hwnd) == (w, h) and self.show_owner(hwnd) == window_title(hwnd):
            return True
        self.show_owner(hwnd)
        fit_window(hwnd, w, h, ox + dx * (self.slot - 1), oy + dy * (self.slot - 1))
        return False

    def settle_window(self, timeout: float = 30.0, stable: int = 5) -> None:
        """fit_once until it holds for STABLE checks in a row."""
        ok, end = 0, time.time() + timeout
        while ok < stable and time.time() < end:
            ok = ok + 1 if self.fit_once() else 0
            time.sleep(1.0)
        if ok < stable:
            w, h = self.cfg["game"]["client_size"]
            raise GameCtlError(f"the slot {self.slot} window did not stay at {w}x{h} with its tagged title")

    def require_lock(self) -> None:
        """Refuses unless this run's owner holds the slot's lock: a run whose lock failed must not drive another run's game."""
        why = game_slots.holds_lock(self.cfg, self.slot, self.owner)
        if why:
            raise GameCtlError(why)

    def lock_owner(self) -> str | None:
        info = game_slots.lock_info(self.cfg, self.slot)
        return info.owner if info else None

    def owner_loader(self) -> str:
        """The loader to launch, named after the slot's lock owner (<stem>-sN-<owner>.exe) so Task Manager shows
        whose game it is. A hard link of the slot's loader (a copy on another drive); old owner copies that no
        longer run are removed. Falls back to the plain slot loader when the link cannot be made."""
        plain = self.cfg.loader_path(self.slot)
        if not os.path.isfile(plain):
            plain = self.cfg.base_loader_path(self.slot)
        if not os.path.isfile(plain):
            raise GameCtlError(f"no loader at {plain}: run game_slots.py setup {self.slot}")
        owner = self.lock_owner()
        # the owner becomes part of a file name: only a valid one (a hand-made owner.txt may hold anything)
        name = self.cfg.owner_loader_name(self.slot, owner if game_slots.valid_owner(owner or "") else None)
        target = os.path.join(self.cfg.slot_dir(self.slot), name)
        for f in os.listdir(self.cfg.slot_dir(self.slot)):
            low = f.lower()
            old_copy = self.cfg.is_process_name(self.slot, f) and low not in self.cfg.process_names(self.slot)
            if old_copy and low != name.lower():
                with contextlib.suppress(OSError):  # running (locked by Windows) or already gone
                    os.remove(os.path.join(self.cfg.slot_dir(self.slot), f))
        if target == plain or (os.path.isfile(target) and os.path.getsize(target) == os.path.getsize(plain)):
            return target
        try:
            with contextlib.suppress(FileNotFoundError):
                os.remove(target)
            try:
                os.link(plain, target)
            except OSError:
                shutil.copy2(plain, target)
            return target
        except OSError as e:
            self.log(f"cannot make {name} ({e}): launching {os.path.basename(plain)}")
            return plain

    def show_owner(self, hwnd: int | None = None) -> str | None:
        """Put the slot's lock owner in front of the game window's title: `[S8 #492 agent-492-uberdiab] Diablo
        II: Resurrected`. Returns the new title (None without a window)."""
        hwnd = hwnd or self.window()
        if not hwnd:
            return None
        title = game_slots.tagged_title(window_title(hwnd), self.slot, self.lock_owner())
        if window_title(hwnd) != title:
            set_window_title(hwnd, title)
        return title

    def stop(self, timeout: float = 20.0) -> None:
        """Close the game of this slot (WM_CLOSE, then kill only the slot's own PIDs), remove the harness word
        file and release the lock this owner holds."""
        self.exit_codes = {}
        if self.is_running():
            handles = open_for_exit_code(self.pids())
            if on_windows():
                hwnd = self.window()
                if hwnd:
                    post(hwnd, WM_CLOSE, 0, 0)
            end = time.monotonic() + timeout
            while time.monotonic() < end and self.is_running():
                time.sleep(1)
            for pid in self.pids():
                self.log(f"killing pid {pid} (slot {self.slot})")
                subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True)
            time.sleep(1)
            self.exit_codes = {pid: read_exit_code(h) for pid, h in handles.items()}
            for pid, code in self.exit_codes.items():
                self.log(f"pid {pid} exit code: {'unknown' if code is None else hex(code)}")
        left = self.pids()
        if left:  # keep the lock: the slot is not free
            raise GameCtlError(f"stop failed: pid(s) {left} of slot {self.slot} are still running")
        self.log("stop verified: no process of the slot is left")
        self._harness = self._harness_pid = None
        self.harness_switch(False)
        game_slots.release(self.cfg, self.slot, self.owner)


# ---------------------------------------------------------------- cli


COMMANDS = ("status", "start", "stop", "shot", "key", "click", "console", "harness",
            "release", "pair", "moved", "cursor", "hold", "copylog", "wait_change", "wait_stable", "run")


def duration(arg: str) -> float:
    seconds = float(arg)
    if not 0 <= seconds < math.inf:
        raise GameCtlError("duration must be a finite, non-negative number of seconds")
    return seconds


def run_lines(g: Game, lines) -> int:
    """Dispatch one command per line through the same slot and driver."""
    for number, raw in enumerate(lines, 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        started = time.monotonic()
        try:
            words = shlex.shlex(line, posix=True)
            words.whitespace_split = True
            words.commenters = words.escape = ""
            cmd, *args = words
            g.require_lock()
            if cmd == "sleep" and len(args) == 1:
                time.sleep(duration(args[0]))
            elif cmd in COMMANDS and cmd != "run":
                rc = _run(g, argparse.Namespace(cmd=cmd, args=args), batch=True)
                if rc:
                    return rc
            else:
                raise GameCtlError(f"invalid batch action {cmd!r}")
        except (GameCtlError, OSError, ValueError, SystemExit) as exc:
            raise GameCtlError(f"batch line {number}: {exc}") from exc
        finally:
            print(f"line {number} ({time.monotonic() - started:.3f} s): {line}", flush=True)
    return 0


def run_screens_dir(cfg: tc.Config) -> str:
    run = tc.env_run() or "adhoc"
    return os.path.join(cfg.run_dir(run), cfg["runs"]["screenshots_dir"])


def split_own_options(argv: list[str]) -> int | None:
    """Index of the `pair` / `moved` command word in argv (skipping the values of --slot and --config), else None."""
    skip = False
    for i, t in enumerate(argv):
        if skip:
            skip = False
        elif t in ("--slot", "--config", "--owner"):
            skip = True
        elif not t.startswith("-"):
            return i if t in ("pair", "moved", "hold", "copylog") else None
    return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    tc.add_config_arg(ap)
    ap.add_argument("--slot", type=int, help="slot number (or MODKIT_SLOT); slot 1 is refused")
    ap.add_argument("--owner", help="the lock owner this run acts as (default MODKIT_RUN)")
    ap.add_argument("cmd", nargs="?", choices=COMMANDS)
    ap.add_argument("args", nargs="*")
    argv = sys.argv[1:] if argv is None else list(argv)
    own = split_own_options(argv)  # pair and moved parse their own options, in any position: hand them the rest raw
    if own is not None:
        a = ap.parse_args(argv[:own + 1])
        a.args = argv[own + 1:]
    else:
        a = ap.parse_args(argv)
    if not a.cmd:
        print(__doc__)
        return 0
    try:
        cfg = tc.load(a.config)
        slot = a.slot or tc.env_slot()
        if slot is None:
            raise GameCtlError("give --slot N or set MODKIT_SLOT (there is no default: slot 1 is the user's own game)")
        owner = a.owner or tc.env_run()
        if not owner and a.cmd != "status":  # else every call gets its own run-<pid> owner and a bare start leaves an orphan lock
            raise GameCtlError("set MODKIT_RUN=<lane> or pass --owner <lane>")
        g = Game(cfg, slot, owner=owner)
        return _run(g, a)
    except (tc.ConfigError, GameCtlError, OSError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


def _run(g: Game, a, *, batch: bool = False) -> int:
    c, args = a.cmd, a.args
    if not batch and c not in ("status", "start"):
        g.require_lock()
    if c == "status":
        print(f"slot {g.slot}: {g.cfg.slot_dir(g.slot)}; running pids {g.pids() or '-'}; "
              f"lock {(game_slots.lock_info(g.cfg, g.slot) or game_slots.LockInfo('', 'free')).describe()}")
    elif c == "start":  # takes the lock itself, and refuses when another owner holds it
        g.start()
        print(f"slot {g.slot} is up (pids {g.pids()})")
    elif c == "stop":
        try:
            g.stop()
        finally:  # the codes are read before the survivor check, so a failed stop still records them
            run = os.path.join(g.cfg.run_dir(tc.env_run() or g.owner))
            os.makedirs(run, exist_ok=True)
            with open(os.path.join(run, "exit-codes.json"), "w", encoding="utf-8", newline="\n") as f:
                json.dump({str(p): (None if x is None else hex(x)) for p, x in g.exit_codes.items()}, f)
        print(f"slot {g.slot} stopped")
    elif c == "shot":
        print(g.shot(os.path.join(run_screens_dir(g.cfg), args[0] if args else "shot")))
    elif c == "cursor":
        # Probe: park the cursor on a free 2 x 4 block of inventory cells and shoot. Only a held item draws a
        # green placement preview there. No signal is read from the game itself (see docs/testing.md).
        cell = empty_block(g.screenshot())
        if cell is None:
            print("cursor: unknown (no free 2 x 4 block of grid cells found: the inventory is closed, or full; "
                  "open it with I or free some room)")
            return 0
        g.click(*cell, move_only=True)
        img = g.screenshot()
        print(img.save(os.path.join(run_screens_dir(g.cfg), "cursor-probe.png")))
        print("cursor: ITEM HELD (put it down: click an empty cell)" if probe_cursor(img) else
              "cursor: empty (no placement preview on a free block of the open inventory)")
    elif c == "key":
        for k in args:
            g.key(k)
    elif c == "click":
        if len(args) < 2:
            raise GameCtlError("click needs FX FY (fractions of the client area)")
        rest = args[2:]
        g.click(float(args[0]), float(args[1]), "right" if "right" in rest else "left",
                mods=[m for m in rest if m in MOD_BITS])
    elif c in ("hold", "copylog"):
        p = argparse.ArgumentParser(prog=f"game_ctl {c}")
        p.add_argument("--x", type=float, required=True, help="fraction of the client width (0..1)")
        p.add_argument("--y", type=float, required=True, help="fraction of the client height (0..1)")
        if c == "hold":
            p.add_argument("--button", choices=tuple(BUTTON_BITS), default="left")
            p.add_argument("--ms", type=int, default=1500)
            p.add_argument("--shift", action="store_true")
        o = p.parse_args(args)
        if c == "copylog":
            print(g.copy_log(o.x, o.y))
        else:
            try:
                g.click(o.x, o.y, o.button, mods=["shift"] if o.shift else [], hold=o.ms / 1000)
            finally:
                g.need_harness().release()  # the game reads the real mouse and keyboard again
            print(f"held {o.button} {o.ms} ms at {o.x:g},{o.y:g}")
    elif c == "console":
        cmd = " ".join(args)
        if batch:
            text, handled = g._console_capture(cmd)
        else:
            text, handled = g.console_text(cmd), True
        print(text.rstrip() or "(no output captured)")
        if not handled:
            raise GameCtlError("console command was not handled")
    elif c == "run":
        if len(args) != 1:
            raise GameCtlError("run needs one action file or - for stdin")
        if args[0] == "-":
            return run_lines(g, sys.stdin)
        with open(args[0], encoding="utf-8-sig") as script:
            return run_lines(g, script)
    elif c == "wait_change":
        if len(args) > 1:
            raise GameCtlError("wait_change takes an optional timeout in seconds")
        g.wait_change(duration(args[0]) if args else 0.4)
    elif c == "wait_stable":
        if len(args) not in (0, 1, 5):
            raise GameCtlError("wait_stable takes [TIMEOUT [LEFT TOP RIGHT BOTTOM]] in pixels")
        region = tuple(map(int, args[1:])) if len(args) == 5 else None
        g.wait_stable(region, duration(args[0]) if args else 0.4)
    elif c == "harness":
        g.harness_switch((args[:1] or ["on"])[0] == "on")
    elif c in ("pair", "moved"):
        import check_helpers
        return (check_helpers.run_pair if c == "pair" else check_helpers.run_moved)(g, args)
    elif c == "release":
        g.need_harness().release()
        print(f"slot {g.slot}: the game reads the real mouse and keyboard again")
    return 0


if __name__ == "__main__":
    sys.exit(main())
