"""Compare native HD monster donors against an optional authoring brief."""
import argparse
import json
from collections import Counter
from copy import deepcopy
from pathlib import Path, PurePosixPath

import numpy as np

from assetkit.monster3d import clips, rigfit
from assetkit.view import gr2, player, scene, vfs


def logical_unit(candidate):
    logical = vfs.normalise(candidate)
    return logical if "/" in logical else f"hd/character/enemy/{logical.removesuffix('.json')}.json"


def rig_inventory(skeleton, ignore):
    bones = [{"name": name, "parent": parent, "world": world}
             for name, parent, world in zip(skeleton.names, skeleton.parent, np.linalg.inv(skeleton.iwt))]
    rig = {"bones": bones, "ignore": ignore}
    points = rigfit.positions(rig)
    width, depth, height = np.ptp(points, axis=0)
    classification = rigfit.classify(rig)
    chains = classification["chains"]
    for chain in chains:
        root = points[skeleton.idx[chain["root"]]]
        members = points[[skeleton.idx[name] for name in chain["bones"]]]
        reach = float(np.linalg.norm(members - root, axis=1).max())
        chain["reach_over_height"] = round(reach / height, 4) if height else None
    return {"bone_count": len(bones), "joint_bounds": dict(zip(("width", "depth", "height"),
                                                              map(float, (width, depth, height)))),
            "roles": dict(sorted(Counter(info["role"] for info in classification["bones"].values()).items())),
            "chains": chains,
            "unweighted_extras": [name for name, info in classification["bones"].items()
                                  if info["role"] == "extra" and not info["weighted"]]}


def inspect(fs, unit, ignore=()):
    """Read the native assets in the extract without loading textures or rendering."""
    definition = json.loads(fs.read(unit))
    parts = [scene._components(ent) for ent in definition.get("entities", [])]
    root = next((c for c in parts if "UnitRootComponent" in c), {})
    model_paths = list(dict.fromkeys(vfs.normalise(c["ModelDefinitionComponent"]["filename"])
                                     for c in parts if "ModelDefinitionComponent" in c))
    sm_path = root.get("UnitRootComponent", {}).get("state_machine_filename")
    skeleton_path = root.get("SkeletonDefinitionComponent", {}).get("filename")
    animation_dirs = [PurePosixPath(unit).with_suffix("")]
    animation_dirs.extend(PurePosixPath(model).parent for model in model_paths)
    animations_path = next((str(folder / "animation/combined.animations") for folder in animation_dirs
                            if fs.exists(str(folder / "animation/combined.animations"))), None)
    notes = []
    missing = []
    state_doc = None
    if sm_path and fs.exists(sm_path):
        state_doc = json.loads(fs.read(sm_path))
    else:
        missing.append("state machine")
    skeleton, rig = None, None
    if skeleton_path and fs.exists(skeleton_path):
        _, tree = gr2.load_tree(fs.read(skeleton_path))
        skeleton = gr2.Skeleton(tree["Skeletons"][0])
        try:
            rig = rig_inventory(skeleton, ignore)
        except ValueError as exc:
            notes.append(f"Rig classification unavailable: {exc}")
    else:
        missing.append("unit skeleton")
    native = None
    if animations_path:
        native = gr2.load_clips(fs.read(animations_path), skeleton)
    else:
        missing.append("combined animations")

    models = []
    for model in model_paths:
        stem = model.removesuffix(".model")
        models.append({"model": model, "unsuffixed": fs.exists(model),
                       "lods": [k for k in range(5) if fs.exists(f"{stem}_lod{k}.model")]})
    unit_folder = PurePosixPath(unit).with_suffix("")
    body_paths = [str(unit_folder / f"{name}.model") for name in ("torso", "base_body")]
    body = next((m for path in body_paths for m in models if m["model"] == path and 0 in m["lods"]), None)
    return {"unit": unit, "rig": rig, "models": models, "author_body_template": body,
            "missing_inspection_data": missing, "notes": notes}, state_doc, native


