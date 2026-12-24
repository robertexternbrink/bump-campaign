"""Capture Spack's effective recipe declarations for the review gate."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], text=True).strip()


def clean_head(root):
    if git(root, "status", "--porcelain", "--untracked-files=normal", "--", "repos"):
        raise ValueError("Use a clean detached checkout. Commit tentative changes locally first.")
    return git(root, "rev-parse", "--verify", "HEAD")


def package(cls, types):
    releases, development = {}, []
    for version, attrs in cls.versions.items():
        if version.isdevelop() or version.is_prerelease():
            development.append(str(version))
            continue
        releases[str(version)] = {
            "deprecated": bool(attrs.get("deprecated")),
            "preferred": bool(attrs.get("preferred")),
        }
    dependencies = [
        {"name": key, "spec": str(dep.spec), "when": str(when), "types": list(types(dep.depflag))}
        for when, group in cls.dependencies.items()
        for key, dep in group.items()
    ]
    project = getattr(cls, "pypi", None)
    return {
        "versions": releases,
        "other_versions": development,
        "project": project.partition("/")[0] if isinstance(project, str) else "",
        "variants": sorted({name for group in cls.variants.values() for name in group}),
        "provides": sorted(set(cls.provided_virtual_names())),
        "dependencies": dependencies,
    }


def snapshot(root):
    import spack.deptypes
    import spack.repo

    head = clean_head(root)
    expected = root / "repos/spack_repo/builtin/packages"
    result = {}
    repo = spack.repo.PATH
    for name in repo.all_package_names():
        cls = repo.get_pkg_class(name)
        folder = Path(cls.package_dir).resolve()
        if folder.parent != expected:
            raise ValueError(f"{name} loaded from unexpected directory {folder}")
        result[name] = dict(package(cls, spack.deptypes.flag_to_tuple), folder=folder.name)
    if not result or head != clean_head(root):
        raise ValueError("Empty or changing checkout. Discard this scan.")
    return {"head": head, "packages": result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True, help="spack-packages checkout root")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    data = snapshot(args.repo.resolve())
    with tempfile.NamedTemporaryFile("w", dir=args.output.parent, delete=False) as f:
        json.dump(data, f)
    Path(f.name).replace(args.output)
    print(f"{data['head']} {len(data['packages'])} packages")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"Review index incomplete: {error}", file=sys.stderr)
        raise SystemExit(2)
