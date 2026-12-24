# Review and submission

## Separate preparation from release

Use the active campaign's fork, staging branch and dashboard when present. Verify remote owners instead of assuming that `origin` is a fork. Keep staging drafts on the agreed fork and base. Several changes can share a staging draft if each package can be reviewed and replayed independently. Do not copy upstream issue numbers into fork drafts or fork numbers into upstream descriptions.

- Present the exact diff, short English commit message, sources, build evidence, audit result, maintainer names and open-PR check. Let the human review **every** revision, including version-only changes. Record the human decision against the content and message. A request to prepare a queue does not authorize submission.
- Preserve the reviewer's notes. On a return, fix the specific problem and search for the pattern across the remaining candidates. Revalidate each match. Changes to the reviewed diff or message require fresh review. Refresh affected build evidence. A base-only replay can retain approval when the package tree, diff, authorship and reviewed text are unchanged and integration checks still pass.
- A queue may submit only approved, unblocked revisions in a batch the user released for upstream submission. Verify the current approval and publication permission at the point of submission. On an ambiguous response, reconcile by repository, author, branch and PR state before retrying. Do not duplicate or reopen a closed PR.

For campaign totals, count a package once. Separate pure bumps, verified security fixes, deprecation-only changes, recipe-only changes and new packages. Split mixed work by whether it fixes a verified advisory. Use patch, source, dependency, small and complex change filters within these groups. Report maintained and unmaintained splits against the same snapshot. Flag unknown ownership explicitly.

## Final verification and corrections

Run the [review gate](preflight.md) on the final series as well as each relevant base. Recheck all package paths for upstream overlap. For compatibility changes, verify the affected consumer recipes and usable fallback are in the actual PR. Confirm the remote head, files and commits before describing any correction as delivered. Keep a locally tested fix separate from a published change.

## Short, useful messages

For a pure version addition use the same short subject for the commit and PR title. Include the campaign trailer in the commit.

```text
goaccess: add v1.13.1

Assisted-by: OpenAI Codex
```

