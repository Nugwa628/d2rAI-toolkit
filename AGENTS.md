# d2rAI-toolkit: repository instructions

This repo (d2rAI-toolkit; Python package and CLI `modkit`) is a toolkit for building Diablo II: Resurrected mods, up to full overhauls, from D2R's own files and
engine. This file is for working on the toolkit itself. For working on a mod that uses it, see the `d2r-toolkit`
skill. Target: D2R 3.3 on Windows (engine addresses for build 93847, also found by signature on other builds).
The plugin template targets D2RLoader 1.4.0-beta with PluginSDK ABI 5.

## Layout
`modkit/` (the Python toolkit), `knowledge/` (engine facts), `docs/`, `templates/`, `testing/`, `release/`,
`downloader/`, `plugin-template/`, `tools/` (including `tools/check_public.py`, the privacy scan, see rule 4),
`tests/`, `examples/showcase/` and `.agents/skills/`. What each holds is in the `d2r-toolkit` skill. `docs/` holds
testing.md, release.md, distribution.md and downloader.md, and the method in ai-workflow.md.

## Rules
1. **Never commit game files.** `d2r-data/` (the cache of extracted game files), mod projects' `out/` folders and
   anything copied from the game stay out of git. Blizzard's files are only read from the user's install.
2. **Engine facts:** when you learn something new about the engine (a limit, an address, a fix), add it to
   `knowledge/`. Mark build-specific values with the build number.
3. **Tests:** before a PR run the tests that cover your change (`py -3 -m unittest discover tests -p
   "test_<area>*.py"`); the full suite is optional and never required to open a PR. Docs-only changes need no unit
   tests unless a test reads the changed file. Also `py -3 -m modkit build examples/showcase` (0 errors) if `modkit/`
   changed, build the plugin template if `plugin-template/` changed, and run `tools.context_budget` and
   `tools.context_benchmark` (`py -3 -m`) if skills or templates changed. Then push and open the PR at once: CI and
   review run at the same time. Follow `.github/pull_request_template.md`: one topic per pull request, link the issue.
4. **Keep the repo public-clean.** No real names, e-mails, hosts, IPs or tokens; no other projects' names. Keep a
   private-words list outside the repo (`~/.d2r-modkit/private_terms.txt`, one word per line) and run
   `python tools/check_public.py` before every commit. Commit with a noreply identity.
5. **Working with agents:** one bug or feature per lane (own branch, own worktree, PR); lanes never merge; a
   separate reviewer checks each PR (at most 2 fix cycles), the orchestrator squash-merges and releases and never
   implements; duplicate issues are closed before fixing. Details:
   `docs/ai-workflow.md`.
6. **Plugins and installers:** `plugin-template/`, `downloader/` and `release/` code follows the
   `d2r-engine` skill for image guards and major.minor checks. See the plugin template's 'Item type ids' section for the item-type check.
7. **In-game checks are run by agents,** in a game slot (`testing/`, the `d2r-in-game-testing` skill), not left to
   the user. Ask the human only when a check needs one. Test characters are level 99 (experience 3520485254, 490 stat
   points, 98 skill points).
8. **Ask the human before** anything public, paid or destructive (publishing, making a repo public, force-push,
   deleting saves or branches, spending money, touching their real game install). Never ask for secrets in chat.

## Consumer guide
What the toolkit offers, where, and the craft rules a mod follows (data before code, start from vanilla, build and
validate, respect the limits, no game files in a mod, saves) are in the skill
`.agents/skills/d2r-toolkit/SKILL.md`; plugins and the game image are in `d2r-engine`. Keep it in step with this file when a rule that applies to both changes.
