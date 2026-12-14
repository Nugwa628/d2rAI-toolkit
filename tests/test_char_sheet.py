"""modkit.char_sheet.

Synthetic tests use the authored tables of test_save_items (no game files). The evidence tests read the same
variables as test_save_items (MODKIT_SAVE_EXCEL, MODKIT_SAVE_EVIDENCE; animdata.d2 next to the excel folder) and
check the sheets of the eight verified Warlocks against their verified loadout report, and CombustLoad.d2s (the
Combustor load check) if the evidence folder holds it."""
import contextlib
import io
import json
import random
import shutil
import struct
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from modkit import char_sheet as cs  # noqa: E402
from modkit import save_items as si  # noqa: E402
import test_save_items as tsi  # noqa: E402  (the authored tables, template and loadout)


def _table(header: str, *rows: str) -> str:
    return tsi._tsv(header, *rows)


TABLES = {**tsi.TABLES,
          "itemstatcost": tsi.TABLES["itemstatcost"] + _table(
              "Stat | *ID | Signed | Save Bits | Save Add | Save Param Bits | CSvBits",
              "fireresist | 39 |  | 8 | 50 |  | ", "maxfireresist | 40 |  | 5 |  |  | ",
              "item_allskills | 127 |  | 3 |  |  | ", "item_addskill_tab | 188 |  | 3 |  | 16 | ").split("\r\n", 1)[1],
          "properties": tsi.TABLES["properties"] + _table("code | func1 | stat1 | val1", "res-fire | 1 | fireresist | ",
                                                          "allskills | 1 | item_allskills | ",
                                                          "skilltab | 10 | item_addskill_tab | ").split("\r\n", 1)[1],
          "itemtypes": _table("Code | Equiv1 | Equiv2", "helm | armo | ", "armo |  | ", "rune | misc | ",
                              "scha | char | ", "char | misc | "),
          "armor": _table(tsi.ITEM + " | gemapplytype", "tcp | Test Cap | helm |  | 0 | 0 | 12 | 5 | 2 | 2 | 2 | 1"),
          "gems": _table("code | helmMod1Code | helmMod1Param | helmMod1Min | helmMod1Max", "r01 | cast1 |  | 5 | 5"),
          "sets": _table("index | PCode2a | PMin2a | PMax2a"),
          "skills": _table("skill | *Id | charclass | reqlevel | reqskill1 | reqskill2 | reqskill3 | maxlvl | skilldesc",
                           "Fire Blast | 0 | tst | 1 |  |  |  | 20 | ", "Big Blast | 1 | tst | 3 | Fire Blast |  |  | 20 | ",
                           "Other Hit | 2 | oth | 1 |  |  |  | 20 | otherhit"),
          "skilldesc": _table("skilldesc | SkillPage", "otherhit | 2"),
          "elemtypes": _table("Elemental Type | Code", "None | ", "Fire | fire"),
          "difficultylevels": _table("Name | ResistPenalty", "Normal | 0", "Nightmare | -40", "Hell | -100"),
          "plrtype": _table("Name | Token", "Tester | TS", "Other | OT")}


def animdata(recs: dict) -> bytes:
    """An animdata.d2 with the records in bucket 0."""
    body = b"".join(name.encode().ljust(8, b"\0") + struct.pack("<II", f, s) + bytes(144)
                    for name, (f, s) in recs.items())
    return struct.pack("<I", len(recs)) + body + bytes(4 * 255)


class Breakpoints(unittest.TestCase):
    """The frame formula against published vanilla tables, from the vanilla frame counts (the mod's animdata)."""

    def table(self, f, speed, base, cap=None):
        return [p for p, _ in cs.breakpoints(f, speed, 0, base, cap)["table"]]

    def test_published_tables(self):
        self.assertEqual(self.table(14, 256, 100, 75), [0, 9, 20, 37, 63, 105, 200])  # Sorceress FCR
        self.assertEqual(self.table(20, 256, 100, 75), [0, 7, 14, 22, 32, 48, 68, 99, 152])  # Amazon FCR
        self.assertEqual(self.table(15, 208, 100, 75), [0, 4, 10, 19, 30, 46, 68, 99, 163])  # Druid FCR
        self.assertEqual(self.table(8, 256, 50), [0, 5, 9, 14, 20, 30, 42, 60, 86, 142, 280])  # Sorceress FHR
        self.assertEqual(self.table(6, 256, 50), [0, 6, 13, 20, 32, 52, 86, 174, 600])  # Amazon FHR
        self.assertEqual(self.table(7, 256, 50), [0, 5, 10, 16, 26, 39, 56, 86, 152, 377])  # Necromancer FHR
        self.assertEqual(self.table(5, 256, 50), [0, 7, 15, 27, 48, 86, 200])  # Sorceress block
        self.assertEqual(cs.frames(14, 256, 0, 100), 13)

    def test_current_and_next(self):
        b = cs.breakpoints(14, 256, 155, 100, 75)
        self.assertEqual((b["frames"], b["current"], b["next"], b["next_frames"]), (8, 105, 200, 7))
        self.assertIsNone(cs.breakpoints(14, 256, 250, 100, 75)["next"])

    def test_weapon_speed_slows_attacks(self):
        self.assertGreater(cs.frames(16, 256, 0, 100, 75, 20), cs.frames(16, 256, 0, 100, 75, 0))


