# AssetKit renders of every gameplay frame per clip at facings 0, 16, 40, then a GIF and a sheet.
# Leoric only (clip lengths, its HD json); general form becomes `review clips` (#564).
# frames.py <prev dir> clip:frames ... : one render per gameplay frame (3 facings), then a GIF at 25 fps and a sheet
import sys, subprocess, os
import os
from PIL import Image
P = sys.argv[1]; DIRS = (0, 16, 40)
for spec in sys.argv[2:]:
    clip, n = spec.split(":"); n = int(n)
    dur = {"walk": 18, "attack1": 16, "attack2": 20, "neutral": 12, "cast": 16, "gethit": 10, "death": 20 * 256 / 208, "dead": 1}
    out = "%s/r_%s" % (P, clip); os.makedirs(out, exist_ok=True)
    procs = []
    for i in range(n):
        t = i / 25.0
        cmd = [sys.executable, "-m", "assetkit.view", "render", "hd/character/enemy/mod_leoric.json", "--root", P + "/stage/overlay",
               "--clip", clip, "--time", "%.4f" % t, "--dir64", ",".join(map(str, DIRS)), "--scale", "2", "--size", "360x360",
               "--rig", "game", "--out", out, "--name", "f%02d" % i]
        procs.append(subprocess.Popen(cmd, cwd=os.environ["TK"], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE))
        if len(procs) >= 4:
            p = procs.pop(0); e = p.communicate()[1]
            if p.returncode: print(e.decode()[-800:]); sys.exit(1)
    for p in procs:
        e = p.communicate()[1]
        if p.returncode: print(e.decode()[-800:]); sys.exit(1)
    fr = []
    for i in range(n):
        ims = []
        for d in DIRS:
            c = [f for f in os.listdir(out) if f.startswith("f%02d" % i) and ("d%02d" % d) in f and f.endswith(".png")]
            ims.append(Image.open(os.path.join(out, sorted(c)[0])).convert("RGBA"))
        row = Image.new("RGBA", (360 * 3, 360), (40, 40, 44, 255))
        for k, im in enumerate(ims): row.alpha_composite(im, (360 * k, 0))
        fr.append(row.convert("RGB"))
    fr[0].save("%s/%s.gif" % (P, clip), save_all=True, append_images=fr[1:], duration=40, loop=0)
    rows = (n + 1) // 2
    sh = Image.new("RGB", (1080, 180 * rows), (40, 40, 44))
    for i, f in enumerate(fr): sh.paste(f.resize((540, 180)), (540 * (i % 2), 180 * (i // 2)))
    sh.save("%s/%s_sheet.png" % (P, clip)); print("OK", clip, n)
