"""List direct consumers to check for a breaking change.

Run with the CI-pinned Spack and the intended builtin repository enabled.
Conditional and virtual edges are candidates. They do not prove breakage.
"""

import argparse
import json
from collections import defaultdict
from pathlib import Path


def inventory(repo, packages, flag_to_tuple):
    targets = defaultdict(set)
    result = {}
    for name in sorted(set(packages)):
        provider = repo.get_pkg_class(name)
        virtuals = sorted(set(provider.provided_virtual_names()))
        result[name] = {
            "recipe": str(provider.package_dir),
            "virtuals": virtuals,
            "consumers": {},
        }
        for key in [name, *virtuals]:
            targets[key].add(name)

    # Read effective directives, including mixins and inherited dependencies.
    # Abort on any load error so an incomplete scan cannot look clean.
    for name in repo.all_package_names():
        cls = repo.get_pkg_class(name)
        for when, dependencies in cls.dependencies.items():
            for key in sorted(targets.keys() & dependencies.keys()):
                dep = dependencies[key]
                for provider in targets[key]:
                    consumers = result[provider]["consumers"]
                    if name not in consumers:
                        consumers[name] = {
                            "versions": [str(v) for v in sorted(cls.versions)],
                            "edges": [],
                        }
                    consumers[name]["edges"].append(
                        {
                            "via": key,
                            "spec": str(dep.spec),
                            "when": str(when) or None,
                            "types": list(flag_to_tuple(dep.depflag)),
                        }
                    )
    return result


def main():
    import spack.deptypes
    import spack.repo

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packages", nargs="+", help="Concrete package names without versions")
    parser.add_argument("--expect-repo", type=Path, help="Expected builtin repository directory")
    args = parser.parse_args()
    repo = spack.repo.PATH
    if args.expect_repo:
        expected = (args.expect_repo / "packages").resolve()
        for name in args.packages:
            actual = Path(repo.filename_for_package_name(name)).resolve()
            if actual.parent.parent != expected:
                parser.error(f"unexpected recipe for {name}: {actual}")
    print(json.dumps(inventory(repo, args.packages, spack.deptypes.flag_to_tuple), sort_keys=True))


if __name__ == "__main__":
    main()
