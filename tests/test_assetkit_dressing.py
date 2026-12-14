"""assetkit.view.dressing (one variant per slot, items and their layer changes) and scene.load_unit(dress=...)."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np

from assetkit.view import dressing as d

try:        # gpu imports the sprite3d camera fit, which needs scipy (assetkit/requirements.txt)
    from assetkit.view import gpu, scene, vfs
except ImportError as e:
    gpu = scene = vfs = None
    MISSING = str(e)


def ent(name, *comps):
    return {"name": name, "components": [dict(c) for c in comps]}


def part(slot, variant):
    return {"type": "UnitPartComponent", "part": slot, "variant": variant}


def model(path, layers=None):
    c = {"type": "ModelDefinitionComponent", "filename": path}
    if layers is not None:
        c["visibleLayers"] = layers
    return c


class RuleTests(unittest.TestCase):
    def test_slot_locations_and_default_bones(self):
        self.assertEqual([d.slot_location(s) for s in ("head", "rhand", "shield", "special1", "special8", "cape")],
                         [0, 5, 7, 8, 15, None])
        self.assertEqual([d.default_attach_bone(x) for x in (0, 5, 6, 7, 1, None)],
                         ["helmet", "R_weapon_attach", "L_weapon_attach", "shield_attach", "", ""])

    def test_layers(self):
        self.assertTrue(d.layer_visible(0, 1))           # 0 reads as 1
        self.assertFalse(d.layer_visible(32, 1))
        helmeted = d.apply_layer_change(33, (32, 64))    # a helm hides the hair (32) and shows the helm hair (64)
        self.assertEqual(helmeted, 65)
        self.assertEqual(d.model_mask(33, [(32, 64)], is_item=False), 65)
        self.assertEqual(d.model_mask(33, [(32, 64)], is_item=True), 33)   # never another item's mask
        meshes = [SimpleNamespace(render_layer=0), SimpleNamespace(render_layer=32), SimpleNamespace(render_layer=64)]
        self.assertEqual(d.hidden_meshes(meshes, 33), {2})
        self.assertEqual(d.hidden_meshes(meshes, 65), {1})

    def test_player_class(self):
        self.assertEqual(d.player_class_of("data/hd/character/player/Barbarian.json"), 4)
        self.assertEqual(d.player_class_of("hd/character/player/warlock.json"), 7)
        self.assertIsNone(d.player_class_of("hd/character/enemy/fallen1.json"))

    def test_attach_rotation_order(self):
        # (qY * qX) * qZ: z first, then x, then y
        q = d.attach_rotation([90.0, 0.0, 90.0])
        m = d.attach_matrix({"translation": [0, 0, 0], "rotation": [90.0, 0.0, 90.0], "scale": [1, 1, 1]})
        Rx = np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]])
        Rz = np.array([[0, -1, 0], [1, 0, 0], [0, 0, 1]])
        np.testing.assert_allclose(m[:3, :3], Rx @ Rz, atol=1e-12)
        self.assertAlmostEqual(float(np.dot(q, q)), 1.0)
        m = d.attach_matrix({"translation": [1, 2, 3], "rotation": [0, 0, 0], "scale": [2, 2, 2]})
        np.testing.assert_allclose(m @ [1, 0, 0, 1], [3, 2, 3, 1])

    def test_item_rules_and_player_transform(self):
        doc = {"entities": [ent("root",
                                {"type": "ChangeMeshLayersOnAttachComponent",
                                 "defaultLayerChange": {"layersToHide": 32, "layersToShow": 64},
                                 "playerClassOverrides": {"4": {"layersToHide": 0, "layersToShow": 0}}},
                                {"type": "OverrideAttachmentTransformComponent",
                                 "playerClassTransforms": {"1": {"translation": {"x": 1}}}})]}
        r = d.item_rules(doc)
        self.assertEqual(r.layer_change_for(None), (32, 64))
        self.assertEqual(r.layer_change_for(0), (32, 64))
        self.assertEqual(r.layer_change_for(4), (0, 0))     # the Barbarian's own
        unit = {"entities": [ent("root", {"type": "DefaultAttachmentTransformComponent",
                                          "defaultTransforms": {"0": {"translation": {"y": 5}}}})]}
        defaults = d.default_attach_transforms(unit)
        self.assertEqual(d.player_item_transform(r, defaults, 1, 0)["translation"], [1.0, 0.0, 0.0])   # the item's
        self.assertEqual(d.player_item_transform(r, defaults, 2, 0)["translation"], [0.0, 5.0, 0.0])   # the unit's
        self.assertIsNone(d.player_item_transform(r, defaults, 2, 5))                                 # none

    def test_default_variants(self):
        doc = {"entities": [
            ent("tr_hvy", part("torso", "hvy"), model("hvy.model")),
            ent("tr_lit", part("torso", "lit"), model("lit.model")),
            ent("tr_lit2", part("torso", "lit"), model("lit2.model")),      # two entities, one variant
            ent("sh", part("shield", "ssd"), model("ssd.model")),
            ent("rh", {"type": "UnitAttachmentComponent", "part": "rhand", "variant": "axe", "filename": "a.json"}),
            ent("rh2", {"type": "UnitAttachmentComponent", "part": "rhand", "variant": "lit", "filename": "b.json"})]}
        slots = {s.name: s for s in d.slots_of(doc, player=False)}
        self.assertEqual(slots["torso"].names(), ["hvy", "lit"])
        self.assertEqual(slots["torso"].variants[1].entities, [1, 2])
        self.assertEqual(slots["torso"].default, 1)                    # lit
        self.assertEqual(slots["shield"].default, 0)                   # the first listed
        self.assertEqual(slots["rhand"].default, 0)                    # an attachment slot: the first, lit or not
        self.assertTrue(slots["rhand"].can_be_empty)
        player = {s.name: s for s in d.slots_of(doc, player=True)}
        self.assertEqual(player["shield"].default, -1)                 # a player slot without lit wears nothing
        chosen = d.resolve(list(slots.values()), d.Dress.parse(["torso=hvy", "*=none", "shield=ssd"]))
        self.assertEqual(chosen, {"torso": 0, "shield": 0, "rhand": -1})   # torso cannot be empty; shield picked again
        on, off = d.chosen_entities(list(slots.values()), chosen)
        self.assertEqual((sorted(on), sorted(off)), ([0, 3], [1, 2, 4, 5]))

    def test_dress_parse(self):
        dr = d.Dress.parse(["torso=lit"], ["head=hd/items/helm.json", "5=hd/items/axe.json"])
        self.assertEqual((dr.variants, dr.items), ([("torso", "lit")], {0: "hd/items/helm.json", 5: "hd/items/axe.json"}))
        with self.assertRaises(ValueError):
            d.Dress.parse(["torso"])
        with self.assertRaises(ValueError):
            d.Dress.parse([], ["cape=x.json"])


@unittest.skipIf(gpu is None, "assetkit.view needs its requirements: %s" % (MISSING if gpu is None else ""))
class CliTests(unittest.TestCase):
    def test_flags(self):
        from assetkit.view import cli
        parse = lambda *argv: cli.build_parser().parse_args(["render", "hd/character/player/sorceress.json", *argv])
        self.assertIsNone(cli.dress_of(parse()))
        self.assertEqual(cli.dress_of(parse("--dressed")), d.Dress())
        dr = cli.dress_of(parse("--dress", "torso=hvy", "--item", "head=hd/items/cap.json"))
        self.assertEqual((dr.variants, dr.items), ([("torso", "hvy")], {0: "hd/items/cap.json"}))
        with self.assertRaises(SystemExit):
            cli.dress_of(parse("--dress", "torso"))


@unittest.skipIf(gpu is None, "assetkit.view needs its requirements: %s" % (MISSING if gpu is None else ""))
class LoadTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, path, doc):
        p = self.root / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(doc))

    def load(self, logical, dress):
        sk = SimpleNamespace(idx={"helmet": 0, "R_weapon_attach": 1})
        meshes = [SimpleNamespace(name=n, render_layer=r, joints=None, tris=np.zeros((1, 3), int), uv=None)
                  for n, r in (("base", 0), ("hair", 32), ("helmhair", 64))]

        def load_part(_fs, path, name="model", _lod=0):
            return scene.Part(name, path, list(meshes) if "head" in path else [meshes[0]],
                              sk if "items" not in path else None, {})
        fs = vfs.Layered([("fixture", self.root)])
        with mock.patch.object(scene, "load_model_part", side_effect=load_part):
            return scene.load_unit(fs, logical, dress=dress)

    def test_a_player_wears_lit_and_a_helm_hides_the_hair(self):
        helm = "hd/items/armor/helmet/cap.json"
        self.write("hd/character/player/sorceress.json", {"entities": [
            ent("root", {"type": "UnitRootComponent"},
                {"type": "DefaultAttachmentTransformComponent", "defaultTransforms": {"0": {"translation": {"y": 1}}}}),
            ent("head_lit", part("head", "lit"), model("head.model", 33)),
            ent("tr_lit", part("torso", "lit"), model("torso_lit.model", 1)),
            ent("tr_hvy", part("torso", "hvy"), model("torso_hvy.model", 1))]})
        self.write(helm, {"entities": [ent("mesh", model("hd/items/cap.model", 1),
                                           {"type": "ChangeMeshLayersOnAttachComponent",
                                            "defaultLayerChange": {"layersToHide": 32, "layersToShow": 64}})]})
        bare = self.load("hd/character/player/sorceress.json", d.Dress())
        self.assertEqual([p.model for p in bare.parts], ["head.model", "torso_lit.model"])
        self.assertEqual(bare.dressed, {"head": "lit", "torso": "lit"})
        self.assertEqual(bare.parts[0].hidden_meshes, {2})            # no helm: the hair shows, the helm hair does not
        worn = self.load("hd/character/player/sorceress.json", d.Dress.parse(["torso=hvy"], [f"head={helm}"]))
        self.assertEqual([p.model for p in worn.parts], ["head.model", "torso_hvy.model", "hd/items/cap.model"])
        self.assertEqual(worn.parts[0].hidden_meshes, {1})            # the helm hides the hair
        cap = worn.parts[2]
        self.assertTrue(cap.item)
        self.assertEqual((cap.attachment.bone, cap.attachment.transform[1, 3]), (0, 1.0))   # the unit's location 0
        self.assertEqual(cap.hidden_meshes, frozenset())              # the item's own mask is untouched

        renderer = gpu.Renderer.__new__(gpu.Renderer)
        renderer._skinned = {}
        renderer._prepare_draw = mock.Mock()
        with mock.patch.object(gpu.gr2, "skin", side_effect=lambda m, *_a: (np.zeros((1, 3)), np.zeros((1, 3)),
                                                                              np.zeros((1, 4)))), \
                mock.patch.object(gpu, "_material_draws", side_effect=lambda p, mi, m: [(0, 0, {}, {})]):
            pose = SimpleNamespace(worlds=np.eye(4)[None].repeat(2, 0), clip="", time=0.0, tracks=0, unsupported={})
            renderer.prepare(worn, poser=lambda _sk: pose)
        drawn = [c.args[2].name for c in renderer._prepare_draw.call_args_list if c.args[1] is worn.parts[0]]
        self.assertEqual(drawn, ["base", "helmhair"])

    def test_a_monster_attachment_takes_the_default_bone(self):
        axe = "hd/items/weapons/axe.json"
        self.write("hd/character/enemy/fallen1.json", {"entities": [
            ent("body", part("torso", "lit"), model("body.model")),
            ent("rh", {"type": "UnitAttachmentComponent", "part": "rhand", "variant": "axe", "filename": axe}),
            ent("rh2", {"type": "UnitAttachmentComponent", "part": "rhand", "variant": "club",
                        "filename": "hd/items/weapons/club.json"})]})
        self.write(axe, {"entities": [ent("m", model("hd/items/axe.model"))]})
        u = self.load("hd/character/enemy/fallen1.json", d.Dress())
        self.assertEqual([p.model for p in u.parts], ["body.model", "hd/items/axe.model"])
        self.assertEqual(u.parts[1].attachment.bone, 1)                # R_weapon_attach
        self.assertEqual(u.parts[0].hidden_meshes, frozenset())       # no visibleLayers: drawn whole
        none = self.load("hd/character/enemy/fallen1.json", d.Dress.parse(["rhand=none"]))
        self.assertEqual([p.model for p in none.parts], ["body.model"])

    def test_without_a_dress_the_old_load_is_kept(self):
        self.write("hd/character/enemy/x.json", {"entities": [
            ent("a", part("torso", "lit"), model("a.model")), ent("b", part("torso", "hvy"), model("b.model"))]})
        u = self.load("hd/character/enemy/x.json", None)
        self.assertEqual([p.model for p in u.parts], ["a.model", "b.model"])
        self.assertEqual(u.slots, [])


if __name__ == "__main__":
    unittest.main()
