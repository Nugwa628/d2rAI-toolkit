"""Schema 4 for the Resurrected launcher: content-addressed packs from release/package_release.py ([packs]), their
validation against the launcher's shared fixtures (tests/fixtures/launcher-packs/, copied from the commit in its
SOURCE), reuse across releases, and the publish order of github_release.py --assets with a fake gh and a fake
download opener. No network. Run: python -m unittest discover tests"""
import contextlib
import hashlib
import http.client
import io
import json
import os
import re
import shutil
import subprocess
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from test_release_catalog import (FEED_REPO, FEED_TAG, FEED_URL, FILTER, TOML, CatalogBase, FakeGh,  # also puts
                                  SharedGh, shared_feed_now)  # release/ on sys.path
from test_release_support import dir_link, make_mod, needs_7z, snapshot

import github_release as gr  # noqa: E402
import package_release as pr  # noqa: E402
import release_config  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "launcher-packs"
# Rules whose toolkit message predates schema 4 (schema 3's own checks); every other rule id is in its message.
OLD_MESSAGES = {"duplicate-path": "duplicate path (ignoring case)", "unsafe-path": ". or .. component",
                "archive-totals": "archive.total_size"}
DATA = {"global/excel/armor.txt": b"armor\n", "global/tiles/act1/town.ds1": b"L1" * 300,
        "global/tiles/act2/town.ds1": b"L2" * 200, "hd/env/act1/town.texture": b"T1" * 900,
        "hd/env/act2/town.texture": b"T2" * 700, "hd/env/shared/rock.texture": b"R" * 1000, "empty.json": b""}
GROUPS = [{"name": "layouts", "paths": ["MyMod.mpq/data/global/tiles/"]},
          {"name": "art-act1", "paths": ["MyMod.mpq/data/hd/env/act1/*"]},
          {"name": "art-act2", "paths": ["MyMod.mpq/data/hd/env/act2/"]},
          {"name": "art-shared", "paths": ["MyMod.mpq/data/hd/env/shared/"]}]


def load(name):
    return json.loads((FIXTURES / name).read_bytes())



def canonical_modes(folder: Path) -> None:
    """Give every entry the mode package_release.fix_mtimes gives it (0755 folders, 0644 files)."""
    for p in [folder, *folder.rglob("*")]:
        os.chmod(p, pr.archive_mode(p))

class LauncherFixtureTests(unittest.TestCase):
    def test_source_names_the_launcher_commit(self):
        repo, commit = (FIXTURES / "SOURCE").read_text("utf-8").split()
        self.assertEqual(repo, "https://github.com/synpoox/resurrected-launcher")
        self.assertRegex(commit, r"^[0-9a-f]{40}$")

    def test_identity_vectors(self):
        vectors = load("identity-vectors.json")
        self.assertEqual(vectors["header"].encode(), pr.PACK_HEADER)
        for v in vectors["vectors"]:
            with self.subTest(v["name"]):
                self.assertEqual(pr.content_id(v["files"]), v["content_id"])

    def test_valid_manifests_pass(self):
        for name in ("sequence-r1", "sequence-r2", "sequence-r3", "packs-and-archive"):
            with self.subTest(name):
                self.assertEqual(pr.catalog_problems(load(f"valid/{name}.json")), [])

    def test_feed_pins_the_r3_manifest(self):
        raw = (FIXTURES / "valid" / "sequence-r3.json").read_bytes()
        self.assertEqual(pr.catalog_problems(json.loads(raw), load("valid/feed-sequence-r3.json"), raw), [])

    def test_every_invalid_fixture_fails_on_its_rule(self):
        paths = sorted((FIXTURES / "invalid").glob("*.json"))
        self.assertEqual(len(paths), 21)
        for p in paths:
            rule = p.stem.split("_")[0]
            with self.subTest(p.name):
                problems = pr.catalog_problems(json.loads(p.read_bytes()))
                self.assertTrue(any(OLD_MESSAGES.get(rule, f"{rule}:") in x for x in problems), problems)

    def test_listings(self):
        man = load("valid/sequence-r1.json")
        for p in sorted((FIXTURES / "listings").glob("*.tsv")):
            _, pack, case = p.stem.split(".")
            index = [x["name"] for x in man["packs"]].index(pack)
            files, folders, outside, top = {}, set(), [], None
            for line in p.read_text("utf-8").splitlines():
                if line.startswith("#") or not line:
                    continue
                kind, size, _, path = line.split("\t")
                head, _, rel = path.partition("/")
                top = top or head
                if head != top or (rel and ".." in rel.split("/")):
                    outside.append(path)
                elif rel and kind == "D":
                    folders.add(rel)
                elif rel:
                    files[rel] = int(size)
            members = [f for f in man["files"] if f["pack"] == index]
            with self.subTest(p.name):
                problems = pr._archive_listing_problems((files, folders, outside, top), members, [], "Synth")
                self.assertEqual(problems == [], case == "ok", problems)

    def test_cross_release_references(self):
        """r3 reuses r1's core and art-shared and r2's layouts by URL: exactly what the packager copies verbatim."""
        r1, r2, r3 = (load(f"valid/sequence-{n}.json") for n in ("r1", "r2", "r3"))
        prior = pr.earlier_packs([r2, r1], "mods/Synth")
        for p in r3["packs"]:
            if "/v1.2.0/" not in p["archive"]["url"]:
                self.assertIn(p["archive"], prior[p["content_id"]], p["name"])
        self.assertEqual(pr.earlier_packs([r1], "mods/Other"), {})  # never across an install_root change


