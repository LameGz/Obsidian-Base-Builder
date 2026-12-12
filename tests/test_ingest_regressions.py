import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from obb.config import Vault, json_text, read_text, write_text
from obb.doctor import doctor
from obb.frontmatter import Note, get_block
from obb.ingest import ingest, read_sessions
from obb.redaction import redact
from obb.scaffold import scaffold


DAY = "2026-01-01"


class ArchiveRegressionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.vault = Vault(self.root / "vault", allow_missing=True)
        scaffold(self.vault, initialize=True, report=lambda _: None)
        self.exports = self.root / "exports"
        self.daily = self.vault.folder("daily") / f"{DAY}.md"

    def export(self, name, messages=None, **fields):
        path = self.exports / name
        write_text(path, json_text({
            "date": DAY, "messages": messages or [{"role": "user", "content": "hello"}], **fields,
        }))
        return path

    def archive(self, path, expected="created"):
        rows, errors = ingest(self.vault, path)
        self.assertEqual(errors, [])
        self.assertEqual([r[0] for r in rows], [expected])
        return self.vault.root / rows[0][1]

    def test_cjk_boundaries_for_import_and_doctor(self):
        values = [
            "sk-" + "x" * 20, "ghp_" + "x" * 20, "github_pat_" + "x" * 20,
            "Bearer " + "x" * 20, "AIza" + "x" * 35, "AKIA" + "X" * 16,
            "api_key=sample", "password='example with spaces'",
        ]
        content = "\n".join("示例为" + value + "示例结束" for value in values)
        safe, hits = redact(content)
        self.assertEqual(hits, len(values))
        self.assertEqual(redact(safe), (safe, 0))
        self.assertEqual(redact("task-" + "x" * 20)[1], 0)
        archive = self.archive(self.export("test.json", [{"role": "user", "content": content}]))
        text = read_text(archive)
        self.assertEqual(Note(text).properties["redacted_count"], len(values))
        self.assertTrue(all(value not in text for value in values))
        raw = self.vault.folder("resources") / "raw.md"
        write_text(raw, content)
        flagged = [i["path"] for i in doctor(self.vault) if i["code"] == "secret"]
        self.assertEqual(flagged, [self.vault.relative(raw)])

    def test_conflict_preserves_archive_and_diary_on_retry(self):
        src = self.export("a.json", id="a")
        archive = self.archive(src)
        for index, target in enumerate((archive, self.daily)):
            self.export("a.json", [{"role": "user", "content": f"update {index}"}], id="a")
            before = read_text(target)
            changed = before + "\nSaved in editor\n"

            def edit_after_snapshot(path):
                text = read_text(path)
                if path == target and text == before:
                    # Modify the external file after the archive's own read, not its UID scan.
                    if target == self.daily or reads:
                        write_text(target, changed)
                    reads.append(path)
                return text

            reads = []
            with patch("obb.ingest.read_text", side_effect=edit_after_snapshot):
                rows, errors = ingest(self.vault, src)
            self.assertFalse(rows)
            self.assertTrue(errors)
            self.assertEqual(read_text(target), changed)
            self.assertFalse(ingest(self.vault, src)[1])
            self.assertIn("Saved in editor", read_text(target))
            self.assertIn(f"update {index}", read_text(archive))

    def test_unordered_messages_and_distinct_ids(self):
        messages = [{"role": "user", "content": "again", "id": item,
                     "timestamp": f"{DAY}T{hour}:00:00Z"} for item, hour in (("B", 17), ("A", 16), ("C", 16))]
        src = self.export("order.json", messages, id="one")
        archive = self.archive(src)
        original = read_text(archive)
        self.assertEqual(Note(original).properties["turn_count"], 3)
        self.assertLess(original.index('"id": "A"'), original.index('"id": "B"'))
        for _ in range(3):
            self.archive(src, "unchanged")
            self.assertEqual(read_text(archive), original)

    def test_masked_message_ids_do_not_collapse_distinct_turns(self):
        messages = [{"role": "user", "content": "repeat", "id": "sk-" + char * 20}
                    for char in ("x", "y")]
        src = self.export("messages.json", messages, id="a")
        archive = self.archive(src)
        note = Note(read_text(archive))
        self.assertEqual(note.properties["turn_count"], 2)
        self.assertEqual(note.properties["redacted_count"], 2)
        self.assertNotIn("sk-", note.body)
        self.archive(src, "unchanged")

    def test_codex_event_reconciles_later_response_without_losing_repeats(self):
        src = self.exports / "codex.jsonl"
        records = [{"type": "session_meta", "payload": {"id": "thread"}},
                   {"type": "event_msg", "timestamp": DAY + "T10:00:00Z",
                    "payload": {"type": "user_message", "message": "repeat"}}]

        def save():
            write_text(src, "".join(json.dumps(r) + "\n" for r in records))

        save()
        archive = self.archive(src)
        records.append({"type": "response_item", "timestamp": DAY + "T10:00:01Z",
                        "payload": {"type": "message", "role": "user", "content": "repeat"}})
        save()
        self.archive(src, "updated")
        self.assertEqual(Note(read_text(archive)).properties["turn_count"], 1)
        records.append(dict(records[-1], timestamp=DAY + "T10:00:10Z"))
        save()
        self.archive(src, "updated")
        self.assertEqual(Note(read_text(archive)).properties["turn_count"], 2)
        self.archive(src, "unchanged")

    def test_distinct_weak_ids_and_legacy_collision(self):
        first = self.export("one/export.json")
        second = self.export("two/export.json")
        a, b = self.archive(first), self.archive(second)
        self.assertNotEqual(a, b)
        self.assertNotEqual(Note(read_text(a)).properties["uid"], Note(read_text(b)).properties["uid"])
        self.assertNotIn(str(self.exports), read_text(a))
        self.archive(first, "unchanged")
        old = self.archive(self.export("historical.json", id="old"))
        before = read_text(old)
        unknown = self.export("other/old.json")
        for dry in (True, False):
            rows, errors = ingest(self.vault, unknown, dry_run=dry)
            self.assertFalse(rows)
            self.assertIn("session_id", errors[0])
            self.assertEqual(read_text(old), before)

    def test_inline_markdown_roles_and_continuations(self):
        src = self.exports / "roles.md"
        write_text(src, "# Chat\n**User:** First question\n**Assistant:** First answer\n"
                        "Next line\n## 用户：新问题\n**助手**: 回答\n## User preferences\n")
        turns = read_sessions(src, "auto")[0].turns
        self.assertEqual([(t.role, t.text) for t in turns], [
            ("user", "First question"), ("assistant", "First answer\nNext line"),
            ("user", "新问题"), ("assistant", "回答\n## User preferences")])

    def test_daily_yaml_at_eof_and_unclosed_code(self):
        src = self.export("header.json")
        write_text(self.daily, "---\r\ncustom: kept\r\n---")
        self.archive(src)
        self.assertEqual(Note(read_text(self.daily)).properties["custom"], "kept")
        self.assertIn("---\r\n## 会话档案", read_text(self.daily))
        self.archive(src, "unchanged")
        for unfinished in ("# Diary\n~~~python\nexample\n", "---\ncustom: unfinished\n"):
            write_text(self.daily, unfinished)
            for _ in range(2):
                rows, errors = ingest(self.vault, src)
                self.assertFalse(rows)
                self.assertTrue(errors)
                self.assertEqual(read_text(self.daily), unfinished)

    def test_invalid_metadata_isolated_per_session(self):
        first = self.archive(self.export("a.json", id="bad"))
        original = read_text(first)
        self.export("b.json", id="good")
        for old, new in (("title_redactions: 0", 'title_redactions: "0"'),
                         ('"redactions": 0', '"redactions": []')):
            bad = original.replace(old, new)
            write_text(first, bad)
            rows, errors = ingest(self.vault, self.exports)
            self.assertEqual(len(errors), 1)
            self.assertEqual(len(rows), 1)
            self.assertIn("good", rows[0][1])
            self.assertEqual(read_text(first), bad)

    def test_jsonl_physical_lines_and_retry_after_incomplete_record(self):
        src = self.exports / "data.jsonl"
        plain = "before\u2028inside\u2029after"
        first = json.dumps({"role": "user", "content": plain}, ensure_ascii=False)
        last = json.dumps({"role": "assistant", "content": "answer"})
        write_text(src, first + "\r\n" + last[:-1])
        rows, errors = ingest(self.vault, src)
        self.assertFalse(rows)
        self.assertIn("第 2 行未完成", errors[0])
        write_text(src, first + "\r\n" + last)
        archive = self.archive(src)
        self.assertIn(plain, read_text(archive))
        self.assertEqual(Note(read_text(archive)).properties["turn_count"], 2)
        self.archive(src, "unchanged")

    def test_title_reuse_repairs_old_link_by_uid(self):
        first = self.archive(self.export("a.json", id="a", title="Same"))
        renamed = first.rename(first.with_name("Renamed.md"))
        second = self.archive(self.export("b.json", id="b", title="Same"))
        self.assertEqual(first, second)
        links = get_block(Note(read_text(self.daily)).body, "sessions")
        self.assertIn(f'{self.vault.link(renamed)} <!-- obb:session "session:generic:a"', links)
        self.assertIn(f'{self.vault.link(second)} <!-- obb:session "session:generic:b"', links)
        self.assertEqual(links.count("<!-- obb:session "), 2)

    def test_dry_run_reserves_paths(self):
        for i in range(3):
            self.export(f"{i}.json", id=f"id{i}", title="Same")
        planned, errors = ingest(self.vault, self.exports, dry_run=True)
        self.assertFalse(errors)
        self.assertFalse(self.daily.exists())
        self.assertEqual([Path(name).name for _, name in planned], ["Same.md", "Same-2.md", "Same-3.md"])
        self.assertEqual(ingest(self.vault, self.exports), (planned, []))

    def test_managed_scalar_preserves_trailing_comment(self):
        src = self.export("notes.json", id="notes")
        archive = self.archive(src)
        write_text(archive, read_text(archive).replace("turn_count: 1", "turn_count: 1   # manual"))
        self.export("notes.json", [{"role": "assistant", "content": "next"}], id="notes")
        self.archive(src, "updated")
        self.assertIn("turn_count: 2   # manual", read_text(archive))
        note = Note('---\nname: "old # value" # preserved\n---\n')
        self.assertEqual(note.render({"name": "new"}), '---\nname: "new" # preserved\n---\n')

    def test_windows_annotation_does_not_reformat_lf_archive(self):
        src = self.export("mixed.json", id="mixed")
        archive = self.archive(src)
        for path in (archive, self.daily):
            text = read_text(path).replace("\r\n", "\n") + "\r\n手工批注\r\n"
            write_text(path, text)
        before = [p.read_bytes() for p in (archive, self.daily)]
        self.archive(src, "unchanged")
        self.assertEqual(before, [p.read_bytes() for p in (archive, self.daily)])
