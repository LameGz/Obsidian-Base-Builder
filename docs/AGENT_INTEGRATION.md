# 智能体与剪藏集成

```sh
obb integrate ./my-vault --target all --out ./obb-integrations
```

默认输出到模板目录下的 `integrations/`，也可只选一个目标。已有文件内容不同时默认显示 `skipped`。需要更新时建议先导出到新目录对比，`--overwrite` 会替换选定的已有文件，包括共享的 Skill。更新 CLI 后需同步更新宿主中的脚本和规则。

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

默认只归档。需要同步提炼时，在启动宿主的环境中设置 `OBB_AUTO_DISTILL=1`，更新宿主中的 `obb_ingest_hook.py` 后再启动。该选项调用 `ingest --distill`，只生成待复核候选，不自动发布。去掉变量即可关闭。手动运行 `obb review ./my-vault` 对照新旧摘要，或让智能体通过 `--json` 展示待审列表。

Claude 的 `Stop`、`SessionStart` 和 Codex 的 `Stop`、`SessionEnd` 从标准输入的 UTF-8 JSON 获取宿主的 `transcript_path`。未指定 Vault 或宿主没提供路径时跳过归档。目标库需有 `.obb.json`。路径有效时，脚本启动后台任务，在等待 0.35 秒后读取 JSONL。文件尚未就绪、导入失败或导入期间继续追加时，间隔 1 秒和 3 秒再试，共至多 3 次，每次最多等待 120 秒。

本地状态保存在 `.obb-cache/hooks/<host>-<路径摘要>.json`，包含状态、时间、尝试次数和退出码，不保存原文与完整路径。`queued` 表示已排队，`retrying` 正在重试，`ok` 表示本次读取成功，`failed` 表示任务未完成。宿主命令返回不代表导入已经结束。`doctor` 会提示失败和超过 10 分钟未完成的任务。检查宿主 Python 环境后可运行 `obb ingest ./my-vault --source ./example.jsonl --host codex --dry-run` 验证，再移除 `--dry-run` 手动补录。手动补录不改旧 Hook 的状态文件，下一次同源 Hook 会刷新它。

Cursor 与 OpenCode 可使用 SpecStory Markdown 或通用 JSON。[Claude Hooks](https://code.claude.com/docs/en/hooks) · [Codex Hooks](https://learn.chatgpt.com/docs/hooks) · [SpecStory Cursor 集成](https://docs.specstory.com/integrations/cursor)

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

候选文件为 JSON 数组。每项至少提供 `title` 和 `summary`，可补充 `kind`、`scope`、`decision_key`、`source_session`、`domain`、`subdomain` 和 0–1 间的数值 `confidence`。来源优先用归档 UID 或 Wikilink。同一项目沿用相同的 `scope`，同一约定在不同客户端沿用同一个 `decision_key`。可在 Obsidian 复核候选时手填这两项。

```json
[
  {
    "title": "划分项目与练习",
    "kind": "decision",
    "summary": "用目录名称区分真实项目和练习。",
    "scope": "示例项目",
    "decision_key": "project.directory-rule",
    "source_session": "session:generic:demo-thread",
    "domain": "management",
    "subdomain": "pm",
    "confidence": 0.9
  }
]
```

执行 `obb distill ./my-vault --from-json ./candidates.json` 提交人工复核。启用外部索引前先选定合适的知识目录，原始会话与候选优先留在 OBB 工作流中。
