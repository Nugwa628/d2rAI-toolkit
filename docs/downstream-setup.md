# Downstream setup

Minimal setup for a mod project that uses the toolkit. Pick what you need from the capability table; skip the rest.
Machine-specific values (paths, accounts) live in local, untracked config, never in tracked scripts.

## By contribution capability

| You want to | You need | Where it is explained |
|---|---|---|
| Read the project, edit data and docs | git, Python 3.12+ | the project's own README |
| Run the clean-checkout tests | the steps under "Clean-checkout validation" below | this page |
| Build and install the mod | the toolkit checkout, a D2R install, CascLib | [toolkit-finder.md](toolkit-finder.md) (finding the toolkit, also from worktrees) |
| Run in-game checks | game slots, loader | [testing.md](testing.md); slot config in [`testing/README.md`](../testing/README.md) and `testing/testing.example.toml` |
| Hosted CI instead of local checks | workflow templates | [`templates/workflows/README.md`](../templates/workflows/README.md), example in [`examples/hosted-mod`](../examples/hosted-mod) |
| Release | release tooling | [release.md](release.md) |

## Local configuration

Keep local values in files that git ignores, copied from a tracked example whose values are placeholders:

```toml
# local.toml (ignored); copy from local.example.toml
game_dir = "<path to your D2R install>"   # or set the D2R_DIR environment variable
toolkit  = "<path to your toolkit checkout>"
```

Rules: tracked examples hold `<placeholders>` or environment variables, never your own paths; scripts read the value
from config, an environment variable or a path relative to the repository. Slot and cache config is in `testing/testing.example.toml` (see `testing/README.md`). To check all of this
for your capability, and set up the toolkit pin and submodules, run [`tools/doctor.py`](doctor.md).

## Clean-checkout validation

Do this in a fresh clone (or a new worktree), with nothing from your own machine:

```
git clone <repo> check && cd check
py -3 -m unittest discover tests
py -3 <toolkit>/tools/check_public.py --portability --no-history
```

The first command proves the tests need nothing outside the checkout. The second is the privacy and portability scan.

## Privacy and portability scan

[`tools/check_public.py`](../tools/check_public.py) already catches e-mails, IPs, `C:\Users\<name>` paths, keys and your
private words (see the README, "Keeping your repo clean"). `--portability` adds one opt-in rule:

- Flags fixed drive paths (`D:\tools\x`, `E:/games/d2r`) in scripts and config: `.py .ps1 .sh .bat .cmd .toml .json
  .yml .yaml .cmake .ini .cfg .cpp .h`.
- Comments in scripts are scanned too (stricter on purpose). Does not flag Markdown and text docs, URLs, `<placeholder>`, `%VAR%`, `$VAR`, `{var}` forms.
- A line that really needs a literal drive path (a test fixture, a documented default) carries `portability: ok (<reason>)` (a non-empty reason is required) in a
  comment. Whole files or one pattern go in [`check_public.allow`](../check_public.allow); keep that list short and
  explain each entry. Private-word hits can never be allowed.
- Off by default so existing projects do not break. Turn it on in the project's CI step or hook once its backlog is
  clean: `py -3 <toolkit>/tools/check_public.py --portability`.

## Hosted and trusted validation

- Hosted (a public CI runner): only the clean-checkout tests and the scans above; no game files, no secrets, no
  self-hosted runner for untrusted pull requests.
- Trusted (your own machine or runner): builds against a real install, game checks and releases. Run them only on
  branches of people you trust.

## Troubleshooting

| Symptom | Fix |
|---|---|
| Tests pass on your machine, fail in a clean clone | something reads an untracked file or a fixed path; run the scan with `--portability` and read each hit |
| `machine-path` hit in a legitimate example | add `portability: ok (<reason>)` to the line, or one narrow `check_public.allow` entry |
| Scan says "no private terms file" | create `~/.d2r-modkit/private_terms.txt` or set `D2RAI_PRIVATE_TERMS`; generic checks still ran |
| Toolkit not found from a worktree | see [toolkit-finder.md](toolkit-finder.md) |
