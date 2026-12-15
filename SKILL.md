---
name: spack-bump-campaign
description: Update and review Spack package recipes individually or in campaigns. Use for version bumps, source URLs, dependency bounds, deprecations, release and advisory checks, verified builds, human review queues and submission against GitLab-tested develop in spack-packages.
---

# Spack package campaigns

Read [POLICY.md](POLICY.md) before starting. Check the workspace instructions, current branch, fork and base. Respect the requested scope. Planning, editing recipes, testing, staging a draft and publishing upstream are different actions. A skill invocation grants no publication permission.

## Start with the requested package or survey

- For one package, inspect today's GitHub `develop`, its maintainers and relevant upstream releases. For a survey, use the priority rules in §1. Treat release and advisory feeds as leads.
- Before queueing a bundled component, [check what changed in the component](POLICY.md#release-selection). Skip and report bumps that leave it unchanged.
- Before editing and again before pushing, run `python3 scripts/open_prs.py PACKAGE ...` from the toolkit. Inspect existing work inside **bulk PRs** as well as dedicated PRs. Follow §2 for incomplete data or an update to your own PR.
- For a full survey, `python3 scripts/open_prs.py --output "$SURVEY/open_pr_pkgs.json"` supplies the blocking index. With the other survey inputs in place, `python3 scripts/analyze.py "$SURVEY"` writes `rows.json`. Exclude blocked rows when building a queue. Recheck live before acting.

## Prepare a reviewable change

1. Start with **one package and the newest relevant release**. Try the existing URL logic first. Use [the source and constraint checks](POLICY.md#3-rules-for-a-single-bump) to verify archive selection, prior versions, actual dependency boundaries and affected versions.
2. Keep the patch minimal. Keep each [recipe URL](POLICY.md#source-selection-and-checksums) in one string literal, even on a long line. Store comparison links, checksums, build evidence and reasoning alongside the review. Put the actual change and any non-obvious reason in the commit. A simple bump needs only a short subject and applicable trailers.
3. Build the exact version on the authorized builder. Check the standalone diff, including against current GitHub `develop`. Use [build and runner notes](references/builds.md) for container setup, parallel passes, resource pressure, retries and cleanup. Use [the fix brief](briefs/common-fix.md) when delegating a failure.
4. Present each commit for human review, including simple bumps. Apply feedback to similar packages only after checking each case. Return changed revisions for review. Keep unrelated work and existing PRs intact.

## Submit only when authorized

Use [review and submission](references/submission.md) for the review queue, fork staging, PR text, exact GitLab base and CI follow-up. Read §5 of the policy for authorship and review requirements.

- Default to one reviewed package per upstream PR in the paced workflow. A group of staging drafts does not determine upstream grouping.
- Select the most recent **completed** GitLab `develop` pipeline accepted by Spack. Use `scripts/gitlab_base.py` and verify the actual merge base before publishing. Keep GitHub `develop` as the PR target and conflict check.
- Report the real state and link to it. Distinguish locally prepared, staged, queued, open, approved, merged and closed. Draft maintainer replies for the human contributor.

## Workspace

Use the installed helpers directly or a matching project checkout. Preserve local changes when updating an existing workspace. The runner defaults to `~/bump-campaign` and `~/spack-packages`. See [configuration](README.md#configuration) for overrides. Keep build artifacts and private review data outside the skill.

| Tool | Purpose |
| --- | --- |
| `scripts/source_urls.py` | Compare Spack URL selection across all retained releases and requested targets without fetching archives. |
| `runner/dash.sh --once`, `runner/dash-plain.sh` | Inspect current build progress. A project's human review dashboard is separate. |
| `runner/gl-watch.py --once PR` | Check GitHub's GitLab status, waiting reason and elapsed time after prechecks. |
| `runner/gl-locks.py`, `runner/lockdiff.py` | Compare the PR's CI lockfiles with its tested base. |
