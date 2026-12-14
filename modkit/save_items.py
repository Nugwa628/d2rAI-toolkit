"""Items in D2RLoader extended saves (save version 0x44520006, item version 6): decode, encode, and write a
character from a loadout file. The format and the in-game checks behind it are in knowledge/saves.md.

    py -3 -m modkit.save_items <loadout.json> --template <game-written .d2s or a save folder> \
        --excel <mod>/out/data/global/excel [--out <folder>]
    py -3 -m modkit.save_items --decode <char.d2s> --excel <excel folder>
    py -3 -m modkit.save_items --list-templates <save folder> --excel <excel folder>
    py -3 -m modkit.save_items --sheet <char.d2s> --excel <excel folder> [--text]   (modkit/char_sheet.py)

`--excel` is the mod's built tables (the item widths, uniques and runewords of the mod the save belongs to).
`--template` is a character the game wrote (same loader and mod, the loadout's class); a folder is searched for the
highest-level one of that class, and --list-templates shows which classes a folder covers. The template is only
read; <name>.d2s/.d2rl is new (an existing character is never overwritten; default folder: the template's). Load the
new character once and use Save and Exit: the game then rewrites the pair itself. Spawning items is not needed.

A loadout is JSON, written with names, not ids (examples/save-loadouts/, Combustor.json uses every feature):

    {"class": "Sorceress", "name": "Combustor", "level": 99, "progress": "all",
     "stats": {"strength": 156, "dexterity": 25, "vitality": 354, "energy": 35},
     "skills": {"Fire Ball": 20, "Combustion": 20},
     "items": [
       {"unique": "Ormus' Robes", "slot": "torso", "rolls": {"sorc-skill-rand-ctc": "Combustion"}},
       {"unique": "Harlequin Crest", "slot": "head", "rolls": {"mag%": 50}, "corrupted": {"sockets": 2},
        "sockets": ["Um", "Um"]},
       {"runeword": "Heart of the Oak", "base": "Flail", "slot": "right_hand"},
       {"set": "Tal Rasha's Adjudication", "slot": "neck"},
       {"magic": "Grand Charm", "prefix": "Burning", "at": [0, 4]},
       {"unique": "Hellfire Torch", "rolls": {"randclassskill1": "Sorceress"}, "at": [9, 4]},
       {"unique": "Annihilus", "corrupted": {"mods": {"allskills": 1}}, "at": [9, 6]},
       {"rare": "Ring", "slot": "left_ring", "mods": {"cast2": 10, "str": 15}}],
     "belt": "Full Rejuv Potion"}

Item fields: one of unique/set/runeword (with "base")/magic/rare/normal (the base item by name or code; "Grand
Charm" works); "slot" (head neck torso right_hand left_hand right_ring left_ring belt feet gloves) or "at":
[column, row] (+ "page", default 1 = inventory). "rolls" by property code ("code#2" for its second use): a number
inside the table range, a skill or class name the property can roll, or [skill name, value]; unlisted rolls take the
table maximum, values the game does not roll (chances, skill levels, fixed parameters) cannot be changed, and rows
sharing a name (the Rainbow Facets) are picked by a named roll. "sockets": fillers in order (names, or nested items
such as jewels); "socket_count": empty sockets up to the base maximum; "corrupted": {"sockets": n} and/or {"mods":
{code: value}}, matched to the mod's cube corruption outcomes (n sets the count); "ethereal", "quantity", "add":
{code: value or [min, max]} for extra properties; magic "prefix"/"suffix" by name; rare "mods" and optional
"name_ids". Unknown keys are refused. Stats are itemstatcost names and must fit their save width; level, experience,
life, mana, stamina and unspent points follow from "level", the stats and the skills (charstats), and skill
prerequisites are checked.

"belt": an item name or code (a potion) fills every slot of the equipped belt ("slot": "belt"), or a list fills
slots in order (null leaves one empty). Slot i is belt row i // 4, column i % 4, saved as location 2 with column i (as
the game writes it); the slot count is the belt base's armor "belt" column -> belts.txt numboxes (D2R's stock counts
if the excel folder has no belts.txt). No belt, more items than slots, or an item type that is not Beltable is refused.

A "mercenary" block adds a hired mercenary (the template's own, if any, is replaced):

    "mercenary": {"hireling": "Desert Mercenary", "type": "Might", "difficulty": "Hell", "level": 98,
                  "name_id": 4, "items": [{"runeword": "Infinity", "base": "Stygian Pike", "slot": "right_hand"},
                                          {"unique": "Andariel's Visage", "slot": "head"}]}

"hireling" and "type" pick one hirable (Act 1-5) hireling.txt type: "type" is its subtype without the difficulty
(Might-Hell -> "Might") or one of its skills; "difficulty" defaults to Hell. "level" defaults to the character's (at most
98, at least the type's hire level). "name_id" (default 0) indexes the type's name strings. Items take the same
fields as the character's but only "slot", one per slot, in the slots the mod's hireling panel shows; the arms
follow the type's monstats arm item types and two-hand rule, the other slots the item's body locations.

"progress" (default "all") opens the game: "all" finishes every quest and waypoint in every difficulty (the
character stands in Hell act 1); "hell" or "nightmare" finishes the difficulties before it and opens it; "none" is a
new character's progress. Each finished difficulty adds its quest rewards once to the totals (5 stat points, 4 skill
points, 20 life) and leaves none pending; Anya's resist scroll counts as read, and the Charsi, Larzuk and Anya
services as used. "open_hell": true (older loadouts) only sets the progression byte to 15 and stands in Hell.

Not yet loaded in game (written from game-written evidence, check once per mod): rare and crafted items (name ids
are not mapped, a game rare's ids are the default), set items, corruptions (the game's own corruptor values differ
from the recipe's 1001), the Ormus-style random skill proc, and jewels or more sockets than the base allows.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import struct
import sys
from functools import cached_property
from pathlib import Path

from . import saves
from .tsv import Table

SAVE_VERSIONS = (0x44520006,)
ITEM_VERSION = 6
SIMPLE, SOCKETED, ETHEREAL, PERSONALIZED, RUNEWORD, STAMPED = 0x200000, 0x800, 0x400000, 0x1000000, 0x4000000, 0x10000000
SLOTS = {n: i for i, n in enumerate(("", "head", "neck", "torso", "right_hand", "left_hand", "right_ring",
                                     "left_ring", "belt", "feet", "gloves"), 0) if n}
# stats the engine saves as one id followed by the next members' values
GROUPS = {17: (17, 18), 48: (48, 49), 50: (50, 51), 52: (52, 53), 54: (54, 55, 56), 57: (57, 58, 59)}
HUFFMAN = dict(zip("0123456789 abcdefghijklmnopqrstuvwxyz", [
    (223, 8), (31, 7), (12, 6), (91, 7), (95, 8), (104, 8), (123, 7), (30, 5), (8, 6), (14, 5), (1, 2), (15, 5),
    (10, 4), (2, 5), (35, 6), (3, 6), (50, 6), (11, 5), (24, 5), (63, 7), (232, 9), (18, 6), (23, 5), (22, 5),
    (44, 6), (127, 7), (19, 5), (155, 8), (7, 5), (4, 4), (6, 5), (16, 5), (59, 7), (0, 5), (28, 5), (40, 7),
    (27, 8)]))
UNHUFF = {v: c for c, v in HUFFMAN.items()}
CHARMS = {"small charm": "cm1", "large charm": "cm2", "grand charm": "cm3"}  # display names; the tables differ
# hirelinginventorypanelhd.json slot widgets -> loadout slots; a mod without that layout has D2R's own four
PANEL = {"slot_head": "head", "slot_torso": "torso", "slot_right_arm": "right_hand", "slot_left_arm": "left_hand",
         "slot_neck": "neck", "slot_right_hand": "right_ring", "slot_left_hand": "left_ring", "slot_belt": "belt",
         "slot_feet": "feet", "slot_gloves": "gloves"}
# D2R's belts.txt numboxes by row (the armor 'belt' column); a mod's built excel folder may not carry the table
STOCK_BELTS = (12, 8, 4, 16, 8, 12, 16)
BODYLOCS = {"head": "head", "neck": "neck", "torso": "tors", "right_ring": "rrin", "left_ring": "lrin", "belt": "belt",
            "feet": "feet", "gloves": "glov"}


class Tables:
    """The mod's built excel tables, read on first use."""

    def __init__(self, excel: str | Path):
        self.dir = Path(excel)

    def table(self, name: str) -> Table:
        return Table.parse(name, (self.dir / f"{name}.txt").read_text("latin-1"))

    def rows(self, name: str) -> list[dict]:
        t = self.table(name)
        return [t.as_dict(r, False) for r in t.records()]

    @cached_property
    def stats(self) -> dict[int, dict]:
        return {int(r["*ID"]): r for r in self.rows("itemstatcost") if r.get("*ID", "").isdigit()}

    @cached_property
    def stat_ids(self) -> dict[str, int]:
        return {r["Stat"].lower(): i for i, r in self.stats.items()}

    @cached_property
    def items(self) -> dict[str, tuple[str, dict]]:
        return {r["code"]: (kind, r) for kind in ("armor", "weapons", "misc") for r in self.rows(kind) if r.get("code")}

    @cached_property
    def classes(self) -> list[dict]:
        """charstats rows in class-id order, each with its playerclass 'Code' added."""
        return [{**c, "Code": p["Code"]} for c, p in zip(self.rows("charstats"), self.rows("playerclass"))]

    def class_id(self, name: str) -> int:
        for i, c in enumerate(self.classes):
            if name.lower() in (c["class"].lower(), c["Code"].lower()):
                return i
        raise KeyError(f"no class '{name}' (classes: {', '.join(c['class'] for c in self.classes)})")

    @cached_property
    def skills(self) -> list[dict]:
        return [r for r in self.rows("skills") if r.get("*Id", "").isdigit()]

    def skill_id(self, name: str | int) -> int:
        if isinstance(name, int) or str(name).isdigit():
            return int(name)
        for r in self.skills:
            if r["skill"].lower() == name.lower():
                return int(r["*Id"])
        raise KeyError(f"no skill '{name}' in skills.txt")

    @cached_property
    def props(self) -> dict[str, dict]:
        return {r["code"].lower(): r for r in self.rows("properties")}

    @cached_property
    def raw_affixes(self) -> tuple[list[dict], list[dict]]:
        # magic affix ids count every row, the Expansion row too (checked against game-written magic items)
        return tuple([t.as_dict(r, False) for r in t.rows] for t in (self.table("magicprefix"), self.table("magicsuffix")))

    @cached_property
    def merc_slots(self) -> set[str]:
        """The mercenary's equipment slots: the ones the mod's hireling panel shows (layout beside the excel folder)."""
        f = self.dir.parent / "ui" / "layouts" / "hirelinginventorypanelhd.json"
        names = re.findall(r'"name"\s*:\s*"(slot_\w+)"', f.read_text("utf-8-sig")) if f.exists() else []
        return {PANEL[n] for n in names if n in PANEL} or {"head", "torso", "right_hand", "left_hand"}

    def belt_slots(self, code: str) -> int:
        """Potion slots of a belt base: its armor 'belt' column indexes belts.txt numboxes (4 per row)."""
        f = self.dir / "belts.txt"
        boxes = [_num(r.get("numboxes")) for r in self.rows("belts")] if f.exists() else STOCK_BELTS
        return boxes[int(self.items[code][1]["belt"])]

    def base(self, name: str) -> str:
        """An item code from a code or a base name ('Archon Plate', 'Ber' for 'Ber Rune')."""
        k = CHARMS.get(name.lower(), name).lower()
        if k in self.items:
            return k
        for code, (_, r) in self.items.items():
            if r.get("name", "").lower() in (k, k + " rune"):
                return code
        raise KeyError(f"no base item '{name}' in armor, weapons or misc")


