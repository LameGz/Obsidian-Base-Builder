# 升级与迁移

## 从 2.0.x 升级至 2.1.0

1. 备份 Vault 与宿主配置，在副本上运行 `obb doctor ./vault-copy` 和 `obb review ./vault-copy`。新版本直接读取旧笔记，无需转换目录或创建数据库。从 2.0.0 升级时也要核对下节所列的历史会话 ID。
2. 检查 `decision-conflict` 警告。新版本在发布疑似冲突的候选前会暂停。旧脚本需处理非零退出码，交给使用者选择替换或并存，避免自动追加 `--keep-both`。详见[复核规则](ARCHITECTURE.md#复核与冲突提示)。
3. 需要自动提炼时，重新导出并替换宿主使用的 Hook，再设置 `OBB_AUTO_DISTILL=1`。默认仍只归档。`upgrade` 不覆盖已有模板和看板，想在旧看板上查看范围和约定名，可自行添加 `note.scope` 和 `note.decision_key` 两列。

## 从 2.0.0 升级至 2.0.1

1. 备份 Vault 与宿主配置。新版 CLI 安装后用 `obb --version` 确认版本。在副本运行 `obb doctor ./vault-copy --strict`。若分类字典丢失，先从备份恢复自定义字典。直接运行 `upgrade` 会补入内置的默认字典。
2. 用 `obb integrate ./vault-copy --target all --out ./obb-integrations-2.0.1` 导出到新目录，合并配置并更新宿主正在使用的 `obb_ingest_hook.py`。旧脚本不会自动更新。重导默认跳过不同内容，显式 `--overwrite` 会替换所选目标及共享 Skill 的文件。
3. 旧通用会话如果只使用文件名作为 ID，重新导入前先把对应档案的 `session_id` 写入 JSON 或 Markdown 属性区。缺 ID 的新通用导出使用路径摘要，移动文件前应固定 ID。冲突时核实原始来源，避免将两个同名导出合成一次会话。
4. 旧候选保留唯一的一对 `## 摘要` 与 `## 复核备注` 标题。来源链接失效时，核对后修正 `source_session` 再蒸馏。新候选只晋升 `obb:summary` 标记内的正文。检查历史归档、旧的正式笔记和备份中是否已有重复消息、未遮蔽的内容或误入正文的备注，升级不会批量改写这些资料。
5. 发现 `incomplete-promotion` 时先核对前驱、候选与目标，再用原命令重试。遇到 `revision-fork` 或重复 UID 应先人工确认保留哪份记录，工具不会自动删除笔记。修改已有库的模板引擎前需使 `.obb.json`、日记设置和 Templater 规则保持一致。

## 从 v1 迁移

### 补齐已有布局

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
