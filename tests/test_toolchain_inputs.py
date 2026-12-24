"""Exercise release inputs without Java, Cargo, Spack or network access."""

import importlib.util
from pathlib import Path
import struct
import tempfile
import unittest
import zipfile


script = Path(__file__).resolve().parents[1] / "scripts" / "toolchain_inputs.py"
spec = importlib.util.spec_from_file_location("toolchain_inputs", script)
tools = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tools)


def dep(spec, role="build", conditional=False):
    return {"spec": spec, "types": [role], "conditional": conditional}


class Inputs(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_java(self):
        path = self.root / "tool.jar"
        with zipfile.ZipFile(path, "w") as jar:
            for name, major in [
                ("Main", 55),
                ("module-info", 60),
                ("META-INF/versions/21/Foo", 65),
            ]:
                jar.writestr(name + ".class", struct.pack(">IHH", 0xCAFEBABE, 0, major))
        for deps in [
            [dep("java@8.0:", "run")],
            [dep("java@11:")],
            [dep("java@11:", "run", True)],
        ]:
            (finding,) = tools.check(path, dependencies=deps, evidence={})
            self.assertIn("java@11:", finding["message"])
        self.assertFalse(tools.check(path, dependencies=[dep("java@11:", "run")], evidence={}))
        path.write_bytes(b"not a jar")
        self.assertEqual(
            tools.check(path, dependencies=[], evidence={})[0]["code"],
            "toolchain-evidence",
        )

    def test_target_graph(self):
        (self.root / "Cargo.toml").write_text('[package]\nname="app"\nrust-version="1.85"')
        lock = self.root / "Cargo.lock"
        names = ["app", "build", "nested", "unused", "test"]
        lock.write_text("".join(f'[[package]]\nname="{p}"\nversion="1"\n' for p in names))
        edges = {
            "app": [("build", "build"), ("test", "dev")],
            "build": [("nested", None)],
        }
        nodes = [
            {
                "id": p,
                "deps": [{"pkg": q, "dep_kinds": [{"kind": k}]} for q, k in edges.get(p, [])],
            }
            for p in names
        ]
        packages = [
            dict(id=p, name=p, version="1", rust_version=v)
            for p, v in zip(names, ["1.85", None, "1.88", "1.95", "1.93"])
        ]
        data = {"packages": packages, "resolve": {"root": "app", "nodes": nodes}}
        cargo = {"cargo": {"target": "x86_64-unknown-linux-gnu", "metadata": data}}
        weak, strong = dep("rust@1.85:"), dep("rust@1.88:")
        (finding,) = tools.check(self.root, dependencies=[weak], evidence=cargo)
        self.assertIn("nested 1", finding["message"])
        self.assertIn("rust@1.88:", finding["message"])
        self.assertFalse(tools.check(self.root, dependencies=[weak, strong], evidence=cargo))
        lock.write_text(lock.read_text().replace("nested", "changed"))
        self.assertEqual(
            tools.check(self.root, dependencies=[strong], evidence=cargo)[0]["code"],
            "toolchain-evidence",
        )

    def test_root_alone_is_incomplete(self):
        (self.root / "Cargo.toml").write_text('[package]\nname="app"\nrust-version="1.90"')
        got = tools.check(self.root, dependencies=[dep("rust@1.85:")], evidence={})
        self.assertEqual({i["code"] for i in got}, {"toolchain-floor", "toolchain-evidence"})
