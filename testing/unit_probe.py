"""Read the client's units from a running D2R game, read-only and without a plugin: what is alive now, by unit type.

    from unit_probe import UnitProbe, MONSTER, MISSILE, bursts
    with UnitProbe.for_slot(cfg, 2) as probe:   # slot 2+, locked by MODKIT_RUN; never slot 1
        probe.units(MONSTER)                  # {unit id: monstats row} of the monsters alive on the client
        probe.missiles()                  # {unit id: missiles.txt row}
        bursts(probe, row=5, seconds=3.0) # sizes of the groups of missiles of that row that appeared together

`for_slot` is the only public way to attach: it refuses slot 1 (the user's own game), requires the slot lock to be held
by MODKIT_RUN, and takes the pid from the slot's own process list. The addresses below are copies of the registry
(shared/plugin-common/src/rvas_93847*.h, knowledge/d2r-93847-addresses.md); tests/test_testing_unit_probe.py fails when
they differ.

The default layout is build 93847 (PE timestamp 0x6ab3782c, knowledge/d2r-93847-addresses.md). The client keeps each unit type in a
128-bucket hash table (unit id & 0x7f), lists linked through unit +0x158. Players, monsters, objects and items are in
tables of the same shape, 0x400 bytes apart; missiles have their own table. The probe refuses an image it does not
know, and tolerates a list changing under it (a unit freed while walked is skipped). It reads memory with
ReadProcessMemory only: it never writes to the game. Windows is needed to attach; the table walk and the burst
grouping are pure and tested without a game. Standard library only.
"""
from __future__ import annotations

import struct
import time
from dataclasses import dataclass
from typing import Callable


class ProbeError(Exception):
    """The probe was refused (slot rules) or cannot attach."""

IMAGE_STAMP = 0x6ab3782c       # PE TimeDateStamp of build 93847 (rvas_93847.h ImageStamp)
CLIENT_UNITS = 0x2a23910       # RVA: + type * 0x400: 128 x Unit* each, for players, monsters, objects, items
CLIENT_MISSILES = 0x2a25d10    # RVA: 128 x Unit*
BUCKETS = 128
UNIT_TYPE, UNIT_CLASS, UNIT_ID, UNIT_MODE, UNIT_NEXT = 0x00, 0x04, 0x08, 0x0c, 0x158
UNIT_PATH = 0x38               # Unit*: the dynamic path, x at +0x2 and y at +0x6 (uint16 subtiles)
PLAYER, MONSTER, OBJECT, MISSILE, ITEM = 0, 1, 2, 3, 4
MONSTER_GONE = (0, 12)         # monmode death and dead: the client keeps corpses in the table
MAX_LIST = 4096                # a broken list must not hang a check


@dataclass(frozen=True)
class UnitLayout:
    """A game stamp and its verified client unit layout. unit_fields holds the type, class, id and mode offsets."""

    image_stamp: int
    client_units: int
    client_missiles: int
    unit_fields: tuple[int, int, int, int]
    unit_next: int

    def check_stamp(self, stamp: int) -> None:
        if stamp == 0 or stamp != self.image_stamp:
            raise RuntimeError(f"image stamp {stamp:#x}, the probe expects {self.image_stamp:#x}")


DEFAULT_LAYOUT = UnitLayout(IMAGE_STAMP, CLIENT_UNITS, CLIENT_MISSILES,
                            (UNIT_TYPE, UNIT_CLASS, UNIT_ID, UNIT_MODE), UNIT_NEXT)
# The loader 1.4.0 image (PE timestamp 0x69a774a9) is the same compile as 93847 (signatures.h, Cache69a774a9): the
# same table RVAs, checked live by testing/missile_sweep.py's probe on a Blood Moor sweep
LOADER140_LAYOUT = UnitLayout(0x69a774a9, CLIENT_UNITS, CLIENT_MISSILES,
                              (UNIT_TYPE, UNIT_CLASS, UNIT_ID, UNIT_MODE), UNIT_NEXT)
LAYOUTS = {layout.image_stamp: layout for layout in (DEFAULT_LAYOUT, LOADER140_LAYOUT)}

