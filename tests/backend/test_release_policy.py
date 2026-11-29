"""Release policy contracts and checkpoint identities; no network or inference."""
import hashlib
import json
from pathlib import Path
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[2]


class ReleasePolicyTests(unittest.TestCase):
    def setUp(self):
        self.main = json.loads((ROOT / "deployment/github-main-ruleset.json").read_text(encoding="utf-8"))
        self.tags = json.loads((ROOT / "deployment/github-checkpoint-ruleset.json").read_text(encoding="utf-8"))

    def test_main_is_protected_without_a_solo_maintainer_approval_deadlock(self):
        self.assertEqual(self.main["target"], "branch")
        self.assertEqual(self.main["enforcement"], "active")
        self.assertEqual(self.main["bypass_actors"], [])
        self.assertEqual(self.main["conditions"]["ref_name"], {"include": ["refs/heads/main"], "exclude": []})
        rules = {rule["type"]: rule for rule in self.main["rules"]}
        self.assertTrue({"deletion", "non_fast_forward", "pull_request", "required_status_checks"} <= rules.keys())
        pr = rules["pull_request"]["parameters"]
        self.assertEqual(pr["required_approving_review_count"], 0)
        self.assertFalse(pr["require_last_push_approval"])
        self.assertTrue(pr["required_review_thread_resolution"])

    def test_required_checks_match_real_workflow_jobs_and_trusted_actions_app(self):
        workflow = yaml.safe_load((ROOT / ".github/workflows/release-checks.yml").read_text(encoding="utf-8"))
        actual = {job.get("name", key) for key, job in workflow["jobs"].items()}
        checks = next(rule["parameters"] for rule in self.main["rules"] if rule["type"] == "required_status_checks")
        self.assertEqual({row["context"] for row in checks["required_status_checks"]}, actual)
        self.assertTrue(all(row["integration_id"] == 15368 for row in checks["required_status_checks"]))
        self.assertTrue(checks["strict_required_status_checks_policy"])
        self.assertFalse(checks["do_not_enforce_on_create"])

    def test_checkpoint_tags_cannot_be_updated_or_deleted_but_new_ones_can_be_created(self):
        self.assertEqual(self.tags["target"], "tag")
        self.assertEqual(self.tags["enforcement"], "active")
        self.assertEqual(self.tags["bypass_actors"], [])
        self.assertEqual(self.tags["conditions"]["ref_name"], {"include": ["refs/tags/checkpoint/*"], "exclude": []})
        self.assertEqual({rule["type"] for rule in self.tags["rules"]}, {"update", "deletion"})

    def test_recovery_model_manifest_matches_actual_checkpoint_files_without_deserialization(self):
        manifest = json.loads((ROOT / "deployment/recovery-checkpoints.json").read_text(encoding="utf-8"))
        for item in manifest["model_artifacts"]:
            with self.subTest(model=item["path"]):
                path = ROOT / item["path"]
                self.assertEqual(path.stat().st_size, item["size_bytes"])
                digest = hashlib.sha256()
                with path.open("rb") as stream:
                    for chunk in iter(lambda: stream.read(512 * 1024), b""):
                        digest.update(chunk)
                self.assertEqual(digest.hexdigest(), item["sha256"])

    def test_checkpoints_use_full_commit_ids_and_explicitly_separate_data_restoration(self):
        manifest = json.loads((ROOT / "deployment/recovery-checkpoints.json").read_text(encoding="utf-8"))
        for field in ("previous_verified_runtime", "current_verified_runtime"):
            checkpoint = manifest[field]
            self.assertRegex(checkpoint["commit"], r"^[a-f0-9]{40}$")
            self.assertTrue(checkpoint["tag"].startswith("checkpoint/"))
            self.assertTrue(checkpoint["checks"].startswith(manifest["repository"] + "/actions/runs/"))
        self.assertFalse(manifest["automatic_database_restore"])
        self.assertFalse(manifest["host_rollback_verified"])
