# Monster fidelity tools

Checks and fixes that bring an authored monster (see the [authoring guide](monster-authoring.md)) to the look of D2R's
own monsters after the master is assembled. They came out of a full run where each of these problems showed up in game
views and was fixed by hand. All of them are one command:

```
python -m assetkit.monster3d fidelity <tool> ...
```

`calib`, `lumcmp`, `material`, `lift`, `tint`, `headcheck` and `place` run in Python. `islands`, `weights`, `grip`, `gripframes`, `colbake`
and `pbrbake` run
`assetkit/monster3d/blender/fidelity_bl.py` in Blender (`ASSETKIT_M3D_BLENDER`, or `blender` on PATH) and print one
`FID <tool> {json}` line. Native references are read from the game through the configured CASC cache (`[game] dir` in
`assetkit.toml`). None of the tools runs on its own inside `author run`: the agent runs them, reads the numbers, and
decides.

| When | Tool | Changes files? |
|------|------|----------------|
| After assembly, before rigging the final mesh | `islands` | only with `--save` |
| When the mesh is skinned, or re-skinned from a posed copy | `weights` | writes `--save` |
| When a separately generated part is seated on the body | `place` | writes `--out` (a transform) |
| After `weights`, for a monster holding a rigid weapon | `grip` | only with `--seat --save` (exit 1 on fail) |
| After the main hand is seated, for a two-handed weapon | `grip --two-hand` | only with `--save` (never fails on a miss) |
| After the clips are keyed, for a held weapon | `gripframes` | no (exit 1 on fail) |
| When a colour map is baked from a PBR high-poly | `colbake` | writes `--out` |
| When the generator's colour, roughness and metal are kept | `pbrbake` | writes `--out` |
| When a part reads too dark, shiny or blurry in a game view | `material` | writes reports and previews to `--out` |
| After the texture phase (PNG maps) and after `author hd` (.texture) | `calib` | only with `--recal` |
| After `author hd`, on the stage | `lumcmp`, `headcheck` | no |
| Only when the owner approves a brighter albedo | `lift` | yes, keeps a base copy |

## calib: material calibration against native monsters

Measures one or more native monsters' HD maps (every `_alb` + `_orm` set the unit lists) and the candidate's maps,
and prints them side by side: albedo luminance (Rec. 709 on the stored sRGB values), occlusion, roughness and metal as
p10/p50/p90 over covered texels (albedo not black), the ORM alpha (specular level), and the native channel packing.

```
fidelity calib --ref skeleton1,mummy1 --albedo final/body_albedo.png --orm final/body_orm.png [--normal N] [--json out.json]
```

- `--ref`: native unit names (`data/hd/character/enemy/<name>.json`), comma list; the measurements are also pooled.
  Pick monsters whose materials resemble yours (bone, cloth, armour).
