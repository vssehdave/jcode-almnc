#!/usr/bin/env python3
"""Preview publication safety and workflow regression tests, no network writes."""
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import preview_release as preview

ROOT = Path(__file__).resolve().parents[1]
SHA = "a" * 40
TAG = "v1.0.0-preview.12"


class PreviewPublicationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        for name in preview.ASSETS:
            (self.directory / name).write_bytes(b"test binary archive")
        self.calls = []
        self.stale = False
        self.incomplete = False
        self.existing = False
        self.corrupt_asset = None
        self.changed_tag = False

    def fake_gh(self, *args):
        self.calls.append(args)
        if args[0] == "api":
            if "--slurp" in args:
                return json.dumps([[{"ref": f"refs/tags/{TAG}"}]] if self.existing else [[]])
            if "-X" not in args:
                return json.dumps({"object": {"sha": "b" * 40 if self.changed_tag else SHA}})
            return "{}"
        if args[:2] == ("release", "view"):
            paths = list(self.directory.iterdir())
            assets = [{"name": p.name, "size": p.stat().st_size, "state": "uploaded"} for p in paths]
            if self.incomplete:
                assets.pop()
            if self.corrupt_asset == "size":
                assets[0]["size"] += 1
            elif self.corrupt_asset == "state":
                assets[0]["state"] = "new"
            elif self.corrupt_asset == "duplicate":
                assets[-1] = assets[0]
            return json.dumps({"isDraft": True, "isPrerelease": True, "assets": assets})
        return ""

    def head(self, repository, sha):
        self.calls.append(("head", repository, sha))
        if self.stale and sum(call[0] == "head" for call in self.calls) == 2:
            raise ValueError("master advanced")

    def publish(self, ci_error=None, pinned=False):
        with (patch.object(preview, "gh", side_effect=self.fake_gh),
              patch.object(preview, "require_head", side_effect=self.head),
              patch.object(preview, "change_notes", return_value="## What changed\n\nTest change\n\n"),
              patch.object(preview, "authorize", side_effect=ci_error) as authorize):
            preview.publish(preview.REPOSITORY, SHA, TAG, self.directory, pinned=pinned)
        authorize.assert_called_once_with(preview.REPOSITORY, SHA, timeout=0, preview=True)

    def test_complete_assets_publish_only_as_nonlatest_prerelease(self):
        self.publish()
        create = next(call for call in self.calls if call[:2] == ("release", "create"))
        self.assertIn("--draft", create)
        self.assertIn("--prerelease", create)
        self.assertIn("--latest=false", create)
        self.assertIn("--verify-tag", create)
        notes = create[create.index("--notes") + 1]
        self.assertLess(notes.index("## What changed"), notes.index("## First-time preview setup"))
        for instruction in ("Existing stable versions do not support", "SHA256SUMS",
                            "extract the entire archive", "full path", "update --channel preview",
                            "update --channel stable", "v1.0.0"):
            self.assertIn(instruction, notes)
        self.assertEqual(self.calls[-2], ("head", preview.REPOSITORY, SHA))
        self.assertEqual(self.calls[-1][:3], ("release", "edit", TAG))
        self.assertIn("--latest=false", self.calls[-1])
        self.assertIn("--prerelease", self.calls[-1])
        self.assertIn("--draft=false", self.calls[-1])
        checksums = (self.directory / "SHA256SUMS").read_text().splitlines()
        self.assertEqual(len(checksums), len(preview.ASSETS))
        self.assertTrue(all(len(line.split()[0]) == 64 for line in checksums))
        self.assertFalse(any("workflow" in call for call in self.calls))

    def test_missing_or_empty_asset_never_creates_tag(self):
        for mode in ("missing", "empty", "extra"):
            with self.subTest(mode=mode):
                asset = self.directory / preview.ASSETS[0]
                if mode == "missing":
                    asset.unlink()
                elif mode == "empty":
                    asset.write_bytes(b"")
                else:
                    asset.write_bytes(b"binary")
                    (self.directory / "unexpected.exe").write_bytes(b"binary")
                with self.assertRaises(ValueError):
                    self.publish()
                self.assertEqual(self.calls, [])

    def test_failed_ci_never_creates_tag(self):
        with self.assertRaisesRegex(RuntimeError, "failed CI"):
            self.publish(RuntimeError("failed CI"))
        self.assertEqual(self.calls, [])

    def test_stale_head_leaves_draft_unpublished(self):
        self.stale = True
        with self.assertRaisesRegex(ValueError, "master advanced"):
            self.publish()
        self.assertFalse(any(call[:2] == ("release", "edit") for call in self.calls))

    def test_incomplete_remote_assets_leave_draft_unpublished(self):
        self.incomplete = True
        with self.assertRaisesRegex(ValueError, "incomplete"):
            self.publish()
        self.assertFalse(any(call[:2] == ("release", "edit") for call in self.calls))

    def test_mutated_tag_leaves_draft_unpublished(self):
        self.changed_tag = True
        with self.assertRaisesRegex(ValueError, "tag changed"):
            self.publish()
        self.assertFalse(any(call[:2] == ("release", "edit") for call in self.calls))

    def test_wrong_remote_size_state_or_duplicate_is_rejected(self):
        for corruption in ("size", "state", "duplicate"):
            with self.subTest(corruption=corruption):
                self.corrupt_asset = corruption
                with self.assertRaisesRegex(ValueError, "incomplete"):
                    self.publish()
                self.assertFalse(any(call[:2] == ("release", "edit") for call in self.calls))
                (self.directory / "SHA256SUMS").unlink()

    def test_existing_tag_is_never_overwritten(self):
        self.existing = True
        with self.assertRaisesRegex(ValueError, "already exists"):
            self.publish()
        self.assertFalse(any("POST" in call for call in self.calls))

    def test_only_canonical_repository_preview_tag_and_full_sha(self):
        for repo, sha, tag in (("fork/jcode", SHA, TAG), (preview.REPOSITORY, "abc", TAG),
                               (preview.REPOSITORY, SHA, "v1.0.0"),
                               (preview.REPOSITORY, SHA, "v1.0.0-preview.0"),
                               (preview.REPOSITORY, SHA, "v1.0.0-preview.1;evil")):
            with self.subTest(repo=repo, sha=sha, tag=tag), self.assertRaises(ValueError):
                preview.validate(repo, sha, tag)

    def test_stable_v1_tag_stops_preview_without_confusing_preview_tags(self):
        for refs, stopped in ((["refs/tags/v1.0.0"], True),
                              (["refs/tags/v1.0.0-preview.3"], False), ([], False)):
            response = [[{"ref": ref} for ref in refs]]
            with self.subTest(refs=refs), patch.object(preview, "gh", return_value=json.dumps(response)):
                if stopped:
                    with self.assertRaisesRegex(ValueError, "preview publishing has ended"):
                        preview.require_preview_window(preview.REPOSITORY)
                else:
                    preview.require_preview_window(preview.REPOSITORY)

    def test_v1_sunset_during_staging_leaves_draft_unpublished(self):
        with (patch.object(preview, "require_preview_window",
                           side_effect=[None, ValueError("preview publishing has ended")]),
              self.assertRaisesRegex(ValueError, "preview publishing has ended")):
            self.publish()
        self.assertFalse(any(call[:2] == ("release", "edit") for call in self.calls))

    def test_stable_v1_tag_before_build_prevents_any_publication(self):
        with (patch.object(preview, "require_preview_window",
                           side_effect=ValueError("preview publishing has ended")),
              self.assertRaisesRegex(ValueError, "preview publishing has ended")):
            self.publish()
        self.assertEqual(self.calls, [])

    def test_head_mismatch_fails_closed(self):
        with patch.object(preview, "api", return_value={"object": {"sha": "b" * 40}}):
            with self.assertRaisesRegex(ValueError, "master advanced"):
                preview.require_head(preview.REPOSITORY, SHA)


