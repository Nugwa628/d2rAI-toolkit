"""D2R's hair: the StandardHair material, its lighting table and the strand shading (`ps_hair_p`).

A StandardHair material's `ReflectanceTexture` names a baked 64^3 A16B16G16R16F volume under
`data/hd/global/textures/hair/`: one scattering event by the azimuth between light and eye about the strand (x), the eye's
(y) and the light's (z) longitudinal angles; rgb the lobes the fibre colours, a the white one. The game copies it into mip
0 of a six-mip volume and fills mips 1-5 with `cs_generate_hair_mips_c`: each one the mip above scattered once more
through mip 0, eased back toward mip 0 by exp(-SelfShadowing / 2). `ps_hair_p` reads deeper mips for strands nearer the
root (`lod`, from the HRT map), has no ambient and no cubemap, and runs the strands along the flow map.

Ported from WhiteoutFlakes (Copyright (c) 2026, Fernando Sahmkow, BSD-3-Clause, see THIRD_PARTY.md)
@e45af1a: `src/io/d2r/d2r_hair_table.cpp` (the table and its mips) and `src/renderer/shaders/d2r_standard.slang`
(`ShadeD2rHair`, `D2rHairLight`), vectorised with numpy. `shade` is the CPU reference of what `view/shaders.wgsl`
`fs_hair` draws.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass

import numpy as np

SIZE = 64
MIPS = 6
DDS_HEADER = 128
FOURCC_A16B16G16R16F = 113


@dataclass(frozen=True)
class HairParams:
    """A StandardHair material's numbers (the defaults are WhiteoutFlakes', used when the material leaves one out)."""
    root_influence: float = 0.125
    height_influence: float = 0.125
    thickness: float = 2.0
    diffuse: float = 1.0
    specular: float = 1.0
    self_shadowing: float = 1.0
    reflectance: str = ""          # ReflectanceTexture: the table's game path

    def as_dict(self) -> dict:
        return dict(self.__dict__)


def params_from(get, keys) -> HairParams:
    """HairParams of a material's ExtendedData (`get(name)`, `keys` the names it has)."""
    kw = {}
    for attr, name in (("root_influence", "RootInfluence"), ("height_influence", "HeightInfluence"),
                       ("thickness", "Thickness"), ("diffuse", "Diffuse"), ("specular", "Specular"),
                       ("self_shadowing", "SelfShadowing")):
        if name in keys and get(name) is not None:
            kw[attr] = float(get(name))
    if "ReflectanceTexture" in keys and get("ReflectanceTexture"):
        kw["reflectance"] = str(get("ReflectanceTexture"))
    return HairParams(**kw)


def mip_size(m: int) -> int:
    return SIZE >> m


def read_volume(dds: bytes) -> np.ndarray:
    """(64, 64, 64, 4) float32 [z, y, x, rgba] of a 64^3 A16B16G16R16F DDS volume; ValueError for any other file."""
    n = SIZE
    if len(dds) < DDS_HEADER + n ** 3 * 8 or dds[:4] != b"DDS ":
        raise ValueError("not a 64^3 DDS volume")
    height, width = struct.unpack_from("<II", dds, 12)
    depth = struct.unpack_from("<I", dds, 24)[0]
    fourcc = struct.unpack_from("<I", dds, 84)[0]
    if (height, width, depth, fourcc) != (n, n, n, FOURCC_A16B16G16R16F):
        raise ValueError("not a 64^3 A16B16G16R16F volume")
    a = np.frombuffer(dds, np.float16, n ** 3 * 4, DDS_HEADER).astype(np.float32)
    return a.reshape(n, n, n, 4)


def write_volume(vol: np.ndarray) -> bytes:
    """A DDS file of a (64, 64, 64, 4) volume, as read_volume reads it (tests and fixtures)."""
    hdr = bytearray(DDS_HEADER)
    hdr[:4] = b"DDS "
    struct.pack_into("<I", hdr, 4, 124)
    struct.pack_into("<IIII", hdr, 12, SIZE, SIZE, 0, SIZE)          # height, width, pitch, depth
    struct.pack_into("<I", hdr, 76, 32)                              # pixel format size
    struct.pack_into("<I", hdr, 80, 4)                               # DDPF_FOURCC
    struct.pack_into("<I", hdr, 84, FOURCC_A16B16G16R16F)
    return bytes(hdr) + np.ascontiguousarray(vol, np.float32).astype(np.float16).tobytes()


def _axis(coord, n: int):
    """Two wrapped texel indices and the weight of the second, per coordinate (texel centres at (i + 0.5) / n)."""
    t = np.asarray(coord, np.float64) * n - 0.5
    lower = np.floor(t)
    frac = t - lower
    i0 = np.mod(lower.astype(np.int64), n)
    return i0, (i0 + 1) % n, frac


