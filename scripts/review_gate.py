"""Plan before editing, then check the candidate branch against reviewed evidence.

Run with the CI-pinned 'spack python'. See references/preflight.md for inputs.
No builds, API calls, branch changes or publication actions.
"""

import argparse
import ast
from collections import defaultdict
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import advisory_coverage
import python_metadata
import toolchain_inputs
from review_index import clean_head, git, snapshot

PREFIX = "repos/spack_repo/builtin/packages/"


def host_compatibility(root, names, packages):
    """Check recipe import compatibility independently of the Python in the DAG."""
    config = root / "pyproject.toml"
    if not config.is_file():
        return []
    match = re.search(r"""(?m)^requires-python\s*=\s*["']>=\s*3\.(\d+)""", config.read_text())
    if not match:
        return []
    minor = int(match[1])
    findings = []
    for name in names:
        if name not in packages:
            continue
        path = root / PREFIX / packages[name]["folder"] / "package.py"
        try:
            tree = ast.parse(path.read_text(), feature_version=(3, minor))
        except SyntaxError as exc:
            findings.append(
                dict(package=name, code="host-python", message=f"Python 3.{minor}: {exc}")
            )
            continue
        if minor < 9:
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr in {"removeprefix", "removesuffix"}
                ):
                    findings.append(
                        dict(
                            package=name,
                            code="host-python",
                            message=f"Line {node.lineno}: check {node.func.attr} on Python 3.{minor}",
                        )
                    )
    return findings


def changes(root, base, head):
    """Check branch structure and determine which providers exist at each commit."""
    if git(root, "merge-base", base, head) != base:
        raise ValueError("Rebase on the specified baseline and recheck overlap.")
    result = []
    for oid in git(root, "rev-list", "--reverse", f"{base}..{head}").splitlines():
        if len(git(root, "rev-list", "--parents", "-1", oid).split()) != 2:
            raise ValueError(f"{oid} is not a single-parent package commit")
        files = git(root, "diff", "--no-renames", "--name-only", oid + "^", oid).splitlines()
        if not files or any(not f.startswith(PREFIX) for f in files):
            raise ValueError(f"{oid} has empty or unrelated changes")
        names = {f[len(PREFIX) :].split("/")[0].lstrip("_").replace("_", "-") for f in files}
        if len(names) != 1 or names.intersection(result):
            raise ValueError(f"{oid}: keep one final commit per package")
        result.extend(names)
    if not result:
        raise ValueError("No changes to review")
    return result


def active(pkg):
    return [v for v, flags in pkg["versions"].items() if not flags["deprecated"]]


def consumers(packages, targets):
    """Include build-only, conditional, inherited and virtual edges."""
    keys = defaultdict(set)
    result = {k: defaultdict(list) for k in targets}
    for key in targets:
        keys[key].add(key)
        for virtual in packages.get(key, {}).get("provides", []):
            keys[virtual].add(key)
    for name, pkg in packages.items():
        for dep in pkg["dependencies"]:
            for key in keys.get(dep["name"], ()):
                if key != name:
                    result[key][name].append(dep)
    return result


def providers(packages):
    by_virtual = defaultdict(set)
    for name, pkg in packages.items():
        for v in pkg["provides"]:
            by_virtual[v].add(name)
    return by_virtual


def plan(packages, names):
    users = consumers(packages, names)
    return {
        name: {
            "present": name in packages,
            "stable": packages.get(name, {}).get("versions", {}),
            "development_or_prerelease": packages.get(name, {}).get("other_versions", []),
            "dependencies": packages.get(name, {}).get("dependencies", []),
            "consumers": users[name],
        }
        for name in names
    }


def scoped(pkg, target):
    """Keep unknown configuration conditions visible. Never activate them unconditionally."""
    from spack.spec import Spec

    for dep in pkg["dependencies"]:
        condition = Spec(dep["when"])
        if target.intersects(condition):
            yield dict(dep, conditional=not target.satisfies(condition))


def allowed(pkg, name, edges):
    from spack.spec import Spec

    restrictions = [Spec(e["spec"]).versions for e in edges]
    return [
        v
        for v in active(pkg)
        if all(Spec(f"{name}@={v}").versions.satisfies(r) for r in restrictions)
    ]


