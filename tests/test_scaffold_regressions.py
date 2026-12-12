import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from obb.config import Vault, json_text, read_json, read_text, write_text
from obb.frontmatter import Note
from obb.integrate import integrate
from obb.scaffold import install_plugins, scaffold


class ScaffoldRegressionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "库"
        self.vault = Vault(self.root, allow_missing=True)
        self.config = self.root / ".obb.json"
        self.daily = self.root / ".obsidian/daily-notes.json"

    def test_export_preserves_every_local_edit_until_explicit_overwrite(self):
        scaffold(self.vault, report=lambda _: None)
        out = self.root.parent / "exports"
        result = integrate(self.vault, "all", out)
        original = {Path(path): read_text(Path(path)) for action, path in result}
        self.assertEqual(len(original), 11)
        self.assertEqual({action for action, _ in integrate(self.vault, "all", out)}, {"unchanged"})
        for path in original:
            write_text(path, "local edit")
        self.assertEqual({action for action, _ in integrate(self.vault, "all", out)}, {"skipped"})
        self.assertTrue(all(read_text(path) == "local edit" for path in original))
        integrate(self.vault, "codex", out, overwrite=True)
        self.assertEqual(read_text(out / "AGENTS.md"), original[(out / "AGENTS.md").resolve()])
        self.assertEqual(read_text(out / "CLAUDE.md"), "local edit")
        integrate(self.vault, "all", out, overwrite=True)
        self.assertEqual({path: read_text(path) for path in original}, original)

    def test_explicit_engine_persists_in_preconfigured_vault(self):
        preset = {"folders": {"daily": "Journal"}, "custom": {"keep": True}}
        write_text(self.config, json_text(preset))
        vault = Vault(self.root, engine="templater")
        scaffold(vault, initialize=True, report=lambda _: None)
        self.assertEqual(read_json(self.config), preset | {"template_engine": "templater"})
        self.assertEqual(Vault(self.root).engine, "templater")
        self.assertEqual(read_json(self.daily)["template"], "")
        settings = read_json(self.root / ".obsidian/plugins/templater-obsidian/data.json")
        self.assertEqual(settings["folder_templates"][0]["folder"], "Journal")

    def test_explicit_engine_conflicts_do_not_overwrite_settings(self):
        write_text(self.config, '{"template_engine":"core"}')
        with self.assertRaisesRegex(ValueError, "template_engine"):
            scaffold(Vault(self.root, engine="templater"), initialize=True, force=True)
        self.assertEqual(read_text(self.config), '{"template_engine":"core"}')
        self.assertFalse(self.daily.exists())
        write_text(self.config, "{}")
        write_text(self.daily, '{"template":"my-custom-daily"}')
        with self.assertRaisesRegex(ValueError, "daily-notes"):
            scaffold(Vault(self.root, engine="templater"), initialize=True, force=True)
        self.assertEqual(read_text(self.config), "{}")
        self.assertEqual(read_text(self.daily), '{"template":"my-custom-daily"}')
        self.assertFalse((self.root / ".obsidian/plugins/templater-obsidian/data.json").exists())
        write_text(self.daily, '{"template":""}')
        plugin = self.root / ".obsidian/plugins/templater-obsidian/data.json"
        write_text(plugin, '{"folder_templates":[]}')
        with self.assertRaisesRegex(ValueError, "folder_templates"):
            scaffold(Vault(self.root, engine="templater"), initialize=True, force=True)
        self.assertEqual(read_text(self.config), "{}")
        self.assertEqual(read_text(plugin), '{"folder_templates":[]}')

    def test_renamed_and_moved_demo_is_not_recreated(self):
        scaffold(self.vault, initialize=True, demo=True, report=lambda _: None)
        original = self.vault.folder("projects") / "示例项目.md"
        moved = self.vault.folder("archive") / "手工改名.md"
        original.rename(moved)
        custom = read_text(moved) + "\n手工编辑\n"
        write_text(moved, custom)
        events = []
        scaffold(self.vault, initialize=True, force=True, demo=True, report=events.append)
        self.assertFalse(original.exists())
        self.assertEqual(read_text(moved), custom)
        self.assertTrue(any("手工改名.md" in event for event in events))
        ids = [Note(read_text(path)).properties.get("uid") for path in self.vault.notes()]
        self.assertEqual(ids.count("demo:project"), 1)

    def _install(self, fail_at, *, entry="new entry", on_failure=None):
        def download(url):
            files = {"manifest.json": '{"id":"sample","version":"2"}',
                     "main.js": entry, "styles.css": "new style"}
            if url in files:
                return files[url]
            return json.dumps({"assets": [{"name": name, "browser_download_url": name}
                                           for name in files]})

        def write(path, content):
            if path.name == fail_at:
                if on_failure:
                    on_failure()
                raise PermissionError("simulated file lock")
            return write_text(path, content)

        with patch("obb.scaffold.PLUGINS", {"sample": "org/sample"}), \
                patch("obb.scaffold._download", side_effect=download), \
                patch("obb.scaffold.write_text", side_effect=write):
            return install_plugins(self.vault, report=lambda _: None)

    def test_failed_upgrade_rolls_back_existing_plugin_with_user_settings(self):
        scaffold(self.vault, report=lambda _: None)
        folder = self.root / ".obsidian/plugins/sample"
        enabled = self.root / ".obsidian/community-plugins.json"
        write_text(enabled, '["sample","other"]')
        write_text(folder / "data.json", '{"manual":true}')
        write_text(folder / "manifest.json", '{"id":"sample","version":"1"}')
        write_text(folder / "main.js", "old entry")
        write_text(folder / "styles.css", "old style")
        before = {p: p.read_bytes() for p in folder.iterdir()}
        for fail_at in ("main.js", "manifest.json", "styles.css"):
            with self.subTest(file=fail_at):
                self.assertIn("simulated file lock", self._install(fail_at)[0])
                self.assertEqual({p: p.read_bytes() for p in folder.iterdir()}, before)
                self.assertEqual(read_text(enabled), '["sample","other"]')
        self.assertEqual(self._install(None), [])
        self.assertEqual(read_json(folder / "manifest.json")["version"], "2")
        self.assertEqual(read_text(folder / "data.json"), '{"manual":true}')

    def test_failed_activation_removes_only_new_files(self):
        scaffold(self.vault, report=lambda _: None)
        folder = self.root / ".obsidian/plugins/sample"
        write_text(folder / "data.json", '{"manual":true}')
        self.assertIn("simulated file lock", self._install("community-plugins.json")[0])
        self.assertEqual(list(folder.iterdir()), [folder / "data.json"])
        self.assertEqual(read_json(self.root / ".obsidian/community-plugins.json"), [])
        self.assertIn("main.js", self._install(None, entry="  ")[0])
        self.assertEqual(list(folder.iterdir()), [folder / "data.json"])

    def test_rollback_keeps_external_changes_and_reports_conflicting_path(self):
        scaffold(self.vault, report=lambda _: None)
        entry = self.root / ".obsidian/plugins/sample/main.js"
        write_text(entry, "old")
        errors = self._install("manifest.json", on_failure=lambda: write_text(entry, "external"))
        self.assertIn("未能回滚", errors[0])
        self.assertIn("main.js", errors[0])
        self.assertEqual(read_text(entry), "external")
        self.assertFalse((entry.parent / "styles.css").exists())
