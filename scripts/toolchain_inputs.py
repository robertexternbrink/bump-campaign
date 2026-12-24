"""Check declared Rust and Java floors without running code from a release.

Pass an unpacked Cargo root or the actual JAR, plus release-scoped Spack
dependencies. For each target and feature set supply evidence["cargo"] with
"target" and "metadata" from cargo metadata --format-version 1 --locked
--offline --filter-platform TARGET with the recipe's features. For a virtual
workspace set "root" to the selected member's package ID. A lockfile alone
does not identify the crates built on a given target.
"""

import importlib
import re
import struct
import zipfile


def _toml(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 16 * 1024**2:
        raise ValueError(f"Expected a regular {path.name} up to 16 MiB")
    for name in ("tomllib", "tomli", "spack.vendor.tomli", "toml", "pip._vendor.tomli"):
        try:
            parser = importlib.import_module(name)
        except ImportError:
            continue
        return parser.loads(path.read_text(encoding="utf-8"))
    raise ValueError("Install tomli to read the Cargo inputs")


def _version(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]+(?:\.[0-9]+){0,2}", value):
        raise ValueError(f"Unrecognized version {value!r}")
    return tuple(map(int, (value.split(".") + ["0", "0"])[:3]))


def _floor(dependencies, name, role):
    result = (0, 0, 0)
    for dep in dependencies:
        if dep.get("conditional") or role not in dep["types"]:
            continue
        spec = dep["spec"].split("@", 1)
        if spec[0] != name or len(spec) != 2:
            continue
        versions = re.split(r"[+~%\s]", spec[1], 1)[0]
        lows = [v.partition(":")[0].lstrip("=") for v in versions.split(",")]
        result = max(result, min(_version(v or "0") for v in lows))
    return result


def _java(path):
    with zipfile.ZipFile(path) as jar:
        for entry in jar.infolist():
            name = entry.filename
            if (
                not name.endswith(".class")
                or name.startswith("META-INF/versions/")
                or name.split("/")[-1] == "module-info.class"
            ):
                continue
            with jar.open(entry) as stream:
                magic, minor, major = struct.unpack(">IHH", stream.read(8))
            if magic != 0xCAFEBABE or major < 45 or minor == 65535:
                raise ValueError(f"Malformed or preview class {name}")
            yield str(major - 44), name


def _rust(directory, cargo):
    manifest = _toml(directory / "Cargo.toml")
    package = manifest.get("package", {})
    floor = package.get("rust-version")
    if floor == {"workspace": True}:
        floor = manifest["workspace"]["package"]["rust-version"]
    if floor:
        yield floor, "Cargo.toml"
    if not cargo or not cargo.get("target"):
        raise ValueError("Supply the locked Cargo graph for the build target and features")
    locked = {(p["name"], p["version"]) for p in _toml(directory / "Cargo.lock")["package"]}
    meta = cargo["metadata"]
    packages = {p["id"]: p for p in meta["packages"]}
    graph = {node["id"]: node["deps"] for node in meta["resolve"]["nodes"]}
    root = meta["resolve"]["root"] or cargo["root"]
    if package and packages[root]["name"] != package["name"]:
        raise ValueError("Cargo metadata describes a different root package")
    seen, todo = set(), [root]
    while todo:
        key = todo.pop()
        if key in seen:
            continue
        seen.add(key)
        pkg = packages[key]
        if (pkg["name"], pkg["version"]) not in locked:
            raise ValueError(f"{key} does not match Cargo.lock")
        if pkg["rust_version"] is not None:
            yield (
                pkg["rust_version"],
                f"{pkg['name']} {pkg['version']} on {cargo['target']}",
            )
        for dep in graph[key]:
            kinds = {k["kind"] for k in dep["dep_kinds"]}
            if not kinds or not kinds <= {None, "build", "dev"}:
                raise ValueError("Missing or unknown Cargo dependency kind")
            if kinds != {"dev"}:
                todo.append(dep["pkg"])


def check(directory, *, dependencies, evidence):
    """Report holds. A declared minimum is a lower bound, not a successful build."""
    findings, best = [], None
    try:
        if directory.suffix.lower() == ".jar" and not directory.is_dir():
            if directory.is_symlink() or not directory.is_file():
                raise ValueError("Expected a regular JAR file")
            name, role, inputs = "java", "run", _java(directory)
        elif (directory / "Cargo.toml").exists() or "cargo" in evidence:
            name, role, inputs = (
                "rust",
                "build",
                _rust(directory, evidence.get("cargo")),
            )
        else:
            return []
        declared = _floor(dependencies, name, role)
        for version, source in inputs:
            number = _version(version)
            if best is None or number > best[0]:
                best = number, version, source
        if not best:
            raise ValueError(f"No {name} minimum found in the release inputs")
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        RuntimeError,
        struct.error,
        zipfile.BadZipFile,
    ) as exc:
        findings.append(dict(code="toolchain-evidence", message=f"Check release inputs ({exc})"))
    if best and declared < best[0]:
        _, version, source = best
        findings.append(
            dict(
                code="toolchain-floor",
                message=f"{source} requires {name}@{version}: but the {role} dependency does not guarantee it",
            )
        )
    return findings
