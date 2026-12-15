# 审核、钩子与安装规则

本页描述可选审核方式、钩子二选一规范及状态分类边界。没有勾选或未给结论不等于通过；文件已生成不等于已提交，已接收不等于处理完成。

## 钩子二选一，不默认叠加

开工记录 `hook_mode = none | copy_frontload | packaging_preview`，未选择保持 none 并提供可选方案。

- 文案阶段：A 保存逐字原文及来源、前后文；B 只在获准范围内前置有吸引力的原内容或编辑前置钩子。逐句记录 A 中位置、B 中位置、改字及理由，展示 A/B 供选择，不默认选择 B。A 不因 B 的编辑而改写；编辑新增的前置钩子字卡单独标 `editorial`，不默认放进人物口型配音。
- 包装阶段：已审正文顺序保持，从真实成片选完整且有吸引力的一句作为前置预览，然后自然进入正片。记录原片入出点、重复范围、转场类型和成片预计/实测总时长。此处前置重复是明确选定的钩子方案，不是用循环补时长。
- 钩子目标约 3 秒，全片目标 30–45 秒，重复内容与转场均计入。句义、限定和真实停顿优先；完整句超出目标时换候选或交审核，不强切到 3 秒。
- 译文、音频、正文顺序或意味变化后递增稿件版本，重新译审/试听；不沿用旧通过。仅包装变更也需要新成片审核。
- 保存 `original_A`、`production_B`、`mapping`、`hook_mode`、`duration_basis`。原始资料、改稿及旧审批均不覆盖。

## 选文来源

用户可选“全集”“SRT 字幕”“自动”，未指定用自动。便携离线入口为 `scripts/source_scope.py --source-type auto|corpus|srt`，复用 `source_search`；若已配置 `paragraph_fts` SQLite 索引（`references/source-index.md`），支持只读索引检索并绑定上下文哈希。关于如何将选文升级为“五要素场景卡”与“双钩子分离”，参见 [频道运营与增长指南](channel-operations.md#一选题前场景匹配与双钩子)。

## 审核入口与分流机制

- **阶段分工**：T1 审正文原文、标题、前置钩子与来源；T2 审译稿（轻量模式或标准模式均如实列明提供方）；T3 审标题/封面文字/简介/标签（附审核语言双语对照）；T4 审真实成片。
- **推荐 Notion 一等审核入口**：批量项目优先采用单轮单页 Notion 审核（见 [Notion 审核指南](notion-review-setup.md)），暂不配置 Notion 时使用包内本地 HTML。同一轮次只保留 `notion` 或 `local_html` 一个有效入口。
- **T1 独立分流规则**：在 T1 出现“原文通过、仅标题或钩子待改”时，用 `workflow.py classify-next` 将其分流：正文保留通过并独立进入下一阶段准备，仅标题/钩子送返修页（提供 A 主推 / B 备选），中文标题定稿后再同步目标语标题。读完复选框绝不替代逐条批准，暂缓项保持原状不回返修池。
- **本地 HTML 协议**：`review_protocol` / `review_html` / `review_receipts` / `review_receiver` / `review_dispatch` / `review_advance`（T2→T3 后续处理支持展示证据绑定校验）。本地收据不构成付费或上传授权；未知外部结果先查原任务，绝不自动重发。

## 回译和校对

- Gemini 独立二校为可选配置。默认标准模式采用 Google Translate 盲回译 + Gemini 独立校对；不配置 Gemini 时可使用 `--no-gemini` 轻量模式（Codex 起草与结构自检，可选搭配 Google Translate 盲回译）。
- 仅在配置了 Google 配置缺失时引导选择补配、使用轻量模式或经本人同意后临时用 Gemini 回译；详情见 [译审模式与提供方说明](translation-provider-status.md)。

## 项目规则与安装

`project init` 在项目 `AGENTS.md` 追加带标记的入口并写入受管 `VIDEO-WORKFLOW-MEMORY.md`（含已保存语速配置摘要），保留用户原有规则与个人备注；`project sync` 仅刷新受管配置区。安装或卸载时均不删除用户自定义内容、配置或运行收据。

## 本地审核入口与存放位置

由 Codex 按 `review_protocol.py` 从当前实际稿件生成 round JSON。先用 `workflow.py review-html --round 项目/审核/round.json --out 项目/审核/round.html` 生成页面，再显式运行：

```sh
python3 workflow.py review-serve --root 项目/审核记录 --round 项目/审核/round.json --page 项目/审核/round.html
```

打开终端打印的本机地址（仅监听 `127.0.0.1`）；直接打开离线 HTML 只能下载备用收据，不能提交给接收器。显式启用后续处理需加 `--advance-output 项目/后续审核`；T2 自动生成发布资料需本人允许模型调用并传 `--allow-metadata-model --metadata-model 本人可用模型`。

## T2 展示证据绑定与状态查询

T2 后续处理会核对展示原文、译文、盲回译、独立译文、差异及实际提供方标注与 `translation_version` 一致，不一致则停止写批准与调用元数据。收到收据后点击“查看处理状态”只读取对应收据，同标签页刷新支持通过 `sessionStorage` 恢复当前轮次收据编号，不自动重提或恢复未提交选项。

## 文案钩子候选与 T4 本地成片播放

- `python3 workflow.py hook-copy --source 项目/出处.json` 列出候选；明确选句并传入 `--hook-index`、`--characters-per-minute` 等参数后生成 A/B 映射与 T1 页面。
- T4 条目 `content.video` 绑定当前 MP4 路径与 SHA256 后，可通过 `review-serve` 本地播放器播放和拖动进度（支持 HEAD 与单段 Range，每次请求核验哈希）；播放或拖动不代表审核通过。