class GroupingTests(unittest.TestCase):
    def files(self, *spec):
        return [{"path": p, "size": s, "sha256": "a" * 64} for p, s in spec]

    def cfg(self, **kw):
        return {"fallback": "core", "groups": GROUPS, "budget": 1 << 30, **kw}

    def test_first_match_then_fallback_each_file_once(self):
        fs = self.files(("MyMod.mpq/data/global/tiles/a.ds1", 1), ("MyMod.mpq/data/hd/env/act1/x/y.texture", 2),
                        ("MyMod.mpq/modinfo.json", 3), ("MyMod.mpq/data/hd/env/act2/z", 4))
        groups = pr.group_files(fs, self.cfg(groups=[*GROUPS, {"name": "late", "paths": ["MyMod.mpq/"]}]))
        self.assertEqual({n: [f["path"] for f in m] for n, m in groups}, {
            "art-act1": ["MyMod.mpq/data/hd/env/act1/x/y.texture"], "art-act2": ["MyMod.mpq/data/hd/env/act2/z"],
            "late": ["MyMod.mpq/modinfo.json"], "layouts": ["MyMod.mpq/data/global/tiles/a.ds1"]})
        self.assertEqual(sorted(f["path"] for _, m in groups for f in m), sorted(f["path"] for f in fs))

    def test_split_over_budget_in_path_order(self):
        fs = self.files(("d/c", 40), ("d/a", 60), ("d/b", 50), ("d/e", 500), ("d/f", 1))
        groups = pr.group_files(fs, self.cfg(groups=[], budget=100))
        self.assertEqual([(n, [f["path"] for f in m]) for n, m in groups],
                         [("core.1", ["d/a"]), ("core.2", ["d/b", "d/c"]), ("core.3", ["d/e"]), ("core.4", ["d/f"])])
        self.assertEqual(groups, pr.group_files(list(reversed(fs)), self.cfg(groups=[], budget=100)))
        self.assertEqual([n for n, _ in pr.group_files(fs, self.cfg(groups=[], budget=1000))], ["core"])

    def test_config_rules(self):
        cfg = release_config.defaults()
        release_config.validate(cfg)  # off by default: legacy
        for packs, why in (({"fallback": "core"}, "catalog.product_id"),
                           ({"groups": GROUPS}, "needs packs.fallback")):
            c = release_config.deep_merge(cfg, {"packs": packs})
            with self.assertRaisesRegex(release_config.ConfigError, re.escape(why)):
                release_config.validate(c)
        cfg["catalog"]["product_id"] = "mymod"
        for packs, why in (({"groups": [GROUPS[0], GROUPS[0]]}, "unique"),
                           ({"fallback": "Core"}, "pack group name"),
                           ({"groups": [{"name": "x", "paths": []}]}, "non-empty list"),
                           ({"max_archive_size": 2 << 30}, "below 2 GiB"),
                           ({"budget": 0}, "positive"),
                           ({"groups": [{"name": "core.2", "paths": ["a/"]}]}, "split parts of 'core'")):
            c = release_config.deep_merge(cfg, {"packs": {"fallback": "core", **packs}})
            with self.subTest(why), self.assertRaisesRegex(release_config.ConfigError, re.escape(why)):
                release_config.validate(c)


class Served:
    """A fake download host and GitHub release API: urlopen(request) for the assets "published" so far (their public
    releases list them with a digest unless the URL is in `no_digest`); 404 for anything else."""

    def __init__(self):
        self.assets, self.fetched, self.no_digest, self.status, self.headers = {}, [], set(), None, []

    def __call__(self, req, timeout=None):
        url = req.full_url if isinstance(req, urllib.request.Request) else req
        self.fetched.append(url)
        self.headers.append(dict(req.header_items()) if isinstance(req, urllib.request.Request) else {})
        if self.status:  # every request answers with this HTTP status
            raise urllib.error.HTTPError(url, self.status, "rate limit exceeded", {}, None)
        api = re.fullmatch(r"https://api\.github\.com/repos/([^/]+)/([^/]+)/releases/tags/(.+)", url)
        if api:
            base = f"https://github.com/{api[1]}/{api[2]}/releases/download/{api[3]}/"
            assets = [{"name": u[len(base):], "state": "uploaded", "size": len(b),
                       "digest": None if u in self.no_digest else "sha256:" + hashlib.sha256(b).hexdigest()}
                      for u, b in self.assets.items() if u.startswith(base)]
            if assets:
                return io.BytesIO(json.dumps({"tag_name": api[3], "draft": False, "assets": assets}).encode())
        if url not in self.assets:
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        return io.BytesIO(self.assets[url])


class PackBase(CatalogBase):
    def setUp(self):
        super().setUp()
        self.cfg["packs"].update(fallback="core", groups=GROUPS)
        release_config.validate(self.cfg)
        self.served = Served()
        self.log = []

    def mod(self, version, data):
        src = make_mod(self.tmp / f"src-{version}", "MyMod", data)
        (src / FILTER).write_text("{}", encoding="utf-8")
        return src

    def release(self, version, data=None, earlier=()):
        """Package `data` as `version` from a staged tree, publish its new packs to the fake host.
        -> (manifest, {pack: state}, dist folder)."""
        mod = pr.stage(self.mod(version, DATA if data is None else data), self.tmp / f"stage-{version}" / "MyMod")
        out = self.tmp / f"dist-{version}"
        out.mkdir()
        files = pr.file_list(mod)
        packs, pack_of, rows = pr.build_packs(self.cfg, version, mod, files, earlier, out, opener=self.served,
                                              log=self.log.append)
        man = pr.catalog_manifest(self.cfg, version, files, None, pr.empty_dirs(mod), [pr.game_build(self.cfg, self.exe)],
                                  "Notes.", packs=packs, pack_of=pack_of)
        self.assertEqual(pr.catalog_problems(man, packs_dir=out), [])
        for p in out.glob("pack-*.7z"):
            self.served.assets[pr.asset_url(self.cfg, version, p.name)] = p.read_bytes()
        return man, {r[0]: r[5] for r in rows}, out


