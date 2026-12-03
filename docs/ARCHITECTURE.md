# 架构与文件约定

`obb` 以库内 Markdown 和 JSON 为持久状态。核心工作流使用 Python 3.10+ 标准库。网络访问只发生在显式安装社区插件时。

## 目录映射

`.obb.json` 保存 `version`、`preset`、`template_engine` 和按职责组织的 `folders`。路径以库根目录为基准，使用正斜杠，缺省值继承 `para-cn`。

```json
{
  "preset": "para-cn",
  "template_engine": "core",
  "folders": {
    "inbox": "Inbox",
    "sessions": "Agent/Archive",
    "candidates": "Agent/Review",
    "memory": "Agent/Memory"
  }
}
```

`init` 和 `upgrade` 按映射生成缺少的 Obsidian 配置、首页及 Bases。变更已有库的目录映射时，需同时迁移文件、链接和自定义看板。模板目录中的 `_taxonomy.json` 是分类字典，`taxonomy-sync` 从中生成顺序确定的 Markdown 说明。[Bases 语法](https://obsidian.md/help/bases/syntax)

## 会话、日记与候选

归档以 `session:<host>:<id>` 标识。重导按 UID 找回已有文件，允许人工改名。有完整时间戳时按时间排列对话。Codex 合并消息项和事件消息，再按会话 ID 合并多段导出。缺少会话 ID 的通用导出用文件名标识。会话首次归档时确定日记日期，缺少来源日期时使用导出文件的修改日期。

`obb:auto` 标记区由导入器维护，日记的 `obb:sessions` 标记区记录会话回链。属性区支持平面 YAML 字段、列表和常用标量。更新时按字段替换受管理的属性，保留未管理属性原文、注释和标记外正文。脱敏规则遮蔽可识别的凭据，归档仍需按资料敏感性管理。[Obsidian Properties](https://obsidian.md/help/properties)

离线提炼用中英文关键词找候选，结构化导入可补充来源、范围、分类和置信度。相同来源、种类和摘要重复导入会复用已有候选。候选 UID 首次创建时分配，人工编辑和改名可保留该身份。

## 晋升与修订

晋升先创建带来源的规范笔记，再更新旧笔记和候选状态。修订关系由 `supersedes` 和 `superseded_by` 记录。中断时可用原命令重试，候选 UID 能定位已生成的目标。逐文件原子替换和库内写锁协调 OBB 进程，外部编辑器使用自己的保存机制。

## 召回与审计

本地 BM25 按中文单字、相邻双字和英文词切分，也保留 `calendar-beta` 这样的组合。默认检索活跃项目、领域、资源和稳定记忆。`--include-sessions` 加入会话，`--include-all` 也纳入候选、归档、收件箱和其他笔记。首页、模板与看板属于工具文件。规范笔记乘以 1.35，被替代版本乘以 0.25，归档乘以 0.4，标题、标签和分类匹配额外加权。

`doctor` 报告 `error`、`warn` 和 `info`。错误返回 1，`--strict` 也把警告视为失败。Wikilink 检查去掉标题和别名，跳过代码和注释。没有有效入链或出链的业务笔记会收到孤立提示。
