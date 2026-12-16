# Upstream baseline

The fork at `e3874be` includes upstream `39a33e97eeffb1eafd4c9d41c185476ffee547ae`
through squash `3b49c6f`. Compare trees directly. A merge-base comparison
replays 347 commits already imported and reports spurious add/add conflicts.

For a repeatable audit, fetch upstream and run
`git diff --ignore-space-at-eol --stat 39a33e9 e3874be`. All upstream files
are present. The AI registry fixes, native curve and playback review gates,
monster evidence checklist and slot closeout are included. The monster author
and runner differ only in example wording. Most of the apparent reverse diff
is line endings in the release packager.

Retain the fork's Linux archive modes, Proton seats and locking, viewer and
equipment ports, additional knowledge pages, public naming substitutions,
hooks and hosted workflow changes. See the squash commit for the original
integration decisions. For the next import, compare against the upstream
hash above to isolate new changes.
