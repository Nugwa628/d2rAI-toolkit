# Paged PNG grid per clip: one row per facing, every gameplay frame, cropped to the figure.
# General; becomes `review clips` (#564).
# review.py <prev dir> <clip> [cols]: full-size review grid: one row per facing, every gameplay frame, cropped to the figure
import sys, os, glob
from PIL import Image
P, clip = sys.argv[1], sys.argv[2]; cols = int(sys.argv[3]) if len(sys.argv) > 3 else 9
d = os.path.join(P, "r_" + clip); fs = sorted(f for f in os.listdir(d) if f.endswith(".png"))
fr = sorted({f[:3] for f in fs}); dirs = sorted({f.split("_")[1][:3] for f in fs if "_d" in f})
ims = {}; box = None
for f in fs:
    im = Image.open(os.path.join(d, f)).convert("RGBA"); b = im.getchannel("A").getbbox()
    if b: box = b if box is None else (min(box[0], b[0]), min(box[1], b[1]), max(box[2], b[2]), max(box[3], b[3]))
    ims[(f[:3], f.split("_")[1][:3])] = im
w, h = box[2] - box[0], box[3] - box[1]
for part in range(0, len(fr), cols):
    sub = fr[part:part + cols]; G = Image.new("RGB", (w * len(sub), h * len(dirs)), (42, 42, 46))
    for i, f in enumerate(sub):
        for j, dd in enumerate(dirs):
            im = ims.get((f, dd))
            if im: G.paste(im.crop(box), (w * i, h * j), im.crop(box))
    out = os.path.join(P, "review_%s_%d.png" % (clip, part // cols)); G.save(out); print(out, G.size)