- `--albedo`, `--orm`, `--normal`: PNGs (the texture phase's maps) or `.texture` files (the stage after `author hd`).
  With `.texture` inputs the packing is checked against the reference: format, DXT5nm normal (R 255, G y, B 0, A x),
  ORM alpha. Maps of different sizes (a 512 ORM beside a 1024 albedo, as some native sets have) are resampled to the
  albedo's size where they are compared texel by texel. A PNG ORM has no alpha: the export writes monster.json `"specular"` there.

**Recalibration** (`--recal`) writes a new ORM from the generator's own baked AO, roughness and metal:

```
fidelity calib --ref skeleton1,mummy1 --recal --albedo final/body_albedo.base.png \
    --gen-ao bake/body_ao.png --gen-rough bake/body_rough.png --gen-metal bake/body_metal.png --out final/body_orm.png
```

- Metal only where the generator marks metal (smoothstep over `--metal-band`, default `0.45,0.75`) **and** the albedo
  is light enough to read as metal (smoothstep over `--metal-lum lo,hi`, default a third to nine tenths of the reference's
  metal-texel albedo L). A dark metal texel shows only the dim game environment, so it stays dielectric and scene light
  reaches it.
- Non-metals at roughness at least `--rough-floor` (default the reference's non-metal roughness p10); metal at
  `--metal-rough` (default 0.40).
- Occlusion lifted: `occ_floor + (1 - occ_floor) x AO`, `--occ-floor` by default putting the candidate's median on the
  reference's. Unbaked texels (AO 0, outside every chart) count as open.
- The ORM alpha is not in the PNG: the tool prints the native level to put in monster.json `"specular"` (1.0 = 255,
  as every native monster ORM; knowledge/hd-graphics.md E5).

Gate the metal on the **base** albedo (before any `lift`), so a later lift does not turn dark texels metallic.

## lumcmp: luminance against a native monster

Renders the candidate and a native reference with AssetKit (`assetkit.view render`) under identical settings: the
same `--dir64` facings, `--scale`, `--size`, the game rig and the same `--bg`. Each is rendered twice, on the
background and transparent; the transparent render's alpha gives the figure pixels.

```
fidelity lumcmp --ref skeleton1 --root <stage>/overlay [--asset data/hd/character/enemy/<unit>.json]
                [--dir64 0,16,32,48] [--scale 1] [--size 300x300] [--bg #202020] [--out dir] [--json out.json]
```

Reports, per facing and averaged: mean luminance of the figure pixels only, and of the whole crop, plus the
candidate-to-reference figure ratio. `--asset` defaults to the configured monster's unit. A figure well under the
reference (x0.8 or less) usually means a dark albedo bake (see `colbake`) or an ORM off the native ranges (`calib`)
before it means the albedo needs a `lift`.

## material diagnostic workflow

Pick one authored texture set and one native set that represents the surface you want to compare. Use the set name
shown by `calib`, without the unit prefix. Use `--nonmetal` when the chosen part is meant to read as skin, bone or cloth.
Use the maps that the candidate overlay actually loads for the most faithful comparison.

```
fidelity material --ref skeleton1 --ref-set skeleton_basebody --root before/overlay \
    --asset data/hd/character/enemy/example.json \
    --albedo before/overlay/hd/character/enemy/example/body_alb.texture \
    --orm before/overlay/hd/character/enemy/example/body_orm.texture \
    --lod export/lod0.npz --material body --bones Head,Jaw \
    --nonmetal --dir64 0 --size 400x400 --box 150,100,230,170 --ref-box 156,115,236,185 --out review/head
```

1. Use `--lod` and `--material` for the entire material's UV footprint. Add `--classification` and `--role`
   to select the triangles whose bone weights belong mostly to the chosen chain, just as `tint` does. For a feature
   within a chain, use `--bones` with exact export names for the bones that drive it. The standard axial chain
   contains spine, neck and head, so head and jaw bones can select the face on a shared atlas. The mask includes
   covered black texels so an unpainted patch remains visible in the statistics. Selected UVs must fit in one
   0–1 tile. For repeated UVs, repack the selected charts or omit the filter to inspect the whole set. Without an
   export the report uses the complete set with the `calib` nonblack-coverage heuristic. The native statistics
   describe the chosen complete texture set. Use a second run for another material or role.
2. Inspect `material_views.png` alongside `material_maps.png`. The views share the same game rig, camera scale,
   crop dimensions and facings. Start with whole figures, then focus with equal-size pixel boxes around the same
   feature. Use one facing per invocation if the feature moves out of its box. Pass the actual packed albedo and
   ORM files from each render root. The preview row is unavailable if those maps fail to bind together or any
   drawn group is missing a declared texture. The reason appears in `material.json`. The uncropped views and
   renderer metadata are in the `before/`, `after/` and `native/` folders for the matching inputs.
3. Read the albedo luminance, AO, roughness and metal percentiles in `material.json`. If the low albedo tail loses
   form in the lit view, inspect the dark texels. Check AO around the feature and the roughness and metal together
   where a nonmetal looks glossy. Black pixels inside the UV footprint are a reason to check the source,
   projection cage, ray distance and seams. ORM needs separate RGB channels in AO, roughness, metal order.
   A smooth-looking part can also come from normal detail, UV density,
   filtering, compression, the mesh or lighting. For pre-bake mesh checks use the mesh inspection workflow.
4. Compare against the original `pbrbake` folder with `--bake pbr` and optionally `--bake-set N` for
   `setN_albedo.png`, `setN_roughness.png` and `setN_metal.png`. Pass the original bake maps and retain them
   when testing a paint or calibration change. The PBR preview row has an empty AO cell because AO is packed
   by the separate apply phase. A drop in average adjacent-texel luminance contrast from a same-size original bake
   is a prompt to inspect detail. The metric depends on UV scale and material design.
5. Paint or rebake the affected area in a working copy, re-export it, and rerun with
   `--after-albedo <revised packed albedo> --after-orm <revised packed ORM> --after-root after/overlay`.
   Provide a complete revised overlay or repeat `--after-root` in lookup order. Keep the same LOD UV layout for
   this comparison. `material` reads its inputs and records the map hashes. The advice depends on the chosen
   native set and expected material and has no artistic pass/fail threshold.

For an offline run pass one or more `--ref-root <extracted data or cache directory>` entries. Explicit reference
roots replace live CASC fallback for both map reads and renders. Use `--maps-only` when only maps are available.
An offline game-rig view approximates game lighting and keeps each asset's authored size. UV statistics, screen
boxes and lit appearances measure different things. Shared UVs may cover multiple parts, the screen boxes may
include other visible surfaces, and a native set can contain materials outside the focused feature.

### Cached examples

Offline renders from the build 95032 cache used the game rig, 400 × 400 pixels, scale 1 and facings 0 and 16.
The map columns compare the first packed texture set with the named native set. Lit luminance is the figure-pixel
mean at facing 0.

| Candidate and native comparison | Median albedo luminance | Median roughness | Low AO (p10) | Metal share | Mean lit luminance |
| --- | --- | --- | --- | --- | --- |
| Leoric and `skeleton1/skeleton_basebody` | 0.233 / 0.437 | 0.698 / 0.718 | 0.420 / 0.224 | 0.85% / 0% | 0.128 / 0.125 |
| Lucion and `megademon1/Body` | 0.253 / 0.285 | 0.573 / 0.596 | 0.259 / 0.451 | 1.61% / 0% | 0.143 / 0.093 |

Leoric's lower albedo median coincided with a similar lit mean at facing 0. Lucion's brighter lit mean still included a
dark tail (p10 0.024 against 0.026). Its low AO tail and narrower roughness range give the artist localized channels to
inspect alongside the lit crop. Equal 110 × 55 upper-silhouette crops at facing 0 yielded mean lit luminance of
0.134 / 0.141 for Leoric and 0.190 / 0.080 for Lucion. Both crops can include several surfaces.
The retained overlays supplied packed texture sets and one revision per candidate.
The original bake and rig-role masks were exercised with synthetic fixtures. The comparison used a cached winged
demon for Lucion because the original donor's complete maps and models were unavailable in the offline cache.

## lift: opt-in albedo lift

A uniform multiply of every texel's RGB by one `--factor` (hue and detail kept), with the brightest channel run through
a soft knee from `--knee` (default 0.85) so no highlight clips. It is never applied automatically: run it only when the
owner has approved a brighter look.

```
fidelity lift final/body_albedo.png final/head_albedo.png --factor 1.25 [--knee 0.85]
```

Each run lifts from `<stem>.base.png` and records the lifted file's sha256 in `<stem>.lift.json`. When the file is
still that last output, the run lifts again from the base, so running it twice does not compound. When the file is
anything else (the first run, or a rebake since the last lift), it becomes the new base first. To undo, copy the base
back.

`--to-concept front.png,side.png` (instead of `--factor`) picks the factor per image: the approved concept figure's
median luminance (the pixels unlike each sheet's corner) over the albedo's. Lucion's bake sat at half the concept's
(#570) and read near-black in game.

## tint: a part painted the wrong colour

A generator can paint one part off the concept (Lucion's wing membranes came out grey; the concept has dark red). `tint`
pulls the texels of the triangles skinned mostly to a rig chain role toward a colour, shaded by their own luminance
about its median there, so folds and veins stay.

```
fidelity tint texture/albedo.png --lod export/lod0.npz --classification rig/classification.json     --role wing=561e20 [--role tail=...] [--material lucion_body] [--mix 0.75]
```

- Pick the colour from the approved concept and write it in the provenance. `--material` keeps to the triangles of the
  image's texture set (the export's material names).
- Run it after `lift`, and again after every re-lift: it keeps the lifted file as `<stem>.tintbase.png`, and `lift`
  knows tint's output, so a re-lift starts from the bake.
- The tint lands on the next `export`.

## colbake: colour bake through emission

Bakes the high-poly's base colour onto LOD0's UVs (one `albedo.png`, `set<i>_albedo.png` per further material) through
Cycles' EMIT pass. **Never bake colour with the DIFFUSE colour pass:** it is base colour x (1 - metallic), so metal
parts (armour, crowns, blades) bake up to twice too dark and fully metallic texels black. The standard texture phase
bakes only normals and AO from the high-poly (the albedo is projected from the concept), so it has no colour bake;
the test suite fails if any Blender script under `assetkit/monster3d/blender/` bakes `DIFFUSE`.

```
fidelity colbake master.blend --out final/ [--high NAME] [--object NAME] [--size 2048] [--cage 0.06] [--ray 0.12]
```

`--high` is the high-poly object (default the mesh in collection HIGH); its materials' Base Color (linked image or
value) is wired into emission for the bake. `--cage` and `--ray` as in the texture phase's normal bake.

## pbrbake: the generator's PBR onto the game mesh

`colbake` plus roughness and metal: bakes the high-poly's Base Color, Roughness and Metallic inputs (linked images or
values) onto LOD0's UVs through EMIT, one image per kind and texture set, written as `albedo.png`, `roughness.png`,
`metal.png` (`set<i>_<kind>.png` for material i > 0): the files `texture_bl.py apply` reads into each set's ORM.
Roughness and metal are stored linear (Non-Color); a colour linked into those inputs is converted as the Principled
input converts it (luminance).

```
fidelity pbrbake master.blend --out pbr/ [--kinds albedo,roughness,metal] [--high NAME] [--object NAME] [--size 2048]
                 [--cage 0.06] [--ray 0.12]
blender -b master.blend -noaudio --python assetkit/monster3d/blender/texture_bl.py -- apply pbr/ [--high NAME]
```

Apply the baked maps with `texture_bl.py apply` (it bakes the normal map and AO and packs the ORM); do not run the
concept projection (the runner's texture phase) over them: it writes its own `albedo.png`, `roughness.png` and
`metal.png`.

Look at every map before the texture phase uses it, then calibrate against the native monster (`calib --recal`): a
generator's metal mask is often noisy on cloth and bone.

## place: seating a separately generated part

A part generated from its own close-up (a head with its crown, a weapon) lands in its own frame. `place` fits it to the
body's version of that part by rigid ICP with a uniform scale, matching both ways and dropping the worst 10% of pairs
each round, and writes the transform (`body = s R part + t`) to an npz with `s`, `R`, `t`.

```
fidelity place --part head.npz --body body.npz --out head_xf.npz [--box=x0,y0,z0,x1,y1,z1] [--no-scale] [--iters 60]
               [--init xf.npz] [--json r.json]
```

Meshes are an npz with `v` (or `verts`, `vertices`, `co`), or any file trimesh reads (glb, obj). `--box` keeps only the
body's vertices in that region (the body's own head, say); write it with `=` when it starts with a minus sign.
`--init` seeds the solve with an earlier transform. The rotation remains free. ICP fits nearby surfaces without
knowing the intended pose or neck landmarks. In the cached Lucion front close-up, the default solve reproduced
23° of X-axis tilt, with median residual 0.00486 and p90 0.01378 in body units. Those residuals measure surface fit.
Check the brow, jaw and collar in front, side, three-quarter and back views. Use a tighter matching body crop if
unrelated geometry dominates. Adjust rotation and height by hand around the attachment, and check the join again.

## islands: loose-island cleanup

After assembly (parts grafted, remeshed, decimated), small loose islands are flecks of cloth or armour that float in
game. The tool lists the mesh's islands (faces joined through shared edges) and removes those under `--min-faces`,
always keeping the `--keep` largest parts whatever their size.

```
fidelity islands master.blend --min-faces 200 [--keep 3] [--object NAME] [--report islands.json] [--save out.blend]
```

Without `--save` it is a dry run. The report lists each kept and removed island: faces, material, centre, diagonal and
its main bones, so a real part (a thin strap, a finger) under the threshold is spotted before it is cut; raise `--keep`
or lower `--min-faces` for it. Set `--keep` to the number of real parts (body, head, weapon).

## weights: weighting guards

Seven guards, each opt-in, run in a fixed order on the mesh's vertex weights:

```
fidelity weights master.blend --save out.blend [--object NAME] [--report weights.json]
    [--wrist R_Wrist,L_Wrist --wrist-radius R [--wrist-extend E]]
    [--arm-reach R --cloth-bone chest [--arm-bones R_UpperArm,R_ForeArm]]
    [--to-rest]
    [--max-hops 2] [--cut-bridges] [--limb-words arm,hand,...]
    [--envelope R_UpperArm,R_ForeArm --envelope-radius R [--envelope-blend 0.15]]
    [--smooth N [--smooth-alpha 0.5] [--rigid R_Wrist,L_Wrist,head,L_Foot,R_Foot]]
```

1. **Wrist** (`--wrist`, `--wrist-radius`, `--wrist-extend`): every vertex within the radius of a wrist bone (its tail
   extended by `--wrist-extend`, to reach the fingers) follows that wrist alone, so the fist stays closed on what it
   holds.
2. **Arm cloth** (`--arm-reach`, `--cloth-bone`): a vertex an arm bone drives from farther than the arm can reach
   (cloth behind an arm that took the arm's weights from the nearest surface) follows `--cloth-bone` instead. Arm bones
   are `--arm-bones`, by default every bone named `*upperarm*` or `*forearm*`; wrists and the wrist guard's vertices are
   exempt.
3. **Return to rest** (`--to-rest`): when the mesh data was authored in the rig's current pose (a concept pose), the
   mesh is brought back to rest by inverse skinning (top 4 weights) and the rig reset. This always runs **after** the
   wrist and arm-cloth guards, so they measure in the pose the mesh was made in and a vertex moved to the chest is
   carried to rest by the chest, not left where the posed arm put it.
4. **Far weights** (`--max-hops K`, default 2): weights on bones more than K steps (through the hierarchy) from the
   vertex's main bone are dropped and the rest normalised; a vertex weighted to a hand and a thigh otherwise stretches
   into a sliver between them.
5. **Bridges** (`--cut-bridges`): faces whose corners follow bones more than K steps apart are cut: a remesh fused cloth
   to a limb it only touched. Only limb bones count (names containing a `--limb-words` word, default arm, hand, wrist,
   thigh, calf, leg, foot, knee, elbow, shin, toe, finger); spine, neck and head bones move together in the clips and are
   never cut apart.

6. **Limb envelopes** (`--envelope`, `--envelope-radius`, `--envelope-blend`): armour or bare bone within the radius of
   a listed bone moves rigidly with it, blended half to the bone's parent over its first `--envelope-blend` (a fraction
   of the bone) and half to a listed child over its last. A vertex goes to the nearest listed bone. Use it where a limb
   tore its plates between the limb and the trunk, or a hand turning on a grip wrung the forearm into a ribbon. The
   wrist guard's vertices are exempt.
7. **Smoothing** (`--smooth N`, `--smooth-alpha`, `--rigid`): N Laplacian passes over the weights. Neighbours on
   different bones stretch the faces between them when the bones part (a robe between the legs, a collar between neck
   and chest). The wrist guard's and envelopes' vertices, and vertices mainly (over 0.5) on a `--rigid` bone, keep their
   weights. Measure the result per clip (`s5_stretch`): 20 to 30 passes took an authored boss's worst walk stretch from
   82x to 11x. The passes spread weight back onto far bones (an arm onto the robe flank beside it), so with
   `--max-hops` the far-weight trim of step 4 runs again on the smoothed vertices (`trimmed_after_smooth`).

Last, always: every vertex keeps its top 4 influences, normalised (what the export ships).

Radii are in Blender units of your master: measure them on the mesh (a hand's size, an arm's reach). The report gives
each guard's count; a large bridge count means the cut runs through a real part, so check the faces before you keep it.

## grip: weapon in the closed hand

For a rigid weapon modelled into the mesh (its own material, all on the hand bone): checks at bind pose that the grip
sits inside the closed hand, and with `--seat` puts it there.

```
fidelity grip master.blend --hand R_Wrist --weapon-material sword [--min-sectors 7] [--max-gap G] [--reach R] [--grip-half H]
              [--seat [--save out.blend]] [--report grip.json]
```

The weapon's long axis comes from its vertices; the grip centre is the axis point nearest the hand's vertices (those
whose main bone is `--hand`, weapon excluded). Around a grip slab (`--grip-half`, default the hand's median distance
along the axis) it counts the 45-degree sectors around the axis that the hand closes on: a sector counts when its
nearest hand vertex is within `--reach` of the grip surface (default 1.5 x the grip radius), and how far the nearest
hand vertex is from the grip surface (negative: the fingers overlap it). Pass: at least `--min-sectors` (default 7)
sectors and a gap at most `--max-gap` (default half the grip radius). Exit code 1 on a fail, with the reason.

A fail before `weights --wrist` usually means the fist follows the forearm. After it, the grip usually lies beside the
finger curl: a gauntlet's cuff or knuckles surround the hand's centroid, not the hole the fingers close around (on
Leoric the hand's centroid was 0.4 from the curl, and a reach of 4 grip radii passed it). `--seat` searches the lines
along the weapon axis through the hand for the one the hand wraps in the most sectors, with the smallest worst sector
radius, never cutting into the fingers by more than a quarter of the grip radius. It moves the weapon across its
axis (not along it) onto that line, reports `seat_offset` and measures again; `--save` writes the result only when that check passes, with the rig's
pose setting left as it was (`--save` needs `--seat`). Check the
seat with close-ups from the game facings: the line is the finger curl, not always where you would put the hand.

### grip --two-hand: the off hand on the grip

After the main hand is seated, puts the off hand on the grip in every integer frame of the chosen clips and keys it.

```
fidelity grip master.blend --two-hand --hand R_Wrist --off-hand L_Wrist --weapon-material sword --spacing 0.34
              --toward x,y,z --actions walk,attack1 [--weapon-bone B] [--pole dx,dy,dz] [--pole-angle 0] [--tol 0.02]
              [--save out.blend]
```

`--weapon-bone` names the bone that carries the weapon when the clips key it apart from the hand (a staff bone under
the wrist); the axis then follows that bone. Without it the axis follows `--hand`, and a weapon bone the clips turn in
the fist puts the axis off by that turn (one donor's staff: about 90 degrees).

The weapon axis comes from the weapon's vertices at bind pose, oriented toward `--toward` (a bind-pose point: the
pommel when the off hand goes below the main hand, the tip when above). In each frame (every integer frame and every
frame the clip has a key on) the off wrist's head goes on the posed weapon axis, `--spacing` along it from the main
grip point (the main wrist's head projected onto the axis), solved by a 2-bone IK on the
off hand's forearm and upper arm with a pole at the off shoulder plus `--pole` (world units; default `0,1,0`, behind).
The upper arm and forearm rotations are keyed (one quaternion hemisphere); the off wrist keeps its clip rotation. The
report gives each clip's worst miss and the off wrist's worst distance from the axis, with an `advice` line when a
miss passes `--tol` (out of reach or a bad pole); the call still succeeds. The rest pose is not changed: the bind is
the mesh's, so a two-handed rest is modelled into the mesh. The artist sets the
spacing, the pole and the clips; check the result with `gripframes --off-hand` and the frame grids. On Leoric the off
wrist's roll about the forearm still had to move into the forearm's roll (see the animation section of
monster-authoring.md).

## gripframes: thumb and off hand in every frame

For a held weapon, after the clips are keyed: every frame of every action (`--actions`, default all; `--step` frames
apart), measured on the skinned mesh.

```
fidelity gripframes master.blend --hand R_Wrist --weapon-material sword --thumb x,y,z [--tip x,y,z] [--max-angle 30]
                    [--off-hand L_Wrist --off-centre x,y,z [--off-tol 0.1]] [--actions a,b] [--step 1] [--report r.json]
```

- **Thumb:** `--thumb` is the thumb's direction at bind pose (world space). Each frame it is carried by the hand bone and
  compared with the weapon's axis toward the tip (the weapon's posed vertices fitted rigidly to its bind pose; the tip
  end is the weapon vertex farthest along the axis, or the end toward `--tip`). Fail when any frame exceeds
  `--max-angle` (an owner's rule such as "the thumb points toward the blade tip, at most 30 degrees off").
- **Off hand:** for a two-handed grip, `--off-centre` is the centre of the off hand's closed fist at bind pose (the
  centre of its finger curl). Each frame it is carried by `--off-hand` and its distance to the weapon axis is measured.
  Fail above `--off-tol`. An arm IK that cannot reach shows here as the frame where the hand leaves the grip.

The report has the worst frame overall and the worst value per action. Actions need their slot (Blender 4.4+): the
tool assigns each action's first slot itself. The default list is every action that keys pose bones. Each action is
measured alone (the rig's NLA strips are muted for the check, not in the file). A modifier before the Armature that
changes the vertex count (subdivision, mirror) fails the check: apply or disable it first.

## headcheck: top-down head check

Renders the candidate from the game camera and flags pale (light, unsaturated: bare bone) or skin-tone pixels inside
the crown or helmet region: what the player sees of a head from above.

```
fidelity headcheck --root <stage>/overlay [--asset A] [--dir64 0,16,32,48] [--top 0.18 | --box x0,y0,x1,y1]
                   [--max-frac 0.02] [--out dir] [--json out.json]
```

The region is the top `--top` share of the figure's height, or an explicit pixel box. It writes one overlay per facing
(`head_flag_dNN.png`, region tinted blue, flagged pixels magenta) and flags when the worst facing's flagged share
exceeds `--max-frac`. It is a report only: the fix (toning a skull inside a crown, painting a helmet's lining) is the
agent's hand work on the albedo, by position on the head's texels, after which the check runs again.