def availability(packages, virtuals, name, pkg, focus=None):
    """Prove obvious gaps even if a different branch or 'master' could satisfy the solver."""
    from spack.spec import Spec

    seen = set()
    for v in active(pkg):
        root = Spec(f"{name}@={v}")
        edges = list(scoped(pkg, root))
        for dep in edges:
            key = dep["name"]
            if focus and key != focus:
                continue
            if key in virtuals and key not in packages:
                if not any(active(packages[p]) for p in virtuals[key] if p in packages):
                    yield "no-stable-provider", f"{name}@{v}: no active stable provider of {key}"
                continue  # Verify virtual version mappings with concrete DAGs.
            # A deprecated alias guarded by an explicit provider selection
            # is not required for the other implementations of this virtual.
            if (
                key in packages
                and not active(packages[key])
                and any(
                    f"%{virtual}={key}" in dep["when"]
                    and any(active(packages[p]) for p in virtuals.get(virtual, ()) if p in packages)
                    for virtual in packages[key]["provides"]
                )
            ):
                continue
            # At this exact release @:2+foo and +foo can both apply.
            target = root.copy()
            if dep["conditional"]:
                target.constrain(Spec(dep["when"]))
            same = [
                d
                for d in edges
                if d["name"] == key and (not d["conditional"] or target.satisfies(Spec(d["when"])))
            ]
            signature = (key, tuple(e["spec"] for e in same), dep["when"])
            if signature in seen:
                continue
            seen.add(signature)
            if key not in packages:
                yield (
                    "absent-provider",
                    f"{name}@{v} requires missing {key} ({dep['when'] or 'always'})",
                )
            elif not allowed(packages[key], key, same):
                specs = ", ".join(e["spec"] for e in same)
                yield (
                    "no-stable-provider",
                    f"{name}@{v}: no active stable release satisfies {specs} ({dep['when'] or 'always'})",
                )


def requirement(packages, case):
    """Check a source-derived minimum or a known consumer ceiling on a specific spec."""
    from spack.spec import Spec

    target = Spec(case["spec"])
    expected = Spec(case["requires"])
    pkg = packages[target.name]
    if not target.versions.concrete or str(target.version) not in pkg["versions"]:
        raise ValueError("Use an exact retained release in a boundary case")
    edges = [e for e in scoped(pkg, target) if not e["conditional"] and e["name"] == expected.name]
    roles = set(case["types"])
    if roles - {"test"}:
        edges = [e for e in edges if set(e["types"]) - {"test"}]
    if not roles or not roles <= {role for e in edges for role in e["types"]}:
        return "missing-edge", f"{target} needs {expected} for {sorted(roles)}"
    effective = Spec(edges[0]["spec"])
    for edge in edges[1:]:
        effective.constrain(Spec(edge["spec"]))
    if not effective.satisfies(expected):
        return "weak-bound", f"{target} allows {effective}, needs {expected}"
    if expected.name in packages and not allowed(packages[expected.name], expected.name, edges):
        return "no-fallback", f"No selectable release remains for {target} with {effective}"
    return None


