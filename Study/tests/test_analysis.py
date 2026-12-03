"""Regression checks for evidence-gated study reporting."""

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import analysis


class AnalysisTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.manifests = self.root / "manifests"
        self.results = self.root / "results"
        self.manifests.mkdir()
        self.key = "0001-owner--test"
        self.commit = "a" * 40
        self.manifest = {
            "key": self.key, "repository": "owner/test", "commit": self.commit,
            "eligibility": {"status": "eligible"},
            "ci": {
                "workflow_files": [".github/workflows/test.yml"],
                "asan": {"status": "configured", "reviewed": True, "evidence": []},
                "ubsan": {"status": "configured", "evidence": [{"build": ["build"], "test": "ctest"}]},
            },
        }
        (self.manifests / f"{self.key}.json").write_text(json.dumps(self.manifest))
        self.result_path = self.results / self.key / "result.json"
        self.result_path.parent.mkdir(parents=True)
        self.output = self.root / "report"

    def collect(self, **result):
        if result:
            self.result_path.write_text(json.dumps({"repository": "owner/test", "commit": self.commit,
                                                   "manifest": self.manifest, **result}))
        return analysis.collect(self.key, self.manifests, self.results, self.output)

    def test_ci_requires_trace_and_run_identity(self):
        row, _ = self.collect(state="finished", commit="b" * 40)
        self.assertEqual(row["run_state"], "identity_mismatch")
        self.assertEqual(row["asan_ci"], "uncertain")
        self.assertEqual(row["ubsan_ci"], "configured")

    def test_ci_review_requires_matching_commit(self):
        path = self.root / "ci-review.json"
        review = {"key": self.key, "commit": "b" * 40, "sanitizers": ["asan"], "status": "configured",
                  "reason": "Pinned build and test path", "evidence": [".github/workflows/test.yml:5-10"]}
        path.write_text(json.dumps([review]))
        row, _ = analysis.collect(self.key, self.manifests, self.results, self.output, analysis.load_ci_reviews(path))
        self.assertEqual(row["asan_ci"], "uncertain")
        review["commit"] = self.commit
        path.write_text(json.dumps([review]))
        row, _ = analysis.collect(self.key, self.manifests, self.results, self.output, analysis.load_ci_reviews(path))
        self.assertEqual(row["asan_ci"], "configured")
        self.assertTrue(row["asan_ci_reviewed"])

    def test_controller_failure_with_no_run_is_visible(self):
        self.result_path.with_name("controller.json").write_text('{"state": "failed"}')
        row, _ = self.collect()
        self.assertEqual(row["run_state"], "orchestration_failed")

    def test_superseded_setup_is_excluded(self):
        self.collect(state="finished", settings={"image_digest": "old"})
        row, _ = analysis.collect(self.key, self.manifests, self.results, self.output, image_digest="new")
        self.assertEqual(row["run_state"], "configuration_changed")

    def test_unavailable_source_is_distinct_from_execution_progress(self):
        row, groups = self.collect()
        cohort = {"target": 1, "complete": False, "assessed_through_rank": 2,
                  "decision_counts": {"unavailable": 1}, "unresolved_before_cutoff": ["0001-owner--other"]}
        summary = analysis.summarize(cohort, [row], groups, analysis.reconcile(groups, {}, {}, {}))
        report = analysis.render_report(summary)
        self.assertIn("source at rank 1 was unavailable", report)
        self.assertIn("0 of 1 admitted repositories have a recorded run outcome", report)
        self.assertNotIn("cohort audit is in progress", report)

    def test_reach_and_confirmation_require_comparable_ctest_evidence(self):
        run = {"status": "passed", "counts": {"complete": True, "passed": 1, "failed": 0}}
        observed = {"signature": "one", "kind": "ubsan", "category": "example"}
        clean = {**observed, "signature": "other"}
        arm = {"status": "passed", "instrumentation": {"verified": True}, "inventory": {"tests": 1},
               "normalized_inventory": [{"name": "unit"}], "runs": [run] * 3}
        instrumented = {**arm, "status": "failed", "runs": [{**run, "diagnostics": [observed]}, run, run]}
        instrumented["confirmation"] = {**instrumented, "runs": [{**run, "diagnostics": [clean]}],
                                         "matching_signatures": ["one"]}
        empty = {**arm, "runs": [{"counts": {"failed": 0, "skipped": 1}}]}
        modes = {"baseline": arm, "asan": empty, "ubsan": instrumented}
        row, groups = self.collect(state="finished", modes=modes)
        self.assertTrue(row["baseline_passed"])
        self.assertFalse(row["asan_executed"])
        self.assertTrue(row["ubsan_executed"])
        self.assertFalse(groups[0]["confirmed"])
        instrumented["confirmation"]["runs"][0]["diagnostics"] = [observed]
        _, groups = self.collect(state="finished", modes=modes)
        self.assertTrue(groups[0]["confirmed"])
        self.assertEqual(groups[0]["initial_runs"], [1])
        arm["fetched_git_revisions"] = {"component-src": "a" * 40}
        instrumented["fetched_git_revisions"] = {"component-src": "b" * 40}
        row, groups = self.collect(state="finished", modes=modes)
        self.assertFalse(row["ubsan_executed"])
        self.assertTrue(row["dependency_deviation"])
        self.assertFalse(groups)

    def test_single_review_cannot_supply_the_unintended_count(self):
        group = {"group_id": "one"}
        review = {"one": {"reviewer": "Researcher A", "classification": "unintended"}}
        agreement = analysis.reconcile([group], review, {}, {})
        self.assertEqual(agreement["paired"], 0)
        self.assertEqual(group["classification"], "pending_review")
        other = {"one": {"reviewer": "Researcher B", "classification": "unintended"}}
        agreement = analysis.reconcile([group], review, other, {})
        self.assertEqual(agreement["agreed"], 1)
        self.assertEqual(group["classification"], "unintended")
        other["one"]["classification"] = "documented"
        agreement = analysis.reconcile([group], review, other, {})
        self.assertTrue(agreement["recoding_needed"])
        self.assertEqual(group["classification"], "pending_review")

    def test_unresolved_bound_does_not_count_a_repository_twice(self):
        first, _ = self.collect(state="finished")
        second = {**first, "repository": "owner/other"}
        sites = {"confirmed": True, "kind": "ubsan", "category": "example"}
        groups = [
            {**sites, "repository": first["repository"], "classification": "unintended"},
            {**sites, "repository": first["repository"], "classification": "unresolved"},
            {**sites, "repository": second["repository"], "classification": "unresolved"},
        ]
        for group in groups:
            group["initial_runs"] = [1, 2, 3]
        summary = analysis.summarize({}, [first, second], groups, {})
        self.assertEqual(summary["rq2"]["repositories_with_unintended"], 1)
        self.assertEqual(summary["rq2"]["repositories_unresolved_only"], 1)
        self.assertEqual(first["confirmed_unresolved_groups"], 1)


if __name__ == "__main__":
    unittest.main()