class PinnedPreviewTests(PreviewPublicationTests):
    def setUp(self):
        super().setUp()
        self.heads = ["b" * 40, "c" * 40]
        self.bases = [SHA, SHA]
        environment = patch.dict(os.environ, {"GITHUB_EVENT_NAME": "workflow_dispatch",
                                              "GITHUB_REF": "refs/heads/master",
                                              "GITHUB_SHA": SHA})
        environment.start()
        self.addCleanup(environment.stop)

    def fake_gh(self, *args):
        if args == ("api", f"repos/{preview.REPOSITORY}/git/ref/heads/master"):
            self.calls.append(args)
            return json.dumps({"object": {"sha": self.heads.pop(0)}})
        if args[0] == "api" and "/compare/" in args[1]:
            self.calls.append(args)
            return json.dumps({"merge_base_commit": {"sha": self.bases.pop(0)}})
        return super().fake_gh(*args)

    def test_pinned_ancestral_snapshot_publishes_and_rechecks_latest_master(self):
        self.publish(pinned=True)
        comparisons = [call for call in self.calls if call[0] == "api" and "/compare/" in call[1]]
        self.assertEqual(comparisons, [
            ("api", f"repos/{preview.REPOSITORY}/compare/{SHA}...{'b' * 40}"),
            ("api", f"repos/{preview.REPOSITORY}/compare/{SHA}...{'c' * 40}")])
        self.assertEqual(self.calls[-2], comparisons[-1])
        self.assertEqual(self.calls[-1][:2], ("release", "edit"))
        self.assertFalse(any(call[0] == "head" for call in self.calls))

    def test_pinned_identical_master_needs_no_comparison(self):
        self.heads = [SHA, SHA]
        self.publish(pinned=True)
        self.assertFalse(any("/compare/" in call[1] for call in self.calls if call[0] == "api"))

    def test_pinned_invalid_event_ref_or_sha_never_writes(self):
        for key, value in (("GITHUB_EVENT_NAME", "push"),
                           ("GITHUB_EVENT_NAME", "pull_request"),
                           ("GITHUB_EVENT_NAME", ""),
                           ("GITHUB_REF", "refs/heads/feature"),
                           ("GITHUB_REF", "refs/tags/v1.0.0"),
                           ("GITHUB_SHA", "b" * 40)):
            with self.subTest(key=key, value=value), patch.dict(os.environ, {key: value}):
                with self.assertRaisesRegex(ValueError, "manual master dispatch"):
                    self.publish(pinned=True)
                self.assertFalse(any("POST" in call or call[0] == "release" for call in self.calls))

    def test_pinned_nonancestor_never_creates_tag(self):
        self.bases = ["d" * 40]
        with self.assertRaisesRegex(ValueError, "not an ancestor"):
            self.publish(pinned=True)
        self.assertFalse(any("POST" in call or call[0] == "release" for call in self.calls))

    def test_pinned_lost_ancestry_during_staging_never_publishes(self):
        self.bases = [SHA, "d" * 40]
        with self.assertRaisesRegex(ValueError, "not an ancestor"):
            self.publish(pinned=True)
        self.assertTrue(any(call[:2] == ("release", "create") for call in self.calls))
        self.assertFalse(any(call[:2] == ("release", "edit") for call in self.calls))

    def test_pinned_malformed_comparison_fails_closed(self):
        for response in ({}, {"merge_base_commit": {}}, {"merge_base_commit": {"sha": ""}}):
            with self.subTest(response=response), patch.object(
                    preview, "api", side_effect=[{"object": {"sha": "b" * 40}}, response]):
                with self.assertRaisesRegex(ValueError, "not an ancestor"):
                    preview.require_snapshot(preview.REPOSITORY, SHA, pinned=True)

    def test_pinned_keeps_asset_tag_and_stable_window_gates(self):
        for mode in ("incomplete", "changed_tag", "existing", "stable"):
            with self.subTest(mode=mode):
                self.heads = ["b" * 40, "c" * 40]
                self.bases = [SHA, SHA]
                self.calls = []
                for attribute in ("incomplete", "changed_tag", "existing"):
                    setattr(self, attribute, attribute == mode)
                with patch.object(preview, "require_preview_window",
                                  side_effect=ValueError("stable window ended") if mode == "stable" else None):
                    with self.assertRaises(ValueError):
                        self.publish(pinned=True)
                self.assertFalse(any(call[:2] == ("release", "edit") for call in self.calls))
                checksum = self.directory / "SHA256SUMS"
                if checksum.exists():
                    checksum.unlink()

    def test_pinned_failed_exact_sha_ci_never_creates_tag(self):
        with self.assertRaisesRegex(RuntimeError, "failed CI"):
            self.publish(RuntimeError("failed CI"), pinned=True)
        self.assertEqual(self.calls, [])

    def test_cli_forwards_pinned_to_both_actions(self):
        for action in ("check-head", "publish"):
            with (self.subTest(action=action),
                  patch.object(sys, "argv", ["preview_release.py", action, "--repo", preview.REPOSITORY,
                                             "--sha", SHA, "--tag", TAG, "--pinned"]),
                  patch.object(preview, "require_preview_window"),
                  patch.object(preview, "require_snapshot") as snapshot,
                  patch.object(preview, "publish") as publish):
                preview.main()
                if action == "check-head":
                    snapshot.assert_called_once_with(preview.REPOSITORY, SHA, True)
                else:
                    publish.assert_called_once_with(preview.REPOSITORY, SHA, TAG, "dist", pinned=True)


