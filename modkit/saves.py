"""Character saves for testing a mod: back up, read and edit stats and class skills, fix checksums
(knowledge/saves.md).

    .d2s (version 0x69 = 105): signature 0xaa55aa55, version at +4, file size at +8, checksum at +0xc
      (rotate-left-1 + byte sum over the file with the checksum zeroed), class at +0x18, level at +0x1b.
      "gf" + stats bitstream (stat id, then the value in itemstatcost CSvBits bits; ends with an all-ones id),
      then "if" + one byte (hard points) per class skill in skill-ID order.
    <name>.d2rl (D2RLoader sidecar): 'D2RL', u16 version, u16 header size 0x2c, u32 body length at +0x08,
      SHA-256 of the body (+0x2c..end) at +0x0c; the body repeats the save's checksum (+0x34) and size (+0x38) and
      holds a SHA-256 of the whole .d2s at +0x3c. A stale value makes the character vanish from character select.

Stat ids are 9 bits in D2R's own format and 16 bits in D2RLoader's extended format (id_bits). Life, mana and
stamina are stored << 8. Never hand-write items: the extended item layout differs; use the debug Item Spawner.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import struct
import time
from pathlib import Path


# the u32 at +4: retail 0x69, D2RLoader extended 0x44520000 | version (5 is what loader 1.3.1 writes; 6 from 1.4.0 is
# not listed: nothing here has been checked against a version 6 file)
KNOWN_VERSIONS = (0x69, 0x44520005)


def check_version(data: bytes, name: object = "save") -> None:
    """Raises ValueError for a .d2s whose version word is not in KNOWN_VERSIONS."""
    v = struct.unpack_from("<I", data, 4)[0]
    if v not in KNOWN_VERSIONS:
        raise ValueError(f"{name}: save version word {v:#010x} is not one this tool lists "
                         f"({', '.join(f'{k:#x}' for k in KNOWN_VERSIONS)}); not reading or editing it")


def checksum(data: bytes) -> int:
    buf = bytearray(data)
    buf[0xC:0x10] = b"\0\0\0\0"
    s = 0
    for b in buf:
        s = (((s << 1) | (s >> 31)) & 0xFFFFFFFF)
        s = (s + b) & 0xFFFFFFFF
    return s


def _bak(path: Path) -> Path:
    return path.with_name(path.name + ".modkit-bak")


def _write(path: Path, data: bytes) -> None:
    with open(path, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())  # the data must be on disk before a rename can publish it


def _drop(*paths: Path) -> None:
    for p in paths:
        try:
            p.unlink(missing_ok=True)
        except OSError:
            pass  # a leftover backup or temp is harmless: the live pair is checked before it is ever used


def _pair_ok(d2s: bytes, side: bytes | None) -> bool:
    """True when the sidecar (if it is a D2RL one) names this exact .d2s by size and SHA-256."""
    if not side or side[:4] != b"D2RL":
        return True
    return struct.unpack_from("<I", side, 0x38)[0] == len(d2s) and side[0x3C:0x5C] == hashlib.sha256(d2s).digest()


def _read(path: Path) -> bytes | None:
    return path.read_bytes() if path.exists() else None


def recover(path: Path) -> list[Path]:
    """Repairs the .d2s/.d2rl pair after an interrupted finalize; returns the files it restored.

    A live pair that matches is kept (its backups are only dropped). Otherwise the old pair is put back from the
    <file>.modkit-bak files, and only when those form a complete matching pair."""
    path = Path(path)
    side = path.with_suffix(".d2rl")
    if _pair_ok(path.read_bytes(), _read(side)):
        _drop(_bak(path), _bak(side))
        return []
    pair = [f for f in (path, side) if f.exists()]
    if not all(_bak(f).exists() for f in pair) or not _pair_ok(_bak(path).read_bytes(), _read(_bak(side))):
        raise OSError(f"{path}: the character and its sidecar do not match and no complete backup pair is left; "
                      "restore them from a backup folder")
    for f in pair:
        os.replace(_bak(f), f)
    return pair


def seal(data: bytearray, side: bytes | None) -> tuple[bytes, bytes | None]:
    """The .d2s with size and checksum set (in `data` too), and the D2RL sidecar `side` updated to match it (None if
    `side` is not one)."""
    struct.pack_into("<I", data, 8, len(data))
    struct.pack_into("<I", data, 0xC, checksum(bytes(data)))
    if not side or side[:4] != b"D2RL":
        return bytes(data), None
    s = bytearray(side)
    struct.pack_into("<I", s, 0x34, struct.unpack_from("<I", data, 0xC)[0])
    struct.pack_into("<I", s, 0x38, len(data))
    s[0x3C:0x5C] = hashlib.sha256(bytes(data)).digest()
    s[0x0C:0x2C] = hashlib.sha256(bytes(s[0x2C:])).digest()
    return bytes(data), bytes(s)


def finalize(path: Path, data: bytearray) -> None:
    """Writes the .d2s with size + checksum and updates the .d2rl sidecar if there is one.

    The pair is one transaction: both new files are written to fsynced temp files, the old pair is copied to
    <file>.modkit-bak (via a temp, so a backup is always complete), then both are swapped in. Any failure restores
    the old pair; if even that fails, the error names the backups and recover() puts them back. A broken live pair
    blocks the next write until recover() runs."""
    path = Path(path)
    side = path.with_suffix(".d2rl")
    old_side = _read(side)
    d2s, new_side = seal(data, old_side)
    files = {path: d2s}
    if new_side:
        files[side] = new_side
    if (_bak(path).exists() or _bak(side).exists()) and not _pair_ok(path.read_bytes(), old_side):
        raise OSError(f"an earlier save edit of {path} did not finish and the pair does not match. "
                      f"Run modkit.saves.recover({str(path)!r}) first")
    tmps = {f: f.with_name(f.name + ".modkit-tmp") for f in files}
    bak_tmps = {f: f.with_name(f.name + ".modkit-bak-tmp") for f in files}
    baks = [f for f in files if f.exists()]
    replaced = []
    try:
        for f, b in files.items():
            _write(tmps[f], b)
        for f in baks:
            _write(bak_tmps[f], f.read_bytes())
            os.replace(bak_tmps[f], _bak(f))
        for f in files:
            replaced.append(f)  # before the swap: restoring an unswapped file from its backup is harmless
            os.replace(tmps[f], f)
    except BaseException as e:
        try:
            for f in replaced:
                if f in baks:
                    os.replace(_bak(f), f)
                else:
                    f.unlink(missing_ok=True)
        except OSError as r:
            left = [str(_bak(f)) for f in baks if _bak(f).exists()]
            raise OSError(f"save edit failed ({e}) and restoring failed ({r}); the old files are in {left}: "
                          f"run modkit.saves.recover({str(path)!r})") from e
        _drop(*(_bak(f) for f in baks))
        raise
    finally:
        _drop(*tmps.values(), *bak_tmps.values())
    _drop(*(_bak(f) for f in baks))


def backup(save_dir: Path, dest_root: Path | None = None, label: str = "") -> Path:
    dest_root = dest_root or save_dir.parent / "modkit-backups"
    dest = dest_root / (time.strftime("%Y%m%d-%H%M%S") + (f"-{label}" if label else ""))
    shutil.copytree(save_dir, dest)
    return dest


class BitReader:
    def __init__(self, data: bytes, pos: int):
        self.data, self.bit = data, pos * 8

    def read(self, n: int) -> int:
        v = 0
        for i in range(n):
            byte = self.data[(self.bit + i) >> 3]
            v |= ((byte >> ((self.bit + i) & 7)) & 1) << i
        self.bit += n
        return v


class BitWriter:
    def __init__(self):
        self.bits: list[int] = []

    def write(self, v: int, n: int) -> None:
        self.bits += [(v >> i) & 1 for i in range(n)]

    def bytes(self) -> bytes:
        out = bytearray((len(self.bits) + 7) // 8)
        for i, bit in enumerate(self.bits):
            out[i >> 3] |= bit << (i & 7)
        return bytes(out)


def stat_bits(itemstatcost) -> dict[int, int]:
    """stat id -> CSvBits from an itemstatcost Table (modkit.tsv)."""
    out = {}
    for r in itemstatcost.records():
        bits = itemstatcost.get(r, "CSvBits")
        if bits:
            out[itemstatcost.record_id(r)] = int(bits)
    return out


class Save:
    def __init__(self, path: str | Path, bits: dict[int, int], id_bits: int = 9):
        self.path = Path(path)
        self.data = bytearray(self.path.read_bytes())
        if struct.unpack_from("<I", self.data, 0)[0] != 0xAA55AA55:
            raise ValueError(f"{path}: not a .d2s")
        check_version(self.data, path)
        self.bits, self.id_bits = bits, id_bits
        self.gf = self.data.find(b"gf", 0x2FD)
        if self.gf < 0:
            raise ValueError("no stats section ('gf')")
        self.stats, end_bit = self._read_stats()
        self.if_pos = self.data.find(b"if", (end_bit + 7) // 8)

    def _read_stats(self) -> tuple[dict[int, int], int]:
        r = BitReader(self.data, self.gf + 2)
        stats, stop = {}, (1 << self.id_bits) - 1
        while True:
            sid = r.read(self.id_bits)
            if sid == stop:
                return stats, r.bit
            if sid not in self.bits:
                raise ValueError(f"stat {sid} has no CSvBits (wrong id_bits? extended saves use 16)")
            stats[sid] = r.read(self.bits[sid])

    def class_skills(self) -> bytes:
        n = self.data.find(b"JM", self.if_pos)  # the items section ("JM") follows
        return bytes(self.data[self.if_pos + 2:n])

    def set_class_skill(self, slot: int, points: int) -> None:
        self.data[self.if_pos + 2 + slot] = points

    def save(self) -> None:
        w = BitWriter()
        for sid in sorted(self.stats):
            w.write(sid, self.id_bits)
            w.write(self.stats[sid], self.bits[sid])
        w.write((1 << self.id_bits) - 1, self.id_bits)
        new = b"gf" + w.bytes()
        self.data[self.gf:self.if_pos] = new
        self.if_pos = self.gf + len(new)
        self.data[0x1B] = min(self.stats.get(12, self.data[0x1B]), 255)  # header level mirrors stat 12 (level)
        finalize(self.path, self.data)
