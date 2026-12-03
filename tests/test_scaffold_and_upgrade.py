import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from obb.config import DEFAULT_FOLDERS, Vault, read_json, read_text, write_text
from obb.integrate import integrate
from obb.scaffold import CORE_PLUGINS, PLUGINS, scaffold, taxonomy_sync


class ScaffoldTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "示例知识库"
        self.vault = Vault(self.root, allow_missing=True)

    def scaffold(self, **options):
        lines = []
        failures = scaffold(self.vault, report=lines.append, **options)
        self.assertFalse(failures)
        return lines

    def test_init_default_assets_and_idempotent_upgrade(self):
        self.scaffold(initialize=True, demo=True)
        self.assertEqual(self.vault.config["folders"], DEFAULT_FOLDERS)
        self.assertTrue(all(self.vault.folder(role).is_dir() for role in DEFAULT_FOLDERS))
        config = read_json(self.root / ".obb.json")
        self.assertEqual(config["preset"], "para-cn")
        self.assertEqual(config["template_engine"], "core")
        self.assertEqual(read_json(self.root / ".obsidian/core-plugins.json"), dict.fromkeys(CORE_PLUGINS, True))
        self.assertEqual(read_json(self.root / ".obsidian/community-plugins.json"), [])
        templates = self.vault.folder("templates")
        self.assertEqual(len(list(templates.glob("*.md"))), 10)
        for template in templates.glob("*.md"):
            self.assertNotIn("<%", read_text(template))
        self.assertEqual(len(list((templates / "templater").glob("*.md"))), 9)
        self.assertEqual(len(list(self.vault.folder("boards").glob("*.base"))), 5)
        for role in ("projects", "areas", "resources", "inbox", "candidates"):
            self.assertEqual(len(list(self.vault.notes(self.vault.folder(role)))), 1)
        home = read_text(self.root / "00_首页.md")
        self.assertEqual(sum(line.startswith("## ") for line in home.splitlines()), 3)
        self.assertEqual(home.count(".base"), 5)
        unchanged = {path: path.read_bytes() for path in self.root.rglob("*") if path.is_file()}
        self.assertTrue(all(line.startswith("skipped ") for line in self.scaffold()))
        self.assertEqual(unchanged, {path: path.read_bytes() for path in self.root.rglob("*") if path.is_file()})

    def test_refuses_nonempty_init_and_preserves_custom_assets(self):
        self.root.mkdir()
        note = self.root / "已有笔记.md"
        write_text(note, "# 已有笔记\n")
        with self.assertRaisesRegex(ValueError, "obb upgrade"):
            self.scaffold(initialize=True)
        self.assertEqual(list(self.root.iterdir()), [note])
        custom = self.vault.folder("templates") / "Daily.md"
        write_text(custom, "# 我的模板")
        taxonomy = self.vault.folder("templates") / "_taxonomy.md"
        write_text(taxonomy, "# 人工分类说明")
        obsidian = self.root / ".obsidian" / "app.json"
        write_text(obsidian, '{"user_setting": true}\n')
        lines = self.scaffold()
        self.assertIn("skipped 90_模板/Daily.md", lines)
        self.assertEqual(read_text(custom), "# 我的模板")
        self.assertEqual(read_text(taxonomy), "# 人工分类说明")
        self.assertEqual(read_json(obsidian), {"user_setting": True})
        self.scaffold(initialize=True, force=True)
        self.assertEqual(read_text(note), "# 已有笔记\n")

    def test_custom_roles_taxonomy_templater_and_integration(self):
        write_text(self.root / ".obb.json", json.dumps({
            "folders": {"inbox": "笔记/Inbox", "daily": "Journal", "boards": "Views", "templates": "Snippets"},
            "template_engine": "templater",
        }))
        self.vault = Vault(self.root)
        self.scaffold()
        self.assertIn('file.inFolder("笔记/Inbox")', read_text(self.root / "Views/收件箱待分拣.base"))
        self.assertIn("[[Views/", read_text(self.root / "00_首页.md"))
        self.assertEqual(read_json(self.root / ".obsidian/daily-notes.json")["folder"], "Journal")
        settings = read_json(self.root / ".obsidian/plugins/templater-obsidian/data.json")
        self.assertTrue(settings["only_trigger_for_matching_files"])
        self.assertEqual(settings["folder_templates"], [{"folder": "Journal", "template": "Snippets/templater/Daily.md"}])
        write_text(self.root / "Snippets/_taxonomy.json", '{"domains":{"custom":["skill"]},"content_types":["essay"]}')
        self.assertTrue(taxonomy_sync(self.vault)[1])
        self.assertFalse(taxonomy_sync(self.vault)[1])
        self.assertIn("custom", read_text(self.root / "Snippets/_taxonomy.md"))
        output = self.root / "Export"
        integrate(self.vault, "all", output)
        expected = {
            "AGENTS.md", "CLAUDE.md", "claude-hooks.json", "codex-hooks.json", "obb_ingest_hook.py",
            ".cursor/rules/obsidian-pkm-memory.mdc", "opencode.json", "obsidian-web-clipper.json",
            "mcp-qmd.json", "mcp-basic-memory.json", "obsidian-pkm-memory/SKILL.md",
        }
        self.assertTrue(all((output / name).is_file() for name in expected))
        clipper = read_json(output / "obsidian-web-clipper.json")
        self.assertEqual(clipper["path"], "笔记/Inbox")
        self.assertIn("custom", clipper["noteContentFormat"])
        self.assertIn("essay", clipper["noteContentFormat"])
        self.assertEqual(set(read_json(output / "claude-hooks.json")["hooks"]), {"Stop", "SessionStart"})
        self.assertEqual(set(read_json(output / "codex-hooks.json")["hooks"]), {"Stop", "SessionEnd"})
        write_text(output / "AGENTS.md", "# 人工规则")
        integrate(self.vault, "codex", output)
        self.assertEqual(read_text(output / "AGENTS.md"), "# 人工规则")

    def test_installer_uses_calendar_beta_folder_and_enabled_id(self):
        self.scaffold()
        write_text(self.root / ".obsidian" / "community-plugins.json", '["calendar","another-plugin"]')
        calls = []

        def download(url):
            calls.append(url)
            if url.startswith("https://api.github.com/"):
                repo = url.split("/repos/")[1].split("/releases/")[0]
                plugin_id = next(key for key, value in PLUGINS.items() if value == repo)
                return json.dumps({"assets": [
                    {"name": asset, "browser_download_url": f"https://example.invalid/{plugin_id}/{asset}"}
                    for asset in ("main.js", "manifest.json", "styles.css", "unrelated.zip")
                ]})
            plugin_id, asset = url.rsplit("/", 2)[1:]
            return json.dumps({"id": plugin_id}) if asset == "manifest.json" else "mock"

        with patch("obb.scaffold._download", side_effect=download):
            self.scaffold(initialize=True, force=True, install=True)
        enabled = read_json(self.root / ".obsidian/community-plugins.json")
        self.assertEqual(set(enabled), {*PLUGINS, "another-plugin"})
        self.assertTrue((self.root / ".obsidian/plugins/calendar-beta/manifest.json").is_file())
        self.assertFalse((self.root / ".obsidian/plugins/calendar").exists())
        self.assertTrue(any(url.endswith("/tags/2.0.0-beta.2") for url in calls))
        self.assertFalse(any("unrelated.zip" in url for url in calls))

    def test_network_error_leaves_core_scaffold_usable(self):
        with patch("obb.scaffold._download", side_effect=OSError("connection unavailable")):
            failures = scaffold(self.vault, initialize=True, install=True, report=lambda _: None)
        self.assertEqual(len(failures), 5)
        self.assertIn("calendar-beta", "\n".join(failures))
        self.assertEqual(read_json(self.root / ".obsidian/community-plugins.json"), [])
        self.assertTrue((self.root / "00_首页.md").is_file())
