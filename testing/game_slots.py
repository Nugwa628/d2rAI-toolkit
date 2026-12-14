#!/usr/bin/env python
"""Game slots: separate copies of the game install, one per test run, with a queue lock per slot.

Slot 1 is YOUR OWN game (game.install_dir). These tools never write to it, never start it and never lock it.
Slots 2..game.slot_count are copies in game.slots_dir. See docs/testing.md.

  python testing/game_slots.py [--config F] status
  python testing/game_slots.py list
  python testing/game_slots.py setup [N ...] [--link] [--dry-run]      (alias: sync)
  python testing/game_slots.py [--slots-file F] lock N|any [OWNER] [--project NAME] [--wait SECONDS]
  python testing/game_slots.py unlock N [OWNER] [--force]

`status` shows each lock's age. `unlock` refuses a lock younger than 30 min or whose owner process still runs, unless
OWNER is your own MODKIT_RUN (you free your own lock) or --force is given.

Environment: MODKIT_RUN is the default OWNER, MODKIT_SLOT the default N. A lock is a folder
<runs.dir>/game.lock.N holding owner.txt: `<owner> pid=<pid> <time>`. A lock whose pid is dead is stale and is
replaced. pid=0 marks a manual lock (made by `lock`): it lasts until `unlock`.

A slot table (`~/.d2r-modkit/slots.toml`, see slot_registry.py) says which project owns which slot. When it exists,
`lock` refuses a slot another project owns, or any owned slot when no project is given (--project / MODKIT_PROJECT);
`lock any` takes only slots the project owns, else unowned ones.

Shared seats: when <seats.dir>/budget.json exists ({"max_games": N}), every slot lock also takes one of N
machine-wide seats (game.seat.K), so several projects on one PC never run more games together than the PC can hold.
See docs/testing.md "Shared seats".

Exit codes: 0 ok, 1 the lock is held by somebody else, 2 bad usage / config / refused (slot 1, or another project's slot).
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import shutil
import sys
import time
import uuid
from dataclasses import dataclass

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "release"))
from publish_release import exe_version  # noqa: E402
import slot_registry as sr  # noqa: E402
import testing_config as tc  # noqa: E402

SLOT_WINHTTP_DLL = "winhttp.dll"
SLOT1_MSG = ("slot 1 is the user's own game: these tools never write to it, start it or lock it "
             "(use a slot from 2 to game.slot_count)")


class SlotError(Exception):
    """A refused or impossible slot operation."""


# ---------------------------------------------------------------- processes (Windows only; elsewhere: none)


def pid_alive(pid: int) -> bool:
    if pid is None or pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        import ctypes.wintypes as wt
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = ctypes.c_void_p
        k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
        k32.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(wt.DWORD)]
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ctypes.get_last_error() == 5  # access denied: it exists
        try:
            code = wt.DWORD()
            k32.GetExitCodeProcess(h, ctypes.byref(code))
            return code.value == 259  # STILL_ACTIVE
        finally:
            k32.CloseHandle(h)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def wine_image_path(argv0: str, environ: dict) -> str:
    """The Linux path of a Wine process's program. A Wine process's argv[0] is its Windows image path
    (`D:\\Game\\D2RLoader-s2.exe`); the drive letter maps through `<WINEPREFIX>/dosdevices/<x>:`. "" when argv[0] is not
    a Windows path or the prefix is unknown."""
    import re
    m = re.match(r"^([A-Za-z]):[\\/](.*)$", argv0 or "")
    pfx = environ.get("WINEPREFIX") or ""
    if not m or not pfx:
        return ""
    drive = os.path.join(pfx, "dosdevices", m.group(1).lower() + ":")
    try:
        root = os.path.realpath(drive)
    except OSError:
        return ""
    return os.path.join(root, *[p for p in re.split(r"[\\/]", m.group(2)) if p])


def _linux_processes(names: tuple[str, ...] | None, proc: str = "/proc", match=None) -> list[tuple[int, str, str]]:
    """Wine processes from /proc: (pid, exe name, Linux path of the program). Programs of every Wine prefix are seen;
    the caller matches the path to a slot folder. Processes we may not read are skipped."""
    out = []
    try:
        entries = os.listdir(proc)
    except OSError:
        return out
    for e in entries:
        if not e.isdigit():
            continue
        try:
            with open(os.path.join(proc, e, "cmdline"), "rb") as f:
                argv0 = f.read().split(b"\0", 1)[0].decode("utf-8", "replace")
            with open(os.path.join(proc, e, "environ"), "rb") as f:
                env = dict(kv.split("=", 1) for kv in f.read().decode("utf-8", "replace").split("\0") if "=" in kv)
        except OSError:
            continue
        name = argv0.replace("\\", "/").rsplit("/", 1)[-1]
        if not ((names is None and match is None) or (names is not None and name.lower() in names)
                or (match and match(name))):
            continue
        path = wine_image_path(argv0, env)
        if path:
            out.append((int(e), name, path))
    return out


def processes(names: tuple[str, ...] | None = None, match=None) -> list[tuple[int, str, str]]:
    """[(pid, exe name, full image path)] of processes with these image names (lower case), or whose name
    match(name) accepts. Windows: every process.
    Linux: Wine / Proton processes, with the Linux path of their program (wine_image_path). Elsewhere: none."""
    if sys.platform.startswith("linux"):
        return _linux_processes(names, match=match)
    if os.name != "nt":
        return []
    import ctypes
    import ctypes.wintypes as wt

    class PE(ctypes.Structure):
        _fields_ = [("dwSize", wt.DWORD), ("cntUsage", wt.DWORD), ("th32ProcessID", wt.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wt.DWORD), ("cntThreads", wt.DWORD),
                    ("th32ParentProcessID", wt.DWORD), ("pcPriClassBase", wt.LONG), ("dwFlags", wt.DWORD),
                    ("szExeFile", ctypes.c_wchar * 260)]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
    k32.CreateToolhelp32Snapshot.argtypes = [wt.DWORD, wt.DWORD]
    k32.Process32FirstW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    k32.Process32NextW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    k32.OpenProcess.restype = ctypes.c_void_p
    k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    k32.QueryFullProcessImageNameW.argtypes = [ctypes.c_void_p, wt.DWORD, ctypes.c_wchar_p, ctypes.POINTER(wt.DWORD)]

    def image_path(pid: int) -> str:
        h = k32.OpenProcess(0x1000, False, pid)
        if not h:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(1024)
            n = wt.DWORD(1024)
            k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n))
            return buf.value
        finally:
            k32.CloseHandle(h)

    out = []
    snap = k32.CreateToolhelp32Snapshot(2, 0)
    pe = PE()
    pe.dwSize = ctypes.sizeof(PE)
    ok = k32.Process32FirstW(snap, ctypes.byref(pe))
    while ok:
        nm = pe.szExeFile
        if (names is None and match is None) or (names is not None and nm.lower() in names) or (match and match(nm)):
            out.append((pe.th32ProcessID, pe.szExeFile, image_path(pe.th32ProcessID)))
        ok = k32.Process32NextW(snap, ctypes.byref(pe))
    k32.CloseHandle(snap)
    return out


def under(path: str, folder: str) -> bool:
    # realpath: Windows reports a process image by its resolved path, so a slots folder that is a link must match
    p = os.path.normcase(os.path.realpath(path))
    f = os.path.normcase(os.path.realpath(folder)).rstrip("\\/")
    return p.startswith(f + os.sep)


def slot_processes(cfg: tc.Config, n: int) -> list[tuple[int, str]]:
    """(pid, name) of the loader / game processes whose image lives in slot N's folder. Never matches by name
    alone: another slot's game has the same image name."""
    game = cfg.slot_dir(n)
    found = processes(match=lambda nm: cfg.is_process_name(n, nm))
    return [(pid, nm) for pid, nm, path in found if path and under(path, game)]