def _width(t: Tables, stat: int, col: str, default: int) -> int:
    return int(t.stats.get(stat, {}).get(col) or default)


class _Bits:
    """LSB-first reader over an item record; read(width) or code()."""

    def __init__(self, data: bytes, pos: int):
        self.r = saves.BitReader(data, pos)
        self.start = pos * 8

    @property
    def bit(self) -> int:
        return self.r.bit - self.start

    def read(self, n: int) -> int:
        return self.r.read(n)

    def code(self) -> str:
        s = ""
        for _ in range(4):
            v = w = 0
            while (v, w) not in UNHUFF:
                if w > 9:
                    raise ValueError("item code is not in the Huffman table")
                v |= self.read(1) << w
                w += 1
            s += UNHUFF[v, w]
        return s.rstrip()


class _Out(saves.BitWriter):
    def write(self, v: int, n: int) -> None:
        if not 0 <= v < (1 << n):
            raise ValueError(f"{v} does not fit in {n} bits")
        super().write(v, n)


def _stacks(row: dict) -> bool:
    return row.get("stackable") == "1" or row.get("AdvancedStashStackable") == "1"


def _layout(t: Tables, it: dict, f, flag) -> None:
    """The one item layout, used by decode and encode: f(name, bits) is a field, flag(name) a field that is absent
    when it holds None (a 1-bit presence flag before it)."""
    for name, n in (("flags", 32), ("version", 8), ("mode", 4), ("location", 3), ("equip", 4), ("x", 4),
                    ("y", 4), ("page", 3)):
        f(name, n)
    if it["version"] != ITEM_VERSION:
        raise ValueError(f"item version {it['version']} is not {ITEM_VERSION}; not reading or writing it")
    f("code", None)
    code, flags = it["code"], it["flags"]
    if code not in t.items:
        raise ValueError(f"item code '{code}' is not in this mod's armor, weapons or misc tables")
    kind, row = t.items[code]
    if flags & SIMPLE:
        if row.get("questdiffcheck") == "1":
            f("quest_diff", 2)  # observed on a quest item: 2 = Hell
        flag("guid", 128)
        f("simple_bit", 1)
        if _stacks(row):
            f("quantity", 9)  # observed on simple runes, gems and potions
        return
    if flags & PERSONALIZED:
        raise ValueError(f"{code}: personalized items are not supported")
    for name, n in (("filled", 3), ("seed", 32), ("ilvl", 7), ("quality", 4)):
        f(name, n)
    flag("gfx", 3)
    flag("class_info", 16)
    q = it["quality"]
    if q in (1, 3):
        f("quality_sub", 3)
    elif q == 4:
        f("prefix", 16)
        f("suffix", 16)
    elif q in (5, 7):
        f("qid", 16)
    elif q in (6, 8):
        f("rare_name1", 16)
        f("rare_name2", 16)
        for i in range(8):  # observed: 8 slots (retail 6), 16-bit names and affix ids
            flag(f"affix{i}", 16)
    if flags & RUNEWORD:
        f("runeword", 16)
    if code in ("tbk", "ibk"):
        f("book", 5)
    flag("guid", 128)
    f("qty_flag", 1)
    if kind == "armor":
        f("defense", _width(t, 31, "Save Bits", 11))
    if kind in ("armor", "weapons"):
        f("max_dur", _width(t, 73, "Save Bits", 8))
        if it["max_dur"]:
            f("dur", _width(t, 72, "Save Bits", 9))
    stash_stacks = row.get("AdvancedStashStackable") == "1"
    if row.get("stackable") == "1" or (stash_stacks and it["qty_flag"]):
        f("quantity", 9)
    if stash_stacks:
        f("stack_bit", 1)  # observed only on items the stash stacks (gems, runes, some keys)
    if flags & SOCKETED:
        f("sockets", 4)
    if q == 5:
        f("set_mask", 5)
    f("props", "list")
    if q == 5:
        for i in range(5):
            if it["set_mask"] >> i & 1:
                f(f"set_props{i}", "list")
    if flags & RUNEWORD:
        f("rw_props", "list")
    if flags & STAMPED:
        f("stamp", 52)  # observed: a time-like value; the records seen bound the width to 51-53 bits
    # observed 0 on every extended record, so an aligned record still gets a zero byte; 8 bits after a set stack_bit
    f("end_bits", 8 if it.get("stack_bit") else 1)


def _read_list(t: Tables, b: _Bits) -> list[list]:
    out = []
    while (sid := b.read(16)) != 0xFFFF:
        for s in GROUPS.get(sid, (sid,)):
            row = t.stats.get(s)
            if row is None or not row.get("Save Bits"):
                raise ValueError(f"stat {s} has no Save Bits in this mod's itemstatcost")
            par = b.read(32) if row.get("Save Param Bits") else None  # extended saves widen every param to 32
            out.append([s, par, b.read(int(row["Save Bits"])) - int(row.get("Save Add") or 0)])
    return out


def _write_list(t: Tables, w: _Out, props: list[list]) -> None:
    i = 0
    while i < len(props):
        group = GROUPS.get(props[i][0], (props[i][0],))
        if [p[0] for p in props[i:i + len(group)]] != list(group):
            raise ValueError(f"stat {props[i][0]} must be followed by stats {group[1:]}")
        w.write(group[0], 16)
        for s, par, v in props[i:i + len(group)]:
            row = t.stats[s]
            if row.get("Save Param Bits"):
                w.write(par or 0, 32)
            n = int(row["Save Bits"])
            raw = v + int(row.get("Save Add") or 0)
            if raw < 0 and row.get("Signed") == "1":
                raw += 1 << n
            if not 0 <= raw < 1 << n:
                raise ValueError(f"{row.get('Stat') or s} = {v} does not fit its {n} save bits")
            w.write(raw, n)
        i += len(group)
    w.write(0xFFFF, 16)


