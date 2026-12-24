"""Offline checks for one unpacked Python release. Never import or build the project.

Pass the sdist root, verified PyPI distribution name (or an empty string), Spack
package and release, declared variant names and release-scoped dependencies.
Each dependency has spec, types, conditional and when. A conditional edge still
has a variant, platform or other condition after matching the package version.
Run once per release, including retained versions on either side of a changed
bound. A finding requires a correction or independent evidence. No inference
about native libraries, removed APIs or dynamically generated metadata is made.
"""

from email import policy
from email.parser import BytesHeaderParser
from importlib import import_module
from pathlib import Path
import re


def _module(*names):
    for name in names:
        try:
            return import_module(name)
        except ImportError:
            pass
    raise ValueError(f"Install {names[0]} to inspect Python release metadata")


def _read(root, name):
    path = root / name
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError(f"Expected a regular {name} file")
    if not path.exists():
        return None
    if path.stat().st_size > 8 * 1024 * 1024:
        raise ValueError(f"Oversized {name}")
    return path.read_bytes()


def _normalized(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def _end(text, version):
    """Exclusive endpoint after a numeric Spack prefix, e.g. 3.9 -> 3.10."""
    parts = text.split(".")
    return version(".".join(parts[:-1] + [str(int(parts[-1]) + 1)]))


def _covers(ranges, requirements, version):
    """Intersect cumulative Spack bounds. Leave unions and exotic pins for review."""
    if any("," in (s or "") for s in ranges):
        # Use the same intersection as the solver for disjoint release lines.
        try:
            from spack.spec import Spec
        except ImportError:
            return False
        combined = Spec("dep")
        for span in filter(None, ranges):
            combined.constrain(Spec("dep@" + span))
        return all(_covers([str(part)], requirements, version) for part in combined.versions)
    low = high = exact = None
    for span in ranges:
        if not span:
            continue
        if not re.fullmatch(r"=?[0-9.]+|[0-9.]*:[0-9.]*", span):
            return False
        if span.startswith("="):
            pin = version(span[1:])
            if exact is not None and exact != pin:
                return False
            exact = pin
            continue
        start, sep, end = span.partition(":")
        if not sep:
            end = start
        if start:
            low = max(low or version(start), version(start))
        if end:
            high = min(high or _end(end, version), _end(end, version))
    if exact is not None:
        return (
            (low is None or exact >= low)
            and (high is None or exact < high)
            and exact in requirements
        )
    if high is not None and low is not None and high <= low:
        return False
    for req in requirements:
        op = req.operator
        text = req.version.removesuffix(".*")
        if not re.fullmatch(r"[0-9.]+", text):
            return False
        v = version(text)
        if op in (">=", ">", "~=", "==") and (low is None or low not in req):
            return False
        if op in ("<", "<=") and (high is None or high > v):
            return False
        if op in ("~=", "=="):
            # Spack dependency pins normally allow custom suffixes.
            prefix = text.rsplit(".", 1)[0] if op == "~=" else text
            if high is None or high > _end(prefix, version):
                return False
        if op == "!=" and not (
            (high is not None and high <= v) or (low and low >= _end(text, version))
        ):
            return False
        if op == "===":
            return False
    return True


def check(
    directory: Path, *, package: str, version: str, dependencies: list, project: str, variants=()
) -> list:
    """Return structured review holds. Resolve no marker against the host interpreter."""
    findings = []

    def hold(code, message):
        note = dict(code=code, message=message)
        if note not in findings:
            findings.append(note)

    try:
        reqmod = _module("packaging.requirements", "pip._vendor.packaging.requirements")
        Version = import_module(reqmod.__package__ + ".version").Version
        raw = _read(directory, "pyproject.toml")
        info = _read(directory, "PKG-INFO")
        data = {}
        if raw is not None:
            data = _module("tomllib", "tomli", "spack.vendor.tomli", "pip._vendor.tomli").loads(
                raw.decode("utf-8")
            )
        meta = BytesHeaderParser(policy=policy.default).parsebytes(info or b"")
        src, build = data.get("project", {}), data.get("build-system", {})
        target = _normalized(project or package.removeprefix("py-"))
        if not (src.get("name") or meta.get("Name")):
            hold("python-identity", "No distribution name in pyproject.toml or PKG-INFO")
        for name in (src.get("name"), meta.get("Name")):
            if name and _normalized(name) != target:
                hold("python-identity", f"Distribution {name} does not match {target}")
        if not (src.get("version") or meta.get("Version")):
            hold("python-identity", "Verify the version of this unversioned distribution")
        for value in (src.get("version"), meta.get("Version")):
            if value and Version(value) != Version(version):
                hold("python-identity", f"Metadata version {value} does not match {version}")
        if not build.get("requires"):
            hold("python-backend", "Verify implicit or missing build-system.requires")
        if not src and not meta.get("Name"):
            hold("python-metadata", "Missing static Python runtime metadata")
        for key in ("dependencies", "requires-python", "optional-dependencies"):
            if key in src.get("dynamic", []):
                hold("python-dynamic", f"Verify dynamic {key} against the built wheel")
        for key in meta.get_all("Dynamic", []):
            if key.lower() in ("requires-dist", "requires-python"):
                hold("python-dynamic", f"Verify dynamic {key} against the built wheel")

        edges = {}
        for dep in dependencies:
            match = re.match(r"^([\w.-]+)(?:@([^+~%\s^]*))?", dep["spec"])
            if not match:
                raise ValueError("Invalid Spack dependency")
            edges.setdefault(match[1], []).append((match[2], dep))
        declared = set()
        exposed = {_normalized(v) for v in variants}

        def require(text, role, extra=""):
            if extra and _normalized(extra) not in exposed:
                return
            req = reqmod.Requirement(str(text))
            name = "python" if role == "python" else "py-" + _normalized(req.name)
            marker = str(req.marker or "")
            if marker:
                only = re.fullmatch(r'extra == "([^"]+)"', marker)
                groups = re.findall(r'extra == "([^"]+)"', marker)
                if (
                    groups
                    and " or " not in marker
                    and not any(_normalized(g) in exposed for g in groups)
                ):
                    return
                if not only:
                    if re.fullmatch(r'python_(?:full_)?version < "3(?:\.0)*"', marker):
                        return
                    hold("python-marker", f"Verify {role} marker across supported targets: {req}")
                    return
                extra = only[1]
            extra = _normalized(extra)
            if extra and extra not in exposed:
                return
            if name == package and req.extras:
                hold("python-extra", f"Verify optional dependency group expansion for {req}")
                return
            if role == "run":
                declared.add(name)
            selected = []
            for span, dep in edges.get(name, []):
                if not set(dep["types"]) - {"test"}:
                    continue
                when = dep.get("when", "")
                if dep["conditional"] and not (
                    extra
                    and re.fullmatch(r"(?:@[0-9.,:=]*)?\+([\w-]+)", when)
                    and _normalized(when.split("+")[1]) == extra
                ):
                    continue
                selected.append((span, dep))
            needed = {"build", "run"} if role == "python" else {role}
            active = {kind for _, dep in selected for kind in dep["types"]}
            provided = {
                _normalized(v)
                for _, dep in selected
                for v in re.findall(r"\+([\w-]+)", dep["spec"])
            }
            if req.url or not {_normalized(v) for v in req.extras} <= provided:
                hold("python-requirement", f"Verify URL or required extras for {req}")
            scope = f" with +{extra}" if extra else ""
            if not needed <= active:
                hold(
                    "python-dependency",
                    f"Missing {name} ({', '.join(sorted(needed - active))}){scope} for {req}",
                )
            elif not _covers([s for s, _ in selected], req.specifier, Version):
                hold("python-bound", f"Check {name} against {req}{scope} for {role}")

        for spec in (src.get("requires-python"), meta.get("Requires-Python")):
            if spec:
                require("python" + spec, "python")
        for spec in build.get("requires", []):
            require(spec, "build")
        backend = build.get("build-backend", "setuptools.build_meta").partition(":")[0]
        if backend.startswith("setuptools.") and (
            isinstance(src.get("license"), str) or "license-files" in src
        ):
            require("setuptools>=77", "build")
        for spec in [*src.get("dependencies", []), *meta.get_all("Requires-Dist", [])]:
            require(spec, "run")
        for extra, specs in src.get("optional-dependencies", {}).items():
            if not isinstance(specs, list):
                raise ValueError(f"Expected requirements for {extra} to be an array")
            for spec in specs:
                require(spec, "run", extra)
        if "dependencies" in src or meta.get("Metadata-Version"):
            for name, rows in edges.items():
                if (
                    name.startswith("py-")
                    and name not in declared
                    and any("run" in d["types"] and not d["conditional"] for _, d in rows)
                ):
                    hold("python-stale", f"Verify {name} still belongs in runtime dependencies")
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError) as err:
        hold("python-metadata", f"Cannot establish Python requirements: {err}")
    return findings
