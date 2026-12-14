"""modkit.save_items.

Synthetic tests (run everywhere, CI included) use small tables and a template save authored below: no game files.
Evidence tests check the codec and the writer against game-written saves and a mod's built tables, which never go in
the repo; point two variables at them or those tests skip:
  MODKIT_SAVE_EXCEL     the mod's built data/global/excel folder
  MODKIT_SAVE_EVIDENCE  a folder of game-written version-6 saves: PdWarlock.d2s (template), the WL*.d2s characters
                        written from examples/save-loadouts and loaded in game, and a Sorceress save, searched
                        recursively"""
import contextlib
import hashlib
import io
import json
import os
import random
import shutil
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from modkit import save_items as si
from modkit import saves

ROOT = Path(__file__).resolve().parents[1]
LOADOUTS = ROOT / "examples" / "save-loadouts"
VERIFIED = ["WLTainted", "WLGoatman", "WLEcho", "WLCleave", "WLFire", "WLAbyss", "WLHexer", "WLBowHex"]
EXCEL, EVIDENCE = os.environ.get("MODKIT_SAVE_EXCEL"), os.environ.get("MODKIT_SAVE_EVIDENCE")
SKIP = "set MODKIT_SAVE_EXCEL (built excel folder) and MODKIT_SAVE_EVIDENCE (game-written saves) to run"
T = si.Tables(EXCEL) if EXCEL and EVIDENCE else None


def sidecar(d2s: bytes) -> bytes:
    """A minimal D2RL sidecar for a save (real ones name local plugins)."""
    side = bytearray(b"D2RL" + bytes(0x60))
    struct.pack_into("<I", side, 0x38, len(d2s))
    side[0x3C:0x5C] = hashlib.sha256(d2s).digest()
    return bytes(side)


# ---- synthetic: authored tables and template (invented names and numbers, shaped like a mod's tables)

def _tsv(header: str, *rows: str) -> str:
    return "\r\n".join([header.replace(" | ", "\t")] + [r.replace(" | ", "\t") for r in rows]) + "\r\n"