class PreviewChangeNotesTests(unittest.TestCase):
    def notes(self, releases, pages):
        with patch.object(preview, "gh", side_effect=[json.dumps(releases), json.dumps(pages)]) as gh:
            result = preview.change_notes(preview.REPOSITORY, SHA, TAG, gh)
        return result, gh.call_args_list[-1].args[-1]

    def commit(self, char, title):
        return {"sha": char * 40, "commit": {"message": title}}

    def test_first_preview_compares_latest_published_stable(self):
        notes, endpoint = self.notes([[{"tag_name": "v0.99.1", "published_at": "2026-10-22"},
                                      {"tag_name": "v0.98.0", "published_at": "2026-10-01"}]],
                                    [{"total_commits": 3, "commits": [
                                        self.commit("b", "feat: Add cloud handoff"),
                                        self.commit("c", "Fix readiness race"),
                                        self.commit("d", "Document migration")]}])
        self.assertIn("v0.99.1..." + SHA, endpoint)
        self.assertIn("3 commits since **v0.99.1**: 1 feature/addition commits, 1 fixes", notes)
        self.assertIn("**Highlights from commit titles**", notes)
        self.assertIn("- feat: Add cloud handoff", notes)
        self.assertIn("- Fix readiness race", notes)
        self.assertIn("Add cloud handoff", notes)
        self.assertIn("Fix readiness race", notes)

    def test_numeric_previous_preview_excludes_drafts_current_and_future(self):
        releases = [[{"tag_name": tag, "prerelease": True, "draft": draft}
                     for tag, draft in [("v1.0.0-preview.9", False),
                                        ("v1.0.0-preview.10", False),
                                        ("v1.0.0-preview.11", True),
                                        (TAG, False), ("v1.0.0-preview.13", False)]]]
        notes, endpoint = self.notes(releases, [{"total_commits": 0, "commits": []}])
        self.assertIn("preview.10...", endpoint)
        self.assertIn("No source changes", notes)

    def test_paginated_commits_preserved_and_titles_escaped(self):
        commit = self.commit("b", "Fix <script> [link](bad)\nNot a subject")
        notes, _ = self.notes([[{"tag_name": "v0.99.1"}]],
                              [{"total_commits": 2, "commits": [commit]},
                               {"commits": [commit, self.commit("c", "Add tests")]}])
        self.assertEqual(notes.count("bbbbbbbb]"), 1)
        self.assertIn("Add tests", notes)
        self.assertNotIn("<script>", notes)
        self.assertNotIn("Not a subject", notes)

    def test_large_change_list_is_bounded_and_links_omitted_commits(self):
        commits = [{"sha": f"{index:040x}", "commit": {"message": "Fix " + "x" * 500}}
                   for index in range(200)]
        notes, _ = self.notes([[{"tag_name": "v0.99.1"}]],
                              [{"total_commits": 200, "commits": commits}])
        self.assertLess(len(notes), 56000)
        self.assertIn("more commits in the [full comparison]", notes)
        self.assertLess(notes.index("000000c7)"), notes.index("000000c6)"))

    def test_missing_baseline_or_incomplete_comparison_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "baseline"):
            self.notes([[]], [])
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            self.notes([[{"tag_name": "v0.99.1"}]],
                       [{"total_commits": 1, "commits": []}])


