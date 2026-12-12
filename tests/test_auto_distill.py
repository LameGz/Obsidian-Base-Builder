from contextlib import redirect_stderr, redirect_stdout
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from obb import cli
from obb.config import Vault, json_text, read_text, write_text
from obb.frontmatter import Note
from obb.scaffold import scaffold
from obb.templates_data import obb_ingest_hook as hook


class AutoDistillTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.vault = Vault(self.root / "vault", allow_missing=True)
        scaffold(self.vault, initialize=True, report=lambda _: None)

    def export(self, name):
        path = self.root / f"{name}.json"
        write_text(path, json_text({
            "id": path.stem, "date": "2026-01-03",
            "messages": [{"role": "assistant", "content": f"决定：记录 {path.stem}"}],
        }))
        return path

    def ingest(self, path, *flags, expected=0):
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
            status = cli.main(["ingest", str(self.vault.root), "--source", str(path), *flags])
        self.assertEqual(status, expected, err.getvalue())
        return out.getvalue(), err.getvalue()

    def candidates(self):
        return [Note(read_text(p)).properties for p in self.vault.notes(self.vault.folder("candidates"))]

    def test_single_batch_only_includes_imported_sessions_and_never_promotes(self):
        self.ingest(self.export("unrelated"))
        self.assertFalse(self.candidates())
        batch = self.export("batch/a").parent
        self.export("batch/b")
        with patch("obb.cli.distill", wraps=cli.distill) as extract, patch("obb.cli.promote") as promote:
            self.ingest(batch, "--distill")
            extract.assert_called_once()
            promote.assert_not_called()
        notes = self.candidates()
        self.assertEqual({n["source_session_uid"] for n in notes}, {"session:generic:a", "session:generic:b"})
        self.assertTrue(all(n["review_status"] == "pending" for n in notes))
        self.ingest(batch, "--distill")
        self.assertEqual(self.candidates(), notes)

    def test_dry_run_skips_distillation_and_leaves_files_untouched(self):
        def snapshot():
            return {p: p.stat().st_mtime_ns for p in self.vault.root.rglob("*")}

        src = self.export("dry")
        before = snapshot()
        with patch("obb.cli.distill") as extract:
            out, _ = self.ingest(src, "--distill", "--dry-run")
            self.assertIn("dry-run", out)
            extract.assert_not_called()
        self.assertEqual(snapshot(), before)

    def test_partial_failure_retains_error_and_distills_successes_only(self):
        batch = self.export("batch/valid").parent
        bad = batch / "invalid.json"
        write_text(bad, "{")
        _, err = self.ingest(batch, "--distill", expected=1)
        self.assertIn(bad.name, err)
        self.assertEqual([n["source_session_uid"] for n in self.candidates()], ["session:generic:valid"])
        with patch("obb.cli.distill") as extract:
            self.ingest(bad, "--distill", expected=1)
            extract.assert_not_called()

    def test_retry_after_extraction_failure_uses_unchanged_archive(self):
        src = self.export("retry")
        placeholder = "sk-" + "x" * 24
        with patch("obb.cli.distill", side_effect=OSError(placeholder)):
            _, err = self.ingest(src, "--distill", expected=1)
        self.assertNotIn(placeholder, err)
        self.assertIn("自动提炼失败", err)
        self.assertFalse(self.candidates())
        out, _ = self.ingest(src, "--distill")
        self.assertIn("unchanged", out)
        self.assertEqual(len(self.candidates()), 1)

    def test_hook_requires_explicit_opt_in(self):
        src = self.root / "中文会话.jsonl"
        write_text(src, '{"type":"session_meta","payload":{"id":"demo"}}\n'
                        '{"type":"event_msg","payload":{"type":"agent_message","message":"决定：保留示例"}}\n')
        with patch("time.sleep"), patch.dict(os.environ, PYTHONDONTWRITEBYTECODE="1"):
            os.environ.pop("OBB_AUTO_DISTILL", None)
            hook.worker(self.vault.root, src, "codex")
            self.assertEqual(len(list(self.vault.notes(self.vault.folder("sessions")))), 1)
            self.assertFalse(self.candidates())
            os.environ["OBB_AUTO_DISTILL"] = "0"
            hook.worker(self.vault.root, src, "codex")
            self.assertFalse(self.candidates())
            os.environ["OBB_AUTO_DISTILL"] = "1"
            hook.worker(self.vault.root, src, "codex")
            self.assertEqual([n["review_status"] for n in self.candidates()], ["pending"])