def audit(before, after, ordered, records):
    from spack.spec import Spec

    old_users = consumers(before, ordered)
    new_users = consumers(after, ordered)
    old_virtuals, virtuals = providers(before), providers(after)
    available_virtuals = {v: set(ps) for v, ps in old_virtuals.items()}
    prefix = dict(before)
    findings = []
    for name in ordered:

        def flag(code, message, **context):
            row = dict(package=name, code=code, message=message, **context)
            if row not in findings:
                findings.append(row)

        if name not in after:
            flag("missing-recipe", "The package is absent from the candidate")
            continue
        old = before.get(name, {"versions": {}, "dependencies": []})
        pkg = prefix[name] = after[name]
        inputs = records.get(name, {})
        releases = pkg["versions"]
        added = set(releases) - set(old["versions"])
        retired = set(active(old)) - set(active(pkg))
        removed = set(old["versions"]) - set(releases)
        changed_other = set(pkg["other_versions"]) ^ set(old.get("other_versions", []))
        if changed_other and (
            not isinstance(inputs.get("other_versions_review"), str)
            or not inputs["other_versions_review"].strip()
        ):
            flag(
                "non-release-change",
                f"Check added or removed development and prerelease versions {sorted(changed_other)}",
            )
        if removed:
            flag("removed-version", f"Restore or investigate removed releases {sorted(removed)}")
        if not active(pkg):
            flag("no-stable-root", "No active stable version in this recipe")
        if name not in before and not any(
            edge["name"] == name for deps in new_users[name].values() for edge in deps
        ):
            flag(
                "orphan", "No in-tree consumer. Include the package requiring this new dependency."
            )
        for virtual in old.get("provides", []):
            available_virtuals[virtual].discard(name)
            if not available_virtuals[virtual]:
                del available_virtuals[virtual]
        for virtual in pkg["provides"]:
            available_virtuals.setdefault(virtual, set()).add(name)
        for code, detail in availability(prefix, available_virtuals, name, pkg):
            flag(code, detail)
        for virtual in old_virtuals.keys() & {e["name"] for e in old["dependencies"]}:
            for dep in pkg["dependencies"]:
                if dep["name"] in old_virtuals[virtual] and dep not in old["dependencies"]:
                    if f"%{virtual}=" not in dep["when"] and f"^{virtual}=" not in dep["when"]:
                        flag(
                            "provider-narrowing",
                            f"Check whether {dep['spec']} excludes other {virtual} providers",
                        )
        users = set(old_users[name]) | set(new_users[name])
        if (
            releases != old["versions"]
            or name not in before
            or pkg["provides"] != old.get("provides", [])
        ):
            review = inputs.get("consumers", {})
            for user in sorted(users):
                if user in after:
                    for code, detail in availability(after, virtuals, user, after[user], name):
                        flag(code, detail)
                result = review.get(user, {})
                if (
                    not isinstance(result.get("evidence"), str)
                    or not result["evidence"].strip()
                    or result.get("outcome")
                    not in (
                        "compatible",
                        "bounded",
                        "unaffected",
                    )
                ):
                    flag(
                        "consumer-review",
                        f"Check {user} on the new provider",
                        consumer=user,
                        edges=new_users[name].get(user) or old_users[name][user],
                    )
                elif result["outcome"] == "bounded":
                    cases = result.get("cases", [])
                    if not cases:
                        flag("missing-bound", f"Supply affected specs and the ceiling for {user}")
                    for case in cases:
                        if Spec(case["spec"]).name != user or Spec(case["requires"]).name != name:
                            raise ValueError(f"Wrong consumer/provider in {user} boundary case")
                        bad = case.get("incompatible")
                        bound = Spec(case["requires"]).versions
                        if (
                            not bad
                            or bad not in active(pkg)
                            or str(bound).endswith(":")
                            or Spec(f"{name}@={bad}").versions.satisfies(bound)
                        ):
                            flag(
                                "invalid-ceiling",
                                f"{user} must exclude the incompatible {name} release",
                            )
                            continue
                        result_case = requirement(after, case)
                        if result_case:
                            flag(*result_case)
        if releases != old["versions"] or "security" in inputs:
            security = dict(inputs.get("security", {}), newly_deprecated=sorted(retired - removed))
            for finding in advisory_coverage.check(releases, security):
                flag(**finding)
        if (
            not isinstance(inputs.get("upstream"), list)
            or not inputs["upstream"]
            or not all(
                isinstance(u, str) and re.fullmatch(r"https://[^/\s]+/\S+", u)
                for u in inputs["upstream"]
            )
        ):
            flag(
                "source-review",
                "Check upstream changes, native requirements and first affected releases",
            )
        for case in inputs.get("requirements", []):
            if Spec(case["spec"]).name != name:
                raise ValueError(f"Wrong package in {name} requirement")
            failed = requirement(after, case)
            if failed:
                flag(*failed)
        materials = inputs.get("inputs", {})
        for v in sorted(added | set(materials)):
            if v not in releases:
                raise ValueError(f"Unknown release input {name}@{v}")
            release = materials.get(v, {})
            if not release.get("path"):
                flag("missing-source", f"Inspect the verified release inputs for {name}@{v}")
                continue
            root = Path(release["path"])
            if not (
                (root.is_dir() and any(root.iterdir()))
                or (root.is_file() and root.suffix.lower() == ".jar")
            ):
                raise ValueError(f"Missing source directory or JAR for {name}@{v}")
            deps = list(scoped(pkg, Spec(f"{name}@={v}")))
            if name.startswith("py-") or pkg["project"]:
                for finding in python_metadata.check(
                    root,
                    package=name,
                    version=v,
                    dependencies=deps,
                    project=pkg["project"],
                    variants=pkg["variants"],
                ):
                    flag(version=v, **finding)
            for finding in toolchain_inputs.check(root, dependencies=deps, evidence=release):
                flag(version=v, **finding)
        tested = set()
        tests = inputs.get("tests", [])
        if not isinstance(tests, list):
            raise ValueError(f"{name}: expected an array of test records")
        for test in tests:
            spec = Spec(test["spec"])
            if (
                spec.name != name
                or not spec.versions.concrete
                or str(spec.version) not in set(releases) | set(pkg["other_versions"])
            ):
                raise ValueError(f"{name}: expected an exact test spec from this recipe")
            if test.get("result") != "pass" or any(
                not isinstance(test.get(k), str) or not test[k].strip() for k in ("exercise", "log")
            ):
                flag("test-result", f"Missing or unsuccessful functional test for {spec}")
            else:
                tested.add(str(spec.version))
        untested = (added & set(active(pkg))) - tested
        if not tested or untested:
            flag(
                "test-evidence",
                "Verify boundary cases, installed artifacts and functional tests",
                versions=sorted(untested),
            )
    return findings


