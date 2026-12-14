# ORM pulled into D2R's native ranges (metal gating, roughness floor, occlusion lift).
# General; `fidelity calib` is the tool.
"""ORM pulled into the ranges of D2R's own monsters (95032: skeleton1, mummy1, vampire1, megademon1): metal near 0 on cloth,
bone and leather and only clearly metallic parts kept metallic; roughness of non-metals >= 0.55 (D2R medians 0.6-0.8);
occlusion lifted to D2R's range (medians 0.6-0.97, ours 0.5-0.65). Inputs are the generator's baked maps."""
import numpy as np
from PIL import Image
L = lambda p: np.asarray(Image.open(p).convert("L")).astype(np.float32) / 255
def sm(x, a, b): t = np.clip((x - a) / (b - a), 0, 1); return t * t * (3 - 2 * t)
for s, b, (m0, m1) in (("body", "bake/body", (0.45, 0.75)), ("head", "bake/head", (0.45, 0.75)), ("sword", "sword2/bake/sword", (0.30, 0.55))):
    ao, ro, me = L(b + "_ao.png"), L(b + "_rough.png"), L(b + "_metal.png")
    ao = np.where(ao <= 0, 1, ao)
    alb = np.asarray(Image.open("final/%s_albedo.base.png" % s).convert("RGB")).astype(np.float32) / 255
    lum = alb @ np.array([0.2126, 0.7152, 0.0722], np.float32)
    # a metal shows its albedo only as a reflection of the dim game environment: D2R's metal parts have albedo L ~0.45
    # (skeleton1 armorhvy median 119/255); our darker texels stay dielectric so the scene light reaches them
    met = sm(me, m0, m1) * sm(lum, 0.15, 0.40)
    rough = np.maximum(ro, 0.55 * (1 - met) + 0.40 * met)
    occ = 0.35 + 0.65 * ao
    Image.fromarray((np.dstack([occ, rough, met]) * 255 + .5).astype(np.uint8)).save("final/%s_orm.png" % s)
    cov = L(b + "_col.png") > 0.004
    print(s, "metal med/p90 %.2f/%.2f -> %.2f/%.2f" % (np.median(me[cov]), np.percentile(me[cov], 90), np.median(met[cov]), np.percentile(met[cov], 90)),
          "rough med %.2f -> %.2f" % (np.median(ro[cov]), np.median(rough[cov])), "ao med %.2f -> %.2f" % (np.median(ao[cov]), np.median(occ[cov])))
