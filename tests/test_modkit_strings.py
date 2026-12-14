import json
import tempfile
import unittest
from pathlib import Path

from modkit.project import Build

GAME = "data/local/lng/strings/item-modifiers.json"
OWN = "data/local/lng/strings/mymod.json"


def entry(n, key, text):
    return {"id": n, "Key": key, "enUS": text}


class FakeBase:
    """A game with one string file and one string."""

    def exists(self, rel):
        return rel == GAME

    def list(self, prefix):
        return [GAME] if GAME.startswith(prefix) else []

    def text(self, rel):
        if rel != GAME:
            raise FileNotFoundError(rel)
        return json.dumps([entry(1, "Vanilla", "game text")])


def write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), "utf-8-sig")


class StringOpTests(unittest.TestCase):
    def test_string_op_keeps_the_projects_merged_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp)
            (proj / "mod.json").write_text(json.dumps({"name": "T", "savepath": "T/"}), "utf-8")
            write(proj / "generated" / GAME, [entry(1, "Vanilla", "game text"), entry(28106, "MergedKey", "merged")])
            write(proj / "files" / OWN, [entry(28107, "OwnKey", "own")])
            ops = [{"op": "string", "key": "Vanilla", "text": "edited"},
                   {"op": "string", "key": "OwnKey", "text": "own edited"},
                   {"op": "string", "key": "NewKey", "text": "new", "file": "mymod.json"}]
            (proj / "patches").mkdir()
            (proj / "patches/010.json").write_text(json.dumps({"ops": ops}), "utf-8")

            Build(proj, FakeBase()).run()

            def built(rel):
                return {e["Key"]: (e["id"], e["enUS"])
                        for e in json.loads((proj / "out" / rel).read_text("utf-8-sig"))}

            self.assertEqual(built(GAME), {"Vanilla": (1, "edited"), "MergedKey": (28106, "merged")})
            # a key in the mod's own file is edited there, and a new ID skips the ones the mod already uses
            self.assertEqual(built(OWN), {"OwnKey": (28107, "own edited"), "NewKey": (28108, "new")})


if __name__ == "__main__":
    unittest.main()