ITEM = "code | name | type | type2 | stackable | nodurability | durability | maxac | gemsockets | invwidth | invheight"
TABLES = {
    "itemstatcost": _tsv("Stat | *ID | Signed | Save Bits | Save Add | Save Param Bits | CSvBits",
                         *[f"{n} | {i} |  |  |  |  | {b}" for i, (n, b) in enumerate(
                             [("strength", 10), ("energy", 10), ("dexterity", 10), ("vitality", 10), ("statpts", 10),
                              ("newskills", 8), ("hitpoints", 21), ("maxhp", 21), ("mana", 21), ("maxmana", 21),
                              ("stamina", 21), ("maxstamina", 21), ("level", 7), ("experience", 32), ("gold", 25),
                              ("goldbank", 25)])],
                         "armorclass | 31 |  | 11 | 10 |  | ",
                         *[f"{n} | {i} |  | {b} | {a} |  | " for n, i, b, a in (
                             ("mindamage", 21, 11, 300), ("maxdamage", 22, 11, 300), ("secondary_mindamage", 23, 11, 300),
                             ("secondary_maxdamage", 24, 11, 300), ("item_throw_mindamage", 159, 8, 50),
                             ("item_throw_maxdamage", 160, 8, 50))],
                         "item_magicbonus | 80 |  | 9 | 100 |  | ",
                         "item_addclassskills | 83 |  | 3 |  | 3 | ", "item_fastercastrate | 105 |  | 7 |  |  | ",
                         "item_singleskill | 107 |  | 3 |  | 9 | ", "item_addskill_tab | 188 |  | 3 |  | 16 | ",
                         "item_numsockets | 194 |  | 4 |  |  | ",
                         "item_skillondeath | 196 |  | 7 |  | 16 | ", "item_skilloncast | 198 |  | 7 |  | 16 | ",
                         "corrupted | 361 |  | 8 |  |  | ", "corruptor | 362 |  | 12 |  |  | "),
    "properties": _tsv("code | func1 | stat1 | val1", "mag% | 1 | item_magicbonus | ", "cast1 | 1 | item_fastercastrate | ",
                       "death-skill | 11 | item_skillondeath | ", "tst-skill-rand-ctc | 26 |  | ",
                       "randclassskill | 36 | item_addclassskills | 2", "skilltab | 10 | item_addskill_tab | ",
                       "sock | 14 | item_numsockets | ",
                       "dmg-min | 5 |  | ", "dmg-max | 6 |  | ",
                       "corrupt | 1 | corrupted | ", "corruptnum | 1 | corruptor | "),
    "armor": _tsv(ITEM + " | belt", "tcp | Test Cap | helm |  | 0 | 0 | 12 | 5 | 2 | 2 | 2 | ",
                  "tsh | Test Sash | belt |  | 0 | 0 | 12 | 2 | 0 | 2 | 1 | 1"),
    "weapons": _tsv(ITEM + " | 2handed | mindam | maxdam | 2handmindam | 2handmaxdam | minmisdam | maxmisdam",
                    "tsp | Test Spear | spea |  | 0 | 0 | 50 |  | 0 | 2 | 4 | 1 |  |  | 9 | 15 |  | ",
                    "tbl | Test Blade | spea |  | 0 | 0 | 50 |  | 0 | 1 | 3 |  | 39 | 44 |  |  |  | ",
                    "tbs | Test Bastard | spea |  | 0 | 0 | 50 |  | 0 | 1 | 3 | 1 | 7 | 19 | 20 | 28 |  | ",
                    "tax | Test Thrower | spea |  | 0 | 0 | 50 |  | 0 | 1 | 3 |  | 4 | 7 |  |  | 7 | 8"),
    "misc": _tsv(ITEM, "r01 | Alpha Rune | rune |  | 0 | 1 |  |  |  | 1 | 1",
                 "cm1 | Small Charm | scha |  | 0 | 1 |  |  |  | 1 | 1",
                 "rvl | Test Rejuv | rpot |  | 0 | 1 |  |  |  | 1 | 1"),
    "itemtypes": _tsv("Code | Equiv1 | Equiv2 | BodyLoc1 | BodyLoc2 | Beltable", "helm | armo |  | head | head | ",
                      "armo |  |  |  |  | ", "rune | misc |  |  |  | ", "scha | misc |  |  |  | ",
                      "spea | weap |  | rarm | larm | ", "weap |  |  |  |  | ", "belt | armo |  | belt | belt | ",
                      "rpot | poti |  |  |  | ", "poti | misc |  |  |  | 1"),
    "hireling": _tsv("Hireling | *SubType | Version | Id | Class | Act | Difficulty | Level | NameFirst | NameLast | "
                     "Exp/Lvl | Skill1 | Skill2",
                     "Spearman | Guard-Hell | 0 | 7 | 1 | 2 | 3 | 1 | merc01 | merc05 | 90 | Jab | ",
                     "Spearman | Guard-Hell | 100 | 7 | 1 | 2 | 3 | 3 | merc01 | merc05 | 100 | Jab | Big Blast",
                     "Spearman | Fury-Hell | 100 | 8 | 1 | 2 | 3 | 3 | merc01 | merc05 | 100 | Jab | Fire Blast",
                     "Spearman | Fury-Normal | 100 | 9 | 1 | 2 | 1 | 1 | merc01 | merc05 | 100 | Jab | Fire Blast",
                     "Spearman | Off-Hell | 100 | 10 | 1 | 0 | 3 | 3 | merc01 | merc05 | 100 | Jab | "),  # act 0: not hirable
    "monstats": _tsv("Id | *hcIdx | rightArmItemType | leftArmItemType | canNotUseTwoHandedItems", "dummy | 0 |  |  | ",
                     "Expansion |  |  |  | ", "spearhire | 1 | spea | none | "),
    "uniqueitems": _tsv("index | code | spawnable | prop1 | par1 | min1 | max1 | prop2 | par2 | min2 | max2 | "
                        "prop3 | par3 | min3 | max3 | prop4 | par4 | min4 | max4 | prop5 | par5 | min5 | max5",
                        "Testing Cap | tcp | 1 | mag% |  | 20 | 50 | death-skill | Fire Blast | 100 | 20 | "
                        "tst-skill-rand-ctc | 2 | 3 | 10 | randclassskill |  | 0 | 0 | skilltab | 4 | 1 | 1"),
    "setitems": _tsv("index | item"),
    "runes": _tsv("Name | *Rune Name"),
    "magicprefix": _tsv("Name"),
    "magicsuffix": _tsv("Name"),
    "cubemain": _tsv("description | input 1 | mod 1 | mod 1 param | mod 1 min | mod 1 max | mod 2 | mod 2 param | "
                     "mod 2 min | mod 2 max | mod 3 | mod 3 param | mod 3 min | mod 3 max",
                     "corrupt: sockets | helm | corrupt |  | 32 | 32 | corruptnum |  | 1001 | 1001 | sock |  | 1 | 3",
                     "corrupt: cast | helm | corrupt |  | 5 | 5 | corruptnum |  | 1001 | 1001 | cast1 |  | 10 | 20"),
    "skills": _tsv("skill | *Id | charclass | reqlevel | reqskill1 | reqskill2 | reqskill3 | maxlvl",
                   "Fire Blast | 0 | tst | 1 |  |  |  | 20", "Big Blast | 1 | tst | 3 | Fire Blast |  |  | 20",
                   "Other Hit | 2 | oth | 1 |  |  |  | 20"),
    "charstats": _tsv("class | str | dex | int | vit | stamina | hpadd | LifePerLevel | StaminaPerLevel | ManaPerLevel | "
                      "LifePerVitality | StaminaPerVitality | ManaPerMagic | StatPerLevel | SkillsPerLevel",
                      "Tester | 20 | 15 | 10 | 25 | 80 | 30 | 8 | 4 | 6 | 12 | 4 | 8 | 5 | 1",
                      "Other | 30 | 20 | 10 | 25 | 90 | 30 | 8 | 4 | 6 | 12 | 4 | 8 | 5 | 1"),
    "playerclass": _tsv("Player Class | Code", "Tester | tst", "Other | oth"),
    "experience": _tsv("Level | Tester | Other", "0 | 0 | 0", "1 | 500 | 500", "2 | 1500 | 1500", "3 | 3750 | 3750"),
}


def synthetic_template(cls: int = 0, skills: int = 2) -> bytes:
    """A version-6 save as the codec sees it: header, gf stats, if skills, an empty JM list, the corpse list."""
    head = bytearray(0x341)  # the game's gf offset; the quests and waypoints are a new character's
    struct.pack_into("<II", head, 0, 0xAA55AA55, si.SAVE_VERSIONS[0])
    head[si.QUESTS:si.QUESTS + 10] = si.QUEST_HEAD
    for k in range(3):
        head[si.WAYPOINTS + 8 + 24 * k:si.WAYPOINTS + 11 + 24 * k] = b"\2\1\1"
    head[si.WAYPOINTS:si.WAYPOINTS + 8] = si.WAYPOINT_HEAD
    head[0x18], head[0x1B] = cls, 1
    head[0x12B:0x12F] = b"Tmpl"
    w = saves.BitWriter()
    for sid, n, v in ((0, 10, 20), (1, 10, 10), (2, 10, 15), (3, 10, 25), (12, 7, 1)):
        w.write(sid, 16)
        w.write(v, n)
    w.write(0xFFFF, 16)
    # the player's list, the corpse list, then no mercenary ("jf"), the golem and the trailer as the game writes them
    return bytes(head) + b"gf" + w.bytes() + b"if" + bytes(skills) + b"JM\0\0" + b"JM\0\0" + b"jfkf\0\1\0lf\0\0"