def matching_chains(chains, selector):
    return [c for c in chains if selector in (c["role"], f"{c['role']}_{c['side']}")]


def compare(inventory, state_doc, native, brief, chains):
    from assetkit.monster3d.author import MODE_IDS, bind_states

    inventory = dict(inventory)
    states = state_doc.get("states", []) if state_doc is not None else None
    inventory["states"] = None if states is None else [
        {"name": s.get("_name", s.get("name")), "state_id": s["stateId"], "mode_id": s["modeId"],
         "mode": player.MODE_TOKENS.get(s["modeId"]), "skill_index": s.get("skillIndex"),
         "step_index": s.get("stepIndex"), "weapon_bindings": deepcopy(s.get("animationBindings") or {})}
        for s in states]
    inventory["native_clips"] = None if native is None else [
        {"name": name, "duration": round(c.duration, 4), "decodable": c.decodable(), "track_count": len(c.tracks)}
        for name, c in sorted(native.items())]
    bound = None if states is None else {
        name for st in states for names in (st.get("animationBindings") or {}).values() for name in names}
    inventory["unbound_native_clips"] = sorted(native.keys() - bound) if native is not None and bound is not None else None
    inventory["bindings_without_native_clip"] = sorted(bound - native.keys()) if native is not None and bound is not None else None
    inventory["unbound_sequence_states"] = None if states is None else [
        s["stateId"] for s in states if s["modeId"] == MODE_IDS["SQ"] and not any((s.get("animationBindings") or {}).values())]

    modes = brief.get("modes", {})
    needed = {mode["clip"] for mode in clips.hd_modes(brief).values()}
    aliases = brief.get("aliases", {})
    actions = needed | set(aliases.values())
    skills = brief.get("skills", {})
    skill_clips = {clip for skill in skills.values() for clip in skill["clips"]}
    mode_states = {} if states is None else {
        mode: [s for s in states if s["modeId"] == MODE_IDS[mode]
               or (mode == "WL" and s["modeId"] == 100 and s.get("_name") == "Walk")]
        for mode in modes}
    wclass = brief.get("legacy", {}).get("wclass", "hth")
    rig = inventory["rig"]
    rig_chains = rig["chains"] if rig else None
    selectors = brief.get("native", {}).get("chains", {})
    required = {**chains, **{s: max(1, chains.get(s, 0)) for s in selectors}}
    shortfalls, surplus = None, None
    if rig_chains is not None:
        coverage = {s: len(matching_chains(rig_chains, s)) for s in required}
        shortfalls = {s: n - coverage[s] for s, n in required.items() if n > coverage[s]}
        if required:
            bound_chains = {c["id"] for s in selectors for c in matching_chains(rig_chains, s)}
            surplus = {}
            for role in sorted({c["role"] for c in rig_chains}):
                group = matching_chains(rig_chains, role)
                available = [c["id"] for c in group if c["id"] not in bound_chains]
                excess = min(len(available), len(group) - required.get(role, 0))
                if excess > 0:
                    surplus[role] = {"count": excess, "candidate_ids": available}
    inventory["brief"] = {
        "chain_shortfalls": shortfalls,
        "surplus_chain_options": surplus,
        "modes_without_state": None if states is None else sorted(m for m, hit in mode_states.items() if not hit),
        "modes_without_native_weapon_binding": None if states is None else sorted(
            m for m, hit in mode_states.items()
            if hit and not any((s.get("animationBindings") or {}).get(wclass) for s in hit)),
        "skill_clips_without_actions": sorted(skill_clips - actions - aliases.keys()),
        "skill_clips_without_slot": sorted(skill_clips - needed - native.keys()) if native is not None else None,
        "clips_without_named_slot": sorted(needed - native.keys()) if native is not None else None,
        "reusable_clip_slots": sorted(native.keys() - clips.reserved_slots(brief)) if native is not None else None,
    }
    fit = inventory["brief"]
    fit["clip_slot_shortfall"] = (max(0, len(fit["clips_without_named_slot"]) - len(fit["reusable_clip_slots"]))
                                  if native is not None else None)
    body = inventory["author_body_template"]
    fit["lods_without_native_body_model"] = sorted(set(range(5)) - set(body["lods"])) if body else None
    fit["skill_state_plan"] = None
    fit["sequence_state_shortfall"] = None
    if states is not None:
        sequence = [s for s in states if s["modeId"] == MODE_IDS["SQ"]]
        fit["sequence_state_shortfall"] = max(0, len(skills) - len(sequence))
        if not fit["sequence_state_shortfall"]:
            # Run the author's native-ID reservation and fallback on copies to show which slots it would reuse.
            draft = {"states": deepcopy(sequence)}
            for st in draft["states"]:
                st.setdefault("skillIndex", -1)
                st.setdefault("_name", "")
            tagged = {idx: {**skill, "name": object()} for idx, skill in skills.items()}
            bind_states(draft, wclass, {}, {}, tagged)
            fit["skill_state_plan"] = {
                idx: next(s["stateId"] for s in draft["states"] if s["_name"] is tagged[idx]["name"])
                for idx in tagged}
    return inventory


