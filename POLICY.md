# Version-Bump Campaign Policy

This document defines how packages are prioritized, how individual bump commits are written and verified, how the containerized build loop is configured, and how changes are batched for upstream submission.

The survey scripts expect a populated survey directory. Supply the lockfiles, release and advisory data, dependency graphs, two-year author counts and a current PR index. Missing inputs mean the corresponding evidence is unknown.

## 1. Prioritization & Package Importance

Because Spack has no install telemetry, package importance is approximated using five complementary signals:

| Signal | What it measures | Source |
| --- | --- | --- |
| `ci` | Binary cache presence: number of CI stacks whose concrete lockfile includes the package | `develop` CI generate-job artifacts |
| `ddeps` | Direct fan-in: direct dependents across all edge types (virtuals expanded to providers; `c`/`cxx`/`fortran` excluded) | Package recipes |
| `tdeps` | Hard transitive fan-in: transitive dependents over unconditional `link`/`run` edges only | Package recipes |
| `authors` | Active maintenance demand: distinct contributors to the recipe in the last 2 years (excluding bulk commits touching >5 packages) | `git log` |
| `distros` | Broader ecosystem adoption: number of Repology repositories packaging the project | Repology |

> **Note:** Transitive dependents over *all* edges are not informative because conditional dependencies create a single giant cycle that gives core libraries identical scores.

### Importance Tiers

Each package is assigned the highest tier satisfied by any of its signals:

- **T1 (Core):** `ci >= 5`, `tdeps >= 200`, `ddeps >= 100`, `authors >= 6`, or part of a bootstrap / `build_systems` stack.
- **T2 (Shipped / Used):** `ci >= 1`, `tdeps >= 20`, `ddeps >= 20`, `authors >= 3`, or `distros >= 80`.
- **T3 (Secondary):** `ddeps >= 5`, `authors >= 2`, or `distros >= 30`.
- **T4 (Long Tail):** Everything else.

### Outdatedness & Security Signals

- **Repology outdatedness** is measured as `outdated / (outdated + newest)`. Spack-only packages and rolling/dev-only projects are excluded. Be aware that Repology produces false positives (roughly 1 in 9 in T1) due to mismatched project mappings or differing version schemes (for example, readline/bash patchlevels, `libedit`, `xproto`, `gnuconfig`, `qt` vs. Qt 6, or vendor toolchains). Verify releases upstream. A feed's string ordering can place 1.9 after 1.10.
- **Repology `vulnerable` flag** uses NVD CPE matching and can be noisy—it also flags packages already on the newest release when CVEs are unfixed or disputed. Only treat a package as actionable when it is both `vulnerable` *and* `outdated`, and a fixed release is confirmed upstream.
- **OSV.dev** provides accurate vulnerability data for Python (`pypi=`) and R (`cran=`) packages by querying their newest non-deprecated Spack version.

### Priority Queue (`queue.csv`)

- **P0:** Confirmed fixable security vulnerability in T1, or in T2 with `ci >= 1` or `authors >= 3`.
- **P1:** Outdated T1 packages.
- **P2:** Outdated T2 packages shipped in CI or actively maintained, plus security fixes in the rest of T2.
- **P3:** Remaining outdated T2 packages. T3 and T4 are out of scope unless pulled in as dependencies.

### Excluded Toolchains

Skip maintainer-coordinated toolchains unless their maintainers explicitly request updates: `gcc`, `llvm*`, `rust*`, `cuda`, `rocm`/`hip*`, `intel-oneapi-*`, `python`, `openmpi`/`mpich`, and `boost`. They follow their own release processes and typically have active PRs already.

## 2. Avoiding overlap with open PRs

Refresh GitHub `spack/spack-packages` before editing, before pushing and when resuming an old candidate. Compare the target package with the latest `develop`. If the release already landed, retire the candidate. A changed recipe needs a fresh diff and review.