def sample(vol: np.ndarray, u, v, w) -> np.ndarray:
    """Trilinear sample of a [z, y, x, 4] volume at (u, v, w) = (x, y, z), every axis wrapping (the game's s5)."""
    n = vol.shape[0]
    u, v, w = np.broadcast_arrays(np.asarray(u, float), np.asarray(v, float), np.asarray(w, float))
    i0, i1, fu = _axis(u, n)
    j0, j1, fv = _axis(v, n)
    k0, k1, fw = _axis(w, n)
    out = np.zeros(u.shape + (4,), np.float64)
    for k, wz in ((k0, 1 - fw), (k1, fw)):
        for j, wy in ((j0, 1 - fv), (j1, fv)):
            for i, wx in ((i0, 1 - fu), (i1, fu)):
                out += (wz * wy * wx)[..., None] * vol[k, j, i]
    return out


def build_mip(base: np.ndarray, src: np.ndarray, keep: float) -> np.ndarray:
    """`cs_generate_hair_mips_c`, the mip below `src`: at each texel p the average over every (a, c) of the source mip of
    src(a / n, p.y, c / n) . base(p.x - a / n + 1, 1 - c / n, p.z), rgb as (src.rgb + src.a) x base.rgb and alpha as
    src.a x base.a, then lerp(average, base(p), keep)."""
    ns = src.shape[0]
    no = ns // 2
    inv = 1.0 / ns
    grid = np.arange(ns) * inv
    centre = (np.arange(no) + 0.5) / no
    # the source's side depends on the output's y alone: [oy, c, a]
    A, C = np.meshgrid(grid, grid, indexing="xy")                    # (c, a)
    s = sample(src, A[None], centre[:, None, None], C[None])         # (oy, c, a, 4)
    s_rgb = s[..., :3] + s[..., 3:4]
    s_a = s[..., 3]
    out = np.zeros((no, no, no, 4), np.float32)
    for oz in range(no):
        # mip 0's side for this z: [c, ox, a]
        bu = centre[None, :, None] - grid[None, None, :] + 1.0
        bv = np.broadcast_to(1.0 - grid[:, None, None], (ns, no, ns))
        b = sample(base, np.broadcast_to(bu, (ns, no, ns)), bv, np.full((ns, no, ns), centre[oz]))
        rgb = np.einsum("ycah,cxah->yxh", s_rgb, b[..., :3])
        alpha = np.einsum("yca,cxa->yx", s_a, b[..., 3])
        avg = np.concatenate([rgb, alpha[..., None]], axis=-1) * inv * inv          # (oy, ox, 4)
        X, Y = np.meshgrid(centre, centre, indexing="xy")
        here = sample(base, X, Y, np.full_like(X, centre[oz]))
        out[oz] = avg + keep * (here - avg)
    return out


def build_table(dds: bytes, self_shadowing: float = 1.0) -> list:
    """The six mips ([z, y, x, 4] float32, 64^3 down to 2^3) the game builds from a hair volume for a material's
    SelfShadowing."""
    top = read_volume(dds)
    keep = float(np.exp(-0.5 * self_shadowing))
    mips = [top]
    for _m in range(1, MIPS):
        mips.append(build_mip(top, mips[-1], keep))
    return mips


def layers(mips: list) -> list:
    """The table as 64 layers of a 2D array texture: [mip] -> (64, n, n, 4) float32, layer z of mip m the volume's mip m
    slice z (zero past that mip's depth). The renderer has no volume textures; fs_hair blends two layers itself."""
    out = []
    for m, vol in enumerate(mips):
        n = mip_size(m)
        a = np.zeros((SIZE, n, n, 4), np.float32)
        a[:n] = vol
        out.append(a)
    return out


# ---- shading (CPU reference of view/shaders.wgsl fs_hair) ------------------------------------------------------------------

def game_acos(x):
    """The game's arccosine: the cubic fit times sqrt(1 - |x|), mirrored below 0."""
    x = np.asarray(x, np.float64)
    a = np.abs(x)
    r = (((-0.0187293 * a + 0.0742610) * a - 0.2121144) * a + 1.5707288) * np.sqrt(np.maximum(1.0 - a, 0.0))
    return np.where(x < 0.0, np.pi - r, r)


def _unit2(v):
    return v / np.sqrt(np.maximum((v * v).sum(-1, keepdims=True), 1e-12))


def _norm(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-12)


def table_sample(mips: list, uvw, lod) -> np.ndarray:
    """The table at uvw and a fractional mip `lod` (clamped to 0..5), linear between two mips."""
    uvw = np.asarray(uvw, float)
    lv = np.clip(np.asarray(lod, float), 0.0, MIPS - 1.0)
    m0 = np.floor(lv).astype(int)
    m1 = np.minimum(m0 + 1, MIPS - 1)
    f = (lv - m0)[..., None]
    out = np.zeros(uvw.shape[:-1] + (4,))
    for m in range(MIPS):
        for mm, wt in ((m0, 1 - f), (m1, f)):
            sel = mm == m
            if np.any(sel):
                s = sample(mips[m], uvw[..., 0], uvw[..., 1], uvw[..., 2])
                out += np.where(sel[..., None], wt * s, 0.0)
    return out


