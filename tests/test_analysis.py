"""Survey inputs use Spack names while PR keys use escaped directory names."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class Survey(unittest.TestCase):
    def test_numeric_feed_order_and_blocked_package(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "repology").mkdir()
            inputs = {
                "depgraph": {"7zip": {}},
                "depgraph2": {"7zip": {"all": [], "uncond": []}},
                "ecosys": {"7zip": {"newest_nondep": "1.8"}},
                "providers": {},
                "ci_pkgs": {},
                "authors2y": {},
                "open_pr_pkgs": {"_7zip": [123]},
                "repology/page0": {
                    "project": [
                        dict(repo="spack", srcname="7zip", status="outdated", version="1.8"),
                        dict(repo="other", status="newest", version="1.10"),
                        dict(repo="third", status="newest", version="1.9"),
                    ]
                },
            }
            for key, value in inputs.items():
                (root / (key + ".json")).write_text(json.dumps(value))
            analyze = Path(__file__).resolve().parents[1] / "scripts" / "analyze.py"
            subprocess.run([sys.executable, "-B", analyze, tmp], check=True, capture_output=True)
            [row] = json.loads((root / "rows.json").read_text())
            self.assertEqual(row["newest"], "1.10")
            self.assertEqual(row["open_prs"], [123])
