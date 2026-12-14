"""DCC decoder (Diablo II's cell-compressed 8-bit animation format), used by an effect build step.

decode(data) -> list of directions; each direction is (x_min, y_min, width, height, frames) with
frames = list of (x_min, y_min, width, height, bytes of palette indices, 0 = transparent), the boxes in
direction space (y grows downwards, the origin is the animation's anchor).

Layout (per direction, LSB-first bit stream): header with the frame boxes, then the equal-cell, pixel-mask,
encoding-type and raw-pixel streams, then the pixel-code-and-displacement stream. Stage 1 decodes the four colours
of every 4x4 cell, stage 2 draws each frame's cells from them (the cell grid is aligned to the direction box).
"""
import struct

SIGNATURE = 0x74
BITS = (0, 1, 2, 4, 6, 8, 10, 12, 14, 16, 20, 24, 26, 28, 30, 32)


class Bits:
    def __init__(self, data: bytes, pos: int = 0, end: int | None = None):
        self.data, self.pos = data, pos
        self.end = len(data) * 8 if end is None else end

    def take(self, n: int) -> "Bits":
        if self.pos + n > self.end:
            raise ValueError("DCC stream extends past the data")
        sub = Bits(self.data, self.pos, self.pos + n)
        self.pos += n
        return sub

    def read(self, n: int) -> int:
        if n == 0:
            return 0
        if self.pos + n > self.end:
            raise ValueError("DCC bit stream ended early")
        byte, shift = divmod(self.pos, 8)
        v = int.from_bytes(self.data[byte:byte + (shift + n + 7) // 8], "little")
        self.pos += n
        return (v >> shift) & ((1 << n) - 1)

    def read_signed(self, n: int) -> int:
        v = self.read(n)
        if n in (0, 32):
            return v - (1 << 32) if n == 32 and v >> 31 else v
        return (v ^ (1 << (n - 1))) - (1 << (n - 1))

    def remaining(self) -> int:
        return self.end - self.pos


def axis_cells(offset: int, length: int) -> list[int]:
    """Cell sizes along one axis for a span of `length` starting `offset` pixels into the direction box."""
    first = 4 - offset % 4
    if length <= first + 1:
        return [length]
    rem = length - first
    r = rem % 4
    if r == 0:
        return [first] + [4] * (rem // 4)
    if r == 1:
        return [first] + [4] * (rem // 4 - 1) + [5]
    return [first] + [4] * (rem // 4) + [r]


def decode_direction(data: bytes, frame_count: int):
    b = Bits(data)
    b.read(32)  # outsize_coded
    flags = b.read(2)
    code = [BITS[b.read(4)] for _ in range(7)]
    heads = []
    for _ in range(frame_count):
        heads.append(dict(
            var0=b.read(code[0]), w=b.read(code[1]), h=b.read(code[2]),
            x=b.read_signed(code[3]), y=b.read_signed(code[4]),
            optional=b.read(code[5]), coded=b.read(code[6]), bottom_up=b.read(1)))
    if any(h["optional"] for h in heads):
        b.pos = (b.pos + 7) // 8 * 8
        b.pos += 8 * sum(h["optional"] for h in heads)
    equal_size = b.read(20) if flags & 2 else 0
    mask_size = b.read(20)
    enc_size = raw_size = 0
    if flags & 1:
        enc_size, raw_size = b.read(20), b.read(20)
    values = [i for i in range(256) if b.read(1)]
    equal, mask, enc, raw = b.take(equal_size), b.take(mask_size), b.take(enc_size), b.take(raw_size)
    pcd = b.take(b.remaining())

    boxes = []
    for h in heads:
        if h["w"] == 0 or h["h"] == 0:
            raise ValueError("DCC frame without size")
        y = h["y"] if h["bottom_up"] else h["y"] - h["h"] + 1
        boxes.append((h["x"], y, h["w"], h["h"]))
    dx0 = min(x for x, _y, _w, _h in boxes)
    dy0 = min(y for _x, y, _w, _h in boxes)
    dw = max(x + w for x, _y, w, _h in boxes) - dx0
    dh = max(y + h for _x, y, _w, h in boxes) - dy0
    cw = -(-dw // 4)
    ch = -(-dh // 4)

    layouts = []
    for x, y, w, h in boxes:
        fx, fy = x - dx0, y - dy0
        cells, cy = [], fy
        for j, hh in enumerate(axis_cells(fy, h)):
            cx = fx
            for i, ww in enumerate(axis_cells(fx, w)):
                cells.append((cx, cy, ww, hh, (fy // 4 + j) * cw + fx // 4 + i))
                cx += ww
            cy += hh
        layouts.append(cells)

    popcount = [bin(i).count("1") for i in range(16)]
    latest = [None] * (cw * ch)
    queue = {}
    for f, cells in enumerate(layouts):
        for ci, (_x, _y, _w, _h, dcell) in enumerate(cells):
            prev = latest[dcell]
            if prev is not None:
                if equal_size and equal.read(1):
                    continue
                pm = mask.read(4)
            else:
                pm = 0xF
            n = popcount[pm]
            is_raw = n > 0 and enc_size > 0 and enc.read(1) == 1
            stack, last = [], 0
            for _ in range(n):
                if is_raw:
                    c = raw.read(8)
                else:
                    c = last
                    while True:
                        d = pcd.read(4)
                        c += d
                        if d != 15:
                            break
                    c &= 0xFF
                if c == last:
                    break
                stack.append(c)
                last = c
            old = prev or (0, 0, 0, 0)
            v = []
            for i in range(4):
                if pm & (1 << i):
                    v.append(stack.pop() if stack else 0)
                else:
                    v.append(old[i])
            latest[dcell] = tuple(v)
            queue[(f, ci)] = tuple(v)

    buf = bytearray(dw * dh)
    last_rect = [None] * (cw * ch)
    frames = []
    for f, cells in enumerate(layouts):
        bx, by, bw, bh = boxes[f]
        fx0, fy0 = bx - dx0, by - dy0
        out = bytearray(bw * bh)
        for ci, (cx, cy, w, h, dcell) in enumerate(cells):
            v = queue.get((f, ci))
            if v is not None:
                if v[0] == v[1]:
                    for y in range(cy, cy + h):
                        buf[y * dw + cx:y * dw + cx + w] = bytes([v[0]]) * w
                else:
                    nb = 1 if v[1] == v[2] else 2
                    for y in range(cy, cy + h):
                        for x in range(cx, cx + w):
                            buf[y * dw + x] = v[pcd.read(nb)]
            else:
                lr = last_rect[dcell]
                if lr is not None and lr[2] == w and lr[3] == h:
                    lx, ly = lr[0], lr[1]
                    tmp = [bytes(buf[y * dw + lx:y * dw + lx + w]) for y in range(ly, ly + h)]
                    for row, y in enumerate(range(cy, cy + h)):
                        buf[y * dw + cx:y * dw + cx + w] = tmp[row]
                else:
                    for y in range(cy, cy + h):
                        buf[y * dw + cx:y * dw + cx + w] = bytes(w)
            last_rect[dcell] = (cx, cy, w, h)
            for row in range(cy, cy + h):
                out[(row - fy0) * bw + (cx - fx0):(row - fy0) * bw + (cx - fx0) + w] = buf[row * dw + cx:row * dw + cx + w]
        pix = bytes(values[c] if c < len(values) else 0 for c in out)
        frames.append((bx, by, bw, bh, pix))
    return dx0, dy0, dw, dh, frames


def frame_count(data: bytes) -> int:
    """Frames per direction from the DCC header."""
    if len(data) < 15 or data[0] != SIGNATURE:
        raise ValueError("not a DCC file")
    return struct.unpack_from("<I", data, 3)[0]


def decode(data: bytes):
    fpd = frame_count(data)
    dirs = data[2]
    offs = list(struct.unpack_from(f"<{dirs}I", data, 15)) + [len(data)]
    return [decode_direction(data[offs[d]:offs[d + 1]], fpd) for d in range(dirs)]


# --- encoder ---------------------------------------------------------------------------------------------------------
# The inverse of decode_direction: a cell the decoder's buffer already holds (the last
# same-size cell drawn there) is marked equal; every other cell is written whole (pixel mask 0xF, raw colours). A stream
# size is a 20-bit field: a direction too big for it raises ValueError. A cell holds at most 4 codes (3 colours + transparency, or 4 colours); encode()
# reduces a busier cell to its best 4 by colour error when given the palette. The size hints match Blizzard's files:
# a frame's `coded` is its run-length size (see rle_size) and the direction's out size is their sum + 35 per frame.

class BitWriter:
    def __init__(self):
        self.bits = bytearray()

    def put(self, value: int, n: int):
        self.bits.extend((value >> i) & 1 for i in range(n))

    def __len__(self):
        return len(self.bits)


def rle_size(w: int, h: int, pix: bytes) -> int:
    """Bytes of the frame as runs: per row 1 byte per transparent run and 1 + n per opaque run of up to 127, trailing
    transparency dropped, 1 end-of-row byte (equal to the `coded` hint of Blizzard's DCC frames)."""
    n = 0
    for y in range(h):
        row = pix[y * w:(y + 1) * w]
        end = len(row.rstrip(b"\0"))
        x = 0
        while x < end:
            z, r = row[x] == 0, 0
            while x < end and (row[x] == 0) == z and r < 127:
                r, x = r + 1, x + 1
            n += 1 if z else 1 + r
        n += 1
    return n


def _width(v: int, signed=False) -> int:
    for i, b in enumerate(BITS):
        if signed and (v == 0 or (b and -(1 << (b - 1)) <= v < (1 << (b - 1)))):
            return i
        if not signed and v < (1 << b):
            return i
    raise ValueError("value %d does not fit a DCC field" % v)


def _reduce(cell: list, palette) -> list:
    """At most 4 codes in a cell (transparency 0 counts as one): keep the colours that cost the least error."""
    used = sorted(set(cell))
    if len(used) <= 4:
        return cell
    has0 = 0 in used
    cols = [c for c in used if c]
    room = 3 if has0 else 4
    if palette is None:
        keep = sorted(cols, key=lambda c: -cell.count(c))[:room]
    else:
        import numpy as np
        rgb = np.asarray(palette, float)
        px = [c for c in cell if c]
        P = rgb[px]
        keep = []
        best = np.full(len(px), np.inf)
        for _ in range(room):        # greedy: add the colour that lowers the summed error most
            cand = [(np.minimum(best, ((P - rgb[c]) ** 2).sum(1)).sum(), c) for c in cols if c not in keep]
            err, c = min(cand)
            keep.append(c)
            best = np.minimum(best, ((P - rgb[c]) ** 2).sum(1))
    if palette is None:
        return [c if c == 0 or c in keep else keep[0] for c in cell]
    import numpy as np
    rgb = np.asarray(palette, float)
    near = {c: min(keep, key=lambda k: ((rgb[c] - rgb[k]) ** 2).sum()) for c in cols}
    return [0 if c == 0 else near[c] for c in cell]


def encode_direction(frames, palette=None, stats=None) -> bytes:
    """frames: [(x, y, w, h, pixels)] as decode_direction returns them (y down, origin at the anchor; 0 = transparent)."""
    boxes = [f[:4] for f in frames]
    dx0 = min(x for x, _y, _w, _h in boxes)
    dy0 = min(y for _x, y, _w, _h in boxes)
    dw = max(x + w for x, _y, w, _h in boxes) - dx0
    dh = max(y + h for _x, y, _w, h in boxes) - dy0
    cw = -(-dw // 4)
    pix = [bytearray(f[4]) for f in frames]
    values = sorted({0} | {p for f in pix for p in f})
    code = {v: i for i, v in enumerate(values)}
    rgb = None if palette is None else [palette[v] for v in values]
    equal, mask, enc, raw, pcd = BitWriter(), BitWriter(), BitWriter(), BitWriter(), BitWriter()
    buf = bytearray(dw * dh)              # the decoder's buffer (codes), to find cells it can copy unchanged
    last = {}                             # buffer cell -> (x, y, w, h) last drawn there
    for (x, y, w, h), px in zip(boxes, pix):
        fx, fy = x - dx0, y - dy0
        cy = 0
        for j, hh in enumerate(axis_cells(fy, h)):
            cx = 0
            for i, ww in enumerate(axis_cells(fx, w)):
                dcell = (fy // 4 + j) * cw + fx // 4 + i
                cell = [code[px[(cy + r) * w + cx + c]] for r in range(hh) for c in range(ww)]
                red = _reduce(cell, rgb)
                if stats is not None and red is not cell:
                    stats["reduced"] = stats.get("reduced", 0) + 1
                cell = red
                for r in range(hh):      # write the reduced cell back, so the size hints describe what is drawn
                    for c in range(ww):
                        px[(cy + r) * w + cx + c] = values[cell[r * ww + c]]
                bx, by = fx + cx, fy + cy
                lr = last.get(dcell)
                last[dcell] = (bx, by, ww, hh)
                if lr is not None:        # the decoder copies the last same-size cell here, else clears it
                    if lr[2] == ww and lr[3] == hh:
                        same = all(buf[(lr[1] + r) * dw + lr[0] + c] == cell[r * ww + c]
                                   for r in range(hh) for c in range(ww))
                    else:
                        same = not any(cell)
                    equal.put(1 if same else 0, 1)
                    if same:
                        for r in range(hh):
                            buf[(by + r) * dw + bx:(by + r) * dw + bx + ww] = bytes(cell[r * ww:(r + 1) * ww])
                        cx += ww
                        continue
                    mask.put(0xF, 4)
                for r in range(hh):
                    buf[(by + r) * dw + bx:(by + r) * dw + bx + ww] = bytes(cell[r * ww:(r + 1) * ww])
                enc.put(1, 1)
                cols = sorted({c for c in cell if c})
                for c in cols:
                    raw.put(c, 8)
                if len(cols) < 4:        # a repeat ends the list (the first read is compared with 0)
                    raw.put(cols[-1] if cols else 0, 8)
                v = (cols[::-1] + [0, 0, 0, 0])[:4]
                if v[0] != v[1]:
                    nb = 1 if v[1] == v[2] else 2
                    for c in cell:
                        pcd.put(v.index(c), nb)
                cx += ww
            cy += hh
    coded = [rle_size(w, h, bytes(px)) for (_x, _y, w, h), px in zip(boxes, pix)]
    wi = _width(max(max(w, h) for _x, _y, w, h in boxes))
    xi = max(_width(b[0], True) for b in boxes)
    yi = max(_width(b[1] + b[3] - 1, True) for b in boxes)
    ci = _width(max(coded))
    out = BitWriter()
    out.put(sum(coded) + 35 * len(frames), 32)
    out.put(3, 2)                         # equal-cell and raw/encoding-type streams present
    for i in (0, wi, wi, xi, yi, 0, ci):
        out.put(i, 4)
    for (x, y, w, h), c in zip(boxes, coded):
        out.put(w, BITS[wi])
        out.put(h, BITS[wi])
        out.put(x & ((1 << BITS[xi]) - 1), BITS[xi])
        out.put((y + h - 1) & ((1 << BITS[yi]) - 1), BITS[yi])
        out.put(c, BITS[ci])
        out.put(0, 1)                     # bottom row first
    for name, n in (("equal-cell", len(equal)), ("pixel-mask", len(mask)), ("encoding-type", len(enc)),
                    ("raw", len(raw))):
        if n >= 1 << 20:
            raise ValueError("DCC %s stream of %d bits does not fit its 20-bit size: fewer or smaller frames" % (name, n))
        out.put(n, 20)
    for i in range(256):
        out.put(1 if i in code else 0, 1)
    for s in (equal, mask, enc, raw, pcd):
        out.bits.extend(s.bits)
    out.bits.extend(b"\0" * (-len(out.bits) % 8))
    return bytes(int("".join("1" if b else "0" for b in reversed(out.bits[i:i + 8])), 2)
                 for i in range(0, len(out.bits), 8))


def encode(directions, palette=None, stats=None) -> bytes:
    """A DCC file: directions = [[(x, y, w, h, pixels)] * frames] * dirs, every direction with the same frame count.
    palette: 256 RGB rows used to reduce busy cells by colour error (else by pixel count)."""
    fpd = len(directions[0])
    if any(len(d) != fpd for d in directions):
        raise ValueError("every direction needs the same frame count")
    blobs = [encode_direction(d, palette, stats) for d in directions]
    off, offs = 15 + 4 * len(blobs), []
    for b in blobs:
        offs.append(off)
        off += len(b)
    head = struct.pack("<BBBIII", SIGNATURE, 6, len(blobs), fpd, 0, 0)
    return head + struct.pack("<%dI" % len(blobs), *offs) + b"".join(blobs)
