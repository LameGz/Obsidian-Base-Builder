"""Regression checks for interrupted vault operations and read-only diagnostics."""
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from obb import config
from obb.cli import main
from obb.config import Vault, read_text, write_text
from obb.doctor import doctor
from obb.scaffold import scaffold


class IntegrityChecks(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.v = Vault(Path(temp.name) / "vault", allow_missing=True)
        scaffold(self.v, report=lambda _: None)

    def codes(self):
        return [row["code"] for row in doctor(self.v)]

    def test_stale_update_and_creation_never_overwrite(self):
        p = self.v.folder("projects") / "manual.md"
        write_text(p, "updated manually")
        for expected in ("original", None):
            with self.assertRaises(ValueError):
                config.checked_write(p, "automated", expected)
        self.assertEqual(read_text(p), "updated manually")
        self.assertTrue(config.checked_write(p, "merged", "updated manually"))

    def test_concurrent_cli_writers_share_one_daily(self):
        jobs = []
        for index in range(4):
            source = self.v.root.parent / f"session-{index}.json"
            source.write_text(json.dumps({
                "session_id": str(index), "date": "2026-12-01", "title": "Shared",
                "messages": [{"role": "user", "content": f"hello {index}"}],
            }), encoding="utf8")
            job = subprocess.Popen([sys.executable, "-B", "-m", "obb", "ingest", str(self.v.root),
                                    "--source", str(source)], stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, encoding="utf8")
            jobs.append(job)
        responses = [job.communicate(timeout=45) for job in jobs]
        self.assertEqual([job.returncode for job in jobs], [0] * 4, responses)
        self.assertEqual(len(list(self.v.notes(self.v.folder("sessions")))), 4)
        daily = read_text(self.v.folder("daily") / "2026-12-01.md")
        self.assertEqual(daily.count("<!-- obb:session "), 4)

    def test_promoted_candidate_without_target(self):
        write_text(self.v.folder("candidates") / "orphan.md",
                   "---\nuid: orphan\nreview_status: promoted\n---\n")
        self.assertIn("missing-promotion", self.codes())

    def test_partial_walk_is_never_a_complete_uid_index(self):
        inaccessible = self.v.folder("sessions") / "organized"
        inaccessible.mkdir()
        scandir = os.scandir

        def blocked(path):
            if path == str(inaccessible) or path == inaccessible:
                raise PermissionError(13, "test only", str(path))
            return scandir(path)

        with patch("os.scandir", side_effect=blocked):
            self.assertIn("unreadable-directory", self.codes())
            with self.assertRaises(OSError):
                list(self.v.notes(self.v.folder("sessions")))

    def test_unknown_mapping_and_missing_taxonomy_diagnosed(self):
        write_text(self.v.config_path, '{"folders":{"sessons":"Chat"}}')
        self.v = Vault(self.v.root)
        self.assertIn("unknown-folder-role", self.codes())
        dictionary = self.v.folder("templates") / "_taxonomy.json"
        dictionary.rename(dictionary.with_suffix(".bak"))
        self.assertIn("taxonomy-file", self.codes())
        with self.assertRaises(ValueError):
            self.v.taxonomy()

    def test_incomplete_enabled_plugin(self):
        write_text(self.v.root / ".obsidian/community-plugins.json", '["sample"]')
        write_text(self.v.root / ".obsidian/plugins/sample/manifest.json", '{"id":"sample"}')
        self.assertIn("plugin-entry", self.codes())

    def test_explicit_relative_link_and_nested_list(self):
        write_text(self.v.folder("projects") / "A.md",
                   "- root\n  - child\n    - [[MissingNested]]\n[[./B]]\n"
                   "\n    [[Literal]]\n[[./A]]\n")
        write_text(self.v.folder("resources") / "other" / self.v.folders["projects"] / "B.md", "B")
        broken = [r["message"] for r in doctor(self.v) if r["code"] == "broken-wikilink"]
        self.assertEqual(len(broken), 2, broken)
        self.assertIn("MissingNested", str(broken))
        self.assertIn("B", str(broken))

    def test_revision_fork_and_pending_target_are_reported(self):
        folder = self.v.folder("memory")
        write_text(folder / "old.md", "---\nuid: old\nstatus: active\n---\n")
        for uid in ("A", "B"):
            write_text(folder / f"{uid}.md",
                       f"---\nuid: {uid}\nsource_candidate: c{uid}\nsupersedes: old\nstatus: pending\n---\n")
        codes = self.codes()
        self.assertIn("revision-fork", codes)
        self.assertIn("incomplete-promotion", codes)
        self.assertIn("revision-link", codes)

    def test_invalid_metadata(self):
        write_text(self.v.folder("sessions") / "S.md",
                   '---\ntype: agent_session\nuid: session:foo:s\ntitle_redactions: "0"\n---\n')
        write_text(self.v.folder("memory") / "M.md", "---\nsource_candidate: c\n---\n")
        self.assertIn("invalid-property", self.codes())
        self.assertIn("missing-uid", self.codes())

    def test_canonical_only_cli(self):
        for name in ("trusted", "regular"):
            write_text(self.v.folder("resources") / (name + ".md"),
                       f"---\ncanonical: {str(name == 'trusted').lower()}\n---\nAuditMarker\n")
        with redirect_stdout(StringIO()) as output:
            self.assertEqual(main(["recall", str(self.v.root), "AuditMarker", "--json", "--canonical-only"]), 0)
        self.assertEqual([item["title"] for item in json.loads(output.getvalue())], ["trusted"])

    def test_cli_explicit_export_overwrite(self):
        out = self.v.root / "export"
        write_text(out / "AGENTS.md", "custom")
        with redirect_stdout(StringIO()):
            self.assertEqual(main(["integrate", str(self.v.root), "--target", "codex",
                                   "--out", str(out), "--overwrite"]), 0)
        self.assertNotEqual(read_text(out / "AGENTS.md"), "custom")