LOADOUT = {"class": "Tester", "name": "Synth", "level": 4, "stats": {"strength": 25, "vitality": 30},
           "skills": {"Fire Blast": 2, "Big Blast": 1},
           "items": [{"unique": "Testing Cap", "slot": "head",
                      "rolls": {"mag%": 35, "death-skill": "Fire Blast", "tst-skill-rand-ctc": "Big Blast"},
                      "corrupted": {"sockets": 3}, "sockets": ["Alpha Rune", "Alpha Rune", "Alpha Rune"]},
                     {"normal": "Small Charm", "at": [0, 0]}]}


CAP = {k: v for k, v in LOADOUT["items"][0].items() if k not in ("corrupted", "sockets")}


class Synthetic(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        (self.dir / "excel").mkdir()
        for name, text in TABLES.items():
            (self.dir / "excel" / f"{name}.txt").write_bytes(text.encode("latin-1"))
        self.t = si.Tables(self.dir / "excel")
        self.tmpl = self.dir / "Tmpl.d2s"
        self.tmpl.write_bytes(synthetic_template())
        self.tmpl.with_suffix(".d2rl").write_bytes(sidecar(self.tmpl.read_bytes()))
        self.out = self.dir / "out"
        self.out.mkdir()

    def write(self, loadout=None, **change):
        return si.write_character(self.t, {**(loadout or LOADOUT), **change}, self.tmpl, self.out, random.Random(3))

    def item(self, **change):
        return {**LOADOUT, "name": "Item", "items": [{**LOADOUT["items"][0], **change}]}

    def test_writes_a_character_that_reads_back(self):
        dest = self.write()
        data, side = dest.read_bytes(), dest.with_suffix(".d2rl").read_bytes()
        self.assertTrue(saves._pair_ok(data, side))
        sec = si.Sections(self.t, data)
        self.assertEqual((data[0x12B:0x13B].rstrip(b"\0"), data[0x18], data[0x1B]), (b"Synth", 0, 4))
        self.assertEqual({k: sec.stats.get(k) for k in (0, 3, 4, 5, 12, 13)},
                         {0: 25, 3: 30, 4: 20, 5: 12, 12: 4, 13: 3750})  # level 20 + quests 15 stat points, 3 + 12 skill
        self.assertEqual(sec.skills(), bytes([2, 1]))
        cap, charm = sec.items
        self.assertEqual((cap["sockets"], cap["filled"], [c["location"] for c in cap["children"]]), (3, 3, [6] * 3))
        props = {(s, p): v for s, p, v in cap["props"]}
        self.assertEqual(props[80, None], 35)
        self.assertEqual(props[196, 0 << 6 | 20], 100)  # Fire Blast level 20 on death, 100% (fixed by the table)
        self.assertEqual((props[107, 1], props[198, 1 << 6 | 10]), (2, 3))  # +2 Big Blast, 3% to cast it at 10
        self.assertEqual(props[83, 0], 2)  # the class skill bonus goes to the wearer's class
        self.assertEqual(props[188, 1 << 3 | 1], 1)  # skill tab param 4 (class 1, tab 1) is stored as layer class<<3|tab
        self.assertEqual((props[361, None], props[362, None]), (32, 1001))
        self.assertEqual((charm["code"], charm["x"], charm["y"]), ("cm1", 0, 0))
        self.assertEqual(b"".join(si.encode_tree(self.t, it) for it in sec.items), data[sec.jm + 4:sec.items_end])

    def belted(self, belt, name="Belted", items=None):
        items = [{"normal": "Test Sash", "slot": "belt"}] if items is None else items
        return self.write(name=name, items=items, belt=belt)

    def test_belt_fills_the_slots_of_the_equipped_belt(self):
        dest = self.belted("Test Rejuv")
        sec = si.Sections(self.t, dest.read_bytes())
        pots = [it for it in sec.items if it["location"] == 2]
        self.assertEqual([(p["code"], p["x"], p["y"], p["equip"], p["page"]) for p in pots],
                         [("rvl", i, 0, 0, 0) for i in range(8)])  # sash: belts.txt row 1, 8 boxes (D2R's stock)
        self.assertTrue(all((p["flags"], p["simple_bit"]) == (0xA80010, 0) for p in pots))  # not stackable
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            si.main(["--excel", str(self.dir / "excel"), "--decode", str(dest)])
        self.assertIn("belt 7: Test Rejuv", out.getvalue())
        sec = si.Sections(self.t, self.belted(["rvl", None, "Test Rejuv"], "Slots").read_bytes())
        self.assertEqual([p["x"] for p in sec.items if p["location"] == 2], [0, 2])
        (self.dir / "excel" / "belts.txt").write_text("name\tnumboxes\nbelt\t12\nsash\t4\n")  # a mod's own table wins
        self.assertEqual(len(si.build_belt(self.t, "rvl", [{"normal": "tsh", "slot": "belt"}], random.Random(1))), 4)

    def test_belt_refusals(self):
        for belt, items, msg in (("rvl", [], "needs a belt item"), (["rvl"] * 9, None, "9 items for the 8 slots"),
                                 ("Small Charm", None, "does not go in a belt"), ({"rvl": 1}, None, "or a list")):
            with self.subTest(msg), self.assertRaisesRegex(ValueError, msg):
                self.belted(belt, items=items)

    def test_cli_decodes_what_it_wrote(self):
        dest = self.write()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            si.main(["--excel", str(self.dir / "excel"), "--decode", str(dest)])
        self.assertIn("Synth: level 4 Tester", out.getvalue())
        self.assertIn("Testing Cap", out.getvalue())

    def merc(self, **change):
        return {**LOADOUT, "name": "Merc", "mercenary": {
            "hireling": "Spearman", "type": "Fury", "name_id": 2,
            "items": [{"normal": "Test Spear", "slot": "right_hand"}, CAP],
            **change}}

    def test_writes_the_mercenary(self):
        dest = self.write(self.merc())
        data = dest.read_bytes()
        sec = si.Sections(self.t, data)
        dead, mid, nid, typ, exp = struct.unpack_from("<HIHHI", data, 0xA1)
        self.assertEqual((dead, nid, typ, exp), (0, 2, 8, 100 * 4 * 4 * 5))  # level: the character's 4
        self.assertNotEqual(mid, 0)
        self.assertEqual([(i["code"], i["location"], i["equip"]) for i in sec.merc_items],
                         [("tsp", 1, 4), ("tcp", 1, 1)])
        self.assertEqual(b"".join(si.encode_tree(self.t, i) for i in sec.merc_items), data[sec.jf + 6:sec.merc_end])
        self.assertEqual(data[sec.merc_end:], b"kf\0\1\0lf\0\0")
        self.assertEqual(len(sec.items), 2)  # the character's own items are untouched
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            si.main(["--excel", str(self.dir / "excel"), "--decode", str(dest)])
        self.assertIn("mercenary: Spearman Fury-Hell (id 8: Jab, Fire Blast), level 4, name id 2", out.getvalue())
        self.assertIn("    right_hand: Test Spear", out.getvalue())
        # a template that already has one: its list is replaced, not added to
        self.tmpl = dest
        again = si.Sections(self.t, self.write(self.merc(type="Guard", level=3, items=[]), name="Again").read_bytes())
        self.assertEqual(again.merc_items, [])
        self.assertEqual(again.data[again.jf:], b"jfJM\0\0kf\0\1\0lf\0\0")
        self.assertEqual(struct.unpack_from("<HI", again.data, 0xA9), (7, 100 * 3 * 3 * 4))

    def test_mercenary_refusals(self):
        cases = {
            "no type given": ({"type": ""}, "several types match"),
            "shared skill": ({"type": "Jab"}, "several types match"),
            "other difficulty": ({"type": "Guard", "difficulty": "Normal"}, "no such type.*Fury-Normal"),
            "no such hireling": ({"hireling": "Archer"}, "no such type"),
            "act 0 type": ({"type": "Off"}, "no such type"),
            "below the hire level": ({"level": 2}, "hired from level 3"),
            "above the character": ({"level": 5}, "at most the character's level"),
            "name id": ({"name_id": 5}, "name_id 5: 0-4"),
            "unknown key": ({"aura": "x"}, "a block with keys"),
            "slot the panel lacks": ({"items": [{"normal": "Small Charm", "slot": "neck"}]}, "free 'slot'"),
            "inventory item": ({"items": [{"normal": "Small Charm", "at": [0, 0]}]}, "free 'slot'"),
            "slot twice": ({"items": [{"normal": "Test Spear", "slot": "right_hand"}] * 2}, "free 'slot'"),
            "left arm": ({"items": [{"normal": "Test Spear", "slot": "left_hand"}]}, "cannot wear Test Spear in left_hand"),
            "helm in hand": ({"items": [{**CAP, "slot": "right_hand"}]}, "cannot wear Test Cap"),
            "spear on head": ({"items": [{"normal": "Test Spear", "slot": "head"}]}, "cannot wear Test Spear in head"),
        }
        for name, (change, message) in cases.items():
            with self.subTest(name), self.assertRaisesRegex(ValueError, message):
                self.write(self.merc(**change))
        with self.assertRaisesRegex(KeyError, "no unique item 'Nope'"):  # named before its slot is checked
            self.write(self.merc(items=[{"unique": "Nope", "slot": "head"}]))
        layouts = self.dir / "ui" / "layouts"  # the mod's hireling panel, beside the excel folder, adds slots
        layouts.mkdir(parents=True)
        (layouts / "hirelinginventorypanelhd.json").write_text('{"children": [{"name": "slot_head"}, '
                                                               '{"name": "slot_neck"}, {"name": "slot_right_arm"}]}')
        self.assertEqual(si.Tables(self.dir / "excel").merc_slots, {"head", "neck", "right_hand"})

    def test_rolls_outside_the_table_are_refused(self):
        cases = {
            "above the range": ({"mag%": 51}, "outside the table range 20-50"),
            "list form": ({"mag%": [0, 99]}, "must be a whole number"),
            "not a number": ({"mag%": 30.5}, "is not a number"),
            "another skill": ({"death-skill": "Big Blast"}, "another skill"),
            "fixed chance": ({"death-skill": ["Fire Blast", 50]}, "fixed value 100"),
            "fixed level": ({"death-skill": ["Fire Blast", 100, 30]}, "fixed value 20"),
            "other class": ({"tst-skill-rand-ctc": "Other Hit"}, "not a skill of class"),
            "class range": ({"randclassskill": "Other"}, "not a class this property can roll"),
            "unknown": ({"cast1": 10}, "not properties of this item"),
        }
        for name, (rolls, message) in cases.items():
            with self.subTest(name), self.assertRaisesRegex(ValueError, message):
                self.write(self.item(rolls={**LOADOUT["items"][0]["rolls"], **rolls}))

    def test_sockets_follow_the_base_or_the_corruption(self):
        bare = {"unique": "Testing Cap", "slot": "head", "rolls": {"death-skill": "Fire Blast",
                                                                   "tst-skill-rand-ctc": "Big Blast"}}
        cases = {
            "count above base": ({**bare, "socket_count": 15}, "at most 2 sockets"),
            "fillers above base": ({**bare, "sockets": ["Alpha Rune"] * 3}, "at most 2 sockets"),
            "count vs corruption": ({**bare, "corrupted": {"sockets": 3}, "socket_count": 2}, "disagrees"),
            "above the recipe": ({**bare, "corrupted": {"sockets": 4}}, "no corruption outcome"),
            "fillers vs corruption": ({**bare, "corrupted": {"sockets": 1}, "sockets": ["Alpha Rune"] * 2},
                                      "2 socket fillers for 1"),
            "unknown key": ({**bare, "sokets": 2}, "unknown keys"),
        }
        for name, (spec, message) in cases.items():
            with self.subTest(name), self.assertRaisesRegex(ValueError, message):
                self.write({**LOADOUT, "items": [spec]})
        self.assertTrue(self.write({**LOADOUT, "items": [{**bare, "socket_count": 2}]}).exists())

    def test_character_stats_are_checked(self):
        cases = {
            "too wide": ({"stats": {"gold": 1 << 25}}, "does not fit its 25 save bits"),
            "negative": ({"stats": {"gold": -1}}, "does not fit"),
            "level stat": ({"stats": {"level": 1}}, "set the loadout's 'level'"),
            "experience": ({"stats": {"experience": 0}}, "follows from level"),
            "unknown": ({"stats": {"luck": 1}}, "not a stat"),
            "level type": ({"level": "4"}, "level must be 1-99"),
            "level range": ({"level": 100}, "level must be 1-99"),
            "stat budget": ({"stats": {"strength": 60}}, "need"),
            "skill level": ({"level": 2, "stats": {}}, "not allowed"),
        }
        for name, (change, message) in cases.items():
            with self.subTest(name), self.assertRaisesRegex(ValueError, message):
                self.write(**change)
        self.assertEqual(si.Sections(self.t, self.write(stats={"gold": 5000}).read_bytes()).stats[14], 5000)

    def test_progress_opens_everything_by_default(self):
        data = self.write().read_bytes()
        self.assertEqual(si.read_progress(data), si.progress(3))
        self.assertEqual((data[0x15], data[0x98:0x9B]), (15, b"\0\0\x80"))
        p = si.read_progress(data)
        self.assertEqual(p["waypoints"], [(1 << 39) - 1] * 3)
        self.assertEqual([q[37] for q in p["quests"]], [0x81] * 3)  # Anya's scroll read: her resist applies
        self.assertEqual([q[k] & 3 for q in p["quests"] for k in (3, 35, 38)], [1] * 9)  # no reward left pending
        stats = si.Sections(self.t, data).stats
        none = si.Sections(self.t, self.write(name="Fresh", progress="none").read_bytes()).stats
        # quest rewards are counted once: 3 x (5 stat points, 4 skill points, 20 life)
        self.assertEqual((stats[4] - none[4], stats[5], (stats[7] - none[7]) >> 8), (15, 12, 60))
        self.assertNotIn(5, none)

    def test_progress_levels(self):
        for word, done in si.PROGRESS.items():
            with self.subTest(word):
                data = self.write(name=f"P{word}", progress=word).read_bytes()
                p = si.read_progress(data)
                self.assertEqual((p["progression"], p["current"].index(0x80)), (5 * done, min(done, 2)))
                self.assertEqual([q == list(si.DONE) for q in p["quests"]], [k < done for k in range(3)])
                self.assertEqual(p["waypoints"], [(1 << 39) - 1 if k < done else 1 for k in range(3)])
        fresh = si.read_progress(self.tmpl.read_bytes())
        self.assertEqual({**fresh, "current": b"\x80\0\0"}, si.progress(0))  # "none" is a new character's
        self.assertEqual(si.read_progress(self.write(name="Old", progress="none", open_hell=True).read_bytes())
                         ["progression"], 15)
        for bad in ("act 3", ["all"], 3):
            with self.subTest(bad), self.assertRaisesRegex(ValueError, "progress must be one of"):
                self.write(progress=bad)

    def test_progress_round_trips_and_refuses_unknown_layouts(self):
        data = bytearray(self.write().read_bytes())
        before = bytes(data)
        si.write_progress(data, si.read_progress(data))
        self.assertEqual(bytes(data), before)
        bad = bytearray(before)
        bad[si.WAYPOINTS + 20] = 1  # a byte the layout keeps zero
        with self.assertRaisesRegex(ValueError, "waypoint record"):
            si.read_progress(bad)
        moved = bytearray(self.tmpl.read_bytes())
        moved[si.QUESTS:si.QUESTS + 4] = bytes(4)  # a template without the quests at the known offset
        self.tmpl.write_bytes(moved)
        with self.assertRaisesRegex(ValueError, "quest"):
            self.write(name="Other")

    def test_an_existing_character_is_never_replaced(self):
        dest = self.write()
        before = dest.read_bytes(), dest.with_suffix(".d2rl").read_bytes()
        with self.assertRaisesRegex(FileExistsError, "never overwrites"):
            self.write()
        self.assertEqual((dest.read_bytes(), dest.with_suffix(".d2rl").read_bytes()), before)

    def test_a_pair_created_during_the_write_is_kept(self):
        """Someone else creates the sidecar after the early check: the new .d2s is rolled back, theirs stays."""
        real = saves.seal
        theirs = self.out / "Race.d2rl"

        def racing_seal(*a):
            theirs.write_bytes(b"not ours")
            return real(*a)

        with mock.patch.object(saves, "seal", racing_seal), self.assertRaisesRegex(FileExistsError, "never overwrites"):
            self.write(name="Race")
        self.assertEqual(theirs.read_bytes(), b"not ours")
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), ["Race.d2rl"])  # no .d2s, no temp files

    def test_publish_without_hard_links_is_still_exclusive(self):
        with mock.patch.object(os, "link", side_effect=PermissionError("no links here")):
            dest = self.write(name="Nolink")
            self.assertTrue(saves._pair_ok(dest.read_bytes(), dest.with_suffix(".d2rl").read_bytes()))
            with self.assertRaises(FileExistsError):
                si._publish_new({dest: b"x"})
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), ["Nolink.d2rl", "Nolink.d2s"])

    def test_flat_damage_goes_to_the_damage_the_base_has(self):
        # #448: game-written saves keep a weapon's flat damage only in the stats of the damage its base deals (one-hand,
        # two-hand, thrown); other items hold all three. Grief's +280 does not fit the 8-bit thrown stat.
        add = {"dmg-min": 280, "dmg-max": 340}
        items = [{"normal": "Test Blade", "at": [0, 0], "add": add}, {"normal": "Test Spear", "at": [1, 0], "add": add},
                 {"normal": "Test Bastard", "at": [3, 0], "add": add},
                 {"normal": "Test Thrower", "at": [4, 0], "add": {"dmg-min": 20, "dmg-max": 30}},
                 {"normal": "Small Charm", "at": [5, 0], "add": {"dmg-min": 5}}]
        sec = si.Sections(self.t, self.write(name="Grief", items=items).read_bytes())
        got = [{self.t.stats[s]["Stat"]: v for s, _, v in it["props"]} for it in sec.items]
        self.assertEqual(got, [{"mindamage": 280, "maxdamage": 340},
                               {"secondary_mindamage": 280, "secondary_maxdamage": 340},
                               {"mindamage": 280, "maxdamage": 340, "secondary_mindamage": 280, "secondary_maxdamage": 340},
                               {"mindamage": 20, "maxdamage": 30, "item_throw_mindamage": 20, "item_throw_maxdamage": 30},
                               {"mindamage": 5, "secondary_mindamage": 5, "item_throw_mindamage": 5}])
        with self.assertRaisesRegex(ValueError, "item_throw_mindamage = 280 does not fit its 8 save bits"):
            self.write(name="Thrown", items=[{"normal": "Test Thrower", "at": [0, 0], "add": add}])

    def test_a_save_without_a_mercenary_section(self):
        # #447: a Classic character's save ends its lists without "jf"/"kf"; it reads and writes, but hires no one
        data = self.tmpl.read_bytes()
        self.tmpl.write_bytes(data[:data.rindex(b"jf")])
        self.tmpl.with_suffix(".d2rl").write_bytes(sidecar(self.tmpl.read_bytes()))
        sec = si.Sections(self.t, self.tmpl.read_bytes())
        self.assertEqual((sec.jf, sec.merc_items, sec.merc_end), (None, [], len(sec.data)))
        dest = self.write()
        self.assertEqual(len(si.Sections(self.t, dest.read_bytes()).items), 2)
        with contextlib.redirect_stdout(io.StringIO()):
            si.main(["--excel", str(self.dir / "excel"), "--decode", str(dest)])
        with self.assertRaisesRegex(ValueError, "no mercenary section"):
            self.write(self.merc())

    def test_wrong_class_template_and_versions_are_refused(self):
        with self.assertRaisesRegex(ValueError, "is a Tester, not a Other"):
            self.write(**{"class": "Other", "skills": {}})
        data = bytearray(self.tmpl.read_bytes())
        data[4:8] = struct.pack("<I", 0x44520005)
        with self.assertRaisesRegex(ValueError, "0x44520005"):
            si.Sections(self.t, bytes(data))


