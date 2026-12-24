"""Run with the CI-pinned spack python for the solver-specific tests."""

from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import review_gate as gate
import python_metadata

try:
    from spack.spec import Spec
except ImportError:
    Spec = None


def recipe(*versions, deps=(), provides=()):
    return dict(
        versions={v: dict(deprecated=False, preferred=False) for v in versions},
        dependencies=list(deps),
        provides=list(provides),
        other_versions=[],
        project="",
        variants=[],
    )


def edge(spec, when="", types=("build",)):
    return dict(name=spec.partition("@")[0], spec=spec, types=list(types), when=when)


class IndexTests(unittest.TestCase):
    def test_host_python_floor(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pyproject.toml").write_text('requires-python = ">=3.6"')
            directory = root / gate.PREFIX / "app"
            directory.mkdir(parents=True)
            (directory / "package.py").write_text('class X:\n    a = value.removeprefix("foo")')
            records = {"app": {"folder": "app"}}
            self.assertEqual(
                gate.host_compatibility(root, ["app"], records)[0]["code"], "host-python"
            )
            (root / "pyproject.toml").write_text('requires-python = ">=3.9"')
            self.assertFalse(gate.host_compatibility(root, ["app"], records))

    def test_inventory_includes_virtual_and_conditional_build_inputs(self):
        packages = {
            "impl": recipe("1", provides=["api"]),
            "consumer": recipe("7", deps=[edge("api", "+opt")]),
        }
        data = gate.plan(packages, ["impl", "typo"])
        self.assertFalse(data["typo"]["present"])
        self.assertEqual(data["impl"]["consumers"]["consumer"][0]["when"], "+opt")


@unittest.skipUnless(Spec, "Use spack python tests/test_review_gate.py")
class BranchTests(unittest.TestCase):
    def test_cross_branch_or_later_commit_is_not_a_provider(self):
        before = {"backend": recipe("5.4")}
        after = {
            "backend": recipe("5.4", "5.6"),
            "client": recipe("1", deps=[edge("backend@5.6:")]),
        }

        def codes(order):
            return {f["code"] for f in gate.audit(before, after, order, {})}

        self.assertIn("no-stable-provider", codes(["client", "backend"]))
        self.assertNotIn("no-stable-provider", codes(["backend", "client"]))
        self.assertIn("orphan", codes(["backend", "client"]))
        after["backend"]["versions"]["5.6"]["deprecated"] = True
        after["backend"]["other_versions"] = ["master"]
        self.assertIn("no-stable-provider", codes(["backend", "client"]))
        self.assertIn(
            "absent-provider",
            {f["code"] for f in gate.audit({}, {"client": after["client"]}, ["client"], {})},
        )

    def test_guarded_virtual_preserves_other_providers(self):
        before = {
            "a": recipe("1", provides=["api"]),
            "b": recipe("1", provides=["api"]),
            "app": recipe("1", deps=[edge("api", "+feature")]),
        }
        for dep, expected in [(edge("a", "+feature"), True), (edge("a", "+feature %api=a"), False)]:
            after = dict(before, app=recipe("1", deps=[edge("api", "+feature"), dep]))
            codes = {f["code"] for f in gate.audit(before, after, ["app"], {})}
            self.assertEqual("provider-narrowing" in codes, expected)

    def test_consumer_ceiling_needs_real_bound_and_available_fallback(self):
        before = {"lib": recipe("3"), "client": recipe("1", deps=[edge("lib", "+opt")])}
        after = dict(before, lib=recipe("3", "4"))
        case = {"spec": "client@=1+opt", "requires": "lib", "incompatible": "4", "types": ["build"]}
        evidence = {
            "lib": {
                "consumers": {
                    "client": {"outcome": "bounded", "evidence": "tested client", "cases": [case]}
                }
            }
        }

        def codes():
            return {f["code"] for f in gate.audit(before, after, ["lib"], evidence)}

        self.assertIn("invalid-ceiling", codes())
        case["requires"] = "lib@:3"
        self.assertIn("weak-bound", codes())
        after["client"] = recipe(
            "1", deps=[edge("lib", "+opt"), edge("lib@:3", "@:1+opt", ["test"])]
        )
        self.assertIn("weak-bound", codes())
        after["client"]["dependencies"][-1]["types"] = ["build"]
        self.assertNotIn("weak-bound", codes())
        after["lib"]["versions"]["3"]["deprecated"] = True
        self.assertIn("no-fallback", codes())

    def test_combine_only_simultaneous_conditions(self):
        deps = [edge("lib@4:", "+x"), edge("lib@:3", "@:1+x")]
        app = recipe("1", deps=deps)
        pkgs = {"lib": recipe("3", "4"), "app": app}
        self.assertTrue(list(gate.availability(pkgs, {}, "app", app)))
        deps[1]["when"] = "@:1~x"
        self.assertFalse(list(gate.availability(pkgs, {}, "app", app)))

    def test_cumulative_python_union(self):
        from packaging.specifiers import SpecifierSet
        from packaging.version import Version

        self.assertTrue(
            python_metadata._covers(["2.6:2,3.3:", "3.9:"], SpecifierSet(">=3.9"), Version)
        )

    def test_scoped_regression_replays_without_candidate_changes(self):
        packages = {
            "tool": recipe("3"),
            "client": recipe("0.2.3", "0.3", "0.4", deps=[edge("tool", "@:0.3")]),
        }
        rule = dict(
            trigger="tool@4",
            consumer="client@0.3",
            requires="tool@:3",
            types=["build"],
            source="https://example.org/review/1",
        )
        self.assertFalse(gate.regressions(packages, ["tool"], [rule]))
        packages["tool"] = recipe("3", "4.1")
        (finding,) = gate.regressions(packages, ["tool"], [rule])
        self.assertEqual(finding["code"], "weak-bound")
        self.assertIn("client@=0.3", finding["message"])
        packages["client"]["dependencies"].append(edge("tool@:3", "@0.3"))
        self.assertFalse(gate.regressions(packages, ["tool"], [rule]))

    def test_native_minimum_and_edge_types(self):
        data = {"root": recipe("2", deps=[edge("gdal@2.4:", types=["build", "link", "run"])])}
        case = dict(spec="root@=2", requires="gdal@3.6:", types=["link", "run"])
        self.assertEqual(gate.requirement(data, case)[0], "weak-bound")
        data["root"]["dependencies"].append(edge("gdal@3.6:", "@2:", ["link", "run"]))
        self.assertIsNone(gate.requirement(data, case))

    def test_stale_evidence_and_unreviewed_consumers_hold(self):
        before = {"lib": recipe("1"), "app": recipe("2", deps=[edge("lib")])}
        after = dict(before, lib=recipe("1", "2"))
        self.assertIn(
            "consumer-review", {f["code"] for f in gate.audit(before, after, ["lib"], {})}
        )
        with tempfile.TemporaryDirectory() as path:
            (Path(path) / "README").write_text("Example input")
            note = {
                "upstream": ["https://example.org/release/2"],
                "security": {
                    "sources": ["https://example.org/security"],
                    "checked": ["1", "2"],
                    "advisories": [],
                },
                "inputs": {"2": {"path": path}},
                "consumers": {"app": {"evidence": "links and runs", "outcome": "compatible"}},
                "tests": [
                    {
                        "spec": "lib@=2",
                        "result": "pass",
                        "log": "build.log",
                        "exercise": "link sample",
                    }
                ],
            }
            self.assertFalse(gate.audit(before, after, ["lib"], {"lib": note}))
            note["tests"][0]["result"] = "failed"
            self.assertIn(
                "test-result",
                {f["code"] for f in gate.audit(before, after, ["lib"], {"lib": note})},
            )


if __name__ == "__main__":
    unittest.main()
