"""Offline GitHub fixtures for the campaign's overlap check."""

import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


script = Path(__file__).resolve().parents[1] / "scripts" / "open_prs.py"
spec = importlib.util.spec_from_file_location("open_prs", script)
prs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prs)
ROOT = "repos/spack_repo/builtin/packages/"


def pull(number, count, **changes):
    return {
        "number": number,
        "changedFiles": count,
        "headRefOid": "head",
        "baseRefOid": "base",
        "baseRefName": "develop",
        **changes,
    }


def page(nodes, count, cursor=None):
    page_info = {"hasNextPage": bool(cursor), "endCursor": cursor}
    data = {"totalCount": count, "nodes": nodes, "pageInfo": page_info}
    return {"data": {"repository": {"pullRequests": data}}}


def recipe(package, change):
    return {
        "filename": ROOT + package + "/package.py",
        "patch": change,
        "additions": int(change.startswith("+")),
        "deletions": int(change.startswith("-")),
    }


class OverlapTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.output = Path(tmp.name) / "open_pr_pkgs.json"
        mock = patch.object(prs, "github")
        self.github = mock.start()
        self.addCleanup(mock.stop)

    def invoke(self, *args):
        with (
            patch("sys.stdout", new_callable=io.StringIO) as out,
            patch("sys.stderr", new_callable=io.StringIO),
        ):
            status = prs.main(list(args))
        return status, out.getvalue()

    def test_paginated_small_prs_need_no_individual_file_requests(self):
        paths = ["_7zip/fix.patch", "_global/package.py", "py_mako/package.py"]
        nodes = [{"path": ROOT + path, "changeType": "MODIFIED"} for path in paths]
        nodes.extend({"path": str(i), "changeType": "MODIFIED"} for i in range(7))
        small = pull(31, 10, files={"totalCount": 10, "nodes": nodes})
        self.github.side_effect = [
            page([small], 2, "next"),
            page([pull(54, 0)], 2),
            page([pull(31, 10), pull(54, 0)], 2),
        ]
        code, text = self.invoke(
            "--output", str(self.output), "7zip", "global", "py-mako", "unrelated"
        )
        self.assertEqual(code, 1)
        self.assertIn("py-mako: #31", text)
        self.assertIn("unrelated: clear", text)
        self.assertEqual(
            json.loads(self.output.read_text()), {"_7zip": [31], "_global": [31], "py_mako": [31]}
        )
        self.assertEqual(self.github.call_count, 3)
        self.assertEqual(self.github.call_args_list[1].kwargs["cursor"], "next")

    def test_bulk_only_blocks_significant_changes_across_file_pages(self):
        files = [{"filename": str(i)} for i in range(99)] + [
            recipe("irrelevant", '+    depends_on("cmake@3:")'),
            recipe("brotli", '+    version("1.2")'),
            recipe("legacy", '-    "1.2",'),
            recipe("hash", '+    sha256="abc",'),
            recipe("old", "-    with default_args(deprecated=True):"),
            recipe("removed", '-    deprecated("1.0", reason="eol")'),
            {"filename": ROOT + "py_xyz/versions.json"},
        ]
        self.github.side_effect = [files[:100], files[100:]]
        self.assertEqual(
            prs.inspect(pull(91, len(files))),
            {
                "brotli": {"version"},
                "legacy": {"version"},
                "hash": {"checksum"},
                "old": {"deprecation"},
                "removed": {"deprecation"},
                "py_xyz": {"versions.json"},
            },
        )
        self.assertIn("page=2", self.github.call_args.args[0])

    def test_arguments_changed_inside_context(self):
        for patch_text, expected in (
            (
                '     deprecated(\n-        "1.0", reason="eol"\n+        "1.2", reason="eol"\n     )',
                {"deprecation"},
            ),
            ("     deprecated=(\n-        False\n+        True\n     )", {"deprecation"}),
            ("     version(\n-        old_release,\n+        new_release,\n     )", {"version"}),
            ('     version(\n         "1.2"\n     )\n-    old()\n+    new()', set()),
            ("     version(\n@@ -42 +42 @@\n-    old()\n+    new()", set()),
        ):
            file = {"patch": patch_text, "additions": 1, "deletions": 1}
            self.assertEqual(prs.reasons(file, "package.py", False), expected)

    def test_rename_checks_both_paths(self):
        old, new = ROOT + "old/package.py", ROOT + "new/package.py"
        renamed = {"filename": new, "previous_filename": old, "status": "renamed"}
        listing = {"totalCount": 1, "nodes": [{"path": new, "changeType": "RENAMED"}]}
        self.github.return_value = [renamed]
        self.assertEqual(set(prs.inspect(pull(5, 1, files=listing))), {"old", "new"})
        self.github.return_value = [renamed] + [{"filename": str(i)} for i in range(10)]
        self.assertEqual(set(prs.inspect(pull(6, 11))), {"old", "new"})

    def test_uncertain_survey_does_not_replace_previous_file(self):
        self.output.write_text("unchanged")
        for patch_text in ("", "+    other = True"):
            file = dict(recipe("unclear", patch_text), additions=2)
            self.github.side_effect = [
                page([pull(9, 11)], 1),
                [file] + [{"filename": str(i)} for i in range(10)],
                page([pull(9, 11)], 1),
            ]
            code, text = self.invoke("unclear", "--output", str(self.output))
            self.assertEqual(code, 2)
            self.assertIn("unclear: #9", text)
            self.assertEqual(self.output.read_text(), "unchanged")

    def test_incomplete_or_changing_inventory_stops_check(self):
        for responses in (
            [page([], 1)],
            [page([pull(4, 1)], 1), []],
            [page([pull(4, 3001)], 1)],
            [page([pull(4, 0)], 1), page([pull(4, 0, headRefOid="new")], 1)],
        ):
            self.github.side_effect = responses
            self.assertEqual(self.invoke("foo")[0], 2)

    def test_clear_and_survey_only(self):
        for args in (["foo"], ["--output", str(self.output)]):
            self.github.side_effect = [
                page([pull(2, 1)], 1),
                [{"filename": ROOT + "bar/fix.patch"}],
                page([pull(2, 1)], 1),
            ]
            self.assertEqual(self.invoke(*args)[0], 0)
        self.assertEqual(json.loads(self.output.read_text()), {"bar": [2]})
