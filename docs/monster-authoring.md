# Authored monster: one Blender master to HD and Legacy art

This guide makes an original monster for both of D2R's renderers from one Blender file: the native HD unit (models,
textures, clips, state machine) and the classic (Legacy) DCC/COF sprites. Nothing is fitted to or traced from an old
sprite; the existing monster sets only the technical contract (modes, frame counts, speeds, events, directions). For the
route that rebuilds a monster from its classic sprite, see [monster-sprite-to-3d.md](monster-sprite-to-3d.md).

> This repository stores no Blizzard or mod art. The donor skeleton and clips are read from your own game copy (CASC
> cache or extract). Masters, renders and the generated files belong in your work folder or project, not in this repo.

## Ten stages from classic sprites to an HD monster

Use this route when classic sprites define the design. For an original text brief, continue with
[what you need](#what-you-need). These production stages include manual work beyond the
[runner phases](#the-runner). Merge the JSON fragments into existing work files, keeping other fields.

### 1. Extract classic references and write the brief

Write [the brief](#authoring-from-a-brief)
and run `python -m assetkit.monster3d author run <work> --only spec`. Decode DCC components in
COF layer order. Keep all eight directions on a common ground anchor. Label each frame with mode,
direction, index and elapsed time. Mark wind-up, the attack event (`e1`, COF value 1), recovery,
fall, floor contact and corpse. Compare with `monster.json`. Keep source sprites as local references.

### 2. Approve the concept and close-ups

Draw front, back, side and three-quarter views at one scale. Add separate face-on close-ups of
the shield, weapon, head or helmet and both hands. Show the grip and attachment points. Include
[hold and readability sheets](#the-concept-set). On explicit human approval run
`python -m assetkit.monster3d author approve <work>`. Reapprove changed sheets.

### 3. Generate each part with image3d

Give the body and each part separate entries in `image3d.json` with distinct output GLBs.
Local ROCm TripoSG is one option. A whole-body image gives the face and fingers few pixels
and can fuse gear to the torso. Isolated views preserve edges and let you regenerate a single
part. Inspect the reverse side, silhouette and grip before assembly.

### 4. Close, seat and refine the mesh

[Repair open surfaces](#open-mesh-repair). Orient and size each part from its views, then
use `place.icp` on matching contact surfaces to seat it. Inspect the overlap in profile.
Save aligned prop surfaces for weighting before using Blender's Exact Boolean union on pieces
to fuse. Run `refine` and check all five results in `refine/report.json` on the reduced mesh.

| Check | Expected result |
|---|---|
| Watertight surface | Zero open edges |
| Manifold topology | Zero nonmanifold edges |
| Connectivity | One island in the fused body |
| Triangle count | Within the configured budget |
| Grounding | Lowest vertex at the configured floor within tolerance |

### 5. Fit the rig and weight rigid props

Read the donor skeleton from your own CASC installation read-only via `libcasc.so` or use its
extract. Run `rig` and inspect `rig/overlay.png`, `rig/gate.json` and stress poses.
An axis-aligned box can catch a pauldron or forearm behind a shield. Use a bounding volume
hierarchy (BVH) to measure proximity to its actual surface instead.

Example `refine.json` fragment. Substitute the fitted bone and aligned mesh.

```json
{
  "props": [{
    "mode": "bvh", "mesh": "parts/shield.npz", "bone": "hand_L",
    "guard_bones": ["shoulder_L", "forearm_L"], "max_distance": 0.012, "body_clearance": 0.003
  }]
}
```

Supply a GLB with node transforms or an NPZ with `verts` and `faces` in Blender axes.
For a raw generator GLB supply a 4 × 4 affine `transform` into the normalized `mesh.npz`
frame. BVH loading converts axes before applying this matrix. Include the height normalization,
floor alignment and offset that `refine` applied to the body. Store the aligned reference outside
`refine/`. The runner deletes `refine/part_<i>.npz` before reading props.
Inspect each entry in `rig/gate.json` under `props`. Require a positive `assigned_count`,
zero `split_verts` and zero `leaked_guard_verts`. These counts cover the selected and guarded
vertices. Inspect the silhouette to catch missed parts outside the search distance.

Tune both distances in mesh units. Limit the search with `max_distance` and protect nearby
body vertices with `body_clearance`. A listed guard segment wins when its distance is at most
the surface distance plus that clearance. Guarded vertices deliberately lose the prop bone's
weight even when it also skins the body. Inspect the resulting joint deformation.
Use actual rig names and paths relative to `refine.json`. Rotate the hand and elbow independently. The whole shield
should follow one bone at full weight while the arm and shoulder deform freely.

### 6. Project and approve the PBR textures

Run `texture` with curated views and 2048 × 2048 maps. Inspect registration around eyes, fingers
and plate edges. Drop a misaligned side view and check coverage again. Keep plates opaque,
set roughness and metalness by material, and confine glow to luminous details. Inspect alpha
separately if a plate appears translucent. After the first look review show the human owner
lit and unlit game-scale sheets. Record approval of this texture revision in `provenance.md`
before animation. This additional checkpoint applies to sprite rebuilds. The runner's
`author approve` marker covers concept files only.

### 7. Author and retarget clips

Follow [motion receipts](#motion-receipts) for every mode. Preserve native curves on compatible
channels. **Never copy absolute donor world orientations across divergent bind poses.** Apply
bind-relative rotation deltas or author the incompatible motion. For a scratch comparison
on matching bone names, run from the toolkit root with the Blender executable in `BL`.

```sh
python -m assetkit.monster3d reapply donor megademon1 src.npz --clips walk,attack1
"$BL" -b new.blend -noaudio --python assetkit/monster3d/blender/clips_bl.py -- reapply src.npz --delta --save out.blend --actions walk,attack1
```

Native plans default to `"orientation": "donor"`. The 35° world bind rotation guard covers
matched bones selected for keying. Body transfers exclude `rig_ignore` and `native.skip`
matches. A chain override checks only its selected chain. In Python the equivalent is
`reapply.retarget(..., orientation="donor", threshold_deg=35, active=bone_names)`.

For divergent binds set `"native": {"orientation": "delta"}` in `monster.json` for both body
and chain transfers. A source at rest should reproduce the target rest pose. Inspect shoulders,
wrists and feet. Reserve `"rebind"` for preserving authored world poses across rest edits.
It bypasses the guard and is the low-level Python API default.

Example `monster.json` options for a native attack and authored walk. Replace timings with
measured values. The walk omits `from` and needs the independent per-mode sample exception
before building the full set. A scratch transfer alone never supplies the runner's evidence.

```json
{
  "modes": {
    "WL": {"clip": "walk", "frames": 12, "speed": 256},
    "A1": {"clip": "attack1", "frames": 16, "speed": 256, "events": {"9": 1},
           "from": "attack1", "from_event": 0.5625}
  },
  "style": {"weight": 1.1, "speed": 1.0, "aggression": 1.0}
}
```

- **Walk.** Sample a C1 periodic cubic Hermite curve with matching value and tangent at
  the wrap. Solve both legs with symmetric IK half a cycle apart. For the returned keys, check
  `keys[0][1] == keys[-1][1]` (equal poses at times 0 and 1). Watch planted feet through the seam at game speed.
- **Melee.** Use C1 non-uniform cubic Hermite interpolation with tangents scaled to each
  interval. Drive the swing from foot plant through pelvis, trunk, shoulder, elbow and wrist.
  Set `hit_frame` from `e1` (9 above). Peak the strike at contact, then follow through and recover.
- **Death.** Sample DT frame `i` at `i × 256 / (25 × speed)` seconds. Match the classic collapse
  and floor contact frame by frame. Hold the last grounded DT pose in DD without a jump.

For a custom Blender script, save the following as `clip-options.json`. These are keyword
arguments for `assetkit.monster3d.clip_author`. Pass the walk object to
`build_symmetric_walk_cycle(walk_bones, **options["walk"])` and the melee object to
`build_kinetic_melee_swing(swing_bones, **options["melee"])`. Map role names to actual bones.
The walk expects straight bind legs with `pelvis`, `thigh_L`, `calf_L`, `foot_L` and the corresponding
`_R` roles. Both helpers return a list of (normalized time, pose, hold flag) keys.
The swing needs pelvis, torso, shoulder, elbow and wrist. Adjust lengths in rig units.

```json
{
  "walk": {"frame_count": 12, "thigh_length": 0.5, "calf_length": 0.5,
           "stride_length": 0.65, "lift_height": 0.12, "stance": 0.6},
  "melee": {"frame_count": 16, "hit_frame": 9, "samples_per_frame": 4, "axis": "z"}
}
```

### 8. Export native HD assets, effects and cadence

Run `export` and inspect the staged unit, state bindings, clip timelines and dependencies.
Example `monster.json` fragment with illustrative paths and tuning values.

```json
{
  "hd_walk": {
    "velocity": 4, "run": 8, "target_period": 0.8, "duration": 0.8, "base_move_speed": 4
  },
  "vfx": [{
    "clip": "attack1", "name": "contact_spark",
    "particle": "data/hd/vfx/particles/contact_spark.particles",
    "models": ["data/hd/vfx/models/spark.model"],
    "textures": ["data/hd/vfx/textures/spark.texture"],
    "bone": "hand_R", "offset": [0, 0, 0], "start": 0.36, "duration": 0.12
  }]
}
```

When the runner generates `monster.json`, add one-line JSON values to `brief.md` so they
survive regeneration. For example, `hd_walk: {"target_period": 0.8, "duration": 0.8}`
reads speeds from the project tables. Put the JSON event array on a `vfx:` line.
For a standalone spec, read `Velocity` and `Run` from the target's `monstats.txt` row. Match the HD cycle duration
and `MoveAnimationSelectComponent.baseMoveSpeed` to the intended period at those speeds.
For WL, `base_move_speed = velocity × target_period / duration`. Run-only walk options use
`run` in place of `velocity`. A blank or nonpositive `Run` falls back to `Velocity`.
For a shared option the run period is `target_period × velocity / run`.
Specify either the target period or the base speed. When both are given they must agree.
The exporter warns when classic WL at the donor speed would cycle more than twice as
fast as requested. Durations and periods are seconds. Check foot travel at both speeds. Keep this HD-only and leave gameplay
`monstats.txt`, COF speeds and events unchanged. For each `SpawnVFX` verify the clip,
attachment bone, offset and particle, model and texture dependencies in the staged data.
The optional `state` overrides the timeline key, which defaults to the exported clip slot.
Use a unique event name within that state. List model and texture dependencies explicitly.
Export preloads these and the particle in both the unit and `combined.timelines`.
For a death effect use `"clip": "death"` and keep the window within DT.
Here contact is frame 9 at 25 fps, or 0.36 seconds. Check that the effect ends on schedule.

### 9. Review the exported game rig offline

Use the wgpu game rig viewer (`hdkit.view`, here `assetkit.view` with `--rig game`).
Render lit, albedo and ambient occlusion (AO) passes. Make eight-facing sheets and synchronized
side-by-side GIFs of the export, stock donor and classic sprites at game size and normal speed.
Check the log for rest-pose fallback. Inspect every frame in the grids, including seam, hit and
DT → DD. Complete [independent review](#read-the-review-before-anyone-else-does) before launch.

### 10. Verify live in HD and restore the slot

Follow [in-game testing](../.agents/skills/d2r-in-game-testing/SKILL.md). Snapshot and hash the
authorized hidden test slot before staging. Use a private Xvfb display and keep game audio
strictly muted from launch through exit. With OpenLoader and `testharness`, use `level` to enter
the test area, `spawn` to inspect locomotion, attacks, attachments and effects, and `kill` to
check the fall and corpse. Record evidence for every mode and check Legacy where shipped.
Even on failure, close the game, remove test-only additions, restore the slot and verify
byte equality against the original snapshot. Record the comparison in provenance.

## What you need

- Blender 4.5 LTS (headless is enough), `ASSETKIT_CONFIG` pointing at an `assetkit.toml` whose `[monster3d]` names the work
  folder and the D2R data (an extract, or the CASC cache folder `assetkit.view` fills).
- The monster's runtime contract from its tables: `monstats` (code, AI, skills and their modes), `monstats2` (base
  weapon class, directions, modes used) and its COF timing (frames, speed, events per mode). Keep the frame counts and
  speeds: then `animdata.d2` and every gameplay timing stay as they are.
- A native HD base donor. Use the [donor advisor](monster-donor-advisor.md) to compare HD state bindings, clip slots,
  rig proportions, spare chains and LODs. Use `monstats2` for the target’s gameplay modes and weapon class. Choose the
  base and any secondary motion sources by inspecting their fit to the brief.

## The monster config

`monster.json` (keys of [monster-sprite-to-3d.md section 21](monster-sprite-to-3d.md#21-the-monster-config) plus three):

```json
{
 "name": "mymonster", "unit": "my_unit", "folder": "hd/character/enemy/my_unit", "donor": "megademon1",
 "token": "xx", "body_material": "megademon_body1", "scale": 0.9,
 "modes": {
  "NU": {"clip": "neutral", "frames": 8, "speed": 168},
  "A1": {"clip": "attack1", "frames": 14, "speed": 200, "events": {"7": 1}},
  "DD": {"clip": "dead", "frames": 1, "speed": 256}
 },
 "aliases": {"walk2": "walk", "run": "walk", "knockback": "gethit", "sequence": "neutral"},
 "legacy": {"comp": "tr", "style": "lit", "wclass": "hth", "dirs": 8, "canvas": [240, 200], "anchor": [120, 165],
            "palette": "act1"}
}
```

- `modes`: per classic mode the Blender action (named like the donor clip slot it fills), the classic frame count, the
  COF speed and the COF frame events (1 attack, 2 missile, 3 sound, 4 skill). A mode lasts `frames / (25 x speed / 256)`
  seconds in both renderers.
- `aliases`: donor clip slots filled with another action. A slot named nowhere gets `neutral` held still.
- `legacy`: the classic output: component, style, weapon class, directions, the render canvas and the anchor pixel (the
  ground point), the act palette. Optional `alpha` (cut, default 0.5) and `light`.
- `body_material`: the donor material whose mesh is replaced (default: the largest mesh). `scale`: game units per
  Blender unit.

## The steps

Run from the toolkit root with `PYTHONPATH=.` and `ASSETKIT_CONFIG` set. `BL` is the Blender executable; the Blender script
is `assetkit/monster3d/blender/author_bl.py`.

| Step | Command | Output |
|-|-|-|
| 1 donor rig | `python -m assetkit.monster3d author rig --monster m.json rig.json` | the donor's bones and bind matrices |
| 2 rig in Blender | `BL -b --factory-startup -noaudio --python author_bl.py -- rig rig.json rig.blend` | armature `rig`, collections `LOD0`..`LOD4` |
| 3 model | your own work in `rig.blend` (or a script, see the example) | `master.blend`: mesh, weights, maps, one action per clip |
| 4 export | `BL -b master.blend -noaudio --python author_bl.py -- export export/` | LOD meshes, bind, clips, maps |
| 5 HD unit | `python -m assetkit.monster3d author hd --monster m.json export/ stage/` | `stage/overlay`: models, textures, clips, skeleton, unit JSON |
| 6 model index | `python -m assetkit.monster3d author index --monster m.json stage/ <mod>/data/hd/model_lod_desc.bin` | the new model path's LOD records |
| 7 classic frames | `BL -b master.blend -noaudio --python author_bl.py -- render m.json render/ [--ss 2]` | `render/<MODE>/d<dir>_f<frame>.png` |
| 8 classic files | `python -m assetkit.monster3d author legacy --monster m.json render/ data/` | DCC per mode, COF per mode, palshift.dat |
| 9 cross-check | `python -m assetkit.monster3d author check --monster m.json stage/ data/` | clip lengths vs COF, events, directions, boxes, state-machine bindings to declared animations |
| 10 compare | `python -m assetkit.monster3d author sheet --monster m.json stage/ data/ sheet.png` | HD row above Legacy row per mode, classic direction order |
| 11 provenance | `python -m assetkit.monster3d author manifest --monster m.json master.blend export/ stage/ data/ manifest.json` | toolkit commit, Blender version, input hashes, every output file's size and sha256 |

Then copy `stage/overlay` and `data/` into the mod, point the monster's HD entry at the new unit (`monsters.json`
`"<Id>": "<unit>"`; keys are case-sensitive) and check every mode in game.

Step 3 for a generated mesh: `BL -b rig.blend -noaudio --python assetkit/monster3d/blender/rig_bl.py -- rig.json mesh.npz work/ [--tris 40000]`
fits the donor skeleton to the mesh (no hand-placed joints; `mesh.npz` holds `verts` and `faces` in Blender space, z up,
facing -y) and skins it. The work folder gets `classification.json` (chains by role and side, the schema the clip step
reads, documented in `assetkit/monster3d/rigfit.py`), `landmarks.json`, `joints.json`, `gate.json` (every vertex
weighted, the dominant bone belongs to the vertex's body part (below), joints inside the mesh, and every weighted joint the fit had
to push into the mesh listed under `snaps`; a push over 5% of the body height fails the gate, it is a fit error; `absent`
gives each chain left at rest and why), `overlay.png`, `stress.png` and `fit.blend`. The jaw hinge and tongue go to a mouth landmark measured on the head of the mesh, with every bone under them (mandibles). The head is the mesh beyond the neck and, on an upright trunk, what juts out in front of the face below it (a beak, a snout, a jutting jaw: mesh ahead of the whole chest band below it). The jaw and tongue may only weight the head below the hinge (`rigfit.mouth_region`): a vertex bone heat gives them elsewhere (a front shell, the skull) is moved to the nearest trunk bone (`mouth_filled`), and `gate.json` `mouth` gives each one's vertices and those `outside` (any fails the gate); `mouth_front` counts the vertices at the front of the face (the mouth) they weight, and none fails the gate. A limb the mesh does not have stays at rest and takes no weight. Leg tips are looked for on the floor; a joint
with no mesh at the donor's bend (a straighter limb than the donor's) goes onto the measured limb axis. When no donor
chain is found on the mesh, `gate.json` fails with an `error` and nothing is weighted. Each chain may only claim its own body part: a chain
of a role in `--absent` (the spec's anatomy) is dropped first; a limb whose measured axis turns more than 90 degrees from
the donor's (a spider's palp running back over a beetle's shell) is dropped and the others are measured again without
it; a limb that ends on a limb with more of the mesh (a wing reaching down a hanging arm) is dropped too. A dropped chain stays at rest, takes
no weight and is listed with its reason; a chain dropped by those two rules fails the gate until the brief confirms the
role with `absent:` (or the mesh gets the part). A vertex's body part is the nearest present limb whose fitted bones lie
within twice the limb's radius (its median cross-section) and nearer than the trunk's, else the trunk; a vertex bone
heat gave to a limb outside every limb's part (a shell over the thighs) is moved to the nearest trunk bone
(`trunk_filled` counts them), and a limb's joints centre in mesh near its measured axis, or in all the mesh around
them when at least 90% of it is the limb's own part (a spider's bent knee stays bent, a high donor knee does not sink
into a shell). Central chains (trunk, tail) keep root, tip and joints on the symmetry plane. Limits:
the mesh must be symmetric about a plane; two same-side legs can still claim each other's vertices; a donor limb whose
mesh part lies more than 90 degrees from the donor's pose is dropped, not bent; read `overlay.png`.

**Hand-fitting a chain.** Read `refine/` and `rig/` landmark images (`rig/overlay.png`) for every chain. Where the fit puts one wrong (an A-posed arm on a T-posed donor, a leg ending on a robe's hem), give its joint points in `refine.json` `joints`: `{"arm_R": [[x, y, z], ...]}`, root to tip, in the mesh frame of those images (Blender space, z up, facing -y). Refine and the rig phase use them as given (`rig_bl.py --fit refine.json`) and measure the other chains around them; every gate still runs. `props`: `[{"chain": "arm_R", "box": [[x0, y0, z0], [x1, y1, z1]]}]` makes the vertices in the box (a held sword) that chain's part, weighted to its hand bone alone.

[examples/monster_author/proto_biped_bl.py](../examples/monster_author/proto_biped_bl.py) builds step 3 by script: a
capsule biped on the `megademon1` profile with keyed clips for every mode. It proves the route before any real art.

## The runner

The runner is a tool the authoring agent uses (see [authoring from a brief](#authoring-from-a-brief)), not a
conveyor belt: where it halts, the agent looks, fixes by hand and runs it again.

`python -m assetkit.monster3d author run <work dir> [--from PHASE] [--only PHASE]` runs the phases in order (`spec`,
`concept`, `image3d`, `refine`, `rig`, `texture`, `clips`, `export`, `qa`, `integrate`) and records each in `<work dir>/state.json`: the sha256 of its inputs and outputs, its gate
result and its round count. A phase whose inputs and outputs are unchanged is skipped; a failing gate halts the run with
one report line, and a gate that names an owning phase re-runs it first (at most `max_rounds` times, default 0: a reroll is the artist's call, set in
`<work dir>/author.json`). A tool that fails inside a phase halts with `STOP <phase>: ...`. The report names the phase
and file to open; fix the cause and run again (or `--from <phase>`). The table under "The steps" is what the phases
run, kept for doing one step alone.

- `spec` reads `brief.md` (UTF-8, a byte-order mark is fine; `name`, `donor`, `size`, `project`, optional `unit`, `body_material`,
  `absent`, `extra_data`; one `key: value` per line) and writes `monster.json`. The token comes from the project's `monstats`, the modes from `monstats2`, and each
  mode's frames, speed and events from its COF (searched in the project, then the `extra_data` folders, then the game's).
  `extra_data` is optional: `;`-separated read-only data folders (each laid out like a `data` folder, with `global/monsters/...`),
  for COFs held in neither, such as a classic mod's extracted archive. Nothing from them is copied into outputs. A mode with no COF or no clip slot
  fails the spec; nothing is invented.
- `concept` waits until the owner approves the sheets in `concept/*` and the orchestrator runs `author approve <work dir>`, which writes
  `concept.approved` (the sha256 of the sheets). Every later phase refuses without a matching marker, so a changed sheet
  needs a new approval. This is the only owner stop enforced by the runner. It refuses, naming the file, when a required `hold*` or
  `readability*` sheet does not open as an image (an empty or partial write).
- Legacy `canvas` (`w,h`), `anchor` (`x,y`) and `palette` are read from optional brief keys; without them the author
  tool's own defaults apply. `BaseW` must be set in `monstats2`.
- `rig_ignore` (brief key, e.g. `rig_ignore: spirit, bendy, ref`; `monster.json` gets the list) lists bone-name words the rig fit leaves out: a second rig in
  the donor's skeleton (diablo's spirit copy, which otherwise doubles every chain) or twist helpers. They stay in the
  export, unchained and unweighted, free to carry extra parts by hand.
- `absent` (e.g. `absent: wing`) lists the donor chain roles the monster does not have (`arm`, `leg`, `wing`, `tail`);
  it goes into `monster.json` and to the rig fit as `--absent`.
- `refine` reads `<work dir>/refine.json` (format in `refine.py`): the generated body glb, the reference views and, per
  re-generated part (head, hand), its glb, its crop and the crop box. It places each part from its crop (`place.py`: the
  quarter turn whose silhouette matches the crop, the crop box in the side view, the width from the front view, no
  constants), takes the neck origin and axis from the donor rig when `rig` is given, grafts, fuses and gates the mesh.
  A hand or foot names its donor chain (`"chain": "arm_R"`): it is grafted at the chain's hand/wrist (or foot/ankle) bone
  measured on the body, sized and centred in x on the front silhouette there (the pixels nearer another chain, such as
  a thigh the hand touches, are left out), and the cut removes only the old hand, not the body beyond the wrist plane.
  It needs the donor rig: `rig`, default `rig/rig.json`, which refine makes with `author rig` from `monster.json` when
  it is missing. The gate fails a part stretched more than `max_stretch` (largest over smallest axis scale, default
  1.25): its generated proportions differ from its crop's, so re-generate it rather than distort it. The 1.25 default
  rests on two samples only: a head at 1.05 and the body's own hand at 1.07, with a deliberately enlarged claw failing at
  1.34. The body and each part GLB must be closed. Open edges stop this phase before Blender because the cut can hang.
  For open TRELLIS.2 output, follow [open-mesh repair](#open-mesh-repair). Blender gets `blender_timeout` seconds (default 1800; the pilot
  grafts took 8 to 9 minutes). The run first deletes the previous `mesh.npz`, `refine/body.npz`, part files and
  report, so a failed run leaves nothing stale for the gates.
  A mesh glb from a provider must be plain (float positions, no Draco or quantization): `read_glb` raises otherwise.
- `image3d` reads `<work dir>/image3d.json` (format in `phases.py`): per mesh an image (or a sheet and a crop box, cut by
  `gen crop`), seed, quality and the glb to write, made by the `[monster3d.gen]` mesh provider (default TRELLIS.2). refine.json
  names these glbs.
- `rig` runs `author rig`, `author_bl.py rig` and `rig_bl.py` on `mesh.npz` (with `monster.json`'s `absent`, when set, as `--absent`) into `rig/` (`rig.json`, `fit.blend`,
  `classification.json`, `landmarks.json`, `gate.json`, `overlay.png`); its gate is rig_bl's weight gate. It runs before
  `texture` because the fit makes the master (armature and skinned LOD0) the projection paints.
- `texture` copies `rig/fit.blend` to `texture/master.blend`, puts refine's UVs on it (`texture_bl.py uv`) and runs
  `texproj texture` with `<work dir>/texture.json` (the texproj spec, paths relative to the work dir). A view whose
  fitted overlap stays under `min_overlap` fails the gate.
- `clips` copies the textured master to `<work dir>/master.blend` and runs `clips_bl.py clips` with the rig's
  classification and landmarks (report in `clips/report.json`).
- `export` clears and rebuilds `export/`, `stage/`, `render/` and `data/` (steps 4, 5, 7 and 8 above). Use the
  [scratch preview export](assetkit.md#preview-an-authored-monster) for iteration on one clip or mode. The final export
  still builds the full set.
- `integrate` copies `stage/overlay` and the folders of `data/` into the project's data folder, maps the monstats Id
  to the unit in its `hd/character/monsters.json`, runs `author index` on its `hd/model_lod_desc.bin` (both must exist:
  build the mod once first), writes `manifest.json` and gates on `author check`.
- A later phase lists the files earlier phases wrote as its inputs, so editing one re-runs it; each phase writes its
  own files (a later phase copies a .blend before changing it), so an unchanged phase stays skipped.
- `qa` (assetkit/monster3d/qa.py) renders `qa/<round>/` (`look.png`, `anim.png`, `hdleg.png`), runs the numeric
  pre-check (silhouette overlap per concept view, reported as advice in `result.json` and never a failure, `texproj.overlap` at `overlap_tol` 0.01 and `overlap_min` 0.85 as in the texture phase, strict IoU reported alongside, with texproj.sheet_mask, speckle and island counts, `texproj.colour_match`
  against the concept, HD vs Legacy silhouette match; thresholds under `"qa"` in `author.json`, defaults untuned until
  checked on a known-good monster) and, only if that passes, writes `judge.json`: the round, the sha256 of the sheets
  and the rubric with `score: null`, `scored_by` and `notes`. The artist fills each score 1 to 5 and `scored_by` (`author`, or
  `reviewer` when the scores are a reviewer's), then the run goes on. The
  rubric items and `judge_min` come from qa.py and the config, never from the file; a file for another round or other
  sheets, missing, or with any score unset stops the run as "not judged" (never a pass). A form the author scored
  passes with a printed advice that no reviewer looked. A low score retries the item's owner phase. The independent
  look review writes its own form ([the look review](#the-look-review)), which gates nothing.
- A failing gate re-runs its owner phase and every phase after it up to the failing one, within `max_rounds`; an
  owner may be a function of the work dir (it must name an earlier phase). `qa` starts a new round when the stage
  and data files, the concept sheets or the `"qa"` config changed. `export` also runs `author check`; `refine` runs
  the mesh gate on its own `mesh.npz` (`verts`, `faces`) and fails without it.
- A phase is `run(w)`, `inputs(w)` and optionally `gate(w)` (returning `None` or a report), listed in `run.PHASES`;
  `refine.py` and `phases.py` hold them.

### Parametric clips for any skeleton (step 3's actions)

`assetkit/monster3d/blender/clips_bl.py` writes one action per clip of the monster config (neutral, walk/run, attack,
cast, gethit, death, dead; knockback and sequence fall back to gethit and neutral) from
`blender/clip_templates.json`, on the skeleton the rig fit classified (`classification.json`, see `rigfit.py`):

```
BL -b master.blend -noaudio --python clips_bl.py -- clips m.json classification.json [--report r.json]
BL -b master.blend -noaudio --python clips_bl.py -- sheet m.json frames/ [yaw]
python -m assetkit.monster3d clipsheet m.json frames/ clips.png     # a row per mode, event frames boxed in red
```

Bones are found by role and geometry, never by name; a missing limb is skipped and the rest still moves. Poses are
keyed at fractions of the clip, so any `frames`/`speed` fits; the attack's contact key and a cast's release key sit at
`event frame / frames` of the mode that plays the clip (an event outside the clip is an error; a key is kept inside
0.2..0.9 of the clip for wind-up and follow-through, and a moved one is printed and listed under `moved_events` in
`--report`; modes sharing a clip must agree on the fraction; `--landmarks` leaves out limbs the mesh has none of). Turns are about rest axes
(`M^-1 q M`), chain moves are tip totals spread down the chain, and the death fall is grounded on the mesh's lowest
point. Looping clips (neutral, walk/run) key explicit matched tangents, so the cycle does not slow at the seam; the centre of gravity (`cog`) moves every parentless bone, so legs hanging off a root that is not the axial one follow. The gait comes from the limb count and the body's posture (biped, quadruped, many-legged, floating). Three
optional numbers in the monster config tune the feel: `"style": {"weight": 1, "speed": 1, "aggression": 1}`, each clamped to 0.5..2 (zero or negative is an error);
`speed` scales stride and sway, not tempo (tempo is the mode's `frames` and `speed`).

## The master in Blender

- Bones keep the donor's names and parents. Their D2R bind is stored per bone as `d2r_offset`, so you may move bones in
  edit mode to change proportions: `author hd` writes the moved bind into the unit's own skeleton. Binds must stay
  rigid (no scale or shear).
- Meshes in `LOD0`..`LOD4`, skinned by vertex groups named after bones (4 weights kept per vertex). A missing lower LOD
  is decimated from LOD0. One material: image textures on Base Color, optional Normal Map and Roughness.
- One action per clip, its frame range stretched over the mode's length. Put a strike or cast at the event frame:
  frame `e` of `n` is at `e / n` of the action.
- Axes: D2R is y-up facing +z; Blender is z-up facing -y.

### The high-to-low bake (a standard step)

The game mesh is a remeshed, decimated copy of the generated surface, so the detail (cracks, filigree, ribs) has to come
back as maps. The refine phase keeps the generated surface at full resolution as `refine/body_high.npz`: same frame, with the same
body cuts and the same placed, morphed parts as the game mesh (only the voxel fuse, seam smoothing and decimation are left
out), so old and new heads or hands never overlap in it. The texture phase bakes the tangent-space normal map and AO from it onto the game mesh's UVs at the export size
(`texture_bl.py apply --high-npz`), and `author_bl.py export` carries that normal map into the HD `_nrm`. With
several texture sets (one per LOD0 material) every set gets its own normal and AO bake from the high-poly and its own ORM;
set i > 0 reads `set<i>_roughness.png` / `set<i>_metal.png` when present, else the images its material already has. Your part:

- Set `cage` and `ray` in `texture.json` (Blender units, defaults 0.06 and 0.12). Raise them where the bake has holes or
  flat patches; lower them where one part picks up another's surface (a hand baking the thigh behind it).
- Baking colour yourself (a generator's own textured mesh onto the game mesh): bake `EMIT` with the Base Color
  wired into an Emission shader, never `DIFFUSE` colour, which stores base colour x (1 - metallic) (0.75 at metal 0.5
  came out 0.537). The toolkit's own bakes (`texture_bl.py`, `hdbody_bl.py`, `hdcap_bl.py`) already use `EMIT`.
- Inspect `texture/normal.png` and `orm.png` and a lit render: seams, waviness, inverted islands, skewed detail.
- Fix artefacts by hand (cage, ray, the mesh or UVs, a paint-over of the map) and bake again. A `high` mesh in the master
  overrides `high_npz` when you sculpt or build the high-poly yourself.

## Classic output facts

- Camera: orthographic, 30 degrees down, 11.314 classic pixels per world unit (a sub-tile is 2 units, 32 px across its
  diagonal).
- Directions in D2's order: 0 SW, 1 NW, 2 NE, 3 SE, 4 S, 5 W, 6 N, 7 E. `assetkit.view` facing `k` (0 = screen bottom,
  clockwise) shows classic direction `VIEW_KEY[k]` in `author.py`.
- Colours: palette indices 1..224 only (the same in every act palette; 0 is transparent), nearest in CIELAB. A DCC cell
  holds at most 4 codes, so busy 4x4 cells are reduced to their best 4 colours.
- The encoder skips cells that did not change since the last frame (the equal-cell stream) and writes every other cell
  whole. A direction whose streams pass the format's 20-bit size limit fails with an error: use fewer or smaller frames.
- Click-targeting uses the current mode's COF box; `legacy` writes the union of the mode's frame boxes.

## The orchestrated run

The default for a monster from a brief. One thin orchestrator keeps the owner's rules and the process; fresh sessions
do the art; other fresh sessions look at it. It exists because the one-agent run on Lucion (#570) was summarized several
times, each summary kept the tasks and dropped the process, and the author judged its own work.

A session is an agent that starts with no part of another's conversation (a sub-agent or a lane).

### Roles

| Role | Starts | Ends | Brief |
|-|-|-|-|
| Orchestrator: the only one the owner talks to; never edits art | with the owner's brief | after the mod PR merges | [monster-orchestrator.md](../templates/monster-orchestrator.md), kept as `<work>/ORCHESTRATOR.md` |
| Author: one per phase | when the phase before it ended | when its phase is done and its reviews are answered, or its context is long; after writing `HANDOFF.md` and reporting | [monster-phase-author.md](../templates/monster-phase-author.md) |
| Look reviewer: fresh every time | at the three review points | after its report | [monster-look-reviewer.md](../templates/monster-look-reviewer.md) |
| Toolkit lane | when a toolkit bug or a reusable script comes up mid-run | when its PR is open and reviewed | [lane-prompt.md](../templates/lane-prompt.md) |

The orchestrator's brief holds the run's paths, the owner's rules quoted verbatim, the process checklist and a table of
sessions. An author's holds the phase, what to read first, the paths, the owner's rules verbatim and when the phase is
done. A reviewer's holds only the concept and the sheets: no handoff, provenance or author's notes.

### Author phases

Each starts from `<work>/brief.md` and `HANDOFF.md` (the concept session from the owner's text, which it turns into
`brief.md`) and ends by writing
`HANDOFF.md`, with its "Process steps owed" filled in for that phase and the next.

| Phase | Done when |
|-|-|
| Concept | [the concept set](#the-concept-set) is in `concept/` and the owner approved it |
| Model + texture | mesh, graft, bake and texture done; tails, wings and limbs [separate](#parts); a first export and `review look` sheet (a first rig fit is enough) |
| Rig + clips | the hand-fit rig and every mode's clip, with game-size previews and the current grids reviewed |
| Integrate + game check | exported and in the mod; after the review, every mode seen in HD and Legacy in a slot, game closed, mod PR open |

### Reviews and the owner

For sprite rebuilds also obtain [texture approval](#6-project-and-approve-the-pbr-textures).
Single-approval rules below describe the original text-brief route.

- A reviewer examines the first look sheet, the grids after each animation round, and the latest sheets before the
  game check. An image-only agent may see only a GIF’s first frame. Use grids for frame coverage and GIFs for owner playback.
- At each of these points the author reports the round and stops. The orchestrator starts the reviewer (an author never
  starts its own) and sends its report back to that author, who answers each note in `provenance.md` (changed, or why
  not) and only then goes on. If that author has ended, a new one for the same phase takes the notes.
- The owner sees a round only after that (the concept set has no look review). For sprite rebuilds, wait for texture approval too. See [owner stop](#owner-stop). The orchestrator runs `author approve` on the owner's explicit yes.
- After two targeted attempts, carry the open defect, evidence and attempted fixes in `provenance.md` and `HANDOFF.md`.
  Keep the next phase moving and include the open item in the orchestrator’s next owner update.
- No gates and no automated pass/fail: reviews advise and the run is driven by eye.

### Owner messages

The owner talks only to the orchestrator.

- A rule goes into `ORCHESTRATOR.md` word for word, then to every session it binds and every later brief.
- Feedback on a phase goes, quoted, to that phase's author; a new one when the old one ended or its context is long.
- A toolkit problem goes to the toolkit lane. The author keeps authoring, working round it in `<work>/src/`; the lane
  says which commit to pick up. Toolkit PRs merge before the mod PR.
- A status question the orchestrator answers itself.

### Rules for every session

- **The tool rule.** Before writing a script, look for a tool (`docs/monster-fidelity-tools.md`) or a script in the
  reference run ([`examples/monster_author/leoric`](../examples/monster_author/leoric/README.md)). A script a later
  monster would need again becomes a tool in `assetkit/monster3d`, with a test and a line in
  monster-fidelity-tools.md, in its own PR, during the run. Tuning for the one monster stays in its `src/` folder.
- **A handoff before the context fills.** Write `<work>/HANDOFF.md` from
  [templates/monster-handoff.md](../templates/monster-handoff.md): state, the process steps owed, the owner's rules in
  force (quoted), known issues, next steps.
- **Generators.** `python -m assetkit.monster3d gen doctor` lists each image and mesh adapter and whether its
  interpreter, repository and weights are present, and which one `[monster3d.gen]` selects.

### The single-agent fallback

For a short run (a recolour, a small fix to a shipped monster, no sub-agents available): one agent does every phase and
opens its own toolkit PRs alongside. It still uses fresh sub-agents for the look reviews where it can. Known failure:
context summaries keep the task list and drop the process (read every frame, look review before the game check, no
gates). Write the process steps owed into `HANDOFF.md` from the start and reread it after every summary; move to the
orchestrated run if the work outgrows one context.

## Authoring from a brief

The [d2r-monster-author](../.agents/skills/d2r-monster-author/SKILL.md) skill is an agent-driven run: the agent is the
artist and takes the owner's plain text to a fully modelled, animated monster in D2R. The owner steps in once, to
approve the concept. Every other step, including the hand fixes, is the agent's. "The agent" below is whichever author
session holds the phase in [the orchestrated run](#the-orchestrated-run).

1. **Brief.** Ask the owner for a plain-text brief if they have yet to give one. Start concept work once it arrives.
   The agent turns that text into `<work>/brief.md`: `key: value` lines (`name`, `donor`, `size`,
   `project`, optional `unit`, `body_material`, `canvas`, `anchor`, `palette`, `absent`, `holds`) and the description,
   saved as UTF-8 (a byte-order mark is fine). The body comes only from the text: which parts exist, how many, and which
   side carries what (one horn, one claw arm). Nothing assumes anatomy or mirror symmetry; every asymmetry goes into
   each image prompt and the part list of `refine.json`. The brief also has a **hold and motion** part
   ([the concept set](#the-concept-set)): `holds:` (the weapon and the hand or hands on it, or `nothing`), the rest
   hold, one line per mode on how it moves, and the donor clips to start from.
2. **Images.** Concept, views (front first; side, back and three-quarter pass the front as `--ref`), close-ups (head,
   hands, feet, weapon) and revisions (the current image as `--init`, the judge's notes in the prompt) come from
   `python -m assetkit.monster3d gen image "<prompt>" <out.png> [--ref ...] [--init ...]`; the codex adapter writes
   `<out.png>.json` provenance (the others write only the image). `[monster3d.gen] image` picks the adapter: `codex` (default, a separate Codex worker
   with OpenAI image generation), `files` (owner-supplied pictures) or `diffusers` (a local FLUX.2). `gen doctor` lists which
   adapters are usable on this machine (interpreter, repository and weights present). A Codex blocker (no `codex`, no
   ChatGPT login, `image_generation` off, no image) is never a silent switch: the agent retries or fixes the cause;
   to use another adapter it sets `[monster3d.gen] image` explicitly and writes the image's
   `<out.png>.json` itself: `{"adapter": ..., "reason": ...}`.
3. **Concept approval.** The owner reviews `concept/`. The orchestrator runs `author approve <work>` on their explicit yes. This is the only owner
   stop ([owner stop](#owner-stop)), so the set covers everything the owner will judge later: the design, the hold,
   the motion and how it reads at game size ([the concept set](#the-concept-set)). `author approve` hashes every file
   in `concept/` and refuses a folder without a `hold*` sheet (unless the brief says `holds: nothing`) or a
   `readability*` sheet.
4. **Mesh.** The approved concept and its part close-ups go through the `[monster3d.gen]` mesh generator (the `image3d`
   phase, `image3d.json`). See [generator choice](#generator-choice) to compare them. [Inspect before rigging](#inspect-before-rigging)
   while the suspect parts can still be generated separately, fitted and baked.
5. **Fit, rig, texture, animate, export, by hand.** From here the agent does everything, with the scripts and gates as
   tools. A complete run to copy from, every script in order: [the King Leoric reference run](../examples/monster_author/leoric/README.md). It writes `refine.json` and `texture.json` in `<work>` (formats in `refine.py`, `texproj.py`) and uses
   [the runner](#the-runner) phase by phase,
   where the runner fits the source. Use the [manual mesh route](#open-mesh-repair) for open generated meshes.
   Look at the stage images and judge the output by eye.
6. **Hand fixes.** A failed step or gate shows where to look; the agent opens the output, sees what is wrong and fixes
   it by hand, then continues:
   - pose, joints and held props: `refine.json` `joints` and `props` ([hand-fitting a chain](#the-steps));
   - weights and mesh: in Blender, in the master or `rig/fit.blend`, then `--from` the next phase;
   - masks and crops: the texture spec, the crop boxes;
   - data: `brief.md`, `monster.json`, the mod's tables.

   Rigs are hand-fit per monster: read every chain in the landmark images and place the wrong ones; there is no
   universal auto-fit. Seed rerolls are not a fix: reroll only when the generated mesh itself is the fault, and then
   with a changed prompt or crop. Thresholds are not loosened to pass. When a gate is wrong for this design (a part the
   gate does not model), the agent decides, writes the gate, its value and the reason into the provenance
   (`manifest.json` and the run notes) and continues. The owner is never asked to lower a gate.
7. **Toolkit bugs.** Report it to the orchestrator for a toolkit lane and keep going; do not wait for its review or
   merge (in [the fallback](#the-single-agent-fallback), patch it and open the PR yourself).
8. **Judge.** Score every rubric item in `qa/<round>/judge.json` 1 to 5 from `look.png`, `anim.png` and `hdleg.png`
   against the concept, with the look review's notes in hand ([the look review](#the-look-review)), then run again; a
   low score's notes go into the fix or the revision prompt.
9. **Integrate and check in game.** HD and Legacy output for every mode, `author check` clean, the unit mapped
   (`monsters.json`, `model_lod_desc` via `author index`) and copied into the mod (the `integrate` phase). The agent
   checks every mode in game in HD and Legacy in a game slot ([testing](testing.md#who-runs-the-check), the
   [d2r-in-game-testing](../.agents/skills/d2r-in-game-testing/SKILL.md) skill), following
   [Check a monster's modes](testing.md#check-a-monsters-modes): a crop of every mode in HD and again in Legacy in
   `<work>/game/`, with `game/check.json` (missing modes listed, the `blz-log.txt` lines that name the unit).
   [Trigger and prove special modes](testing.md#trigger-and-prove-special-monster-modes) when the normal pass misses a sequence.
   `author manifest` lists the crops by hash. A reviewer reads the crops without the game.
10. **Done** when the monster is in game with screenshots of every mode, `author manifest` (provenance, with every
   overruled gate and its reason) is written and the mod PR has passed independent review and is merged (by the
   orchestrator, or by the artist in a fallback run with none; [ai-workflow](ai-workflow.md)). Work folders, renders,
   generated images and meshes stay out of Git.

### The concept set

On the King Leoric run the owner approved four turnaround views in 20 minutes, then sent about 20 corrections over the
next 8 hours. None were about the design: they were about how the sword is held, how the attacks and the walk move, and
how the model reads at game size. The concept set settles those before approval.

| Sheet in `concept/` | What it shows |
|---|---|
| `front`, `side`, `back`, `threequarter` | the turnaround (front first; the others pass it as `--ref`) |
| `hold.png` | the rest pose with the weapon held exactly as in game: which hand or hands, where the thumb points, the blade raised, hanging or dragged. Not needed when the brief says `holds: nothing` |
| `pose_<mode>.png` | one key pose per attack (`pose_a1.png`, `pose_a2.png`, `pose_s1.png` ...): the strike at its hit frame, the whole body's part in it |
| `readability.png` | the front view reduced to game height on a dark ground, next to a native monster of the same family at the same height |

The brief's hold and motion part, for example:

```
holds: greatsword, both hands on the grip, right hand above, thumbs toward the tip
rest: blade hanging down and back, tip near the ground
WL: slow heel-to-toe, the blade swaying with the hips
A1: windup over the right shoulder, whole-body overhead chop landing on the hit frame, follow-through
A2: weight loads on the left before a diagonal cleave, lead foot planted through contact, then recover to the rest hold
NU: breathing lifts the chest a little, blade hangs steady, loose cloth settles
DT: knees take the weight first, blade strikes the floor, cloth settles after the body stops
DD: hold the final fallen silhouette
donor clips: skeleton1 (1hs), preview each source on the master
```

Prompt patterns, modelled on the close-up prompts that worked on Leoric (`gen image` with the approved front view as
`--ref`):

- hold: "The same character from the reference image in its rest pose, holding the <weapon> exactly as in the game:
  <hands, grip, thumb, blade direction from the brief>. Strict front orthographic view, whole figure in frame, same
  design and colours as the reference, flat plain light grey background, no text."
- key pose: "The same character from the reference image at the moment of impact of its <mode> attack: <the line from
  the brief>. Three-quarter view from slightly above, whole figure in frame, same design and colours, flat plain light
  grey background, no text."
- readability: no prompt. Render a native monster of the same family with `assetkit.view render` at 1x, scale the
  concept front to the same height in pixels (the native's height times the brief's `size`), and put both side by side
  on the game's dark ground colour (for example `#1b1b1e`), at 1x and at 3x nearest-neighbour.

## Fidelity: from the concept to the game look

The steps above say what runs; this section says how to keep the concept's quality through them. It was worked out on a
King Leoric remake (skeleton king, crown, sword) and holds for any monster.

### Roles

- **Concept art** comes from the image provider (default: OpenAI image generation through Codex). The owner approves it.
- **The mesh** comes from the image-to-3D generator, one run per part.
- **Everything else is the agent's, by hand:** graft, reduction, bake, texture, calibration, rig, animation, export.
  Scripts and gates are tools, not a conveyor belt: run a step, look at its output, fix what is wrong, continue. The
  agent fixes blockers itself and never asks the owner to lower a gate.

### Owner stop

For a text brief, concept approval is the only owner stop. Sprite rebuilds also require texture approval. The agent's own checks (the stage sheet, the
native comparison, the grip check, the GIF previews) still run, and each is recorded in the provenance. (The extra
owner reviews on the Leoric remake were for calibrating the pipeline, not part of the process.)

### Generator choice

- **TRELLIS.2-4B** (MIT) is the default: by far the sharpest shapes and a usable PBR texture, on an RTX
  5070 Ti 16 GB at depth 10 (`1536_cascade`). Its nvdiffrast dependency is under NVIDIA's
  non-commercial licence, so the route fits free, non-commercial mods; a commercial mod uses TripoSG ([providers](monster-providers.md)).
- **TripoSG** (MIT) is the fallback: closed, fast and light, but softer.
- **Hunyuan3D-2.1** (`hunyuan21`) is optional only: the Tencent licence excludes the EU, the UK and South Korea. Flag it
  in provenance when used; ship nothing from it where that licence does not fit.
- Choose by eye, not by name: run the same crops through each candidate and compare the raw outputs side by side under
  identical clay renders (same camera, light and background). Keep that sheet (`raw_generators.png`) in the work folder.

### Parts

- Generate separate close-ups of the head (with its crown or helmet), the weapon and any other detailed part, each from a
  crop of the approved concept (`gen image` with the crop as `--ref`), then run each through the generator.
- Generate the weapon too. Do not hand-build it: a hand-built prop loses the concept's ornament and style.
- Mask the weapon out of the body's input image so the body run does not fuse it into the hand.
- Tails, wings and limbs need clear separation wherever they should move independently. Start with separate
  parts when the concept overlaps them or thin sheets disappear from the generator's input view.

#### Inspect before rigging

Inspect each independently moving limb, tail, wing or weapon while the mesh is still easy to change. Use the
front, side, three-quarter and back views from [the stage review](#the-stage-gate). Compare full views and
close-ups in clay and with the unlit source colour. Orbit the joins and check the back of thin parts. A
silhouette overlap in one view can hide a gap, a shared bridge or intersecting sheets.

For a suspect join, pick one vertex on each surface and a small box around the contact, away from the intended
attachment. Read world-space coordinates in Blender by snapping the 3D cursor to each selected vertex. Use the
same origin and scale as the file on disk. The probe takes a raw GLB (converted to Blender axes) or refine's
`verts`/`faces` NPZ. Bounds are the lower XYZ corner followed by the upper XYZ corner. For example

```text
python -m assetkit.monster3d meshinspect geometry body.glb --region -0.4 -0.2 0.3 0.4 0.2 1.0 --part -0.2 0 0.6 --limb 0.2 0 0.6
python -m assetkit.monster3d meshinspect texture wing-baked.png --reference wing-source.png
```

- **Shared surface or intersection.** The geometry probe reports the snapped vertices, their distance from the
  supplied points, and whether the local surfaces connect along edges or cross. If an anchor selects a corner
  shared by separate surfaces, move it onto one surface. Confirm both snaps in the viewport. The probe uses
  complete triangles inside the box and looks for a non-coplanar crossing between the selected disconnected
  surfaces. Move or expand the box if the crop cut off the contact. Inspect coplanar sheets and self-intersections
  on one connected surface by isolating the suspect faces in Blender. A confirmed bridge away from the attachment
  is a reason to regenerate the part separately or replace it with a graft. For separate surfaces that cross,
  first try trimming or reseating the parts.
- **Projection smear or dark bake.** Use matching unlit crops of the same part at the same size, angle and scale.
  Use transparent backgrounds or tight, padding-free crops. The probe flags coarse detail loss against the source
  and very dark colour, with or without a reference. It matches average luminance before comparing detail and skips
  that comparison on nearly black crops. Check another view before acting. If colour streaks are present on the raw part, regenerate that part with clearer separation in the input. If they appear only after
  projection or baking, inspect that part's UVs, source alignment and ray reach. Try an isolated bake with a
  corrected cage or ray distance. If the unlit colour is intact and only the lit preview is dark, inspect AO
  and normals first.
- **Choose the modular route early.** When the approved concept overlaps parts that need independent motion, or
  a thin membrane disappears edge-on, make a close-up with a clear silhouette and generate that piece
  separately. Use [placement](monster-fidelity-tools.md#place-seating-a-separately-generated-part) as a starting
  point, then hand-fit and trim the join. Keep the original high-poly pieces for the
  [bake](#reduction-and-bake). Check the isolated piece and the assembled result before full rigging.

Keep the marked views and the probe output with the stage notes. Recheck the same region after each targeted
fix. After two attempts, record the unresolved symptom, evidence and attempted fixes under the two-attempt
rule. Use the evidence and artist judgment to decide whether to regenerate, graft, refit or proceed.

### Graft

- When a part replaces the body's version, remove all of the body's own geometry under it: for a head that is the skull,
  jaw, top of the neck and any hair curtain, together with the generator's colours on them. There is never a doubled
  head.
- Trim the close-up too: remove what the body already has (pauldron bits, a second collar).
- Seat the part on its own collar (the concept's collar, neck cloth, medallions) so it rests on the body with no gap.
  Place it by ICP against the body's version first (`fidelity place`), then adjust by hand (a head often sits lower
  than ICP puts it) (Leoric: [`icp_head.py`](../examples/monster_author/leoric/remake/icp_head.py)).
- Check the join from 4 angles (front, side, three-quarter, back), raw and textured.
- Weapons are rigid on the wrist bone (one weight, no blending). A generated hand that grips the weapon is rigid on the
  wrist as well.

### Reduction and bake

- Bring the game mesh to game scale, close each independently skinned texture-set mesh, remove stray pieces, and
  stay within the triangle budget and 65,535 vertices per mesh. The Leoric remake used 40,000 triangles across body,
  head and sword.
- After assembly, remove loose mesh islands below a size threshold (generator crumbs, floating shards) and list what
  was removed, with sizes, in the run notes.
- Reduction alone only loses detail (filigree, rib gaps, teeth, hair strands). Always bake the high-poly onto the game
  mesh ([the high-to-low bake](#the-high-to-low-bake-a-standard-step)): the texture phase bakes normal and AO per texture
  set from `refine/body_high.npz`, with `texture.json` `cage` and `ray`.
- Roughness and metal are packed into each set's ORM from the set's images
  (`set<i>_roughness.png`, `set<i>_metal.png`, else the material's own). To keep the generator's PBR, bake its colour,
  roughness and metal onto the game mesh's UVs with `fidelity pbrbake` and apply them with `texture_bl.py apply` (not
  the projection, which writes its own) (Leoric: [`colbake_bl.py`](../examples/monster_author/leoric/remake/colbake_bl.py),
  [`rmbake_bl.py`](../examples/monster_author/leoric/remake/rmbake_bl.py)).
  Bake colour through `EMIT`, never `DIFFUSE`: a diffuse colour bake multiplies by (1 - metal).
- Watch for near-black AO (a two-sided high-poly sheet: the ray leaving its back hits the body; lower `ray` or fix the
  sheet), inverted normals on two-sided sheets, and inside-out faces after the voxel skin. Look at every baked map and a
  lit render before moving on.
- Rebuild LOD1 to LOD4 from the new LOD0 (`author_bl.py export` decimates them when the master's LOD collections are
  empty). Never keep LODs of an older mesh.

#### Open-mesh repair

TRELLIS.2 can produce open sheets. Keep the original textured high-poly GLBs for the bake. For a small local hole,
repair a copy in Blender: merge duplicate boundary vertices where they belong together, bridge or fill the hole,
recalculate normals, inspect the seam and check for remaining open edges before passing a plain GLB to `refine`.

For widespread openings, assemble the visible high-poly parts by hand, then duplicate each texture set for the
game mesh. Solidify thin sheets and voxel remesh the duplicates, using enough resolution to retain teeth, fingers
and gaps between moving parts. Weld, remove loose fragments, decimate and unwrap the lows. Inspect the silhouette
and seams from the game facings. Bake from the preserved textured highs to those lows, then continue with the
manual [master, rig and export steps](#the-steps). The Leoric [Blender build script](../examples/monster_author/leoric/remake/build1_bl.py)
shows the solidify and voxel sequence. Fit the thickness and voxel size to the current mesh.

### Texture

- The default final look is the generator's own PBR texture, baked onto the game mesh.
- Recolouring is optional, used only when the owner asks. When used, shift hue and value per masked zone and keep all of
  the shading; never paint a zone flat.
- Small targeted shifts are fine without asking when the generator missed the concept's colour, for example a sword's
  guard and pommel moved to the concept's gold: mask the zone by position, shift hue by the median difference to the
  concept crop, map saturation and value rank for rank onto the crop's pixels, and leave the rest untouched.
- Several materials (body, head, weapon) can each keep their own texture set on one HD mesh: one topology group and
  material binding per Blender material.

### The stage gate

Render every step where quality can degrade, identically, and write what each one lost:

| Stage | What is rendered |
|---|---|
| 1 raw | each generator output placed, uncut |
| 2 assembled | cuts done, parts seated |
| 3 game mesh | reduced, clay |
| 4 baked | baked normal and AO, clay |
| 5 textured | the final texture set |
| 6 recolour (optional) | only when a recolour is used |
| 7 AssetKit x4 | the exported HD model, game rig, 4x scale |
| 8 AssetKit x1 | real game size (shown enlarged with nearest-neighbour) |

- Each stage: 4 views (front, side, three-quarter, back) plus head, chest and weapon close-ups, all with one fixed camera,
  light and background (Blender for stages 1 to 6, AssetKit for 7 and 8).
- Write a one-line loss note per stage ("lost: crown filigree, rib gaps") and put all stages on one contact sheet. A loss
  that is not won back by a later stage is a fix to make, not a note to keep.
- `python -m assetkit.monster3d review stages --work <run> <stage dir>...` makes the sheet: one folder per stage
  holding a PNG per view (same stems in every folder) and its loss note in `note.txt`. For stages 7 and 8 copy
  `review look`'s renders (`look_renders/unit_x4_d<facing>.png`, `unit_x1_...`) into their own two folders under the
  view names the other stages use.

### Rig and weights

- Judge the mesh only in its rest pose until rigging re-binds it. Old clips played on a new mesh with a different rest
  pose make limbs look missing; that is not a mesh fault.
- Vertices near a wrist follow that wrist.
- Reassign cloth off the arm bones before the step that returns the arms to their rest pose; cloth on an arm bone is
  dragged into a slab.
- Drop weights on bones far from a vertex's main limb.
- Seat the weapon's grip inside the closed fist at bind pose, and prove it with close-ups from the game facings.
- A slab that looks one-sided or black is usually a weight fault, not a backface: on Leoric they were cloth weighted to
  the arms. Check the weights before flipping normals.
- Measure stretch per clip against a posed reference. Both tools skin the skeleton's rest pose by default. For a donor
  whose animations start far from that pose, use `--reference-clip neutral` to compare to the first idle frame. That
  comparison can miss distortion already present in the idle. Treat the numbers as advisory and inspect the frames.
  For each edge, the ratio divides posed length by reference length. Excess measures length beyond 1.5 times the
  reference. `s5_stretch` reports each clip's summed excess, max ratio and share of edges over 1.5x and 2x. Use
  `s5_stretch.edge_stretch` to count edges with excess over 0.1. To locate them, run
  `python -m assetkit.monster3d review stretch --work <run> <stage overlay> --clip <clip>`. The tool shows the worst
  frame from three facings and colours each face by its highest edge ratio (blue 1, yellow 1.5, red 2 and up). The
  tools exclude collapsed reference edges and edges touching the rigid part. Faces with no usable edges appear gray.
  Group the stretched edges by their two dominant bones to find the joint. If an edge stretches and both ends mainly follow the
  same bone, the edge has mixed weights.
- Smooth the weights with `fidelity weights --smooth`. It runs after the guards in the same `weights` call and leaves
  the wrist guard's and the envelopes' vertices alone; add the head, feet and the weapon's hand with `--rigid`. On
  Leoric, 30 passes took the walk's worst stretch from 82x to 11x.
- Armour and bare bone on a limb move rigidly with it (`fidelity weights --envelope`). It picks vertices by distance
  only: choose an `--envelope-radius` small enough to miss the robe beside the limb, and check the report's envelope
  count. An envelope that reaches the robe drags the robe with the arm. On Leoric a rigid upper arm ([`fix_bl.py`](../examples/monster_author/leoric/rig2/fix_bl.py),
  `LEO_LUA_R`) tore the shoulder, so leave the shoulder to the smoothing.
- Long cloth panels (a tabard, a front flap) go on the rig's cloth chain, if it has one. Near the legs, blend each
  vertex from the thigh and calf weights to the chain by its distance from the leg bones, so the panel's back stays
  on the legs. Hang
  the chain toward the ground after the clip's cloth springs, or the panel sticks out like a plank when he leans.
- Edit the mesh in place only when a fault is local and cannot be weighted away. Leoric's cases were sliver faces that
  the return to rest stretched into a flat "beak" at the elbow, and loose islands under 30 faces. Write each cut down
  in the provenance.

### Native reference

Compare the result with a native D2R monster of the same type (a skeleton for Leoric: `skeleton1`) under identical
AssetKit settings:

```
python -m assetkit.monster3d review look --work <run> --unit hd/character/enemy/<unit>.json     --native hd/character/enemy/skeleton1.json --root <stage overlay> --root <game data>
```

It renders both at game size (shown x4, nearest-neighbour) and at x4, facings 0, 16 and 40, with the game rig on one
background, into `<run>/review/<n>/look.png`. Run it straight after the first export and after every look change.
For other settings call `python -m assetkit.view render <unit json> --dir64 0,16,40 --scale 4 --rig game ...` directly.

**Diablo in the offline viewer.** A build 95032 extract reproduced the red and white blotches in both the lit and
albedo passes. Diablo's unit includes four auxiliary models on `visibleLayers: 1073741824`, and the viewer can
draw them over the torso. For a body-colour comparison, render the native unit with the rest of your matching options
and the following exclusions. Render the candidate separately with the same camera, time, lighting and size.

```text
python -m assetkit.view render hd/character/enemy/diablo.json --root <game data> --rig game --dir64 0,16,40 --size 420x420 --passes lit,albedo --hide part:entity_right_hand --hide part:entity_left_hand --hide part:entity_VFXShell --hide part:entity_spirit --out <compare dir>
```

In that reproduction, the default lit facing 0 averaged 55.54 luma versus 18.17 with those models hidden. Use the
filtered preview for comparison before changing the authored model's colours. Automatic native visibility remains
unresolved. A viewer-wide default needs verified layer behavior across states and effect previews.

- **Material calibration.** Read the native monster's own maps and bring each texture set into its ranges: albedo median
  luminance, roughness, occlusion and metal. Metal only on light metal parts; cloth and bone stay dielectric. ORM alpha
  (specular) as the native maps have it. Check the channel packing against the native maps
  ([hd-monsters.md](../knowledge/hd-monsters.md#route-3-an-original-monster-from-one-blender-master)).
- **Luminance.** Measure the mean luminance of both figures in the identical renders, not only the look. If the model is
  still darker because of the generator's texture, offer the owner a uniform albedo lift (Leoric: 25%) in the run
  report, without waiting. Never apply it unasked.
- From the top-down game camera the top of the skull or head can show through a crown or helmet. Check it at 4x and 1x
  and fix the mesh or texture.
- The tools for these checks are in [monster-fidelity-tools.md](monster-fidelity-tools.md).

### The look review

Someone other than the author looks at the model before the owner or the game does: after the first `review look`,
after every round of clip changes, and before the in-game check. Start a fresh agent (no part of this conversation) with
[monster-look-reviewer.md](../templates/monster-look-reviewer.md) and give it only:

- the approved concept sheets (`concept/`) and the approved hold and motion lines from `brief.md`,
- the look sheet (`review/<n>/look.png`, the model at x1 and x4 next to the native unit),
- after a clip change and before the game check, the full-size clip grids (`review clips`) and the qa round's sheets,
- its form: `review/<n>/look.json`, which `review look` writes next to `look.png`. It holds the rubric items a still
  can answer (head and face, colour and materials, seams, speckle, floating pieces), each scored 1 (bad) to 5 (matches
  the concept), and `notes`. For clips, the reviewer writes a line on readability in `notes` (or in
  `review/<n>/review.md` when the folder has no `look.json`).

Brief: "You review a game monster against its approved concept. You did not make it. Look at every sheet at full size.
Score each item in look.json 1 to 5 and write one note per item on what differs from the concept or the native
monster (blur, scale, colour, silhouette, missing parts). For animation, report motion quality and defects by clip,
facing and frame or time, and state which frames, facings and render paths you did not inspect. Write only the
review form or notes."

The review advises: no tool reads `look.json` as a gate, and a low score retries nothing. The artist reads it,
decides what to fix, writes the decision and the reason into the provenance, and goes on. The qa round's own form
(`qa/<round>/judge.json`) stays the artist's step; its `scored_by` says who filled it, and a form the author filled
is reported as such (advice), never as a review.

### Animation

#### Direct each mode

Start every compatible mode and channel with retargeted native D2R HD curves. Watching footage alone fails.
Hand-key unmatched anatomy, creature-specific accents and fit. Use a separate HD chain source where it fits better.
For a genuinely incompatible mode, get the [independent sample decision](#motion-receipts) first.

Before building the full clip set, preview representative modes, such as locomotion and a signature action, on the
hand-fit master at game size. Tune their poses and pacing by eye against the approved motion brief, keeping gameplay
timing fixed, then build the remaining modes.

| Mode | What to look for |
| --- | --- |
| Walk, run, dash | Read the transfer of weight between supports. Keep the loaded foot planted through stance and check the loop seam and silhouette from the game camera. |
| Attack, cast, hit reaction | Make anticipation load the body, contact read in one clear pose and recovery return to the hold. Check grip and foot placement through the hit or cast. |
| Idle, death, dead | Give idle the brief's breathing and restraint. Carry the body's weight into the fall, let the parts settle, and hold the final dead pose. |
| Secondary chains | Give wings, tails and cloth a reason to move. Use their lag and settle to support the body's weight while keeping attachment and silhouette readable. |

Keep the mode's frame count, speed and event frames and the intended HD duration. Place the native contact on the
gameplay event with `from_event` and shape anticipation and recovery within the available time. Carry those choices
and the source names through the phase handoff. Render Legacy from that authored motion and check it alongside HD in game.

#### Motion receipts

For new or reauthored sets, declare each source in `monster.json` and run `author run <work> --only clips`.
Keep the runner state, generated `clips/*_src.npz` and `clips/report.json`. The report records each actual transfer,
including chain overrides, with stock donor, source clip, archive digest and mapped component fingerprints.
After fitting in `master.blend`, start at `--from export` to preserve edits. The runner reopens a changed master
to check that native curves survived each transfer. Keep original channels where possible and layer corrections.
A declared source without applied motion fails even with a positive review. Use the master for review renders
before exporting. Scratch HD and Legacy previews also require review. Unchanged completed runs can stay cached.

If no body donor fits, omit the mode's `from` and have a fresh reviewer inspect a representative game-scale motion
sample **before building the full set**. For example, write `clips/exception-S2.json` as follows. Each exception
covers one mode's body. A native wing or tail still needs its own transfer evidence and synchronized stock
playback (`synchronized-stock-1x-game-scale`). It cannot replace a native body or the reviewed exception.
The runner checks each exception before generating clips and again before export.
Use distinct author and reviewer session IDs and lowercase SHA-256 of actual file bytes throughout.

```json
{"mode":"S2","clip":"skill2","author":"artist","reviewer":"judge","decision":"allow-no-donor",
 "gap":"Radial burrow needs six digging legs absent from candidate rigs","notes":"Sample shows all six supports loading",
 "spec_sha256":"<monster.json>","sample":"burrow.gif","sample_sha256":"<burrow.gif>"}
```

Before HD or Legacy export and integration, a fresh agent watches synchronized playback beside the stock donor at
normal speed and gameplay scale. Hold stiff weight transfer, a frozen upper body, missing follow-through, poor
grounding, event drift or broken death-to-corpse continuity. Stills and event counts alone cannot pass.
The reviewer writes `clips/review.json` with one entry per mode, including `hd:<clip>` for HD-only actions.
Use `[]` for no corrections. Samples are work-relative GIF, MP4, WebM or MOV files. Refresh playback and decisions
after edits. A different reviewer session is required from the author. This adds no owner approval or game check.

```json
{"author":"artist","master_sha256":"<master.blend>","spec_sha256":"<monster.json>","report_sha256":"<clips/report.json>",
 "modes":{
  "WL":{"clip":"walk","reviewer":"judge","decision":"pass","playback":"synchronized-stock-1x-game-scale",
        "sample":"walk-pair.gif","sample_sha256":"<walk-pair.gif>","notes":"Weight clears the trailing foot",
        "corrections":["Hand-keyed unmatched forelimbs"]},
  "S2":{"clip":"skill2","reviewer":"judge","decision":"pass","playback":"1x-game-scale",
        "sample":"burrow-final.gif","sample_sha256":"<burrow-final.gif>","notes":"Settles before recovery",
        "corrections":["Six-leg dig"],"exception_sha256":"<clips/exception-S2.json>"}}}
```

#### Fit and tune the source

- Select native HD sources in the monster config. The Leoric and Lucion pilots first used template-only clips
  that read as stiff Legacy motion. Use the first-pass direction above when choosing a source or keying a mode.

  ```
  "A1": {"clip": "attack1", "frames": 16, "speed": 256, "events": {"9": 1}, "from": "attack1", "from_event": 0.5625},
  "NU": {"clip": "neutral", ..., "from": "neutral", "hd_length": 2.58},
  "DT": {"clip": "death", ..., "from": "death", "donor": "megademon1", "hd_length": 1.6},
  "native": {"posture": {"axial": 0.5}}
  ```

  `from` names the donor's clip; `donor` another monster's (default the monster's donor). The own donor's clips map by
  bone name (`reapply donor`); another skeleton's map by rig chains (`reapply chains`: role and side, bones by
  fraction of chain length, pelvis to pelvis, the root drop scaled by pelvis height), so any demon's death or gethit
  can drive the master. `from_event` is the donor's own event fraction: the clip is time-warped so its contact lands on
  the mode's event. `span: [a, b]` plays part of the clip. `hd_length` (seconds) sets the HD clip length; loops and idles
  should keep the donor's pacing (donor native length x this monster's classic duration / the donor's classic
  duration), not the classic frames' length. `native.posture` scales the donor's posture by role (`axial` 0.5 keeps
  half of a stooped donor's lean). Bones whose rig words are in `rig_ignore` keep the template motion.
  `native.bind_lock: ["<weapon bone>"]` keeps a weapon modelled at rest in the fist at its bind in every native clip
  and turns its parent (the hand) instead, so the weapon keeps the donor's world pose. `native.ground: ["death",
  "dead"]` lifts those clips frame by frame so the posed mesh stays on the floor (a bulkier master's native death sank
  about one unit), keyed on the root's direct children since the game ignores the root's translation.
- Pick each source by watching it: the donor's death may not fall (Diablo's crouches and rises), and some
  donors have no gethit. Look at each candidate's grid on the master before choosing it.
- Secondary motion runs after the clips, on the chains named in `"secondary": {"chains": [...], "follow": {...},
  "roles": {...}}`: a Verlet spring per bone (stiffness, damping, soft limit) plus slow waves, each chain on its own
  phase so wings and tails never move in sync. Defaults per role (wing, tail, cloth) are in `clip_templates.json`;
  `follow` carries a chain's root rigidly with a body bone (Lucion's side tails with the hips), which stops a chain
  rooted on a static bone from fanning the mesh. Loops warm up two cycles so the seam matches; one-shots settle.
- One-shot native clips (no `hd_length`) never play faster than 1.25x their native speed, vanilla's own ratio
  (diablo's 0.77 s attack1 on its 0.64 s mode): when the classic mode is shorter, the span narrows around the contact
  (`clips.fit_span`, `"max_rate"` per mode or in `native`), dropping the slow wind-up start and settle. Squeezing a
  0.77 s attack into Lucion's 0.4 s mode read as double speed.
- A chain role the main donor does not animate (Diablo's spirit wings are static) takes a donor that does:
  `"native": {"chains": {"wing": "megademon1"}}`. Loops play whole donor cycles; one-shots keep the rate cap. The
  secondary springs ride those keys. A secondary chain whose root hangs on a skipped (`rig_ignore`) bone follows the
  nearest body bone, so it falls with the body in death instead of floating.
- Choose another source clip for a chain role in a specific action with
  `"native": {"chains": {"wing": "megademon1"}, "chain_clips": {"wing": {"dash": "attack1"}}}`.
  Each selector must match a key in `native.chains` (for example `wing` or `wing_L`). The inner keys name
  destination actions and the values name clips in that selector's donor. An action that also has an alias source
  can inherit that source action's setting. Omitted entries use automatic selection. Named clips must exist in the donor.
  When a role and a side-specific selector both match a chain, the last matching entry in `native.chains` applies.
- Check stretch after any secondary change: smoothing the master's weights (30 passes) fixed fin fanning where hop
  limits and weight moves made it worse.
- Clips survive a re-bind: `clips_bl.py dump` writes a master's actions as a source, `clips_bl.py reapply` keys them
  onto another master with the same bone names and a different rest pose (each bone turns in the world as it did, the
  new bone lengths kept, every whole and keyed frame, bone scale carried, one quaternion hemisphere). For the donor's own clips as the source:
  `python -m assetkit.monster3d reapply donor <donor> src.npz [--clips walk,attack1]`. Then polish by hand.

  ```
  BL -b old.blend -noaudio --python clips_bl.py -- dump src.npz [--actions walk,attack1]
  BL -b new.blend -noaudio --python clips_bl.py -- reapply src.npz --save out.blend [--actions walk]
  ```
- The monster's weapon class must match the donor's HD state binding (`animationBindings`), or the model stays in its
  A-pose in game.
- Donor keys sit at fractional frames and leak through integer re-keys: remove the donor's curves before re-keying, and
  keep consecutive quaternions in one hemisphere (flip `q` to `-q` when their dot product is negative).
- Weapons stay rigid on the wrist.
- In Blender 4.4 and later an action animates nothing until its slot is assigned (`animation_data.action_slot =
  action.slots[0]`). An action no object uses is dropped on save unless it has `use_fake_user`. Check both before you
  judge a clip that "does not move".
- A master whose armature is set to rest (`pose_position = "REST"`) renders every clip as the rest pose. Set it to
  `"POSE"` before you render or measure.
- Two-handed grip: solve the main hand on the grip, then put the off hand where the main fist really is, minus the
  hands' spacing along the blade (`fidelity grip --two-hand`). Check every frame (`fidelity gripframes`): the thumb angle and the off hand's
  distance to the axis.
- The off hand turning on the grip can wring its wrist about the forearm into a ribbon. Move the wrist's roll about
  the forearm's axis into the forearm's own roll: the elbow does not move and the wrist keeps its world orientation.
  That is the clip fix; try it first. `weights --envelope` on the forearm is the weight fix for what is left (on
  Leoric, both were needed).
- Procedural cloth springs overshoot on a sudden hit or fall: on Leoric a panel flipped 170 degrees in gethit. Measure
  each cloth bone's angle from where its parent carries its rest direction, per frame. Clamp the spring angles softly
  (`M * tanh(x / M)`, M about 35 degrees) so small swings stay as they are.
- Lying poses (death, dead): a leg IK with a forward knee pole bends the knees through the floor, so the shins hide
  under the robe and the boots float. Where a solved knee would sink below the ground, straighten the leg toward the
  foot, blended by how far the knee sinks (a switch pops). Scale any "hang toward the ground" cloth rule by how
  upright the torso is, or the panel goes through the floor when he lies down.
- A bulky armoured elbow pointed at the camera reads as a cannon in the front facing. Tuck the arm's IK pole down.
- Review every gameplay frame of every facing at full size, in one grid per clip and facing (frames in a row). Check
  for two hands on the grip, missing limbs, floating pieces, stretch and the loop seam (the last frame against the
  first). Keep the grids in the run folder as provenance (Leoric: grids by [`review.py`](../examples/monster_author/leoric/review/review.py), GIFs by
  [`frames.py`](../examples/monster_author/leoric/review/frames.py)).
- Preview with AssetKit GIFs: 2 to 3 facings (for example 0, 16, 40), rendered at every gameplay frame (25 fps, real game
  speed). Share them with the owner after independent review. Record the grids and playback previews in provenance.
- `python -m assetkit.monster3d review clips --work <run> --unit <unit json> --monster <monster.json> --root <stage
  overlay> [--clips walk,A1]` writes both per clip into `<run>/review/<n>/`: `<clip>_grid.png` (a row per facing) and
  `<clip>.gif` at game speed (frame i at i x 256 / (25 x speed) seconds; a mode with `hd_length` at its classic frame count
  spread over its HD length, an HD-only clip at 12.5 a second: enough for the reviewer, half the renders). `--unit` is the logical path (`hd/character/enemy/<unit>.json`). Run it after every animation change,
  before any game run.
- A mesh's `ExtendedData.MaterialSets` are alternative looks over the same triangles (diablo's body and body_burned);
  the game draws one set, set 0 by default. A donor's sets left on a mesh split into texture-set part groups hid every
  group past the first: Lucion's head (set 1) was missing in game while the viewer drew it. `author hd` clears the sets
  on a split mesh (vanilla batdemon1's body and wings groups have none) and lists every material and texture in the
  file's root lists; `author check` fails on a part group a material set hides. The in-game check must look at the
  head and every texture set.
- Automatic weights bleed a limb onto a secondary chain hanging beside it: Lucion's side tails rode his knees.
  `author hd` keeps them apart (`isolate_secondary`): a vertex mostly on a tail or wing drops its leg and arm weights,
  a vertex mostly on a limb drops its tail and wing weights. A secondary chain whose root hangs on a skipped bone
  follows the body's axial chain (the pelvis), never a leg.
- `split_secondary` returns an island to the side around it: a patch only the other side borders, with no vertex wholly
  on its own side (13 of Lucion's knee vertices just over half on a tail flew off the shin as grey slivers).
- A body lying in death carries a chain's rest curve up into arches. A role's `"drape"` ({clip: factor or [start,
  end]}, in `clip_templates.json` or monster.json `secondary.roles`) drops each bone to the floor (the rig's feet at
  rest) and lays it along it; tails drape in death and dead by default.
- A chain donor's clip can sweep a chain where it reads wrong on this body (Venom Lord's run carries the wings far
  behind him; on Lucion's dash, from the game camera, they hung above the shoulders as if cut off). `"native":
  {"chain_pose": {clip: f}}` keeps f of the donor's mean pose, the rest turned back to the master's rest; the beat
  about it stays (scale it with `"calm"`).
- Idle and death calm the wings and tails (`clips.CALM`, `"calm"` per clip in monster.json: [donor motion, springs]):
  an idle keeps the donor's wing posture at 0.3 of its beat, death ramps the springs to still, dead holds still.
- A donor's model skeleton holds only the bones its own mesh uses (Diablo's torso has no spirit wings). `author hd`
  copies every bone the master skins to into each LOD's skeleton; before that, Lucion's wing and side-tail weights fell
  back to the root and the wings rode the body rigidly however their bones were keyed. Measure the mesh, not the bones.
- A skill the monster plays in sequence mode (the port's LucionDash, PrimeBolt) needs a state of its own: the export starts
  from the donor's state machine, which has none of them, so the unit glides through the skill. `"skills"`
  ({skill index: {"name", "clips", "state"?, "loop"?}}) takes one of the donor's sequence states per skill; the spec
  phase fills it from the project's current state machine. A skill shown by a locomotion clip wants its own clip:
  `"hd_clips"` ({clip: {"from", "donor"?, "hd_length"}}) are native-driven clips no classic mode plays (Lucion's dash:
  Venom Lord's run, looping while he charges). Review renders them as `hd:<clip>`.
- Compare secondary chains with a native monster that has them (wing-tip travel per clip, same skeleton): Lucion's
  wings first moved a few degrees while Venom Lord's beat.

#### Diagnose before rebuilding

1. Save the baseline and name the mode, facing and frame or time where the intent fails. Check the review log
   for a missing binding or a rest-pose preview before interpreting the pose.
2. Preview the native clip on its own donor and the same beat on the retargeted master at the same facing. For a
   separate chain source, focus on that chain. If the native beat already reads wrong, try a different source. If the
   source reads well, inspect the master's affected chain in pose, its attachment and the deformed mesh's weights.
   Use `review stretch` at the suspect time to locate deformation. Check what the skin does as the joint turns.
3. Make one targeted edit to the source choice, retargeted pose, keys or weights. Keep timing and unaffected tracks fixed
   for the comparison. Re-export, then re-render only the affected clips. Give the new grids to the independent
   reviewer. After two targeted attempts on the same defect, carry what remains, both attempts and the supporting
   frames into provenance and the phase handoff.

#### Worked example of a dash with floating wings

Lucion R18's dash should carry its half-spread wings with the body. In the facing 0 baseline grid, the
screen-left wing reads detached around frames 4–5. The body and wing source both use Venom Lord
(`megademon1`) `run`. In scratch copies of the cached work, hold the body source, meshes, weights,
secondary settings and dash duration (0.67 s) fixed. For the two wing-only comparisons, set
`native.chain_clips.wing.dash` to `attack1` and `neutral` in the respective `monster.json`. A normal scratch
run can regenerate each with `author run <work> --only clips` and then `--only export`. The comparison below
used the exported `skill5` slot from `stage/author.json` with only its 32 wing tracks replaced.

Open the native donor's poses and the retargeted grids at the same facing. Run the first command for
`run`, `attack1` and `neutral` at 0, 0.3 and 0.6 seconds. Give each clip and time its own `--out` directory,
such as `'<scratch>/source/run-0.3'`, so its render and metrics stay available for comparison. For each complete
scratch overlay, run the remaining commands. `review clips` accepts the source action name `dash`, while
`review stretch` takes the exported clip name `skill5`. Grid frame 5 is at `5 × 0.67 / 9` seconds.

```text
python -m assetkit.view render hd/character/enemy/megademon1.json --root '<game data>' --clip run --time 0.3 --dir64 0 --rig game --scale 1 --size 440x440 --out '<scratch>/source/run-0.3'
python -m assetkit.monster3d review clips --work '<scratch>' --monster '<scratch>/monster.json' --root '<overlay>' --root '<game data>' --unit hd/character/enemy/lucion.json --clips dash --facings 0 --scale 1 --size 440 --round 1
python -m assetkit.monster3d review stretch '<overlay>' --work '<scratch>' --folder hd/character/enemy/lucion --clip skill5 --reference-clip neutral --time 0.372222 --facings 0 --round 1
```

The sampled native poses show `run` sweeping the wings behind the body, `attack1` lifting them through a wider
range, and `neutral` holding them open. On Lucion at facing 0, `attack1` lowers the screen-right wing early.
The screen-left wing still reads detached in frames 3–5. `neutral` improves the attachment silhouette early and late, with a gap still visible in
frames 4–6. The stretch maps at frame 5 show changing deformation on the wings while all three share the
same whole-mesh maximum (16.15× against neutral). The images point to the wing root pose and nearby
skin weights for inspection. The maximum alone cannot tell whether an attachment reads well. Record the
remaining gap and both attempts in the phase handoff. This comparison covers one facing offline.

#### Read the review before anyone else does

The Lucion run (#570) sent the owner sheets its agent had not read: a dash clip rendered in the rest pose (the review
had printed so in its first line), and a tail fused into a leg stretched into a sheet across every walk frame. The owner
found both. The sheets exist so the agent finds these first, by eye. Rules:

- Read every line `review clips` prints and, full size, the frames your fix targets. Then a fresh reviewer agent ([the
  look review](#the-look-review)) reads every frame of every facing of every grid, before a GIF goes out or a game check
  starts. A full read by the author first changes nothing the reviewer will not catch (owner, #570).
- Judge the mesh you see, not bone numbers: a wing bone that turns 60 degrees proves nothing when the mesh is skinned
  elsewhere (Lucion's wings rode the root).
- No gates: the run is driven by eye. The Lucion agent, caught missing a defect, added a stretch threshold and spent
  its next steps tuning the threshold instead of looking; it was removed. A number is a lead for where to look
  (`review stretch --clip <clip>`), never a pass.
- After a fix, select the clips it touches with `--clips`. For local extracted roots, `--incremental` can reuse
  cached frames across rounds. See [scratch exports and cached clip review](assetkit.md#preview-an-authored-monster).
- End with one in-game check following the [d2r-in-game-testing](../.agents/skills/d2r-in-game-testing/SKILL.md) skill,
  and close the game afterwards.

### Never ship the source mod's legacy files

When remaking a monster from another mod, its files are reference only. The Legacy sprites are rendered new from the HD
model (the `legacy` phase), and nothing from another mod ships.

## Limits today

- One texture set per Blender material (several sets on one HD mesh are supported).
- Export can wire existing particle assets into SpawnVFX timelines. Author new particle assets separately.
- Donor clip slots only: a mode needs a clip slot the donor's state machine already has.
- A generated DCC can trip the public-content scan with byte runs that look like addresses; allow-list its path.