def regressions(packages, targets, checks):
    """Replay scoped, source-verified constraints on every active matching release."""
    from spack.spec import Spec

    findings = []
    for rule in checks:
        trigger = Spec(rule["trigger"])
        consumer = Spec(rule["consumer"])
        source = rule["source"]
        if not trigger.name or not consumer.name or not source.startswith("https://"):
            raise ValueError("Invalid recorded regression case")
        if trigger.name not in targets and consumer.name not in targets:
            continue

        def matches(which):
            return [
                Spec(f"{which.name}@={v}")
                for v in active(packages.get(which.name, {"versions": {}}))
                if Spec(f"{which.name}@={v}").versions.satisfies(which.versions)
            ]

        if not matches(trigger):
            continue
        for spec in matches(consumer):
            spec.constrain(consumer)
            result = requirement(packages, dict(rule, spec=str(spec)))
            if result:
                findings.append(
                    dict(
                        package=trigger.name,
                        consumer=consumer.name,
                        source=source,
                        code=result[0],
                        message=result[1],
                    )
                )
    return findings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--base", type=Path, required=True, help="clean base snapshot from review_index.py"
    )
    parser.add_argument(
        "--repo", type=Path, required=True, help="clean spack-packages checkout root"
    )
    parser.add_argument(
        "--plan", nargs="+", help="show obligations on the base, before any changes"
    )
    parser.add_argument(
        "--evidence", type=Path, help="local, reviewed JSON for this exact candidate"
    )
    parser.add_argument(
        "--cases", type=Path, help="trusted local JSON list of reviewed regression cases"
    )
    args = parser.parse_args()
    checks = json.loads(args.cases.read_text()) if args.cases else []
    if not isinstance(checks, list):
        parser.error("Expected a list of regression cases")
    base = json.loads(args.base.read_text())
    root = args.repo.resolve()
    head = clean_head(root)
    if not re.fullmatch("[0-9a-f]{40}", base["head"]) or not base["packages"]:
        parser.error("Incomplete baseline")
    if args.plan:
        if head != base["head"]:
            parser.error("Plan on the unchanged base")
        names = []
        preview = dict(base["packages"])
        evidence = (
            json.loads(args.evidence.read_text())
            if args.evidence
            else {"head": head, "packages": {}}
        )
        for target in args.plan:
            name, _, version = target.partition("@")
            if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", name) or (
                version and not re.fullmatch(r"[a-zA-Z0-9._-]+", version)
            ):
                parser.error("Plan with package names or package@version")
            names.append(name)
            if name in preview:
                pkg = preview[name]
                targets = set(evidence["packages"].get(name, {}).get("inputs", {}))
                if version:
                    targets.add(version)
                versions = dict(pkg["versions"])
                for v in targets:
                    versions.setdefault(v, dict(deprecated=False, preferred=False))
                preview[name] = dict(pkg, versions=versions)
        result = {
            "mode": "inventory",
            "base": head,
            "packages": plan(base["packages"], names),
            "findings": regressions(preview, names, checks),
        }
        if args.evidence:
            if evidence["head"] != head or set(evidence["packages"]) != set(names):
                parser.error("Wrong baseline or planning targets")
            result["mode"] = "preview"
            result["findings"].extend(
                audit(base["packages"], preview, list(dict.fromkeys(names)), evidence["packages"])
            )
        print(json.dumps(result, indent=2))
        return int(bool(result.get("findings")))
    ordered = changes(root, base["head"], head)
    evidence = (
        json.loads(args.evidence.read_text()) if args.evidence else {"head": head, "packages": {}}
    )
    if evidence["head"] != head or set(evidence["packages"]) - set(ordered):
        parser.error("Evidence for a different head or package set")
    current = snapshot(root)
    if current["head"] != head:
        parser.error("Checkout changed during review")
    findings = audit(base["packages"], current["packages"], ordered, evidence["packages"])
    findings.extend(regressions(current["packages"], ordered, checks))
    findings.extend(host_compatibility(root, ordered, current["packages"]))
    if clean_head(root) != head:
        parser.error("Checkout changed during checks")
    print(
        json.dumps(
            dict(base=base["head"], head=head, packages=ordered, findings=findings), indent=2
        )
    )
    return int(bool(findings))


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        print(f"Review incomplete: {type(error).__name__}: {error}", file=sys.stderr)
        raise SystemExit(2)
