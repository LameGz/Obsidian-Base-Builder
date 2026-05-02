# 从零搭建 Obsidian 个人知识库：PARA + 中文目录 + Git 备份实战

> 本文记录从零开始搭建一套完整的 Obsidian 个人知识库的全过程，包含 PARA 目录结构、5 份 Templater 模板、5 个社区插件、Git 自动备份，以及 Claude 剪藏工作流。

---

## 目录

- [最终效果](#最终效果)
- [为什么选择 PARA](#为什么选择-para)
- [搭建步骤](#搭建步骤)
  - [Step 1: 环境准备](#step-1-环境准备)
  - [Step 2: PARA 目录结构](#step-2-para-目录结构)
  - [Step 3: Templater 模板](#step-3-templater-模板)
  - [Step 4: 社区插件](#step-4-社区插件)
  - [Step 5: Git 备份](#step-5-git-备份)
  - [Step 6: Obsidian UI 配置](#step-6-obsidian-ui-配置)
- [踩坑记录](#踩坑记录)
- [使用工作流](#使用工作流)
- [配置清单](#配置清单)
- [总结](#总结)

---

## 最终效果

打开 Obsidian，自动弹出今天的 Daily Note，里面已经填好了日期。左侧有日历插件，点击任意日期就能跳转。随手记的灵感丢进收件箱，每周日花 15 分钟分类归档。看到好文章把链接发给 Claude，自动抓取归类生成结构化笔记。所有内容每 30 分钟自动备份到 GitHub 私有仓库。

**Vault 位置**: `E:\Vault\`

```
E:\Vault\
├── 00_收件箱/          ← 临时剪藏落点
├── 01_项目/            ← 有截止日期的项目
├── 02_领域/            ← 长期职责与学科
├── 03_资源/            ← 主题资源与读书笔记
├── 04_归档/            ← 已完成或不再活跃
├── 05_日志/            ← Daily Notes
├── 90_模板/            ← Templater 模板
├── 99_附件/            ← 图片附件
└── README.md           ← 使用说明
```

---

## 为什么选择 PARA

PARA 是 Tiago Forte 提出的组织方法，四个字母代表：

| 目录 | 含义 | 什么时候往里放 |
|---|---|---|
| **Projects** | 有明确截止日期和目标的事项 | 赶论文、做项目、准备考试 |
| **Areas** | 长期持续维护的职责/学科 | 前端开发、健康管理、英语学习 |
| **Resources** | 感兴趣的主题素材 | 读书笔记、技术文章、教程收藏 |
| **Archives** | 已完成或不再活跃的内容 | 结束的项目、放弃的兴趣 |

**为什么选它**：
- 把"行动"（Projects）和"知识"（Areas/Resources）分开，避免混在一起找不到
- 有明确的归档机制，不会让旧内容永远留在视线里
- 配合 Daily Note 作为入口，每天自然触达

---

## 搭建步骤

### Step 1: 环境准备

**前置条件**：
- Obsidian 已安装
- Git for Windows 已安装（`git --version` 能跑）
- 有 GitHub 账号

**新建 Vault**：

我选择在 `E:\Vault\` 创建（数据盘，避开 C 盘和 OneDrive 同步冲突）。不放在 `E:\obsidian\`（那是软件安装目录）。

```powershell
# 创建目录
New-Item -ItemType Directory -Force -Path "E:\Vault"
```

### Step 2: PARA 目录结构

创建 8 个目录，数字前缀控制排序：

```powershell
$dirs = @("00_收件箱", "01_项目", "02_领域", "03_资源", "04_归档", "05_日志", "90_模板", "99_附件")
foreach ($d in $dirs) {
    New-Item -ItemType Directory -Force -Path "E:\Vault\$d"
}
```

**设计意图**：
- `00_收件箱` 单设一层，未分类内容如果直接进 PARA 会污染分类
- `05_日志` 独立于 PARA，Daily Note 是时间轴，不属于任何 PARA 类别
- `90_` 和 `99_` 前缀让辅助目录排在最后但仍可见

### Step 3: Templater 模板

安装 [Templater](https://github.com/SilentVoid13/Templater) 插件后，在 `90_模板\` 下创建 5 份模板：

**Daily.md** — 每日笔记入口：

```markdown
---
date: <% tp.date.now("YYYY-MM-DD") %>
weekday: <% tp.date.now("dddd") %>
tags: [daily]
---
# <% tp.date.now("YYYY-MM-DD ddd") %>

## 今日重点 (1-3 件事)
-

## 待办
- [ ] #task

## 当日记录
> 随时记，写完不整理也行。

## 复盘 (晚上)
- 完成了什么:
- 卡住了什么:
- 明天:
```

**Project.md** — 项目跟踪：

```markdown
---
type: project
status: in-progress
deadline:
owner: me
created: <% tp.date.now("YYYY-MM-DD") %>
tags: [project]
---
# <% tp.file.title %>

## 目标 / 完成定义
> 这个项目结束的标志是什么？

## 关键决策

## 任务
- [ ] #task

## 资料链接
- [[]]

## 日志
```

**BookNote.md** — 读书笔记：

```markdown
---
type: book
title:
author:
year:
status: reading
rating:
started: <% tp.date.now("YYYY-MM-DD") %>
tags: [book]
---
# 《<% tp.file.title %>》

## 一句话总结

## 核心观点
-

## 章节摘抄

## 我的批注与延伸

## 行动清单
- [ ] #task
```

**Meeting.md** — 会议记录：

```markdown
---
type: meeting
date: <% tp.date.now("YYYY-MM-DD") %>
attendees:
tags: [meeting]
---
# <% tp.file.title %>

## 议程

## 讨论要点

## 决议

## 行动项 (Action Items)
- [ ] #task 负责人:: 截止::
```

**Clipping.md** — 网页剪藏（Claude 自动生成用）：

```markdown
---
type: clipping
source:
title:
author:
site:
published:
clipped: <% tp.date.now("YYYY-MM-DD") %>
domain:
subdomain:
content_type:
status: unread
tags: [clipping]
---

> 来源: []( )

## TL;DR
>

## 关键观点
-

## 值得收藏的原文片段
>

## 与已有笔记的关联
- [[]]

## 行动
- [ ] #task
```

**_taxonomy.md** — 学科分类字典（剪藏归类用）：

```markdown
# Vault Taxonomy

## domain → subdomain

- **cs**: frontend, backend, ai, systems, devops, security, db, lang
- **design**: ui, ux, typography, brand, illustration
- **econ**: macro, finance, behavioral, market
- **philosophy**: ethics, logic, epistemology, history-of
- **management**: pm, leadership, ops, hiring
- **health**: fitness, nutrition, sleep, mental
- **life**: parenting, cooking, travel, home

## content_type
- tutorial / opinion / news / paper / reference
```

### Step 4: 社区插件

5 个必装插件（从 GitHub Releases 下载到 `.obsidian\plugins\`）：

| 插件 | ID | 用途 |
|---|---|---|
| Templater | `templater-obsidian` | 动态模板，自动填日期 |
| Dataview | `dataview` | 跨笔记查询，后续做 Dashboard |
| Calendar | `calendar-beta` | 日历视图，点日期跳 Daily Note |
| Tasks | `obsidian-tasks-plugin` | 跨 vault 待办查询 |
| Obsidian Git | `obsidian-git` | 自动备份到 GitHub |

⚠️ **注意**：Calendar 插件的 manifest ID 是 `calendar-beta`，不是 `calendar`。`community-plugins.json` 中必须写 `calendar-beta`，否则 Obsidian 加载失败。

下载脚本（PowerShell）：

```powershell
$plugins = @(
    @{repo="SilentVoid13/Templater"; id="templater-obsidian"},
    @{repo="blacksmithgu/obsidian-dataview"; id="dataview"},
    @{repo="liamcain/obsidian-calendar-plugin"; id="calendar"},
    @{repo="obsidian-tasks-group/obsidian-tasks"; id="obsidian-tasks-plugin"},
    @{repo="denolehov/obsidian-git"; id="obsidian-git"}
)

foreach ($p in $plugins) {
    $dir = "E:\Vault\.obsidian\plugins\$($p.id)"
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
    $release = Invoke-RestMethod -Uri "https://api.github.com/repos/$($p.repo)/releases/latest" -Headers @{"User-Agent"="obsidian-setup"}
    foreach ($asset in $release.assets) {
        Invoke-WebRequest -Uri $asset.browser_download_url -OutFile "$dir\$($asset.name)" -Headers @{"User-Agent"="obsidian-setup"}
    }
}
```

### Step 5: Git 备份

**.gitignore**：

```gitignore
# Obsidian workspace state
.obsidian/workspace.json
.obsidian/workspace-mobile.json

# Plugin runtime caches
.obsidian/plugins/*/data.json
.obsidian/cache/

# System garbage
.DS_Store
Thumbs.db

# Trash
.trash/
```

**初始化并推送**：

```powershell
cd "E:\Vault"
git init -b main
git config user.email "obsidian@local"
git config user.name "Obsidian Vault"
git add .
git commit -m "init vault: PARA structure, templates, plugins"
git remote add origin https://github.com/你的用户名/obsidian-vault-personal.git
git push -u origin main
```

然后在 Obsidian 里安装 **obsidian-git** 插件，配置：
- Vault backup interval: **30 minutes**
- Auto pull on startup: ON
- Push on backup: ON

### Step 6: Obsidian UI 配置

**核心插件设置**：
- Daily Notes: `05_日志` + 模板 `90_模板/Daily.md` + 格式 `YYYY-MM-DD`
- Templates: `90_模板`
- 文件与链接: 附件目录 `99_附件`

**社区插件设置**：
- Templater: Template folder `90_模板`，Trigger on new file creation **ON**，Folder templates **OFF**
- Calendar: Start week on **Monday**，Daily note format `YYYY-MM-DD`
- Git: 30 分钟自动备份

---

## 踩坑记录

### 1. Templater 不解析模板
**现象**：Daily Note 创建后还是 `<% tp.date.now(...) %>` 而不是真实日期。
**原因**：Templater 的 `data.json` 中 `templates_folder` 配置的是旧路径，或者插件未启用 "Trigger Templater on new file creation"。
**解决**：确认 `data.json` 中 `templates_folder` 与实际目录名一致（中文目录对应 `90_模板`），并开启触发开关。

### 2. Calendar 插件 ID 错误
**现象**：社区插件列表里 Calendar 显示已安装但无法启用。
**原因**：`community-plugins.json` 中写的是 `calendar`，但 manifest 实际 ID 是 `calendar-beta`。
**解决**：改为 `"calendar-beta"`。

### 3. GitHub push 网络问题
**现象**：`git push` 报 `Recv failure: Connection was reset`。
**原因**：GitHub 访问不稳定。
**解决**：开启代理后重试，或改用 SSH。

### 4. 模板插入报错 "No active editor"
**现象**：Templater 报错无法插入模板。
**原因**：新建笔记后没有点击正文区域获得焦点。
**解决**：点击笔记正文确保光标在编辑器内，再执行插入命令。

---

## 使用工作流

### 日常入口

打开 Obsidian → 自动打开今天 Daily Note → 写今日重点和待办。

### 剪藏文章

把链接发给 Claude Code，它会：
1. 抓取网页内容
2. 读取 `_taxonomy.md` 分类字典
3. 按 `Clipping.md` 模板生成笔记
4. 写入 `00_收件箱/YYYY-MM-DD-<slug>.md`
5. frontmatter 标注建议的 domain/subdomain/content_type

### 周维护

每周日 15 分钟清理 `00_收件箱/`：
- 有用且属某主题 → `03_资源/<domain>/`
- 绑定某项目 → `01_项目/<project>/`
- 无用 → `04_归档/` 或删除

---

## 配置清单

### 核心 JSON 配置

**`.obsidian/daily-notes.json`**：
```json
{
  "folder": "05_日志",
  "template": "90_模板/Daily.md",
  "format": "YYYY-MM-DD"
}
```

**`.obsidian/app.json`**（关键字段）：
```json
{
  "attachmentFolderPath": "99_附件",
  "newLinkFormat": "shortest",
  "newFileLocation": "folder",
  "newFileFolderPath": "00_收件箱",
  "openLastNote": false
}
```

**`.obsidian/community-plugins.json`**：
```json
["templater-obsidian", "dataview", "calendar-beta", "obsidian-tasks-plugin", "obsidian-git"]
```

### 标签约定

- `#status/in-progress` `#status/blocked` `#status/done`
- `#area/前端` `#area/产品` 等
- `#task` — 所有待办（供 Tasks 插件查询）
- `#book/reading` `#book/finished`

---

## 总结

这套配置的核心思路是**"减少启动阻力"**：
- 打开 Obsidian = 直接进入今天的工作（Daily Note）
- 看到好文章 = 丢给 Claude 自动归档（不用手动复制粘贴）
- 每周只清理一次收件箱（15 分钟）
- 所有内容自动备份（Git 每 30 分钟推送）

不需要追求完美分类，先有收件箱兜底，用起来再慢慢调整。

---

*搭建日期: 2026-05-02*  
*工具: Obsidian + Templater + Dataview + Calendar + Tasks + obsidian-git + Claude Code*  
*备份: GitHub 私有仓库*
