import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


script = Path(__file__).resolve().parents[1] / "runner" / "gl-watch.py"
spec = importlib.util.spec_from_file_location("gl_watch", script)
watch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(watch)
PULL = {"head": {"sha": "abc"}}
STATUS = {
    "statuses": [
        {
            "context": "ci/gitlab-ci",
            "state": "pending",
            "target_url": "https://gitlab.spack.io/project/-/pipelines/42",
        }
    ]
}


class WatchTests(unittest.TestCase):
    def setUp(self):
        gh, gl = patch.object(watch, "gh"), patch.object(watch, "gl")
        self.gh, self.gl = gh.start(), gl.start()
        self.addCleanup(gh.stop)
        self.addCleanup(gl.stop)

    def test_once_shows_current_reason_without_polling_gitlab(self):
        reasons = [
            "waiting for all-prechecks check to succeed",
            "This branch's merge-base with develop is newer than the latest commit tested by GitLab",
        ]
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / "state.json"
            for reason in reasons:
                status = dict(
                    STATUS["statuses"][0], target_url="https://github.com/docs", description=reason
                )
                self.gh.side_effect = [PULL, {"statuses": [status]}]
                with (
                    patch.object(watch, "STATE", state),
                    patch("sys.argv", ["gl-watch.py", "--once", "7"]),
                    patch("sys.stdout", new_callable=io.StringIO) as out,
                ):
                    watch.main()
                self.assertIn(reason, out.getvalue())
                self.assertEqual(json.loads(state.read_text())["7"]["reason"], reason)
        self.gl.assert_not_called()

    def test_api_errors_are_unknown(self):
        self.gh.side_effect = [None, PULL, None, PULL, STATUS, PULL, STATUS]
        self.gl.side_effect = [None, {"status": "running"}, [], None]
        for _ in range(4):
            self.assertEqual(watch.snapshot("7")["status"], "unknown")

    def test_real_start_and_successful_prechecks_cached_across_polls(self):
        pipeline = {
            "status": "running",
            "created_at": "2026-12-15T10:01:00Z",
            "started_at": "2026-12-15T10:02:30.100Z",
        }
        check = {
            "name": "all-prechecks",
            "conclusion": "success",
            "completed_at": "2026-12-15T10:00:00Z",
        }
        runs = [
            dict(check, completed_at="2026-12-15T10:03:00Z"),
            dict(check, conclusion="failure", completed_at="2026-12-15T10:02:00Z"),
            check,
        ]
        self.gh.side_effect = [PULL, STATUS, {"check_runs": runs}, PULL, STATUS]
        job = {"id": 5, "name": "build", "stage": "test", "status": "failed"}
        self.gl.side_effect = [pipeline, [{"downstream_pipeline": {"id": 99}}], [], [job]] * 2
        first = watch.snapshot("7")
        self.assertEqual(first["wait_seconds"], 150)
        self.assertEqual(first["failed"][0]["pipeline"], 99)
        self.assertEqual(watch.snapshot("7", first), first)
        self.assertEqual(self.gh.call_count, 5)

    def test_allowed_failure_is_not_a_blocking_job(self):
        self.gh.side_effect = [PULL, STATUS]
        self.gl.side_effect = [
            {"status": "success"},
            [],
            [{"status": "failed", "allow_failure": True}],
        ]
        result = watch.snapshot("7")
        self.assertEqual(result["counts"], {"allowed_failure": 1})
        self.assertEqual(result["failed"], [])

    def test_created_is_not_started(self):
        self.gh.side_effect = [PULL, STATUS]
        self.gl.side_effect = [{"status": "pending", "created_at": "2026-12-15T10:01:00Z"}, [], []]
        self.assertNotIn("wait_seconds", watch.snapshot("7"))

    def test_missing_check_does_not_hide_pipeline_or_trigger_repeated_lookups(self):
        self.gh.side_effect = [PULL, STATUS, None, PULL, STATUS, {"check_runs": []}, PULL, STATUS]
        self.gl.side_effect = [
            {"status": "success", "started_at": "2026-12-15T10:02:30Z"},
            [],
            [],
        ] * 3
        first = watch.snapshot("7")
        self.assertEqual(first["status"], "success")
        second = watch.snapshot("7", first)
        self.assertIsNone(second["wait_seconds"])
        self.assertEqual(watch.snapshot("7", second), second)
