"""Tests for modkit/validate.py guide corrections (run: python -m unittest discover tests)."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from modkit import validate  # noqa: E402

COMP_DESC = "Comma \",\" separated inputs. For a list of possible component inputs, see the $!compcode!$ file."
# A minimal data guide: just the fields these tests check, typed the way D2R's guide types them.
GUIDE = {
    "monstats2": [{"name": "Id", "type": {"type": "text"}},
                  {"name": "COMPv", "altNames": ["HDv", "TRv", "RHv", "LHv", "SHv"],
                   "type": {"type": "parse", "description": COMP_DESC}}],
    "books": [{"name": "Name", "type": {"type": "string"}}],
    "monstats": [{"name": "Id", "type": {"type": "text"}}, {"name": "NameStr", "type": {"type": "string"}}],
    "skills": [{"name": "skill", "type": {"type": "text"}},
               {"name": "ItemTarget", "type": {"type": "int"},
                "d2rExcel": {"validation": {"type": "table", "tableModelColumn": 0, "tableStartRow": 1}},
                "table": [["Code", "Name"], ["0 (or empty)", "Attacker"], ["1", "Caster"], ["4", "Fallback"]]}],
}
TABLES = {
    "compcode": "code\nhlm\nlit\n",
    "weapons": "name\tcode\talternategfx\nAxe\taxe\taxe\nCrossbow\tlxb\tlxb\n",
    "armor": "name\tcode\talternategfx\nFull Helm\tfhl\tfhl\nTower Shield\ttow\ttow\n",
    "misc": "name\tcode\talternategfx\nOrb\tob1\tob1\n",
    "monstats2": "Id\tHDv\tTRv\tRHv\tLHv\tSHv\n"
                 "invader\thlm,fhl\tlit\tlxb,axe\tob1\ttow\n"   # all valid: compcode or alternategfx
                 "bad\tzzz\tfhl\tqqq\t\tyyy\n",                 # zzz/qqq/yyy unknown; fhl only an item token, not torso
    "books": "Name\tScrollSpellCode\nTome of Town Portal\ttsc\nCustom Book\tx\n",
    "monstats": "Id\tNameStr\nzombie\tZombie\nnobody\tNoSuchKey\n",
    "skills": "skill\tItemTarget\nNova\t5\nOther\t6\nPlain\t1\n",
}


class ValidateGuideCorrections(unittest.TestCase):
    def run_validate(self, plugin_values=None) -> validate.Report:
        tmp = Path(self._tmp.name)
        guide, excel, strings = tmp / "guide", tmp / "data/global/excel", tmp / "strings"
        for d in (guide, excel, strings):
            d.mkdir(parents=True, exist_ok=True)
        for table, fields in GUIDE.items():
            (guide / f"{table}.js").write_text("var x = " + json.dumps({"fields": fields}) + ";", "utf-8")
        for table, text in TABLES.items():
            (excel / f"{table}.txt").write_text(text, "latin-1")
        (strings / "names.json").write_text(json.dumps([{"id": 1, "Key": "Zombie"}]), "utf-8")
        return validate.validate(tmp / "data", guide, strings, plugin_values=plugin_values)

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    @staticmethod
    def errors(report: validate.Report, table: str) -> list[tuple[str, str, str]]:
        return [(f.row.split(" ")[0], f.column, f.message) for f in report.errors if f.table == table]

    def test_item_alternategfx_in_item_art_components(self) -> None:
        errs = self.errors(self.run_validate(), "monstats2")
        self.assertFalse([e for e in errs if e[0] == "invader"], errs)
        self.assertEqual(sorted(errs), [("bad", "HDv", "unknown compcode: zzz"), ("bad", "RHv", "unknown compcode: qqq"),
                                        ("bad", "SHv", "unknown compcode: yyy"), ("bad", "TRv", "unknown compcode: fhl")])

    def test_books_name_is_a_row_key(self) -> None:
        r = self.run_validate()
        self.assertEqual(self.errors(r, "books"), [])
        # other string columns still need a string key
        self.assertEqual(self.errors(r, "monstats"),
                         [("nobody", "NameStr", "string key not in the string tables: NoSuchKey")])

    def test_undeclared_value_outside_list_is_an_error(self) -> None:
        errs = self.errors(self.run_validate(), "skills")
        self.assertEqual(sorted(errs), [("Nova", "ItemTarget", "value not in D2R's allowed list: 5"),
                                        ("Other", "ItemTarget", "value not in D2R's allowed list: 6")])

    def test_declared_plugin_value_needs_a_plugin(self) -> None:
        r = self.run_validate({"skills.ItemTarget": ["5"], "monstats.NameStr": ["5"]})
        # only the declared value moves; 6 stays an error, and the declaration reaches no other column
        self.assertEqual(self.errors(r, "skills"), [("Other", "ItemTarget", "value not in D2R's allowed list: 6")])
        self.assertEqual([(f.row.split(" ")[0], f.column, f.message) for f in r.plugin if f.table == "skills"],
                         [("Nova", "ItemTarget", "value outside D2R's list that the project's plugin provides: 5")])
        self.assertEqual(len(self.errors(r, "monstats")), 1)  # a declaration never covers a non-list check

    def test_malformed_declaration_is_rejected(self) -> None:
        for bad in ({"skills.ItemTarget": "5"}, {"skills.ItemTarget": None}, {"ItemTarget": ["5"]}):
            with self.assertRaises(ValueError):
                self.run_validate(bad)


if __name__ == "__main__":
    unittest.main()