Reader = Callable[[int, int], bytes]  # read(address, n) -> n bytes, OSError when unreadable


def table_address(base: int, kind: int, layout: UnitLayout = DEFAULT_LAYOUT) -> int:
    """Address of the 128-bucket table for a unit type."""
    return base + (layout.client_missiles if kind == MISSILE else layout.client_units + kind * BUCKETS * 8)


def walk(read: Reader, base: int, kind: int, layout: UnitLayout = DEFAULT_LAYOUT) -> dict[int, int]:
    """unit id -> class row (monstats.txt, missiles.txt, ...) of every client unit of this type alive now. `read` reads
    the game's memory; `base` is the image base."""
    out: dict[int, int] = {}
    unit_size = max(max(layout.unit_fields) + 4, layout.unit_next + 8)
    table = read(table_address(base, kind, layout), BUCKETS * 8)
    for unit in struct.unpack(f"<{BUCKETS}Q", table):
        for _ in range(MAX_LIST):
            if not unit:
                break
            try:
                head = read(unit, unit_size)
            except OSError:
                break  # freed while we walked it
            found, row, uid, mode = (struct.unpack_from("<I", head, offset)[0] for offset in layout.unit_fields)
            if found == kind and not (kind == MONSTER and mode in MONSTER_GONE):
                out[uid] = row
            unit = struct.unpack_from("<Q", head, layout.unit_next)[0]
    return out


def burst_sizes(first_seen: dict[int, float], gap: float = 0.25) -> list[int]:
    """Group units by when each was first seen: ones within `gap` seconds of the previous form a burst. Burst sizes."""
    sizes, last = [], None
    for t in sorted(first_seen.values()):
        if last is None or t - last > gap:
            sizes.append(0)
        sizes[-1] += 1
        last = t
    return sizes


