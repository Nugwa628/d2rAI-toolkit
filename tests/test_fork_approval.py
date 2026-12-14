"""tools/fork_approval.py: fork content is trusted only with the owner's own label, added after the reviewed head arrived."""
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import fork_approval  # noqa: E402
from fork_approval import gh_api, main  # noqa: E402

REPO, OWNER, LABEL = "maintainer/mod", "maintainer", "owner-approved"
HEAD = "a" * 40
PUSHED = "2026-12-01T10:00:00Z"


def check(pr, sha, api):
    return fork_approval.check(REPO, OWNER, LABEL, pr, sha, api)


def labeled(actor, at, event="labeled"):
    return {"event": event, "created_at": at, "actor": {"login": actor}, "label": {"name": LABEL}}


def fake(timeline, labels=(LABEL,), suites=(PUSHED,)):
    """Recorded API answers in the shape `gh api --paginate` gives them."""
    def api(path, items=False):
        if path == f"repos/{REPO}/pulls/7":
            return [{"head": {"sha": HEAD}, "labels": [{"name": n} for n in labels]}]
        if path.startswith(f"repos/{REPO}/issues/7/timeline"):
            return [{"event": "committed", "sha": HEAD}] + timeline
        if path.startswith(f"repos/{REPO}/commits/{HEAD}/check-suites"):
            return [{"total_count": len(suites), "check_suites": [{"created_at": t} for t in suites]}]
        raise AssertionError(path)
    return api


APPROVED = [labeled(OWNER, "2026-12-01T11:00:00Z")]


class OwnerApproval(unittest.TestCase):
    def test_approved_reviewed_commit(self):
        ok, why = check(7, HEAD, fake(APPROVED))
        self.assertTrue(ok, why)

    def test_non_owner_approval(self):
        self.assertFalse(check(7, HEAD, fake([labeled("contributor", "2026-12-01T11:00:00Z")]))[0])

    def test_removed_and_readded_by_someone_else(self):
        timeline = APPROVED + [labeled("contributor", "2026-12-01T11:05:00Z", "unlabeled"),
                               labeled("contributor", "2026-12-01T11:06:00Z")]
        self.assertFalse(check(7, HEAD, fake(timeline))[0])

    def test_unapproved(self):
        self.assertFalse(check(7, HEAD, fake([], labels=()))[0])
        self.assertFalse(check(7, HEAD, fake(APPROVED, labels=()))[0])  # label removed
        self.assertFalse(check(7, HEAD, fake([]))[0])  # label without a labeled event

    def test_stale_approval_before_push(self):
        self.assertFalse(check(7, HEAD, fake([labeled(OWNER, "2026-12-01T09:00:00Z")]))[0])

    def test_stale_approval_before_force_push(self):
        timeline = APPROVED + [{"event": "head_ref_force_pushed", "created_at": "2026-12-01T12:00:00Z",
                                "actor": {"login": "x"}}]
        self.assertFalse(check(7, HEAD, fake(timeline))[0])

    def test_head_moved_since_review(self):
        # owner approved head A; the author moves the PR to B whose first check suite predates the approval and no
        # force-push event exists: only the --sha pin catches it
        ok, why = check(7, "b" * 40, fake(APPROVED))
        self.assertFalse(ok)
        self.assertIn("not the reviewed", why)

    def test_no_check_suite_fails_closed(self):
        self.assertFalse(check(7, HEAD, fake(APPROVED, suites=()))[0])

    def test_api_error_fails_closed(self):
        def api(path, items=False):
            raise subprocess.CalledProcessError(1, ["gh", "api", path])
        ok, why = check(7, HEAD, api)
        self.assertFalse(ok)
        self.assertIn("failing closed", why)

    def test_malformed_answers_fail_closed(self):
        self.assertFalse(check(7, HEAD, lambda path, items=False: [])[0])
        ok, why = check(7, HEAD, fake(["oops"] + APPROVED))
        self.assertFalse(ok)
        self.assertIn("failing closed", why)

    def test_record_without_its_type_fails_closed(self):
        # an untyped record could be a newer label or force push: refuse rather than skip it
        for record in ({"created_at": "2026-12-01T12:00:00Z", "actor": {"login": "x"}}, {"event": None}):
            ok, _ = check(7, HEAD, fake(APPROVED + [record]))
            self.assertFalse(ok, record)
        self.assertFalse(check(7, HEAD, fake([{"event": "labeled", "created_at": "2026-12-01T11:00:00Z",
                                               "actor": {"login": OWNER}}]))[0])  # labeled without its label

    def test_documented_event_types_pass(self):
        # GitHub's timeline event types use _ and - (#430): other records beside a valid approval change nothing
        for kind in ("cross-referenced", "line-commented", "commit-commented", "committed", "head_ref_deleted",
                     "review_requested", "convert_to_draft", "ready_for_review", "mentioned", "subscribed"):
            record = {"event": kind, "created_at": "2026-12-01T12:00:00Z"}
            ok, why = check(7, HEAD, fake(APPROVED + [record]))
            self.assertTrue(ok, f"{kind}: {why}")

    def test_unreadable_event_type_fails_closed(self):
        for kind in ("", " ", "\t", " labeled", "labeled ", "Labeled", "unlabeled\n", 7, ["labeled"],
                     "-labeled", "labeled-", "cross--referenced", "cross-_referenced", "cross referenced"):
            record = {"event": kind, "created_at": "2026-12-01T12:00:00Z", "label": {"name": LABEL}}
            ok, why = check(7, HEAD, fake(APPROVED + [record]))
            self.assertFalse(ok, repr(kind))
            self.assertIn("failing closed", why)

    def test_unreadable_label_name_fails_closed(self):
        # a later label change we cannot read could be the approval's removal
        for kind in ("labeled", "unlabeled"):
            for lab in (None, {}, {"name": None}, {"name": ""}, {"name": "  "}, {"name": 7}, "owner-approved"):
                record = {"event": kind, "created_at": "2026-12-01T12:00:00Z", "actor": {"login": OWNER}, "label": lab}
                ok, why = check(7, HEAD, fake(APPROVED + [record]))
                self.assertFalse(ok, (kind, lab))
                self.assertIn("failing closed", why)
            ok, _ = check(7, HEAD, fake(APPROVED + [{"event": kind, "created_at": "2026-12-01T12:00:00Z"}]))
            self.assertFalse(ok, kind)

    def test_revocation_in_the_timeline(self):
        # the PR read still shows the label, the later timeline read already shows its removal
        for actor in (OWNER, "contributor"):
            ok, why = check(7, HEAD, fake(APPROVED + [labeled(actor, "2026-12-01T12:00:00Z", "unlabeled")]))
            self.assertFalse(ok, actor)
            self.assertIn("was removed", why)
        # other labels' changes do not matter
        other = {"event": "unlabeled", "created_at": "2026-12-01T12:00:00Z", "label": {"name": "bug"}}
        self.assertTrue(check(7, HEAD, fake(APPROVED + [other]))[0])

    def test_label_changes_out_of_order_fail_closed(self):
        removed_later = labeled(OWNER, "2026-12-01T12:00:00Z", "unlabeled")
        self.assertFalse(check(7, HEAD, fake([removed_later] + APPROVED))[0])  # listed first, happened last
        same_time = labeled(OWNER, "2026-12-01T11:00:00Z", "unlabeled")
        self.assertFalse(check(7, HEAD, fake([same_time] + APPROVED))[0])

    def test_bad_timestamps_fail_closed(self):
        for stamp in ("", "yesterday", "2026-12-01", "2026-12-01T11:00:00+05:00", None, 1764586800):
            self.assertFalse(check(7, HEAD, fake(APPROVED, suites=(stamp,)))[0], f"suite {stamp!r}")
            self.assertFalse(check(7, HEAD, fake([labeled(OWNER, stamp)]))[0], f"label {stamp!r}")
            self.assertFalse(check(7, HEAD, fake(APPROVED + [labeled(OWNER, stamp, "unlabeled")]))[0], f"unlabel {stamp!r}")
            push = {"event": "head_ref_force_pushed", "created_at": stamp}
            self.assertFalse(check(7, HEAD, fake(APPROVED + [push]))[0], f"force push {stamp!r}")
        self.assertFalse(check(7, HEAD, fake(APPROVED + [{"event": "head_ref_force_pushed"}]))[0])
        self.assertFalse(check(7, HEAD, fake(APPROVED, suites=(PUSHED, "")))[0])  # one bad suite among good ones

    def test_policy_is_required(self):
        for repo, owner, label in (("", OWNER, LABEL), (REPO, "", LABEL), (REPO, OWNER, "")):
            self.assertFalse(fork_approval.check(repo, owner, label, 7, HEAD, fake(APPROVED))[0])

    def test_owner_is_caller_config(self):
        self.assertFalse(fork_approval.check(REPO, "someone-else", LABEL, 7, HEAD, fake(APPROVED))[0])


