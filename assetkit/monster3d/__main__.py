"""python -m assetkit.monster3d <script> [args]: run one stage script, e.g. `python -m assetkit.monster3d s5_build --monster m.json ...`.

  python -m assetkit.monster3d              lists the scripts
  python -m assetkit.monster3d gen mesh|image|crop ...   mesh/image providers (assetkit/monster3d/gen/cli.py)
"""
import runpy
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def scripts():
    return sorted(p.stem for p in HERE.glob("*.py") if p.stem not in ("__init__", "__main__"))


def main() -> int:
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        print(__doc__)
        print("scripts:", " ".join(scripts()))
        return 0
    name = sys.argv[1].removesuffix(".py")
    if name == "gen":
        from assetkit.monster3d.gen.cli import main as gen_main
        return gen_main(sys.argv[2:])
    if name not in scripts():
        print("no script %s; scripts: %s" % (name, " ".join(scripts())), file=sys.stderr)
        return 2
    sys.argv = ["assetkit.monster3d." + name] + sys.argv[2:]
    runpy.run_module("assetkit.monster3d." + name, run_name="__main__", alter_sys=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
