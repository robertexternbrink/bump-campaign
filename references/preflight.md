# Review a candidate before spending a build slot

Use Python 3.9+ with `packaging` and a TOML reader (`tomllib`, `tomli` or the vendored equivalent). Use the repository's pinned Spack for `spack python`. Work in a clean, trusted, disposable checkout. Spack imports recipe code. The helpers never run code or commands from a release archive or reviewer comment.

## Before editing

Check the current upstream tree and open PRs, including bulk edits. Set `toolkit` to the skill root, `repo` to the clean spack-packages checkout and `work` to a private directory outside it. Configure Spack to use only the intended builtin repository with a separate metadata cache for each checkout. Run these commands on the unchanged base.

```bash
spack python "$toolkit/scripts/review_index.py" --repo "$repo" --output "$work/base.json"
spack python "$toolkit/scripts/review_gate.py" --repo "$repo" --base "$work/base.json" \
    --plan py-example > "$work/plan.json"
```

Index once per base. Pass several package names to `--plan`. Verify absent names against upstream. This inventory includes effective conditional, virtual, inherited and build-only edges. Inventory success means only that the plan was generated.

If the workspace provides reviewed regression cases, pass `--cases /absolute/path/to/REVIEW_CASES.json` on **both** the plan and the final candidate. Plan an exact proposed release with `--plan py-example@2.0` to test it before editing. A case applies when either package is in scope and a stable trigger release is present. Every matching active consumer version is checked. For example, an entry in this JSON array can record a proven incompatibility.

```json
[
  {
    "trigger": "py-example@2",
    "consumer": "py-client@:1.2+io",
    "requires": "py-example@:1",
    "types": ["build", "run"],
    "source": "https://example.org/project/migration/2"
  }
]
```

Recheck the linked sources, actual feature use and relevant release lines. Retire a case when the evidence changes. Treat unexpected packages or an empty match as a reason to check identity and scope. A case file supplies data only.

Collect evidence outside the checkout. For an existing recipe, run the plan again with `--evidence "$work/preview.json"` to project the releases in `inputs` onto the unmodified declarations. Set `head` to the base SHA. This finds many missing requirements before preparing a local diff. Test evidence normally remains outstanding at this stage. Defer missing prerequisites or order them first in a joint PR. Never rely on unrelated staging branches, later commits or a development version to supply a released dependency.

## Verify the candidate

Repeat the checks against the actual candidate, including the tested CI parent and the current integration base when different. Use a linear history of one local commit per package. Use a new process and cache after changing a checkout. Generate the base index from the matching parent. Run once before builds to identify missing work and again after verification.

```bash
spack python "$toolkit/scripts/review_gate.py" --repo "$repo" --base "$work/base.json" \
    --evidence "$work/review.json" > "$work/findings.json"
```

The following example illustrates the local evidence format. Replace every example value. Omit evidence on the first diagnostic pass to list unverified obligations.

```json
{
  "head": "<full candidate Git SHA>",
  "packages": {
    "py-example": {
      "upstream": ["https://example.org/project/releases/2.0"],
      "inputs": {"2.0": {"path": "/work/verified/example-2.0"}},
      "security": {
        "checked": ["1.9", "2.0"],
        "sources": ["https://example.org/project/security"],
        "advisories": []
      },
      "requirements": [
        {"spec": "py-example@=2.0", "requires": "gdal@3.6:", "types": ["link", "run"]}
      ],
      "consumers": {
        "py-client": {
          "outcome": "bounded",
          "evidence": "client 1.2 needs the old API, tested with 1.9. See client.log",
          "cases": [
            {"spec": "py-client@=1.2+io", "requires": "py-example@:1",
             "types": ["build", "run"], "incompatible": "2.0"}
          ]
        }
      },
      "tests": [
        {"spec": "py-example@=2.0", "exercise": "read and write a dataset",
         "result": "pass", "log": "example-2.0.log"}
      ]
    }
  }
}
```

- **Inputs.** Supply verified, unpacked source directories or the exact JAR. Keep the resolved URL and archive digest with the evidence. Include retained releases on both sides of changed boundaries. Check the first affected release using intervening tags even when those tags are absent from Spack. Review non-stable version changes under `other_versions_review`. Keep local evidence private.
- **Python.** Compare sdist `pyproject.toml`, `PKG-INFO` and wheel metadata. Check backend changes, exposed extras and removed runtime inputs. Setuptools first supports [PEP 639 license metadata in 77](https://setuptools.pypa.io/en/latest/history.html#v77-0-0). Resolve dynamic fields, aliases, compound markers and host-specific choices against the actual target. Inspect native headers, build probes, linker inputs and minimum supported host Python separately.
- **Toolchains.** For Rust, add `cargo` under the version input with `target` and `metadata` from [Cargo metadata](https://doc.rust-lang.org/cargo/commands/cargo-metadata.html) using `--format-version 1 --locked --offline --filter-platform TARGET` and the recipe's features. For a virtual workspace set `root` to the selected member ID. Repeat for relevant targets. For Java inspect the shipped JAR and verify its launcher with the declared minimum. Check default language standards against code used by the new release.
- **Consumers.** Identify removed interfaces and formats even on patch releases. Record `compatible` with a representative build and functional test, `unaffected` with source or configuration evidence, or `bounded` with the incompatible version and exact boundary cases. Inspect all configurations, including optional and virtual edges. Declare required floors and ceilings in `requirements` and `cases` based on primary evidence. The checker compares them against effective Spack directives. Verify a non-deprecated fallback, successful solves and rejection of the incompatible combination. Include necessary consumer fixes in the same outgoing change.
- **Advisories.** Use the [release coverage record](advisories.md) for all stable versions, including newly added, preferred and older supported lines. Check project releases and fixes as well as databases. The helper validates supplied records and derives newly deprecated versions from the diff. It cannot discover omitted advisories or certify patch effectiveness.
- **Tests.** Record actual results for each new active release. Exercise the default and affected variants, build systems, older releases and development branches. Test the installed program, file permissions, generated helpers and interpreter paths. Compile and link a minimal client with the installed pkg-config flags and CMake targets. Verify dependency search order, library identity and the affected runtime operation. Check skipped tests and optional features. Separate prerequisite failures from regressions by testing the same consumer with each provider.

Exit 0 means the supplied checks passed for the requested mode. Exit 1 lists blockers and review holds. Exit 2 means the check is incomplete. Investigate conservative findings with exact source and DAG evidence. Do not mask an unknown with an empty list or a guessed outcome. Keep unresolved cases out of automatic submission. The checker validates records. It cannot authenticate test logs or infer arbitrary API breaks. Still run source verification, the Spack solver and audit, builds, review and the final open-PR check. Before reporting a fix, compare the remote head and actual changed paths with the approved series.
