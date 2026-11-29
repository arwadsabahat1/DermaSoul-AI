"""Audit coverage must include CPU wheels, indirect dependencies and active extras."""
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "security"))
import resolve_runtime as audit


class DependencyAuditTests(unittest.TestCase):
    def test_official_cpu_builds_are_checked_against_their_public_release(self):
        self.assertEqual(audit.advisory_version("torch", "2.13.0+cpu"), "2.13.0")
        self.assertEqual(audit.advisory_version("torchvision", "0.28.0+cpu"), "0.28.0")
        self.assertEqual(audit.advisory_version("requests", "2.33.0"), "2.33.0")

    def test_unknown_local_builds_block_the_audit_instead_of_disappearing(self):
        for name, version in (("torch", "2.13.0+custom"), ("other", "1.0+cpu")):
            with self.subTest(name=name), self.assertRaises(RuntimeError):
                audit.advisory_version(name, version)

    def graph(self, leaf_version):
        return {"root": SimpleNamespace(version="1.0", requires=["extra>=2; extra == 'pki'",
                            "unused; sys_platform == 'unsupported'"]),
                "extra": SimpleNamespace(version="2.0", requires=["leaf>=3"]),
                "leaf": SimpleNamespace(version=leaf_version, requires=[])}

    def test_indirect_dependencies_and_active_extras_are_included(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "requirements.txt"
            path.write_text("root[pki]==1.0\n")
            with mock.patch.object(audit, "distribution", side_effect=self.graph("3.0").__getitem__):
                self.assertEqual(audit.resolve(path), {"root": "1.0", "extra": "2.0", "leaf": "3.0"})

    def test_an_incompatible_indirect_dependency_blocks_verification(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "requirements.txt"
            path.write_text("root[pki]==1.0\n")
            with mock.patch.object(audit, "distribution", side_effect=self.graph("2.0").__getitem__):
                with self.assertRaisesRegex(RuntimeError, "Dependency mismatch"):
                    audit.resolve(path)