1. Use `python3 scripts/open_prs.py PACKAGE ...`. It checks all open PRs, paginates changed files and includes renamed paths. Supplement it with `gh pr list --repo spack/spack-packages --state open --search "PACKAGE in:title"`. Titles alone miss bulk changes.
2. Any package path touched in a PR of at most ten files blocks a duplicate. In larger PRs inspect the actual additions and deletions. Version entries, checksums, deprecations, `versions.json` and recipe additions, removals or renames block overlap. Unrelated mass refactors can coexist after checking the diff. Inspect nonstandard version tables and multiline edits manually if needed.
3. Exit 0 means no blockers for the named packages, 1 identifies conflicts, 2 means verification is incomplete. Hold affected work on missing or truncated data. Refresh after a transient failure. Record the PR number and reason. When revising an existing PR, account for its own number separately and still check every other hit.
4. When a candidate is blocked, continue with independent packages. Recheck after the competing PR closes or merges. Keep unresolved blockers out of the publishable count.

## 3. Rules for a single bump

### Preflight

Follow the [review gate](references/preflight.md) before editing and on the actual candidate, including each member of a bulk change. Verify that every new dependency has a real in-tree consumer or include the consumer with it. Validate each commit with only earlier commits available. A green build against an integration branch can hide a missing prerequisite. Check for at least one usable stable provider under the combined bounds.

### Release selection

Start with the latest stable upstream release applicable to the recipe. Check the project's release series, package identity and existing versions using Spack version semantics. Skip intermediate releases and automatic backfills of older series. Preserve existing versions. Add another maintained release only for a documented need such as an exact downstream pin, a supported branch requested by the user or a dependency ceiling. Name the affected consumer and constraint. Distinguish multiple platform artifacts of one release from separate upstream releases.

For a recipe that builds a subdirectory or bundled component, compare the current and proposed upstream tags. Check the component's own version, the files the recipe builds or installs, and any shared build inputs outside that directory. If the component is unchanged, skip the bump and record both tags and the evidence. For example, Vim tags `v9.2.1054` and `v9.2.1523` have identical `src/xxd` trees and the same `xxd` version string. Keep the recipe's version scheme unless a change is agreed separately.

Keep one package per commit. Keep unrelated fixes, changes of maintainership, removals of `preferred=True`, new variants and cleanup separate. Do not assign maintainers based on past drafts. Check `spack maintainers --unmaintained` or the current recipe when grouping by ownership.

### Source selection and checksums

Inspect the unchanged recipe's URL template, mixins, redirects and version hooks before adding any override. With Spack configured for the intended checkout, run this from the toolkit in separate processes before and after the edit.

```bash
spack python scripts/source_urls.py "$pkg" "$version" --expect-dir "$recipe_dir"
spack checksum "$pkg" "$version"
```

- The first command reports the actual fetcher and compares `url_for_version()` and `all_urls_for_version()` across retained releases and requested targets. Inspect a mismatch with matching, abstract and differently versioned specs. A URL comparison provides no evidence about archive bytes.
- Verify that the final recipe fetches the intended archive with the recorded SHA-256. Test without a cache masking a broken source. An HTTP success, release page digest or checksum discovered via a different URL is insufficient.
- If the original resolution works, add only the version and checksum. Before dropping redundant `url=` entries, compare all affected releases both individually and with all proposed removals applied. Spack may extrapolate from a neighboring release.
- Keep each recipe URL in one string literal even if it exceeds the line length limit. Never split a URL into adjacent strings. Run `ruff check` and `ruff format --check` on the edited recipe. To spot split URLs, run `ruff check --select ISC001,ISC002 --config 'lint.flake8-implicit-str-concat.allow-multiline=false' "$recipe_dir/package.py"` and inspect only the changed URLs in this extra check.
- Prefer the package URL for a permanent move. Use `url_version()` for version spelling and `url_for_version(self, version)` for a real archive, host, author or format boundary. Compare the **argument** (e.g. `version >= Version("1.86")`). A test against `self.spec` can select another release's archive. Keep a per-version `url=` for a verified one-off exception. Retry transient failures before changing a source.
- For a source migration, check **every** affected historical checksum and platform. Release tarballs and tag archives may differ in generated files, contents or compression. Identify the reason before accepting a new digest, recalculate with Spack and validate affected builds. If the bytes change at an unchanged URL, investigate provenance and hold any unexplained mismatch. Preserve verified exceptions when needed. Classify migrations and hook edits as recipe changes.

