# Contact sheet of the stages with a loss note per stage.
# Leoric only (its loss notes); general form becomes `review stages` (#564).
import os
import glob, textwrap
from PIL import Image, ImageDraw, ImageFont
D = os.environ["LEORIC_WORK"] + "/remake/gate/stages/"
V = ["front", "side", "tq", "back", "head", "chest", "hilt"]; T = 230; L = 420
LOSS = {1: "Raw TRELLIS.2: body 10.6M tris, head close-up and sword close-up runs, placed, uncut (overlapping heads).",
        2: "Assembled: body skull/jaw/neck/hair curtain cut, head seated on its red collar, sword (gold recolour) in the fist.",
        3: "Game mesh 40,000 tris (body 28,000, head 10,500, sword 1,500). Lost: crown filigree, rib gaps, teeth, hair strands.",
        4: "Baked normals + AO from the raw mesh, grey. Back: crown filigree, cracks, ribs, skull relief, hilt ornament.",
        5: "Final: TRELLIS.2's own texture baked onto the game mesh (sword guard/pommel gold-shifted). Lost: some texture sharpness.",
        7: "AssetKit x4, game rig, neutral t0. Lost: much darker, crown and blade read near black, the pale cranium shows from above.",
        8: "AssetKit x1 (real pixels, shown 4x). ~105 px tall: red rags, crown silhouette, sword read; face and gold do not."}
F = ImageFont.load_default(16) if hasattr(ImageFont, "load_default") else None
ST = [1, 2, 3, 4, 5, 7, 8]
w = Image.new("RGB", (L + T * len(V), 30 + T * len(ST)), (30, 30, 34)); d = ImageDraw.Draw(w)
for i, v in enumerate(V): d.text((L + T * i + 8, 6), v, fill=(220, 220, 220), font=F)
for row, n in enumerate(ST):
    f = sorted(glob.glob(D + "stage%d_*_front.png" % n)); stem = f[0].replace("\\", "/").rsplit("_", 1)[0]
    y = 30 + T * row
    d.text((10, y + 8), stem.rsplit("/", 1)[1], fill=(255, 210, 120), font=F)
    for k, line in enumerate(textwrap.wrap(LOSS[n], 44)): d.text((10, y + 34 + 20 * k), line, fill=(210, 210, 210), font=F)
    for i, v in enumerate(V):
        w.paste(Image.open("%s_%s.png" % (stem, v)).convert("RGB").resize((T, T)), (L + T * i, y))
w.save(D + "../stages_sheet.png"); print(w.size)
