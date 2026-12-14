"""COF writer: the reader gets back what was written."""
import unittest

try:
    import numpy, PIL  # noqa: E401,F401  (assetkit's own dependencies: pip install -r assetkit/requirements.txt)
except ImportError as _e:
    raise unittest.SkipTest("assetkit needs numpy and Pillow (assetkit/requirements.txt): %s" % _e)

from assetkit.formats import cof
from assetkit.view import classic


class CofWriteTest(unittest.TestCase):
    def test_round_trip(self):
        b = cof.write_cof(14, 8, 200, (-60, 50, -110, 12), [("tr", "hth")], {7: "attack"})
        self.assertEqual(len(b), 28 + 9 + 14 + 14 * 8)
        c = classic.read_cof(b)
        self.assertEqual((c.frames, c.dirs, c.speed), (14, 8, 200))
        self.assertEqual(c.events[7], 1)
        self.assertEqual(sum(c.events), 1)
        self.assertEqual(c.layers[0].comp, "tr")
        self.assertEqual(c.order[3][5], ["tr"])
        self.assertEqual(cof.parse_cof(b)["layers"], [("tr", "hth")])


if __name__ == "__main__":
    unittest.main()
