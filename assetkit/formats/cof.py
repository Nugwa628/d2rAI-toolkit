"""COF (a classic unit's composite file): the layer list and the frame and direction counts.

COMPS is the engine's composite order (the COF's layer code indexes it). parse_cof() reads the header, the 9-byte layers
(composite, shadow, selectable, overlay, transparency, weapon class) and checks the size of the keyframe and priority
tables.
"""

COMPS = ["hd", "tr", "lg", "ra", "la", "rh", "lh", "sh", "s1", "s2", "s3", "s4", "s5", "s6", "s7", "s8"]
MODES = ["DT", "NU", "WL", "GH", "A1", "A2", "BL", "SC", "S1", "S2", "S3", "S4", "DD"]


def parse_cof(b: bytes) -> dict:
    """COF: u8 layers, u8 frames per direction, u8 directions, 25 header bytes, 9-byte layers (composite, shadow, selectable,
    overlay, transparency, weapon class[4]), then the keyframe flags (frames) and the layer priorities (frames x dirs x layers)."""
    if len(b) < 28:
        raise ValueError("short COF")
    n, frames, dirs = b[0], b[1], b[2]
    want = 28 + 9 * n + frames + frames * dirs * n
    if want != len(b):
        raise ValueError(f"COF size {len(b)} != {want} for {n} layers, {frames} frames, {dirs} directions")
    layers = []
    for i in range(n):
        o = 28 + 9 * i
        comp = b[o]
        if comp >= len(COMPS):
            raise ValueError(f"COF layer {i}: composite {comp}")
        layers.append((COMPS[comp], b[o + 5:o + 9].split(b"\0")[0].decode("latin-1").lower()))
    return {"frames": frames, "dirs": dirs, "layers": layers}


EVENTS = {"attack": 1, "missile": 2, "sound": 3, "skill": 4}


def write_cof(frames: int, dirs: int, speed: int, box, layers, events=None, order=None) -> bytes:
    """A COF. box (x_min, x_max, y_min, y_max) in pixels from the anchor (y down): the hover and click box. layers:
    [(composite, weapon class, {"shadow": 1, "selectable": 1, "overlay": 0, "effect": 5})]; events: {frame: kind or
    code}; order: [dir][frame] -> composites front to back (default: the layer order everywhere)."""
    import struct
    if not 0 < speed < 1 << 16:
        raise ValueError("COF speed %d outside 1..65535" % speed)
    head = struct.pack("<BBBBBBBBiiiiI", len(layers), frames, dirs, 0x14, 0, 0, 0, 0, *box, speed)
    body = bytearray()
    for comp, wclass, *opt in layers:
        o = {"shadow": 1, "selectable": 1, "overlay": 0, "effect": 5, **(opt[0] if opt else {})}
        body += bytes([COMPS.index(comp), o["shadow"], o["selectable"], o["overlay"], o["effect"]])
        body += wclass.encode("latin-1")[:3].ljust(4, b"\0")
    ev = bytearray(frames)
    for f, kind in (events or {}).items():
        if not 0 <= int(f) < frames:
            raise ValueError("COF event at frame %s, outside 0..%d" % (f, frames - 1))
        ev[int(f)] = EVENTS.get(kind, kind) if isinstance(kind, str) else int(kind)
    body += ev
    names = [comp for comp, *_ in layers]
    for d in range(dirs):
        for f in range(frames):
            seq = order[d][f] if order else names
            body += bytes(COMPS.index(c) for c in seq)
    out = head + bytes(body)
    parse_cof(out)
    return out