Include the [AI disclosure](../POLICY.md#5-human-review-and-submission) in the PR and a concise, accurate test statement if useful. Keep full verification records in the review. Omit unchanged dependencies, irrelevant CVEs, cluster details, automated audit and Ruff boilerplate, and unnecessary mentions. Refer to people by their login without an `@` when attribution is appropriate.

For nontrivial changes, explain the reason a reviewer needs. Include only relevant pinned sources. Keep the full boundary evidence available, as in [the detailed review example](../examples/py-mako.md).

| Change | Useful information |
| --- | --- |
| New package | Name the direct consumers, versions and relevant conditions. For example, “The proposed karchive and kconfig recipes use Extra CMake Modules at build time.” Distinguish blocked or planned consumers from packages already on develop. If none remain, justify the package independently or hold it. |
| Additional older release | Name the real constraint, e.g. “Keep the 0.8 series available because Poetry requires findpython below 0.9.” |
| Security fix | Identify affected packaged releases, advisory, first fixed version and any intentional deprecation exception. |
| Recipe license change | Compare the existing recipe's old and new `license()` declarations, including conditions. State the affected licenses and version ranges in the package commit and its PR entry, including in bulk PRs. Mention additions and removals. Describe metadata corrections as such. Cite the upstream license file or release history when reporting actual relicensing. Omit unchanged licenses, SPDX headers and first declarations for entirely new packages. |
| Patch or workaround | State the symptom, where it occurs and how the fix addresses it. Explain when the patch can be removed. |

## Scheduling

Use the current delivery mode explicitly agreed with the user. An older batch plan does not override a later instruction to submit individually. In a paced campaign, open one single-commit PR per package. Use bulk submission only when requested and consistent with the maintainers' agreement. For a requested bulk plan, group strict bumps on unmaintained packages separately from maintained bumps. Group maintained bumps by maintainer and keep substantive changes individual or in small groups sharing ownership. Follow the agreed commit cap. Include maintainer changes only if expressly requested.

If the campaign has a review dashboard, read its live settings and use its publisher. Agree on the submission limit, delay and review distribution with the contributor. The following examples illustrate configurable choices for a paced campaign.

- Count campaign PRs by owner, fork and submission branch prefix. Include approved PRs until closed or merged. For example, a campaign might cap open PRs at ten and wait five minutes between submissions and after a merge. An explicitly requested one-off exception expires after that PR.
- Spread reviews across maintainers, considering all owners of shared packages and excluding the contributor. A campaign might reserve one slot for a designated reviewer and one or two for new dependencies. Favor dependencies that unlock the most ready consumers.
- Check prerequisites on both GitHub develop and the GitLab-tested parent. If only the latter lacks a dependency, keep the approval and let independent changes proceed while waiting for CI.
- Recheck capacity and exclusions after lengthy checks. Keep newly approved work outside a previously released batch until the next release. Distinguish approval, queueing and actual PR creation. Report real links and remaining blockers. Keep pending, returned, approved, submitted, merged and closed counts distinct.

## Choose a CI-tested base for new branches

The target remains GitHub `spack/spack-packages:develop`. The branch parent comes from [GitLab project 57](https://gitlab.spack.io/spack/spack-packages/-/pipelines?ref=develop). The [Spack CI bridge](https://github.com/spack/spack-infrastructure/blob/88eca02f18ced055a4023435a080f17334713676/images/gh-gl-sync/SpackCIBridge.py#L705-L716) accepts a completed `success` **or** `failed` develop pipeline. This says nothing about whether the PR's own tests pass. A newer running mirror tip can defer the PR for hours.

The quick [finished-pipeline query](https://gitlab.spack.io/api/v4/projects/57/pipelines?scope=finished&ref=develop&per_page=1) is useful for comparison. The helper also accounts for canceled pipelines and superseded results on a retried SHA. It verifies ancestry against both remotes and prints one SHA. On missing history, uncertain results or a network failure, refresh and retry later. Never substitute either branch tip.

Use the existing publisher when available. For a manual single-package submission, set `toolkit` to the absolute skill path, `reviewed` to the full SHA of the approved single commit, and `pkg` to the Spack package name. Run the following in a **clean, disposable worktree**. It prepares a detached candidate without pushing.

```bash
set -eu
test -z "$(git status --porcelain)"
test "$(git rev-list --parents -1 "$reviewed" | wc -w)" -eq 2
git fetch --no-tags https://github.com/spack/spack-packages.git refs/heads/develop
base=$(python3 "$toolkit/scripts/gitlab_base.py")
git switch --detach "$reviewed"
git rebase --onto "$base" "$reviewed^"
git diff --check "$base" HEAD
git range-diff "$reviewed^..$reviewed" "$base..HEAD"
python3 "$toolkit/scripts/gitlab_base.py" --check HEAD "$pkg"
```

- Verify the original commit has a single parent, and compare the resulting patch and package tree to the reviewed change. An empty replay, conflict, changed message or unrelated edit requires investigation. Compare against GitHub develop as well. If the tested base lacks a newly merged dependency, wait until the standalone candidate works there.
- Recheck [open PRs](../POLICY.md#2-avoiding-overlap-with-open-prs), the tested base, actual merge base, one-parent commit and approval immediately before pushing a fresh branch to the authorized fork. Recheck before opening the PR. If a tip or pipeline moves, repeat selection and validation. If a competing change landed, stop that item. Leave existing PR branches and reviews intact unless specifically asked to revise them.
- Use `python3 runner/gl-watch.py --once PR_NUMBER` to distinguish waiting for GitHub checks, a deferred merge base and a real pipeline. Measure successful `all-prechecks` to GitLab `started_at` separately from PR creation and build duration. If GitHub reports a stale precheck reason, check the current head and allow a sync cycle. Record unknowns and retries. Compare lockfiles when relevant. Keep fork drafts containing unsent work open.
