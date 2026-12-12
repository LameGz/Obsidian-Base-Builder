"""Export opt-in, host-specific integration examples."""

from pathlib import Path

from .config import DATA, checked_write, json_text, read_json, read_text

TARGETS = ("claude", "codex", "cursor", "opencode", "web-clipper", "qmd", "basic-memory")
ROUTING = """# Obsidian 知识库路由

- 使用用户确认的库目录，读取 `.obb.json` 确认各目录职责。
- 先执行 `obb recall "<vault>" "<查询>" --canonical-only --json`，打开命中笔记复核来源与适用范围。需要普通项目和领域笔记时再去掉 `--canonical-only`。
- 使用 `obb ingest` 把会话归档到专用目录。PARA 目录只接收经复核的知识或项目材料。
- 同一项目的笔记可加 `--scope "<项目>"` 精确检索。按需用 `obb ingest "<vault>" --source "<文件>" --distill` 归档并提炼。
- 结构化候选可带 scope 和 decision_key，用 `obb distill "<vault>" --from-json candidates.json` 提交。用 `obb review "<vault>" --json` 向用户展示冲突，等待用户决定是否替换或并存。
- 保留人写的属性和正文。由用户决定哪些候选应晋升，复用时以当前证据和要求为准。
"""


def _hook_config(host):
    if host == "claude":
        command = {
            "type": "command",
            "command": 'python3 "${CLAUDE_PROJECT_DIR}/.claude/hooks/obb_ingest_hook.py" claude',
            "async": True, "timeout": 5,
        }
        events = ("Stop", "SessionStart")
    else:
        command = {
            "type": "command",
            "command": 'python3 "$(git rev-parse --show-toplevel)/.codex/hooks/obb_ingest_hook.py" codex',
            "commandWindows": 'powershell.exe -NoProfile -Command "python (Join-Path (git rev-parse --show-toplevel) .codex/hooks/obb_ingest_hook.py) codex"',
            "timeout": 3,
        }
        events = ("Stop", "SessionEnd")
    return {"hooks": {event: [{"hooks": [command]}] for event in events}}


def _clipper(vault):
    template = read_json(DATA / "web_clipper_template.json")
    taxonomy = vault.taxonomy()
    options = ["> [!info]- 分类字典"]
    options.extend(f"> - {domain} — {', '.join(children)}" for domain, children in sorted(taxonomy["domains"].items()))
    options.append("> - 内容类型 — " + "、".join(taxonomy["content_types"]))
    template["path"] = vault.folders["inbox"]
    template["noteContentFormat"] = template["noteContentFormat"].replace("@@taxonomy@@", "\n".join(options))
    return template


def integrate(vault, target, out=None, overwrite=False):
    selected = set(TARGETS if target == "all" else (target,))
    output = Path(out).expanduser().resolve() if out else vault.path(vault.folders["templates"], "integrations")
    files = {"obsidian-pkm-memory/SKILL.md": read_text(DATA / "skill_obsidian_pkm.md")}
    if "claude" in selected:
        files["CLAUDE.md"] = ROUTING
        files["claude-hooks.json"] = json_text(_hook_config("claude"))
    if selected & {"codex", "opencode"}:
        files["AGENTS.md"] = ROUTING
    if "codex" in selected:
        files["codex-hooks.json"] = json_text(_hook_config("codex"))
    if selected & {"claude", "codex"}:
        files["obb_ingest_hook.py"] = read_text(DATA / "obb_ingest_hook.py")
    if "cursor" in selected:
        files[".cursor/rules/obsidian-pkm-memory.mdc"] = (
            "---\ndescription: Obsidian 知识检索与候选复核\nalwaysApply: true\n---\n" + ROUTING
        )
    if "opencode" in selected:
        files["opencode.json"] = json_text({
            "$schema": "https://opencode.ai/config.json",
            "instructions": ["obsidian-pkm-memory/SKILL.md"],
        })
    if "web-clipper" in selected:
        files["obsidian-web-clipper.json"] = json_text(_clipper(vault))
    if "qmd" in selected:
        files["mcp-qmd.json"] = json_text({"mcpServers": {"qmd": {"command": "qmd", "args": ["mcp"]}}})
    if "basic-memory" in selected:
        files["mcp-basic-memory.json"] = json_text({
            "mcpServers": {"basic-memory": {
                "command": "uvx", "args": ["basic-memory", "mcp", "--project", "obsidian-notes"],
            }},
        })
    results = []
    for name, content in sorted(files.items()):
        path = output / name
        if not path.resolve().is_relative_to(output):
            raise ValueError(f"集成输出路径超出目标目录：{name}")
        existing = read_text(path) if path.exists() else None
        if existing == content:
            action = "unchanged"
        elif existing is not None and not overwrite:
            action = "skipped"
        else:
            checked_write(path, content, existing)
            action = "written"
        results.append((action, str(path)))
    return results
