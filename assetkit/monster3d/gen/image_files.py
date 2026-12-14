"""`files` image adapter: no model; the owner supplies the images (the pilot's route).

The prompt is the name of a picture: an existing file path, or `<name>` / `<name>.png` / .webp / .jpg in the
`files_dir` setting. The picture is converted to PNG and fitted into size x size (aspect kept, padded with the corner
colour). seed, init_image and refs are ignored.
"""
from __future__ import annotations

from pathlib import Path


def _find(prompt: str, cfg: dict) -> Path:
    p = Path(prompt)
    if p.is_file():
        return p
    base = cfg.get("files_dir")
    if base:
        for cand in [Path(base) / prompt] + [Path(base) / (prompt + e) for e in (".png", ".webp", ".jpg", ".jpeg")]:
            if cand.is_file():
                return cand
    raise FileNotFoundError("files adapter: no image %r (set files_dir in [monster3d.gen] or pass a path)" % prompt)


def generate(prompt, seed, size, out_png, init_image, cfg, refs=()) -> Path:
    from PIL import Image
    im = Image.open(_find(prompt, cfg)).convert("RGB")
    im.thumbnail((size, size))
    canvas = Image.new("RGB", (size, size), im.getpixel((0, 0)))
    canvas.paste(im, ((size - im.width) // 2, (size - im.height) // 2))
    canvas.save(out_png)
    return Path(out_png)
