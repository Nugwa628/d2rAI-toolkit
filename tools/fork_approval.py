"""Exit 0 only if the repository owner approved fork PR <pr> at the reviewed head commit, else non-zero.

    py -3 -I fork_approval.py <pr> --sha <reviewed head sha> --repo <owner/name> --owner <login> [--label owner-approved]

Approval is GitHub state only: the label is on the PR, the newest `labeled <label>` timeline event is by --owner, and
that event is newer than the head commit's arrival (its first check suite) and every force push. The head must still be
--sha, the commit the review read. A new push voids the approval. Any API error or missing data fails closed.

Standard library only (it calls `gh api`), so a maintainer can run it straight from the toolkit checkout before
importing a fork PR into a trusted branch. `check(repo, owner, label, pr, sha, api)` is the decision.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime

EVENT = re.compile(r"[a-z]+([_-][a-z]+)*")  # GitHub timeline event types: lower-case words joined by _ or - (cross-referenced)


def gh_api(path, items=False):
    """JSON documents from `gh api --paginate`, one per page; items=True flattens array pages into their items."""
    out = subprocess.run(["gh", "api", "--paginate", "--jq", ".[]" if items else ".", path],
                         capture_output=True, text=True, encoding="utf-8", check=True).stdout
    return [json.loads(line) for line in out.splitlines() if line.strip()]


def when(stamp):
    """A GitHub UTC timestamp; anything else raises, so the check fails closed."""
    if not isinstance(stamp, str):
        raise TypeError(f"timestamp {stamp!r} is not a string")
    return datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ")


def check(repo, owner, label, pr, sha, api=gh_api):
    """Return (ok, reason)."""
    try:
        if not (repo and owner and label):
            return False, "repo, owner and label are required"
        (pull,) = api(f"repos/{repo}/pulls/{pr}")
        head = pull["head"]["sha"]
        if not sha or sha != head:
            return False, f"head is {head}, not the reviewed {sha}"
        if label not in [lab["name"] for lab in pull["labels"]]:
            return False, f"no '{label}' label"
        events = api(f"repos/{repo}/issues/{pr}/timeline?per_page=100", items=True)
        # an unreadable record could hide a newer label change or force push: refuse rather than skip it
        if not all(isinstance(e, dict) and isinstance(e.get("event"), str) and EVENT.fullmatch(e["event"])
                   for e in events):
            return False, "timeline record without a readable event type, failing closed"
        changes = [e for e in events if e["event"] in ("labeled", "unlabeled")]
        if not all(isinstance(e.get("label"), dict) and isinstance(e["label"].get("name"), str)
                   and e["label"]["name"].strip() for e in changes):
            return False, "label change without a readable label name, failing closed"
        changes = [e for e in changes if e["label"]["name"] == label]
        if not changes:
            return False, "no labeled event"
        times = [when(e["created_at"]) for e in changes]
        last, approved = changes[-1], times[-1]
        if max(times) != approved or times.count(approved) > 1:
            return False, "label changes out of order or at the same time, failing closed"
        if last["event"] != "labeled":
            return False, f"'{label}' was removed at {last['created_at']}"
        actor = (last.get("actor") or {}).get("login")
        if actor != owner:
            return False, f"label last added by {actor!r}, not {owner}"
        pushes = [when(e["created_at"]) for e in events if e["event"] == "head_ref_force_pushed"]
        suites = []
        for page in api(f"repos/{repo}/commits/{head}/check-suites?per_page=100"):
            suites += [when(s["created_at"]) for s in page["check_suites"]]
        if not suites:
            return False, f"no check suite records when {head} was pushed"
        pushed = max([min(suites)] + pushes)
        if not approved > pushed:
            return False, f"approval at {last['created_at']} is not after the head push at {pushed}"
        return True, f"approved by {owner} at {last['created_at']} for head {head}"
    except (subprocess.CalledProcessError, OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        return False, f"API error, failing closed: {e}"


def main(argv=None, api=gh_api):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("pr", type=int)
    p.add_argument("--sha", required=True, help="the head commit the review read; must still be the PR head")
    p.add_argument("--repo", required=True, help="owner/name of the repository the PR targets")
    p.add_argument("--owner", required=True, help="the only login whose label counts as approval")
    p.add_argument("--label", default="owner-approved")
    a = p.parse_args(argv)
    ok, reason = check(a.repo, a.owner, a.label, a.pr, a.sha, api)
    print(("APPROVED: " if ok else "NOT APPROVED: ") + reason)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
