import json
from pathlib import Path
from datetime import date, timedelta
from contextlib import redirect_stdout
from io import StringIO
import tempfile
import unittest

from obb.cli import main
from obb.config import Vault, write_text
from obb.doctor import doctor
from obb.scaffold import scaffold


class DoctorTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "vault"
        self.vault = Vault(self.root, allow_missing=True)
        scaffold(self.vault, report=lambda _: None)

    def test_governance_report_and_read_only(self):
        self.assertEqual(doctor(self.vault), [])
        secret = "ghp_" + "A" * 30
        stale = (date.today() - timedelta(days=19)).isoformat()
        paths = {
            "active": self.vault.folder("projects") / "活动项目.md",
            "peer": self.vault.folder("resources") / "来源.md",
            "oversize": self.vault.folder("areas") / "超大文件.md",
            "orphan": self.vault.folder("areas") / "孤立.md",
            "inbox": self.vault.folder("inbox") / "旧收件.md",
            "candidate": self.vault.folder("candidates") / "候选.md",
            "asset": self.vault.folder("attachments") / "样例.png",
            "config": self.root / ".obsidian/community-plugins.json",
            "manifest": self.root / ".obsidian/plugins/calendar/manifest.json",
        }
        fixtures = {
            "active": f'---\nuid: repeated\ndomain: invalid\nsubdomain: missing\n'
                      f'content_type: unknown\n---\n[[来源#标题|别名]] [[未知#段落|别名]] ![[样例.png]]\n'
                      f'`[[忽略内联]]`\n~~~python\n[[忽略围栏]]\n~~~\n<!-- [[忽略注释]] -->\n{secret}\n',
            "peer": '---\nuid: repeated\n---\n# 标题\n',
            "oversize": "文" * (175 * 1024),
            "orphan": "# 孤立",
            "inbox": f"---\ncreated: {stale}\n---\n",
            "candidate": "---\nreview_status: pending\n---\n",
            "asset": "test fixture",
            "config": '["calendar"]',
            "manifest": '{"id":"calendar-beta"}',
        }
        for name, content in fixtures.items():
            write_text(paths[name], content)
        self.vault.folder("archive").rmdir()
        before = {path: path.read_bytes() for path in self.root.rglob("*") if path.is_file()}
        report = doctor(self.vault, stale_days=14)
        codes = {issue["code"] for issue in report}
        self.assertTrue({
            "missing-directory", "plugin-id-mismatch", "calendar-id", "duplicate-uid", "broken-wikilink",
            "invalid-taxonomy", "secret", "oversized-note", "stale-inbox", "pending-candidate", "orphan-note",
        } <= codes)
        broken = [issue for issue in report if issue["code"] == "broken-wikilink"]
        self.assertEqual(len(broken), 1)
        self.assertIn("[[未知]]", broken[0]["message"])
        self.assertNotIn(secret, json.dumps(report))
        orphans = {issue["path"] for issue in report if issue["code"] == "orphan-note"}
        self.assertIn(self.vault.relative(paths["orphan"]), orphans)
        self.assertNotIn(self.vault.relative(paths["inbox"]), orphans)
        self.assertNotIn(self.vault.relative(paths["peer"]), orphans)
        self.assertEqual(before, {path: path.read_bytes() for path in self.root.rglob("*") if path.is_file()})
        with redirect_stdout(StringIO()) as output:
            self.assertEqual(main(["doctor", str(self.root), "--json"]), 1)
        self.assertGreater(json.loads(output.getvalue())["summary"]["error"], 0)

    def test_warning_only_strict_exit(self):
        write_text(self.vault.folder("projects") / "Project.md", "[[Missing]]\n")
        with redirect_stdout(StringIO()):
            self.assertEqual(main(["doctor", str(self.root)]), 0)
            self.assertEqual(main(["doctor", str(self.root), "--strict"]), 1)

    def test_calendar_release_ids_are_checked_against_installed_manifest(self):
        config = self.root / ".obsidian/community-plugins.json"
        manifest = self.root / ".obsidian/plugins/calendar-beta/manifest.json"
        write_text(config, '["calendar"]')
        write_text(manifest, '{"id":"calendar-beta"}')
        self.assertIn("calendar-id", {issue["code"] for issue in doctor(self.vault)})
        write_text(config, '["calendar-beta"]')
        write_text(manifest.with_name("main.js"), "// installed entry point")
        self.assertEqual(doctor(self.vault), [])
