# 从 v1 迁移

## 补齐已有布局

1. 先备份库，在副本上运行 `obb doctor ./vault-copy --json`。
2. 如旧库使用自定义目录名，先创建 `.obb.json` 并登记[目录映射](ARCHITECTURE.md)。
3. 运行 `obb upgrade ./vault-copy`，检查 `created` 和 `skipped`，再打开首页核对日记、候选和 Bases。
4. 修复现场问题后运行 `obb doctor ./vault-copy --strict`。

`upgrade` 只创建缺少的文件。原有首页、模板、看板和 Obsidian 设置可能沿用旧配置，需要逐项核对。已有库需要添加示例或安装插件时，可显式使用 `init --force` 搭配对应选项。

## 切换日记模板与分类字典

若旧版 `Daily.md` 含 `<% tp… %>`，可以保留旧文件，再从新建样例库复制核心版，并把 Obsidian 日记模板指向核心版。如果继续使用 Templater，把日记模板放在变体目录，配置该插件仅匹配日记目录并启用新文件触发。归档命令使用核心日记模板中的日期与标题变量创建缺少的日记。

如果分类原先维护在 `_taxonomy.md`，将自定义领域、子领域和内容类型合并进 `_taxonomy.json`，然后执行 `obb taxonomy-sync ./vault-copy` 更新说明页。

## 校准 Calendar 插件 ID

关闭副本的 Obsidian 后，检查插件 `manifest.json` 和 `.obsidian/community-plugins.json`。Calendar 官方稳定版 ID 是 `calendar`，OBB 指定的 Beta 发行版 ID 是 `calendar-beta`。如果旧目录叫 `calendar` 且 manifest 使用 `calendar-beta`，把目录和启用项统一为 `calendar-beta`。如果两个目录同时存在，先比较 manifest 和各自设置，再调整启用项。[Calendar 稳定版 manifest](https://github.com/liamcain/obsidian-calendar-plugin/blob/master/manifest.json) · [Calendar Beta 发布](https://github.com/liamcain/obsidian-calendar-plugin/releases/tag/2.0.0-beta.2)

## 检查备份和导入

已有 `.gitignore` 会保留，可按需合并新规则，忽略 `.obb-cache/`、Obsidian 工作区状态和本地缓存。检查 Git 暂存区、历史和备份范围，尤其是会话、附件和记忆。先用 `obb ingest --dry-run` 检查归档目标，再导入一份会话并核对日期笔记回链。重复导入应显示 `unchanged`。
