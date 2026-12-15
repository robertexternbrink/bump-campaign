# Build and runner notes

## Pick the builder and budget

- Use the builder authorized for this campaign. Confirm where repository work, the review UI and the publisher run. Treat earlier node allocations, reboots, proxy settings and scheduler changes as campaign-specific.
- Check actual CPU affinity, quotas, memory limits, cgroup `memory.pressure` and jobserver settings on each builder. Compare the effective budget with the dashboard. Count build processes, busy cores and independent roots separately. Verify PSI is readable before relying on it. If unavailable, keep conservative concurrency and watch cgroup memory and OOM events.
- Use [the container policy](../POLICY.md#4-build-verification-loop) for the local runner. Keep one writer for each environment and separate writable stores, stages and logs per independent worker. Start `runner/runner.sh` through `runner/podman.sh` with the effective limits passed into the container. `JOBS` is the shared token budget and `MAXPASSES` controls overlapping install passes. Check the actual environment inside the container.

## Keep independent work moving

- Use `concretizer:unify:false` and `reuse:false` for the campaign environment. Concretize exact targets and selected dependents. Check lockfile hashes again after root edits. A request by stale hash can silently skip work. Reuse an installed heavy dependency by explicit hash only if compatible with the intended test.
- Prepare the next batch while installs run. When LLVM, Rust or another long build holds up many roots, identify roots whose **concrete DAG** avoids the unfinished dependencies. Check Perl, R, Python and native packages individually. A language prefix alone proves no independence.
- Use `runner/sidepass.sh` only with the intended container and governor. Check in-flight hashes and exclude duplicates before starting another pass. With multiple running containers, verify which one the helper would select. Respect jobserver limits. Isolate jobs that spawn private pools and reduce their parallelism on retry.
- Use `runner/dash.sh --once`, `runner/status.py` and `runner/wait-event.sh` for progress. Report unique targets and a last-refresh time. Partition current targets into verified, building, ready, blocked, failed and unverified. Keep historical attempts, dependency builds and skipped candidates out of these totals. Reconcile stale workers and the Spack database before repeating old counts.

## Diagnose and retry

Distinguish a regression, a pre-existing recipe issue and an infrastructure failure. Hand off a failure with [the fix brief](../briefs/common-fix.md), recipe revision, exact spec and log. Keep one editor per change. Confirm the integration branch before `runner/integrate.sh`, verify the cherry-pick result and requeue only affected roots via `runner/requeue.sh`.

- Check omitted host tools such as `perl`, `diff`, `cmp` and `m4`. Tools in `/opt/view` may hide an undeclared build dependency. Inspect configure logs and declared dependencies.
- Keep writes inside the sandbox. Redirect cache writes from home to a stage as needed. Allow the configured `/dev/shm` for CPython semaphore checks. Verify with `python -c "import _multiprocessing as m; print(hasattr(m, 'SemLock'))"`.
- Investigate downloads during Cargo, Go and other builds. Prefer pinned resources that work offline. Run a separate network-enabled pass only if authorized. Record the exception with the test result.
- Verify installation in the Spack database. A prefix containing only `.spack/spec.json` can be a failed attempt. Inspect the first error before treating a later `.garbage` permission error as the cause. When replacing an install using deprecated dependencies, scope any necessary allowance to the exact spec and test configuration.
- Preserve the recipe tree, version, DAG hash, relevant lockfile, compact log and test result. After success, clean only disposable stages owned by the finished build. Keep shared dependencies, caches, active jobs and failed-build evidence intact. `runner/tidy-logs.sh` helps distinguish completed logs from active ones.
