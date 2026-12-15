"""Offline GitLab selection and real local Git graph checks."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import gitlab_base as ci  # noqa: E402


def pipeline(letter, status, second=0):
    return dict(
        sha=letter * 40,
        ref="develop",
        status=status,
        updated_at=f"2026-01-01T10:00:{second:02}Z",
    )


class PipelineSelection(unittest.TestCase):
    def test_completed_includes_failure(self):
        for state in ("success", "failed"):
            rows = [
                pipeline("a", "running"),
                pipeline("b", "canceled"),
                pipeline("c", "skipped"),
                pipeline("d", state),
                pipeline("e", "success"),
            ]
            self.assertEqual(ci.tested_develop(rows), "d" * 40)

    def test_retry_replaces_previous_result(self):
        rows = [
            pipeline("a", "failed"),
            pipeline("b", "success"),
            pipeline("a", "running", 2),
        ]
        self.assertEqual(ci.tested_develop(rows), "b" * 40)
        rows.append(pipeline("a", "success", 3))
        self.assertEqual(ci.tested_develop(rows), "a" * 40)

    def test_no_fallback(self):
        for data in (
            [],
            [pipeline("a", "pending")],
            [pipeline("x", "success")],
            [dict(pipeline("a", "success"), ref="other")],
            {"error": "unavailable"},
        ):
            with self.assertRaises(ValueError):
                ci.tested_develop(data)


class Candidate(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)
        self.git("init", "--quiet", "--initial-branch=develop")
        self.git("config", "user.name", "Reviewer")
        self.git("config", "user.email", "reviewer@example.org")
        self.tested = self.commit("README")
        self.mirror = self.commit("other")
        self.tip = self.commit("unrelated")
        self.git("switch", "--quiet", "--detach", self.tested)
        self.file = "repos/spack_repo/builtin/packages/py_example/package.py"

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.repo), *args], text=True).strip()

    def commit(self, path):
        target = self.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(path)
        self.git("add", path)
        self.git("commit", "--quiet", "--no-gpg-sign", "-m", path)
        return self.git("rev-parse", "HEAD")

    def test_correct_base_and_package(self):
        ci.verify_history(self.repo, self.tested, self.mirror, self.tip)
        oid = self.commit(self.file)
        ci.verify_head(self.repo, oid, "py-example", self.tested, self.tip)
        with self.assertRaises(ValueError):
            ci.verify_head(self.repo, oid, "other", self.tested, self.tip)
        with self.assertRaises(ValueError):
            ci.verify_history(self.repo, self.tested, oid, self.tip)
        with self.assertRaises(ValueError):
            ci.verify_head(self.repo, oid, "py-example", self.tested, oid)

    def test_stacked_or_unrelated(self):
        first = self.commit("unrelated-file")
        head = self.commit(self.file)
        for oid in (first, head):
            with self.assertRaises(ValueError):
                ci.verify_head(self.repo, oid, "py-example", self.tested, self.tip)

    def test_package_moved_on_github(self):
        oid = self.commit(self.file)
        self.git("switch", "--quiet", "develop")
        moved = self.commit(self.file)
        with self.assertRaisesRegex(ValueError, "changed on GitHub"):
            ci.verify_head(self.repo, oid, "py-example", self.tested, moved)
