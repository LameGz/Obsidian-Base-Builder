"""Standalone hook contract exercised with synthetic host input."""
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from obb.config import Vault
from obb.doctor import doctor
from obb.scaffold import scaffold
from obb.templates_data import obb_ingest_hook as hook


class HookTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.vault = Path(tmp.name) / "知识库"
        self.vault.mkdir()
        (self.vault / ".obb.json").write_text("{}", encoding="utf8")
        self.source = Path(tmp.name) / "测试会话.jsonl"
        self.source.write_text("{}", encoding="utf8")

    def test_utf8_json_on_locale_pipe(self):
        data = json.dumps({"transcript_path":str(self.source)}, ensure_ascii=False).encode()
        stream = io.TextIOWrapper(io.BytesIO(data), encoding="gbk")
        with stream, patch.object(sys, "stdin", stream), patch.object(sys, "argv", ["hook", "codex"]), \
                patch.dict(os.environ, OBB_VAULT=str(self.vault)), patch("subprocess.Popen") as launch:
            hook.main()
        self.assertEqual(launch.call_count, 1)
        self.assertEqual(Path(launch.call_args.args[0][-1]), self.source.resolve())

    def test_worker_retry_and_receipt(self):
        failed = subprocess.CompletedProcess([], 1, stderr=b"example private text")
        passed = subprocess.CompletedProcess([], 0)
        # Exercise an alternate spelling even on hosts without Windows short paths.
        alias = self.vault / ".." / self.vault.name
        with patch("subprocess.run", side_effect=[failed, passed]), patch("time.sleep"):
            hook.worker(alias, self.source, "codex")
        files = list((self.vault / ".obb-cache/hooks").glob("*.json"))
        self.assertEqual(len(files), 1)
        raw = files[0].read_text(encoding="utf8")
        self.assertEqual(json.loads(raw)["state"], "ok")
        self.assertEqual(json.loads(raw)["attempt"], 2)
        self.assertNotIn("private", raw)
        self.assertNotIn(self.source.name, raw)
        with patch("subprocess.run", return_value=failed) as run, patch("time.sleep"):
            hook.worker(self.vault, self.source, "codex")
        self.assertEqual(run.call_count, 3)
        self.assertEqual(json.loads(files[0].read_text(encoding="utf8"))["state"], "failed")
        self.assertIn("hook-failed", {row["code"] for row in doctor(Vault(self.vault))})

    def test_worker_imports_after_a_partial_record(self):
        v = Vault(self.vault)
        scaffold(v, report=lambda _: None)
        partial = '{"type":"session_meta","payload":{"id":"demo"}}\n{"type":"event_msg",'
        self.source.write_text(partial, encoding="utf8")

        def finish(delay):
            if delay == 1:
                self.source.write_text(partial + '"payload":{"type":"user_message","message":"hello"}}\n',
                                       encoding="utf8")

        with patch("time.sleep", side_effect=finish):
            hook.worker(self.vault, self.source, "codex")
        receipt, = (self.vault / ".obb-cache/hooks").glob("*.json")
        status = json.loads(receipt.read_text(encoding="utf8"))
        self.assertEqual((status["state"], status["attempt"]), ("ok", 2))
        self.assertEqual(len(list(v.notes(v.folder("sessions")))), 1)
        self.assertNotIn("hook-failed", {row["code"] for row in doctor(v)})

    def test_bad_payload_reports_generic_message(self):
        with patch.object(sys, "stdin", io.StringIO("invalid sensitive data")), \
                patch.object(sys, "argv", ["hook", "claude"]), patch.dict(os.environ, OBB_VAULT=str(self.vault)), \
                patch.object(sys, "stderr", io.StringIO()) as err:
            hook.main()
            self.assertIn("obb", err.getvalue())
            self.assertNotIn("sensitive", err.getvalue())
