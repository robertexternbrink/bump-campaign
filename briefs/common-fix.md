# Build-Failure Fix Brief

You are fixing one or more build failures discovered during a `spack-packages` version-bump campaign.

Identify the assigned staging branch and verify the fork remote before creating the worktree. The build runner tests all bumped packages and selected dependents inside Spack's `linux-gnu` CI container (minimal `/usr`, tools from `/opt/view` on `PATH`, Landlock sandbox restricting writes to the build stage, install prefix, `/tmp`, and `/dev/shm`, with **no network access** during builds).

Your goal is to fix each assigned failure with the smallest well-justified recipe change.

## Workspace Setup

1. Set `SPACK_PACKAGES_DIR` to the checkout, `fork` to the verified remote and `branch` to the assigned branch. Choose a fresh `fix_branch` and an unused absolute `worktree` path. Use the campaign's CI-pinned `spack` and style tools on `PATH`.
   ```bash
   git -C "$SPACK_PACKAGES_DIR" fetch "$fork"
   git -C "$SPACK_PACKAGES_DIR" worktree add -b "$fix_branch" "$worktree" "$fork/$branch"
   ```
2. Commit your changes on `$fix_branch`. **Do not push**, do not open PRs, and do not modify other branches or worktrees—the campaign coordinator will review and cherry-pick your commits.
3. Keep the human author of record. For Codex-written commits include `Assisted-by: OpenAI Codex`. Leave DCO sign-off to the human contributor.
4. Do not reference `spack/spack` or `spack/spack-packages` issues or PRs (no `#123` or links to them) in commits; link to upstream project commits, tags, and files instead.

## Guidelines for a Good Fix

- Follow [the campaign policy](../POLICY.md) §§2–3. Check current open PRs including bulk diffs before editing, accounting for the assigned PR itself. Preserve the reviewed scope.
- **Attach evidence to the review notes.** Keep the commit focused on the change and its reason. Use reference-style links (`[claim][1]` with `[1]: https://github.com/<org>/<repo>/blob/<full-commit-sha>/<path>#L<a>-L<b>` or a commit URL). Never link to mutable branch or tag names—resolve tags to full commit SHAs with `gh api repos/<org>/<repo>/commits/<tag> --jq .sha` or `git ls-remote`.
- **Verify every version range.** Check both sides of each boundary, later relaxations and the actual build systems or variants. Verify generated URLs and retained checksums before adding an override.
- Run the [review gate](../references/preflight.md) on the effective dependencies and consumer edges. Reproduce the failing downstream operation with the proposed fix. Report any necessary changes outside this assignment.
- **Use this order when selecting a fix**
  1. An existing upstream fix—either a newer release we can add, or `patch("<upstream-commit>.patch", sha256=..., when=...)`.
  2. A forward-compatibility bound (`depends_on("foo@:X", when="@:Y")`) placed next to the dependency it constrains.
  3. A minimal recipe change (such as a missing build dependency or configure flag).
- **Keep diffs focused.** Do not reformat unrelated code.
- **Keep recipe comments concise and factual.** Explain *why* a flag or constraint is needed rather than describing how the build tool works.
- **Python compatibility.** Stay within the Python versions supported by the target recipe repository.
- **Checksums.** Use Spack with the assigned recipe repository configured. Verify the selected archive.
  ```bash
  spack -c "repos:builtin:$worktree/repos/spack_repo/builtin" checksum "$pkg" "$version"
  ```

## Verification Before Reporting

1. **Style check**
   ```bash
   cd "$worktree" && ./.ci/style_check.sh "$fork/$branch"
   ```
   If the script requires a local `develop` branch, run `ruff format --diff` and `ruff check` on the files you modified.

2. **Concretization check**

   Verify the failing root spec against your worktree.
   ```bash
   spack -c "repos:builtin:$worktree/repos/spack_repo/builtin" spec "$root_spec"
   ```

3. **Container builds** You do not need to run the full container build—the coordinator will build after integrating your fix. Use only the designated builder for any compilation.

4. **Avoid broad filesystem scans** (such as `find /`); ask Spack for paths instead.

## What to Include in Your Report

When you finish, report:

- **Branch & commits:** the fix branch name, commit SHA(s), and a one-line summary of what each commit changes and why.
- **Root causes:** a one-sentence root cause for each failure, and whether it was introduced by the bump or pre-existing.
- **Gaps:** anything you could not verify or back with permalink evidence, stated plainly.
