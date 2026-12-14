# Loader-series manifest fixtures

The shared reference for D2RLoader series compatibility in [`docs/specs/release-manifest.md`](../../../docs/specs/release-manifest.md) ([#313](https://github.com/synpoox/resurrected-launcher/issues/313), toolkit [synpoox/d2rAI-toolkit#391](https://github.com/synpoox/d2rAI-toolkit/issues/391)). The launcher's tests and the toolkit packager's tests both read them. Change them only here, in a launcher PR that also updates the spec.

`compatibility.loader_series` is an additive field of schemas 3 and 4 that replaces `loader_versions` and `loader_builds`: a manifest carries exactly one of `loader_series` and `loader_versions`. Every fixture is `../packs/valid/sequence-r1.json` (schema 4) with only the change its name says, except `valid/series-schema-3.json`, which is `../valid/release-manifest.json`.

| Path | What |
| --- | --- |
| `valid/series-1.4.json` | `loader_series: ["1.4"]`. |
| `valid/series-multiple.json` | `loader_series: ["1.4", "1.5", "2.0"]`. |
| `valid/series-schema-3.json` | A schema-3 manifest with `loader_series: ["1.4"]`. |
| `invalid/series-format*.json` | A series that is not canonical `MAJOR.MINOR`: `1.4.0`, `1.04`, `1`, `1.4-beta`. `InvalidField`. |
| `invalid/series-empty.json` | `loader_series: []`. `InvalidField`. |
| `invalid/series-duplicate.json` | `["1.4", "1.4"]`. `InvalidField`. |
| `invalid/loader-missing.json` | Neither `loader_series` nor `loader_versions`. `Malformed`. |
| `invalid/series-and-versions.json`, `invalid/series-and-builds.json` | `loader_series` with an exact-version key. `Malformed`. |
| `versions.json` | `{series, accept, reject}`: installed loader ProductVersions that the series allows and refuses. Any `MAJOR.MINOR.PATCH[-prerelease]` whose `MAJOR.MINOR` is a listed series is allowed. |

`.gitattributes` keeps every file byte-exact (`-text`).

## Copying into the toolkit

As for `../packs/`: the toolkit keeps a copy of this folder with a `SOURCE` file (launcher repository URL, then the full commit SHA copied from). Never edit the copy.
