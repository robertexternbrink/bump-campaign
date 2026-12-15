#!/usr/bin/env python3
"""Print the develop SHA accepted by Spack's GitLab bridge. Never modify a branch."""

import argparse
import datetime as dt
import http.client
import json
import keyword
import os
import re
import subprocess
from urllib.request import urlopen


GITHUB = "https://github.com/spack/spack-packages.git"
GITLAB = "https://gitlab.spack.io/spack/spack-packages.git"
PIPELINES = "https://gitlab.spack.io/api/v4/projects/57/pipelines?ref=develop"
DEVELOP = "refs/heads/develop"


def checked_sha(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-f0-9]{40}", value):
        raise ValueError("Invalid commit ID")
    return value


def tested_develop(pipelines):
    """Match SpackCIBridge.sync and dedupe_pipelines, including running retries."""
    if not isinstance(pipelines, list):
        raise ValueError("Unexpected GitLab response")
    # Keep GitLab's descending ID order. A newer update of the same SHA
    # supersedes the older result, including when a failed job is retried.
    by_sha = {}
    for entry in pipelines:
        sha = checked_sha(entry["sha"])
        if entry["ref"] != "develop" or not isinstance(entry["status"], str):
            raise ValueError("Invalid develop pipeline")
        updated = dt.datetime.fromisoformat(entry["updated_at"].replace("Z", "+00:00"))
        if updated.tzinfo is None:
            raise ValueError("Missing pipeline timezone")
        if sha not in by_sha or updated > by_sha[sha][0]:
            by_sha[sha] = updated, entry["status"]
    for sha, (_, status) in by_sha.items():
        if status in ("success", "failed"):
            return sha
    raise ValueError("No completed develop pipeline in the bridge response")


def git(repo, *args):
    return subprocess.check_output(
        ["git", "-C", str(repo), *args],
        text=True,
        timeout=60,
        env=dict(os.environ, GIT_NO_LAZY_FETCH="1"),
    ).rstrip("\n")


def remote_tip(repo, url):
    result = git(repo, "ls-remote", "--exit-code", "--refs", url, DEVELOP).split()
    if len(result) != 2 or result[1] != DEVELOP:
        raise ValueError("No unique develop tip")
    return checked_sha(result[0])


def verify_history(repo, tested, mirror, upstream):
    for older, newer in ((tested, mirror), (mirror, upstream)):
        try:
            git(repo, "merge-base", "--is-ancestor", older, newer)
        except subprocess.CalledProcessError as exc:
            raise ValueError(
                "Missing or divergent history. Fetch GitHub develop and retry."
            ) from exc


def verify_head(repo, head, package, tested, upstream):
    oid = checked_sha(git(repo, "rev-parse", "--verify", "--end-of-options", head + "^{commit}"))
    if git(repo, "rev-list", "--parents", "-1", oid).split() != [oid, tested]:
        raise ValueError("Expected exactly one commit on the tested GitLab base")
    if git(repo, "merge-base", oid, upstream) != tested:
        raise ValueError("The actual merge base with GitHub develop has changed")
    if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]*", package):
        raise ValueError("Invalid package name")
    slug = package.replace("-", "_")
    if slug[0].isdigit() or keyword.iskeyword(slug):
        slug = "_" + slug
    directory = "repos/spack_repo/builtin/packages/" + slug
    paths = git(repo, "diff", "--no-renames", "--name-only", "-z", tested, oid).split("\0")[:-1]
    if not paths or any(not path.startswith(directory + "/") for path in paths):
        raise ValueError("The commit must change only the requested package")
    if git(repo, "diff", "--name-only", tested, upstream, "--", directory):
        raise ValueError("This package changed on GitHub since the tested commit")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo",
        default=".",
        help="local spack-packages checkout with current GitHub develop history",
    )
    parser.add_argument(
        "--check",
        nargs=2,
        metavar=("HEAD", "PACKAGE"),
        help="also verify a single-package candidate",
    )
    args = parser.parse_args()
    try:
        mirror = remote_tip(args.repo, GITLAB)
        with urlopen(PIPELINES, timeout=15) as result:
            tested = tested_develop(json.load(result))
        upstream = remote_tip(args.repo, GITHUB)
        verify_history(args.repo, tested, mirror, upstream)
        if args.check:
            verify_head(args.repo, *args.check, tested, upstream)
    except (
        OSError,
        http.client.HTTPException,
        subprocess.SubprocessError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
    ) as exc:
        parser.exit(2, f"Could not verify the GitLab base. {exc}\n")
    print(tested)


if __name__ == "__main__":
    main()