class Cli(unittest.TestCase):
    def run_main(self, argv):
        with mock.patch("sys.stdout"):
            return main(argv, fake(APPROVED))

    def test_exit_codes(self):
        base = ["7", "--repo", REPO, "--owner", OWNER]
        self.assertEqual(0, self.run_main(base + ["--sha", HEAD]))
        self.assertEqual(1, self.run_main(base + ["--sha", "b" * 40]))
        self.assertEqual(1, self.run_main(["7", "--repo", REPO, "--owner", "contributor", "--sha", HEAD]))

    def test_sha_repo_and_owner_are_required(self):
        for argv in (["7", "--repo", REPO, "--owner", OWNER], ["7", "--sha", HEAD, "--owner", OWNER],
                     ["7", "--sha", HEAD, "--repo", REPO]):
            with self.assertRaises(SystemExit), mock.patch("sys.stderr"):
                self.run_main(argv)


class GhApi(unittest.TestCase):
    def test_multi_page_timeline_flattens(self):
        # two pages of array items, as `gh api --paginate --jq .[]` prints them
        pages = "\n".join(['{"event":"committed"}', '{"event":"labeled","label":{"name":"x"}}', '{"event":"committed"}'])
        done = subprocess.CompletedProcess([], 0, stdout=pages)
        with mock.patch("fork_approval.subprocess.run", return_value=done) as run:
            events = gh_api("repos/o/r/issues/7/timeline", items=True)
        self.assertEqual(3, len(events))
        self.assertEqual(".[]", run.call_args.args[0][4])
        self.assertIn("--paginate", run.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