def matched_names(cfg: tc.Config, n: int) -> list[str]:
    """The image names slot N's processes are matched by (shown by `status`)."""
    g = cfg["game"]
    names = [cfg.loader_name(n)] + ([cfg.process_pattern(n)] if cfg.process_pattern(n) else [])
    return names + [x for x in (g["loader_exe"], g["game_exe"]) if x not in names]


# ---------------------------------------------------------------- window title from the lock owner


def issue_number(owner: str | None) -> str | None:
    """The issue number in a lock owner such as agent-492-uberdiab: its first all-digit part (parts split at
    `-`, `_`, `.`), or None. The default owner run-<pid> of game_ctl has no issue."""
    import re
    parts = re.split(r"[-_.]", owner or "")
    if parts[0] == "run":
        return None
    return next((p for p in parts if p.isdigit() and len(p) <= 6), None)


def slot_tag(n: int, owner: str | None) -> str:
    """`[S8 #492 agent-492-uberdiab]`: put in front of a slot game's window title so the taskbar and alt-tab show
    whose game it is. No owner: `[S8]`."""
    if not owner:
        return f"[S{int(n)}]"
    num = issue_number(owner)
    return f"[S{int(n)} {'#' + num + ' ' if num else ''}{owner}]"


def strip_slot_tag(title: str) -> str:
    """The game's own title, without a slot tag in front."""
    import re
    return re.sub(r"^\[S[0-9]+(?: [^\]]*)?\] ", "", title, count=1)


def tagged_title(title: str, n: int, owner: str | None) -> str:
    """TITLE with slot N's tag for OWNER in front (an old tag is replaced)."""
    return f"{slot_tag(n, owner)} {strip_slot_tag(title)}"


# ---------------------------------------------------------------- owner text and lock files


def format_owner(owner: str, pid: int, when: datetime.datetime | None = None) -> str:
    return f"{owner} pid={pid} {(when or datetime.datetime.now()):%Y-%m-%d %H:%M:%S}"


def parse_owner(txt: str | None) -> tuple[str | None, int | None, str | None]:
    """`<owner> pid=<pid> <time>` -> (owner, pid, time). Missing parts are None."""
    parts = (txt or "").split()
    if not parts:
        return None, None, None
    owner, pid, rest = parts[0], None, []
    for p in parts[1:]:
        if pid is None and p.startswith("pid="):
            try:
                pid = int(p[4:])
                continue
            except ValueError:
                pass
        rest.append(p)
    return owner, pid, (" ".join(rest) or None)


def valid_owner(s: str) -> bool:
    import re
    return bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", s or ""))


@dataclass
class LockInfo:
    path: str
    text: str | None  # None: the folder has no readable owner.txt (made by hand, or being written right now)

    @property
    def owner(self) -> str | None:
        return parse_owner(self.text)[0]

    @property
    def pid(self) -> int | None:
        return parse_owner(self.text)[1]

    @property
    def when(self) -> str | None:
        return parse_owner(self.text)[2]

    @property
    def manual(self) -> bool:
        return self.pid == 0

    def describe(self) -> str:
        return self.text if self.text else "someone (lock folder without owner.txt)"


def lock_info(cfg: tc.Config, n: int) -> LockInfo | None:
    """None when the slot is free."""
    p = cfg.lock_path(n)
    if not os.path.isdir(p):
        return None
    try:
        with open(os.path.join(p, "owner.txt"), encoding="utf-8") as f:
            txt = f.read().strip() or None
    except OSError:
        txt = None
    return LockInfo(p, txt)


def holds_lock(cfg: tc.Config, n: int, owner: str | None) -> str | None:
    """None when `owner` holds slot n's lock, else why it does not (free, or held by someone else). Slot 1 never."""
    if cfg.is_slot_one(n):
        return SLOT1_MSG
    info = lock_info(cfg, n)
    if info is None:
        return f"slot {n} is not locked: lock it first (game_slots.py lock {n} <owner>)"
    if not owner or info.owner != owner:
        return f"slot {n} is locked by {info.owner or 'an unnamed owner'}, not by {owner or 'this run (set MODKIT_RUN or --owner)'}"
    return None