# ---- evidence: game-written saves and a mod's built tables, from outside the repo

def evidence_saves() -> list[Path]:
    return sorted(Path(EVIDENCE).rglob("*.d2s"))


def evidence(name: str) -> Path:
    found = [f for f in evidence_saves() if f.name == name]
    if not found:
        raise unittest.SkipTest(f"{name} is not in MODKIT_SAVE_EVIDENCE")
    return found[0]


def records(data: bytes):
    """(fields, raw bytes) of every record in the JM list, socket children included."""
    sec = si.Sections(T, data)
    pos = sec.jm + 4
    for it in sec.items:
        for x in [it] + it["children"]:
            n = len(si.encode_item(T, x))
            yield x, data[pos:pos + n]
            pos += n


def bits_before_end(it: dict) -> int:
    """The record's bit count without its end field and padding."""
    n = [0]

    def f(name, w):
        if name == "end_bits":
            raise StopIteration
        w2 = si._Out()
        if w is None:
            for c in it[name].ljust(4):
                w2.write(*si.HUFFMAN[c])
        elif w == "list":
            si._write_list(T, w2, it[name])
        else:
            w2.write(it[name], w)
        n[0] += len(w2.bits)

    def flag(name, w):
        n[0] += 1 + (w if it.get(name) is not None else 0)

    try:
        si._layout(T, it, f, flag)
    except StopIteration:
        pass
    return n[0]


