# Reference run: King Leoric (TRELLIS.2 remake)

One complete authored monster, to copy from and change. It is an example, not a pipeline to run unchanged: the scripts
read the run folder from `LEORIC_WORK`, the generator install from `M3D_TOOLS`, the toolkit from `TK` and Blender from
`BLENDER`, and many hold Leoric's own numbers (crop boxes, cut regions, envelope radii, motion).

Every script starts with two comment lines: what it does, then whether it is general or Leoric only, and which toolkit
command does that job now or will (issue numbers are children of the Monster author V2 epic). Before writing a script
for a new monster, look here and in [monster-fidelity-tools.md](../../../docs/monster-fidelity-tools.md) first.

The run took about 4.5 hours on this route: remake 2h15, rig pass and ship 2h10. No meshes, textures, images or game
files are here; the shipped master and its outputs live in the mod that ships the monster.

## Spec files (`spec/`)

| File | What |
|---|---|
| `brief.md` | the brief as written (project paths replaced by placeholders) |
| `image3d.json`, `refine.json`, `texture.json` | the specs of the first, scrapped model (TripoSG); kept as format examples |
| `monster.json` | modes, frames, speeds and events the export used |
| `provenance.md` | the remake's full record: generator, graft, bakes, calibration, fixes and why |

## Handoffs between steps

Some steps were joined by hand in the run; do these between them:

- After step 3's `icp.py` (it writes the transform `tb_xf.npz`): apply it to the body's vertices (`s R v + t`) and save
  them as `remake/tb_aligned_v.npy`, which `icp_head.py` and `posefit.py` read.
- After step 6: copy the colour bakes into `remake/final/` under the names step 7 reads: `bake/body_col.png` as
  `final/body_albedo.base.png`, `bake/head_col.png` as `final/head_albedo.gen.png`, and `sword2/bake/sword_col.png` as
  `final/sword_albedo.base.png`. Roughness, metal and AO stay in `bake/` and `sword2/bake/`.
- Step 7 runs `cranium.py` first (it writes `final/head_albedo.base.png`), then `calib_orm.py`, then `lift.py` only if
  the owner asked for a lift.
- xatlas runs from both `build1_bl.py` and `swordlo_bl.py`: change the interpreter path in both.
- The stage sheet (`sheet2.py`) runs last, after step 12's export: it reads `remake/gate/stages/stage<N>_<name>_<view>.png`
  for the views front, side, tq, back, head, chest and hilt. Stages 7 and 8 were `assetkit.view render` images renamed
  by hand to those views (close-ups cropped from the x4 render). A new run uses `review look` and `review stages`.

## Steps, in run order

Setup: copy `remake/xatlas_run.py` into `$LEORIC_WORK/remake/` (build1 runs it there with the Python of
`$M3D_TOOLS/venv-hunyuan21`, any Python with xatlas and numpy will do: change the path in `build1_bl.py`). Run the
sword (step 5) before the stage gate. Section names are those of [monster-authoring.md](../../../docs/monster-authoring.md).

| Step | Doc section | Scripts |
|---|---|---|
| 1 Crops for the generator | [Parts](../../../docs/monster-authoring.md#parts) | `remake/prep.py` |
| 2 Generate body, head, sword | [Generator choice](../../../docs/monster-authoring.md#generator-choice) | `remake/trellis_run.py`, `remake/glb2npz_bl.py` |
| 3 Seat the parts | [Graft](../../../docs/monster-authoring.md#graft) | `remake/icp.py`, `remake/icp_head.py`, `remake/posefit.py` |
| 4 Cut, reduce, unwrap, bake | [Reduction and bake](../../../docs/monster-authoring.md#reduction-and-bake) | `remake/stage1.sh`: `build1_bl.py`, `xatlas_run.py`, `aobake_bl.py`, `posbake_bl.py` |
| 5 Sword | [Parts](../../../docs/monster-authoring.md#parts), [Texture](../../../docs/monster-authoring.md#texture) | `remake/sword2_bl.py`, `swordmask_bl.py`, `sword2/recolour.py`, `sword2/swordapply_bl.py`, `swordlo_bl.py` |
| 6 Generator PBR onto the game mesh | [Reduction and bake](../../../docs/monster-authoring.md#reduction-and-bake) | `remake/colbake_bl.py`, `remake/rmbake_bl.py` |
| 7 Calibrate and fix the look | [Native reference](../../../docs/monster-authoring.md#native-reference) | `remake/calib_orm.py`, `remake/cranium.py`, `remake/lift.py` |
| 8 Skin into the rig, clean islands | [Rig and weights](../../../docs/monster-authoring.md#rig-and-weights) | `remake/chain2.sh`: `build2_bl.py`, `islands_bl.py` |
| 9 Stage gate | [The stage gate](../../../docs/monster-authoring.md#the-stage-gate) | `review/stage_bl.py` (stages 1 to 5); stages 7 and 8 and `review/sheet2.py` after step 12 (see the handoffs) |
| 10 Weights, sword seat, clips, two-hand grip, strip | [Rig and weights](../../../docs/monster-authoring.md#rig-and-weights), [Animation](../../../docs/monster-authoring.md#animation) | `rig2/rig.sh` runs all of it: `meas_bl.py`, `fix_bl.py`, `polish2_bl.py` (with `motion.py`, `common_arm.py`, `hands.json`), `../strip_bl.py` (probes: `seat_bl.py`, `sword_bl.py`) |
| 11 Review every frame | [Animation](../../../docs/monster-authoring.md#animation) | `review/prev.sh`, `review/frames.py`, `review/review.py`, `review/view_bl.py`, `review/stretchloc_bl.py` |
| 12 Export (the strip ran in step 10) | [Never ship the source mod's legacy files](../../../docs/monster-authoring.md#never-ship-the-source-mods-legacy-files) | `final.sh`, `strip_bl.py` |

Checks run between steps with the toolkit's own commands: `fidelity grip`, `gripframes`, `headcheck`, `lumcmp`,
`author check`.

## What a later monster reuses

- **Tools already in the toolkit:** `fidelity colbake`, `calib`, `lift`, `islands`, `weights`, `grip`, `gripframes`,
  `headcheck`, `lumcmp`.
- **Becoming tools:** ICP seating (`place`), the PBR bake (`fidelity pbrbake`) and the second hand on the grip
  (`fidelity grip --two-hand`) in #563; the review renders (`review look`, `clips`, `stages`, `stretch`) in #564;
  re-applying clips after a re-bind (`clips reapply`) in #565.
- **Stays per monster:** crop and cut regions, envelope radii, the motion itself, recolour masks.