### Dependencies, patches and comments

- Compare upstream build metadata at the previous and proposed releases. For changed bounds, find the last release with the old rule and the first with the new rule. Also check intervening releases for relaxations or reversals. Keep pinned source links with line numbers in review evidence. Resolve tags to full commit SHAs, for example with `gh api repos/OWNER/REPO/commits/TAG --jq .sha`.
- Check which declared versions, development branches, variants, build systems and platforms actually match. Use `when="@0.19:"` only if the requirement begins at 0.19 and continues. Separate exact-version conditions need evidence of a gap. Bound temporary changes at both ends. Test the nearest releases on each side and the latest one. Check older specs for needless dependencies, even when they build successfully.
- Spack combines matching constraints. An unconditional build dependency on `go` plus a conditional minimum for newer releases can be correct. Remove duplicate lines that impose no extra constraint. Two unconditional dependencies require both providers. Check which backends the recipe enables before translating an upstream “or”. Use a positive `requires()` for an actual requirement when it expresses the rule directly. Scope it to the relevant platform or build system.
- Use version prefixes or ranges in recipes. Justify patch-level pins or `@=` with source evidence. Exact matches exclude custom suffixes. Use `%` to match a direct dependency when required and `^` for a dependency anywhere in the DAG. Verify the resulting specs.
- Prepare independent prerequisite fixes separately and recheck consumers after those changes land. Keep optional documentation, test extras and incidental variants out of a simple bump.
- Prefer an upstream fix. If a patch is necessary, describe the failing behavior, who observes it, why the change works and the affected releases. Place a short, readable comment next to a non-obvious workaround. Verify lockfile-derived resources, including nested versions and digests, and explain why an offline build needs them.

- Check the release archive's backend, extras, markers, lockfile, generated files and native headers. Verify ABI and toolchain requirements against the actual code. Check installed metadata, executable permissions and runtime paths in the default configuration, relevant variants and affected development versions.
- Preserve viable virtual providers. Apply implementation-specific requirements to the selected provider and test alternatives. Verify a concrete dependency is actually required before replacing a virtual.

### Forward compatibility

