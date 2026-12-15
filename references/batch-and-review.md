# 文件夹批量切片、主题与审核

## 批量切片与连续动作审核

可以说：“扫描这个文件夹，优先清晰源片，总共输出 20 条 30–45 秒切片，每个视频最多 3 条，同时处理 2 个视频，保留切片原始画幅和画质。”

Agent 先明确总数量、每源片上限及顺序/并行。默认顺序处理（`workers=1`），有限并行可选 `2–4`；机械扫描可并行，动作审核仍逐条落实。完整扫描每个源片，可从同一源片选多条。数量不足就报告缺口，不降低质量凑数。

```sh
python3 workflow.py batch-clips scan --folder "素材文件夹" --rules config/selection-rules.example.json --out "包外新扫描目录" --count 20 --per-video 3 --workers 2
```

默认递归发现视频，按短边分辨率、像素数降序，同级按文件名排序；`--order name` 改为文件名顺序。分辨率只是清晰度初筛，须继续检查实际模糊、压缩失真与动作。每个视频独立保存 `coverage.json`，失败记录在 `batch.json`，不影响其他视频扫描。

读取 `batch.json` 后进行连续预览与动作审核（保留切片原始画幅比例与分辨率）。**禁止仅用 5 帧抽帧或 3fps 预筛放行上传**；冻结帧与黑帧检测必须在最终真实高清切片上执行。Agent 根据审核结果生成 `selections.json` 和 `visual-reviews/<item_id>.json`（由 `visual-gate` 验证 `continuous_playback` / `user_approved_proxy` / `model_full_motion_video`），再导出：

```sh
python3 workflow.py batch-clips export --batch "扫描目录/batch.json" --selections "selections.json" --out "新切片目录"
python3 workflow.py visual-gate --manifest "新切片目录/upload-manifest.json" --reviews "新切片目录/visual-reviews" --receipt "新切片目录/visual-gate-receipt.json"
```

## 主题选择与确认后保存

主题文件放在使用者项目中，例如 `topics.json`，首次可复制 `config/topics.example.json` 并按资料范围调整。先只读取主题 ID、名称、简短说明给用户选择；选中后才加载该主题的关键词、受众和资料范围。用已有 `source --themes ... --theme-id ...` 检索；需要场景卡化匹配与双钩子拆解时，按需先读 [频道运营与增长指南](channel-operations.md#一选题前场景匹配与双钩子)。

用户提出新主题时先用于本次任务，询问“是否加入你的主题库，供以后选择？”只有明确同意才写入项目主题库。记录确认来源与时间，保留更新前副本；不同意或未答复就不长期保存。

## 审核入口与“下一步”分流

- **主动推荐 Notion 一等审核入口**：整批送审优先发布到单轮单页 Notion 页面，附稳定锚点、完整原文/译文、双语对照发布资料与独立读回回执（[Notion 审核指南](notion-review-setup.md)）。暂不使用 Notion 时，使用包内本地 HTML 审核与 `审核/` 目录产出。
- **审核后分流**：用户完成审核后，使用 `python3 workflow.py classify-next` 对整批逐条分流：
  - 正文通过项立即出池进入制作/上传前置检查，不等待返修项；已提交远端者先查远端；
  - T1 仅标题或前置钩子需改者，保留正文通过状态，标题/钩子另出返修页（提供 A 主推 / B 备选）；
  - 正文需改项按意见生成新版重审；暂缓与拒绝项原样保持。

## 标题、简介与双语对照

- 启用 Gemini 时由 Gemini 按获批文案与目标语言生成标题、简介、标签和封面文字候选；使用 `--no-gemini` 轻量模式时，可由 Codex 或人工直接拟定并保留对应正文依据与版本记录。
- 审阅页中的目标语标题、简介、标签和封面文字均应附**审核语言（如中文）对照**；生成最终公开 YouTube 简介时自动剥离内部出处引用，保留 AI 合成披露声明。
