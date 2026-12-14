"""fx/missile_audit.py: every finding code on synthetic tables and JSONs in a temp folder; no game files needed."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

try:
    import numpy  # noqa: F401  (assetkit's own dependency: pip install -r assetkit/requirements.txt)
except ImportError as _e:
    raise unittest.SkipTest("assetkit needs numpy (assetkit/requirements.txt): %s" % _e)

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from assetkit.fx import context as C  # noqa: E402
from assetkit.fx import missile_audit as A  # noqa: E402
from assetkit.view import vfs  # noqa: E402


def ent(name, file, skill=None):
    comps = [{"type": "VfxDefinitionComponent", "name": name + "_VfxDefinition", "filename": file}]
    if skill is not None:
        comps.append({"type": "UnitSourceSkillFilterComponent", "name": name + "_UnitSourceSkillFilter",
                      "sourceSkill": skill})
    return {"type": "Entity", "name": name, "id": len(name), "components": comps}


def unit(name, *ents):
    return {"type": "UnitDefinition", "name": name, "entities": list(ents)}


MOD = {
    "hd/missiles/missiles.json": {"bolt": "bolt", "lostbolt": "nothere", "nullorb": "null", "emptytail": "tail",
                                  "boom": "boom", "skilled": "skilled", "ctrl": "null", "baseboltnull": "null",
                                  "dependencies": {}},
    "hd/missiles/bolt.json": unit("bolt", ent("e_bolt", "p/bolt.particles")),
    "hd/missiles/tail.json": unit("tail"),
    "hd/missiles/boom.json": unit("boom", ent("e_gen", "p/gen.particles"), ent("e_arma", "p/arma.particles", "Armageddon")),
    "hd/missiles/skilled.json": unit("skilled", ent("e_only", "p/only.particles", "Fire Wall")),
    "hd/missiles/enova.json": unit("enova", ent("e_nova", "p/nova.particles", ""), ent("e_sm", "p/sm.particles", "Attack"),
                                   ent("e_other", "p/o.particles", "Nova")),
    "hd/missiles/enova2.json": unit("enova2", ent("e_nova", "p/nova.particles", ""), ent("e_sm", "p/sm.particles", "Attack")),
    "hd/missiles/dud.json": unit("dud", ent("e_dud", "p/dud.particles")),           # no renderer: draws nothing
    "hd/missiles/broken.json": unit("broken", ent("e_bad", "p/bad.particles")),     # not a particle file
    "hd/missiles/gone.json": unit("gone", ent("e_gone", "p/gone.particles")),       # no root has the file
}
MOD["hd/missiles/missiles.json"].update({"dud": "dud", "broken": "broken", "gone": "gone"})
SYNTH = Path(__file__).resolve().parent / "fixtures/hdfx/hd/vfx/particles/synth"
EFFECTS = {"dud": "no_renderers", "bad": "bad_magic"}     # every other p/<name>.particles is a drawing billboard
MOD["hd/missiles/missiles.json"].update({"ringhit": "enova", "basering": "enova2"})
BASE = {
    "hd/missiles/missiles.json": {"basebolt": "bolt", "basetail": "tail", "basenull": "null"},
    "hd/missiles/bolt.json": MOD["hd/missiles/bolt.json"],
    "hd/missiles/tail.json": MOD["hd/missiles/tail.json"],
    "hd/missiles/enova2.json": MOD["hd/missiles/enova2.json"],
}
BASE["hd/missiles/missiles.json"].update({"baseringhit": "enova2"})
MISSILES = ("Missile\tCelFile\tSkill\tExplosionMissile\n"
            "Bolt\tbolt\t\t\n"
            "MissingBolt\tbolt\t\t\n"      # no key at all; the base draws `bolt` art with model bolt
            "LostBolt\tbolt\t\t\n"         # key -> a file no root holds
            "NullOrb\tbolt\t\t\n"          # legacy art, HD null; base has a model for this art
            "BaseBoltNull\tnullart\t\t\n"  # null, as the base does for this art
            "EmptyTail\ttail\t\t\n"        # empty definition, as in the base
            "Rock\trock\t\tBoom\n"
            "Boom\tboom\t\t\n"
            "Skilled\tskilled\t\t\n"
            "Ctrl\tnull\t\t\n"             # no art: intentional
            "OldPiece\toldart\t\t\n"       # no key, as in the base game for this art
            "Orb\tnull\t\tRingHit\n"       # no art; its explosion is the ring
            "RingHit\tenova\t\t\n"         # chained: no skill names it, its definition has an Attack layer
            "Rock2\tnull\t\tBaseRing\n"
            "BaseRing\tenova2\t\t\n"       # chained too, as the base game does for this model
            "Dud\tdud\t\t\n"
            "Broken\tbroken\t\t\n"
            "Gone\tgone\t\t\n")
SKILLS = ("skill\tsrvdofunc\tcltdofunc\tsrvstfunc\tcltstfunc\tsrvmissilea\tcltmissileb\n"
          "Armageddon\t124\t\t\t\tRock\t\n"
          "MyArmageddon\t124\t\t\t\tRock\t\n"
          "Other\t9\t\t\t\tRock\t\n"
          "Meteor\t124\t\t\t\tRock\t\n"        # a base-game skill: never a clone
          "BossMeteor\t124\t\t\t\tRock\t\n"    # named after Meteor (unfiltered), not Armageddon
          "Barrage\t8\t17\t\t\t\tSkilled\n")
MONSTATS = "Id\tSkill1\tSkill2\tMissA1\nZed\tMyArmageddon\t\tBolt\n"
BASE_MISSILES = ("Missile\tCelFile\tExplosionMissile\nBaseBolt\tbolt\t\nBaseTail\ttail\t\nBaseNull\tnullart\t\n"
                 "BasePiece\toldart\t\nBaseOrb\tnull\tBaseRingHit\nBaseRingHit\tenova2\t\n")
BASE_SKILLS = "skill\tsrvdofunc\nArmageddon\t124\nOther\t9\nMeteor\t124\n"


def tree(root: Path, files: dict, tables: dict):
    for k, v in files.items():
        p = root / k
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(v), encoding="utf-8")
    for k, v in tables.items():
        p = root / "global/excel" / (k + ".txt")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(v, encoding="utf-8")


class Audit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._td = tempfile.TemporaryDirectory()
        r = Path(cls._td.name)
        tree(r / "mod", MOD, {"missiles": MISSILES, "skills": SKILLS, "monstats": MONSTATS})
        (r / "mod/m").mkdir()
        (r / "mod/m/a_lod0.model").write_bytes(b"x")     # models ship per LOD
        (r / "mod/p").mkdir()
        for n in ("bolt", "gen", "arma", "only", "nova", "sm", "o", "dud", "bad"):
            src = SYNTH / (EFFECTS.get(n, "billboard_blend") + ".particles")
            (r / "mod/p" / (n + ".particles")).write_bytes(src.read_bytes())
        tree(r / "base", BASE, {"missiles": BASE_MISSILES, "skills": BASE_SKILLS})
        cls.out = r / "out"
        cls.fs = vfs.Layered([("mod", r / "mod")])
        cls.tables = C.Tables.from_dir(r / "mod/global/excel")
        bfs = vfs.Layered([("base", r / "base")])
        cls.base = A.Base(bfs, A._base_tables(bfs))
        cls.index = A.Index(cls.tables)
        cls.recs = {x["missile"]: x for x in A.audit(cls.fs, cls.tables, [m["missile"] for m in cls.tables.rows("missiles")],
                                                       cls.base, cls.index)}
        cls.root = r

    @classmethod
    def tearDownClass(cls):
        cls._td.cleanup()

    def codes(self, m):
        return [f["code"] for f in self.recs[m]["findings"]]

    def test_each_code(self):
        self.assertEqual(self.recs["Bolt"]["status"], "ok")
        self.assertEqual(self.codes("MissingBolt"), ["no-hd-key"])
        self.assertEqual(self.recs["MissingBolt"]["findings"][0]["stand_in"], "bolt")
        self.assertEqual(self.codes("LostBolt"), ["hd-file-missing"])
        self.assertEqual(self.codes("NullOrb"), ["hd-null"])
        self.assertEqual(self.codes("BaseBoltNull"), ["null-in-base"])
        self.assertEqual(self.codes("EmptyTail"), ["empty-in-base"])
        self.assertEqual(self.codes("Skilled"), ["filtered-out"])
        self.assertEqual(self.recs["Ctrl"]["status"], "intentional")
        self.assertEqual(self.codes("OldPiece"), ["no-key-in-base"])
        self.assertEqual(self.codes("Dud"), ["effect-empty"])
        self.assertEqual(self.codes("Broken"), ["effect-unreadable"])
        self.assertEqual(self.codes("Gone"), ["effect-missing"])
        self.assertEqual(self.recs["Gone"]["status"], "error")
        self.assertEqual(self.codes("RingHit"), ["chained-attack-filter"])
        self.assertEqual(self.codes("BaseRing"), ["chained-attack-filter-in-base"])
        self.assertEqual(self.recs["Bolt"]["findings"], [])     # skill-named: never chained

    def test_model_per_lod(self):
        self.assertEqual(A.effect_state(self.fs, C.Binding("model", entity="e", file="data/m/a.model")), "ok")
        self.assertEqual(A.effect_state(self.fs, C.Binding("model", entity="e", file="data/m/none.model")), "missing")

    def test_skill_layer_missing_only_for_clone(self):
        # Boom is Rock's explosion: it inherits Rock's firing skills; only the clone with Armageddon's do-functions is flagged
        f = self.recs["Boom"]["findings"]
        self.assertEqual([(x["code"], x["skill"], x["template"]) for x in f],
                         [("skill-layer-missing", "MyArmageddon", "Armageddon")])
        self.assertEqual(self.recs["Boom"]["skills"], ["Armageddon", "BossMeteor", "Meteor", "MyArmageddon", "Other"])

    def test_monster_scope(self):
        names = self.index.chain(self.index.of_monster("Zed"))
        self.assertEqual(names, ["Bolt", "Rock", "Boom"])

    def test_fixes(self):
        written = A.write_fixes(self.fs, list(self.recs.values()), self.out)
        self.assertIn("hd/missiles/boom.json", written)
        d = json.loads((self.out / "fixes/hd/missiles/boom.json").read_text())
        names = [e["name"] for e in d["entities"]]
        self.assertEqual(names, ["e_gen", "e_arma", "e_arma_myarmageddon"])
        copy_ = d["entities"][2]
        self.assertEqual(C._comps(copy_)["UnitSourceSkillFilterComponent"]["sourceSkill"], "MyArmageddon")
        self.assertEqual(C._comps(copy_)["VfxDefinitionComponent"]["filename"], "p/arma.particles")
        self.assertEqual(len({e["id"] for e in d["entities"]}), 3)
        keys = json.loads((self.out / "fixes/hd/missiles/missiles.json.additions.json").read_text())
        self.assertEqual(keys, {"missingbolt": "bolt", "MissingBolt": "bolt", "nullorb": "bolt", "NullOrb": "bolt",
                                "ringhit": "enova_chained", "RingHit": "enova_chained"})
        d = json.loads((self.out / "fixes/hd/missiles/enova_chained.json").read_text())
        self.assertEqual(d["name"], "enova_chained")
        self.assertEqual([e["name"] for e in d["entities"]], ["e_nova"])     # only the default layer, filter gone
        self.assertNotIn("UnitSourceSkillFilterComponent", C._comps(d["entities"][0]))

    def test_cli(self):
        rc = A.main(["--root", "mod=%s" % (self.root / "mod"), "--tables", str(self.root / "mod/global/excel"),
                     "--base", "base=%s" % (self.root / "base"), "--monster", "Zed", "--out", str(self.out / "cli")])
        self.assertEqual(rc, 0)
        recs = json.loads((self.out / "cli/missile_audit.json").read_text())
        self.assertEqual([r["missile"] for r in recs], ["Bolt", "Rock", "Boom"])
        self.assertIn("skill-layer-missing", (self.out / "cli/missile_audit.md").read_text())

    def test_live(self):
        sweep = {"results": [
            {"missile": "Bolt", "row": 1, "owner": "monster", "status": "missing-hd", "reason": "legacy draws"},
            {"missile": "Bolt", "row": 1, "owner": "player", "status": "visible", "reason": ""},
            {"missile": "Ghost", "row": 9, "owner": "player", "status": "inconclusive", "reason": "never seen"}]}
        path = self.root / "sweep.json"
        path.write_text(json.dumps(sweep))
        rc = A.main(["--root", "mod=%s" % (self.root / "mod"), "--tables", str(self.root / "mod/global/excel"),
                     "--base", "base=%s" % (self.root / "base"), "--monster", "Zed", "--out", str(self.out / "live"),
                     "--live", str(path)])
        self.assertEqual(rc, 0)
        recs = {r["missile"]: r for r in json.loads((self.out / "live/missile_audit.json").read_text())}
        live = [f for f in recs["Bolt"]["findings"] if f["code"].startswith("live-")]
        self.assertEqual([(f["code"], f["severity"], f["owner"]) for f in live], [("live-missing-hd", "error", "monster")])
        self.assertEqual(recs["Bolt"]["status"], "error")
        self.assertEqual([f["code"] for f in recs["Ghost"]["findings"]], ["live-inconclusive"])
        self.assertIn("live sweep", (self.out / "live/missile_audit.md").read_text())


if __name__ == "__main__":
    unittest.main()