@needs_7z
class ReuseTests(PackBase):
    def test_first_release_is_all_new_and_lists_exact_membership(self):
        man, states, out = self.release("1.0.0")
        self.assertEqual((man["schema_version"], "archive" in man), (4, False))
        self.assertEqual(states, dict.fromkeys(["art-act1", "art-act2", "art-shared", "core", "layouts"], "new"))
        self.assertEqual([p["name"] for p in man["packs"]], sorted(states))
        for i, p in enumerate(man["packs"]):
            members = {f["path"]: f["size"] for f in man["files"] if f["pack"] == i}
            files, folders, outside, top = pr.archive_entries(out / pr.pack_asset_name(p["content_id"]))
            self.assertEqual((files, outside, top), (members, [], "MyMod"), p["name"])
            self.assertLessEqual(folders, {q[:j] for q in members for j in range(len(q)) if q[j] == "/"})
            self.assertEqual(p["archive"]["url"], pr.asset_url(self.cfg, "1.0.0", pr.pack_asset_name(p["content_id"])))
        core = man["packs"][[p["name"] for p in man["packs"]].index("core")]
        self.assertIn("MyMod.mpq/data/empty.json", [f["path"] for f in man["files"] if man["packs"][f["pack"]] is core])
        self.assertNotIn("empty_dirs", json.dumps(man["packs"]))
        self.assertEqual(man["empty_dirs"], ["d2rloader/patches"])  # in no pack

    def test_unchanged_inputs_reuse_every_pack_and_upload_nothing(self):
        r1, _, _ = self.release("1.0.0")
        r2, states, out = self.release("1.0.1", earlier=[r1])
        self.assertEqual(set(states.values()), {"reused"})
        self.assertEqual(list(out.iterdir()), [])
        self.assertEqual(r2["packs"], r1["packs"])  # the archive objects verbatim

    def test_identical_inputs_give_identical_content_ids(self):
        a, _, _ = self.release("1.0.0")
        b, _, _ = self.release("1.0.1")  # built again from scratch: archive bytes may differ, identities may not
        self.assertEqual([p["content_id"] for p in a["packs"]], [p["content_id"] for p in b["packs"]])

    def test_one_layout_edit_changes_only_its_pack(self):
        r1, _, _ = self.release("1.0.0")
        _, states, out = self.release("1.1.0", {**DATA, "global/tiles/act1/town.ds1": b"L1" * 301}, [r1])
        self.assertEqual({n for n, s in states.items() if s == "new"}, {"layouts"})
        self.assertEqual(len(list(out.glob("pack-*.7z"))), 1)

    def test_art_change_changes_only_its_art_pack(self):
        r1, _, _ = self.release("1.0.0")
        _, states, _ = self.release("1.1.0", {**DATA, "hd/env/act1/town.texture": b"T1" * 901}, [r1])
        self.assertEqual({n for n, s in states.items() if s == "new"}, {"art-act1"})

    def test_additions_and_deletions(self):
        r1, _, _ = self.release("1.0.0")
        data = {**DATA, "hd/env/act2/well.texture": b"W" * 10}
        del data["global/tiles/act2/town.ds1"]
        r2, states, _ = self.release("1.1.0", data, [r1])
        self.assertEqual({n for n, s in states.items() if s == "new"}, {"art-act2", "layouts"})
        self.assertNotIn("MyMod.mpq/data/global/tiles/act2/town.ds1", [f["path"] for f in r2["files"]])
        data = {**DATA, "hd/env/new-act/x.texture": b"X"}  # a file no rule names lands in the fallback
        _, states, _ = self.release("1.2.0", data, [r1])
        self.assertEqual({n for n, s in states.items() if s == "new"}, {"core"})

    def test_shared_assets_survive_art_changes(self):
        r1, _, _ = self.release("1.0.0")
        r2, states, _ = self.release("1.1.0", {**DATA, "hd/env/act1/town.texture": b"x", "hd/env/act2/town.texture": b"y"},
                                     [r1])
        self.assertEqual(states["art-shared"], "reused")
        same = lambda m: next(p for p in m["packs"] if p["name"] == "art-shared")  # noqa: E731
        self.assertEqual(same(r2), same(r1))

    def test_skipped_release_keeps_the_oldest_url(self):
        """r1 -> r2 (layouts) -> r3 (art), r3 given only r2: core still points at r1's tag; layouts at r2's."""
        r1, _, _ = self.release("1.0.0")
        r2, _, _ = self.release("1.1.0", {**DATA, "global/tiles/act1/town.ds1": b"new"}, [r1])
        r3, states, _ = self.release("1.2.0", {**DATA, "global/tiles/act1/town.ds1": b"new",
                                               "hd/env/act1/town.texture": b"art"}, [r2])
        urls = {p["name"]: p["archive"]["url"] for p in r3["packs"]}
        self.assertIn("/v1.0.0/", urls["core"])
        self.assertIn("/v1.1.0/", urls["layouts"])
        self.assertIn("/v1.2.0/", urls["art-act1"])
        self.assertEqual(states["art-act1"], "new")

    def test_missing_or_corrupt_prior_asset_is_rebuilt_for_this_tag(self):
        r1, _, _ = self.release("1.0.0")
        layouts = next(p for p in r1["packs"] if p["name"] == "layouts")
        core = next(p for p in r1["packs"] if p["name"] == "core")
        del self.served.assets[layouts["archive"]["url"]]
        self.served.assets[core["archive"]["url"]] += b"x"
        r2, states, out = self.release("1.0.1", earlier=[r1])
        self.assertEqual({n for n, s in states.items() if s == "new"}, {"core", "layouts"})
        again = {p["name"]: p for p in r2["packs"]}
        self.assertEqual(again["layouts"]["content_id"], layouts["content_id"])  # same content, new URL on this tag
        self.assertIn("/v1.0.1/", again["layouts"]["archive"]["url"])
        self.assertEqual(len(self.log), 2)

    def test_an_unclear_api_answer_fails_instead_of_rebuilding(self):
        r1, _, _ = self.release("1.0.0")
        self.served.status = 403
        with mock.patch.dict("os.environ", {"GH_TOKEN": "", "GITHUB_TOKEN": ""}), \
                self.assertRaisesRegex(RuntimeError, "HTTP 403.*nothing is rebuilt"):
            self.release("1.0.1", earlier=[r1])
        self.assertEqual(list((self.tmp / "dist-1.0.1").glob("pack-*.7z")), [])
        self.assertNotIn("Authorization", self.served.headers[-1])

    def test_the_token_goes_to_the_release_api(self):
        r1, _, _ = self.release("1.0.0")
        with mock.patch.dict("os.environ", {"GH_TOKEN": "t0ken", "GITHUB_TOKEN": ""}):
            _, states, _ = self.release("1.0.1", earlier=[r1])
        self.assertEqual(set(states.values()), {"reused"})
        self.assertEqual({h.get("Authorization") for u, h in zip(self.served.fetched, self.served.headers)
                          if u.startswith("https://api.github.com/")}, {"Bearer t0ken"})

    def test_the_token_is_not_passed_on_to_a_redirect(self):
        r1, _, _ = self.release("1.0.0")
        follow = []

        def redirecting(req, timeout=None):  # urllib's own redirect step, to another host
            new = urllib.request.HTTPRedirectHandler().redirect_request(req, None, 302, "Found", {},
                                                                       "https://elsewhere.example.com/x")
            follow.append(dict(new.header_items()))
            return self.served(req, timeout)
        with mock.patch.dict("os.environ", {"GH_TOKEN": "t0ken", "GITHUB_TOKEN": ""}):
            pr.build_packs(self.cfg, "1.0.1", Path(self.tmp / "stage-1.0.0" / "MyMod"),
                           pr.file_list(self.tmp / "stage-1.0.0" / "MyMod"), [r1], self.tmp, opener=redirecting)
        self.assertTrue(follow)
        self.assertEqual({h.get("Authorization") for h in self.served.headers}, {"Bearer t0ken"})
        self.assertEqual([h for h in follow if "Authorization" in h], [])
        self.assertEqual({h.get("User-agent") for h in follow}, {gr.USER_AGENT})  # other headers still go

    def test_oversize_pack_fails(self):
        self.cfg["packs"]["max_archive_size"] = 100
        mod = pr.stage(self.mod("1.0.0", DATA), self.tmp / "st" / "MyMod")
        out = self.tmp / "out"
        out.mkdir()
        with self.assertRaisesRegex(RuntimeError, "lower packs.budget"):
            pr.build_packs(self.cfg, "1.0.0", mod, pr.file_list(mod), [], out)
        self.assertEqual(list(out.glob("pack-*.7z")), [])

    def test_unsafe_paths_and_duplicate_membership_are_refused(self):
        man, _, out = self.release("1.0.0")
        bad = json.loads(json.dumps(man))
        bad["files"][0]["path"] = "../escape.txt"
        self.assertTrue(any(".." in p for p in pr.catalog_problems(bad)))
        bad = json.loads(json.dumps(man))
        bad["files"].append({**bad["files"][0], "pack": (bad["files"][0]["pack"] + 1) % len(bad["packs"])})
        problems = pr.catalog_problems(bad)
        self.assertTrue(any("duplicate path" in p for p in problems), problems)
        bad = json.loads(json.dumps(man))
        bad["files"][0]["pack"] = (bad["files"][0]["pack"] + 1) % len(bad["packs"])  # moved: identities no longer match
        self.assertTrue(any(p.startswith("content-id-mismatch") for p in pr.catalog_problems(bad, packs_dir=out)))

    def test_a_pack_archive_must_hold_exactly_its_members(self):
        man, _, out = self.release("1.0.0")
        layouts = next(p for p in man["packs"] if p["name"] == "layouts")
        art = next(p for p in man["packs"] if p["name"] == "art-act1")
        swap = out / pr.pack_asset_name(layouts["content_id"])
        shutil.copyfile(out / pr.pack_asset_name(art["content_id"]), swap)
        layouts["archive"].update(size=swap.stat().st_size, sha256=pr.sha256(swap))  # right bytes, wrong entries
        problems = pr.catalog_problems(man, packs_dir=out)
        self.assertTrue(any("which files does not list" in p for p in problems), problems)