def decode_item(t: Tables, data: bytes, pos: int = 0) -> tuple[dict, int]:
    """One item record at data[pos:] -> (fields, record length in bytes). Socket children are not included."""
    b, it = _Bits(data, pos), {}

    def f(name, n):
        it[name] = b.code() if n is None else _read_list(t, b) if n == "list" else b.read(n)

    def flag(name, n):
        it[name] = b.read(n) if b.read(1) else None

    _layout(t, it, f, flag)
    size = (b.bit + 7) // 8
    if b.read(size * 8 - b.bit):
        raise ValueError(f"{it['code']}: nonzero bits after the record end; the layout does not match")
    return it, size


def encode_item(t: Tables, it: dict) -> bytes:
    w = _Out()

    def f(name, n):
        if n is None:
            for c in it[name].ljust(4):
                w.write(*HUFFMAN[c])
        elif n == "list":
            _write_list(t, w, it[name])
        else:
            w.write(it[name], n)

    def flag(name, n):
        w.write(it.get(name) is not None, 1)
        if it.get(name) is not None:
            w.write(it[name], n)

    _layout(t, it, f, flag)
    return w.bytes()


def encode_tree(t: Tables, it: dict) -> bytes:
    """A parent and its socket children, as stored."""
    return encode_item(t, it) + b"".join(encode_item(t, c) for c in it.get("children", ()))


def check_version(data: bytes, name: object = "save") -> None:
    v = struct.unpack_from("<I", data, 4)[0]
    if struct.unpack_from("<I", data, 0)[0] != 0xAA55AA55 or v not in SAVE_VERSIONS:
        raise ValueError(f"{name}: save version word {v:#010x} is not {SAVE_VERSIONS[0]:#x} (D2RLoader 1.4.0, item "
                         f"version {ITEM_VERSION}); the item layout of other versions is not verified")


class Sections:
    """Positions and contents of a version-6 save: gf stats, if class skills, the JM item list."""

    def __init__(self, t: Tables, data: bytes, name: object = "save"):
        check_version(data, name)
        self.data = data
        self.gf = data.find(b"gf", 0x2FD)
        if self.gf < 0:
            raise ValueError(f"{name}: no stats section ('gf')")
        b = saves.BitReader(data, self.gf + 2)
        self.stats = {}
        while (sid := b.read(16)) != 0xFFFF:
            row = t.stats.get(sid)
            if row is None or not row.get("CSvBits"):
                raise ValueError(f"{name}: character stat {sid} has no CSvBits in this mod's itemstatcost")
            self.stats[sid] = b.read(int(row["CSvBits"]))
        self.if_pos = (b.bit + 7) // 8
        if data[self.if_pos:self.if_pos + 2] != b"if":
            raise ValueError(f"{name}: no class skills section ('if') after the stats")
        self.jm = data.find(b"JM", self.if_pos + 2)
        self.items, self.items_end = self._list(t, self.jm, name)
        pos = self.items_end + 4  # the corpse list: JM, count, then per corpse 12 bytes and its own item list
        for _ in range(self._count(self.items_end, name)):
            pos = self._list(t, pos + 12, name)[1]
        # the mercenary: "jf", then its item list only while one is hired (header merc id not 0); a save without
        # "jf" (a Classic character) has no mercenary: jf is None
        self.jf = pos if data[pos:pos + 2] == b"jf" else None
        self.merc_items, self.merc_end = [], pos
        if self.jf is not None:
            self.merc_items, self.merc_end = (self._list(t, pos + 2, name) if data[pos + 2:pos + 4] == b"JM"
                                              else ([], pos + 2))

    def _count(self, pos: int, name: object) -> int:
        if self.data[pos:pos + 2] != b"JM":
            raise ValueError(f"{name}: no item list ('JM') at {pos:#x}")
        return struct.unpack_from("<H", self.data, pos + 2)[0]

    def _list(self, t: Tables, pos: int, name: object) -> tuple[list[dict], int]:
        """The items of the JM list at pos (socket children nested in their parent), and where the list ends."""
        items, n, pos = [], self._count(pos, name), pos + 4
        for _ in range(n):
            it, k = decode_item(t, self.data, pos)
            pos += k
            it["children"] = []
            for _ in range(it.get("filled") or 0):  # socket children follow their parent and are not counted
                c, k = decode_item(t, self.data, pos)
                pos += k
                it["children"].append(c)
            items.append(it)
        return items, pos

    def skills(self) -> bytes:
        return self.data[self.if_pos + 2:self.jm]


# ---- writing a character from a loadout

def _num(s, default: int = 0) -> int:
    try:
        return int(s)
    except (TypeError, ValueError):
        return default


def _sid(t: Tables, name: str) -> int:
    return t.stat_ids[name.lower()]


# flat damage properties (func 5 min, 6 max): the stat for each kind of damage and the weapons.txt column it needs
DAMAGE = {5: (("mindamage", "mindam"), ("secondary_mindamage", "2handmindam"), ("item_throw_mindamage", "minmisdam")),
          6: (("maxdamage", "maxdam"), ("secondary_maxdamage", "2handmaxdam"), ("item_throw_maxdamage", "maxmisdam"))}


