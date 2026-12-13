"""Offline tests for the workflow helpers. No public API calls or pushes."""

import hashlib
import os
import unittest
from contextlib import chdir
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import get_args
from unittest.mock import Mock, patch

from checks import healthcheck, readme, release


class AutomationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(chdir(self.root))

    def test_guide_checks(self):
        guide = "[CI](https://github.com/org/repo/actions/workflows/ci.yaml/badge.svg)\n```python\nx = 1\n```\n"
        Path("README.md").write_text(guide)
        ja = Path("README.ja.md")
        ja.write_text(guide)
        readme.check(self.root)
        for broken in (
            guide.replace("x = 1", "x = 2"),
            guide.replace("x = 1", "x ="),
            guide + "v1.2.3",
            guide + "[link](./missing.md)",
        ):
            ja.write_text(broken)
            with self.assertRaises((SyntaxError, ValueError)):
                readme.check(self.root)

    def test_version_and_tag_safety(self):
        # Exercise real git against a disposable local remote.
        release.git("init", "-q", "--bare", "remote")
        release.git("init", "-q", "source")
        with chdir("source"), patch.dict(os.environ, GITHUB_OUTPUT="outputs"):
            git = release.git
            git("remote", "add", "origin", "../remote")
            git("config", "user.email", "test@example.org")
            git("config", "user.name", "CI test")
            Path("setup.py").write_text('    version="1.0.9",')
            git("add", "setup.py")
            git("commit", "-qm", "base")
            git("tag", "v1.0.9")
            release.plan("HEAD", "1.0.9")
            self.assertFalse(Path("outputs").exists())
            with self.assertRaises(ValueError):
                release.plan("HEAD", "1.0.8")
            git("commit", "--allow-empty", "-qm", "feat: new API")
            release.plan("HEAD~1", "1.0.10")
            self.assertEqual(Path("outputs").read_text(), "version=1.0.10\nprevious=1.0.9\n")
            release.tag("1.0.10")
            git("fetch", "-q", "--tags")
            release.tag("1.0.10")
            git("commit", "--allow-empty", "-qm", "another change")
            with self.assertRaises(ValueError):
                release.tag("1.0.10")

    @patch("checks.release.time.sleep")
    @patch("checks.release.subprocess.run")
    @patch("checks.release.requests.get")
    def test_partial_upload_and_retries(self, get, run, sleep):
        Path("dist").mkdir()
        items = []
        for suffix in ("-py3-none-any.whl", ".tar.gz"):
            name = "keibascraper-1.0.1" + suffix
            Path("dist", name).write_bytes(b"sample")
            items.append(
                {
                    "filename": name,
                    "digests": {"sha256": hashlib.sha256(b"sample").hexdigest()},
                    "yanked": False,
                }
            )
        get.return_value.json.side_effect = [{"urls": items[:1]}, {"urls": items}, {"urls": items}]
        release.publish("1.0.1")
        release.publish("1.0.1")
        run.assert_called_once()
        command = run.call_args.args[0]
        self.assertIn("dist/" + items[1]["filename"], command)
        self.assertNotIn("dist/" + items[0]["filename"], command)
        with self.assertRaises(ValueError):
            release.missing({items[0]["filename"]: "wrong"}, items[:1])

    @patch.dict(os.environ, GITHUB_REPOSITORY="test/example", GH_TOKEN="mock")
    @patch("checks.release.git", return_value="fix(parser): Handle blanks\nfeat: New API\nMisc")
    @patch("checks.release.requests")
    def test_release_create_retry_and_mismatch(self, api, git):
        api.get.return_value.status_code = 404
        api.post.side_effect = lambda url, **kw: Mock(
            json=lambda: {**kw["json"], "html_url": "https://example.org"}
        )
        release.github("1.0.0", "1.0.1")
        fields = api.post.call_args.kwargs["json"]
        for section in ("Features", "Bug fixes", "Other changes"):
            self.assertIn("## " + section, fields["body"])
        api.get.return_value.status_code = 200
        api.get.return_value.json.return_value = {**fields, "html_url": "https://example.org"}
        release.github("1.0.0", "1.0.1")
        api.get.return_value.json.return_value["draft"] = True
        with self.assertRaises(ValueError):
            release.github("1.0.0", "1.0.1")
        api.post.assert_called_once()

    def test_live_check_skips_only_unpublished_entries(self):
        client = Mock()
        client.race_list.side_effect = [[healthcheck.DERBY], [], [healthcheck.DERBY]]
        result = ({"race_id": healthcheck.DERBY, "payouts": [1]}, [{"rank": 1, "horse_id": "1"}])
        horse = ({"horse_id": "1", "sire_name": "S", "dam_name": "D"}, [1])
        odds = dict.fromkeys(get_args(healthcheck.ks.BetType), (1,))
        odds.update(race_id=healthcheck.DERBY, source_time=None)
        client.load.side_effect = [result, horse, odds, result, horse, {**odds, "win": []}]
        day = date(2026, 12, 1)
        healthcheck.check(client, day)
        client.race_list.assert_called_with(2026, 12, 5)
        with self.assertRaisesRegex(ValueError, "win"):
            healthcheck.check(client, day)
