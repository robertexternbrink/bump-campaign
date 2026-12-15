#!/usr/bin/env python3
"""Check packages against all open upstream PRs, including changes inside bulk PRs."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import keyword
from pathlib import Path
import re
import subprocess
import sys
import tempfile


QUERY = """
query($cursor:String, $files:Boolean!) {
  repository(owner:"spack",name:"spack-packages") {
    pullRequests(first:75,states:OPEN,after:$cursor) {
      totalCount
      nodes {
        number headRefOid baseRefName baseRefOid changedFiles
        files(first:10) @include(if:$files) { totalCount nodes {path changeType} }
      }
      pageInfo {hasNextPage endCursor}
    }
  }
}
"""
PACKAGE = re.compile(r"(?:repos/spack_repo/builtin|var/spack/repos/builtin)/packages/([^/]+)/(.+)")
VERSION = re.compile(r"""\bversion\s*\(|^\s*["'][0-9][^"']*["'],?\s*$""")
CHECKSUM = re.compile(r"\b(?:sha(?:1|224|256|384|512)|md5|checksum)\s*=")
DEPRECATION = re.compile(r"\bdeprecat(?:e|ed)\s*[(=]")
UNKNOWN = "missing or truncated recipe diff"


def directory(name):
    """Use Spack's Python package directory names for open_pr_pkgs.json."""
    name = name.replace("-", "_")
    return "_" + name if name[0].isdigit() or keyword.iskeyword(name) else name


def github(endpoint, **variables):
    command = ["gh", "api", "--hostname", "github.com", endpoint]
    payload = None
    if variables:
        command.extend(["--input", "-"])
        payload = json.dumps({"query": QUERY, "variables": variables})
    result = json.loads(subprocess.check_output(command, input=payload, text=True, timeout=90))
    if isinstance(result, dict) and result.get("errors"):
        raise RuntimeError("GitHub returned an incomplete GraphQL response")
    return result


def inventory(files):
    """Collect a stable PR identity and, where possible, the full file list in one query."""
    pulls = {}
    cursor = None
    while True:
        response = github("graphql", cursor=cursor, files=files)
        page = response["data"]["repository"]["pullRequests"]
        for pr in page["nodes"]:
            number = pr["number"]
            if number in pulls or not pr["headRefOid"] or not pr["baseRefOid"]:
                raise RuntimeError(f"Unstable upstream data for PR #{number}")
            pulls[number] = pr
        if not page["pageInfo"]["hasNextPage"]:
            if len(pulls) != page["totalCount"]:
                raise RuntimeError("Incomplete list of open PRs")
            return pulls
        cursor = page["pageInfo"]["endCursor"]
        if not cursor or not page["nodes"]:
            raise RuntimeError("Incomplete GitHub pagination")


def changed_files(pr):
    number, count = pr["number"], pr["changedFiles"]
    # Bulk PRs need patch hunks. Renames need the previous path from REST.
    listing = pr.get("files")
    if listing and count <= 10 and listing["totalCount"] == len(listing["nodes"]) == count:
        if all(f["changeType"] != "RENAMED" for f in listing["nodes"]):
            return [{"filename": f["path"]} for f in listing["nodes"]]
    if count > 3000:
        raise RuntimeError(f"PR #{number} exceeds GitHub's 3,000-file limit")
    files = []
    for page in range(1, (count + 99) // 100 + 1):
        files.extend(
            github(f"repos/spack/spack-packages/pulls/{number}/files?per_page=100&page={page}")
        )
    return files


def changed_argument(lines, pattern):
    """Include changed arguments when a directive starts in unchanged hunk context."""
    for sign in ("+", "-"):
        depth = 0
        for line in lines:
            if line.startswith("@@"):
                depth = 0
            if not line.startswith((sign, " ")):
                continue
            text = line[1:]
            match = pattern.search(text)
            if line[0] == sign and (depth or match):
                return True
            if not depth:
                if not match:
                    continue
                text = text[match.start() :]
            depth = max(0, depth + text.count("(") - text.count(")"))
    return False


def reasons(file, relative, small):
    if small:
        return {"PR changes at most ten files"}
    if relative == "versions.json":
        return {"versions.json"}
    if relative != "package.py":
        return set()
    if file.get("status") in {"added", "removed", "renamed"}:
        return {"recipe " + file["status"]}
    lines = (file.get("patch") or "").splitlines()
    for sign, key in (("+", "additions"), ("-", "deletions")):
        if not lines or sum(line.startswith(sign) for line in lines) != file.get(key):
            return {UNKNOWN}
    return {
        label
        for regex, label in (
            (VERSION, "version"),
            (CHECKSUM, "checksum"),
            (DEPRECATION, "deprecation"),
        )
        if changed_argument(lines, regex)
    }


def inspect(pr):
    files = changed_files(pr)
    if len(files) != pr["changedFiles"] or len({f["filename"] for f in files}) != len(files):
        raise RuntimeError(f"Incomplete file list for PR #{pr['number']}")
    hits = {}
    for file in files:
        if file.get("status") == "renamed" and not file.get("previous_filename"):
            raise RuntimeError(f"Missing original path for a rename in PR #{pr['number']}")
        for path in (file["filename"], file.get("previous_filename")):
            match = PACKAGE.fullmatch(path or "")
            if match:
                package, relative = match.groups()
                flags = reasons(file, relative, len(files) <= 10)
                if flags:
                    hits.setdefault(directory(package), set()).update(flags)
    return hits


def scan():
    pulls = inventory(files=True)
    blocked = {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        for number, hits in zip(pulls, pool.map(inspect, pulls.values())):
            for package, flags in hits.items():
                blocked.setdefault(package, {})[number] = flags
    # Check that every PR still has the same head, base and file count.
    revisions = {n: {k: v for k, v in pr.items() if k != "files"} for n, pr in pulls.items()}
    if inventory(files=False) != revisions:
        raise RuntimeError("Open PRs changed during the scan. Retry the check.")
    return blocked


def save(path, blocked):
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            json.dump(
                {p: sorted(prs) for p, prs in blocked.items()}, handle, indent=2, sort_keys=True
            )
            handle.write("\n")
            handle.flush()
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=__doc__, epilog="Exit 0 clear, 1 blocked, 2 incomplete."
    )
    parser.add_argument("packages", nargs="*", metavar="PACKAGE")
    parser.add_argument(
        "--output", type=Path, help="write the full survey index to open_pr_pkgs.json"
    )
    args = parser.parse_args(argv)
    if not args.packages and not args.output:
        parser.error("specify at least one package or --output FILE")
    if any(not re.fullmatch(r"[a-z0-9_][a-z0-9_-]*", p) for p in args.packages):
        parser.error("expected a Spack package name without a version or variants")
    try:
        blocked = scan()
        status = 0
        for name in args.packages:
            hits = blocked.get(directory(name), {})
            if not hits:
                print(f"{name}: clear")
            for number, flags in sorted(hits.items()):
                print(f"{name}: #{number} ({', '.join(sorted(flags))})")
                status = max(status, 2 if UNKNOWN in flags else 1)
        if args.output:
            for package, hits in blocked.items():
                for number, flags in hits.items():
                    if UNKNOWN in flags:
                        raise RuntimeError(f"PR #{number}, {package}: {UNKNOWN}")
            save(args.output, blocked)
            print(f"Wrote {len(blocked)} blocked packages to {args.output}")
        return status
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        RuntimeError,
        subprocess.SubprocessError,
    ) as error:
        print(f"Cannot complete the upstream PR check: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
