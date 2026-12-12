import json
from pathlib import Path
import tempfile
import unittest

from obb.config import Vault, json_text, read_text, write_text
from obb.doctor import doctor
from obb.frontmatter import Note
from obb.memory import _identity, distill, promote, review
from obb.recall import recall
from obb.scaffold import scaffold


FRIDAY = "决定：周报每周五提交。"
THURSDAY = "决定：周报改为每周四提交。"


class DecisionReviewTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.data = Path(work.name) / "items.json"
        self.v = Vault(Path(work.name) / "vault", allow_missing=True)
        scaffold(self.v, report=lambda _: None)
        self.old, self.uid = promote(self.v, self.candidate(FRIDAY), "memory")

    def candidate(self, summary, scope="产品组"):
        write_text(self.data, json_text([{
            "title": summary, "kind": "decision", "summary": summary, "scope": scope,
        }]))
        (_, path), = distill(self.v, from_json=self.data)
        return path

    def conflicts(self):
        return [i["severity"] for i in doctor(self.v) if i["code"] == "decision-conflict"]

    def test_review_and_blocked_promotion_preserve_notes_and_hide_review_comments(self):
        candidate = self.candidate(THURSDAY)
        source = self.v.root / candidate
        write_text(source, read_text(source) + "\nPrivateReviewOnly\n")
        before = {p: p.read_bytes() for p in self.v.notes()}

        rows = review(self.v)
        self.assertNotIn("PrivateReviewOnly", json.dumps(rows))
        row, = rows
        self.assertEqual((row["path"], row["summary"]), (candidate, THURSDAY))
        conflict, = row["conflicts"]
        self.assertEqual((conflict["uid"], conflict["path"], conflict["summary"]),
                         (self.uid, self.old, FRIDAY))

        with self.assertRaises(ValueError) as caught:
            promote(self.v, candidate, "memory")
        for hint in (self.uid, "--keep-both", "--supersedes"):
            self.assertIn(hint, str(caught.exception))
        self.assertNotIn("PrivateReviewOnly", str(caught.exception))
        self.assertEqual(before, {p: p.read_bytes() for p in self.v.notes()})

    def test_superseding_is_retryable_and_clears_pending_review(self):
        candidate = self.candidate(THURSDAY)
        result = promote(self.v, candidate, "memory", supersedes=self.uid)
        self.assertEqual(promote(self.v, candidate, "memory", supersedes=self.uid), result)
        path, uid = result
        old = Note(read_text(self.v.root / self.old)).properties
        new = Note(read_text(self.v.root / path)).properties
        self.assertEqual((old["status"], old["superseded_by"]), ("superseded", uid))
        self.assertEqual((new["status"], new["supersedes"]), ("active", self.uid))
        self.assertEqual(review(self.v), [])
        self.assertEqual(self.conflicts(), [])

    def test_explicit_coexistence_keeps_both_decisions_active_without_warning(self):
        path, _ = promote(self.v, self.candidate(THURSDAY), "memory", keep_both=True)
        self.assertNotEqual(path, self.old)
        for name in (self.old, path):
            props = Note(read_text(self.v.root / name)).properties
            self.assertEqual(props["status"], "active")
            self.assertIs(props["canonical"], True)
        self.assertEqual(self.conflicts(), [])
        third = self.candidate("决定：周报每周三提交。")
        with self.assertRaisesRegex(ValueError, "多条"):
            promote(self.v, third, "memory", supersedes=self.uid)
        self.assertEqual(len(review(self.v)[0]["conflicts"]), 2)
        promote(self.v, third, "memory", keep_both=True)
        self.assertEqual(self.conflicts(), [])

    def test_different_scopes_do_not_conflict(self):
        candidate = self.candidate(THURSDAY, scope="财务组")
        row, = review(self.v)
        self.assertEqual(row["conflicts"], [])
        promote(self.v, candidate, "memory")
        self.assertEqual(self.conflicts(), [])
        hit, = recall(self.v, "周报", scope="产品组", canonical_only=True)
        self.assertEqual((hit["scope"], hit["uid"]), ("产品组", self.uid))
        self.assertEqual(recall(self.v, "周报", scope="产品"), [])

    def test_same_statement_can_belong_to_multiple_projects(self):
        other = self.candidate(FRIDAY, scope="财务组")
        self.assertEqual(self.candidate(FRIDAY, scope="财务组"), other)
        row, = review(self.v)
        self.assertEqual(row["path"], other)
        self.assertEqual(row["conflicts"], [])

    def test_manual_scope_edit_survives_reimport(self):
        path = self.v.root / self.candidate(THURSDAY, scope=None)
        write_text(path, Note(read_text(path)).render({"scope": "财务组"}))
        self.assertEqual(self.v.root / self.candidate(THURSDAY, scope=None), path)
        row, = review(self.v)
        self.assertEqual(row["scope"], "财务组")

    def test_upgrade_preserves_annotated_v2_candidate_and_its_identity(self):
        archived = self.v.folder("sessions") / "修订.md"
        uid = "session:generic:review"
        write_text(archived, Note(THURSDAY + "\n").render({"uid": uid}))
        (_, relative), = distill(self.v)
        path = self.v.root / relative
        note = Note(read_text(path))
        write_text(path, note.render({
            "scope": "财务组", "candidate_key": _identity(uid, "decision", THURSDAY),
        }) + "手写复核内容\n")
        for _ in range(2):
            self.assertEqual(distill(self.v), [("skipped", relative)])
        updated = Note(read_text(path))
        self.assertEqual(updated.properties["uid"], note.properties["uid"])
        self.assertEqual(updated.properties["scope"], "财务组")
        self.assertIn("手写复核内容", updated.body)
        # A structured, originally unscoped candidate can have the same edit.
        imported = self.v.root / self.candidate("决定：约定地点", scope=None)
        write_text(imported, Note(read_text(imported)).render({
            "scope": "营销组", "candidate_key": _identity(None, "decision", "决定：约定地点"),
        }))
        self.assertEqual(self.v.root / self.candidate("决定：约定地点", scope=None), imported)
        self.assertEqual(Note(read_text(imported)).properties["scope"], "营销组")

    def test_explicit_topic_matches_different_wording_and_ignores_unrelated_keys(self):
        def item(key, text):
            return {"title": key, "summary": text, "scope": "OBB", "decision_key": key}
        write_text(self.data, json_text([
            item("db", "使用 SQLite"), item("db", "切换到 PostgreSQL"), item("cache", "使用 Redis"),
        ]))
        (_, a), (_, b), _ = distill(self.v, from_json=self.data)
        _, uid = promote(self.v, a, "memory")
        row, other = review(self.v)
        self.assertEqual((row["path"], row["conflicts"][0]["uid"]), (b, uid))
        self.assertEqual(other["conflicts"], [])
        with self.assertRaises(ValueError):
            promote(self.v, b, "memory", supersedes=uid, keep_both=True)
        promote(self.v, b, "memory", supersedes=uid)
        self.assertEqual(recall(self.v, "PostgreSQL", scope="OBB")[0]["decision_key"], "db")

    def test_clear_weekday_number_and_state_changes_only(self):
        for old, new in [
            ("Report due on Friday.", "Report due on Thursday."),
            ("服务端口为 8050", "服务端口为 8051"),
            ("缓存已启用", "缓存已禁用"),
        ]:
            _, uid = promote(self.v, self.candidate(old), "memory")
            self.candidate(new)
            row, = review(self.v)
            self.assertEqual([x["uid"] for x in row["conflicts"]], [uid])
            promote(self.v, row["path"], "memory", supersedes=uid)
        self.candidate("决定：月报改为每周四提交。")
        self.candidate("决定：周报每星期五提交。")
        self.assertTrue(all(not r["conflicts"] for r in review(self.v)))

    def test_bad_summary_isolated_and_private_content_not_returned(self):
        secret = "sk-" + "z" * 24
        path = self.v.root / self.candidate(THURSDAY)
        write_text(path, read_text(path).replace("<!-- obb:summary:end -->", "") + "\nPrivateComment")
        self.candidate("凭据 " + secret)
        rows = review(self.v)
        self.assertEqual(len(rows), 2)
        self.assertEqual(sum("error" in row for row in rows), 1)
        self.assertNotIn("PrivateComment", json_text(rows))
        self.assertNotIn(secret, json_text(rows))

    def test_doctor_warns_about_legacy_active_decisions_without_acknowledgement(self):
        note = Note(f"# {THURSDAY}\n\n{THURSDAY}\n").render({
            "uid": "memory:legacy", "type": "memory", "kind": "decision", "scope": "产品组",
            "title": THURSDAY, "status": "active", "canonical": True,
        })
        write_text(self.v.folder("memory") / "legacy.md", note)
        self.assertIn("warn", self.conflicts())
