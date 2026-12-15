#!/usr/bin/env python3
"""gl-watch.py [--once] [--timeout S] PR...: watch the GitLab pipelines of spack/spack-packages PRs.

Each poll: PR head sha -> ci/gitlab-ci status -> pipeline id, then the pipeline and its child
pipelines (bridges) on gitlab.spack.io. Prints a summary and exits when a job newly fails, a
pipeline reaches a final state, or the timeout passes. State lives in gl-watch.state.json.
"""

import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from datetime import datetime

GL = "https://gitlab.spack.io/api/v4/projects/57"
STATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gl-watch.state.json")
UA = {"User-Agent": "spack-packages-version-survey/0.1"}
FINAL = {"success", "failed", "canceled", "skipped"}


def gl(path):
    for attempt in range(3):
        try:
            req = urllib.request.Request(GL + path, headers=UA)
            return json.load(urllib.request.urlopen(req, timeout=60))
        except Exception:
            time.sleep(10)
    return None


def gh(path):
    try:
        r = subprocess.run(["gh", "api", path], capture_output=True, text=True, timeout=60)
        return json.loads(r.stdout) if r.returncode == 0 else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def add_wait(result, previous):
    """Measure from the last successful precheck before this pipeline started."""
    if "wait_seconds" in previous and all(
        previous.get(k) == result[k] for k in ("head", "pipeline", "started_at")
    ):
        result["wait_seconds"] = previous["wait_seconds"]
        return
    data = gh(
        f"repos/spack/spack-packages/commits/{result['head']}/check-runs"
        "?check_name=all-prechecks&filter=all"
    )
    if not data or "check_runs" not in data:
        return  # Keep the pipeline status and retry the timing lookup next poll.
    start = datetime.fromisoformat(result["started_at"].replace("Z", "+00:00"))
    completed = [
        datetime.fromisoformat(run["completed_at"].replace("Z", "+00:00"))
        for run in data["check_runs"]
        if run["name"] == "all-prechecks" and run["conclusion"] == "success" and run["completed_at"]
    ]
    last = max((t for t in completed if t <= start), default=None)
    result["wait_seconds"] = round((start - last).total_seconds()) if last else None


def jobs_of(pid):
    out, page = [], 1
    while True:
        js = gl(f"/pipelines/{pid}/jobs?per_page=100&page={page}&include_retried=false")
        if js is None:
            return None
        out += js
        if len(js) < 100:
            break
        page += 1
    return out


def snapshot(pr, previous=None):
    result = {"pr": pr, "pipeline": None, "status": "unknown"}
    pull = gh(f"repos/spack/spack-packages/pulls/{pr}")
    if not pull:
        return result
    sha = result["head"] = pull["head"]["sha"]
    st = gh(f"repos/spack/spack-packages/commits/{sha}/status")
    if not st or "statuses" not in st:
        return result
    ci = next((s for s in st["statuses"] if s["context"] == "ci/gitlab-ci"), {})
    result["github"] = ci.get("state")
    match = re.search(r"/pipelines/(\d+)(?:[/?#]|$)", ci.get("target_url") or "")
    if not match:
        result["status"] = "no-pipeline"
        result["reason"] = ci.get("description") or ci.get("state") or "ci/gitlab-ci not reported"
        return result
    pid = result["pipeline"] = int(match[1])
    p = gl(f"/pipelines/{pid}")
    if not p:
        return result
    result["started_at"] = p.get("started_at")
    if result["started_at"]:
        add_wait(result, previous or {})
    pids = [pid]
    bridges = gl(f"/pipelines/{pid}/bridges?per_page=100")
    if bridges is None:
        return result
    for b in bridges:
        d = b.get("downstream_pipeline") or {}
        if d.get("id"):
            pids.append(d["id"])
    counts, failed = {}, []
    for q in pids:
        jobs = jobs_of(q)
        if jobs is None:
            return result
        for j in jobs:
            status = j["status"]
            if status == "failed" and j.get("allow_failure"):
                status = "allowed_failure"
            counts[status] = counts.get(status, 0) + 1
            if status == "failed":
                failed.append(
                    {"id": j["id"], "name": j["name"], "stage": j["stage"], "pipeline": q}
                )
    result.update(status=p["status"], children=len(pids) - 1, counts=counts, failed=failed)
    return result


def main():
    args = sys.argv[1:]
    once = "--once" in args
    timeout = 3300
    if "--timeout" in args:
        timeout = int(args[args.index("--timeout") + 1])
    if "--timeout" in args:
        del args[args.index("--timeout") : args.index("--timeout") + 2]
    prs = [a for a in args if a.isdigit()]
    old = {}
    if os.path.exists(STATE):
        with open(STATE) as f:
            old = json.load(f)
    end = time.time() + timeout
    while True:
        snap = {pr: snapshot(pr, old.get(pr)) for pr in prs}
        events = []
        for pr, s in snap.items():
            if s["status"] == "unknown":
                continue
            o = old.get(pr, {})
            if s.get("pipeline") != o.get("pipeline") and o and s.get("pipeline"):
                events.append(f"#{pr}: new pipeline {s.get('pipeline')}")
            seen = (
                {f["id"] for f in o.get("failed", [])}
                if o.get("pipeline") == s.get("pipeline")
                else set()
            )
            for f in s.get("failed", []):
                if f["id"] not in seen:
                    events.append(f"#{pr}: job failed: {f['name']} (job {f['id']})")
            if s.get("status") in FINAL and o.get("status") != s.get("status"):
                events.append(f"#{pr}: pipeline {s['pipeline']} {s['status']}")
        # A failed poll must not replay old failures when the API recovers.
        old = {pr: old.get(pr, s) if s["status"] == "unknown" else s for pr, s in snap.items()}
        with open(STATE, "w") as f:
            json.dump(old, f, indent=1)
        if events or once or time.time() > end:
            print(time.strftime("%H:%M"), "events:" if events else "no events")
            for e in events:
                print("  " + e)
            for pr, s in snap.items():
                c = " ".join(f"{k}={v}" for k, v in sorted(s.get("counts", {}).items()))
                line = f"#{pr} pipeline {s['pipeline']} {s['status']}"
                if "reason" in s:
                    line += " " + s["reason"]
                if "children" in s:
                    line += f" children={s['children']} {c}".rstrip()
                if s.get("started_at"):
                    wait = s.get("wait_seconds")
                    line += f" started_at={s['started_at']} wait_after_prechecks="
                    line += f"{wait}s" if wait is not None else "unknown"
                print(line)
            return
        time.sleep(300)


if __name__ == "__main__":
    main()
