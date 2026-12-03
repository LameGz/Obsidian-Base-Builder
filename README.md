# Obsidian Base Builder

**用中文 PARA 搭起个人知识库，把会话里的决策、经验和偏好变成可复查的笔记。**

`obb` 用 Markdown、Obsidian 原生 Bases 和 Python 3.10+ 标准库完成建库、归档、人工复核与检索。基础闭环可离线运行，社区插件和外部检索工具按需接入。

## 三分钟上手

在仓库目录执行：

```sh
python -m obb init ./my-vault --with-demo
python -m obb doctor ./my-vault
python -m obb recall ./my-vault "学习 资料"
```

在支持 Bases 的 Obsidian 版本中，将 `my-vault` 作为库打开，再进入 `00_首页.md`。首页提供今日日志、待处理收件箱与候选、活跃项目与知识看板三个入口。示例笔记由 `--with-demo` 加入。

也可以用 `python -m pip install .` 安装 `obb`，或在仓库根目录运行 `scripts/obb.ps1` 和 `sh scripts/obb.sh`。如需分发，可用 `python -m pip wheel --no-deps . -w dist` 构建 wheel，再用 `python -m pip install --no-deps <wheel>` 安装。构建使用 setuptools，CLI 运行时只需 Python。

## 中文 PARA 与智能体记忆

| 目录 | 用途 |
| --- | --- |
| `00_收件箱` | 随手记、剪藏和待分拣素材 |
| `01_项目`、`02_领域` | 有完成条件的行动、长期维护的职责 |
| `03_资源`、`04_归档` | 可复用知识和已结束的材料 |
| `05_日志` | 日期笔记和当日会话索引 |
| `06_会话与记忆` | 会话档案、待复核候选、稳定记忆 |
| `90_模板`、`95_看板`、`99_附件` | 模板、Bases 和附件 |

`.obb.json` 的 `folders` 可修改目录映射。数字前缀便于在文件树中保持使用顺序。

```mermaid
flowchart LR
    A[会话导出] --> B[脱敏归档]
    B --> C[每日日志]
    B --> D[待复核知识候选]
    D --> E{人工复核}
    E -->|晋升| F[常青资源 / 稳定记忆 / 项目]
    F --> G[中英文召回]
    G --> H[智能体复用并核对来源]
    F -. 追溯来源 .-> B
```

## 跑一遍记忆闭环

将会话导出到独立目录，支持 Claude Code 和 Codex JSONL、SpecStory Markdown 或通用 JSON/Markdown。

```sh
obb ingest ./my-vault --source ./session-exports --dry-run
obb ingest ./my-vault --source ./session-exports
obb distill ./my-vault
obb promote ./my-vault "<候选笔记的库内路径>" --to evergreen --domain cs
obb recall ./my-vault "要查的决策或经验" --json
```

复核摘要、适用范围和来源后再晋升。修订时把旧笔记的 `uid` 传给 `--supersedes`，新旧笔记会记录修订关系。用 `recall --include-all` 可同时查看新旧版本。

## 命令一览

| 命令 | 用途与选项 |
| --- | --- |
| `init <vault>` | 建库，支持 `--with-demo`、`--template-engine`、`--install-plugins`、`--force`。 |
| `upgrade <vault>` | 补齐已有库缺少的目录、模板、看板和配置。 |
| `taxonomy-sync <vault>` | 用 `_taxonomy.json` 重新生成 `_taxonomy.md`。 |
| `doctor <vault>` | 只读检查，支持 `--json`、`--strict`、`--stale-days 14`。 |
| `ingest <vault> --source <path>` | 脱敏归档并更新日记回链，支持 `--host`、`--dry-run`。 |
| `distill <vault>` | 离线提炼候选，也可用 `--session` 指定档案或用 `--from-json` 导入候选。 |
| `promote <vault> <candidate> --to <type>` | 晋升为 `evergreen`、`memory` 或 `project`，支持 `--domain`、`--subdomain`、`--supersedes`。 |
| `recall <vault> <query>` | 中英文检索，支持 `--top`、`--domain`、`--include-sessions`、`--include-all`、`--json`。 |
| `integrate <vault> --target all` | 导出智能体、剪藏和 MCP 配置，支持 `--out`。 |

## 可选插件与 Git 备份

默认使用核心 Templates，Templater 变体位于 `90_模板/templater/`。如需用 Templater 自动创建日记，初始化时选 `--template-engine templater`，再启用 Templater 的新文件触发。

`--install-plugins` 从 GitHub Releases 安装 Templater、Dataview、Calendar Beta、Tasks 和 Obsidian Git。在 Obsidian 打开该库后，可在社区插件设置中启用已安装插件。Calendar 使用官方 `2.0.0-beta.2` 发布，目录、manifest 和启用项统一为 `calendar-beta`。[Calendar Beta 发布](https://github.com/liamcain/obsidian-calendar-plugin/releases/tag/2.0.0-beta.2)

可以在库中运行 `git init`，用 `git status --short` 检查后选择备份的笔记及配置。配置私有远端或自动备份前，请核对哪些会话、记忆和附件适合离开本机。经过凭据脱敏的归档仍可能含有个人或业务信息。

[架构与文件约定](docs/ARCHITECTURE.md) · [智能体与剪藏集成](docs/AGENT_INTEGRATION.md) · [从 v1 迁移](docs/MIGRATION_GUIDE.md)

## 本地测试

```sh
python -m unittest discover -s tests -v
python -m pytest -q
```
