"""python -m assetkit.monster3d gen mesh|image|crop ... (providers from [monster3d.gen] in assetkit.toml)

  gen mesh  IMAGE_RGBA OUT.glb [--seed N] [--quality low|medium|high|6..10] [--adapter NAME]
  gen image PROMPT OUT.png [--seed N] [--size N] [--init IMAGE] [--ref IMAGE ...] [--adapter NAME]
  gen crop  SRC OUT.png X0 Y0 X1 Y1 [--thr T] [--blue-glow]
  gen doctor                      which image and mesh providers are usable here (interpreter, repository, weights)
"""
from __future__ import annotations

import argparse
import sys


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="assetkit.monster3d gen", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("mesh")
    m.add_argument("image")
    m.add_argument("out")
    m.add_argument("--seed", type=int, default=42)
    m.add_argument("--quality", default="high")
    m.add_argument("--adapter")
    i = sub.add_parser("image")
    i.add_argument("prompt")
    i.add_argument("out")
    i.add_argument("--seed", type=int, default=42)
    i.add_argument("--size", type=int, default=1024)
    i.add_argument("--init")
    i.add_argument("--ref", action="append", default=[])
    i.add_argument("--adapter")
    c = sub.add_parser("crop")
    c.add_argument("src")
    c.add_argument("out")
    c.add_argument("box", type=int, nargs=4)
    c.add_argument("--thr", type=float, default=28.0)
    c.add_argument("--blue-glow", action="store_true")
    sub.add_parser("doctor")
    a = ap.parse_args(argv)
    if a.cmd == "doctor":
        from assetkit.monster3d.gen import doctor
        return doctor.main()
    from assetkit.monster3d import gen
    try:
        if a.cmd == "mesh":
            print(gen.generate_mesh(a.image, a.seed, a.quality, a.out, a.adapter))
        elif a.cmd == "image":
            print(gen.generate_image(a.prompt, a.seed, a.size, a.out, a.init, a.ref, a.adapter))
        else:
            from assetkit.monster3d.gen.crop import crop_rgba
            print(crop_rgba(a.src, a.box, a.out, a.thr, a.blue_glow))
    except (ValueError, FileNotFoundError, RuntimeError) as e:
        print("gen: %s" % e, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
