<p align="center">
  <img src="docs/assets/banner.png" alt="Obsidian Base Builder 2.0.1 · 把对话里的决定留在 Obsidian 里" width="100%">
</p>

<p align="center">
  <a href="docs/MIGRATION_GUIDE.md"><img src="https://img.shields.io/badge/version-2.0.1-0F172A?style=flat-square" alt="2.0.1 升级指南"></a>
  <img src="https://img.shields.io/badge/Python-3.10%2B-2563EB?style=flat-square" alt="Python 3.10+">
  <a href="pyproject.toml"><img src="https://img.shields.io/badge/runtime-stdlib%20only-0F766E?style=flat-square" alt="运行时只用 Python 标准库"></a>
  <a href="tests/"><img src="https://img.shields.io/badge/tests-64%20cases-0F766E?style=flat-square" alt="64 项自动化测试"></a>
</p>

<p align="center">
  <b>Obsidian Base Builder（obb）帮你搭好中文知识库，把 AI 会话里确认过的决定留给下次用。</b><br>
  一条命令建好 PARA 目录、9 套模板和 5 张原生 Bases 看板。<br>
  聊完，日记里有原文链接。决定变了，查得到新规，也找得回当初的理由。
</p>

<p align="center">
  <a href="#为什么做它">为什么做它</a> ·
  <a href="#它是怎么工作的">工作方式</a> ·
  <a href="#实测效果">实测效果</a> ·
  <a href="#攒下来的东西长什么样">库里有什么</a> ·
  <a href="#跑起来">跑起来</a> ·
  <a href="#接入你用的工具">工具接入</a> ·
  <a href="#文档">文档</a>
</p>

<br>

## 为什么做它

上周你和 Claude Code 说好，周报每周五交。这周在 Codex 里讨论要不要提前一天。新开一个窗口问「周报周几交？」，两段聊天都搜得到。**哪一句只是提议，哪一句已经生效？**

手抄一遍结论，容易漏掉出处。把聊天全文都塞给下一次会话，旧约定和新提议又混在了一起。

`obb` 给这三样东西各留了一个地方。**会话档案**留原话，**知识候选**等你复核，**稳定记忆**存确认过的决定。下次可以只查已确认的笔记，想知道为什么改，再从结果点回那天的会话。

