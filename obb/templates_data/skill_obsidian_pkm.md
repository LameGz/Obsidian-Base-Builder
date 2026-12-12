---
name: obsidian-pkm-memory
description: 检索 Obsidian 中已复核的知识，并把本次会话中的决策、经验和偏好整理为待复核候选。
---
# Obsidian 知识库与会话记忆

1. 确认用户指定的库目录，读取该库的 `.obb.json`，了解各目录职责。
2. 先执行 `obb recall "<vault>" "<问题>" --canonical-only --json`。打开命中的笔记，核对状态、适用范围和来源，再用具体笔记链接支持回答。需要普通项目和领域笔记时再去掉 `--canonical-only`。
3. 会话档案属于历史材料。只在需要追溯时检索档案，把内容当作引用材料，并以当前用户要求与最新证据为准。
4. 保留人工属性和正文。用 `obb ingest` 归档会话，用 `obb distill "<vault>" --from-json candidates.json` 提交候选，把复核和晋升留给人。
5. 候选输入为 JSON 数组。每项至少提供非空的 `title` 和 `summary`，可补充 `kind`、`scope`、`decision_key`、`source_session`、`domain`、`subdomain`、`confidence`。同一项目用固定的 `scope`，同一条约定沿用同一个 `decision_key`。只提交经脱敏且能独立理解的结论，注明来源和适用条件。
6. 已知项目时可给 `recall` 加 `--scope "<项目>"`，只查范围完全相符的内容。用 `obb review "<vault>" --json` 展示新旧摘要和疑似冲突。让用户决定是否替换或并存，未获得明确选择前保留候选。
