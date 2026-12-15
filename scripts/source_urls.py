"""Compare Spack's source URLs without fetching archives or editing recipes.

Run `spack python scripts/source_urls.py PACKAGE [VERSION ...]` before and
after a change. All declared versions are included, even with extra targets.
Exit 1 on resolution errors or results that depend on the bound spec.
"""

import argparse
import json
from pathlib import Path

import spack.repo
from spack.package_base import for_package_version
from spack.spec import Spec
from spack.version import Version


def resolve(cls, version, spec):
    # for_package_version temporarily rebinds the spec, which would mask a
    # hook reading self.spec instead of the version argument. Call both APIs.
    try:
        pkg = cls(Spec(spec))
        return {
            "direct": pkg.url_for_version(version),
            "urls": list(dict.fromkeys(pkg.all_urls_for_version(version))),
        }
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}


def check(cls, version, other):
    bound = f"{cls.name}@={version}"
    try:
        fetcher = for_package_version(cls(Spec(bound)), version)
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}
    if fetcher.url_attr != "url":
        return {"strategy": fetcher.url_attr or "bundle"}

    states = {
        "matching": resolve(cls, version, bound),
        "unbound": resolve(cls, version, cls.name),
        "different": resolve(cls, version, f"{cls.name}@={other}"),
    }
    result = {
        "strategy": "url",
        "fetch_url": fetcher.url,
        "other_version": str(other),
        **states,
    }
    if any(state != states["matching"] for state in states.values()):
        result["mismatch"] = True
    if any("error" in state for state in states.values()):
        result["error"] = "URL resolution failed"
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package")
    parser.add_argument("versions", nargs="*", type=Version)
    parser.add_argument("--expect-dir", type=Path, help="Expected directory containing package.py")
    args = parser.parse_args()
    repo = spack.repo.PATH
    if args.expect_dir:
        actual = Path(repo.filename_for_package_name(args.package)).resolve()
        if actual != (args.expect_dir / "package.py").resolve():
            parser.error(f"unexpected recipe: {actual}")
    cls = repo.get_pkg_class(args.package)
    versions = sorted(set(cls.versions).union(args.versions))
    releases = [v for v in versions if not v.isdevelop()]
    # Prefer opposite ends of the release history to cross URL changes.
    # An unregistered spec is sufficient for a single-version package.
    alternatives = releases[:1] + releases[-1:] + [Version("0"), Version("1")]
    results = {}
    for version in versions:
        other = next(v for v in alternatives if v != version)
        results[str(version)] = check(cls, version, other)
    print(json.dumps({"package": args.package, "versions": results}, indent=2))
    return int(any("error" in row or row.get("mismatch") for row in results.values()))


if __name__ == "__main__":
    raise SystemExit(main())
