# Pack manifest fixtures (schema 4)

These files are the shared reference for the content-addressed pack contract in [`docs/specs/release-packs.md`](../../../docs/specs/release-packs.md). The launcher's tests (#295) and the toolkit packager's tests ([synpoox/d2rAI-toolkit#352](https://github.com/synpoox/d2rAI-toolkit/issues/352)) both read them. Change them only here, in a launcher PR that also updates the spec.

Product `synth` and everything in it are synthetic. The file hashes and every `content_id` are real (the file bytes are generated, not committed). Pack and complete archive `size`/`sha256` values are synthetic, because no 7z is committed.

## Check

```text
py -3 fixtures/catalog/packs/pack_identity.py
```

It recomputes every identity vector and every valid fixture's pack identities and totals, checks the feed pointer bytes, and checks that each invalid fixture and each listing fails on its own rule first. It prints one `ok`/`FAIL` line per item and exits 1 on any failure. `pack_identity.py` is also the reference implementation (`canonical`, `content_id`). It covers only the pack rules. The schema-3 rules stay with `ReleaseManifest::parse` and the toolkit's `catalog_problems`.

## Contents

| Path | What |
| --- | --- |
| `identity-vectors.json` | `{header, vectors: [{name, files: [{path, size, sha256}], canonical, content_id}]}`. `canonical` is the exact text that is hashed. The edge cases: one file, a zero-byte file, byte-order sorting (`B.txt` < `a-b` < `a.b` < `a.txt` < `a/b`), input order ignored, uppercase hex input, and non-ASCII paths where UTF-8 order differs from UTF-16 order. Then one vector per pack of the sequence below. |
| `valid/sequence-r1.json` | The pack-only release (no `archive`). Five packs: `core`, `layouts`, `art-act1`, `art-act2`, `art-shared`. All on tag `v1.0.0`. |
| `valid/sequence-r2.json` | A layout-only change: `act1/town.ds1` edited and `act2/town.ds1` deleted, both in `layouts`. Only `layouts` is new (`v1.1.0`); the four others reuse r1's URLs. |
| `valid/sequence-r3.json` | An art-only change: `act1/town.texture` edited, and `act2/well.texture` added to `art-act2`. `art-act1` and `art-act2` are new (`v1.2.0`), `layouts` reuses r2 (`v1.1.0`), and `core` and `art-shared` reuse r1 (`v1.0.0`). An update from r1 to r3 skips r2 but still gets `layouts` from r2's tag. |
| `valid/packs-and-archive.json` | r1's packs plus the optional complete `archive`. |
| `valid/feed-sequence-r3.json` | A feed (schema 3, format unchanged) that recommends `sequence-r3.json` by its exact size and SHA-256. |
| `invalid/<rule>.json`, `invalid/<rule>_<variant>.json` | One defect each, named by rule id (a variant adds a second fixture for the same rule: `content-id-mismatch_uppercase`, `pack-asset-name_query`). See the validation table in the spec for the rule and the launcher error class. Each is r1 (or `packs-and-archive` for `archive-totals` and `schema-3-with-packs`) with only that change. Pack identities and totals are recomputed where the edit would otherwise add a second defect. |
| `listings/r1.layouts.<case>.tsv` | 7-Zip listings (`kind TAB size TAB sha256 TAB path`, like `../real/examplemod-0.1.0-alpha/archive-listing.tsv`) of r1's `layouts` pack archive. `ok` matches its exact membership. `unlisted_extra-file`, `unlisted_empty-dir`, `unlisted_no-top-folder`, `missing`, `size` and `unsafe_dotdot` each must be rejected. `r1.core.ok.tsv` is the `core` pack, which holds a zero-byte member. |

`.gitattributes` keeps every file byte-exact (`-text`). Never convert line endings: the feed pins a manifest's bytes, and the vectors hash exact text.

## Copying into the toolkit

The toolkit keeps a copy, not a submodule. Copy this whole folder to `release/tests/fixtures/launcher-packs/` (or wherever its tests live; record the path in the toolkit PR). Next to the copy, write `SOURCE` with two lines: the launcher repository URL and the full commit SHA these files were copied from:

```text
https://github.com/synpoox/resurrected-launcher
<40-hex commit on main>
```

To update, re-copy the folder from a newer launcher commit and replace `SOURCE`. Never edit the copy. A toolkit test should run its own identity function over `identity-vectors.json`, and its validator over `valid/` (pass) and `invalid/` (each fails).