MIN_UNLOCK_AGE = datetime.timedelta(minutes=30)


def lock_age(info: LockInfo, now: datetime.datetime | None = None) -> datetime.timedelta | None:
    """How long the lock has been held, from the local time in owner.txt. None when it cannot be read."""
    when = info.when
    if not when:  # unreadable time fails open: only the pid rule then guards the lock
        return None
    try:
        t = datetime.datetime.strptime(when[:19], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None
    return max((now or datetime.datetime.now()) - t, datetime.timedelta(0))


def format_age(age: datetime.timedelta) -> str:
    mins = int(age.total_seconds() // 60)
    if mins < 1:
        return "<1 min"
    if mins < 60:
        return f"{mins} min"
    h, m = divmod(mins, 60)
    if h < 24:
        return f"{h} h {m} min"
    d, h = divmod(h, 24)
    return f"{d} d {h} h"


def unlock_refusal(info: LockInfo, caller: str | None, now: datetime.datetime | None = None, alive=None) -> str | None:
    """Why `unlock` must not free this lock (None: it may). The owner freeing its own lock (caller == the lock's
    owner, i.e. MODKIT_RUN) always passes; anybody else needs the lock to be 30 min old and its process gone."""
    if info.owner is not None and info.owner == caller:
        return None
    alive = alive or pid_alive
    age = lock_age(info, now)
    why = []
    if age is not None and age < MIN_UNLOCK_AGE:
        why.append(f"held only {format_age(age)} (under {int(MIN_UNLOCK_AGE.total_seconds() // 60)} min)")
    if info.pid and alive(info.pid):
        why.append(f"its process {info.pid} is still running")
    if not why:
        return None
    return f"slot lock of {info.owner or 'someone'} not freed: {'; '.join(why)}. If this is your own lock, run with MODKIT_RUN=<owner>; else --force only if it is really finished"


def is_stale(info: LockInfo, alive=None) -> bool:
    """True when the owner's pid is known, is not 0 (manual) and no longer runs."""
    alive = alive or pid_alive
    return info.pid is not None and info.pid != 0 and not alive(info.pid)


def _remove_lock(path: str) -> None:
    """Rename first (atomic), then delete: two tools clearing the same stale lock cannot both win."""
    tmp = f"{path}.gone-{uuid.uuid4().hex[:8]}"
    try:
        os.rename(path, tmp)
    except OSError:
        return
    shutil.rmtree(tmp, ignore_errors=True)

# ---------------------------------------------------------------- shared seats (a machine-wide game budget)
#
# Several projects can share one PC, and the PC (VRAM first) holds only so many games. The budget lives in a folder
# every project points at (seats.dir):
#   budget.json           {"max_games": N, ...}: how many games may run at once, all projects together
#   game.seat.K/          K = 1..N, taken with mkdir like a lock; owner.txt `<owner> pid=<pid> <time> slot=<n>`
#   game.want.<project>/  a project waiting for seats; owner.txt `<project> pid=<pid> <time> count=<c>`
# Order: seat first, then the slot lock; a failure between gives the seat back. Release: lock first, then seat.
# Stale: pid gone (pid 0 = taken by hand, never stale). Without budget.json nothing changes.


def budget(cfg: tc.Config) -> int | None:
    """max_games of <seats.dir>/budget.json, or None when there is no budget (no seats are taken)."""
    try:
        with open(os.path.join(cfg.seats_dir, "budget.json"), encoding="utf-8") as f:
            m = int(json.load(f)["max_games"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return max(m, 0)


def seat_path(cfg: tc.Config, k: int) -> str:
    return os.path.join(cfg.seats_dir, f"game.seat.{int(k)}")


def _read_owner(path: str) -> str | None:
    try:
        with open(os.path.join(path, "owner.txt"), encoding="utf-8") as f:
            return f.read().strip() or None
    except OSError:
        return None


def _field(txt: str | None, key: str) -> str | None:
    for p in (txt or "").split()[1:]:
        if p.startswith(key + "="):
            return p[len(key) + 1:]
    return None


def _entry_stale(txt: str | None, alive=None) -> bool:
    """A seat or want without owner.txt was made by hand: held. pid 0: by hand, never stale."""
    if not txt:
        return False
    pid = parse_owner(txt)[1]
    return pid is not None and pid != 0 and not (alive or pid_alive)(pid)


def seats(cfg: tc.Config) -> list[tuple[int, str | None]]:
    """[(K, owner text or None)] of every game.seat.K folder (also K above the budget)."""
    try:
        names = os.listdir(cfg.seats_dir)
    except OSError:
        return []
    out = []
    for nm in names:
        k = nm[len("game.seat."):] if nm.startswith("game.seat.") else ""
        if k.isdigit() and os.path.isdir(os.path.join(cfg.seats_dir, nm)):
            out.append((int(k), _read_owner(os.path.join(cfg.seats_dir, nm))))
    return sorted(out)


def our_seat(cfg: tc.Config, n: int, owner: str) -> int | None:
    for k, txt in seats(cfg):
        if txt and parse_owner(txt)[0] == owner and _field(txt, "slot") == str(n):
            return k
    return None


def _write_owner(path: str, text: str) -> None:
    tmp = os.path.join(path, f"owner.txt.{uuid.uuid4().hex[:8]}")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, os.path.join(path, "owner.txt"))


def wanted_by_others(cfg: tc.Config, alive=None) -> tuple[int, list[str]]:
    """Seats other projects are waiting for: the sum of count=C (capped at seats.want_cap) over every live
    game.want.<project> that seats.yield_to names ("*": every project but ours)."""
    sc = cfg["seats"]
    ours, yield_to, cap = sc.get("project") or "", list(sc.get("yield_to") or []), int(sc.get("want_cap") or 2)
    try:
        names = os.listdir(cfg.seats_dir)
    except OSError:
        return 0, []
    total, notes = 0, []
    for nm in sorted(names):
        if not nm.startswith("game.want."):
            continue
        proj = nm[len("game.want."):]
        if not proj or proj == ours or not ("*" in yield_to or proj in yield_to):
            continue
        txt = _read_owner(os.path.join(cfg.seats_dir, nm))
        if _entry_stale(txt, alive):
            continue
        try:
            c = int(_field(txt, "count") or 1)
        except ValueError:
            c = 1
        c = max(1, min(c, cap))
        total += c
        notes.append(f"{proj} wants {c}")
    return total, notes


def publish_want(cfg: tc.Config, count: int, pid: int | None = None) -> str | None:
    """Write game.want.<seats.project> (count seats). Returns its path, or None when seats.project is empty."""
    proj = cfg["seats"].get("project") or ""
    if not proj or not valid_owner(proj):
        return None
    path = os.path.join(cfg.seats_dir, f"game.want.{proj}")
    os.makedirs(path, exist_ok=True)
    _write_owner(path, f"{format_owner(proj, os.getpid() if pid is None else pid)} count={int(count)}")
    return path


def withdraw_want(cfg: tc.Config) -> None:
    proj = cfg["seats"].get("project") or ""
    if proj and valid_owner(proj):
        shutil.rmtree(os.path.join(cfg.seats_dir, f"game.want.{proj}"), ignore_errors=True)


def take_seat(cfg: tc.Config, n: int, owner: str, pid: int, alive=None) -> tuple[int | None, str]:
    """One try at a free seat for slot N. Returns (K, message); K 0 = no budget (nothing taken), None = no seat.
    A stale seat is replaced. While another project waits (wanted_by_others), take no seat that would leave it fewer
    free seats than it wants: running games are never stopped, so the waiter gets in when the next one ends."""
    m = budget(cfg)
    if m is None:
        return 0, "no budget.json"
    k = our_seat(cfg, n, owner)
    if k is not None:
        return k, f"seat {k} already ours"
    held = {k: txt for k, txt in seats(cfg)}
    free = [k for k in range(1, m + 1) if k not in held or (held[k] and _entry_stale(held[k], alive))]
    want, notes = wanted_by_others(cfg, alive)
    if want and len(free) - 1 < want:
        return None, f"yielding to {', '.join(notes)} ({len(free)} of {m} seats free)"
    os.makedirs(cfg.seats_dir, exist_ok=True)
    for k in free:
        p = seat_path(cfg, k)
        if os.path.isdir(p):
            _remove_lock(p)  # stale
        try:
            os.mkdir(p)
        except FileExistsError:
            continue  # taken just now by someone else
        _write_owner(p, f"{format_owner(owner, pid)} slot={n}")
        return k, f"seat {k} of {m}"
    who = "; ".join(f"seat {k}: {held.get(k) or 'by hand'}" for k in range(1, m + 1))
    return None, f"no free seat (max_games {m}): {who}"


def release_seat(cfg: tc.Config, n: int, owner: str | None) -> None:
    """Remove the seat(s) held for slot N by `owner` (None: by anyone)."""
    for k, txt in seats(cfg):
        if _field(txt, "slot") == str(n) and (owner is None or parse_owner(txt)[0] == owner):
            _remove_lock(seat_path(cfg, k))


def acquire(cfg: tc.Config, n: int, owner: str, pid: int | None = None, alive=None,
            registry: sr.SlotRegistry | None = None, project: str | None = None) -> tuple[bool, str]:
    """Take the lock of slot N. Returns (ok, message).

    Slot 1 is refused. A stale lock (its pid is dead) is replaced. pid=0 makes a manual lock that is never stale.
    Asking again with the same owner succeeds ("already ours"). With a slot table (registry), a slot owned by another
    project than `project` is refused. With a budget.json the seat comes first (take_seat) and is given back when
    the lock cannot be taken."""
    n = cfg.check_slot_number(n)
    if cfg.is_slot_one(n):
        return False, SLOT1_MSG
    if registry is not None:
        why = registry.refusal(n, project)
        if why:
            return False, why
    if not valid_owner(owner):
        return False, f"bad owner name {owner!r}: use letters, digits, dot, dash, underscore"
    pid = os.getpid() if pid is None else pid
    info = lock_info(cfg, n)
    if info is not None and info.owner == owner:
        return True, f"slot {n} already locked by {owner}"
    if info is not None and not (info.text and is_stale(info, alive)):
        return False, f"slot {n} held by {info.describe()}"
    k, seat_msg = take_seat(cfg, n, owner, pid, alive)
    if k is None:
        return False, f"slot {n}: {seat_msg}"
    note = f" ({seat_msg})" if k else ""
    if info is not None:  # stale: the dead owner's seat goes with its lock
        release_seat(cfg, n, info.owner)
        _remove_lock(info.path)
    os.makedirs(cfg.runs_dir, exist_ok=True)
    path = cfg.lock_path(n)
    try:
        os.mkdir(path)
    except FileExistsError:
        if k:
            release_seat(cfg, n, owner)
        return False, f"slot {n} was taken just now by someone else"
    with open(os.path.join(path, "owner.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write(format_owner(owner, pid))
    return True, f"slot {n} locked by {owner}{note}"


def release(cfg: tc.Config, n: int, owner: str | None = None, manual: bool = False, force: bool = False
            ) -> tuple[bool, str]:
    """Remove the lock of slot N.

    owner given: only a lock of that owner goes. A manual (pid=0) lock stays unless manual=True: a lane holds
    its slot for a whole session and the runs inside it must not free it. `unlock` passes manual=True.
    owner None: needs force=True (clears whatever is there, for stale locks of finished lanes)."""
    n = cfg.check_slot_number(n)
    if cfg.is_slot_one(n):
        return False, SLOT1_MSG
    info = lock_info(cfg, n)
    if info is None:
        if owner is not None:
            release_seat(cfg, n, owner)  # a seat left by a failure between the two steps
        return True, f"slot {n} is free"
    if owner is None:
        if not force:
            return False, "give the OWNER of the lock (or --force to clear any lock)"
    elif info.owner != owner:
        return False, f"slot {n} is held by {info.describe()}, not by {owner}"
    elif info.manual and not manual:
        return True, f"slot {n}: session lock of {owner} kept until `unlock`"
    _remove_lock(info.path)  # the lock first, then its seat
    release_seat(cfg, n, info.owner if owner is None else owner)
    return True, f"slot {n} unlocked"


def ensure_lock(cfg: tc.Config, n: int, owner: str, alive=None, registry: sr.SlotRegistry | None = None,
                project: str | None = None) -> tuple[bool, str, bool]:
    """For tools that run a game: (ok, message, taken). taken is True when this call made the lock.
    Without a lock the call takes a manual (pid=0) session lock: a short-lived command must not leave a lock that
    looks stale the moment the command ends. Only `unlock` removes it, so a game started this way keeps its slot."""
    info = lock_info(cfg, n)
    if info is not None and info.owner == owner:
        return True, f"slot {n} locked by {owner}", False
    ok, msg = acquire(cfg, n, owner, pid=0, alive=alive, registry=registry, project=project)
    if ok:
        msg += f" (manual lock: run `MODKIT_RUN={owner} unlock {n} {owner}` when you are done)"
    return ok, msg, ok


def acquire_wait(*args, **kwargs) -> tuple[bool, str, int | None]:
    """acquire_wait_ex without the refusal flag: (ok, message, slot)."""
    ok, msg, slot, _ = acquire_wait_ex(*args, **kwargs)
    return ok, msg, slot


def acquire_wait_ex(cfg: tc.Config, n: int | str, owner: str, wait_s: float = 0, poll_s: float = 5.0,
                    sleep=time.sleep, clock=time.monotonic, out=print, pid: int | None = None,
                    registry: sr.SlotRegistry | None = None, project: str | None = None, want: int = 0
                    ) -> tuple[bool, str, int | None, bool]:
    """Like acquire, but queues: while the slot is held, say who holds it and poll until wait_s ran out.
    n may be "any": the first free slot from 2 to slot_count; with a slot table (registry) only the slots `project`
    owns, then the unowned ones. Returns (ok, message, slot, refused); refused is True when the slot table (or
    slot 1) said no, which is final and never queued.
    The wait is at least seats.wait. want > 0 publishes game.want.<seats.project> (count=want) while this call waits
    for a seat, so projects that yield make room; it is removed when the call ends."""
    wait_s = max(wait_s, float(cfg["seats"].get("wait") or 0))
    deadline = clock() + wait_s
    try:
        return _acquire_wait(cfg, n, owner, deadline, poll_s, sleep, clock, out, pid, registry, project, want)
    finally:
        if want:
            withdraw_want(cfg)


def _acquire_wait(cfg, n, owner, deadline, poll_s, sleep, clock, out, pid, registry, project, want):
    published = False
    while True:
        slots = list(range(2, cfg.slot_count + 1)) if n == "any" else [cfg.check_slot_number(n)]
        if not slots:
            return False, "there is no slot besides slot 1 (game.slot_count)", None, True
        if n == "any" and registry is not None:
            slots = registry.candidates(slots, project)
            if not slots:
                return False, (f"every slot is owned by another project in the slot table ({registry.source}); "
                               f"project {project or '(none given: --project or MODKIT_PROJECT)'} owns none"), None, True
        msg = ""
        for s in slots:
            ok, msg = acquire(cfg, s, owner, pid=pid, registry=registry, project=project)
            if not ok and registry is not None and registry.refusal(s, project):
                return False, msg, None, True  # not queued: waiting never makes another project's slot ours
            if ok:
                return True, msg, s, False
            if cfg.is_slot_one(s):
                return False, msg, None, True
        if want and not published and "seat" in msg and budget(cfg):
            published = bool(publish_want(cfg, want))
        left = deadline - clock()
        if left <= 0:
            return False, msg if n != "any" else "every slot is held:\n" + "\n".join(
                f"  slot {s}: {(lock_info(cfg, s) or LockInfo('', 'free')).describe()}" for s in slots), None, False
        out(f"{msg}; waiting (about {int(left)} s left)")
        sleep(min(poll_s, max(left, 0.0)))


# ---------------------------------------------------------------- slot setup


def is_within(path: str, folder: str) -> bool:
    p = os.path.normcase(os.path.abspath(path))
    f = os.path.normcase(os.path.abspath(folder))
    return p == f or p.startswith(f.rstrip("\\/") + os.sep)


def overlaps(a: str, b: str) -> bool:
    """One folder is inside the other, as written or after links and junctions are followed."""
    ra, rb = os.path.realpath(a), os.path.realpath(b)
    return is_within(a, b) or is_within(b, a) or is_within(ra, rb) or is_within(rb, ra)


def guard_writable(cfg: tc.Config, n: int) -> str:
    """The folder of slot N, after refusing slot 1 and any slot folder that touches the user's install."""
    n = cfg.check_slot_number(n)
    if cfg.is_slot_one(n):
        raise SlotError(SLOT1_MSG)
    dst = cfg.slot_dir(n)
    if overlaps(dst, cfg.install_dir):
        raise SlotError(f"slot {n} folder {dst} overlaps the user's install {cfg.install_dir}")
    for m in range(2, cfg.slot_count + 1):  # two slots in one folder: one lock would not keep the other's lane out
        try:
            other = cfg.slot_dir(m)
        except tc.ConfigError:
            continue
        if m != n and overlaps(dst, other):
            raise SlotError(f"slot {n} folder {dst} overlaps slot {m}'s folder {other}")
    return dst


def _needs_copy(src: str, dst: str) -> bool:
    try:
        a, b = os.stat(src), os.stat(dst)
    except OSError:
        return True
    return a.st_size != b.st_size or abs(a.st_mtime - b.st_mtime) > 2


def copy_install(cfg: tc.Config, n: int, link: bool | None = None, dry_run: bool = False, out=None) -> dict:
    """Copy (or sync) the user's install into slot N's folder. Never writes into slot 1.
    Only changed files are copied. With hardlinks, files under game.link_dirs share their bytes with slot 1:
    they are read-only game data and nothing may edit them in place. Under game.link_dirs the slot mirrors slot 1:
    a file slot 1 no longer has is removed from the slot (a game patch drops old CASC .idx and data.NNN files, and
    a left-over newer-numbered .idx makes D2R fail with "needs repair"). Nothing else in the slot is deleted."""
    dst_root = guard_writable(cfg, n)
    src_root = cfg.install_dir
    if not os.path.isdir(src_root):
        raise SlotError(f"game.install_dir {src_root} does not exist")
    g = cfg["game"]
    use_link = (g["copy_mode"] == "hardlink") if link is None else link
    # a top-level name ("Logs") or a path below it ("d2rloader/plugins")
    skip = {x.replace("\\", "/").strip("/").lower() for x in g["exclude"]}
    # A game-local WinHTTP shim can overwrite Blizzard's verification cache for the Windows user.
    skip.add(SLOT_WINHTTP_DLL)
    link_dirs = {x.lower() for x in g["link_dirs"]}
    if g["mods_policy"] == "skip":
        skip.add("mods")
    # the slot's own loader config is set up once and then belongs to the slot: a sync does not overwrite it
    keep = {os.path.normpath(cfg["loader"]["config_file"])}
    stats = {"copied": 0, "linked": 0, "same": 0, "bytes": 0, "removed": 0}
    for root, dirs, files in os.walk(src_root):
        rel = os.path.relpath(root, src_root)
        top = "" if rel == "." else rel.split(os.sep)[0].lower()
        relp = "" if rel == "." else rel.replace(os.sep, "/").lower() + "/"
        dirs[:] = [d for d in dirs if relp + d.lower() not in skip]
        files = [f for f in files if relp + f.lower() not in skip]
        droot = dst_root if rel == "." else os.path.join(dst_root, rel)
        if not dry_run:
            os.makedirs(droot, exist_ok=True)
        if top in link_dirs and os.path.isdir(droot):
            have = {f.lower() for f in files}
            for f in os.listdir(droot):
                d = os.path.join(droot, f)
                if f.lower() in have or not os.path.isfile(d):
                    continue
                if out:
                    out("remove " + os.path.relpath(d, dst_root))
                stats["removed"] += 1
                if not dry_run:
                    os.chmod(d, 0o666)
                    os.unlink(d)  # removes only the slot's own name; slot 1 has no file by this name
        for f in files:
            s, d = os.path.join(root, f), os.path.join(droot, f)
            if os.path.exists(d) and os.path.samefile(s, d):
                stats["same"] += 1
                continue
            if not _needs_copy(s, d) or (os.path.exists(d) and os.path.relpath(s, src_root) in keep):
                stats["same"] += 1
                continue
            hard = use_link and top in link_dirs
            if out:
                out(("link " if hard else "copy ") + os.path.relpath(s, src_root))
            if dry_run:
                stats["linked" if hard else "copied"] += 1
                continue
            if os.path.exists(d):
                os.chmod(d, 0o666)
                os.unlink(d)  # never write through a link into slot 1's bytes
            if hard:
                try:
                    os.link(s, d)
                    stats["linked"] += 1
                    continue
                except OSError:
                    pass  # another drive, or no link support: copy
            shutil.copy2(s, d)
            stats["copied"] += 1
            stats["bytes"] += os.path.getsize(d)
    return stats


def loader_version(exe: str) -> str:
    """x.y.z from the version resource of D2RLoader.exe, or "" when it has none or cannot be read."""
    try:
        return exe_version(exe)
    except OSError:
        return ""


def restore_plugin_dlls(cfg: tc.Config, n: int, out=print) -> list[str]:
    """Slot sync never copies d2rloader/plugins and a mod install does not bring the test harness, so a slot can
    lack a plugin DLL game checks need (#306). Copy each missing mod.plugin_dlls from the newest build found in
    mod.plugin_sources. Without plugin_sources only warn; raise SlotError when sources are set and none holds the
    DLL, or the copy fails. A DLL already in the slot is never replaced."""
    got = []
    for dll in cfg["mod"]["plugin_dlls"]:
        dst = os.path.join(cfg.plugins_dir(n), dll)
        if os.path.isfile(dst):
            continue
        if not cfg["mod"]["plugin_sources"]:
            out(f"warning: slot {n} has no {dll}; set mod.plugin_sources so lock can restore it")
            continue
        found = [p for d in cfg["mod"]["plugin_sources"] if os.path.isfile(p := os.path.join(cfg.path(d), dll))]
        if not found:
            raise SlotError(f"slot {n} has no {dll} and no build was found: set mod.plugin_sources to the folder(s) "
                            f"holding a build (looked in {cfg['mod']['plugin_sources']})")
        src = max(found, key=os.path.getmtime)
        try:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
        except OSError as e:
            raise SlotError(f"slot {n}: cannot copy {src} to {dst}: {e}") from e
        out(f"slot {n}: restored {dll} from {src}")
        got.append(dll)
    return got


def savepath_problems(cfg: tc.Config, slot: int) -> list[str]:
    """What is wrong with the slot's modinfo files' `savepath`, as short messages; an empty list means all is right."""
    want = cfg.save_name(slot) + "/"
    found, problems = 0, []
    for path in cfg.modinfo_paths(slot):
        if not os.path.isfile(path):
            if os.path.isdir(os.path.dirname(path)):
                found += 1
                problems.append(f"{path}: missing (its folder exists; slot_install.py or game_slots.py sync writes it)")
            continue
        found += 1
        try:
            with open(path, encoding="utf-8-sig") as f:
                got = json.load(f).get("savepath")
        except (OSError, ValueError, AttributeError) as e:
            problems.append(f"{path}: cannot read ({e})")
            continue
        if not isinstance(got, str) or got.replace("\\", "/").rstrip().casefold() != want.casefold():
            problems.append(f"{path}: savepath is {got!r}, slot {slot} wants {want!r}")
    if not found:
        looked = cfg.modinfo_paths(slot)
        where = ("looked for " + ", ".join(looked)) if looked else "mod.modinfo_files is empty"
        problems.append(f"no modinfo file in slot {slot}: {where}")
    return problems


def set_savepath(cfg: tc.Config, n: int) -> list[str]:
    """Point the mod's modinfo.json file(s) at this slot's own save folder. Only existing files are updated
    (other keys are kept); a missing file is made when its folder exists. Returns the files written."""
    guard_writable(cfg, n)
    written = []
    for target in cfg.modinfo_paths(n):
        if not os.path.isdir(os.path.dirname(target)):
            continue
        data = {}
        if os.path.isfile(target):
            try:
                with open(target, encoding="utf-8-sig") as f:
                    data = json.load(f)
            except (OSError, ValueError):
                data = {}
        data.setdefault("name", cfg["mod"]["name"])
        data["savepath"] = cfg.save_name(n) + "/"
        with open(target, "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(data, indent=2) + "\n")
        written.append(target)
    return written


# Settings.json keys that mark D2R's first run as done: without them a new save folder plays the logo videos and the
# gamma calibration screen before the character select screen
FIRST_RUN_DONE = {"First Time": 1, "Tutorial": 1}


def prepare_save_dir(cfg: tc.Config, n: int) -> str:
    """Make slot N's save folder and mark D2R's first run done in its Settings.json (other keys are kept), so the
    game starts on the character select screen. Returns the Settings.json path."""
    guard_writable(cfg, n)
    os.makedirs(cfg.save_dir(n), exist_ok=True)
    path = os.path.join(cfg.save_dir(n), "Settings.json")
    data = {}
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8-sig") as f:
                data = json.load(f)
        except (OSError, ValueError):
            data = {}
    if any(data.get(k) != v for k, v in FIRST_RUN_DONE.items()):
        data.update(FIRST_RUN_DONE)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(data, indent=2) + "\n")
    return path


def set_toml_value(text: str, section: str, key: str, value: str) -> str:
    """Return `text` with `key = value` set in [section]. A present or commented-out line for the key is replaced;
    otherwise the line goes right after the header, and a missing section is added at the end. `value` is TOML text."""
    lines = text.splitlines()
    head = f"[{section}]"
    start = next((i for i, ln in enumerate(lines) if ln.strip() == head), None)
    if start is None:
        return text.rstrip("\n") + f"\n\n{head}\n{key} = {value}\n"
    end = next((i for i in range(start + 1, len(lines)) if lines[i].lstrip().startswith("[")), len(lines))
    for i in range(start + 1, end):
        bare = lines[i].strip().lstrip("#").strip()
        if bare.startswith(key) and bare[len(key):].lstrip().startswith("="):
            lines[i] = f"{key} = {value}"
            break
    else:
        lines.insert(start + 1, f"{key} = {value}")
    return "\n".join(lines) + "\n"


def set_loader_value(cfg: tc.Config, n: int, key: str, value: str) -> bool:
    """Write key = "value" in the slot's own loader config (a copy, never slot 1's). False when there is none."""
    guard_writable(cfg, n)
    p = cfg.loader_config_path(n)
    if not os.path.isfile(p):
        return False
    with open(p, encoding="utf-8") as f:
        text = f.read()
    new = set_toml_value(text, cfg["loader"]["section"], key, json.dumps(value))
    if new != text:
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write(new)
    return True


def set_legacy_graphics_keybind(cfg: tc.Config, n: int) -> bool:
    """Keep the Toggle Renderer (legacy graphics) keybind on for RotW characters in the slot's loader config."""
    guard_writable(cfg, n)
    p = cfg.loader_config_path(n)
    if not os.path.isfile(p):
        return False
    with open(p, encoding="utf-8") as f:
        text = f.read()
    new = set_toml_value(text, "d2rcore.player", "always_enable_rotw_legacy_graphics_keybind", "true")
    if new != text:
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write(new)
    return True


def setup(cfg: tc.Config, n: int, link: bool | None = None, dry_run: bool = False, out=print,
          allow_loader_change: bool = False) -> dict:
    """Make slot N ready: copy/sync the install, loader copy, savepath, default mod, save folder.
    Stops when the install's loader version differs from the one the slot already has, unless allow_loader_change."""
    guard_writable(cfg, n)
    slot_exe = cfg.base_loader_path(n)
    if os.path.isfile(slot_exe) and not allow_loader_change:
        have, new = loader_version(slot_exe), loader_version(os.path.join(cfg.install_dir, cfg["game"]["loader_exe"]))
        if not have or not new or have != new:  # fail closed: an unreadable version counts as different
            raise SlotError(f"slot {n} has loader {have or 'of unreadable version'} but the install has "
                            f"{new or 'one of unreadable version'}: refusing to move the slot; "
                            "pass --allow-loader-change to do it")
    stats = copy_install(cfg, n, link, dry_run, out=None)
    res = {"slot": n, "dir": cfg.slot_dir(n), "files": stats, "saves": cfg.save_dir(n), "loader": cfg.loader_name(n)}
    if dry_run:
        return res
    base, alt = cfg.base_loader_path(n), cfg.loader_path(n)
    if os.path.isfile(base) and (not os.path.exists(alt) or os.path.getsize(alt) != os.path.getsize(base)):
        shutil.copy2(base, alt)  # a renamed loader: its process is told apart from the other slots'
    res["modinfo"] = set_savepath(cfg, n)
    if cfg["loader"]["set_default_mod"]:
        res["loader_config"] = set_loader_value(cfg, n, cfg["loader"]["default_mod_key"], cfg.mod_folder())
    set_legacy_graphics_keybind(cfg, n)
    res["settings"] = prepare_save_dir(cfg, n)
    return res


# ---------------------------------------------------------------- status


def slot_state(cfg: tc.Config, n: int) -> dict:
    try:
        game = cfg.slot_dir(n)
    except tc.ConfigError as e:
        return {"slot": n, "dir": "?", "present": False, "running": [], "lock": None, "error": str(e)}
    have = os.path.isfile(cfg.base_loader_path(n))
    lk = lock_info(cfg, n)
    sp = "?"
    for p in cfg.modinfo_paths(n):
        try:
            with open(p, encoding="utf-8-sig") as f:
                sp = json.load(f)["savepath"]
            break
        except (OSError, ValueError, KeyError):
            continue
    return {"slot": n, "dir": game, "present": have, "own": cfg.is_slot_one(n),
            "running": slot_processes(cfg, n) if have else [],
            "lock": None if lk is None else lk.describe(), "names": matched_names(cfg, n),
            "stale": bool(lk and lk.text and is_stale(lk)), "savepath": sp,
            "age": None if lk is None else lock_age(lk)}


def format_status(st: dict) -> str:
    if st.get("error"):
        return f"slot {st['slot']}: {st['error']}"
    name = "slot 1 (your own game, never touched)" if st.get("own") else f"slot {st['slot']}"
    lock = "free" if st["lock"] is None else ("STALE " if st["stale"] else "") + f"locked: {st['lock']}" + (
        f" (held {format_age(st['age'])})" if st.get("age") is not None else "")
    return (f"{name}: {st['dir']} {'ok' if st['present'] else 'MISSING (run setup)'}; "
            f"matches {', '.join(st.get('names') or []) or '-'}; "
            f"running {st['running'] or '-'}; {lock if not st.get('own') else 'not lockable'}; savepath {st['savepath']}")


# ---------------------------------------------------------------- cli


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    tc.add_config_arg(ap)
    ap.add_argument("--slots-file", help=f"slot table (default: ${sr.ENV_FILE}, then {sr.DEFAULT_FILE})")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("status")
    sub.add_parser("list")
    for name in ("setup", "sync"):
        p = sub.add_parser(name)
        p.add_argument("slots", nargs="*", type=int)
        p.add_argument("--link", action="store_true", help="hard-link game.link_dirs instead of copying")
        p.add_argument("--dry-run", action="store_true")
        p.add_argument("--allow-loader-change", action="store_true", help="let the slot move to another loader version")
    p = sub.add_parser("lock")
    p.add_argument("slot", nargs="?", help="slot number or 'any'")
    p.add_argument("owner", nargs="?")
    p.add_argument("--wait", type=float, default=0, help="queue: wait up to this many seconds")
    p.add_argument("--project", type=str.strip, default=sr.env_project(), help="your project, for the slot table (default MODKIT_PROJECT)")
    p = sub.add_parser("check", help="exit 0 only when <owner> holds the slot's lock (call before writing into a slot)")
    p.add_argument("slot", nargs="?")
    p.add_argument("owner", nargs="?")
    p = sub.add_parser("unlock")
    p.add_argument("slot", nargs="?")
    p.add_argument("owner", nargs="?")
    p.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    if not a.cmd:
        print(__doc__)
        return 0
    try:
        cfg = tc.load(a.config)
        return _run(cfg, a)
    except (tc.ConfigError, SlotError, sr.RegistryError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


def _slot_arg(cfg: tc.Config, v) -> int | str:
    if v is None:
        v = tc.env_slot()
    if v is None:
        raise tc.ConfigError("give the slot number (or set MODKIT_SLOT)")
    return v if v == "any" else cfg.check_slot_number(v)


def _run(cfg: tc.Config, a) -> int:
    if a.cmd == "status":
        for n in range(1, cfg.slot_count + 1):
            print(format_status(slot_state(cfg, n)))
        m = budget(cfg)
        if m is not None:
            held = ", ".join(f"{k}: {txt or 'by hand'}" for k, txt in seats(cfg)) or "none"
            want, notes = wanted_by_others(cfg)
            print(f"seats ({cfg.seats_dir}): max_games {m}; held {held}"
                  + (f"; waiting: {', '.join(notes)}" if want else ""))
        return 0
    if a.cmd == "list":
        for n in range(1, cfg.slot_count + 1):
            st = slot_state(cfg, n)
            state = "own" if st.get("own") else ("free" if st["lock"] is None else "locked")
            print(f"{n}\t{state}\t{st['dir']}")
        return 0
    if a.cmd in ("setup", "sync"):
        rc = 0
        for n in a.slots or list(range(2, cfg.slot_count + 1)):
            try:
                r = setup(cfg, cfg.check_slot_number(n), a.link or None, a.dry_run, allow_loader_change=a.allow_loader_change)
                print(json.dumps(r, indent=2))
            except SlotError as e:
                print(f"slot {n}: {e}", file=sys.stderr)
                rc = 2
        return rc
    n = _slot_arg(cfg, a.slot)
    owner = a.owner or tc.env_run()
    if a.cmd == "lock":
        owner = owner or "manual"
        # pid 0 (manual): this process ends right away, and a lock tied to a dead pid counts as stale
        registry = sr.load(a.slots_file)  # None: no table, nothing enforced; a broken table raises (fail closed)
        ok, msg, got, refused = acquire_wait_ex(cfg, n, owner, a.wait, pid=0, registry=registry, project=a.project)
        print(msg)
        if not ok and (n == 1 or refused):
            return 2
        if ok:
            try:
                restore_plugin_dlls(cfg, got)
            except SlotError as e:
                print(f"error: {e} (the lock is still held: unlock it)", file=sys.stderr)
                return 3
        return 0 if ok else 1
    if a.cmd == "check":
        why = holds_lock(cfg, n, owner)
        print(why or f"slot {n} is locked by {owner}")
        return 1 if why else 0
    if a.cmd == "unlock":
        info = lock_info(cfg, n)
        if owner and info is not None and info.owner == owner and not a.force and not cfg.is_slot_one(n):
            why = unlock_refusal(info, tc.env_run())
            if why:
                print(why)
                return 1
        ok, msg = release(cfg, n, owner, manual=True, force=a.force)
        print(msg)
        if cfg.is_slot_one(n):
            return 2
        return 0 if ok else 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
