"""Static checks on illustrative sdist metadata, with no network or builds."""

from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import python_metadata as metadata


def edge(spec, *types, when=""):
    return {"spec": spec, "types": list(types), "conditional": bool(when), "when": when}


class ReleaseMetadata(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.toml = self.root / "pyproject.toml"
        self.info = self.root / "PKG-INFO"
        self.deps = [
            edge("python@3.9:", "build", "run"),
            edge("py-setuptools@61:", "build"),
        ]
        self.source = """
[build-system]
requires = ["setuptools"]
build-backend = "setuptools.build_meta"
[project]
name = "my_library"
version = "1.2"
requires-python = ">=3.9"
"""
        self.toml.write_text(self.source)

    def verify(self, *extra):
        return metadata.check(
            self.root,
            package="py-my-library",
            version="1.2",
            dependencies=self.deps,
            project="my-library",
            variants=list(extra),
        )

    def test_setuptools_pep639_even_when_unpinned(self):
        for line in ['license = "MIT"', 'license-files = ["LICENSE"]']:
            self.toml.write_text(self.source + line)
            self.assertIn("setuptools>=77", self.verify()[0]["message"])
        self.deps.append(edge("py-setuptools@77:", "build"))
        self.assertEqual(self.verify(), [])
        self.deps.append(edge("py-setuptools@:73", "build"))
        self.assertTrue(self.verify())

    def test_other_backend_and_old_license_table(self):
        self.toml.write_text(self.source + 'license = {text = "MIT"}')
        self.assertEqual(self.verify(), [])
        self.toml.write_text(
            self.source.replace("setuptools.build_meta", "flit_core.buildapi").replace(
                "setuptools", "flit_core>=3.10,<4"
            )
            + 'license = "MIT"'
        )
        self.deps.append(edge("py-flit-core@3.9:3", "build"))
        self.assertIn("py-flit-core", self.verify()[0]["message"])
        self.deps.append(edge("py-flit-core@3.10:", "build"))
        self.assertEqual(self.verify(), [])

    def test_requires_dist_new_python_and_runtime_ceiling(self):
        self.info.write_text(
            "Name: My-Library\nVersion: 1.2.0\nRequires-Python: >=3.10\nRequires-Dist: xxhash<4\n"
        )
        self.deps.append(edge("py-xxhash", "build"))
        self.assertEqual({f["code"] for f in self.verify()}, {"python-bound", "python-dependency"})
        self.deps.extend([edge("python@3.10:", "build"), edge("py-xxhash@2:", "run")])
        self.assertIn("xxhash<4", self.verify()[0]["message"])
        self.deps.append(edge("py-xxhash@:3", "run"))
        self.assertEqual(self.verify(), [])

    def test_extras_only_for_exposed_variant(self):
        self.info.write_text('Requires-Dist: packaging==26.3; extra == "redis"\n')
        self.toml.write_text(
            self.source + '[project.optional-dependencies]\nredis = ["packaging==26.3"]'
        )
        self.assertEqual(self.verify(), [])
        self.deps.append(edge("py-packaging@26.3", "run", when="+other"))
        self.assertIn("+redis", self.verify("redis")[0]["message"])
        self.deps.append(edge("py-packaging@26.3", "run", when="@1:+redis"))
        self.assertEqual(self.verify("redis"), [])

    def test_target_markers_never_use_host_python(self):
        self.info.write_text('Requires-Dist: six; python_version < "3"\n')
        self.assertEqual(self.verify(), [])
        self.info.write_text('Requires-Dist: tomli; python_version < "3.11"\n')
        self.assertEqual(self.verify()[0]["code"], "python-marker")

    def test_stale_runtime_dep_and_wrong_release(self):
        self.toml.write_text(self.source + "dependencies = []")
        self.deps.append(edge("py-six", "run"))
        self.assertEqual(self.verify()[0]["code"], "python-stale")
        self.info.write_text("Name: different\nVersion: 2\n")
        self.assertIn("python-identity", [f["code"] for f in self.verify()])

    def test_missing_malformed_and_unsafe_input(self):
        self.toml.unlink()
        (self.root / "setup.py").write_text("raise SystemExit(1)")
        self.assertTrue(self.verify())
        self.toml.write_text("[")
        self.assertTrue(self.verify())
        self.toml.unlink()
        self.toml.symlink_to(self.root / "setup.py")
        self.assertTrue(self.verify())

    def test_build_extras_and_test_only_minimum(self):
        self.toml.write_text(self.source.replace('["setuptools"]', '["setuptools_scm[toml]>=8"]'))
        self.deps.extend(
            [
                edge("py-setuptools-scm@8:", "test"),
                edge("py-setuptools-scm+toml", "build"),
            ]
        )
        self.assertEqual(self.verify()[0]["code"], "python-bound")
        self.deps.append(edge("py-setuptools-scm@8:", "build"))
        self.assertEqual(self.verify(), [])
        self.deps.pop(-2)
        self.assertEqual(self.verify()[0]["code"], "python-requirement")

    def test_metadata_in_an_unexposed_extra_is_ignored(self):
        self.toml.write_text(
            self.source
            + """[project.optional-dependencies]
docs = ["sphinx; python_version >= '3.10'"]
"""
        )
        self.assertEqual(self.verify(), [])
        self.assertEqual(self.verify("docs")[0]["code"], "python-marker")