class Pieces(unittest.TestCase):
    def test_set_lists(self):
        t = si.Tables(".")
        t._sheet_rows = {"setitems": [{"set": "S", "add func": "2"}, {"set": "S", "add func": "2"},
                                      {"set": "S", "add func": "1"}, {"set": "T", "add func": "2"}]}
        self.assertEqual(cs._set_lists(t, {"qid": 0}, {0, 3}), [])
        self.assertEqual(cs._set_lists(t, {"qid": 0}, {0, 1}), [0])
        self.assertEqual(cs._set_lists(t, {"qid": 0}, {0, 1, 2}), [0, 1])
        self.assertEqual(cs._set_lists(t, {"qid": 2}, {0, 2}), [0])  # add func 1: by named partner
        self.assertEqual(cs._set_lists(t, {"qid": 2}, {1, 2}), [1])

    def test_per_level_ops(self):
        t = si.Tables(".")
        t.__dict__["stats"] = {7: {"Stat": "maxhp"}, 216: {"Stat": "item_hp_perlevel", "op": "2", "op param": "3",
                                                            "op base": "level", "op stat1": "maxhp"}}
        t.__dict__["stat_ids"] = {"maxhp": 7, "item_hp_perlevel": 216}
        total = Counter({(216, 0): 12})
        cs._apply_ops(t, total, 99)
        self.assertEqual(total[(7, 0)], 12 * 99 >> 3)