class UnitProbe:
    """Read-only view of one game's client units. Make one with `UnitProbe.for_slot(cfg, n)`; close it (or use `with`)."""

    def __init__(self, *_a, **_k):
        raise TypeError("use UnitProbe.for_slot(cfg, n): attaching to a bare pid could read the user's own game")

    @classmethod
    def for_slot(cls, cfg, n: int, owner: str | None = None, *, layout: UnitLayout | None = None) -> "UnitProbe":
        """Attach to the game running in test slot `n`. Refuses slot 1, a slot the lock of which is not held by
        `owner` (default: MODKIT_RUN), and a slot without a running game; the pid comes from the slot's own processes."""
        import game_slots
        import testing_config as tc
        n = cfg.check_slot_number(n)
        if cfg.is_slot_one(n):
            raise ProbeError(game_slots.SLOT1_MSG)
        owner = owner or tc.env_run()
        info = game_slots.lock_info(cfg, n)
        if not owner or info is None or info.owner != owner:
            raise ProbeError(f"slot {n} is not locked by MODKIT_RUN={owner!r}: "
                             f"python testing/game_slots.py lock {n} <lane>, then MODKIT_RUN=<lane>")
        procs = game_slots.slot_processes(cfg, n)
        if not procs:
            raise ProbeError(f"slot {n} has no running game")
        pid = next((p for p, name in procs if name.lower() == "d2r.exe"), procs[0][0])
        return cls._attach(pid, layout)

    @classmethod
    def _attach(cls, pid: int, layout: UnitLayout | None) -> "UnitProbe":
        """UNSAFE: attaches to any process id with no slot check. Only for_slot (and tests) may call it."""
        self = object.__new__(cls)
        self.layout = layout
        self._open(pid)
        return self

    def __enter__(self) -> "UnitProbe":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def _pick_layout(self, stamp: int) -> None:
        self.layout = self.layout or LAYOUTS.get(stamp)  # None: pick the layout of the running image
        if self.layout is None:
            raise RuntimeError(f"image stamp {stamp:#x} is not one of {[hex(k) for k in LAYOUTS]}")
        self.layout.check_stamp(stamp)

    def _open(self, pid: int) -> None:
        import ctypes
        import ctypes.wintypes as wt
        self.h = None
        self._ct, self._wt = ctypes, wt
        self._k32 = k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
        k32.OpenProcess.restype = wt.HANDLE
        k32.ReadProcessMemory.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t,
                                          ctypes.POINTER(ctypes.c_size_t)]
        k32.ReadProcessMemory.restype = wt.BOOL
        k32.CloseHandle.argtypes = [wt.HANDLE]
        k32.CloseHandle.restype = wt.BOOL
        psapi.EnumProcessModulesEx.argtypes = [wt.HANDLE, ctypes.c_void_p, wt.DWORD, ctypes.POINTER(wt.DWORD), wt.DWORD]
        psapi.EnumProcessModulesEx.restype = wt.BOOL
        self.h = k32.OpenProcess(0x0410, False, pid)  # QUERY_INFORMATION | VM_READ
        if not self.h:
            raise OSError(f"OpenProcess({pid}) failed: {ctypes.get_last_error()}")
        try:
            mods, need = (ctypes.c_void_p * 1)(), wt.DWORD()
            if not psapi.EnumProcessModulesEx(self.h, mods, ctypes.sizeof(mods), ctypes.byref(need), 3):  # LIST_MODULES_ALL
                raise OSError(f"EnumProcessModulesEx failed: {ctypes.get_last_error()}")
            self.base = mods[0]
            stamp = struct.unpack("<I", self.read(self.base + self.u32(self.base + 0x3c) + 8, 4))[0]
            self._pick_layout(stamp)
        except BaseException:
            self.close()
            raise

    def read(self, addr: int, n: int) -> bytes:
        ct = self._ct
        buf, got = ct.create_string_buffer(n), ct.c_size_t()
        if not self._k32.ReadProcessMemory(self.h, ct.c_void_p(addr), buf, n, ct.byref(got)) or got.value != n:
            raise OSError(f"read {addr:#x} failed")
        return buf.raw

    def u32(self, addr: int) -> int:
        return struct.unpack("<I", self.read(addr, 4))[0]

    def units(self, kind: int) -> dict[int, int]:
        """unit id -> class row of every client unit of this type alive now (dead monsters left out)."""
        return walk(self.read, self.base, kind, self.layout)

    def modes(self, kind: int = MONSTER) -> dict[int, tuple[int, int, int, int]]:
        """unit id -> (class row, mode, x, y) of every client unit of this type with a path, dead and dying included
        (mode is unit +0x0c: monmode DT 0, NU 1, WL 2, GH 3, A1 4 ...; x, y in subtiles). Players: `modes(PLAYER)`."""
        out = {}
        unit_size = max(max(self.layout.unit_fields) + 4, self.layout.unit_next + 8)
        table = self.read(table_address(self.base, kind, self.layout), BUCKETS * 8)
        for unit in struct.unpack(f"<{BUCKETS}Q", table):
            for _ in range(MAX_LIST):
                if not unit:
                    break
                try:
                    head = self.read(unit, unit_size)
                    found, row, uid, mode = (struct.unpack_from("<I", head, o)[0] for o in self.layout.unit_fields)
                    path = struct.unpack_from("<Q", self.read(unit + UNIT_PATH, 8))[0]
                    if found == kind and path:
                        p = self.read(path, 8)
                        out[uid] = (row, mode, struct.unpack_from("<H", p, 2)[0], struct.unpack_from("<H", p, 6)[0])
                except OSError:
                    break
                unit = struct.unpack_from("<Q", head, self.layout.unit_next)[0]
        return out

    def positions(self, kind: int = MISSILE) -> dict[int, tuple[int, int, int]]:
        """unit id -> (class row, x, y) in subtiles (the dynamic path: unit +0x38, x +0x2, y +0x6) of every client
        unit of this type alive now, for the moving types (players, monsters, missiles)."""
        return {uid: (row, x, y) for uid, (row, _mode, x, y) in self.modes(kind).items()}

    def missiles(self) -> dict[int, int]:
        """unit id -> missiles.txt row of every client missile alive now."""
        return self.units(MISSILE)

    def close(self) -> None:
        if self.h:
            self._k32.CloseHandle(self.h)
            self.h = None


