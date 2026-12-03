"""Additive vault scaffolding and optional GitHub plugin installation."""

import json
import re
from urllib.parse import quote
from urllib.request import Request, urlopen

from .config import DATA, DEFAULT_FOLDERS, HOME, json_text, read_json, read_text, write_text

CORE_PLUGINS = (
    "bases", "properties", "daily-notes", "templates", "backlink", "bookmarks",
    "command-palette", "switcher", "file-explorer", "global-search",
    "outgoing-link", "graph",
)
PLUGINS = {
    "templater-obsidian": "SilentVoid13/Templater",
    "dataview": "blacksmithgu/obsidian-dataview",
    "calendar-beta": "liamcain/obsidian-calendar-plugin",
    "obsidian-tasks-plugin": "obsidian-tasks-group/obsidian-tasks",
    "obsidian-git": "Vinzent03/obsidian-git",
}
GITIGNORE = """# Obsidian workspace and local plugin state
.obsidian/workspace*
.obsidian/cache/
.obsidian/plugins/*/data.json
!.obsidian/plugins/templater-obsidian/data.json
.trash/
.obb-cache/

# Local session archives can contain sensitive material after redaction.
# Review which files to track before enabling a remote backup.
.DS_Store
Thumbs.db
desktop.ini
"""
DEMOS = {
    "projects": "示例项目.md", "areas": "示例领域.md", "resources": "示例常青笔记.md",
    "inbox": "示例网页剪藏.md", "candidates": "示例知识候选.md",
}


def render_taxonomy(taxonomy):
    lines = ["# 分类字典", "", "## 领域与子领域", ""]
    for domain, children in sorted(taxonomy["domains"].items()):
        lines.append(f"- **{domain}**" + (f" — {', '.join(children)}" if children else ""))
    lines.extend(["", "## 内容类型", ""])
    lines.extend(f"- {name}" for name in taxonomy["content_types"])
    return "\n".join(lines) + "\n"


def taxonomy_sync(vault):
    source = vault.path(vault.folders["templates"], "_taxonomy.json")
    if not source.is_file():
        raise ValueError("缺少 _taxonomy.json，请先运行 obb upgrade")
    target = vault.path(vault.folders["templates"], "_taxonomy.md")
    return vault.relative(target), write_text(target, render_taxonomy(vault.taxonomy()))


def _base_for_vault(text, vault):
    replacements = {
        json.dumps(path, ensure_ascii=False):
        json.dumps(vault.folders[role], ensure_ascii=False).replace("'", "''")
        for role, path in DEFAULT_FOLDERS.items()
    }
    return re.sub("|".join(map(re.escape, replacements)), lambda m: replacements[m[0]], text)


