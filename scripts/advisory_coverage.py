"""Check reviewed release sets against the final recipe. No discovery or range inference."""

from urllib.parse import urlsplit


def _text(value):
    return isinstance(value, str) and bool(value) and value == value.strip()


def _url(value):
    if not _text(value) or any(c.isspace() for c in value):
        return False
    parsed = urlsplit(value)
    return parsed.scheme == "https" and bool(parsed.hostname) and parsed.username is None


def _names(values, field, known):
    if not isinstance(values, list) or not all(_text(v) for v in values):
        raise ValueError(f"{field} must list exact version strings.")
    names = set(values)
    if len(names) != len(values) or names - known:
        raise ValueError(f"{field} has duplicate versions or versions absent from the recipe.")
    return names


def check(versions: dict[str, dict], evidence: dict) -> list[dict]:
    """Return holds for missing evidence, exposed releases and unavailable replacements."""
    try:
        return _check(versions, evidence)
    except ValueError as exc:
        return [dict(code="advisory-evidence", message=str(exc))]


def _check(versions, evidence):
    if (
        not isinstance(versions, dict)
        or not versions
        or not all(
            _text(v)
            and isinstance(flags, dict)
            and all(isinstance(flags.get(k), bool) for k in ("deprecated", "preferred"))
            for v, flags in versions.items()
        )
    ):
        raise ValueError("Check stable recipe versions and their deprecated and preferred flags.")
    if not isinstance(evidence, dict):
        raise ValueError("Provide a reviewed advisory record.")
    known = set(versions)
    sources = evidence.get("sources")
    if not isinstance(sources, list) or not sources or not all(_url(s) for s in sources):
        raise ValueError("Provide the HTTPS sources checked for this release set.")
    checked = _names(evidence.get("checked"), "checked", known)
    if checked != known:
        raise ValueError("Missing advisory checks for " + ", ".join(sorted(known - checked)))
    if evidence.get("unknown", []) != []:
        raise ValueError("Resolve unknown security or maintenance status before proceeding.")
    records = evidence.get("advisories")
    if not isinstance(records, list):
        raise ValueError("List reviewed advisories explicitly, including [] if none apply.")

    active = {v for v in versions if not versions[v]["deprecated"]}
    new = _names(evidence.get("newly_deprecated", []), "newly_deprecated", known)
    if new & active:
        raise ValueError("The recorded deprecations disagree with the final recipe.")
    eol = evidence.get("eol", {})
    if not isinstance(eol, dict) or set(eol) - known or not all(_url(s) for s in eol.values()):
        raise ValueError("Match each end-of-life release to its upstream HTTPS source.")
    lines = evidence.get("maintenance_lines", {})
    if not isinstance(lines, dict):
        raise ValueError("Map each required maintenance line to its packaged versions.")
    groups = {}
    for label, values in lines.items():
        members = _names(values, "maintenance_lines", known)
        if not _text(label) or not members:
            raise ValueError("A required maintenance line needs a label and packaged releases.")
        groups[label] = members

    # A release fixed for one advisory can still be affected by another.
    fixes, exposed = {}, set()
    for entry in records:
        if (
            not isinstance(entry, dict)
            or not _text(entry.get("id"))
            or not _url(entry.get("source"))
        ):
            raise ValueError("Each advisory needs an identifier and a primary HTTPS source.")
        key = entry["id"]
        if key in fixes or entry.get("unknown", []) != []:
            raise ValueError(f"Resolve duplicate or unknown assessments for {key}.")
        affected = _names(entry.get("affected"), f"{key} affected", known)
        fixed = _names(entry.get("fixed"), f"{key} fixed", known)
        patched = _names(entry.get("patched", []), f"{key} patched", known)
        if not affected or affected & fixed or patched - affected:
            raise ValueError(f"Check the affected, fixed and patched release sets for {key}.")
        fixes[key] = (affected, fixed | patched)
        exposed.update(affected - patched)

    holds = []

    def hold(code, text):
        holds.append(dict(code=code, message=text))

    safe = active - exposed - set(eol)
    unsupported = new - exposed - set(eol)
    if not active:
        hold("no-active-release", "Deprecation would leave no selectable stable release.")
    for version in sorted(known):
        if version in active and (version in exposed or version in eol):
            issues = [
                key for key, (bad, good) in fixes.items() if version in bad and version not in good
            ]
            if version in eol:
                issues.append("upstream end of life")
            hold(
                "exposed-release",
                f"{version} remains selectable ({', '.join(issues)}).",
            )
        if versions[version]["preferred"] and version not in safe:
            hold(
                "unsafe-preferred",
                f"Review preferred release {version} and its replacement.",
            )
        if version in unsupported:
            hold("unsupported-deprecation", f"Verify why {version} needs deprecation.")
    for key, (affected, repaired) in fixes.items():
        if not repaired & safe:
            hold("no-verified-fix", f"{key} has no usable verified fix. Hold for review.")
        for label, members in groups.items():
            if members & safe and affected & members and not repaired & safe & members:
                hold(
                    "maintenance-gap",
                    f"{key} has no usable fix on required line {label}.",
                )
    for label, members in groups.items():
        if not members & safe:
            hold(
                "maintenance-gap",
                f"No supported release remains on required line {label}.",
            )
    return holds