def bursts(probe, row: int, seconds: float, gap: float = 0.25, clock: Callable[[], float] = time.monotonic,
           sleep: Callable[[float], None] = time.sleep) -> list[int]:
    """Watch `seconds`; missiles of `row` first seen within `gap` of each other form one burst. Burst sizes.
    `clock` and `sleep` are injectable so a test needs no real time."""
    seen: dict[int, float] = {}
    end = clock() + seconds
    while clock() < end:
        now = clock()
        for uid, r in probe.missiles().items():
            if r == row and uid not in seen:
                seen[uid] = now
        sleep(0.005)
    return burst_sizes(seen, gap)


MODE_NAMES = {0: "DT", 1: "NU", 2: "WL", 3: "GH", 4: "A1", 5: "A2", 6: "BL", 7: "SC", 8: "S1", 9: "S2", 10: "S3", 11: "S4",
              12: "DD", 13: "KB", 14: "SQ", 15: "RN"}  # monmode.txt order


def aim(me: tuple[int, int], mon: tuple[int, int], size: tuple[int, int] = (1920, 1080)) -> tuple[float, float]:
    """Window fractions to click on a monster at subtiles `mon` when the player is at `me`. Measured on a 1920x1080
    window (D2R 3.4, build 95032, 2026-12-08): the player stands near (0.5, 0.43); one subtile is 28 px across and
    14 px down the iso axes; the click aims 20 px above the monster's feet."""
    dx, dy = mon[0] - me[0], mon[1] - me[1]
    return (960 + (dx - dy) * 28) / size[0], (465 + (dx + dy) * 14 - 20) / size[1]


def mode_changes(probe, seconds: float, radius: int = 30, kind: int = MONSTER, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep, emit: Callable[[str], None] = print,
                 hit: Callable[[float, float], None] | None = None, hit_every: float = 0.8) -> list[tuple]:
    """Poll for `seconds`; log every mode change (and first sight) of the units within `radius` subtiles of the first
    player, as `t=0.12 id=5 row=3 NU->GH (x,y)`. Returns the (t, uid, row, old, new) list.
    `hit(fx, fy)`, when given, is called every `hit_every` seconds with the click point of the nearest living unit."""
    log, last, t0, next_hit = [], {}, clock(), 0.0
    while clock() - t0 < seconds:
        me = next((v for v in probe.modes(PLAYER).values() if v[2] or v[3]), None)  # stale rows sit at 0,0
        units = probe.modes(kind)
        if hit and me and clock() - t0 >= next_hit:
            alive = [(max(abs(x - me[2]), abs(y - me[3])), x, y) for _r, m, x, y in units.values() if m not in MONSTER_GONE]
            if alive:
                _d, x, y = min(alive)
                hit(*aim(me[2:], (x, y)))
                next_hit = clock() - t0 + hit_every
        for uid, (row, mode, x, y) in units.items():
            if me and max(abs(x - me[2]), abs(y - me[3])) > radius:
                continue
            old = last.get(uid)
            if old != mode:
                last[uid] = mode
                t = clock() - t0
                log.append((t, uid, row, old, mode))
                emit(f"t={t:.2f} id={uid} row={row} {MODE_NAMES.get(old, old if old is not None else 'new')}->"
                     f"{MODE_NAMES.get(mode, mode)} ({x},{y})")
        sleep(0.005)
    return log


def main(argv: list[str] | None = None) -> int:
    import argparse
    import testing_config as tc
    ap = argparse.ArgumentParser(description="Log mode changes of units near the player in a locked slot (read-only).")
    ap.add_argument("--slot", type=int, default=tc.env_slot())
    ap.add_argument("--seconds", type=float, default=30)
    ap.add_argument("--radius", type=int, default=30, help="subtiles around the player")
    ap.add_argument("--hit", action="store_true", help="also shift-click the nearest living monster every 0.8 s")
    a = ap.parse_args(argv)
    cfg, hit = tc.load(), None
    if a.hit:
        import game_ctl
        g = game_ctl.Game(cfg, a.slot, log=lambda *_: None)
        hit = lambda fx, fy: g.click(fx, fy, "left", mods=("shift",))  # noqa: E731
    with UnitProbe.for_slot(cfg, a.slot) as probe:
        mode_changes(probe, a.seconds, a.radius, hit=hit)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
