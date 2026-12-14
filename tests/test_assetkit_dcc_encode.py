"""DCC encoder: synthetic frames round-trip through the decoder."""
import random
import unittest

try:
    import numpy, PIL  # noqa: E401,F401  (assetkit's own dependencies: pip install -r assetkit/requirements.txt)
except ImportError as _e:
    raise unittest.SkipTest("assetkit needs numpy and Pillow (assetkit/requirements.txt): %s" % _e)

from assetkit.formats import dcc


def frame(rnd, x, y, w, h, colours):
    pix = bytes(rnd.choice(colours) for _ in range(w * h))
    return (x, y, w, h, pix)


class EncodeTest(unittest.TestCase):
    def test_round_trip_exact_when_cells_fit(self):
        rnd = random.Random(1)
        dirs = []
        for d in range(8):
            frames = []
            for f in range(5):
                w, h = rnd.randint(1, 40), rnd.randint(1, 50)
                # two colours + transparency always fit a cell of 4 codes
                frames.append(frame(rnd, rnd.randint(-30, 5), rnd.randint(-60, 5), w, h, [0, 7 + d, 200]))
            dirs.append(frames)
        out = dcc.decode(dcc.encode(dirs))
        self.assertEqual(len(out), 8)
        for d in range(8):
            self.assertEqual([f for f in out[d][4]], dirs[d])
        self.assertEqual(dcc.frame_count(dcc.encode(dirs)), 5)

    def test_unchanged_cells_are_marked_equal(self):
        rnd = random.Random(2)
        still = frame(rnd, -20, -40, 40, 40, [0, 9, 30])
        moved = (-20, -40, 40, 40, bytes(still[4][:800]) + bytes(800))   # bottom half cleared
        frames = [still, still, moved, still]
        out = dcc.decode(dcc.encode([frames]))
        self.assertEqual(out[0][4], frames)
        self.assertLess(len(dcc.encode([frames])), len(dcc.encode([[still]])) * 3)

    def test_stream_over_20_bits_raises(self):
        rnd = random.Random(3)
        frames = [frame(rnd, -80, -160, 160, 160, [9, 30, 60, 90]) for _ in range(24)]
        with self.assertRaises(ValueError):
            dcc.encode([frames])

    def test_busy_cells_are_reduced_to_four_codes(self):
        rnd = random.Random(2)
        pal = [(i, (i * 7) % 256, (i * 13) % 256) for i in range(256)]
        dirs = [[frame(rnd, -10, -20, 23, 31, [0] + list(range(1, 60))) for _ in range(3)] for _ in range(2)]
        stats = {}
        out = dcc.decode(dcc.encode(dirs, pal, stats))
        self.assertGreater(stats["reduced"], 0)
        for d in range(2):
            for (x, y, w, h, pix), src in zip(out[d][4], dirs[d]):
                self.assertEqual((x, y, w, h), src[:4])
                self.assertEqual([p == 0 for p in pix], [p == 0 for p in src[4]])   # transparency is never lost
                for cy in range(0, h, 4):
                    for cx in range(0, w, 4):
                        cell = {pix[r * w + c] for r in range(cy, min(cy + 4, h)) for c in range(cx, min(cx + 4, w))}
                        self.assertLessEqual(len(cell), 4)

    def test_size_hints(self):
        self.assertEqual(dcc.rle_size(4, 1, bytes([0, 5, 5, 0])), 1 + 3 + 1)
        self.assertEqual(dcc.rle_size(3, 2, bytes(6)), 2)


if __name__ == "__main__":
    unittest.main()
