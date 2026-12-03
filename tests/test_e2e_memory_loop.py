import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from obb.config import Vault, read_text, write_text
from obb.frontmatter import Note


class MemoryLoopTests(unittest.TestCase):
    def test_cli_memory_loop_and_revision(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            root = work / "知识库"

            def cli(command, *arguments):
                result = subprocess.run(
                    [sys.executable, "-m", "obb", command, str(root), *map(str, arguments)],
                    capture_output=True, text=True, encoding="utf-8", timeout=20,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                return result.stdout

            cli("init")
            vault = Vault(root)
            fixture = work / "session.json"
            write_text(fixture, json.dumps({
                "host": "generic", "session_id": "calendar-demo", "date": "2026-01-04",
                "messages": [{"role": "assistant", "content": "决定：Calendar 插件 calendar-beta 标记一，核对插件目录。"}],
            }, ensure_ascii=False))
            self.assertIn("created", cli("ingest", "--source", fixture))
            first = next(vault.notes(vault.folder("sessions")))
            self.assertIn("unchanged", cli("ingest", "--source", fixture))
            self.assertEqual(list(vault.notes(vault.folder("sessions"))), [first])
            cli("distill")
            candidate = next(vault.notes(vault.folder("candidates")))
            cli("promote", candidate, "--to", "evergreen", "--domain", "cs", "--subdomain", "systems")
            old = json.loads(cli("recall", "Calendar 插件 calendar-beta", "--json"))[0]
            self.assertTrue(old["canonical"])
            self.assertEqual(old["source_session"], vault.link(first))
            candidate_meta = Note(read_text(candidate)).properties
            self.assertEqual(candidate_meta["review_status"], "promoted")
            self.assertEqual(candidate_meta["promoted_to"], old["wikilink"])
            revised = work / "revision.json"
            write_text(revised, json.dumps([{
                "title": "Calendar 插件 calendar-beta 修订",
                "summary": "Calendar 插件 calendar-beta 标记二，同时核对目录、启用项与 manifest。",
                "source_session": vault.link(first), "domain": "cs", "subdomain": "systems", "confidence": 1,
            }], ensure_ascii=False))
            cli("distill", "--from-json", revised)
            new_candidate = next(path for path in vault.notes(vault.folder("candidates")) if path != candidate)
            cli("promote", new_candidate, "--to", "evergreen", "--supersedes", old["uid"])
            cli("promote", new_candidate, "--to", "evergreen", "--supersedes", old["uid"])
            default = json.loads(cli("recall", "Calendar 插件 calendar-beta", "--json"))
            self.assertEqual(len(default), 1)
            historical = json.loads(cli("recall", "Calendar 插件 calendar-beta", "--include-all", "--top", "20", "--json"))
            ranks = [item["uid"] for item in historical]
            self.assertLess(ranks.index(default[0]["uid"]), ranks.index(old["uid"]))
            prior = Note(read_text(root / old["path"])).properties
            current = Note(read_text(root / default[0]["path"])).properties
            self.assertEqual(prior["superseded_by"], current["uid"])
            self.assertEqual(prior["status"], "superseded")
            self.assertIs(prior["canonical"], False)
            self.assertEqual(current["supersedes"], prior["uid"])
            self.assertEqual(current["source_session"], vault.link(first))
            self.assertEqual(len(list(vault.notes(vault.folder("resources")))), 2)
            issues = json.loads(cli("doctor", "--json"))
            self.assertEqual(issues["summary"]["error"], 0)