def _prop_stats(t: Tables, code: str, par: str, lo: str, hi: str, roll, cls: int, fx: dict) -> list[tuple]:
    """(stat, param, value) for one property row entry. `roll` is None (table maximum), a number in the table range,
    a skill or class name, or [skill name, value] for a property with a skill parameter; anything the table does not
    allow is refused. `fx` collects item effects (sockets, ethereal)."""
    p = t.props.get(code.lower())
    if p is None:
        return []  # the game drops a property code its properties.txt does not define
    num = lambda x: isinstance(x, int) and not isinstance(x, bool)  # noqa: E731
    ranged = all(x.lstrip("-").isdigit() for x in (lo, hi))
    low, high = (min(int(lo), int(hi)), max(int(lo), int(hi))) if ranged else (None, None)

    def bad(why):
        return ValueError(f"{code}: roll {roll!r} {why}")

    def value(x):  # a rolled number: inside the table range
        if not num(x):
            raise bad("must be a whole number")
        if ranged and not low <= x <= high:
            raise bad(f"is outside the table range {low}-{high}")
        return x

    def fixed(x, want):  # a part the game does not roll: may only repeat the table value
        if x is not None and x != want:
            raise bad(f"cannot change the fixed value {want}")
        return want

    def same_skill(name):  # a named skill must be the one the table row names, if it names one
        if not isinstance(name, str):
            raise bad("must name a skill")
        if par and t.skill_id(name) != t.skill_id(par):
            raise bad(f"names another skill than the table's {par}")
        return t.skill_id(name)

    name = roll if isinstance(roll, str) else roll[0] if isinstance(roll, list) and roll else None
    extra = roll[1:] if isinstance(roll, list) else []
    if isinstance(roll, list) and not 1 <= len(roll) <= 3 or not (roll is None or num(roll) or isinstance(
            roll, (str, list))):
        raise bad("is not a number, a name or [name, value]")
    out = []
    for i in range(1, 8):
        f = _num(p.get(f"func{i}"))
        if not f:
            continue
        stat = p.get(f"stat{i}", "")
        sid = _sid(t, stat) if stat else None
        default = _num(hi, _num(lo))
        if f in (1, 2, 3, 5, 6, 7, 8, 10, 14, 21):  # a plain rolled value
            v = default if roll is None else value(roll)
            if f in (1, 2, 3, 8):
                out.append((sid, 0, v))
            elif f in (5, 6):  # a weapon holds only the stats of the damage its base has; other items all three
                w = fx.get("weapon")  # (game-written saves: Short Sword mindamage, Yari secondary_*, rings all three)
                out += [(_sid(t, s), 0, v) for s, col in DAMAGE[f] if w is None or _num(w.get(col))]
            elif f == 7:
                out += [(_sid(t, "item_maxdamage_percent"), 0, v), (_sid(t, "item_mindamage_percent"), 0, v)]
            elif f == 10:  # skill tab: table param class*3+tab is stored as layer class<<3|tab (game-written saves)
                out.append((sid, _num(par) // 3 << 3 | _num(par) % 3, v))
            elif f == 14:
                fx["sockets"] = v
            else:
                out.append((sid, _num(p.get(f"val{i}")), v))
        elif f in (22, 24):  # a rolled value with a skill (22) or numeric (24) parameter from the table
            if f == 22:
                skill = t.skill_id(par) if name is None else same_skill(name)
            else:
                skill = fixed(None if name is None or num(roll) else _num(name, -1), _num(par))
            v = value(roll) if num(roll) else value(extra[0]) if extra else default
            if len(extra) > 1:
                raise bad("has too many parts")
            out.append((sid, skill, v))
        elif f in (11, 19):  # skill events and charges: param = skill << 6 | level; chance/charges and level fixed
            if num(roll):
                raise bad("must name the skill")
            skill = t.skill_id(par) if name is None else same_skill(name)
            n = fixed(extra[0] if extra else None, _num(lo))
            level = fixed(extra[1] if len(extra) > 1 else None, _num(hi))
            out.append((sid, skill << 6 | level, n if f == 11 else n | n << 8))  # charges: current | max << 8
        elif f == 12:  # a skill from the id range lo-hi at level par
            if name is None or num(roll):
                raise ValueError(f"{code}: pick the skill, e.g. \"{code}\": \"<skill name>\"")
            skill = t.skill_id(name)
            if ranged and not low <= skill <= high:
                raise bad(f"is not one of the skills this property can roll (ids {low}-{high})")
            out.append((sid, skill, fixed(extra[0] if extra else None, _num(par))))
        elif f in (15, 16, 17):
            out.append((sid, 0, fixed(roll, _num(lo) if f == 15 else _num(hi) if f == 16 else _num(par))))
        elif f in (20, 23):
            fixed(roll, None)
            if f == 20:
                out.append((_sid(t, "item_indesctructible"), 0, 1))
            else:
                fx["ethereal"] = True
        elif f == 26:  # a random class skill: +par to it and a chance to cast it
            if name is None or num(roll):
                raise ValueError(f"{code}: pick the skill, e.g. \"{code}\": \"<skill name>\"")
            skill = t.skill_id(name)
            # shortcut: the class comes from the code's prefix (sorc-skill-rand-ctc: sor); read it from the mod's
            # code if a property without a class prefix ever uses function 26
            want = code.split("-")[0][:3].lower()
            if next(r for r in t.skills if int(r["*Id"]) == skill).get("charclass", "").lower() != want:
                raise bad(f"is not a skill of class '{want}'")
            chance = fixed(extra[0] if extra else None, _num(lo))
            level = fixed(extra[1] if len(extra) > 1 else None, _num(hi))
            out += [(_sid(t, "item_singleskill"), skill, _num(par)), (_sid(t, "item_skilloncast"), skill << 6 | level,
                                                                     chance)]
        elif f == 36:  # class skill levels: param = class id in the range lo-hi
            if num(roll) or extra:
                raise bad("must name a class")
            c = t.class_id(name) if name else cls
            if ranged and not low <= c <= high:
                raise bad(f"is not a class this property can roll (ids {low}-{high})")
            out.append((sid, c, _num(p.get(f"val{i}"))))
        else:
            raise ValueError(f"{code}: property function {f} is not supported")
    return out


def _entries(row: dict, keys: list[tuple[str, str, str, str]]) -> list[tuple]:
    return [tuple(row.get(k, "") for k in ks) for ks in keys if row.get(ks[0])]


UNIQUE_KEYS = [(f"prop{j}", f"par{j}", f"min{j}", f"max{j}") for j in range(1, 13)]
SET_KEYS = [(f"prop{j}", f"par{j}", f"min{j}", f"max{j}") for j in range(1, 10)]
SET_BONUS_KEYS = [[(f"aprop{j}{c}", f"apar{j}{c}", f"amin{j}{c}", f"amax{j}{c}") for c in "ab"] for j in range(1, 6)]
RUNE_KEYS = [(f"T1Code{j}", f"T1Param{j}", f"T1Min{j}", f"T1Max{j}") for j in range(1, 8)]
AFFIX_KEYS = [(f"mod{j}code", f"mod{j}param", f"mod{j}min", f"mod{j}max") for j in range(1, 4)]


def _extra(mods: dict) -> list[tuple]:
    """Property entries written out in a loadout: code -> value, [min, max], or [parameter, value(s)]."""
    out = []
    for c, v in mods.items():
        v = v if isinstance(v, list) else [v]
        par = str(v.pop(0)) if isinstance(v[0], str) else ""
        out.append((c, par, str(v[0]), str(v[-1])))
    return out


def _keyed(entries: list[tuple]) -> list[tuple[str, tuple]]:
    """(roll key, entry): a property code, 'code#2' for its second use on the item."""
    seen, out = {}, []
    for e in entries:
        seen[e[0]] = seen.get(e[0], 0) + 1
        out.append((e[0] if seen[e[0]] == 1 else f"{e[0]}#{seen[e[0]]}", e))
    return out


def _pick(rows: list[dict], col: str, name: str, keys, rolls: dict, what: str,
          types: set[str] = frozenset()) -> tuple[int, dict]:
    """The row named `name`. Rows sharing a name (the Rainbow Facets, affix tiers) are told apart by the named
    rolls, then by numeric rolls inside their ranges, then (affixes) by the item types they spawn on."""
    found = [(i, r) for i, r in enumerate(rows) if r.get(col, "").lower() == name.lower()]

    def fits(r, k, v):
        for c, p, lo, hi in _entries(r, keys):
            if c == k.split("#")[0]:
                if isinstance(v, str):
                    return p.lower() == v.lower()
                return not isinstance(v, int) or _num(lo, v) <= v <= _num(hi, v)
        return False

    for k, v in rolls.items():
        if len(found) > 1:
            found = [(i, r) for i, r in found if fits(r, k, v)] or found
    if len(found) > 1:
        found = [(i, r) for i, r in found if r.get("spawnable") == "1"] or found
    if len(found) > 1 and types:
        found = [(i, r) for i, r in found if {r.get(f"itype{j}") for j in range(1, 8)} & types
                 and not {r.get(f"etype{j}") for j in range(1, 6)} & types] or found
    if not found:
        raise KeyError(f"no {what} '{name}'")
    if len(found) > 1:
        raise KeyError(f"{len(found)} {what} rows are named '{name}'; tell them apart with a named roll")
    return found[0]


def _types(t: Tables, row: dict) -> set[str]:
    types = {k for k in (row.get("type"), row.get("type2")) if k}
    rows = {r["Code"]: r for r in t.rows("itemtypes") if r.get("Code")}
    todo = list(types)
    while todo:
        r = rows.get(todo.pop(), {})
        for e in (r.get("Equiv1"), r.get("Equiv2")):
            if e and e not in types:
                types.add(e)
                todo.append(e)
    return types


def _corruption(t: Tables, code: str, quality: int, unique: str | None, spec: dict) -> list[tuple]:
    """Entries for one corruption outcome of the mod's cube recipes: corrupt <outcome>, corruptnum and the outcome's
    mods. Name the mods you want ({"sockets": n} is the socket outcome); fixed-value mods are filled in."""
    mods = dict(spec.get("mods", {}))
    if "sockets" in spec:
        mods["sock"] = spec["sockets"]
    accept = {a.lower() for a in _types(t, t.items[code][1]) | {code} | ({unique} if unique else set())}
    best = None
    for r in t.rows("cubemain"):
        got = [(r.get(f"mod {i}"), r.get(f"mod {i} param", ""), r.get(f"mod {i} min", ""), r.get(f"mod {i} max", ""))
               for i in range(1, 6) if r.get(f"mod {i}")]
        inp = [x.strip().lower() for x in r.get("input 1", "").split(",")]
        if not got or got[0][0] != "corrupt" or inp[0] not in accept:
            continue
        rest = {g[0]: g for g in got[1:] if g[0] != "corruptnum"}
        if not set(mods) <= set(rest) or any(rest[k][2] != rest[k][3] for k in set(rest) - set(mods)) or                 any(not _num(rest[k][2]) <= v <= _num(rest[k][3]) for k, v in mods.items()):
            continue
        rank = (-(len(rest) - len(mods)), ("nor" in inp) == (quality <= 3))
        if best is None or rank > best[0]:
            best = (rank, got)
    if best is None:
        raise ValueError(f"{code}: no corruption outcome for this item has the mods {mods} in range")
    return [(c, p, str(mods[c]), str(mods[c])) if c in mods else (c, p, lo, hi) for c, p, lo, hi in best[1]]


def _where(t: Tables, spec: dict) -> tuple[int, int, int, int, int]:
    """(location, equip slot, column, row, page) for a loadout item."""
    if "slot" in spec:
        if spec["slot"] not in SLOTS:
            raise ValueError(f"unknown slot '{spec['slot']}' (slots: {', '.join(SLOTS)})")
        return 1, SLOTS[spec["slot"]], SLOTS[spec["slot"]], 0, 0  # an equipped record repeats its slot as column
    if "at" in spec:
        return 0, 0, spec["at"][0], spec["at"][1], spec.get("page", 1)
    raise ValueError(f"item {spec} needs a 'slot' or an 'at' position")


ITEM_KEYS = {"unique", "set", "runeword", "base", "magic", "prefix", "suffix", "rare", "name_ids", "normal", "rolls",
             "mods", "add", "corrupted", "sockets", "socket_count", "ethereal", "ilvl", "quantity", "slot", "at",
             "page"}
DERIVED = range(4, 14)  # statpts..experience: computed from level, stats and skills


def build_item(t: Tables, spec: dict | str, cls: int, rng: random.Random, where=None) -> dict:
    """The record fields (with socket children) for one loadout item."""
    if isinstance(spec, str):
        spec = {"normal": spec}
    unknown = set(spec) - ITEM_KEYS
    if unknown or set(spec.get("corrupted", {})) - {"mods", "sockets"}:
        raise ValueError(f"{spec}: unknown keys {sorted(unknown) or sorted(set(spec['corrupted']) - {'mods', 'sockets'})}")
    rolls = dict(spec.get("rolls", {}))
    entries, bonus, it = [], [], {"version": ITEM_VERSION, "mode": 10}
    unique = None
    if "unique" in spec:
        qid, row = _pick(t.rows("uniqueitems"), "index", spec["unique"], UNIQUE_KEYS, rolls, "unique item")
        code, it["quality"], it["qid"], unique = row["code"], 7, qid, row["index"]
        entries = _entries(row, UNIQUE_KEYS)
    elif "set" in spec:
        qid, row = _pick(t.rows("setitems"), "index", spec["set"], SET_KEYS, rolls, "set item")
        code, it["quality"], it["qid"] = row["item"], 5, qid
        entries = _entries(row, SET_KEYS)
        bonus = [_entries(row, keys) for keys in SET_BONUS_KEYS]
    elif "runeword" in spec:
        rid, row = _pick(t.rows("runes"), "*Rune Name", spec["runeword"], RUNE_KEYS, {}, "runeword")
        code, it["quality"] = t.base(spec["base"]), 2
        it["runeword"] = 0x5000 | (rid + 27)  # what the game writes back (observed)
        runes = [row[f"Rune{j}"] for j in range(1, 7) if row.get(f"Rune{j}")]
        if spec.get("sockets", runes) != runes:
            raise ValueError(f"{spec['runeword']} takes the runes {runes}")
        spec = {**spec, "sockets": runes}
        entries = _entries(row, RUNE_KEYS)
    elif "magic" in spec:
        code, it["quality"] = t.base(spec["magic"]), 4
        pre, suf = t.raw_affixes
        ids = []
        for key, rows in (("prefix", pre), ("suffix", suf)):
            if key not in spec:
                ids.append(0)
                continue
            i, row = _pick(rows, "Name", spec[key], AFFIX_KEYS, rolls, f"magic {key}",
                           _types(t, t.items[code][1]) | {code})
            ids.append(i)
            entries += _entries(row, AFFIX_KEYS)
        it["prefix"], it["suffix"] = ids
    elif "rare" in spec:  # shortcut: the name ids are not mapped to rare names yet; default ids seen on a game rare
        code, it["quality"] = t.base(spec["rare"]), 6
        it["rare_name1"], it["rare_name2"] = spec.get("name_ids", (194, 140))
        for i in range(8):
            it[f"affix{i}"] = None
        entries = _extra(spec.get("mods", {}))
        rolls = {}
    else:
        code, it["quality"] = t.base(spec["normal"]), 2
    kind, base = t.items[code]
    entries = entries + _extra(spec.get("add", {}))
    if "corrupted" in spec:
        entries = entries + _corruption(t, code, it["quality"], unique, spec["corrupted"])
    keyed = _keyed(entries)
    unknown = set(rolls) - {k for k, _ in keyed}
    if unknown:
        raise ValueError(f"{spec}: rolls {sorted(unknown)} are not properties of this item ({[k for k, _ in keyed]})")
    fx, stats = ({"weapon": base} if kind == "weapons" else {}), {}
    for k, (c, par, lo, hi) in keyed:
        for s, p, v in _prop_stats(t, c, par, lo, hi, rolls.get(k), cls, fx):
            stats[s, p] = stats.get((s, p), 0) + v
    for head, group in GROUPS.items():  # a grouped stat is saved with all its members
        for s, p in [k for k in stats if k[0] in group]:
            for m in group:
                stats.setdefault((m, p), 0)
    it["props"] = [[s, p if t.stats[s].get("Save Param Bits") else None, v] for (s, p), v in sorted(stats.items())]
    if "runeword" in spec:
        it["props"], it["rw_props"] = [], it["props"]
    if bonus:
        it["set_mask"] = 0
        for i, b in enumerate(bonus):
            if b:
                it["set_mask"] |= 1 << i
                bs = {}
                for c, par, lo, hi in b:
                    for s, p, v in _prop_stats(t, c, par, lo, hi, None, cls, fx):
                        bs[s, p] = bs.get((s, p), 0) + v
                it[f"set_props{i}"] = [[s, p if t.stats[s].get("Save Param Bits") else None, v]
                                       for (s, p), v in sorted(bs.items())]
    fillers = spec.get("sockets", [])
    corrupt = spec.get("corrupted", {}).get("sockets")
    if corrupt is not None:  # the corruption sets the count; _corruption checked it against the recipe
        sockets = limit = corrupt
        if spec.get("socket_count", corrupt) != corrupt:
            raise ValueError(f"{code}: socket_count {spec['socket_count']} disagrees with the corruption's {corrupt}")
    else:
        sockets = max(fx.get("sockets", 0), len(fillers), spec.get("socket_count", 0))
        limit = max(_num(base.get("gemsockets")), fx.get("sockets", 0))
    if sockets > limit:
        raise ValueError(f"{code} has at most {limit} sockets; more need a corruption")
    if len(fillers) > sockets:
        raise ValueError(f"{code}: {len(fillers)} socket fillers for {sockets} sockets")
    eth = spec.get("ethereal", False) or fx.get("ethereal", False)
    loc, equip, x, y, page = where or _where(t, spec)
    it.update(flags=0x880010 | (SOCKETED if sockets else 0) | (ETHEREAL if eth else 0)
              | (RUNEWORD if "runeword" in spec else 0), location=loc, equip=equip, x=x, y=y, page=page, code=code,
              filled=len(fillers), seed=rng.getrandbits(32), ilvl=spec.get("ilvl", 99),
              gfx=0 if code in ("amu", "rin", "cm1", "cm2", "cm3", "jew") else None, class_info=None,
              guid=rng.getrandbits(128), qty_flag=int(base.get("stackable") == "1"), end_bits=0)
    if kind == "armor":
        ed = any(e[0] == "ac%" for e in entries)  # an item with enhanced defense has the maximum base defense + 1
        it["defense"] = _num(base.get("maxac")) + ed + _num(t.stats[31].get("Save Add"))
    if kind in ("armor", "weapons"):
        dur = 0 if base.get("nodurability") == "1" else _num(base.get("durability"))
        it["max_dur"] = it["dur"] = dur // 2 + 1 if eth and dur else dur
    if base.get("stackable") == "1":
        it["quantity"] = spec.get("quantity", _num(base.get("maxstack"), 1) or 1)
    if base.get("AdvancedStashStackable") == "1":
        it["stack_bit"] = 1
    if sockets:
        it["sockets"] = sockets
    it["children"] = [_child(t, f, cls, rng, i) for i, f in enumerate(fillers)]
    return it


def _simple(t: Tables, code: str, loc: int, x: int, rng: random.Random) -> dict:
    """A simple record (gem, rune, potion) as the game writes one: its bit after the guid is set when it stacks."""
    stacks = _stacks(t.items[code][1])
    return {"flags": 0xA80010, "version": ITEM_VERSION, "mode": 10, "location": loc, "equip": 0, "x": x, "y": 0,
            "page": 0, "code": code, "guid": rng.getrandbits(128), "simple_bit": int(stacks), "children": [],
            **({"quantity": 0} if stacks else {})}


def _child(t: Tables, spec: dict | str, cls: int, rng: random.Random, i: int) -> dict:
    """A socket filler at save location 6; gems and runes are written as simple records, like the game does."""
    if isinstance(spec, dict):
        return build_item(t, spec, cls, rng, (6, 0, i, 0, 0))
    return _simple(t, t.base(spec), 6, i, rng)


def build_belt(t: Tables, belt: str | list, specs: list, rng: random.Random) -> list[dict]:
    """Records at save location 2 for a loadout's "belt": one name or code fills every slot of the equipped belt, a
    list fills slot by slot (null leaves a slot empty). The column is the slot, row * 4 + column, as the game saves."""
    worn = [s for s in specs if isinstance(s, dict) and s.get("slot") == "belt"]
    if not worn:
        raise ValueError("'belt' needs a belt item in the 'belt' slot")
    n = t.belt_slots(build_code(t, worn[0]))
    if not isinstance(belt, (str, list)):
        raise ValueError("'belt' is an item name or code, or a list of them (null for an empty slot)")
    fill = [belt] * n if isinstance(belt, str) else belt
    if len(fill) > n:
        raise ValueError(f"'belt': {len(fill)} items for the {n} slots of the equipped belt")
    beltable = {r["Code"] for r in t.rows("itemtypes") if r.get("Beltable") == "1"}
    out = []
    for i, name in enumerate(fill):
        if name is None:
            continue
        code = t.base(name)
        if not _types(t, t.items[code][1]) & beltable:
            raise ValueError(f"'belt': {name} does not go in a belt")
        out.append(_simple(t, code, 2, i, rng))
    return out


def _check_grid(t: Tables, specs: list[dict]) -> None:
    taken = {}
    for s in specs:
        if "at" not in s:
            continue
        code = build_code(t, s)
        r = t.items[code][1]
        for dx in range(_num(r.get("invwidth"), 1)):
            for dy in range(_num(r.get("invheight"), 1)):
                cell = (s.get("page", 1), s["at"][0] + dx, s["at"][1] + dy)
                if cell in taken:
                    raise ValueError(f"{code} at {s['at']} overlaps {taken[cell]}")
                taken[cell] = code


def build_code(t: Tables, spec: dict) -> str:
    if "unique" in spec:
        return next(r["code"] for r in t.rows("uniqueitems") if r["index"].lower() == spec["unique"].lower())
    if "set" in spec:
        return next(r["item"] for r in t.rows("setitems") if r["index"].lower() == spec["set"].lower())
    return t.base(spec.get("base") or spec.get("magic") or spec.get("rare") or spec.get("normal"))


MERC_KEYS = {"hireling", "type", "difficulty", "level", "name_id", "items"}
DIFFICULTIES = ("normal", "nightmare", "hell")


def merc_rows(t: Tables, type_id: int) -> list[dict]:
    """The expansion hireling.txt rows of one mercenary type (the header's type id), by hire level."""
    return sorted((r for r in t.rows("hireling") if r.get("Version") == "100" and r.get("Id") == str(type_id)),
                  key=lambda r: _num(r["Level"]))


def _skills(rows: list[dict]) -> list[str]:
    return [rows[0][f"Skill{j}"] for j in range(1, 7) if rows[0].get(f"Skill{j}")]


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _subtype(rows: list[dict]) -> str:
    """The hireling.txt subtype without its difficulty ('HolyFreeze-Hell' -> 'holyfreeze'), compared loosely."""
    return _norm(rows[0].get("*SubType") or "").removesuffix(DIFFICULTIES[_num(rows[0]["Difficulty"], 1) - 1])


def merc_label(rows: list[dict]) -> str:
    return (f"{rows[0]['Hireling']} {rows[0].get('*SubType') or DIFFICULTIES[_num(rows[0]['Difficulty'], 1) - 1]} "
            f"(id {rows[0]['Id']}: {', '.join(_skills(rows))})")


def merc_exp(rows: list[dict], level: int) -> int:
    """Experience of a mercenary at a level: Exp/Lvl of the row it has reached x level^2 x (level + 1); the
    game-written level-98 mercenaries carry exactly this."""
    return _num([r for r in rows if _num(r["Level"]) <= level][-1]["Exp/Lvl"]) * level * level * (level + 1)


def merc_level(rows: list[dict], exp: int) -> int:
    return max((n for n in range(_num(rows[0]["Level"]), 99) if merc_exp(rows, n) <= exp), default=0)


def build_mercenary(t: Tables, spec: dict, char_level: int, cls: int, rng: random.Random) -> tuple[tuple, list[dict]]:
    """(header fields dead, id, name id, type, experience; the item records) for a loadout's "mercenary" block."""
    if not isinstance(spec, dict) or set(spec) - MERC_KEYS:
        raise ValueError(f"mercenary: a block with keys from {sorted(MERC_KEYS)}")
    diff = str(spec.get("difficulty", "Hell")).lower()
    if diff not in DIFFICULTIES:
        raise ValueError(f"mercenary difficulty '{diff}': one of {', '.join(DIFFICULTIES)}")
    want = _norm(str(spec.get("type", "")))
    types = {}
    for r in t.rows("hireling"):
        # Act 0 rows cannot be hired: the game asserts (mc != 0, SUnitProxy.cpp) loading such a mercenary
        if (r.get("Version") == "100" and r.get("Difficulty") == str(DIFFICULTIES.index(diff) + 1)
                and 1 <= _num(r.get("Act")) <= 5):
            types.setdefault(int(r["Id"]), merc_rows(t, int(r["Id"])))
    mine = {i: rows for i, rows in types.items() if _norm(rows[0]["Hireling"]) == _norm(str(spec.get("hireling", "")))}
    found = ([i for i, rows in mine.items() if _subtype(rows) == want]  # a subtype first: skills repeat across types
             or [i for i, rows in mine.items() if want in map(_norm, _skills(rows))]) if want else list(mine)
    if len(found) != 1:
        raise ValueError(f"mercenary {spec.get('hireling')!r} {spec.get('type', '')!r}: "
                         f"{'several types match, give a type' if found else 'no such type'} (a subtype or a skill); "
                         f"the {diff} types are "
                         + "; ".join(merc_label(rows) for i, rows in sorted(types.items())))
    rows = types[found[0]]
    level, top = spec.get("level", min(char_level, 98)), min(char_level, 98)
    if not isinstance(level, int) or isinstance(level, bool) or not _num(rows[0]["Level"]) <= level <= top:
        raise ValueError(f"mercenary level {level}: a {merc_label(rows)} is hired from level {rows[0]['Level']} and "
                         f"stays at most the character's level and 98")
    first, last = (re.search(r"\d+$", rows[0].get(k) or "") for k in ("NameFirst", "NameLast"))
    names = int(last[0]) - int(first[0]) + 1 if first and last else 1
    name_id = spec.get("name_id", 0)
    if not isinstance(name_id, int) or isinstance(name_id, bool) or not 0 <= name_id < names:
        raise ValueError(f"mercenary name_id {name_id}: 0-{names - 1} ({rows[0].get('NameFirst')} on)")
    mon = t.rows("monstats")[int(rows[0]["Class"])]
    arms = {"right_hand": mon.get("rightArmItemType", ""), "left_hand": mon.get("leftArmItemType", "")}
    one_hand = mon.get("canNotUseTwoHandedItems") == "1"
    locs = {r["Code"]: (r.get("BodyLoc1"), r.get("BodyLoc2")) for r in t.rows("itemtypes") if r.get("Code")}
    items, taken = [], set()
    for s in spec.get("items", []):
        slot = s.get("slot") if isinstance(s, dict) else None
        if slot not in t.merc_slots or slot in taken:
            raise ValueError(f"mercenary item {s}: needs a free 'slot' of {', '.join(sorted(t.merc_slots))}")
        taken.add(slot)
        it = build_item(t, s, cls, rng)
        row = t.items[it["code"]][1]
        kinds = _types(t, row)
        ok = (arms[slot] in kinds and not (one_hand and row.get("2handed") == "1") if slot in arms
              else any(BODYLOCS[slot] in locs.get(k, ()) for k in kinds))
        if not ok:
            raise ValueError(f"a {merc_label(rows)} cannot wear {row.get('name') or row['code']} in {slot} (arms: "
                             f"right {arms['right_hand'] or 'none'}, left {arms['left_hand'] or 'none'}"
                             f"{', one-handed only' if one_hand else ''})")
        items.append(it)
    return (0, rng.getrandbits(32) | 1, name_id, found[0], merc_exp(rows, level)), items


# ---- progress: open difficulties, waypoints and quests (knowledge/saves.md, "Quests and waypoints")

QUESTS, WAYPOINTS = 0x193, 0x2BD
QUEST_HEAD, WAYPOINT_HEAD = b"Woo!\x06\0\0\0\x2a\x01", b"WS\x01\0\0\0\x50\0"  # marker, version, section size
PROGRESS = {"none": 0, "nightmare": 1, "hell": 2, "all": 3}  # difficulties finished
# one difficulty of a game-written character that finished every quest (0x81 on word 37: Anya's scroll read)
DONE = (1,) * 29 + (0, 0, 0, 1, 0, 0, 1, 1, 0x81, 1, 1, 0x401, 0x8001) + (0,) * 6
ALL_WAYPOINTS = (1 << 39) - 1
# retail rewards per finished difficulty: stat points (Lam Esen), skill points (Den of Evil, Radament, Izual 2), life
REWARDS = (5, 4, 20)  # (Golden Bird); the game grants none on load, so the writer adds them to the totals


def read_progress(data: bytes) -> dict:
    """The progression byte, current-difficulty bytes, quest words (3 x 48) and waypoint bits (3 x 39) of a save."""
    q, w = data[QUESTS:QUESTS + 298], data[WAYPOINTS:WAYPOINTS + 80]
    if q[:10] != QUEST_HEAD or w[:8] != WAYPOINT_HEAD:
        raise ValueError("no quest ('Woo!') or waypoint ('WS') section at the known offsets")
    wps = [w[8 + 24 * k:32 + 24 * k] for k in range(3)]
    if any(p[:2] != b"\2\1" or any(p[7:]) for p in wps):
        raise ValueError("a waypoint record is not 02 01, 5 bytes of bits, then zeros")
    return {"progression": data[0x15], "current": bytes(data[0x98:0x9B]),
            "quests": [list(struct.unpack_from("<48H", q, 10 + 96 * k)) for k in range(3)],
            "waypoints": [int.from_bytes(p[2:7], "little") for p in wps]}


def write_progress(data: bytearray, p: dict) -> None:
    data[0x15], data[0x98:0x9B] = p["progression"], p["current"]
    data[QUESTS + 10:QUESTS + 298] = b"".join(struct.pack("<48H", *words) for words in p["quests"])
    data[WAYPOINTS + 8:WAYPOINTS + 80] = b"".join(b"\2\1" + n.to_bytes(5, "little") + bytes(17) for n in p["waypoints"])


def progress(done: int) -> dict:
    """`done` difficulties finished (every quest and waypoint); the character stands in act 1 of the next one, or of
    Hell when all three are done. 0 is a new character's progress."""
    return {"progression": 5 * done, "current": bytes(0x80 if k == min(done, 2) else 0 for k in range(3)),
            "quests": [list(DONE) if k < done else [0] * 48 for k in range(3)],
            "waypoints": [ALL_WAYPOINTS if k < done else 1 for k in range(3)]}


def find_templates(folder: str | Path, t: Tables) -> dict[int, Path]:
    """class id -> the highest-level, newest game-written version-6 save in the folder (searched recursively)."""
    best = {}
    for f in Path(folder).rglob("*.d2s"):
        try:
            data = f.read_bytes()
            Sections(t, data, f)
        except (OSError, ValueError, KeyError, IndexError, struct.error):
            continue
        key = (data[0x1B], f.stat().st_mtime)
        if data[0x18] not in best or key > best[data[0x18]][0]:
            best[data[0x18]] = (key, f)
    return {c: f for c, (_, f) in best.items()}


def write_character(t: Tables, loadout: dict, template: str | Path, out_dir: str | Path,
                    rng: random.Random | None = None) -> Path:
    """Writes <out_dir>/<name>.d2s and .d2rl from a game-written template of the loadout's class."""
    rng = rng or random.Random()
    cls = t.class_id(loadout["class"])
    template = Path(template)
    if template.is_dir():
        found = find_templates(template, t)
        if cls not in found:
            raise FileNotFoundError(f"no game-written {t.classes[cls]['class']} save in {template} (found: "
                                    f"{', '.join(t.classes[c]['class'] for c in sorted(found)) or 'none'})")
        template = found[cls]
    data = bytearray(template.read_bytes())
    sec = Sections(t, bytes(data), template)
    if data[0x18] != cls:
        raise ValueError(f"{template} is a {t.classes[data[0x18]]['class']}, not a {t.classes[cls]['class']}")
    name = loadout["name"]
    if not (2 <= len(name) <= 15 and name.isascii() and name.replace("_", "").replace("-", "").isalpha()):
        raise ValueError(f"character name '{name}': 2-15 letters, '-' or '_'")
    dest = Path(out_dir) / f"{name}.d2s"
    if dest.exists() or dest.with_suffix(".d2rl").exists():  # early, friendly; _publish_new re-checks atomically
        raise FileExistsError(f"{dest} exists; pick another name (this tool never overwrites a character)")
    level = loadout.get("level", data[0x1B])
    if not isinstance(level, int) or isinstance(level, bool) or not 1 <= level <= 99:
        raise ValueError("level must be 1-99")
    done = loadout.get("progress", "all")
    done = PROGRESS.get(done) if isinstance(done, str) else None
    if done is None:
        raise ValueError(f"progress must be one of {', '.join(PROGRESS)}")
    read_progress(data)  # the template must have the known quest and waypoint layout
    stat_q, skill_q, life_q = (done * r for r in REWARDS)  # quest rewards: in the totals once, never pending
    cs = t.classes[cls]
    base = {"strength": _num(cs["str"]), "dexterity": _num(cs["dex"]), "vitality": _num(cs["vit"]),
            "energy": _num(cs["int"])}
    given = {k.lower(): v for k, v in loadout.get("stats", {}).items()}
    attrs = {k: given.pop(k, b) for k, b in base.items()}
    spent = sum(attrs[k] - base[k] for k in base)
    budget = (level - 1) * _num(cs["StatPerLevel"]) + stat_q
    if spent > budget or any(attrs[k] < base[k] for k in base):
        raise ValueError(f"stats {attrs} need {spent} points; a level {level} {cs['class']} has {budget} "
                         f"above the base {base} ({stat_q} of them from quests)")
    vit, energy = attrs["vitality"] - base["vitality"], attrs["energy"] - base["energy"]
    life = life_q + base["vitality"] + _num(cs["hpadd"]) + ((level - 1) * _num(cs["LifePerLevel"]) + vit * _num(cs["LifePerVitality"])) / 4
    mana = base["energy"] + ((level - 1) * _num(cs["ManaPerLevel"]) + energy * _num(cs["ManaPerMagic"])) / 4
    stamina = _num(cs["stamina"]) + ((level - 1) * _num(cs["StaminaPerLevel"]) + vit * _num(cs["StaminaPerVitality"])) / 4
    exp = _num(next(r for r in t.rows("experience") if r["Level"] == str(level - 1))[cs["class"]])
    stats = dict(sec.stats)
    stats.update({0: attrs["strength"], 1: attrs["energy"], 2: attrs["dexterity"], 3: attrs["vitality"],
                  4: budget - spent, 6: int(life * 256), 7: int(life * 256), 8: int(mana * 256), 9: int(mana * 256),
                  10: int(stamina * 256), 11: int(stamina * 256), 12: level, 13: exp})
    for k, v in given.items():  # any other character stat by itemstatcost name, e.g. "gold"
        if k not in t.stat_ids:
            raise ValueError(f"stats: '{k}' is not a stat in itemstatcost")
        if t.stat_ids[k] in DERIVED:
            raise ValueError(f"stats: '{k}' follows from level, stats and skills; set the loadout's 'level' instead")
        stats[t.stat_ids[k]] = v
    own = sorted((r for r in t.skills if r.get("charclass") == cs["Code"]), key=lambda r: int(r["*Id"]))
    if len(own) != len(sec.skills()):
        raise ValueError(f"{len(own)} {cs['class']} skills in skills.txt but the save holds {len(sec.skills())}")
    points = {k.lower(): v for k, v in loadout.get("skills", {}).items()}
    names = {r["skill"].lower(): r for r in own}
    for k, v in points.items():
        r = names.get(k)
        if r is None:
            raise ValueError(f"'{k}' is not a {cs['class']} skill")
        if not 0 <= v <= _num(r.get("maxlvl"), 20) or _num(r.get("reqlevel")) > level:
            raise ValueError(f"{r['skill']}: {v} points at level {level} is not allowed")
        for j in range(1, 4):
            req = r.get(f"reqskill{j}")
            if req and v and not points.get(req.lower()):
                raise ValueError(f"{r['skill']} needs a point in {req}")
    skill_budget = (level - 1) * _num(cs["SkillsPerLevel"]) + skill_q
    if sum(points.values()) > skill_budget:
        raise ValueError(f"{sum(points.values())} skill points; a level {level} character has {skill_budget} "
                         f"({skill_q} of them from quests)")
    stats[5] = skill_budget - sum(points.values())
    stats = {k: v for k, v in stats.items() if v or k not in (4, 5)}  # the game omits zero unspent points
    specs = loadout.get("items", [])
    _check_grid(t, specs)
    items = [build_item(t, s, cls, rng) for s in specs]
    if loadout.get("belt") is not None:
        items += build_belt(t, loadout["belt"], specs, rng)
    merc = loadout.get("mercenary")
    if merc is not None and sec.jf is None:
        raise ValueError(f"{template} has no mercenary section ('jf'; a Classic character?); pick a template that "
                         "can hire one, or drop the loadout's 'mercenary'")
    if merc is not None:
        merc_head, merc_items = build_mercenary(t, merc, level, cls, rng)
    tail = data[sec.items_end:]
    if merc is not None:  # the list after "jf", written whether or not the template had a mercenary
        tail = (data[sec.items_end:sec.jf + 2] + b"JM" + struct.pack("<H", len(merc_items))
                + b"".join(encode_tree(t, i) for i in merc_items) + data[sec.merc_end:])
    w = _Out()
    for k in sorted(stats):
        n = int(t.stats[k]["CSvBits"])
        if not isinstance(stats[k], int) or not 0 <= stats[k] < 1 << n:
            raise ValueError(f"stats: {t.stats[k]['Stat']} = {stats[k]} does not fit its {n} save bits")
        w.write(k, 16)
        w.write(stats[k], n)
    w.write(0xFFFF, 16)
    skills = bytes(points.get(r["skill"].lower(), 0) for r in own)
    data = (data[:sec.gf + 2] + w.bytes() + b"if" + skills + data[sec.jm:sec.jm + 2]
            + struct.pack("<H", len(items)) + b"".join(encode_tree(t, i) for i in items) + tail)
    if merc is not None:
        struct.pack_into("<HIHHI", data, 0xA1, *merc_head)
    data[0x12B:0x13B] = name.encode("ascii").ljust(16, b"\0")
    data[0x1B] = level
    data[0x28:0x68] = b"\xff\xff\0\0" * 16  # unbind hotkeys: the template's skills may have no points here
    write_progress(data, progress(done))
    if loadout.get("open_hell"):  # older loadouts: also opens Hell under a "progress" below "hell"
        data[0x15], data[0x98:0x9B] = 0x0F, b"\0\0\x80"  # every difficulty open, standing in Hell act 1
    side = template.with_suffix(".d2rl")
    d2s, d2rl = saves.seal(data, side.read_bytes() if side.exists() else None)
    _publish_new({dest: d2s, **({dest.with_suffix(".d2rl"): d2rl} if d2rl else {})})
    return dest


def _publish_new(files: dict[Path, bytes]) -> None:
    """Creates every file, never replacing one: each is written to a fresh temp file in its folder, then hard-linked
    to its final name, which fails if the name exists by then. On any failure the files made here are removed."""
    tmps, made = {}, []
    try:
        for f, b in files.items():
            tmp = f.with_name(f".{f.name}.{os.getpid()}.{random.getrandbits(32):08x}.tmp")
            with open(tmp, "xb") as fh:
                tmps[f] = tmp
                fh.write(b)
                fh.flush()
                os.fsync(fh.fileno())
        for f, b in files.items():
            try:
                os.link(tmps[f], f)
            except FileExistsError:
                raise FileExistsError(f"{f} exists; pick another name (this tool never overwrites a character)")
            except OSError:  # no hard links on this volume: exclusive create, same no-replace guarantee
                with open(f, "xb") as fh:
                    made.append(f)
                    fh.write(b)
                    fh.flush()
                    os.fsync(fh.fileno())
                continue
            made.append(f)
    except BaseException:
        for f in made:
            f.unlink(missing_ok=True)
        raise
    finally:
        for tmp in tmps.values():
            tmp.unlink(missing_ok=True)


# ---- reading

def item_name(t: Tables, it: dict) -> str:
    q = it.get("quality")
    base = t.items[it["code"]][1].get("name") or it["code"]
    if q == 7:
        return f"{t.rows('uniqueitems')[it['qid']]['index']} ({base})"
    if q == 5:
        return f"{t.rows('setitems')[it['qid']]['index']} ({base})"
    if it["flags"] & RUNEWORD:
        return f"{t.rows('runes')[(it['runeword'] & 0xFFF) - 27]['*Rune Name']} ({base})"
    if q == 4:
        pre, suf = t.raw_affixes
        return " ".join(x for x in (pre[it["prefix"]]["Name"] if it["prefix"] else "", base,
                                    suf[it["suffix"]]["Name"] if it["suffix"] else "") if x)
    return {6: "rare ", 8: "crafted "}.get(q, "") + base


def describe(t: Tables, it: dict) -> str:
    names = {v: k for k, v in SLOTS.items()}
    where = (names.get(it["equip"], "?") if it["location"] == 1 else f"socket {it['x']}" if it["location"] == 6
             else f"belt {it['x']}" if it["location"] == 2
             else f"page {it['page']} at {it['x']},{it['y']}" if it["location"] == 0 else f"location {it['location']}")
    props = [p for k in ("props", "rw_props", *[f"set_props{i}" for i in range(5)]) for p in it.get(k) or []]
    tab = t.stat_ids.get("item_addskill_tab")

    def layer(s, p):  # a skill tab layer is class<<3|tab; older tool-written saves may hold a raw table param
        if s == tab and p & 7 < 3 and p >> 3 < len(t.classes):
            return f"[{t.classes[p >> 3]['Code']} tab {p & 7}]"
        return f"[{p}]" if p is not None else ""
    text = ", ".join(f"{t.stats[s]['Stat']}{layer(s, p)}={v}" for s, p, v in props)
    extra = (f" sockets {it['sockets']}" if it.get("sockets") else "") + (" ethereal" if it["flags"] & ETHEREAL else "") \
        + (f" x{it['quantity']}" if it.get("quantity") else "")
    return f"{where}: {item_name(t, it)}{extra}" + (f" | {text}" if text else "")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m modkit.save_items", description=__doc__.split("\n\n")[0])
    ap.add_argument("loadout", nargs="?", help="loadout JSON to apply")
    ap.add_argument("--excel", required=True, help="the mod's built excel folder (out/data/global/excel)")
    ap.add_argument("--template", help="a game-written .d2s of the loadout's class, or a save folder to search")
    ap.add_argument("--out", help="folder for the new character (default: the template's folder)")
    ap.add_argument("--decode", metavar="D2S", help="print a save's character, skills and items")
    ap.add_argument("--list-templates", metavar="FOLDER", help="print the template found for each class")
    ap.add_argument("--sheet", metavar="D2S", help="print the character sheet as JSON (modkit/char_sheet.py)")
    ap.add_argument("--text", action="store_true", help="with --sheet: the readable view instead of JSON")
    a = ap.parse_args(argv)
    t = Tables(a.excel)
    if a.list_templates:
        found = find_templates(a.list_templates, t)
        for i, c in enumerate(t.classes):
            print(f"{c['class']:12} {found.get(i, '-')}")
        return 0
    if a.sheet:
        from . import char_sheet
        sh = char_sheet.load(t, a.sheet)
        print(char_sheet.text(sh) if a.text else char_sheet.dumps(sh))
        return 0
    if a.decode:
        data = Path(a.decode).read_bytes()
        s = Sections(t, data, a.decode)
        cs = t.classes[data[0x18]]
        print(f"{data[0x12B:0x13B].rstrip(bytes(1)).decode('latin-1')}: level {data[0x1B]} {cs['class']}")
        print("  stats: " + ", ".join(f"{t.stats[k]['Stat']}={v >> 8 if k in range(6, 12) else v}"
                                     for k, v in sorted(s.stats.items())))
        own = sorted((r for r in t.skills if r.get("charclass") == cs["Code"]), key=lambda r: int(r["*Id"]))
        print("  skills: " + ", ".join(f"{r['skill']}={n}" for r, n in zip(own, s.skills()) if n))
        p = read_progress(data)
        quests = "/".join(str(sum(w & 1 for w in q)) for q in p["quests"])
        print(f"  progress: byte {p['progression']}; quest words done (normal/nightmare/hell) {quests}; waypoints "
              + "/".join(str(bin(n).count("1")) for n in p["waypoints"]) + " of 39")

        def show(items: list[dict], pad: str) -> None:
            for it in items:
                print(pad + describe(t, it))
                for c in it["children"]:
                    print(pad + "  " + describe(t, c))
        show(s.items, "  ")
        dead, mid, nid, typ, exp = struct.unpack_from("<HIHHI", data, 0xA1)
        if mid:
            rows = merc_rows(t, typ)
            print(f"  mercenary: {merc_label(rows) if rows else f'type {typ}'}, level "
                  f"{merc_level(rows, exp) if rows else '?'}, name id {nid}{', dead' if dead else ''}")
            show(s.merc_items, "    ")
        return 0
    if not (a.loadout and a.template):
        ap.error("give a loadout and --template, or --decode, or --list-templates")
    loadout = json.loads(Path(a.loadout).read_text("utf-8"))
    tpl = Path(a.template)
    dest = write_character(t, loadout, tpl, a.out or (tpl if tpl.is_dir() else tpl.parent))
    print(f"wrote {dest} and its .d2rl; load it once and use Save and Exit so the game rewrites the pair")
    return 0


if __name__ == "__main__":
    sys.exit(main())