class Synthetic(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        (self.dir / "excel").mkdir()
        for name, text in TABLES.items():
            (self.dir / "excel" / f"{name}.txt").write_bytes(text.encode("latin-1"))
        (self.dir / "animdata.d2").write_bytes(animdata({"TSSCHTH": (14, 256), "TSGHHTH": (8, 256),
                                                         "TSBLHTH": (5, 256), "TSA1HTH": (16, 256)}))
        self.t = si.Tables(self.dir / "excel")
        tmpl = self.dir / "Tmpl.d2s"
        tmpl.write_bytes(tsi.synthetic_template())
        tmpl.with_suffix(".d2rl").write_bytes(tsi.sidecar(tmpl.read_bytes()))
        loadout = json.loads(json.dumps(tsi.LOADOUT))
        loadout["items"][0]["add"] = {"res-fire": 30}
        loadout["items"].append({"normal": "Small Charm", "at": [1, 0], "add": {"allskills": 1}})
        loadout["items"].append({"normal": "Small Charm", "at": [2, 0], "page": 2, "add": {"allskills": 5}})
        self.save = si.write_character(self.t, loadout, tmpl, self.dir, random.Random(3))

    def test_sheet(self):
        sh = cs.load(self.t, self.save)
        self.assertEqual((sh["schema"], sh["name"], sh["class"], sh["level"]), (cs.SCHEMA, "Synth", "Tester", 4))
        self.assertIn("auras", sh["not_counted"])
        self.assertEqual((sh["rates"]["fcr"], sh["rates"]["mf"]), (15, 35))  # three runes in a helm: 3 x 5 FCR
        # every quest done by default: Anya's scroll adds 10 per difficulty
        self.assertEqual(sh["resists"]["fire"], {"gear": 30, "quests": 30, "max": 75, "normal": 60, "nightmare": 20,
                                                 "hell": -40, "uncapped": {"normal": 60, "nightmare": 20, "hell": -40}})
        skills = {s["name"]: (s["hard"], s["bonus"], s["level"]) for s in sh["skills"]}
        # +2 class skills (cap), +2 Big Blast (cap), +1 all skills (inventory charm); the stash charm is not counted
        self.assertEqual(skills, {"Fire Blast": (2, 3, 5), "Big Blast": (1, 5, 6)})
        cap = sh["gear"][0]
        self.assertEqual((cap["slot"], cap["sockets"], cap["stats"]["item_fastercastrate"]),
                         ("head", ["Alpha Rune"] * 3, 15))
        self.assertEqual([g["slot"] for g in sh["gear"]], ["head", "charm", "charm"])
        b = sh["breakpoints"]["fcr"]
        self.assertEqual((sh["breakpoints"]["token"], b["frames"], b["current"], b["next"]), ("TS", 12, 9, 20))
        self.assertIsNone(sh["mercenary"])
        self.assertIn("Synth: level 4 Tester", cs.text(sh))

    def test_cli(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            si.main(["--excel", str(self.dir / "excel"), "--sheet", str(self.save)])
        self.assertEqual(json.loads(out.getvalue())["rates"]["fcr"], 15)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            si.main(["--excel", str(self.dir / "excel"), "--sheet", str(self.save), "--text"])
        self.assertIn("FCR 15%: 12 frames at 9%, next 20% (11f)", out.getvalue())

    def test_skill_tab_reads_the_game_layer(self):
        tmpl = self.dir / "Other" / "Tmpl.d2s"
        tmpl.parent.mkdir()
        tmpl.write_bytes(tsi.synthetic_template(cls=1, skills=1))
        tmpl.with_suffix(".d2rl").write_bytes(tsi.sidecar(tmpl.read_bytes()))
        # class 1, tree page 2: the writer turns table param 1 * 3 + 1 = 4 into the game's layer 1 << 3 | 1 = 9 (#442);
        # table param 9 is class 3's first tab (layer 24) and gives nothing
        loadout = {"class": "Other", "name": "Tabber", "level": 4, "skills": {"Other Hit": 1},
                   "items": [{"normal": "Small Charm", "at": [0, 0], "add": {"skilltab": ["9", 2]}},
                             {"normal": "Small Charm", "at": [1, 0], "add": {"skilltab": ["4", 5]}}]}
        save = si.write_character(self.t, loadout, tmpl, tmpl.parent, random.Random(3))
        skills = {s["name"]: (s["tree"], s["hard"], s["bonus"]) for s in cs.load(self.t, save)["skills"]}
        self.assertEqual(skills, {"Other Hit": (2, 1, 5)})

    def test_unknown_quest_layout_is_a_note(self):
        data = bytearray(self.save.read_bytes())
        data[si.QUESTS:si.QUESTS + 4] = bytes(4)  # no quests at the known offset: the sheet still loads (#449 review)
        sh = cs.sheet(self.t, bytes(data))
        self.assertEqual(sh["resists"]["fire"]["quests"], 0)
        self.assertTrue(any(n.startswith("not counted: Anya's resist scroll") for n in sh["notes"]))

    def test_no_animdata(self):
        (self.dir / "animdata.d2").unlink()
        self.assertIn("error", cs.load(self.t, self.save)["breakpoints"])


# FCR, cast frames, IAS and the uncapped Hell resists (fire/cold/lightning/poison) of the verified loadout report
WARLOCKS = {"WLTainted": (85, 10, 0, (132, 132, 132, 182)), "WLGoatman": (30, 12, 40, (102, 102, 102, 152)),
            "WLEcho": (75, 10, 60, (110,) * 4), "WLCleave": (40, 12, 60, (102,) * 4),
            "WLBowHex": (30, 12, 40, (120,) * 4), "WLFire": (140, 9, 0, (150, 120, 120, 120)),
            "WLAbyss": (145, 9, 0, (120,) * 4), "WLHexer": (125, 9, 0, (140,) * 4)}


@unittest.skipUnless(tsi.T, tsi.SKIP)
class Evidence(unittest.TestCase):
    def find(self, name):
        return next(Path(tsi.EVIDENCE).rglob(f"{name}.d2s"), None)

    def test_verified_warlocks(self):
        for name, (fcr, cast, ias, hell) in WARLOCKS.items():
            with self.subTest(name):
                sh = cs.load(tsi.T, self.find(name))
                self.assertEqual((sh["rates"]["fcr"], sh["breakpoints"]["fcr"]["frames"], sh["rates"]["ias"]),
                                 (fcr, cast, ias))
                self.assertEqual(tuple(sh["resists"][e]["uncapped"]["hell"] for e in ("fire", "cold", "lightning",
                                                                                      "poison")), hell)

    def test_combustor_load_check(self):
        path = self.find("CombustLoad")
        if path is None:
            self.skipTest("no CombustLoad.d2s in the evidence folder")
        sh = cs.load(tsi.T, path)
        gear = {g["name"].split(" (")[0]: g for g in sh["gear"]}
        self.assertEqual(gear["Ormus' Robes"]["stats"]["item_fastercastrate"], 50)  # in game: 50% FCR
        self.assertEqual(gear["Annihilus"]["stats"]["item_allskills"], 2)  # corrupted to +2 all skills
        self.assertEqual(gear["Harlequin Crest"]["sockets"], ["Um Rune", "Um Rune"])
        tal = next(s for s in sh["sets"] if s["set"].startswith("Tal Rasha"))
        self.assertEqual((tal["items"], tal["stats"]), (2, {"hpregen": 10}))  # in game: Replenish Life +10
        skills = {s["name"]: s["level"] for s in sh["skills"]}
        # 20 hard + 15 gear + 2 from Ormus: its Burning charms were written with the raw table param 3 (before
        # #445), which the game does not count; with game-layer charms (8) it is 40
        self.assertEqual(skills["Combustion"], 37)
        # the Tal amulet and belt FCR lists need three pieces: 155, not 175
        self.assertEqual((sh["rates"]["fcr"], sh["breakpoints"]["fcr"]["frames"]), (155, 8))


if __name__ == "__main__":
    unittest.main()