def summary(it: dict) -> dict:
    # saves written before #442 hold a skill tab's raw table param (Warlock 21-23: tab bits 5-7, never a real layer)
    tab = T.stat_ids["item_addskill_tab"]
    fix = lambda s, p, v: (s, p // 3 << 3 | p % 3 if s == tab and p & 7 > 2 else p, v)  # noqa: E731
    props = lambda k: sorted(fix(*p) for p in it.get(k) or [])  # noqa: E731
    return dict(code=it["code"], quality=it.get("quality"), qid=it.get("qid"), rw=(it.get("runeword") or 0) & 0xFFF,
                where=(it["location"], it["equip"], it["x"], it["y"], it["page"]), sockets=it.get("sockets"),
                ethereal=bool(it["flags"] & si.ETHEREAL), props=props("props"), rw_props=props("rw_props"),
                affixes=(it.get("prefix"), it.get("suffix")), quantity=it.get("quantity"),
                children=[c["code"] for c in it["children"]])


class Scratch(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)

    def template(self, name: str) -> Path:
        """A copy of an evidence save with a minimal D2RL sidecar next to it."""
        src = evidence(name)
        dest = self.dir / "template" / src.name
        dest.parent.mkdir(exist_ok=True)
        shutil.copyfile(src, dest)
        dest.with_suffix(".d2rl").write_bytes(sidecar(dest.read_bytes()))
        return dest

    def write(self, loadout: dict, template: str) -> Path:
        out = self.dir / "out"
        out.mkdir(exist_ok=True)
        return si.write_character(T, loadout, self.template(template), out, random.Random(7))


@unittest.skipUnless(T, SKIP)
class RoundTrip(unittest.TestCase):
    def test_every_record_reencodes_byte_identical(self):
        n = 0
        for f in evidence_saves():
            data = f.read_bytes()
            sec = si.Sections(T, data, f)
            whole = b"".join(si.encode_tree(T, it) for it in sec.items)
            self.assertEqual(whole, data[sec.jm + 4:sec.items_end], f.name)
            self.assertEqual(data[sec.items_end:sec.items_end + 2], b"JM", f.name)  # the corpse list follows
            self.assertEqual(b"".join(si.encode_tree(T, it) for it in sec.merc_items),
                             data[sec.jf + 6:sec.merc_end] if sec.merc_items else b"", f.name)
            self.assertEqual(data[sec.merc_end:sec.merc_end + 2], b"kf", f.name)
            for it, raw in records(data):
                self.assertEqual(si.decode_item(T, raw)[0], {k: v for k, v in it.items() if k != "children"})
                self.assertEqual(si.encode_item(T, it), raw)
                n += 1
        self.assertGreater(n, 300)

    def test_progress_reencodes_byte_identical(self):
        n = 0
        for f in evidence_saves():
            data = bytearray(f.read_bytes())
            before = bytes(data)
            si.write_progress(data, si.read_progress(before))
            self.assertEqual(bytes(data), before, f.name)
            n += 1
        self.assertGreater(n, 0)

    def test_fixtures_hold_every_item_shape(self):
        seen = set()
        for f in evidence_saves():
            for it, _ in records(f.read_bytes()):
                seen |= {k for k in ("stack_bit", "quest_diff", "stamp", "set_mask", "rare_name1", "book", "runeword")
                         if it.get(k) is not None}
                seen.add(f"quality{it.get('quality')}")
                seen |= {"simple"} if it["flags"] & si.SIMPLE else set()
        self.assertTrue({"stack_bit", "quest_diff", "stamp", "set_mask", "rare_name1", "book", "runeword", "simple",
                         "quality4", "quality5", "quality6", "quality7", "quality8"} <= seen, seen)

    def test_an_aligned_record_still_ends_with_a_zero_byte(self):
        aligned = 0
        for f in evidence_saves():
            for it, raw in records(f.read_bytes()):
                if it["flags"] & si.SIMPLE:
                    continue
                n = bits_before_end(it)
                self.assertEqual(len(raw), (n + (8 if it.get("stack_bit") else 1) + 7) // 8)
                if n % 8 == 0 and not it.get("stack_bit"):
                    aligned += 1
                    self.assertEqual(raw[-1], 0)
                    with self.assertRaises((ValueError, IndexError)):
                        si.decode_item(T, raw[:-1])
        self.assertGreater(aligned, 0)

    def test_socket_children_use_location_6_and_are_not_counted(self):
        data = evidence("WLTainted.d2s").read_bytes()
        sec = si.Sections(T, data)
        self.assertEqual(struct.unpack_from("<H", data, sec.jm + 2)[0], len(sec.items))
        coh = next(it for it in sec.items if it["code"] == "uui")
        self.assertEqual([c["code"] for c in coh["children"]], ["r14", "r22", "r30", "r24"])
        self.assertEqual([(c["location"], c["x"]) for c in coh["children"]], [(6, i) for i in range(4)])
        self.assertEqual(coh["filled"], 4)

    def test_quiver_quantity_has_no_stack_bit(self):
        data = evidence("WLBowHex.d2s").read_bytes()
        quiver = next(it for it in si.Sections(T, data).items if it["code"] == "aqv")
        self.assertEqual((quiver["qty_flag"], quiver["quantity"], quiver.get("stack_bit")), (1, 350, None))
        made = si.build_item(T, {"unique": "Balefire", "slot": "left_hand"}, 7, random.Random(1))
        self.assertEqual((made["quantity"], made.get("stack_bit")), (350, None))
        self.assertEqual(si.decode_item(T, si.encode_item(T, made))[0], {k: v for k, v in made.items()
                                                                          if k != "children"})

    def test_unknown_versions_are_refused(self):
        data = bytearray(evidence("PdWarlock.d2s").read_bytes())
        data[4:8] = struct.pack("<I", 0x44520005)
        with self.assertRaisesRegex(ValueError, "0x44520005"):
            si.Sections(T, bytes(data))
        raw = bytearray(next(raw for it, raw in records(evidence("WLTainted.d2s").read_bytes())))
        raw[4] = 5
        with self.assertRaisesRegex(ValueError, "item version 5"):
            si.decode_item(T, bytes(raw))


@unittest.skipUnless(T, SKIP)
class Loadouts(Scratch):
    def test_loadouts_rebuild_the_verified_characters(self):
        for name in VERIFIED:
            with self.subTest(name):
                dest = self.write(json.loads((LOADOUTS / f"{name}.json").read_text("utf-8")), "PdWarlock.d2s")
                self.assertTrue(saves._pair_ok(dest.read_bytes(), dest.with_suffix(".d2rl").read_bytes()))
                mine = si.Sections(T, dest.read_bytes()).items
                game = si.Sections(T, evidence(f"{name}.d2s").read_bytes()).items
                order = lambda i: (i["location"], i["equip"], i["page"], i["x"], i["y"])  # noqa: E731
                self.assertEqual([summary(i) for i in sorted(mine, key=order)],
                                 [summary(i) for i in sorted(game, key=order)])

    def test_character_fields(self):
        dest = self.write(json.loads((LOADOUTS / "WLTainted.json").read_text("utf-8")), "PdWarlock.d2s")
        data = dest.read_bytes()
        sec = si.Sections(T, data)
        self.assertEqual(data[0x12B:0x13B].rstrip(b"\0"), b"WLTainted")
        self.assertEqual((data[0x15], data[0x1B], data[0x98:0x9B]), (0x0F, 99, b"\0\0\x80"))
        self.assertEqual({k: sec.stats[k] for k in (0, 1, 2, 3, 12, 13)},
                         {0: 95, 1: 25, 2: 35, 3: 415, 12: 99, 13: 3520485254})
        self.assertEqual((sec.stats[4], sec.stats[5]), (15, 12))  # 490 stat points spent; the quests' 15 and 12 left
        self.assertEqual(sum(sec.skills()), 98)

    def test_sorceress_from_her_own_template(self):
        dest = self.write(json.loads((LOADOUTS / "Combustor.json").read_text("utf-8")), "sorceress.d2s")
        data = dest.read_bytes()
        sec = si.Sections(T, data)
        self.assertEqual(data[0x18], T.class_id("Sorceress"))
        own = sorted((r for r in T.skills if r["charclass"] == "sor"), key=lambda r: int(r["*Id"]))
        self.assertEqual(sec.skills()[[r["skill"] for r in own].index("Combustion")], 20)
        by = {si.item_name(T, it).split(" (")[0]: it for it in sec.items}
        stat = lambda it, name: [(p, v) for s, p, v in it["props"] if s == T.stat_ids[name]]  # noqa: E731
        self.assertEqual(stat(by["Ormus' Robes"], "item_singleskill"), [(T.skill_id("Combustion"), 2)])
        self.assertEqual(stat(by["Hellfire Torch"], "item_addclassskills"), [(T.class_id("Sorceress"), 2)])
        mang = by["Mang Song's Lesson"]
        self.assertEqual((mang["sockets"], [c["location"] for c in mang["children"]]), (6, [6] * 6))
        self.assertEqual([c["code"] for c in mang["children"]], ["jew"] * 4 + ["r24"] * 2)
        self.assertEqual(stat(mang, "corrupted"), [(0, 32)])
        self.assertEqual((by["Harlequin Crest"]["sockets"], stat(by["Harlequin Crest"], "corrupted")), (2, [(0, 32)]))
        anni = by["Annihilus"]
        self.assertEqual((stat(anni, "corrupted"), stat(anni, "item_allskills"), stat(anni, "transform_dye")),
                         ([(0, 27)], [(None, 2)], [(None, 10)]))
        self.assertEqual(by["Tal Rasha's Adjudication"]["quality"], 5)
        n = T.belt_slots(T.base(si.build_code(T, {"set": "Tal Rasha's Fire-Spun Cloth"})))
        self.assertEqual([(it["code"], it["x"]) for it in sec.items if it["location"] == 2],
                         [("rvl", i) for i in range(n)])

    def test_belt_records_match_game_written_ones(self):
        """Every game-written belt potion in the evidence (plain flags) is rebuilt field by field and byte by byte."""
        seen = 0
        for f in evidence_saves():
            for it, raw in records(f.read_bytes()):
                if it["location"] != 2 or it["flags"] != 0xA80010:  # other flags: pickup state the writer omits
                    continue
                made = si.build_belt(T, [None] * it["x"] + [it["code"]], [{"normal": "ulc", "slot": "belt"}],
                                     random.Random(1))[0]
                made["guid"] = it["guid"]
                self.assertEqual(made, it, f.name)
                self.assertEqual(si.encode_item(T, made), raw, f.name)
                seen += 1
        if not seen:
            self.skipTest("no game-written belt potions in MODKIT_SAVE_EVIDENCE")

    def test_refusals(self):
        base = json.loads((LOADOUTS / "WLTainted.json").read_text("utf-8"))
        cases = {
            "overwrite": (base, "never overwrites"),
            "roll": ({**base, "name": "Roll", "items": [{"unique": "Harlequin Crest", "slot": "head",
                                                         "rolls": {"mag%": 99}}]}, "outside the table range"),
            "sockets": ({**base, "name": "Sock", "items": [{"unique": "Harlequin Crest", "slot": "head",
                                                            "sockets": ["Um", "Um", "Um"]}]}, "at most 2 sockets"),
            "skill": ({**base, "name": "Skill", "skills": {"Bind Demon": 1}}, "needs a point"),
            "stats": ({**base, "name": "Stats", "stats": {"strength": 600}}, "need"),
            "class": ({**base, "name": "Klass", "class": "Sorceress"}, "is a Warlock"),
        }
        self.write(base, "PdWarlock.d2s")
        for name, (loadout, message) in cases.items():
            with self.subTest(name), self.assertRaisesRegex((ValueError, FileExistsError), message):
                si.write_character(T, loadout, self.dir / "template" / "PdWarlock.d2s", self.dir / "out")


@unittest.skipUnless(T, SKIP)
class Cli(Scratch):
    def test_decode_and_list_templates(self):
        import contextlib
        import io
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            si.main(["--excel", EXCEL, "--decode", str(evidence("WLBowHex.d2s"))])
            si.main(["--excel", EXCEL, "--list-templates", EVIDENCE])
        text = out.getvalue()
        self.assertIn("WLBowHex: level 99 Warlock", text)
        self.assertIn("Windforce", text)
        self.assertRegex(text, r"Sorceress\s+\S+\.d2s")


if __name__ == "__main__":
    unittest.main()