def scaffold(vault, *, initialize=False, force=False, demo=False, install=False, report=print):
    if initialize and not force and next(vault.notes(), None) is not None:
        raise ValueError("目录已有笔记。请使用 obb upgrade；--force 可继续补齐缺少的文件")
    if vault.engine == "templater" and initialize:
        report("Templater 模式需在 Obsidian 中启用 Templater 和新文件触发。")

    def create(path, content):
        if path.exists() or path.is_symlink():
            if not path.is_file():
                raise ValueError(f"文件位置已被占用：{vault.relative(path)}")
            report(f"skipped {vault.relative(path)}")
            return
        write_text(path, content)
        report(f"created {vault.relative(path)}")

    with vault.mutation():
        for role in vault.folders:
            folder = vault.folder(role)
            existed = folder.is_dir()
            folder.mkdir(parents=True, exist_ok=True)
            report(f"{'skipped' if existed else 'created'} {vault.relative(folder)}/")

        templates = vault.folders["templates"]
        daily_template = "" if vault.engine == "templater" else f"{templates}/Daily"
        create(vault.config_path, json_text(vault.config))
        create(vault.path(".gitignore"), GITIGNORE)
        create(vault.path(HOME), read_text(DATA / "home" / HOME)
               .replace("@@vault@@", quote(vault.root.name, safe=""))
               .replace("@@boards@@", vault.folders["boards"]))
        create(vault.path(".obsidian", "app.json"), json_text({
            "attachmentFolderPath": vault.folders["attachments"],
            "newLinkFormat": "shortest", "newFileLocation": "folder",
            "newFileFolderPath": vault.folders["inbox"],
        }))
        create(vault.path(".obsidian", "daily-notes.json"), json_text({
            "folder": vault.folders["daily"], "template": daily_template, "format": "YYYY-MM-DD",
        }))
        create(vault.path(".obsidian", "templates.json"), json_text({"folder": templates}))
        create(vault.path(".obsidian", "core-plugins.json"), json_text(dict.fromkeys(CORE_PLUGINS, True)))
        create(vault.path(".obsidian", "community-plugins.json"), json_text([]))
        if vault.engine == "templater":
            create(vault.path(".obsidian", "plugins", "templater-obsidian", "data.json"), json_text({
                "data_version": 2, "templates_folder": f"{templates}/templater",
                "trigger_on_file_creation_mode": "folder", "only_trigger_for_matching_files": True,
                "folder_templates": [{"folder": vault.folders["daily"],
                                      "template": f"{templates}/templater/Daily.md"}],
            }))

        for source_folder, target_folder in (
            ("templates", templates), ("templates_templater", f"{templates}/templater"),
        ):
            for source in sorted((DATA / source_folder).glob("*.md")):
                create(vault.path(target_folder, source.name), read_text(source))
        create(vault.path(templates, "_taxonomy.json"), read_text(DATA / "taxonomy.json"))
        taxonomy_md = vault.path(templates, "_taxonomy.md")
        if taxonomy_md.exists():
            report(f"skipped {vault.relative(taxonomy_md)}")
        else:
            create(taxonomy_md, render_taxonomy(vault.taxonomy()))
        for source in sorted((DATA / "bases").glob("*.base")):
            create(vault.path(vault.folders["boards"], source.name), _base_for_vault(read_text(source), vault))
        if demo:
            for role, name in DEMOS.items():
                create(vault.path(vault.folders[role], name), read_text(DATA / "demo" / name))

    return install_plugins(vault, report) if install else []


def _download(url):
    request = Request(url, headers={"User-Agent": "obsidian-base-builder", "Accept": "application/json"
                                   if url.startswith("https://api.github.com/") else "*/*"})
    with urlopen(request, timeout=20) as response:
        return response.read().decode("utf-8-sig")


def install_plugins(vault, report=print):
    config = vault.path(".obsidian", "community-plugins.json")
    enabled = read_json(config)
    if not isinstance(enabled, list) or not all(isinstance(item, str) for item in enabled):
        raise ValueError("community-plugins.json 须为插件 ID 数组")
    failures = []
    for plugin_id, repo in PLUGINS.items():
        try:
            tag = "tags/2.0.0-beta.2" if plugin_id == "calendar-beta" else "latest"
            release = json.loads(_download(f"https://api.github.com/repos/{repo}/releases/{tag}"))
            urls = {asset["name"]: asset["browser_download_url"] for asset in release["assets"]}
            if not {"manifest.json", "main.js"} <= urls.keys():
                raise ValueError("发布缺少 manifest.json 或 main.js")
            assets = {name: _download(urls[name]) for name in ("manifest.json", "main.js", "styles.css")
                      if name in urls}
            if json.loads(assets["manifest.json"]).get("id") != plugin_id:
                raise ValueError("manifest ID 与预期不一致")
            with vault.mutation():
                enabled = read_json(config)
                for name, content in assets.items():
                    write_text(vault.path(".obsidian", "plugins", plugin_id, name), content)
                if plugin_id == "calendar-beta":
                    enabled = [item for item in enabled if item != "calendar"]
                if plugin_id not in enabled:
                    enabled.append(plugin_id)
                write_text(config, json_text(enabled))
            report(f"installed {plugin_id}")
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            failures.append(f"{plugin_id} 安装失败：{error}")
    return failures


def daily_template(vault, day):
    template = vault.path(vault.folders["templates"], "Daily.md")
    text = read_text(template) if template.is_file() else read_text(DATA / "templates" / "Daily.md")
    if "<%" in text:
        text = read_text(DATA / "templates" / "Daily.md")
    return (text.replace("{{date:YYYY-MM-DD}}", day).replace("{{date}}", day)
            .replace("{{title}}", day))