class OtherHostTests(unittest.TestCase):
    """An asset on another host is downloaded: only a definite 404 / 410 or wrong bytes mean "build it again"."""
    URL, BODY = "https://files.example.com/pack.7z", b"pack bytes"

    def problem(self, answer, full=True):
        def opener(req, timeout=None):
            if isinstance(answer, Exception):
                raise answer
            return io.BytesIO(answer)
        return pr.asset_problem(self.URL, len(self.BODY), hashlib.sha256(self.BODY).hexdigest(), opener, full=full)

    def test_definite_answers(self):
        self.assertEqual(self.problem(self.BODY), "")
        self.assertIn("sha256", self.problem(b"other byte"))
        for code in (404, 410):
            self.assertIn(f"HTTP {code}", self.problem(urllib.error.HTTPError(self.URL, code, "gone", {}, None)))

    def test_a_transient_error_fails_instead_of_rebuilding(self):
        for e in (urllib.error.HTTPError(self.URL, 503, "unavailable", {}, None), urllib.error.URLError("no network"),
                  TimeoutError("timed out")):
            for full in (True, False):
                with self.subTest(e=e, full=full), self.assertRaisesRegex(RuntimeError, "cannot tell.*retry"):
                    self.problem(e, full)

    def test_a_body_cut_short_fails_instead_of_rebuilding(self):
        class Cut(io.BytesIO):
            def read(self, n=-1):
                raise http.client.IncompleteRead(b"pack", 6)
        with self.assertRaisesRegex(RuntimeError, "IncompleteRead.*cannot tell.*retry"):
            pr.asset_problem(self.URL, len(self.BODY), hashlib.sha256(self.BODY).hexdigest(), lambda r, timeout=None: Cut())


class MainBase(PackBase):
    """package_release.py main() in pack mode, in process, so the download opener is the fake host."""
    min_launcher = pr.LAUNCHER_PACKS

    def config(self, **packs):
        groups = "".join(f'[[packs.groups]]\nname = "{g["name"]}"\npaths = {json.dumps(g["paths"])}\n' for g in GROUPS)
        extra = "".join(f"{k} = {json.dumps(v)}\n" for k, v in packs.items())
        p = self.tmp / "release.toml"
        p.write_text(f'[repos]\ngithub = "someone/my-mod"\n[package]\npreserve = ["{TOML}", "{FILTER}"]\n'
                     f'[catalog]\nproduct_id = "mymod"\nmin_launcher_version = "{self.min_launcher}"\n'
                     f'game_exe = "{self.exe.as_posix()}"\n'
                     f'loader_files = [{{path = "{self.loader.as_posix()}"}}]\n'
                     f'required_settings = [{{file = "{TOML}", key = "d2rcore.save_format.mode", value = "extended"}}]\n'
                     f'[packs]\nfallback = "core"\n{extra}{groups}'.replace("True", "true").replace("False", "false"),
                     encoding="utf-8")
        notes = self.tmp / "notes.md"
        notes.write_text("Patch notes.\n", encoding="utf-8")
        return ["--config", str(p), "--notes", str(notes)]

    def main(self, version, data=None, *args, **packs):
        out = self.tmp / f"dist-{version}"
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), mock.patch.object(urllib.request, "urlopen", self.served):
            code = pr.main([*self.config(**packs), "--mod-dir", str(self.mod(version, DATA if data is None else data)),
                            "--version", version, "--out", str(out), *args])
        return code, buf.getvalue(), out

    def publish_to_host(self, out, version):
        for p in out.glob("pack-*.7z"):
            self.served.assets[pr.asset_url(self.cfg, version, p.name)] = p.read_bytes()
        self.served.assets[pr.asset_url(self.cfg, version, pr.CATALOG_MANIFEST)] = (out / pr.CATALOG_MANIFEST).read_bytes()