class PreviewWorkflowTests(unittest.TestCase):
    def test_workflow_is_opt_in_debounced_exact_sha_and_nonrecursive(self):
        workflow = (ROOT / ".github/workflows/preview.yml").read_text()
        triggers = workflow.split("on:\n", 1)[1].split("concurrency:", 1)[0]
        self.assertIn("branches: [master]", triggers)
        self.assertIn("  workflow_dispatch:\n", triggers)
        self.assertIn("    inputs:\n      expedite:", triggers)
        self.assertIn("        type: boolean\n        default: false", triggers)
        self.assertIn("github.ref == 'refs/heads/master'", workflow)
        self.assertNotIn("tags:", triggers)
        self.assertNotIn("workflow_run:", triggers)
        self.assertNotIn("release:", triggers)
        self.assertIn("cancel-in-progress: ${{ github.event_name == 'push' }}", workflow)
        self.assertIn("group: v1-preview-${{ github.event_name == 'workflow_dispatch' && inputs.expedite && 'pinned' || 'master' }}", workflow)
        self.assertIn("JCODE_PREVIEW_PINNED: ${{ github.event_name == 'workflow_dispatch' && inputs.expedite && 'true' || 'false' }}", workflow)
        self.assertIn("if: env.JCODE_PREVIEW_PINNED != 'true'\n        run: sleep 900", workflow)
        self.assertEqual(workflow.count('if [ "$JCODE_PREVIEW_PINNED" = true ]; then set -- --pinned; fi'), 2)
        for action in ("check-head", "publish"):
            command = next(line for line in workflow.splitlines()
                           if f"preview_release.py {action}" in line)
            self.assertIn('"$@"', command)
            self.assertIn('--sha "$GITHUB_SHA"', command)
        self.assertIn("vars.JCODE_V1_PREVIEW_ENABLED != 'false'", workflow)
        self.assertLess(workflow.index("run: sleep 900"), workflow.index("check_release_ci.py"))
        self.assertIn('check_release_ci.py "$GITHUB_SHA"', workflow)
        self.assertIn('JCODE_BUILD_SEMVER: v1.0.0-preview.${{ github.run_number }}', workflow)
        self.assertEqual(workflow.count('ref: ${{ github.sha }}'), 3)
        self.assertIn('grep -F "$JCODE_BUILD_SEMVER"', workflow)
        self.assertIn('CARGO_PROFILE_RELEASE_OPT_LEVEL: "3"', workflow)
        self.assertIn('CARGO_INCREMENTAL: "0"', workflow)
        self.assertNotIn('continue-on-error:', workflow)
        for forbidden in ('quick-release', 'npm ', 'brew ', 'DEPLOY_KEY', 'latest.json', 'push origin', 'secrets.PAT'):
            self.assertNotIn(forbidden, workflow)
        # Only publication writes contents, no PAT capable of recursive tag jobs.
        self.assertEqual(workflow.count('contents: write'), 1)
        self.assertIn('GH_TOKEN: ${{ github.token }}', workflow)
        self.assertIn('needs: publish', workflow)
        self.assertIn('gh workflow run discord-release.yml', workflow)
        self.assertNotIn('gh workflow run release.yml', workflow)

    def test_windows_build_uses_native_shell_and_propagates_failure(self):
        workflow = (ROOT / ".github/workflows/preview.yml").read_text()
        windows = workflow.split(
            "      - name: Build Windows preview with MSVC environment\n", 1)[1]
        windows = windows.split("      - name:", 1)[0]
        self.assertIn("shell: pwsh", windows)
        self.assertIn("$extraArgs = @()", windows)
        self.assertIn("$env:EXTRA_ARGS -split '\\s+'", windows)
        self.assertIn("--target $env:TARGET -p jcode --bin jcode @extraArgs", windows)
        self.assertIn("if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }", windows)

    def test_stable_pipeline_excludes_preview_at_trigger_and_job(self):
        workflow = (ROOT / ".github/workflows/release.yml").read_text()
        self.assertIn("- '!v*-preview.*'", workflow)
        self.assertIn("!contains(inputs.tag || github.ref_name, '-preview.')", workflow)

    def test_ci_runs_preview_tests(self):
        self.assertIn('python3 scripts/test_preview_release.py',
                      (ROOT / '.github/workflows/ci.yml').read_text())

    def test_main_push_ci_is_sha_isolated_but_pr_checks_remain_latest(self):
        workflow = (ROOT / '.github/workflows/ci.yml').read_text()
        concurrency = workflow.split('concurrency:\n', 1)[1].split('\nenv:', 1)[0]
        self.assertIn("group: ci-${{ github.workflow }}-${{ github.ref }}-", concurrency)
        self.assertIn("github.event_name == 'push' && "
                      "(github.ref == 'refs/heads/master' || github.ref == 'refs/heads/main') "
                      "&& github.sha || 'latest'", concurrency)
        self.assertIn('cancel-in-progress: true', concurrency)


if __name__ == "__main__":
    unittest.main()
