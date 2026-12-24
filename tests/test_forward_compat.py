"""Exercise the consumer inventory without loading Spack or accessing GitHub."""

import importlib.util
import unittest
from pathlib import Path
from types import SimpleNamespace

script = Path(__file__).resolve().parents[1] / "scripts" / "forward_compat.py"
spec = importlib.util.spec_from_file_location("forward_compat", script)
compat = importlib.util.module_from_spec(spec)
spec.loader.exec_module(compat)


def package(name, dependencies=None, virtuals=()):
    return SimpleNamespace(
        dependencies=dependencies or {},
        package_dir=name,
        provided_virtual_names=lambda: virtuals,
        versions=["1.2", "1.1"],
    )


class ConsumerTests(unittest.TestCase):
    def setUp(self):
        packages = {
            "py-flit": package("py-flit"),
            "mpich": package("mpich", virtuals=["mpi"]),
            "other-mpi": package("other-mpi", virtuals=["mpi"]),
            "no-consumers": package("no-consumers"),
            "app": package(
                "app",
                {
                    "": {"py-flit": SimpleNamespace(spec="py-flit@2:", depflag=("build",))},
                    "@:1.1": {"py-flit": SimpleNamespace(spec="py-flit@:3", depflag=("build",))},
                    "+mpi": {"mpi": SimpleNamespace(spec="mpi", depflag=("link", "run"))},
                },
            ),
            "unrelated": package(
                "unrelated",
                {"": {"py-flit-core": SimpleNamespace(spec="py-flit-core", depflag=("build",))}},
            ),
        }
        self.repo = SimpleNamespace(
            get_pkg_class=packages.__getitem__, all_package_names=packages.keys
        )

    def test_keep_separate_conditions_and_avoid_prefix_matches(self):
        result = compat.inventory(self.repo, ["py-flit", "no-consumers"], tuple)
        self.assertEqual(result["no-consumers"]["consumers"], {})
        consumers = result["py-flit"]["consumers"]
        self.assertEqual(set(consumers), {"app"})
        self.assertEqual(consumers["app"]["versions"], ["1.1", "1.2"])
        self.assertEqual(
            consumers["app"]["edges"],
            [
                {
                    "spec": "py-flit@2:",
                    "via": "py-flit",
                    "types": ["build"],
                    "when": None,
                },
                {
                    "spec": "py-flit@:3",
                    "via": "py-flit",
                    "types": ["build"],
                    "when": "@:1.1",
                },
            ],
        )

    def test_virtual_edges_are_candidates_for_each_provider(self):
        result = compat.inventory(self.repo, ["mpich", "other-mpi"], tuple)
        for provider in result.values():
            self.assertEqual(provider["virtuals"], ["mpi"])
            self.assertEqual(
                provider["consumers"]["app"]["edges"],
                [
                    {
                        "via": "mpi",
                        "spec": "mpi",
                        "types": ["link", "run"],
                        "when": "+mpi",
                    }
                ],
            )

    def test_incomplete_inventory_fails(self):
        self.repo.all_package_names = lambda: ["app", "broken"]
        with self.assertRaises(KeyError):
            compat.inventory(self.repo, ["py-flit"], tuple)
