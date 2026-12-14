# Leoric remake: provenance
- Generator: TRELLIS.2-4B (MIT), local, 1536_cascade. Body from concept/front.png (sword masked out); head from
  closeups/head.png; sword from closeups/sword.png (gen image from concept/front.png, seed 42), all with TRELLIS.2's PBR.
- Texture: the owner chose the generator's own texture (TRELLIS.2 PBR, baked onto the game mesh) as the final look.
  The hand-painted palette (remake/paint.py, stage 6) is not used.
- Hunyuan3D-2.1 (Tencent licence, excludes EU/UK/KR) was installed for comparison only; nothing from it is in the model.
- Graft: the body's own skull, jaw, neck top and hair curtain are removed (build1_bl.py body_cut: geometry plus the
  generator's colours); the head close-up's collar and medallions are removed (head_cut). One skull, one neck.
- The hand-built sword (remake/sword/) is replaced by the TRELLIS.2 sword (remake/sword2/sword_t2.blend), rigid on R_Wrist.
- Sword guard and pommel: the generator texture is kept; only those regions (masked by position in the sword frame) are
  shifted toward the concept's bronze-gold (sword2/recolour.py: hue by the median difference + 7 deg, saturation and
  value mapped rank for rank onto concept/front.png's guard and pommel pixels, value x1.2). Blade and grip untouched.
- Graft (revised): the head is seated 0.25 lower (th_xf.npz t.z; th_xf.v1.npz is the ICP result) so its red neck cloth and
  medallions, the concept's collar, rest on the body's robe; only its white pauldron bits are removed.
- Game sword: swordlo_bl.py, voxel skin + decimate to 1,500 tris, baked from the raw TRELLIS.2 sword (normal,
  colour, roughness, metal, AO). Body/head roughness and metal baked from the generator PBR too (rmbake_bl.py); the final
  maps are remake/final/<set>_{albedo,normal,orm}.png (albedo stored as baked, no gamma).
- LOD1-4 are decimated from the new LOD0 by author_bl export (the master's LOD1-4 collections are empty).

## Game-view fixes (round after LOD regeneration)
- Albedo bake: Cycles' DIFFUSE colour pass is base colour x (1 - metallic), so the generator's metal parts were baked too dark
  (measured on a test texture: metal 0.5 gave 0.537 for 0.75). Rebaked through emission (colbake_bl.py). Albedo L median
  body 32 -> 48, head 56 -> 63, sword 60 -> 83 (generator texture: body base colour median 76/47/30, bake now 76/42/25). Not a repaint.
  Old bakes kept in bake/v_diffuse/.
- ORM (calib_orm.py) pulled into D2R's ranges (95032 skeleton1, mummy1, megademon1): metal only where the generator says metal
  and the albedo is light enough to read as metal (dark texels stay dielectric so scene light reaches them); roughness >= 0.55 on
  non-metals; occlusion 0.35 + 0.65 AO. Specular level (ORM alpha) 255 like every D2R map measured (was 64): monster.json specular 1.0.
  Channel packing checked against skeleton1: alb fmt 62, nrm fmt 61 DXT5nm (255,y,0,x), orm fmt 61 (O,R,M,spec).
- Cranium inside the crown toned to dark bone, with the red patch at its back (cranium.py, position mask, face kept).
- Black panels were cloth moved by the right arm: arm-weighted cloth far from the arm is now given to the chest before inverse
  skinning (it was after, which left it where the rest arm put it), minor weights 3+ bone hops from a vertex's main limb bone are
  dropped, and faces fusing a limb to the body (3+ hops) are cut (722 faces). build2_bl.py backups v1-v4.

## Owner review of the game views
- Albedo lift (owner approved, not a repaint): lift.py scales every texel's RGB by one factor 1.25 (sRGB values), with a soft knee
  on the brightest channel from 0.85, so hue and detail are kept and nothing clips (0 clipped texels). Bases: final/<set>_albedo.base.png.
  Median L: body 0.187 -> 0.233, head 0.246 -> 0.308, sword 0.327 -> 0.409. ORM metal gating reads the base albedo.
- Fist and grip: the right hand had been given to the chest by the arm-reach rule and stayed behind when the arm went to rest.
  Now every body vertex within 0.40 of the posed R_Wrist (extended 0.35 past its tail) follows R_Wrist alone (182 vertices),
  wrists are exempt from the reach rule (fingers stay on them), and the sword is moved 0.49 so its grip centre is the fist's
  centre in rest. Fist vertices surround the grip in all 8 sectors and overlap it by 0.06 (fingers closed on it). R_weapon_attach
  is not moved: the sword is part of the mesh, rigid on R_Wrist, so nothing uses that bone yet; rigging re-applies the animations.
- Loose islands: islands_bl.py removes islands under 200 faces from the master (22 islands, 261 faces: 18 body, 2 head, 2 sword;
  the largest a 93-face skirt shard at the right thigh, the rest 1-52-face cloth and armour flecks). 3 islands remain: body, head, sword.
