import json
from pathlib import Path
import tempfile
import unittest

from obb.config import Vault, read_text, write_text
from obb.frontmatter import Note, get_block
from obb.ingest import ingest
from obb.redaction import MASK, redact
from obb.scaffold import scaffold


class IngestTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.vault = Vault(self.root / "vault", allow_missing=True)
        scaffold(self.vault, initialize=True, report=lambda _: None)
        self.session_folder = self.vault.folder("sessions")

    def jsonl(self, name, records):
        path = self.root / name
        write_text(path, "".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records))
        return path

    def test_claude_refresh_preserves_renamed_note_and_human_edits(self):
        secret = "sk-" + "aB3_" * 8
        records = [
            {"type": "user", "sessionId": "thread-a", "timestamp": "2026-01-01T08:00:00Z",
             "uuid": "user-1", "message": {"content": [
                 {"type": "text", "text": f"API key {secret}"},
                 {"type": "tool_result", "content": "discard tool results"}]}},
            {"type": "assistant", "sessionId": "thread-a", "timestamp": "2026-01-01T08:01:00Z",
             "uuid": "assistant-1", "message": {"content": [
                 {"type": "thinking", "thinking": "discard thinking"},
                 {"type": "text", "text": "Only the answer\n```\nAn unclosed code example"}]}},
        ]
        path = self.jsonl("claude.jsonl", records)
        dry_plan, errors = ingest(self.vault, path, dry_run=True)
        self.assertFalse(errors)
        self.assertEqual(dry_plan[0][0], "created")
        self.assertFalse(list(self.vault.notes(self.session_folder)))
        first, errors = ingest(self.vault, path)
        self.assertFalse(errors)
        original = self.vault.root / first[0][1]
        text = read_text(original)
        self.assertNotIn(secret, text)
        self.assertNotIn("discard", text)
        self.assertIn(MASK, text)
        self.assertEqual(Note(text).properties["redacted_count"], 1)
        daily = self.vault.folder("daily") / "2026-01-01.md"
        old_link = self.vault.link(original)
        self.assertIn(old_link, read_text(daily))
        renamed = original.with_name("重命名归档.md")
        original.rename(renamed)
        note_crlf = "\ufeff" + text.replace("---\n", "---\ncustom: &custom [a, b] # comment\n", 1)
        write_text(renamed, (note_crlf + "\n## 人工备注\n\n手写正文\n").replace("\n", "\r\n"))
        new_link = self.vault.link(renamed)
        write_text(daily, read_text(daily) + "\n人工日记\n")
        records.append({"type": "assistant", "sessionId": "thread-a", "uuid": "assistant-2",
                        "timestamp": "2026-01-01T08:02:00Z", "message": {"content": "新进展"}})
        self.jsonl("claude.jsonl", records)
        result, errors = ingest(self.vault, path)
        self.assertFalse(errors)
        self.assertEqual(result, [("updated", self.vault.relative(renamed))])
        refreshed = read_text(renamed)
        self.assertTrue(refreshed.startswith("\ufeff---\r\n"))
        self.assertIn("custom: &custom [a, b] # comment\r\n", refreshed)
        self.assertTrue(refreshed.endswith("手写正文\r\n"))
        self.assertIn("新进展", refreshed)
        self.assertEqual(Note(refreshed).properties["turn_count"], 3)
        self.assertTrue(read_text(daily).endswith("人工日记\n"))
        self.assertEqual(read_text(daily).count(new_link), 1)
        self.assertNotIn(old_link, read_text(daily))
        self.assertEqual(ingest(self.vault, path)[0][0][0], "unchanged")
        self.assertEqual(len(list(self.vault.notes(self.session_folder))), 1)

    def test_codex_combines_segments_event_fallback_and_repeats(self):
        source = self.root / "segments"
        source.mkdir()

        def record(kind, timestamp, **payload):
            return {"type": kind, "timestamp": f"2026-01-02T09:{timestamp}:00Z", "payload": payload}

        meta = record("session_meta", "00", id="codex-thread")
        user = record("response_item", "01", type="message", role="user",
                      content=[{"type": "input_text", "text": "同一个问题"}])
        event_user = record("event_msg", "01", type="user_message", message="同一个问题")
        answer = record("event_msg", "02", type="agent_message", message="事件流中的回答")
        second_user = record("response_item", "03", type="message", role="user",
                             content=[{"type": "input_text", "text": "同一个问题"}])
        self.jsonl("segments/01.jsonl", [meta, user, event_user, answer])
        self.jsonl("segments/02.jsonl", [meta, user, answer, second_user,
                                       record("response_item", "04", type="function_call", arguments="noise")])
        results, errors = ingest(self.vault, source)
        self.assertFalse(errors)
        note = Note(read_text(self.vault.root / results[0][1]))
        self.assertEqual(note.properties["uid"], "session:codex:codex-thread")
        self.assertEqual(note.properties["turn_count"], 3)
        self.assertEqual(note.body.count("同一个问题"), 2)
        self.assertEqual(note.body.count("事件流中的回答"), 1)
        self.assertNotIn("noise", note.body)
        self.assertEqual(ingest(self.vault, source)[0][0][0], "unchanged")

    def test_specstory_and_generic_json(self):
        spec = self.root / ".specstory" / "history" / "2026-01-03-example.md"
        write_text(spec, '# Example\n\n<!-- Session ID: spec-demo -->\n\n'
                         '_**User**_\n\n提问\n\n---\n\n'
                         '_**Agent (Tool)**_\n\n回答 password="example with spaces"\n')
        generic = self.root / "export.json"
        write_text(generic, json.dumps({
            "session_id": "other", "host": "opencode", "title": "Example",
            "date": "2026-01-03", "messages": [{"role": "user", "content": "其他会话"}],
        }))
        for path, uid, count in ((spec, "session:specstory:spec-demo", 2), (generic, "session:opencode:other", 1)):
            rows, errors = ingest(self.vault, path)
            self.assertFalse(errors)
            note = Note(read_text(self.vault.root / rows[0][1]))
            self.assertEqual(note.properties["uid"], uid)
            self.assertEqual(note.properties["turn_count"], count)
            self.assertNotIn("example with spaces", note.body)
        daily = Note(read_text(self.vault.folder("daily") / "2026-01-03.md"))
        self.assertEqual(get_block(daily.body, "sessions").count("- [["), 2)

    def test_redacts_all_supported_secret_classes_without_double_counting(self):
        secrets = [
            "sk-" + "x" * 24,
            "ghp_" + "x" * 30,
            "github_pat_" + "x" * 40,
            "demo.token.signature",
            "AIza" + "x" * 35,
            "AKIA" + "Z" * 16,
            "-----BEGIN OPENSSH PRIVATE KEY-----\nexample\n-----END OPENSSH PRIVATE KEY-----",
            "synthetic password",
            "synthetic_value",
        ]
        text = "\n".join([
            f"api_key={secrets[0]}", secrets[1], secrets[2], f"Authorization: Bearer {secrets[3]}",
            *secrets[4:7], f'password: "{secrets[7]}"', f"API_TOKEN={secrets[8]}",
        ])
        masked, count = redact(text)
        self.assertEqual(count, len(secrets))
        self.assertEqual(redact(masked), (masked, 0))
        self.assertTrue(all(secret not in masked for secret in secrets))