@needs_7z
class PackageMainTests(MainBase):
    def test_pack_only_release(self):
        code, text, out = self.main("1.0.0")
        self.assertEqual(code, 0, text)
        man_bytes = (out / pr.CATALOG_MANIFEST).read_bytes()
        man = json.loads(man_bytes)
        packs = sorted(pr.pack_asset_name(p["content_id"]) for p in man["packs"])
        self.assertEqual(sorted(p.name for p in out.iterdir()),
                         sorted([*packs, "RELEASE_NOTES-1.0.0.md", "SHA256SUMS", "feed.json", "release-manifest.json"]))
        self.assertEqual(set(gr.read_sums(out / "SHA256SUMS")), {*packs, "release-manifest.json", "feed.json"})
        self.assertNotIn(b"\n ", man_bytes)  # compact JSON
        self.assertEqual(gr.check_assets(out, "", None, None, packs), [])
        self.assertIn("5 packs: 0 reused, 5 new; upload", text)
        self.assertNotIn("over 8 MiB", text)

    def test_a_pack_manifest_over_8_mib_is_built_with_one_warning(self):
        code, _, out = self.main("1.0.0")
        small = len((out / pr.CATALOG_MANIFEST).read_bytes())
        with mock.patch.object(pr, "MAX_SCHEMA3_MANIFEST", small - 1):  # stands in for a manifest just over 8 MiB
            code, text, big = self.main("1.0.1")
        self.assertEqual((code, text.count("over 8 MiB: launchers 0.1.9 and older")), (0, 1), text)
        self.assertTrue((big / pr.CATALOG_MANIFEST).is_file())
        with mock.patch.object(pr, "MAX_MANIFEST", small - 1):  # just over 64 MiB
            code, text, refused = self.main("1.0.2")
        self.assertEqual((code, (refused / pr.CATALOG_MANIFEST).exists()), (1, False), text)
        self.assertIn("over the launcher's", text)

    def test_complete_archive_is_an_option(self):
        code, text, out = self.main("1.0.0", None, complete_archive=True)
        self.assertEqual(code, 0, text)
        man = json.loads((out / pr.CATALOG_MANIFEST).read_bytes())
        self.assertEqual(man["archive"]["url"].rsplit("/", 1)[1], "MyMod-1.0.0.7z")
        self.assertTrue((out / "MyMod-1.0.0.7z").is_file() and (out / "downloader-manifest.json").is_file())
        self.assertIn("MyMod-1.0.0.7z", gr.read_sums(out / "SHA256SUMS"))

    def test_dry_run_reports_and_writes_nothing(self):
        code, text, out = self.main("1.0.0")
        self.publish_to_host(out, "1.0.0")
        with mock.patch.object(pr, "stage", side_effect=AssertionError("a dry run copies no mod")):
            code, text, dry = self.main("1.1.0", {**DATA, "global/tiles/act1/town.ds1": b"x"}, "--dry-run",
                                        "--previous-manifest", str(out / pr.CATALOG_MANIFEST))
        self.assertEqual(code, 0, text)
        self.assertEqual(list(dry.iterdir()), [])
        self.assertRegex(text, r"layouts +[0-9a-f]{64} +2 +\d+ +- +new")
        self.assertIn("5 packs: 4 reused, 1 new", text)
        self.assertIn("1 unbuilt new packs", text)
        self.assertIn("reuse (not verified: dry run)", text)

    def test_no_token_warns_when_earlier_packs_are_looked_up(self):
        warning = "warning: no GH_TOKEN or GITHUB_TOKEN"
        with mock.patch.dict("os.environ", {"GH_TOKEN": "", "GITHUB_TOKEN": ""}):
            code, text, out1 = self.main("1.0.0")  # a first release looks nothing up
            self.assertEqual((code, warning in text), (0, False), text)
            self.publish_to_host(out1, "1.0.0")
            prev = ("--previous-manifest", str(out1 / pr.CATALOG_MANIFEST))
            code, text, _ = self.main("1.0.1", None, *prev)
            self.assertEqual((code, warning in text), (0, True), text)
        with mock.patch.dict("os.environ", {"GH_TOKEN": "", "GITHUB_TOKEN": "t"}):
            code, text, _ = self.main("1.0.2", None, *prev)
            self.assertEqual((code, warning in text), (0, False), text)

    def test_a_mod_dir_inside_the_stage_folder_is_refused(self):
        out = self.tmp / "dist-1.0.0"
        src = make_mod(out / "stage", "MyMod", DATA)
        before = sorted((q.relative_to(src).as_posix(), q.stat().st_mtime_ns) for q in src.rglob("*"))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = pr.main([*self.config(), "--mod-dir", str(src), "--version", "1.0.0", "--out", str(out)])
        self.assertEqual(code, 1)
        self.assertIn("which this run empties and removes", buf.getvalue())
        self.assertEqual(sorted((q.relative_to(src).as_posix(), q.stat().st_mtime_ns) for q in src.rglob("*")), before)

    def test_an_out_inside_the_mod_dir_is_refused(self):
        src = make_mod(self.tmp / "src", "MyMod", DATA)
        tree = lambda: sorted((q.relative_to(src).as_posix(), q.stat().st_mtime_ns,  # noqa: E731
                               pr.sha256(q) if q.is_file() else None) for q in [src, *src.rglob("*")])
        before = tree()
        for out in (src / "dist", src):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = pr.main([*self.config(), "--mod-dir", str(src), "--version", "1.0.0", "--out", str(out)])
            self.assertEqual(code, 1)
            self.assertIn(f"which is copied from {src.resolve()}", buf.getvalue())
            self.assertEqual(tree(), before)  # nothing written, created or deleted: no dist/, no stage/
        self.assertFalse((src / "dist").exists())

    def test_an_out_behind_a_link_in_the_mod_dir_is_refused(self):
        src = make_mod(self.tmp / "src", "MyMod", DATA)
        ext = self.tmp / "ext"
        ext.mkdir()
        dir_link(self, ext, src / "dist")  # copytree follows it into --out
        tree = lambda: snapshot(src)  # noqa: E731
        before = tree()
        for out in (src / "dist", ext, ext / "sub"):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = pr.main([*self.config(), "--mod-dir", str(src), "--version", "1.0.0", "--out", str(out)])
            self.assertEqual(code, 1, out)
            self.assertIn(f"is inside {ext.resolve()}, which is copied from {src.resolve()}", buf.getvalue())
            self.assertEqual((tree(), list(ext.iterdir())), (before, []))  # nothing written, created or deleted

    def test_a_link_back_up_the_mod_dir_is_refused(self):
        src = make_mod(self.tmp / "src", "MyMod", DATA)
        loop = src / "MyMod.mpq" / "loop"
        dir_link(self, src, loop)  # the stage copy would follow it without end
        before = snapshot(src)
        out = self.tmp / "dist"
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = pr.main([*self.config(), "--mod-dir", str(src), "--version", "1.0.0", "--out", str(out)])
        self.assertEqual(code, 1)
        self.assertIn(f"{src.resolve() / 'MyMod.mpq' / 'loop'} links back to {src.resolve()}", buf.getvalue())
        self.assertEqual((snapshot(src), out.exists()), (before, False))  # nothing written, created or deleted

    def test_reading_the_mod_in_place_gives_the_same_release(self):
        """A pack run reads a folder named mod.folder in place (no dist/stage copy); the output is the same."""
        for complete in (False, True):
            with self.subTest(complete_archive=complete):
                self.check_in_place(complete)

    def check_in_place(self, complete):
        src = self.mod(f"1.0.0-{complete}", DATA)
        canonical_modes(src)  # in place needs the archive's modes already (a umask of 002 gives 0664 files on Linux)
        tree = lambda: sorted((q.relative_to(src).as_posix(), q.stat().st_mtime_ns,  # noqa: E731
                               pr.sha256(q) if q.is_file() else None) for q in [src, *src.rglob("*")])
        before = tree()
        other = self.tmp / f"renamed-{complete}" / "OtherName"
        shutil.copytree(src, other)  # same bytes and mtimes; the other name makes the packager stage a copy
        outs = []
        for mod_dir, copies in ((src, 0), (other, 1)):
            out = self.tmp / f"dist-{complete}-{copies}"
            with contextlib.redirect_stdout(io.StringIO()) as buf, mock.patch.object(pr, "stage", wraps=pr.stage) as st, \
                    mock.patch.object(urllib.request, "urlopen", self.served), \
                    mock.patch.dict("os.environ", {"SOURCE_DATE_EPOCH": "1700000000"}):
                code = pr.main([*self.config(complete_archive=complete), "--mod-dir", str(mod_dir), "--version", "1.0.0",
                                "--out", str(out)])
            self.assertEqual((code, st.call_count), (0, copies), buf.getvalue())
            self.assertFalse((out / "stage").exists())
            outs.append(out)
        self.assertEqual(sorted(p.name for p in outs[0].iterdir()), sorted(p.name for p in outs[1].iterdir()))
        whole = ["MyMod-1.0.0.7z", pr.DOWNLOADER_MANIFEST] if complete else []
        self.assertEqual([n for n in whole if not (outs[0] / n).is_file()], [])
        for name in (pr.CATALOG_MANIFEST, pr.FEED, "SHA256SUMS", *whole):  # SHA256SUMS holds every pack's and the 7z's hash
            self.assertEqual((outs[0] / name).read_bytes(), (outs[1] / name).read_bytes(), name)
        for pack in outs[0].glob("pack-*.7z"):
            self.assertEqual(pr.archive_entries(pack), pr.archive_entries(outs[1] / pack.name), pack.name)
        self.assertEqual(tree(), before)  # the source read in place is untouched: paths, mtimes and bytes

    @unittest.skipIf(os.name == "nt", "7-Zip stores no Unix modes on Windows")
    def test_a_folder_with_other_modes_is_staged_not_read_in_place(self):
        src = self.mod("1.0.0-modes", DATA)
        canonical_modes(src)
        os.chmod(next(p for p in src.rglob("*") if p.is_file()), 0o664)
        out = self.tmp / "dist-modes"
        with contextlib.redirect_stdout(io.StringIO()) as buf, mock.patch.object(pr, "stage", wraps=pr.stage) as st, \
                mock.patch.object(urllib.request, "urlopen", self.served):
            code = pr.main([*self.config(), "--mod-dir", str(src), "--version", "1.0.0", "--out", str(out)])
        self.assertEqual((code, st.call_count), (0, 1), buf.getvalue())

    def test_a_launcher_minimum_below_packs_is_refused(self):
        for low in ("0.1.9", ""):
            self.min_launcher = low
            code, text, out = self.main("1.0.0")
            self.assertEqual(code, 1, text)
            self.assertIn(f"min_launcher_version {pr.LAUNCHER_PACKS} or later", text)
            self.assertFalse(out.exists())

    def test_dry_run_needs_pack_mode(self):
        code, text, _ = self.main("1.0.0", None, "--incomplete", "--dry-run")
        self.assertEqual(code, 1)
        self.assertIn("--dry-run is for pack mode", text)