@dataclass
class Frame:
    """The strand frame of hair pixels (all (..., 3) arrays, world axes, Y up as the game's)."""
    fx: np.ndarray
    fy: np.ndarray
    fz: np.ndarray
    eye_xz: np.ndarray
    theta_v: np.ndarray
    lod: np.ndarray
    to_eye: np.ndarray


def frame(normal, tangent, tangent_w, flow, hrt, to_eye, p: HairParams) -> Frame:
    """The strand frame `ps_hair_p` builds: the flow map's strand direction (flow, from rgb x 2 - 1) carried onto the
    surface by its tangent frame; the eye ray's azimuth part and longitudinal angle about it; the mip from HRT (x height,
    y root)."""
    flow = _norm(np.asarray(flow, float))
    e0 = _norm(np.stack([flow[..., 1], -flow[..., 0], np.zeros_like(flow[..., 0])], -1))
    e2 = _norm(np.cross(e0, flow))
    n = _norm(np.asarray(normal, float))
    t = _norm(np.asarray(tangent, float))
    b = np.asarray(tangent_w, float)[..., None] * np.cross(t, n)
    fx = e0 * t[..., :1] + flow * t[..., 1:2] + e2 * t[..., 2:3]
    fy = e0 * b[..., :1] + flow * b[..., 1:2] + e2 * b[..., 2:3]
    fz = e0 * n[..., :1] + flow * n[..., 1:2] + e2 * n[..., 2:3]
    to_eye = _norm(np.asarray(to_eye, float))
    ray = -to_eye
    vs = _norm(np.stack([(ray * fx).sum(-1), (ray * fy).sum(-1), (ray * fz).sum(-1)], -1))
    hrt = np.asarray(hrt, float)
    lod = (1.0 - hrt[..., 1] * p.root_influence) * (1.0 + p.height_influence * (hrt[..., 0] - 1.0)) * p.thickness
    return Frame(fx, fy, fz, _unit2(vs[..., [0, 2]]), np.pi * 0.5 - game_acos(vs[..., 1]), lod, to_eye)


def lobes(mips: list, fr: Frame, light_dir, p: HairParams) -> np.ndarray:
    """A light's table entry (..., 4), Diffuse on rgb and Specular on a; light_dir points to the light."""
    lg = np.broadcast_to(np.asarray(light_dir, float), fr.fx.shape)
    ls = _norm(np.stack([(lg * fr.fx).sum(-1), (lg * fr.fy).sum(-1), (lg * fr.fz).sum(-1)], -1))
    phi = game_acos((fr.eye_xz * _unit2(ls[..., [0, 2]])).sum(-1))
    theta_l = np.pi * 0.5 - game_acos(ls[..., 1])
    uvw = np.stack([phi / np.pi, fr.theta_v / np.pi + 0.5, theta_l / np.pi + 0.5], -1)
    return table_sample(mips, uvw, fr.lod) * np.array([p.diffuse, p.diffuse, p.diffuse, p.specular])


def light(mips: list, fr: Frame, light_dir, radiance, albedo, p: HairParams, wrap=1.0) -> np.ndarray:
    """What a light adds: the table's colour lobes on the albedo (x wrap), its white lobe facing the eye."""
    s = lobes(mips, fr, light_dir, p)
    l = np.broadcast_to(np.asarray(light_dir, float), fr.to_eye.shape)
    facing = np.clip((l * fr.to_eye).sum(-1, keepdims=True), 0.0, 1.0)
    return np.asarray(radiance, float) * (s[..., :3] * np.asarray(wrap, float)[..., None] * np.asarray(albedo, float)
                                          + s[..., 3:4] * facing)


def wrap(fr: Frame, light_dir) -> np.ndarray:
    """The half-wrapped N.L of point lights and the sky (directional lights take 1)."""
    return np.clip((fr.fz * np.asarray(light_dir, float)).sum(-1), 0.0, 1.0) * 0.85 + 0.15


def shade(mips: list, fr: Frame, albedo, hrt_alpha, p: HairParams, directional=(), points=(), sky=None) -> np.ndarray:
    """Hair colour of pixels: each directional light (dir to it, rgb radiance) wrapped 1, each point (dir, radiance after
    falloff) and the sky from above (rgb, or None) half-wrapped, plus the albedo unlit where HRT alpha falls short of 1."""
    out = np.zeros(fr.fx.shape)
    for d, rad in directional:
        out += light(mips, fr, d, rad, albedo, p)
    for d, rad in points:
        out += light(mips, fr, d, rad, albedo, p, wrap(fr, d))
    if sky is not None:
        up = np.array([0.0, 1.0, 0.0])
        out += light(mips, fr, up, sky, albedo, p, wrap(fr, up))
    return out + (1.0 - np.asarray(hrt_alpha, float))[..., None] * np.asarray(albedo, float)