Check upstream changes for removed APIs, formats, supported configurations or defaults on every bump, even across minor and patch releases. A successful provider build alone cannot establish compatibility. Follow [Spack's compatibility guidance](https://spack.readthedocs.io/en/latest/packaging_guide_creation.html#specifying-backward-and-forward-compatibility).

1. For a known or suspected break, run `spack python scripts/forward_compat.py PACKAGE ... --expect-repo /path/to/repos/spack_repo/builtin` against the intended checkout. Review inherited, conditional and build-only dependencies too. Examine virtual matches against the actual provider, including its conditions. The output lists possible consumers and all their declared versions. Verify applicability separately.
2. Identify exactly which releases and configurations still use the incompatible interface. Check upstream code or reproduce the failure. Inspect existing constraints and the last working and first incompatible releases. A major version change alone is insufficient evidence.
3. Add a narrow upper bound in each affected consumer as a separate `depends_on` next to the original, preserving its types, lower bounds and applicable conditions. For example, when only consumer versions through 1.2 require the old build format, add `depends_on("py-flit@:3", when="@:1.2", type="build")` next to the existing build dependency. Keep a safe compatible provider release non-deprecated.
4. Include these bounds in the same PR as the breaking bump, one commit per changed package. Check §2 for every path. Verify that affected specs still concretize with a supported release, exclude the incompatible combination and test unaffected versions with the new release where applicable. Hold incomplete updates, including in bulk, and report conflicts with review or grouping requirements.

### Advisories and deprecations

Collect [release coverage evidence](references/advisories.md) across the complete recipe, including older maintained series and the proposed default. Compare distribution advisories with upstream advisories and releases, including fixes without identifiers. Validate platform and component scope. A registry may cover a different release series. Check for maintained patch releases before retiring a whole series.

Match the exact project, packaged releases, platform and affected intervals to a primary advisory. Compare versions before and after the proposed diff. Keep the affected set, first fixed release, links and published severity in the review record. Check project advisories, GHSA, OSV and NVD for missing information. Use `unrated` when no rating is published.

- Only claim a security fix if the change fixes a real exposure in the recipe. Omit unrelated advisories from the commit and PR.
- Deprecate affected or upstream-EOL versions when a usable replacement remains. Inspect reverse dependencies and version ceilings first. If a dependent would be stranded, document the blocker and arrange the dependent fix first. If no fixed release exists, flag the risk and keep a usable version available.
- Preserve old entries. Group three or more identical deprecations with `with default_args(deprecated=True):` where supported. Verify the resulting version metadata, including any nested conditions.

## 4. Build Verification Loop

- **Container image:** Run builds in the pinned `ghcr.io/spack/linux-gnu:<tag>` image used by Spack CI, with a Spack checkout that includes the new installer and Landlock sandbox. The image has a minimal `/usr` and provides ~170 tools via `/opt/view` on `PATH`, while intentionally omitting `perl`, `diff`, `cmp`, and `m4`.
- **Single environment:** Use one environment with `concretizer: unify: false` and `reuse: false`. Workers only run `spack add <pkg>@=X.Y.Z` (never concretize directly). A single runner process loops over concretizing new roots and launching `spack install` passes. Failures are handed back with their build logs.
- **Sandbox:** Enable Spack's Landlock sandbox (`installer: new`, `sandbox: {enable: true, allow_read: ["/"], allow_network: false, allow_write: ["/tmp", "/dev/shm"]}`). Writes are restricted to the build stage, install prefix, `$TMPDIR`, `/tmp`, and `/dev/shm`, so out-of-prefix writes and unexpected network calls fail immediately.
- **Memory management:** On hosts with limited RAM or `systemd-oomd`, use four layers of protection:
  1. **Hard container memory limit with no swap** (`--memory=<cap> --memory-swap=<cap>`, no `memory.high`). Throttling or swapping can sustain high memory pressure and cause `systemd-oomd` to kill the entire container; a hard cap ensures the kernel OOM-kills only the offending build process inside the container.
  2. **PSI-aware jobserver governor (`governor.py`).** Expose an outer jobserver via `MAKEFLAGS=--jobserver-auth=fifo:...`. The governor withholds tokens whenever cgroup `memory.pressure` (PSI) rises and returns them once pressure drops, throttling jobserver-aware tools (`make`, `ninja >= 1.13`, `cargo`).
  3. **Isolated retries for non-compliant builds.** Build systems that ignore the jobserver (such as Bazel, large LTO links, or `nvcc`) are caught by layer 1. When cgroup `memory.events` records an `oom_kill` or a build log shows `Killed signal terminated program`, retry that spec alone at `-j4`. Move packages that OOM twice onto the `HEAVY` list so they build in isolation.
  4. **Disk-backed temp space.** Point `TMPDIR` and Spack's build stage at disk rather than an in-memory `/tmp` tmpfs.

### Verification for review

Use the repository's CI-pinned Spack, supported recipe syntax and formatting checks. Check `git diff --check`, Ruff lint and format, and applicable `spack audit packages`, `configs` and `externals` in the intended checkout. Concretize the exact target and the relevant boundary cases. Confirm the installed version, recipe tree and DAG hash on the authorized builder. Record the build configuration, test scope and limitations. A green combined build can hide another unmerged package change. Check each upstream candidate on its own.

## 5. Human review and submission

Follow the [Spack AI Usage Policy](https://github.com/spack/governance/blob/main/AI-POLICY.md), repository instructions and the current PR template. Keep the human contributor as author of record. Preserve legitimate human attribution. Do not add AI co-authors or sign a DCO for the contributor. Use `Assisted-by: OpenAI Codex` on Codex-written campaign commits. Identify the actual tool if another assistant contributed.

If AI wrote recipe code, commit text or PR text, include the checked disclosure `- [x] AI tools generated part of this PR` and a brief accurate description of its contribution. The human contributor reviews and understands the change and posts upstream replies. Draft replies when requested. A generated trailer, build, approval of a different revision or fork review cannot substitute for human review of the final change.

Use [review and submission](references/submission.md) for message examples, release gates, scheduling and GitLab verification. Publish upstream only within the user's explicit authorization. Never infer permission to merge, close, force-push or reply from permission to open a PR.
