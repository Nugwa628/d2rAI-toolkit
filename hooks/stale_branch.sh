#!/bin/sh
# SessionStart hook of the d2r-toolkit plugin: warn when the checkout's HEAD does not contain origin/<dev>, where <dev>
# is the project's development branch ([project].default_branch in the repo's .d2r-project.toml, else main). When <dev>
# is not main, it also warns on a checkout of main itself or a HEAD built on origin/main commits <dev> lacks: ordinary
# work branches from <dev>, main takes only release and hotfix promotions (hotfix/* branches are exempt).
# Warning only: always exits 0, prints nothing when the folder is not a git repo, there is no origin/<dev>, or HEAD is
# current. Fast: the fetch is capped at 5 seconds (when `timeout` exists) and never prompts. D2R_STALE_NO_FETCH=1
# skips the fetch.
git rev-parse --git-dir >/dev/null 2>&1 || exit 0
dev=main
top=$(git rev-parse --show-toplevel 2>/dev/null)
if [ -f "$top/.d2r-project.toml" ]; then
    # shortcut: the first default_branch line in the file, not a TOML parse; [project] is the only table that has one
    v=$(sed -n 's/^[[:space:]]*default_branch[[:space:]]*=[[:space:]]*"\([^"]*\)".*/\1/p' "$top/.d2r-project.toml" | head -n 1)
    [ -n "$v" ] && git check-ref-format --branch "$v" >/dev/null 2>&1 && dev=$v
fi
if [ -z "$D2R_STALE_NO_FETCH" ]; then
    export GIT_TERMINAL_PROMPT=0 GCM_INTERACTIVE=never GIT_ASKPASS=echo SSH_ASKPASS=echo
    export GIT_SSH_COMMAND="${GIT_SSH_COMMAND:-ssh} -o BatchMode=yes"
    refs="$dev"
    [ "$dev" != main ] && refs="$dev main"
    if command -v timeout >/dev/null 2>&1; then
        timeout 5 git -c credential.interactive=false fetch -q --no-auto-gc --no-auto-maintenance origin $refs >/dev/null 2>&1 </dev/null
    else
        git -c credential.interactive=false fetch -q --no-auto-gc --no-auto-maintenance origin $refs >/dev/null 2>&1 </dev/null
    fi
fi
git rev-parse --verify -q "origin/$dev" >/dev/null 2>&1 || exit 0
if [ "$dev" != main ]; then
    cur=$(git branch --show-current 2>/dev/null)
    if [ "$cur" = main ]; then
        echo "WARNING: this checkout is on main; ordinary work branches from origin/$dev (main takes only release and hotfix promotions)."
        exit 0
    fi
    # hotfix/* branches from main on purpose
    if [ "${cur#hotfix/}" = "$cur" ] && git rev-parse --verify -q origin/main >/dev/null 2>&1 && git merge-base --is-ancestor origin/main HEAD >/dev/null 2>&1 \
        && ! git merge-base --is-ancestor origin/main "origin/$dev" >/dev/null 2>&1; then
        echo "WARNING: this checkout's HEAD $(git rev-parse --short HEAD) is built on origin/main, not origin/$dev. Branch ordinary work from origin/$dev."
        exit 0
    fi
fi
git merge-base --is-ancestor "origin/$dev" HEAD >/dev/null 2>&1 && exit 0
echo "WARNING: this checkout's HEAD $(git rev-parse --short HEAD) does not contain origin/$dev $(git rev-parse --short "origin/$dev"). Branch from or merge origin/$dev before building, installing a slot or opening a PR."
exit 0
