import json
from pathlib import Path
import tempfile
import unittest

from obb.config import Vault, read_text, write_text
from obb.frontmatter import Note
from obb.ingest import ingest
from obb.memory import distill, promote
from obb.recall import recall
from obb.scaffold import scaffold


class MemoryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name)
        self.vault = Vault(self.temp / "vault", allow_missing=True)
        scaffold(self.vault, report=lambda _: None)

    def note(self, role, filename, header, body):
        path = self.vault.folder(role) / filename
        write_text(path, Note(body).render(header))
        return path

    def test_offline_candidates_are_idempotent_and_ignore_code(self):
        raw = self.temp / "session.md"
        write_text(raw, "# 会话\n\n## User\n\n决定：Calendar 插件采用 beta。\n\n"
                        "## Assistant\n\n教训：核对发行包的 ID。\n\n"
                        "```\nTODO: test fixture inside code\n```\n\nTODO: 验证看板。\n")
        result, errors = ingest(self.vault, raw)
        self.assertFalse(errors)
        session = result[0][1]
        rows = distill(self.vault, session=session)
        self.assertEqual(len(rows), 3)
        uids = set()
        for _, relative in rows:
            note = Note(read_text(self.vault.root / relative))
            self.assertEqual(note.properties["review_status"], "pending")
            self.assertEqual(note.properties["source_session"], self.vault.link(self.vault.root / session))
            self.assertNotIn("test fixture", note.body)
            uids.add(note.properties["uid"])
        self.assertEqual(len(uids), 3)
        renamed = self.vault.root / rows[0][1]
        moved = renamed.with_name("人工改名.md")
        renamed.rename(moved)
        write_text(moved, read_text(moved) + "\n人工复核\n")
        self.assertEqual(set(action for action, _ in distill(self.vault)), {"skipped"})
        self.assertEqual(len(list(self.vault.notes(self.vault.folder("candidates")))), 3)

    def test_structured_candidates_and_three_destinations(self):
        session = self.note("sessions", "源.md", {"uid": "session:generic:demo"}, "# 源\n")
        fixture = self.temp / "candidates.json"
        write_text(fixture, json.dumps([
            {"title": "持久配置", "summary": "Calendar 插件使用 beta 配置", "kind": "decision",
             "source_session": "session:generic:demo", "domain": "cs", "subdomain": "systems", "confidence": .9},
            {"title": "长期偏好", "summary": "优先保存本地 Markdown", "kind": "preference"},
            {"title": "项目行动", "summary": "在下个里程碑复核安装路径", "kind": "todo"},
        ], ensure_ascii=False))
        rows = distill(self.vault, from_json=fixture)
        for (_, candidate), destination, role in zip(rows, ("evergreen", "memory", "project"),
                                                      ("resources", "memory", "projects")):
            target, uid = promote(self.vault, candidate, destination)
            result = self.vault.root / target
            self.assertTrue(result.is_relative_to(self.vault.folder(role)))
            note = Note(read_text(result))
            self.assertEqual(note.properties["uid"], uid)
            self.assertIs(note.properties["canonical"], True)
            self.assertEqual(note.properties["status"], "active")
            promoted = Note(read_text(self.vault.root / candidate))
            self.assertEqual(promoted.properties["promoted_to"], self.vault.link(result))
            self.assertEqual(promote(self.vault, candidate, destination), (target, uid))
            if destination == "evergreen":
                self.assertEqual(result.parent.name, "cs")
                self.assertEqual(note.properties["source_session"], self.vault.link(session))
        self.assertTrue(all(action == "skipped" for action, _ in distill(self.vault, from_json=fixture)))

    def test_recall_scope_domain_ranking_and_excerpts(self):
        needle = "Calendar 插件 calendar-beta"
        for role, filename, status, canonical in (
            ("resources", "旧版.md", "superseded", False),
            ("resources", "新版.md", "active", True),
            ("archive", "归档.md", "active", True),
            ("sessions", "对话.md", "active", False),
            ("candidates", "候选.md", "active", False),
            ("inbox", "收件.md", "active", False),
            ("templates", "模板.md", "active", True),
        ):
            self.note(role, filename, {"uid": filename, "status": status, "canonical": canonical,
                                       "domain": "cs"}, f"# 说明\n\n关于 {needle} 的规则。")
        results = recall(self.vault, needle)
        self.assertEqual([item["title"] for item in results], ["新版"])
        self.assertIn("calendar-beta", results[0]["excerpt"])
        self.assertEqual(recall(self.vault, needle, domain="life"), [])
        with_sessions = recall(self.vault, needle, include_sessions=True)
        self.assertIn("对话", {item["title"] for item in with_sessions})
        everything = recall(self.vault, needle, include_all=True, top=20)
        names = [item["title"] for item in everything]
        self.assertLess(names.index("新版"), names.index("旧版"))
        self.assertEqual(set(names), {"新版", "旧版", "归档", "对话", "候选", "收件"})
