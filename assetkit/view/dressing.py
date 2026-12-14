"""How D2R dresses a unit: one variant per part slot, attached items, and the mesh layers items hide and show.

A unit JSON (`data/hd/character/...`) lists every variant of every part slot at once (`UnitPartComponent` part and
variant); the game draws one per slot. Attachments (`UnitAttachmentComponent`) hang an item's unit file from a bone, and
an item's `ChangeMeshLayersOnAttachComponent` rewrites the wearer's `visibleLayers` (a helm hides the hair under it, a
circlet does not). A mesh draws when its `meshRenderLayer` (0 reads as 1) meets its model's mask.

The rules, with the D2R.exe addresses they were read from, are ported from WhiteoutFlakes (Copyright (c) 2026, Fernando
Sahmkow, BSD-3-Clause; see assetkit/THIRD_PARTY.md): `src/io/d2r/d2r_unit_assembly.cpp` and
`src/renderer/profiles/diablo2r/d2r_unit_appearance.cpp` @e45af1a, and WhiteoutLib's `src/whiteout/models/d2r/unit_json.cpp`
and `include/whiteout/models/d2r/unit.h` @9c73a4e.

Nothing here reads files: `scene.load_unit(..., dress=Dress(...))` applies it while it loads the parts.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import PurePosixPath

import numpy as np

PLAYER_CLASSES = ("amazon", "sorceress", "necromancer", "paladin", "barbarian", "druid", "assassin", "warlock")
SLOTS = ("head", "torso", "legs", "rarm", "larm", "rhand", "lhand", "shield")
HEAD, RIGHT_HAND, LEFT_HAND, SHIELD = 0, 5, 6, 7
NONE = "none"


def slot_location(slot: str) -> int | None:
    """A part slot's classic component index, which is also its attach location: head 0, torso 1, legs 2, rarm 3,
    larm 4, rhand 5, lhand 6, shield 7, special1..special8 8..15; None for any other name."""
    if slot in SLOTS:
        return SLOTS.index(slot)
    if len(slot) == 8 and slot.startswith("special") and slot[-1] in "12345678":
        return 7 + int(slot[-1])
    return None


def default_attach_bone(location: int | None) -> str:
    """The bone an attachment uses when its overrideBoneName is empty (D2R.exe's table at 0x141728940): 0 helmet,
    5 R_weapon_attach, 6 L_weapon_attach, 7 shield_attach, "" for the other locations. D2R matches bone names exactly,
    case included."""
    return {HEAD: "helmet", RIGHT_HAND: "R_weapon_attach", LEFT_HAND: "L_weapon_attach", SHIELD: "shield_attach"}.get(
        location, "")


def layer_visible(mesh_render_layer: int, visible_layers: int) -> bool:
    """Whether a mesh draws: its meshRenderLayer (0 reads as 1) against its model's visibleLayers."""
    return bool((int(mesh_render_layer) or 1) & int(visible_layers))


def apply_layer_change(visible_layers: int, change) -> int:
    """A model's mask after an attached item's layer change (hide, show)."""
    hide, show = change
    return (int(visible_layers) & ~int(hide)) | int(show)


def player_class_of(unit_path: str) -> int | None:
    """The player class (0 Amazon .. 7 Warlock) of a player unit file (`hd/character/player/<class>.json`), else None."""
    p = PurePosixPath(str(unit_path).replace("\\", "/").lower())
    if p.parent.name != "player":
        return None
    return PLAYER_CLASSES.index(p.stem) if p.stem in PLAYER_CLASSES else None


def components(entity: dict) -> dict:
    return {c.get("type"): c for c in entity.get("components", []) if isinstance(c, dict)}


def _numbered(obj) -> dict:
    out = {}
    for k, v in (obj or {}).items() if isinstance(obj, dict) else ():
        try:
            out[int(k)] = v
        except (TypeError, ValueError):
            continue
    return out


def attach_transform(t) -> dict | None:
    """An attach transform (translation, rotation in Euler degrees, scale) when it has a translation, else None."""
    if not isinstance(t, dict) or "translation" not in t:
        return None
    vec = lambda v, d: [float((v or {}).get(a, d)) for a in "xyz"]   # noqa: E731
    return {"translation": vec(t.get("translation"), 0.0), "rotation": vec(t.get("rotation"), 0.0),
            "scale": vec(t.get("scale"), 1.0)}


def attach_rotation(rotation_deg) -> np.ndarray:
    """An attach transform's rotation as a quaternion (x, y, z, w): Euler degrees, (qY * qX) * qZ (D2R.exe
    sub_14051FC70), so applied Z, then X, then Y."""
    hx, hy, hz = (np.radians(np.asarray(rotation_deg, float)) * 0.5)
    qx = np.array([np.sin(hx), 0.0, 0.0, np.cos(hx)])
    qy = np.array([0.0, np.sin(hy), 0.0, np.cos(hy)])
    qz = np.array([0.0, 0.0, np.sin(hz), np.cos(hz)])
    return _qmul(_qmul(qy, qx), qz)


def _qmul(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return np.array([aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx,
                     aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz])


def attach_matrix(t: dict | None) -> np.ndarray:
    """4x4 column-vector matrix of an attach transform: scale, then attach_rotation, then translation; identity for None."""
    m = np.eye(4)
    if not t:
        return m
    x, y, z, w = attach_rotation(t["rotation"])
    r = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                  [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                  [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
    m[:3, :3] = r * np.asarray(t["scale"], float)
    m[:3, 3] = t["translation"]
    return m


# ---- an item's own rules -----------------------------------------------------------------------------------------------------

@dataclass
class ItemRules:
    """What an item unit file says about being worn."""
    layer_change: tuple | None = None                          # (hide, show): ChangeMeshLayersOnAttachComponent default
    class_layer_changes: dict = field(default_factory=dict)    # player class -> (hide, show)
    class_transforms: dict = field(default_factory=dict)       # player class -> attach transform (OverrideAttachment...)

    def layer_change_for(self, player_class: int | None):
        """The layer change for a player class, falling back to the default (monsters have no class: the default)."""
        if player_class is not None and player_class in self.class_layer_changes:
            return self.class_layer_changes[player_class]
        return self.layer_change


def item_rules(doc: dict) -> ItemRules:
    r = ItemRules()
    for ent in doc.get("entities", []):
        c = components(ent)
        ch = c.get("ChangeMeshLayersOnAttachComponent")
        if ch:
            d = ch.get("defaultLayerChange")
            if isinstance(d, dict):
                r.layer_change = (int(d.get("layersToHide", 0)), int(d.get("layersToShow", 0)))
            for k, v in _numbered(ch.get("playerClassOverrides")).items():
                r.class_layer_changes[k] = (int(v.get("layersToHide", 0)), int(v.get("layersToShow", 0)))
        ov = c.get("OverrideAttachmentTransformComponent")
        if ov:
            for k, v in _numbered(ov.get("playerClassTransforms")).items():
                t = attach_transform(v)
                if t:
                    r.class_transforms[k] = t
    return r


def default_attach_transforms(unit_doc: dict) -> dict:
    """A player unit's DefaultAttachmentTransformComponent: attach location -> transform."""
    out = {}
    for ent in unit_doc.get("entities", []):
        d = components(ent).get("DefaultAttachmentTransformComponent")
        if d:
            for k, v in _numbered(d.get("defaultTransforms")).items():
                t = attach_transform(v)
                if t:
                    out[k] = t
    return out


def player_item_transform(item: ItemRules, unit_defaults: dict, player_class: int, location: int) -> dict | None:
    """Where a player's item sits on its location's bone: the item's transform for this class, else the unit's for the
    location, else none. Alternatives, never composed (D2R.exe sub_1405567B0)."""
    return item.class_transforms.get(player_class) or unit_defaults.get(location)


# ---- slots and variants ----------------------------------------------------------------------------------------------------

@dataclass
class Variant:
    name: str
    entities: list = field(default_factory=list)   # indexes into the unit's entities
    item: str = ""                                 # an attachment's item unit file
    draws: bool = False                            # it has a model, an attachment or an effect

@dataclass
class Slot:
    name: str
    variants: list = field(default_factory=list)
    attachment: bool = False
    default: int = 0                               # index into variants, -1 for nothing
    can_be_empty: bool = False

    def names(self) -> list:
        return [v.name for v in self.variants]


def _draws(c: dict) -> bool:
    return any(k in c for k in ("ModelDefinitionComponent", "UnitAttachmentComponent", "VfxDefinitionComponent",
                                "ObjectEffectDefinitionComponent"))


def default_variant(slot: Slot, player: bool) -> int:
    """`lit` where the slot has it, else the first variant listed; an attachment slot the first listed. Variants that
    draw something come first, so a stale reference does not undress the slot. A player is dressed as the classic game
    dresses one with nothing equipped: `lit`, and nothing in a slot that has none (items and skill states fill those)."""
    if player and not any(v.name == "lit" for v in slot.variants):
        return -1
    for drawn_only in (True, False):
        first = -1
        for i, v in enumerate(slot.variants):
            if drawn_only and not v.draws:
                continue
            if first < 0:
                first = i
            if not slot.attachment and v.name == "lit":
                return i
        if first >= 0:
            return first
    return -1


def slots_of(doc: dict, player: bool) -> list:
    """The unit's part slots in first-seen order, each with its variants (entities naming one variant are one variant:
    Izual's torso is five models, all `lit`) and its default."""
    out, by_name = [], {}
    for i, ent in enumerate(doc.get("entities", [])):
        c = components(ent)
        part = c.get("UnitPartComponent") or {}
        att = c.get("UnitAttachmentComponent") or {}
        name = part.get("part") or att.get("part") or ""
        if not name or not _draws(c):
            continue
        variant = part.get("variant") if part.get("part") else att.get("variant", "")
        slot = by_name.get(name)
        if slot is None:
            slot = by_name[name] = Slot(name)
            out.append(slot)
        v = next((x for x in slot.variants if x.name == variant), None)
        if v is None:
            v = Variant(variant or "")
            slot.variants.append(v)
        v.entities.append(i)
        v.draws = True
        if att:
            slot.attachment = True
            v.item = att.get("filename", "")
    for slot in out:
        slot.default = default_variant(slot, player)
        slot.can_be_empty = slot.attachment or slot.default < 0
    return out


@dataclass
class Dress:
    """What to dress a unit in. `variants`: slot name (or "*") -> variant name or "none", applied in order over each
    slot's default. `items`: a player's items by attach location (0 head, 5 right hand, 6 left hand, 7 shield) -> item
    unit file. `layers`: apply items' layer changes and meshRenderLayer (False draws every mesh, as before)."""
    variants: list = field(default_factory=list)   # [(slot, variant)]
    items: dict = field(default_factory=dict)
    layers: bool = True

    @classmethod
    def parse(cls, specs=(), items=()) -> "Dress":
        """From CLI words: `slot=variant` (slot `*` for every slot) and `location=item path` (head, rhand, lhand,
        shield or a number)."""
        d = cls()
        for s in specs or ():
            k, _, v = str(s).partition("=")
            if not v:
                raise ValueError(f"dress {s!r}: use slot=variant")
            d.variants.append((k.strip(), v.strip()))
        for s in items or ():
            k, _, v = str(s).partition("=")
            k = k.strip().lower()
            loc = int(k) if k.isdigit() else slot_location(k)
            if loc is None or not v:
                raise ValueError(f"item {s!r}: use head|rhand|lhand|shield=<item unit file>")
            d.items[loc] = v.strip()
        return d


def resolve(slots: list, dress: Dress) -> dict:
    """slot name -> chosen variant index (-1 for nothing): each slot's default, then the choices by name in order."""
    chosen = {s.name: s.default for s in slots}
    for name, variant in dress.variants:
        for s in slots:
            if name != "*" and s.name != name:
                continue
            if variant == NONE and s.can_be_empty:
                chosen[s.name] = -1
                continue
            if variant in s.names():
                chosen[s.name] = s.names().index(variant)
    return chosen


def chosen_entities(slots: list, chosen: dict) -> tuple[set, set]:
    """(entity indexes drawn, entity indexes of the slots' other variants: not drawn)."""
    on, off = set(), set()
    for s in slots:
        for i, v in enumerate(s.variants):
            (on if chosen.get(s.name, s.default) == i else off).update(v.entities)
    return on, off


def model_mask(visible_layers: int, changes, is_item: bool) -> int:
    """A model's mask: an attached item rewrites the character's masks, never another item's."""
    mask = int(visible_layers)
    if not is_item:
        for ch in changes:
            if ch is not None:
                mask = apply_layer_change(mask, ch)
    return mask


def hidden_meshes(meshes, mask: int) -> set:
    """Indexes of a model's meshes its mask hides."""
    return {i for i, m in enumerate(meshes) if not layer_visible(getattr(m, "render_layer", 0), mask)}