class PackGh(FakeGh):
    """FakeGh whose `release view --json assets` lists what the draft holds (state, size, digest; `broken` names are
    half-uploaded, `no_digest` names have none), `release delete-asset` removes one and `release download` writes
    only the -p names (recorded in `downloaded`)."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.broken, self.no_digest, self.downloaded = set(), set(), []

    def __call__(self, args):
        import subprocess
        ok = lambda out="": subprocess.CompletedProcess(args, 0, out, "")  # noqa: E731
        if args[:2] == ["release", "view"] and "assets" in args:
            self.calls.append(args)
            return ok(json.dumps({"assets": [
                {"name": n, "state": "starter" if n in self.broken else "uploaded", "size": len(b),
                 "digest": None if n in self.no_digest else "sha256:" + hashlib.sha256(b).hexdigest()}
                for n, b in self.uploaded.items()]}))
        if args[:2] == ["release", "delete-asset"]:
            self.calls.append(args)
            self.uploaded.pop(args[3])
            self.broken.discard(args[3])
            return ok()
        if args[:2] == ["release", "download"]:
            self.calls.append(args)
            dest = Path(args[args.index("-D") + 1])
            dest.mkdir(parents=True, exist_ok=True)
            for n in (args[i + 1] for i, a in enumerate(args) if a == "-p"):
                self.downloaded.append(n)
                (dest / n).write_bytes(self.uploaded[n])
            return ok()
        return super().__call__(args)


class SharedPackGh(SharedGh, PackGh):
    """Fake gh with pack asset metadata on the product draft and a separate shared feed."""


@needs_7z
class PackPublishTests(MainBase):
    def publish(self, out, version, gh, **kw):
        log = []
        with mock.patch.object(urllib.request, "urlopen", self.served):
            kw.setdefault("skip_launcher_validation", True)
            gr.publish_assets(self.cfg, version, out, gh=gh, log=log.append, **kw)
        return log

    def two_releases(self, data2):
        _, text, out1 = self.main("1.0.0")
        self.publish_to_host(out1, "1.0.0")
        code, text, out2 = self.main("1.1.0", data2, "--previous-manifest", str(out1 / pr.CATALOG_MANIFEST))
        self.assertEqual(code, 0, text)
        return out1, out2

    def test_only_new_packs_are_uploaded_never_clobbered(self):
        _, out2 = self.two_releases({**DATA, "global/tiles/act1/town.ds1": b"x"})
        gh = PackGh()
        self.publish(out2, "1.1.0", gh)
        uploads = [c for c in gh.calls if c[:2] == ["release", "upload"]]
        self.assertEqual(len(uploads), 2)
        self.assertNotIn("--clobber", uploads[0])
        self.assertEqual([Path(p).name for p in uploads[0][3:uploads[0].index("-R")]],
                         [p.name for p in out2.glob("pack-*.7z")])
        self.assertEqual(gh.verbs()[-1], "release edit")  # public only after every check
        reused = [p for p in json.loads((out2 / pr.CATALOG_MANIFEST).read_bytes())["packs"] if "/v1.0.0/" in p["archive"]["url"]]
        self.assertEqual(len(reused), 4)
        # reused packs are checked through the release API only, never downloaded; new packs by digest after upload
        self.assertFalse(any(p["archive"]["url"] in self.served.fetched for p in reused), self.served.fetched)
        self.assertEqual(self.served.fetched.count("https://api.github.com/repos/someone/my-mod/releases/tags/v1.0.0"), 2)
        self.assertFalse(any(n.startswith("pack-") for n in gh.downloaded), gh.downloaded)

    def test_assets_without_a_digest_are_downloaded_once(self):
        _, text, out1 = self.main("1.0.0")
        self.publish_to_host(out1, "1.0.0")
        self.served.no_digest = {u for u in self.served.assets if "/pack-" in u}
        code, text, out2 = self.main("1.1.0", {**DATA, "global/tiles/act1/town.ds1": b"x"},
                                     "--previous-manifest", str(out1 / pr.CATALOG_MANIFEST))
        self.assertEqual(code, 0, text)
        reused = [p["archive"]["url"] for p in json.loads((out2 / pr.CATALOG_MANIFEST).read_bytes())["packs"]
                  if "/v1.0.0/" in p["archive"]["url"]]
        self.assertEqual(len(reused), 4)
        gh = PackGh()
        gh.no_digest = {p.name for p in out2.glob("pack-*.7z")}
        self.publish(out2, "1.1.0", gh)
        for u in reused:
            self.assertEqual(self.served.fetched.count(u), 1, u)  # hashed when packaging, not again when publishing
        self.assertEqual(sorted(n for n in gh.downloaded if n.startswith("pack-")), sorted(gh.no_digest))

    def test_unchanged_release_uploads_no_pack(self):
        _, out2 = self.two_releases(None)
        self.assertEqual(list(out2.glob("pack-*.7z")), [])
        gh = PackGh()
        self.publish(out2, "1.1.0", gh)
        uploads = [c for c in gh.calls if c[:2] == ["release", "upload"]]
        self.assertEqual([[Path(p).name for p in c[3:c.index("-R")]] for c in uploads],
                         [["release-manifest.json", "feed.json", "SHA256SUMS"]])

    def test_a_missing_reused_asset_stops_before_any_upload(self):
        _, out2 = self.two_releases({**DATA, "global/tiles/act1/town.ds1": b"x"})
        core = next(p for p in json.loads((out2 / pr.CATALOG_MANIFEST).read_bytes())["packs"] if p["name"] == "core")
        del self.served.assets[core["archive"]["url"]]
        gh = PackGh()
        with self.assertRaisesRegex(gr.PublishFailed, "reused pack core is not available"):
            self.publish(out2, "1.1.0", gh)
        self.assertNotIn("release upload", gh.verbs())
        self.assertNotIn("release edit", gh.verbs())

    def test_a_draft_rerun_keeps_its_packs(self):
        _, out2 = self.two_releases({**DATA, "global/tiles/act1/town.ds1": b"x"})
        gh = PackGh(existing="true")
        gh.uploaded = {p.name: p.read_bytes() for p in out2.glob("pack-*.7z")}
        self.publish(out2, "1.1.0", gh)
        uploads = [c for c in gh.calls if c[:2] == ["release", "upload"]]
        self.assertEqual(len(uploads), 1)  # only the manifest, feed and sums
        self.assertIn("--clobber", uploads[0])
        self.assertNotIn("release delete-asset", gh.verbs())

    def test_a_draft_rerun_replaces_a_half_uploaded_pack(self):
        _, out2 = self.two_releases({**DATA, "global/tiles/act1/town.ds1": b"x"})
        gh = PackGh(existing="true")
        (pack,) = out2.glob("pack-*.7z")
        gh.uploaded = {pack.name: pack.read_bytes()[:10]}
        gh.broken = {pack.name}
        self.publish(out2, "1.1.0", gh)
        self.assertEqual([c[3] for c in gh.calls if c[:2] == ["release", "delete-asset"]], [pack.name])
        self.assertEqual(gh.uploaded[pack.name], pack.read_bytes())
        self.assertLess(gh.verbs().index("release delete-asset"), gh.verbs().index("release upload"))

    @contextlib.contextmanager
    def validator(self):
        """A fake validate-release that splits its argv like the launcher's: everything after the first --reused is a
        content_id; each pack of the manifest must be exactly one of given (pack-<id>.7z) or reused."""
        exe, runs, real = str(self.tmp / "validate-release"), [], subprocess.run

        def run(cmd, *a, **k):  # 7-Zip still runs
            if cmd[0] != exe:
                return real(cmd, *a, **k)
            args = cmd[1:]
            at = args.index("--reused") if "--reused" in args else len(args)
            (man, feed, *archives), reused = args[:at], args[at + 1:]
            ids = [p["content_id"] for p in json.loads(Path(man).read_bytes()).get("packs", [])]
            given = [Path(a).name.removeprefix("pack-").removesuffix(".7z") for a in archives]
            runs.append((Path(man).name, Path(feed).name, sorted(given), sorted(reused)))
            bad = sorted(given + reused) != sorted(ids)
            return subprocess.CompletedProcess(cmd, int(bad), "", "pack coverage" if bad else "")
        with mock.patch.dict(os.environ, {gr.VALIDATOR_ENV: exe}), mock.patch.object(subprocess, "run", run):
            yield runs

    def test_one_validator_run_gives_new_packs_and_names_reused_ones(self):
        _, out2 = self.two_releases({**DATA, "global/tiles/act1/town.ds1": b"x"})
        with self.validator() as runs:
            self.publish(out2, "1.1.0", PackGh(), skip_launcher_validation=False)
        packs = json.loads((out2 / pr.CATALOG_MANIFEST).read_bytes())["packs"]
        (new,) = [p["content_id"] for p in packs if "/v1.1.0/" in p["archive"]["url"]]
        reused = sorted(p["content_id"] for p in packs if p["content_id"] != new)
        self.assertEqual(len(reused), 4)
        # before the upload, and on the assets downloaded back
        self.assertEqual(runs, [(pr.CATALOG_MANIFEST, pr.FEED, [new], reused)] * 2)

    def shared(self, out):
        self.cfg["catalog"].update(feed_url=FEED_URL, feed_repo=FEED_REPO, feed_tag=FEED_TAG)
        return SharedGh(feed=None, published=(out / pr.CATALOG_MANIFEST).read_bytes())

    def test_the_shared_feed_check_names_every_pack_reused(self):
        _, out2 = self.two_releases({**DATA, "global/tiles/act1/town.ds1": b"x"})
        self.publish_to_host(out2, "1.1.0")
        gh = self.shared(out2)
        with self.validator() as runs:
            self.assertTrue(gr.publish_feed(self.cfg, "1.1.0", out2, gh=gh, log=lambda *_: None, opener=self.served))
        ids = sorted(p["content_id"] for p in json.loads((out2 / pr.CATALOG_MANIFEST).read_bytes())["packs"])
        self.assertEqual(len(ids), 5)
        self.assertEqual(runs, [(pr.CATALOG_MANIFEST, pr.FEED, [], ids)])
        self.assertEqual(len(gh.feed_uploads()), 1)

    def test_feed_only_aborts_when_a_public_pack_is_missing(self):
        _, out2 = self.two_releases({**DATA, "global/tiles/act1/town.ds1": b"x"})
        self.publish_to_host(out2, "1.1.0")
        gh = self.shared(out2)
        before = gh.catalog[pr.FEED] = pr.json_bytes(shared_feed_now())
        (pack,) = out2.glob("pack-*.7z")
        del self.served.assets[pr.asset_url(self.cfg, "1.1.0", pack.name)]
        with self.assertRaisesRegex(gr.PublishFailed, "pack layouts is not available for the shared feed"):
            gr.publish_feed(self.cfg, "1.1.0", out2, gh=gh, log=lambda *_: None, opener=self.served)
        self.assertEqual(gh.feed_uploads(), [])
        self.assertEqual(gh.catalog, {pr.FEED: before})

    def test_normal_publish_rechecks_new_and_reused_packs_after_the_release_goes_public(self):
        _, out2 = self.two_releases({**DATA, "global/tiles/act1/town.ds1": b"x"})
        self.cfg["catalog"].update(feed_url=FEED_URL, feed_repo=FEED_REPO, feed_tag=FEED_TAG)
        sums = out2 / "SHA256SUMS"
        sums.write_text("".join(line + "\n" for line in sums.read_text("utf-8").splitlines()
                                if not line.endswith("  " + pr.FEED)), encoding="utf-8")
        man = json.loads((out2 / pr.CATALOG_MANIFEST).read_bytes())
        core_url = next(p["archive"]["url"] for p in man["packs"] if p["name"] == "core")
        before = pr.json_bytes(shared_feed_now())
        for missing in (False, True):
            with self.subTest(missing=missing):
                host = Served()
                host.assets.update(self.served.assets)
                gh = SharedPackGh(feed=before)
                checks = []

                def opener(req, timeout):
                    checks.append((gh.public, req.full_url.rsplit("/", 1)[-1]))
                    if gh.public:
                        self.assertEqual(gh.feed, before)
                        for name, data in gh.uploaded.items():
                            host.assets[pr.asset_url(self.cfg, "1.1.0", name)] = data
                        if missing:
                            host.assets.pop(core_url, None)
                    return host(req, timeout)

                if missing:
                    with self.assertRaisesRegex(gr.PublishFailed, "pack core is not available for the shared feed"):
                        self.publish(out2, "1.1.0", gh, opener=opener)
                    self.assertEqual(gh.feed_uploads(), [])
                    self.assertEqual(gh.catalog, {pr.FEED: before})
                else:
                    self.publish(out2, "1.1.0", gh, opener=opener)
                    self.assertEqual(len(gh.feed_uploads()), 1)
                    self.assertIn(b"mymod-1.1.0", gh.feed)
                self.assertTrue(gh.public)
                self.assertEqual(checks[:2], [(False, "v1.0.0"), (True, "v1.0.0")])
                if not missing:
                    self.assertEqual(checks[2:], [(True, "v1.1.0")])

    def test_a_launcher_minimum_below_packs_is_not_put_in_the_shared_feed(self):
        _, text, out = self.main("1.0.0")
        man = json.loads((out / pr.CATALOG_MANIFEST).read_bytes())
        man["min_launcher_version"] = "0.1.9"
        (out / pr.CATALOG_MANIFEST).write_bytes(pr.json_bytes(man, compact=True))
        gh = self.shared(out)
        with self.assertRaisesRegex(gr.PublishFailed, f"min_launcher_version {pr.LAUNCHER_PACKS} or later"):
            gr.publish_feed(self.cfg, "1.0.0", out, gh=gh, log=lambda *_: None)
        self.assertEqual(gh.calls, [])

    def test_a_launcher_minimum_below_packs_is_not_published(self):
        _, text, out = self.main("1.0.0")
        for low in ("0.1.9", None):
            man = json.loads((out / pr.CATALOG_MANIFEST).read_bytes())
            man["min_launcher_version"] = low
            (out / pr.CATALOG_MANIFEST).write_bytes(pr.json_bytes(man, compact=True))
            gh = PackGh()
            with self.assertRaisesRegex(gr.PublishFailed, f"min_launcher_version {pr.LAUNCHER_PACKS} or later"):
                self.publish(out, "1.0.0", gh)
            self.assertEqual(gh.calls, [])

    def test_dry_run_reports_upload_bytes(self):
        _, out2 = self.two_releases({**DATA, "global/tiles/act1/town.ds1": b"x"})
        gh = PackGh()
        log = self.publish(out2, "1.1.0", gh, dry_run=True)
        self.assertTrue(any(line.startswith("packs: 1 new (1 to upload), 4 reused") for line in log), log)
        self.assertNotIn("release upload", gh.verbs())


if __name__ == "__main__":
    unittest.main()
