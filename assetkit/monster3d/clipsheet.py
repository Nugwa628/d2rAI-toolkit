"""Join clips_bl.py sheet's frames into one image: a row per mode, frames left to right, event frames boxed in red.

  python -m assetkit.monster3d clipsheet <monster.json> <frames dir> <out.png> [cell px]
"""
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw


def main(cfg, src, out, cell=150):
    modes = list(json.loads(Path(cfg).read_text(encoding="utf-8"))["modes"].items())
    src = Path(src)
    cols = max(int(m["frames"]) for _, m in modes)
    o = Image.new("RGB", (60 + cols * cell, len(modes) * cell), (20, 20, 22))
    d = ImageDraw.Draw(o)
    for r, (mode, m) in enumerate(modes):
        d.text((8, r * cell + cell // 2), mode, fill=(230, 230, 230))
        ev = {int(k) for k in m.get("events", {})}
        for i in range(int(m["frames"])):
            o.paste(Image.open(src / ("%s_%02d.png" % (mode, i))).convert("RGB").resize((cell, cell)), (60 + i * cell, r * cell))
            if i in ev:
                d.rectangle([60 + i * cell, r * cell, 60 + (i + 1) * cell - 1, (r + 1) * cell - 1], outline=(255, 40, 40), width=3)
    o.save(out)
    print("sheet", o.size)


if __name__ == "__main__":
    if len(sys.argv) < 4:
        raise SystemExit(__doc__)
    main(sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4]) if len(sys.argv) > 4 else 150)