只想用 Obsidian 整理自己的笔记，也可以从[建一个新库](#跑起来)开始，直接用首页、日记和看板。

## 它是怎么工作的

<p align="center">
  <img src="docs/assets/architecture.png" alt="会话经 ingest 归档、distill 提炼、人工复核后用 promote 写入知识库，再用 recall 检索。已有笔记可以直接参与检索。" width="100%">
</p>

| 你要做的事 | 命令 | 库里发生了什么 |
| --- | --- | --- |
| 留下这次讨论 | `ingest` | 遮蔽可识别的凭据，保存会话，在当天日记加回链。同一会话按 UID 合并，保留受管标记外的手写批注。 |
| 挑出值得记的内容 | `distill` | 离线按中英文关键词提取决定、偏好和教训，也可用 `--from-json` 导入智能体整理的候选。 |
| 确认哪些可以沿用 | `promote` | 你在看板复核摘要后，将它写成常青笔记、稳定记忆或项目笔记。带上 `--supersedes <旧笔记 UID>` 就能替换旧结论。 |
| 带到下次对话 | `recall` | 本地用 BM25 检索中英文笔记，返回相关片段和可用的来源链接。加 `--json` 方便脚本或智能体读取。 |

**检索范围由你选。** 默认查询项目、领域、资源和稳定记忆里的活跃笔记，包括未标状态的普通笔记。草稿、候选、会话和已被替代的结论默认不参与。

- 问「现在按哪条执行」，加 `--canonical-only`，只看标有 `canonical: true` 的活跃笔记。
- 问「当时聊过什么」，加 `--include-sessions`，把会话档案也搜一遍。
- 问「之前怎么定的」，加 `--include-all`，连同候选、归档和旧版本一起查。

后两种扩展范围的选项都不能和 `--canonical-only` 同用。

## 实测效果

拿两份合成会话跑一遍 CLI。第一次确认周五交，第二次提出改到周四。**第二份会话已经导入、候选已经生成时，查到的仍是周五。** 复核并指定要替代的旧笔记后，同一条查询只返回周四。

<p align="center">
  <img src="docs/assets/revision.png" alt="周报周几交？12 月 1 日确认周五，12 月 8 日复核前仍为周五，确认修订后只返回周四，来源为周报调整。" width="100%">
</p>

<p align="center">
  <a href="samples/memory_demo/first.json">第一次会话</a> ·
  <a href="samples/memory_demo/revised.json">第二次会话</a> ·
  <a href="samples/memory_demo/run.py">复现实验</a> ·
  <a href="samples/memory_demo/output.txt">查看运行记录</a>
</p>

在仓库根目录运行下面这条命令。脚本会在临时目录建库，模拟两次确认，并检查新结论、来源和旧版状态。结束后自动清理临时库。

```bash
python samples/memory_demo/run.py
```

<details>
<summary>展开看第二次会话的运行摘录</summary>

```text
2026-12-08  周报调整
created 06_会话与记忆/01_会话档案/周报调整.md
created 06_会话与记忆/02_知识候选/决定：周报改为每周四提交。.md
复核前 决定：周报每周五提交。
promoted 06_会话与记忆/03_稳定记忆/决定：周报改为每周四提交。.md
复核后 决定：周报改为每周四提交。
来源 [[06_会话与记忆/01_会话档案/周报调整]]
旧版 superseded 决定：周报每周五提交。

0 错误 · 0 警告 · 0 提示
```

旧笔记仍留在库里。`supersedes` 和 `superseded_by` 记录前后两版的关系，`source_session` 指向结论来自哪次会话。

</details>

## 攒下来的东西长什么样

打开 `00_首页.md`，从今日笔记开始写。随手记先放收件箱，想复用的结论去「知识候选待复核」看板确认。笔记是本地 Markdown，看板是 Obsidian 原生 `.base` 文件。

```text
my-vault/
├── 00_首页.md
├── 00_收件箱/          随手记、剪藏和待分拣的资料
├── 01_项目/            有完成条件的事
├── 02_领域/            长期负责的事
├── 03_资源/            参考资料、读书笔记和常青笔记
├── 04_归档/            已结束的项目和历史资料
├── 05_日志/            每天的记录和会话回链
├── 06_会话与记忆/
│   ├── 01_会话档案/    周报约定.md、周报调整.md
│   ├── 02_知识候选/    摘要和复核备注
│   └── 03_稳定记忆/    确认过的决定及其修订记录
├── 90_模板/            9 套核心模板、Templater 变体和分类字典
├── 95_看板/            收件箱待分拣、活跃项目、知识候选待复核、
│                       知识库总览、智能体会话记录
├── 99_附件/
└── .obb.json           目录映射和模板设置
```

已有一套自己喜欢的目录名，可以用 [`.obb.json` 映射目录](docs/ARCHITECTURE.md#目录映射)。改映射前先备份，已有文件、链接和自定义看板需要自行迁移。

## 跑起来

准备 **Python 3.10+** 和 Git。在仓库根目录用 `python -m obb` 就能运行，核心功能只用标准库。查看看板需要支持 Bases 的 Obsidian，默认模板无需社区插件。

```bash
git clone https://github.com/LameGz/Obsidian-Base-Builder.git
cd Obsidian-Base-Builder
python -m obb init ./my-vault --with-demo
python -m obb doctor ./my-vault --strict
python -m obb recall ./my-vault "资料" --canonical-only --json
```

巡检会提示有一条示例候选等待复核，严格检查仍会通过。最后一条命令应命中 `03_资源/示例常青笔记.md`，UID 为 `demo:evergreen`。

在 Obsidian 里选择「打开本地仓库」，打开 `my-vault` 文件夹，再进入 `00_首页.md`。要建空白库，初始化时去掉 `--with-demo`。

<details>
<summary>手动把第一份会话写进刚建好的库</summary>

先预览，再导入。`--source` 是导出文件或目录，`--session` 是库内会话笔记的相对路径。

```bash
python -m obb ingest ./my-vault --source ./samples/memory_demo/first.json --dry-run
python -m obb ingest ./my-vault --source ./samples/memory_demo/first.json
python -m obb distill ./my-vault --session "06_会话与记忆/01_会话档案/周报约定.md"
```

从 `95_看板/知识候选待复核.base` 点开周报候选笔记，核对摘要。把自己的评语写在摘要标记区外，确认后再执行下面两条命令。

```bash
python -m obb promote ./my-vault "06_会话与记忆/02_知识候选/决定：周报每周五提交。.md" --to memory
python -m obb recall ./my-vault "周报周几交" --canonical-only
```

如果要改约定，导入 [revised.json](samples/memory_demo/revised.json) 并提炼新候选。复核后，对新候选执行 `promote` 时加上 `--supersedes` 和旧笔记的 UID。这个 UID 就是首次 `promote` 输出末尾括号里的 `memory:…`，也可以在 `recall` 命令后加 `--json` 查看 `uid` 字段。完整调用见 [run.py](samples/memory_demo/run.py)。

</details>

<details>
<summary>升级已有库，或从 2.0.0 迁移到 2.0.1</summary>

先备份知识库和宿主配置，在副本上检查目录映射与分类字典。若自定义 `_taxonomy.json` 丢失，请先从备份找回。

```bash
python -m obb doctor ./vault-copy --json
python -m obb upgrade ./vault-copy
python -m obb doctor ./vault-copy --strict
```

`upgrade` 只补齐缺少的文件，原有首页、模板、看板和设置会保留。**已接入 Hook 的用户需要重新导出，核对后替换宿主里的脚本。** 旧版会话 ID、候选和历史笔记的处理见[迁移指南](docs/MIGRATION_GUIDE.md)。

</details>

<details>
<summary>安装命令行工具、选择模板或启用社区插件</summary>

- 在仓库根目录执行 `python -m pip install .` 后，可以直接使用 `obb`。也可用 Windows 的 `.\scripts\obb.ps1` 或 macOS / Linux 的 `sh scripts/obb.sh`。
- 默认日记使用核心模板 `{{date:YYYY-MM-DD}}`。选择 `init --template-engine templater` 时，需启用 Templater 并配置新文件触发。
- 显式使用 `init --install-plugins` 会联网从 GitHub 下载 Templater、Dataview、Calendar Beta、Tasks 和 Obsidian Git。请核对插件来源和权限。旧版 Calendar 的目录与 ID 问题见[迁移说明](docs/MIGRATION_GUIDE.md#校准-calendar-插件-id)。

</details>

## 接入你用的工具

```bash
python -m obb integrate ./my-vault --target all
```

配置默认写入 `90_模板/integrations/`。也可以用 `--target codex` 等选项只导出需要的文件。按[接入指南](docs/AGENT_INTEGRATION.md)把它们合并进宿主配置后才会生效。

| `--target` | 导出内容 | 怎么用 |
| --- | --- | --- |
| `claude`、`codex` | 项目指令、Hook 配置、归档脚本和 Skill | 设置 `OBB_VAULT` 为知识库绝对路径，配置后台归档 |
| `cursor`、`opencode` | Cursor 规则或 OpenCode 指令、配置和 Skill | 按项目规则查笔记，用 SpecStory Markdown 或通用 JSON 导入会话 |
| `web-clipper` | Obsidian Web Clipper 模板 | 把网页和分类信息送到收件箱 |
| `qmd`、`basic-memory` | 各自的 MCP 配置 | 按需接入已安装的本地检索或记忆服务 |

**导出前后请留意三件事。**

- 已有文件内容不同会跳过。用 `--out ./new-config` 导出到新目录对比，确认可以替换所选配置和共享 Skill 时再加 `--overwrite`。
- 后台归档进度写在 `.obb-cache/hooks/`。先核对归档结果，再处理原始导出。尽量避免在导入时用别的编辑器同时保存同一篇笔记。
- 自动脱敏只能识别部分凭据。会话、附件和笔记仍可能包含私人或业务信息。将 Vault 同步到 Git 前，请检查 `.gitignore` 和 `git status --short`，确认备份范围。

## 文档

| 想了解什么 | 从这里看 |
| --- | --- |
| 自定义目录、会话合并、修订中断恢复、检索排序 | [架构与文件约定](docs/ARCHITECTURE.md) |
| 配置 Hook、导入 JSON、接入剪藏与 MCP | [智能体与剪藏集成](docs/AGENT_INTEGRATION.md) |
| 从 v1 或 2.0.0 升级已有知识库 | [升级与迁移](docs/MIGRATION_GUIDE.md) |
| 复核前后分别能查到什么 | [会话样例和运行记录](samples/memory_demo/) |
| 修改首页插图 | [横幅 SVG](docs/assets/banner.svg) · [架构图 SVG](docs/assets/architecture.svg) · [修订示例 SVG](docs/assets/revision.svg) |

<details>
<summary>全部 9 个命令速查</summary>

以下省略 `python -m obb` 前缀。运行 `python -m obb <命令> --help` 查看完整参数。

| 命令 | 用途 | 常用选项 |
| --- | --- | --- |
| `init <vault>` | 建库 | `--with-demo`、`--template-engine`、`--install-plugins`、`--force` |
| `upgrade <vault>` | 补齐缺失文件 | — |
| `taxonomy-sync <vault>` | 从 `_taxonomy.json` 重新生成 `_taxonomy.md` | — |
| `doctor <vault>` | 只读巡检断链、重复 UID、分类、凭据、插件与归档状态 | `--json`、`--strict`、`--stale-days 14` |
| `ingest <vault>` | 归档导出文件或目录 | `--source <path>`、`--host`、`--dry-run` |
| `distill <vault>` | 提炼或导入候选 | `--session <path>` 或 `--from-json <file>` |
| `promote <vault> <候选文件>` | 复核后写入正式笔记 | `--to evergreen\|memory\|project`、`--domain`、`--subdomain`、`--supersedes <uid>` |
| `recall <vault> <查询词>` | 检索本地笔记 | `--top 5`、`--domain`、`--canonical-only`、`--include-sessions`、`--include-all`、`--json` |
| `integrate <vault>` | 导出集成文件 | `--target`、`--out`、`--overwrite` |

</details>

<details>
<summary>开发与测试</summary>

```bash
python -m unittest discover -s tests -v
python samples/memory_demo/run.py
```

[测试目录](tests/)覆盖会话合并、共编保护、脱敏、修订恢复、检索和 Hook 等场景。安装了 pytest 也可以用 `python -m pytest -v`。本地已备好构建工具时，运行 `python -m pip wheel --no-index --no-build-isolation --no-deps . -w dist` 离线打包。

</details>
