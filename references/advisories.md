# Review advisory coverage

`scripts/advisory_coverage.py` checks the consistency of evidence you supply. It works offline. An empty result means the record passed these checks. It cannot establish that the review found all advisories.

Call `check(versions, evidence)` with every stable release in the final recipe. For each exact version string, provide the boolean `deprecated` and `preferred` flags as evaluated by Spack. Check every retained release, including older maintenance lines. Treat unresolved conditional flags as unknown. Compare the old and new recipes to populate `newly_deprecated`.

This fictional example keeps two release lines usable.

```json
{
  "checked": ["1.8", "1.9", "2.0"],
  "sources": ["https://example.org/project/security"],
  "advisories": [
    {
      "id": "EXAMPLE-1",
      "source": "https://example.org/project/security/1",
      "affected": ["1.8", "2.0"],
      "fixed": ["1.9"],
      "patched": ["2.0"]
    }
  ],
  "maintenance_lines": {"1.x": ["1.8", "1.9"], "2.x": ["2.0"]},
  "newly_deprecated": ["1.8"]
}
```

- Require `checked`, nonempty HTTPS `sources` and an explicit `advisories` list. Use `[]` only after checking the project, advisories and release notes. An empty search or missing source is insufficient. Put outstanding questions in `unknown` to hold the change.
- For each advisory, confirm project identity, component, platform, bundled versions and exact affected intervals against the primary source. Record its ID and source. Expand `affected` and `fixed` to exact **packaged** releases only. Keep the upstream intervals, first fixed releases and published severity in the review record. Mark an affected release `patched` only after verifying the fix, checksum, conditions and tests for that version. A backport covers only its listed advisory.
- Include `maintenance_lines` for every line that must remain usable. Use upstream support commitments and actual consumer bounds to determine membership. A fix confined to a different line does not satisfy that requirement. Supply `eol` as a map of exact versions to upstream HTTPS evidence for end-of-life deprecations.
- Treat each returned `code` and `message` as a hold. Check constrained consumers before deprecating releases. If no usable fix remains, preserve the available release, report the gap and investigate a backport or a compatible fixed release. Recheck all sets after changing the recipe.
