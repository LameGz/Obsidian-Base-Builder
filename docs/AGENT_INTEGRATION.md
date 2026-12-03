# 智能体与剪藏集成

```sh
obb integrate ./my-vault --target all --out ./obb-integrations
```

默认输出到模板目录下的 `integrations/`，也可只选一个目标。

| 目标 | 使用方式 |
| --- | --- |
| `claude` | 合并 `CLAUDE.md`；把 `claude-hooks.json` 的事件合并进 `.claude/settings.json`，把 `obb_ingest_hook.py` 放进 `.claude/hooks/`。 |
| `codex` | 合并 `AGENTS.md`；把 `codex-hooks.json` 合并进 `.codex/hooks.json`，把 `obb_ingest_hook.py` 放进 `.codex/hooks/`，使用 `/hooks` 查看并信任。 |
| `cursor` | 复制 `.cursor/rules/obsidian-pkm-memory.mdc` 到项目相同位置。 |
| `opencode` | 合并 `AGENTS.md` 和 `opencode.json` 的 `instructions`，把 Skill 复制到配置引用的位置。 |
| `web-clipper` | 导入 `obsidian-web-clipper.json`，默认写入映射的收件箱。分类字典变化后重新导出。 |
| `qmd` | 安装 qmd、按需为知识目录创建集合，在宿主 MCP 配置合并 `mcp-qmd.json`。 |
| `basic-memory` | 在 Basic Memory 注册本地项目 `obsidian-notes`，选定要共享的知识目录，合并 `mcp-basic-memory.json`。 |

便携 Skill 位于 `obsidian-pkm-memory/SKILL.md`。使用 Skill 的宿主可将整个目录复制到宿主的 Skills 目录。先调用 `obb recall` 并核对规范笔记与来源，再提交待复核候选。[OpenCode 项目指令](https://opencode.ai/docs/instructions/) · [Web Clipper 模板](https://obsidian.md/help/web-clipper/templates) · [qmd](https://github.com/tobi/qmd#readme) · [Basic Memory 本地安装](https://docs.basicmemory.com/local/local-install)

## Hook 归档

设置 `OBB_VAULT` 为所选知识库的绝对路径，确认宿主的 Python 环境可运行 `python -m obb`。Claude 默认使用 `python3`，Windows 可按 PATH 改为 `python`，使用能展开 `CLAUDE_PROJECT_DIR` 的 shell。Codex 模板从 Git 根目录定位脚本。

Claude 的 `Stop`、`SessionStart` 和 Codex 的 `Stop`、`SessionEnd` 从标准输入获取宿主的 `transcript_path`。辅助脚本在后台调用导入。若导出未生成或目标未初始化，脚本直接返回。后台归档遇到问题时，用 `obb ingest ./my-vault --source ./example.jsonl --host codex --dry-run` 查看诊断。Cursor 与 OpenCode 可使用 SpecStory Markdown 或通用 JSON。[Claude Hooks](https://code.claude.com/docs/en/hooks) · [Codex Hooks](https://learn.chatgpt.com/docs/hooks) · [SpecStory Cursor 集成](https://docs.specstory.com/integrations/cursor)

## 会话与候选 JSON

```json
{
  "session_id": "demo-thread",
  "host": "generic",
  "title": "示例会话",
  "date": "2026-01-04",
  "messages": [
    {"role": "assistant", "content": "决定：用文件夹名称区分真实项目和练习。"}
  ]
}
```

候选文件为 JSON 数组。每项至少提供 `title` 和 `summary`，可补充 `kind`、`scope`、`source_session`、`domain`、`subdomain` 和 0–1 间的数值 `confidence`。来源优先用归档 UID 或 Wikilink。

```json
[
  {
    "title": "划分项目与练习",
    "kind": "decision",
    "summary": "用目录名称区分真实项目和练习。",
    "scope": "示例项目",
    "source_session": "session:generic:demo-thread",
    "domain": "management",
    "subdomain": "pm",
    "confidence": 0.9
  }
]
```

执行 `obb distill ./my-vault --from-json ./candidates.json` 提交人工复核。启用外部索引前先选定合适的知识目录，原始会话与候选优先留在 OBB 工作流中。
