# Obsidian Base Builder (`obb`)

> **把 Obsidian 打造成开箱即用的个人知识库 + AI 智能体记忆中枢。**  
> 一条命令构建 **中文 PARA 目录 + 原生 Obsidian Bases 看板 + 智能体会话自动存取闭环**——零第三方依赖、零社区插件即可使用、绝不覆盖人工手写笔记。

![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Zero Dependencies](https://img.shields.io/badge/Runtime_Deps-Zero_(Stdlib_Only)-2ea44f)
![Obsidian Bases](https://img.shields.io/badge/Obsidian-Native_Bases_Ready-7C3AED?logo=obsidian&logoColor=white)
![Agents](https://img.shields.io/badge/Agents-Claude_%7C_Codex_%7C_Cursor_%7C_OpenCode-111827)

---

## 为什么做这个工具？

很多人搭完 Obsidian 知识库两周就吃灰，同时每天和 Claude Code / Codex / Cursor 聊出大量有价值的架构决策和踩坑经验，却全沉在了终端历史里。`Obsidian Base Builder v2.0` 专注解决四个核心痛点：

1. **降低启动阻力**：告别手抄模板和 JSON，10 秒生成带首页、5 张原生 `.base` 看板、9 套模板和分类字典的完整 Vault；默认使用 Obsidian 核心模板语法，**不装任何社区插件也能直接用**。
2. **会话不丢，也不污染知识库**：自动把多宿主智能体会话**脱敏归档**到独立隔离区并回链当日日志，经过蒸馏和人工复核后，才晋升到正式知识库，不往 PARA 倒聊天垃圾。
3. **人工共编绝对安全**：以稳定 `uid` 幂等合并会话，所有自动写入均限定在 `<!-- obb:auto:start/end -->` 标记区内；你补充的批注、标题改名和自定义 YAML 字段在重跑同步后 100% 保留。
4. **越用越准的记忆召回**：内置零依赖**中英混合 BM25 检索**，默认只召回已确认的活跃知识；旧决策被 `--supersedes` 修订后自动降权，新会话优先命中最新结论并可一键溯源。

---

## 30 秒快速上手

只需本机有 **Python 3.10+**，无需安装任何第三方依赖包：

```bash
git clone https://github.com/LameGz/Obsidian-Base-Builder.git
cd Obsidian-Base-Builder

# 1. 创建带演示数据的知识库（立刻看到看板效果）
python -m obb init ./my-vault --with-demo

# 2. 只读健康巡检（验证目录、链接、分类、插件与脱敏状态）
python -m obb doctor ./my-vault

# 3. 体验内置中英文知识召回
python -m obb recall ./my-vault "学习 资料"
```

用 **Obsidian**（支持原生 Bases 的版本）以「打开本地仓库」方式打开 `./my-vault`，进入 **`00_首页.md`**，即可直接看到三大日常入口：**今日日志**、**待处理收件箱与候选**、**活跃项目与知识看板**。

> **其他运行方式**：
> - **快捷脚本**：Windows 下直接运行 `.\scripts\obb.ps1 init ./my-vault --with-demo`；macOS/Linux 运行 `sh scripts/obb.sh init ./my-vault --with-demo`。
> - **安装为全局命令 `obb`**：`python -m pip install .`（或离线打包 `python -m pip wheel --no-deps . -w dist` 后安装）。
> - **接入已有知识库**：使用严格非破坏性的 `python -m obb upgrade ./existing-vault`，仅补齐缺失文件，绝不覆盖现有笔记。

---

## 知识库目录体系（PARA + Bases + AI 记忆分层）

数字前缀控制侧边栏自然顺序，把「行动」「知识」「时间轴」与「AI 原始会话」清晰隔离：

```text
my-vault/
├── 00_首页.md                    ← 总控台：今日入口 + 内嵌 4 张实时 Bases 看板
├── 00_收件箱/                    ← 零阻力临时捕获（随手记、网页剪藏、待分拣素材）
├── 01_项目/                      ← Projects：有明确完成定义与截止日期的行动
├── 02_领域/                      ← Areas：长期职责与学科 + 领域 MOC 索引页
├── 03_资源/                      ← Resources：读书笔记、参考资料、Evergreen 常青知识
├── 04_归档/                      ← Archives：已结束项目与非活跃内容
├── 05_日志/                      ← Daily Notes：时间轴 + 当日智能体会话自动回链
├── 06_会话与记忆/                ← AI 智能体记忆闭环隔离区
│   ├── 01_会话档案/              ← 去敏会话存档（按 host + session_id 幂等合并）
│   ├── 02_知识候选/              ← 从会话提炼的待复核候选（决策 / 教训 / 偏好）
│   └── 03_稳定记忆/              ← 人工确认的跨会话长期记忆与偏好（canonical: true）
├── 90_模板/                      ← 9 套零插件核心模板 + templater/ 变体 + 分类字典
│   ├── _taxonomy.json            ← 机器可读分类单一事实来源（领域 / 子领域 / 内容类型）
│   └── _taxonomy.md              ← 由 `obb taxonomy-sync` 自动生成的人类阅读版
├── 95_看板/                      ← 5 张原生 Obsidian Bases (`.base`) 可视化视图
│   ├── 收件箱待分拣.base
│   ├── 活跃项目.base
│   ├── 知识候选待复核.base
│   ├── 知识库总览.base
│   └── 智能体会话记录.base
├── 99_附件/                      ← 图片与文件附件
└── .obb.json                     ← 目录角色映射（已有自定义目录结构也可直接适配）
```

> **已有自定义目录命名？** 在库根目录放置 `.obb.json` 修改 `folders` 映射即可，建库、升级、看板过滤器、归档和巡检会自动按你的目录路径生效（详见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)）。

---

## 智能体会话自动存取：四步记忆闭环

`obb` 把「原始对话」和「正式知识」严格解耦，通过 **捕获 → 蒸馏 → 复核晋升 → 召回** 让 AI 真正记住你的经验，而不是把 Vault 变成聊天垃圾场：

```mermaid
flowchart LR
    A[多宿主会话<br/>Claude / Codex / SpecStory / JSON] -->|obb ingest<br/>脱敏 + 幂等合并| B[06_会话与记忆/01_会话档案]
    B -->|自动挂载反链| C[05_日志/YYYY-MM-DD.md]
    B -->|obb distill<br/>离线或 AI 结构化提炼| D[06_会话与记忆/02_知识候选]
    D -->|Bases 看板人工复核| E{确认有复用价值?}
    E -->|obb promote<br/>支持 --supersedes| F[03_资源 常青笔记<br/>06/03 稳定记忆<br/>01_项目]
    F -->|obb recall<br/>中英混合 BM25| G[下一次智能体会话<br/>精准召回新版 + 溯源]
    F -. source_session 溯源 .-> B
```

### 完整走通一遍闭环

```bash
# 1. 先演练再归档（支持 Claude Code / Codex JSONL、SpecStory Markdown、通用 JSON/MD）
obb ingest ./my-vault --source ./session-exports --dry-run
obb ingest ./my-vault --source ./session-exports

# 2. 提炼待复核知识候选（可离线扫描，也可用 --from-json 接收智能体生成的结构化候选）
obb distill ./my-vault

# 3. 在 Obsidian 打开 95_看板/知识候选待复核.base 审核后，一键晋升为正式知识
obb promote ./my-vault "06_会话与记忆/02_知识候选/<候选文件>.md" --to evergreen --domain cs --subdomain ai

# 4. 以后推翻/修订旧结论时，带上 --supersedes 自动标记旧版为 superseded 并建立修订链
obb promote ./my-vault "06_会话与记忆/02_知识候选/<新候选>.md" --to memory --supersedes "<旧笔记uid>"

# 5. 新会话开场召回已确认知识（默认排除原始噪声会话与旧版；需要查原文时加 --include-sessions / --include-all）
obb recall ./my-vault "某项架构决策或踩坑" --json
```

### 安全与共编保障
- **落盘前自动脱敏**：内置识别并遮蔽 PEM 私钥、`sk-*`、`ghp_*` / `github_pat_*`、`Bearer *`、`AIza*`、`AKIA/ASIA*` 及常见 `password/token/secret/api_key` 键值，在 frontmatter 记录 `redacted_count`。
- **并发写锁与原子替换**：内置 `.obb-cache/write.lock` 协调后台 Hook 并发归档，避免文件写坏。
- **幂等不重复**：以 `uid: session:<host>:<id>` 定位已有档案；即使你手动重命名了归档文件，重导依然更新原文件且保留你的手写段落。

---

## 多宿主与开源轮子一键集成

运行一条命令即可导出全部主流 AI 客户端与知识库生态的集成配置：

```bash
obb integrate ./my-vault --target all
```

默认导出到 `90_模板/integrations/`（可用 `--out` 指定目录）：

| 目标 (`--target`) | 导出内容 | 用途说明 |
| :--- | :--- | :--- |
| `claude` | `CLAUDE.md`、`claude-hooks.json`、`obb_ingest_hook.py`、`SKILL.md` | 开场召回路由 + `Stop`/`SessionStart` 后台自动归档 Hook |
| `codex` | `AGENTS.md`、`codex-hooks.json`、`obb_ingest_hook.py`、`SKILL.md` | `Stop`/`SessionEnd` 后台归档 + 多段 rollout 按线程合并 |
| `cursor` | `.cursor/rules/obsidian-pkm-memory.mdc`、`SKILL.md` | Cursor 项目规则 + 配合 SpecStory 自动归档 |
| `opencode` | `AGENTS.md`、`opencode.json`、`SKILL.md` | OpenCode 指令接入与便携记忆 Skill |
| `web-clipper` | `obsidian-web-clipper.json` | 与 `_taxonomy.json` 同步的 Obsidian Web Clipper 剪藏模板 |
| `qmd` | `mcp-qmd.json` | 可选本地混合/语义检索 MCP 配置（[tobi/qmd](https://github.com/tobi/qmd)） |
| `basic-memory` | `mcp-basic-memory.json` | 可选跨客户端 Markdown 记忆 MCP 配置（[Basic Memory](https://github.com/basicmachines-co/basic-memory)） |

详细接线步骤与 Hook 环境变量说明见 [docs/AGENT_INTEGRATION.md](docs/AGENT_INTEGRATION.md)。

---

## 全部 CLI 命令速查

| 命令 | 说明 | 常用选项 |
| :--- | :--- | :--- |
| `obb init <vault>` | 初始化完整知识库与配置 | `--with-demo`、`--template-engine core\|templater`、`--install-plugins`、`--force` |
| `obb upgrade <vault>` | 非破坏性补齐缺失目录、模板、看板与配置 | — |
| `obb taxonomy-sync <vault>` | 从 `_taxonomy.json` 重新生成 `_taxonomy.md` | — |
| `obb doctor <vault>` | 只读健康审计（断链、重复 UID、分类、凭据、插件 ID、收件箱积压、孤立页） | `--json`、`--strict`、`--stale-days 14` |
| `obb ingest <vault>` | 脱敏归档智能体会话并更新当日日志回链 | `--source <path>`、`--host auto\|claude\|codex\|cursor\|opencode\|specstory\|generic`、`--dry-run` |
| `obb distill <vault>` | 从会话档案提炼或导入待复核知识候选 | `--session <path>` 或 `--from-json <file>` |
| `obb promote <vault> <file>` | 将审核通过的候选晋升为正式知识/稳定记忆/项目 | `--to evergreen\|memory\|project`、`--domain`、`--subdomain`、`--supersedes <uid>` |
| `obb recall <vault> <query>` | 中英混合 BM25 检索活跃规范知识 | `--top 5`、`--domain`、`--include-sessions`、`--include-all`、`--json` |
| `obb integrate <vault>` | 导出多宿主指令、Hook、Skill、剪藏与 MCP 配置 | `--target <name\|all>`、`--out <dir>` |

---

## 可选社区插件、Git 备份与常见踩坑

### 1. 社区插件（完全按需，不装也能跑）
如需增强体验，初始化时加 `--install-plugins` 会自动从 GitHub Releases 下载并配置以下 5 个插件：

| 插件 | 目录与启用 ID | 用途 |
| :--- | :--- | :--- |
| **Templater** | `templater-obsidian` | 动态脚本模板（配套模板在 `90_模板/templater/`） |
| **Dataview** | `dataview` | 复杂内联字段与 JS 查询（基础视图已由原生 Bases 覆盖） |
| **Calendar Beta** | `calendar-beta` | 侧边栏日历点击直达 Daily Note（安装官方 `2.0.0-beta.2`） |
| **Tasks** | `obsidian-tasks-plugin` | 跨 Vault 聚合 `#task` 待办事项 |
| **Obsidian Git** | `obsidian-git` | 定时自动提交与同步到 Git 仓库（`Vinzent03/obsidian-git`） |

### 2. Git 备份与隐私建议
初始化已自动生成 `.gitignore`（忽略 `.obsidian/workspace*`、`.obsidian/cache/`、`.trash/`、`.obb-cache/` 等易冲突文件）。在 Vault 内执行 `git init` 并绑定私有仓库前，请先用 `git status --short` 核对纳入备份的范围——**凭据脱敏只遮蔽可识别的密钥模式，原始会话档案仍可能包含个人或业务上下文**，请自主决定是否纳入远端同步。

### 3. 常见避坑（也是从 v1 教程沉淀的经验）
- **Daily Note 出现原始 `<% tp.date.now(...) %>`？** 默认核心模板已改用零插件的 `{{date:YYYY-MM-DD}}` 彻底规避此问题；若你选择了 `--template-engine templater`，请在 Obsidian 启用 Templater 插件及「新文件触发」。
- **Calendar 插件装完启不动？** v1 教程里曾出现下载目录 `calendar` 与清单 `calendar-beta` 不一致的问题；v2.0 已统一为 `calendar-beta`，并可通过 `obb doctor` 自动检测旧库中的 ID 错配。
- **从 v1 教程或已有 Vault 升级？** 请先在副本上跑 `obb doctor` 与 `obb upgrade`，完整步骤见 [docs/MIGRATION_GUIDE.md](docs/MIGRATION_GUIDE.md)。

---

## 文档与开发测试

- [架构与文件约定](docs/ARCHITECTURE.md) — `.obb.json` 映射、标记区更新协议、修订链与 BM25 评分规则
- [智能体与剪藏集成](docs/AGENT_INTEGRATION.md) — Claude Code / Codex / Cursor / OpenCode / Web Clipper / qmd / Basic Memory 接入细节
- [从 v1 平滑迁移指南](docs/MIGRATION_GUIDE.md) — 已有知识库升级、模板切换与 Calendar ID 校准

运行全部自动化测试（含端到端记忆闭环、并发写锁、脱敏与修订链验收）：

```bash
python -m unittest discover -s tests -v
python -m pytest -v
```