def chain_requirement(value):
    role, _, count = value.partition("=")
    if role not in {"axial", "arm", "leg", "wing", "tail"} or not count.isascii() or not count.isdecimal():
        raise argparse.ArgumentTypeError("expected axial, arm, leg, wing or tail followed by =COUNT")
    return role, int(count)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", action="append", required=True, type=Path,
                        help="local asset data folder (repeat in lookup order)")
    parser.add_argument("--requirements", type=Path, help="optional monster.json with modes, HD clips and skills")
    parser.add_argument("--chain", action="append", default=[], type=chain_requirement, metavar="ROLE=COUNT",
                        help="required count for a skeleton chain role (repeatable)")
    parser.add_argument("candidates", nargs="+", help="native unit names or logical unit JSON paths")
    args = parser.parse_args(argv)
    brief = json.loads(args.requirements.read_text(encoding="utf-8")) if args.requirements else {}
    fs = vfs.Layered((str(i), root) for i, root in enumerate(args.root, 1))
    assets = {}
    candidates = []
    candidate_units = {logical_unit(candidate) for candidate in args.candidates}
    role_sources = brief.get("native", {}).get("chains", {})
    required_chains = dict(args.chain)
    for candidate in args.candidates:
        unit = logical_unit(candidate)
        candidate_brief = {**brief, "donor": candidate}
        for lookup in dict.fromkeys([unit, *map(logical_unit, clips.native_donors(candidate_brief))]):
            if lookup not in assets:
                ignore = brief.get("rig_ignore", ()) if lookup in candidate_units else ()
                assets[lookup] = inspect(fs, lookup, ignore) if fs.exists(lookup) else None
        data = assets[unit]
        if data is None:
            candidates.append({"unit": unit, "missing_inspection_data": ["unit JSON"]})
            continue
        result = compare(*data, candidate_brief, required_chains)
        result["native_animation_sources"] = {}
        for name, plan in clips.native_plan(candidate_brief).items():
            source = assets[logical_unit(plan["donor"])]
            have = source[2] if source is not None else None
            result["native_animation_sources"][name] = {
                "clip": plan["from"], "donor": logical_unit(plan["donor"]),
                "present": plan["from"] in have if have is not None else None}
        result["native_chain_sources"] = {}
        for role, donor in role_sources.items():
            source = assets[logical_unit(donor)]
            rig = source[0]["rig"] if source is not None else None
            result["native_chain_sources"][role] = {
                "donor": logical_unit(donor),
                "candidate_chains": [c["id"] for c in matching_chains(rig["chains"], role)] if rig else None}
        candidates.append(result)
    print(json.dumps({"candidates": candidates}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
