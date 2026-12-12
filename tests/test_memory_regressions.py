import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from obb.config import Vault, json_text, read_text, write_text
from obb.frontmatter import Note
from obb.memory import distill, promote
from obb.recall import recall
from obb.scaffold import scaffold


class MemoryRegressions(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.data = Path(work.name) / "items.json"
        self.v = Vault(Path(work.name) / "vault", allow_missing=True)
        scaffold(self.v, report=lambda _: None)

    def add(self, role, name, metadata, body):
        path = self.v.folder(role) / (name + ".md")
        write_text(path, Note(body).render(metadata))
        return path

    def submit(self, *items):
        write_text(self.data, json_text(list(items)))
        return distill(self.v, from_json=self.data)

    def test_multiline_mask_before_tokenization_and_display(self):
        dummy = "publicsyntheticline"
        tag = "sk-" + "x" * 24
        body = f"-----BEGIN PRIVATE KEY-----\n{dummy}\n-----END PRIVATE KEY-----\nUsefulRule"
        self.add("resources", tag, {"uid": tag, "source_session": f"[[{tag}]]"}, body)
        self.assertEqual(recall(self.v, dummy), [])
        row, = recall(self.v, "UsefulRule")
        self.assertEqual(row["excerpt"], "UsefulRule")
        for marker in (dummy, tag):
            self.assertNotIn(marker, json_text(row))

    def test_default_scope_strict_scope_and_metadata_only_hit(self):
        for name, fields in (
            ("Plain", {}), ("Active", {"status": "active", "canonical": False}),
            ("Draft", {"status": "Draft", "canonical": True}),
            ("Pending", {"review_status": "pending"}), ("Candidate", {"type": "memory_candidate"}),
            ("Canonical", {"canonical": True, "domain": "cs", "subdomain": "devops"}),
        ):
            self.add("resources", name, fields, "subjectterm")
        def names(query="subjectterm", **kwargs):
            return {row["title"] for row in recall(self.v, query, top=20, **kwargs)}
        self.assertEqual(names(), {"Plain", "Active", "Canonical"})
        self.assertEqual(names(canonical_only=True), {"Canonical"})
        self.assertEqual(names("devops", domain="cs"), {"Canonical"})
        self.assertFalse(names("devops", domain="life"))
        self.assertEqual(len(names(include_all=True)), 6)

    def test_review_boundary_survives_heading_changes_and_embedded_sections(self):
        summary = "Part A\n\n## Review notes\n\nPart B"
        (_, path), = self.submit({"title": "Sections", "summary": summary})
        source = self.v.root / path
        text = read_text(source).replace("## 摘要", "## 提要") + "\nPrivateReviewOnly\n"
        write_text(source, text.replace("<!-- obb:summary:end -->", ""))
        with self.assertRaises(ValueError):
            promote(self.v, path, "memory")
        self.assertEqual(list(self.v.notes(self.v.folder("memory"))), [])
        write_text(source, text)
        target, _ = promote(self.v, path, "memory")
        published = Note(read_text(self.v.root / target)).body
        self.assertIn(summary, published)
        self.assertNotIn("PrivateReviewOnly", published)
        self.assertEqual(recall(self.v, "PrivateReviewOnly"), [])

    def test_legacy_summary_requires_unambiguous_boundaries(self):
        for index, text in enumerate((
            "## 提要\nText\n## 复核备注\nPrivate",
            "## 摘要\nText\n## Review notes\nPart B\n## 复核备注\nPrivate",
            "## 摘要\nText\n## 人工意见\nPrivate",
        )):
            path = self.add("candidates", f"Manual{index}", {"review_status": "pending"}, text)
            with self.assertRaises(ValueError):
                promote(self.v, path, "memory")
        good = self.add("candidates", "Valid", {"review_status": "pending"},
                        "## 摘要\nPublic\n## 复核备注\nPrivate")
        target, _ = promote(self.v, good, "memory")
        self.assertNotIn("Private", read_text(self.v.root / target))

    def test_legacy_key_migration_preserves_case_and_spacing(self):
        path = self.add("candidates", "Old", {
            "candidate_key": json.dumps([None, "insight", "use flag -a"]),
            "review_status": "pending",
        }, "## 摘要\nUse flag -A\n## 复核备注\nMy annotations")
        inputs = [{"title": "Flags", "summary": summary} for summary in
                  ("Use flag -A", "Use flag -a", "Use  flag -a", "    Use flag -a")]
        self.assertEqual([a for a, _ in self.submit(*inputs)], ["skipped", "created", "created", "created"])
        self.assertIn("My annotations", read_text(path))
        self.assertTrue(all(a == "skipped" for a, _ in self.submit(*inputs)))

    def test_session_uid_survives_rename_and_old_path_reuse(self):
        uid = "session:generic:first"
        session = self.add("sessions", "Meeting", {"uid": uid}, "Decision: KeepThisRule")
        (_, candidate), = distill(self.v)
        target, _ = promote(self.v, candidate, "evergreen")
        renamed = session.rename(session.with_name("Renamed.md"))
        self.add("sessions", "Meeting", {"uid": "session:generic:other"}, "Different transcript")
        row, = recall(self.v, "KeepThisRule")
        self.assertEqual(row["source_session"], self.v.link(renamed))
        self.assertEqual(distill(self.v), [("skipped", candidate)])
        for path in (candidate, target):
            props = Note(read_text(self.v.root / path)).properties
            self.assertEqual(props["source_session_uid"], uid)
            self.assertEqual(props["source_session"], self.v.link(renamed))

    def test_stale_legacy_source_requires_confirmation_before_migration(self):
        uid = "session:generic:original"
        session = self.add("sessions", "Before", {"uid": uid}, "Decision: Persist")
        old_link = self.v.link(session)
        candidate = self.add("candidates", "Legacy", {
            "source_session": old_link, "review_status": "pending",
            "candidate_key": json.dumps([old_link, "decision", "decision: persist"]),
        }, "## 摘要\nDecision: Persist\n## 复核备注\n")
        renamed = session.rename(session.with_name("After.md"))
        with self.assertRaisesRegex(ValueError, "source_session"):
            distill(self.v)
        write_text(candidate, Note(read_text(candidate)).render({"source_session": self.v.link(renamed)}))
        self.assertEqual(distill(self.v), [("skipped", self.v.relative(candidate))])
        self.assertEqual(Note(read_text(candidate)).properties["source_session_uid"], uid)

    def test_duplicate_source_uid_refused_on_import_and_promotion(self):
        uid = "session:generic:duplicate"
        self.add("sessions", "A", {"uid": uid}, "A")
        item = {"title": "Ambiguous", "summary": "Which one?", "source_session": uid}
        (_, path), = self.submit(item)
        self.add("sessions", "B", {"uid": uid}, "B")
        with self.assertRaises(ValueError):
            self.submit(item)
        with self.assertRaises(ValueError):
            promote(self.v, path, "memory")

    def test_unusable_uids_are_validation_errors(self):
        path = self.add("candidates", "Bad", {"review_status": "pending", "uid": ["wrong"]},
                        "## 摘要\nExample\n## 复核备注\n")
        with self.assertRaisesRegex(ValueError, "uid"):
            promote(self.v, path, "memory")
        (_, candidate), = self.submit({"title": "Demo", "summary": "Simple"})
        target, _ = promote(self.v, candidate, "memory")
        path = self.v.root / target
        write_text(path, Note(read_text(path)).render({"uid": None}))
        with self.assertRaisesRegex(ValueError, "uid"):
            promote(self.v, candidate, "memory")

    def test_revision_recovery_at_every_write(self):
        # The four writes reserve, retire, activate, and acknowledge.
        for step in range(1, 5):
            with self.subTest(step=step):
                term = f"revisioncase{step}"
                original, new, other = [path for _, path in self.submit(*(
                    {"title": f"{name}{step}", "summary": f"{term} {name}"}
                    for name in ("Old", "New", "Other")
                ))]
                _, uid = promote(self.v, original, "memory")
                calls = []
                def interrupt(path, content):
                    calls.append(path)
                    if len(calls) == step:
                        raise OSError("interrupted")
                    return write_text(path, content)
                with patch("obb.memory.write_text", new=interrupt), self.assertRaises(OSError):
                    promote(self.v, new, "memory", supersedes=uid)
                self.assertLessEqual(len(recall(self.v, term)), 1)
                if step > 1:
                    before = {p: p.read_bytes() for p in self.v.notes()}
                    with self.assertRaisesRegex(ValueError, "--keep-both"):
                        promote(self.v, new, "memory", keep_both=True)
                    self.assertEqual(before, {p: p.read_bytes() for p in self.v.notes()})
                    with self.assertRaises(ValueError):
                        promote(self.v, other, "memory", supersedes=uid)
                self.assertLessEqual(len(recall(self.v, term)), 1)
                target, new_uid = promote(self.v, new, "memory", supersedes=uid)
                self.assertEqual(promote(self.v, new, "memory", supersedes=uid), (target, new_uid))
                self.assertEqual([r["uid"] for r in recall(self.v, term)], [new_uid])

    def test_read_spanning_a_revision_does_not_return_both_versions(self):
        old = self.add("memory", "A-old", {"uid": "old", "canonical": True, "status": "active"}, "Notice")
        latest = self.add("memory", "Z-new", {
            "uid": "new", "canonical": True, "status": "active", "supersedes": "old",
        }, "Notice")
        self.assertEqual([r["path"] for r in recall(self.v, "Notice")], [self.v.relative(latest)])
        self.assertEqual({r["path"] for r in recall(self.v, "Notice", include_all=True)},
                         {self.v.relative(old), self.v.relative(latest)})

    def test_external_candidate_edit_prevents_stale_acknowledgement(self):
        (_, candidate), = self.submit({"title": "Editorial", "summary": "Fresh"})
        path = self.v.root / candidate
        def editor(path_to_write, content):
            if path_to_write != path:
                write_text(path, read_text(path) + "\nHuman note\n")
            return write_text(path_to_write, content)
        with patch("obb.memory.write_text", new=editor), self.assertRaises(ValueError):
            promote(self.v, candidate, "memory")
        self.assertIn("Human note", read_text(path))
        promote(self.v, candidate, "memory")
        self.assertEqual(len(list(self.v.notes(self.v.folder("memory")))), 1)
