"""Offline advisory fixtures covering missed releases and stranded maintenance lines."""

import importlib.util
from pathlib import Path
import unittest


script = Path(__file__).resolve().parents[1] / "scripts" / "advisory_coverage.py"
spec = importlib.util.spec_from_file_location("advisory_coverage", script)
advisory = importlib.util.module_from_spec(spec)
spec.loader.exec_module(advisory)

SOURCE = "https://example.org/project/security"


def release(deprecated=False, preferred=False):
    return {"deprecated": deprecated, "preferred": preferred}


def finding(key, affected, fixed, **extra):
    return dict(id=key, source=SOURCE, affected=affected, fixed=fixed, **extra)


class AdvisoryTests(unittest.TestCase):
    def setUp(self):
        self.versions = {"1.8": release(True), "1.9": release(), "2.0": release()}
        self.issue = finding("A", ["1.8"], ["1.9"])
        self.review = dict(checked=list(self.versions), sources=[SOURCE], advisories=[self.issue])

    def codes(self):
        return {r["code"] for r in advisory.check(self.versions, self.review)}

    def test_explicit_none_and_preexisting_deprecation(self):
        self.review["advisories"] = []
        self.assertFalse(self.codes())
        self.review["maintenance_lines"] = {"1.8.x": ["1.8"]}
        self.assertEqual(self.codes(), {"maintenance-gap"})
        self.review.pop("advisories")
        self.assertIn("advisory-evidence", self.codes())

    def test_missed_intermediate_version(self):
        self.issue.update(affected=["1.8", "1.9"], fixed=["2.0"])
        self.assertEqual(self.codes(), {"exposed-release"})
        self.versions["1.9"]["deprecated"] = True
        self.assertFalse(self.codes())

    def test_preferred_and_missing_branch_fix(self):
        self.versions["1.9"]["preferred"] = True
        self.issue.update(affected=["1.9"], fixed=["2.0"])
        self.review["maintenance_lines"] = {"1.x": ["1.8", "1.9"], "2.x": ["2.0"]}
        self.assertEqual(self.codes(), {"unsafe-preferred", "maintenance-gap", "exposed-release"})
        self.versions["1.9"] = release(True)
        self.assertEqual(self.codes(), {"maintenance-gap"})
        self.versions["1.10"] = release()
        self.review["checked"].append("1.10")
        self.issue["fixed"].append("1.10")
        self.review["maintenance_lines"]["1.x"].append("1.10")
        self.assertFalse(self.codes())

    def test_backport_only_clears_covered_advisory(self):
        self.issue.update(affected=["1.8", "1.9"], fixed=[], patched=["1.9"])
        self.assertFalse(self.codes())
        self.review["advisories"].append(finding("B", ["1.9"], ["2.0"]))
        self.assertEqual(self.codes(), {"exposed-release", "no-verified-fix"})

    def test_deprecated_fix_does_not_count(self):
        self.versions["1.9"] = release(True)
        self.assertEqual(self.codes(), {"no-verified-fix"})
        self.versions["2.0"] = release(True)
        self.assertIn("no-active-release", self.codes())

    def test_verified_eol_or_exposure_required_for_new_deprecation(self):
        self.review["newly_deprecated"] = ["1.8"]
        self.assertFalse(self.codes())
        self.review["advisories"] = []
        self.assertIn("unsupported-deprecation", self.codes())
        self.review["eol"] = {"1.8": SOURCE}
        self.assertFalse(self.codes())
        self.review["maintenance_lines"] = {"1.8.x": ["1.8"]}
        self.assertEqual(self.codes(), {"maintenance-gap"})

    def test_unresolved_or_malformed_input_fails_closed(self):
        for change in (
            dict(checked=["1.8", "2.0"]),
            dict(checked=["1.8", "1.9", "2.0", "future"]),
            dict(sources=[]),
            dict(sources=["http://example.org/"]),
            dict(unknown=["2.0"]),
            dict(advisories=[self.issue, self.issue]),
            dict(advisories=[finding("A", ["1.8"], ["2.0"], unknown=["1.9"])]),
            dict(advisories=[finding("A", ["1.8"], ["1.8"])]),
            dict(advisories=[finding("A", ["1.8"], [], patched=["1.9"])]),
            dict(advisories=[finding("A", ["1.8"], ["9.9"])]),
            dict(advisories=[{"id": "A", "affected": ["1.8"], "fixed": []}]),
            dict(maintenance_lines={"1.x": []}),
            dict(newly_deprecated=["1.9"]),
        ):
            with self.subTest(change=change):
                result = advisory.check(self.versions, dict(self.review, **change))
                self.assertEqual(result[0]["code"], "advisory-evidence")
        self.versions["1.9"]["preferred"] = "False"
        self.assertIn("advisory-evidence", self.codes())
