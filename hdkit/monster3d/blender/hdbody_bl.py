"""Deprecated path of assetkit/monster3d/blender/hdbody_bl.py (removed the release after the hdkit -> assetkit rename)."""
import runpy
from pathlib import Path

src = Path(__file__).resolve().parents[3] / "assetkit" / "monster3d" / "blender" / Path(__file__).name
runpy.run_path(str(src), run_name="__main__")
