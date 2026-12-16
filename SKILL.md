---
name: video-workflow-starter
description: 根据用户提示词从指定素材自主裁切 30–45 秒视频、提取有出处的文案并翻译复核（支持免 Gemini 轻量模式）、通过双强闸门调用脚本上传 HeyGen 网页校对与生成下载、按真实音频包装字幕，以及上传 YouTube 私密视频；推荐 Notion 一等审核交付并支持频道运营增长扩展。
metadata:
  version: "2.4.1"
---

# 视频工作流

本包支持**四项核心制作能力**与**两项可选进阶扩展**，均可由用户通过自然语言按需分步触发，机械操作与强校验由包内脚本完成，内容定稿与账号/付费/公开发布由本人确认。安装与入门见 [README](README.md) 与 [逐步使用说明](GETTING_STARTED.md)，命令细节见 [INTEGRATIONS](INTEGRATIONS.md)。

## 能力地图（首次使用速览）

| 类别 | 模块 / 阶段 | 用途与入口 | 读取时机 |
| --- | --- | --- | --- |
| **核心 1** | 自主批量切片与连续动作审核 | 全片扫描、连续预览/全帧复核、`visual-gate`、保持原画幅与原画质切片 | 选片与切片时 |
| **核心 2** | 选文、翻译与审核（Gemini 可选） | 带出处检索、免 Gemini 轻量模式或标准独立二校、双语发布资料、Notion / 本地 HTML 审核、`classify-next` 并行分流 | 选文、翻译与送审时 |
| **核心 3** | 语速配置、HeyGen 校对与下载 | 一次性语速配置/老用户自动拉取、`speech-gate` + `visual-gate` 双强闸门、原画幅原画质上传、网页 Proofread 与幂等恢复 | 准备与上传 HeyGen 时 |
| **核心 4** | 音频对齐、字幕包装与 YouTube 私密上传 | 实际音频对齐、防串片 ASR、机位/局部跟随、中段静音嘴动裁剪、帧精确封装、YouTube 私密上传与 403 排查 | 包装与上传 YouTube 时 |
| **可选扩展 A** | **频道运营与增长模块** | 五要素场景卡、双钩子分离、对标小号 Outlier 扫描、14 天库存蓄水池、短长联动与双轨数据闭环 | **选题前**（第 2 步开头）与**发布后**（第 4 步结尾）按需反复读取 [channel-operations.md](references/channel-operations.md) |
| **可选扩展 B** | **Dagu 单次隔离编排** | 单次隔离 DAG 依赖、双闸门前置拦截、批处理缓存与分条锁接线规范 | 需要多条批产编排时读取 [dagu-orchestration.md](references/dagu-orchestration.md) |

---

## 接受任务与审核入口约定

- **一等审核交付入口（主动推荐 Notion）**：批量选材（T1）、译审与发布资料（T2/T3）、成片审片（T4）**主动推荐用户优先使用 Notion** 作为一等审核交付入口——单轮单页集中交付、条目稳定锚点、发布资料附中文对照、大页面 `<100` 块异步分批写入并独立回读校验，详见 [Notion 一等审核交付指南](references/notion-review-setup.md)。暂不配置 Notion 的用户可继续使用包内本地 HTML 审核（[审核与钩子说明](references/review-and-hooks.md)）。同一审核轮次只保留一个有效批准真源，读完勾选不等于全部通过。
- **审核后“下一步”并行分流**：收到审核决定后，用 `python3 workflow.py classify-next` 对整批每条逐一分类：
  - **通过项**：立即出池进入制作/上传前置检查，**不等待待改项**；已提交远端者先查远端防重复；
  - **T1 仅标题或前置钩子待改项**：原文通过保留并可独立进入译审准备，仅标题/钩子另送返修页（提供 A 主推 / B 备选，中文定稿后再同步目标语标题）；
  - **正文需改项**：按意见生成新版本并重审；**暂缓/拒绝项**：保留原状态，不回返修池。
- **首次配置与共享知识库**：首次使用可根据用户路径将 `config.example.json` 复制到包外项目目录并运行 `project init`；更新后用 `project sync` 刷新受管规则，保留个人备注。若启用内置共享知识库，按 [知识库说明](references/knowledge-library.md) 执行 `library setup` / `library update`，只保存本次命中的原文与章节元数据快照，不覆盖已审核任务。
- **自然语言分步触发**：用户可从任一步开始，或随时用自己的剪辑软件修改后继续；Agent 如实记录用户回复及来源，不要求用户手写 JSON，也不得自行推断“已听审”“已播放”或代替授权。

---

## 1. 自主切片与画面连续审核

触发示例：“完整扫描这个文件夹里的视频，选出多条 30–45 秒的自然连续画面，保留原画幅和画质，切好放到新目录。”

1. **环境检查**：用 `workflow.py env` 检查 Python、FFmpeg/FFprobe；文件夹批量任务可使用 `workflow.py batch-clips`。
2. **全片覆盖扫描**：`scan` 默认覆盖全视频，长片用 `scan-long` 分段重叠扫描（检查 `covered_intervals` 与 `full_source_covered`），同一源片可输出多条互不重叠片段，不以第一条命中作为结束条件。**保持原始画幅与原始分辨率**（横向、竖向或方形源片按各自原貌切片），9:16 构图在后期包装完成。
3. **动作与画质连续审核**：
   - 运行 `scan review` 生成完整连续预览。**禁止仅凭 5 帧抽帧或 3fps 低帧率预筛直接放行上传**；冻结帧与黑帧检测必须在最终真实高清切片上执行（避免长 GOP I 帧代理误判）。
   - **姿势判定口径**：普通眨眼、短暂自然扫视和轻微正常说话动作属于自然表现，应予保留；**重点拦截**持续或频繁低头垂眼、触头摸脸、喝水、举手/合掌等明显特殊手势、遮挡面部、烧录字幕、不自然起止及跳切黑帧。
   - 使用 `python3 workflow.py visual-gate` 进行上传前强制校验，绑定当前实际媒体 SHA256 与全时长连续覆盖，认可三种方式：`continuous_playback`（人工连续播放）、`user_approved_proxy`（用户批准完整代理，全帧 SSIM ≥ 0.98）、`model_full_motion_video`（全帧模型视频复核：`human_approval_claimed=false`、保留全部原帧不丢帧，如 30fps 媒体以 0.8x 24fps 代理分重叠窗口连续覆盖至片尾、全帧 SSIM ≥ 0.98，可附用户否决负例校准）。
4. **导出与技术检查**：`scan choose` 选择合格候选后用 `slice` 一次导出，再用 `qc` 核对完整解码、时长与 SHA256；源片只读，产物写新目录。

---

## 2. 文案提取、翻译与审核（Gemini 可选）

> **选题前必看入口（运营扩展）**：在正式检索与定稿前，先按需读取 [频道运营与增长：选题前场景匹配与双钩子](references/channel-operations.md#一选题前场景匹配与双钩子)，完成需求配比、五要素场景卡、`On-Screen Hook` 与 `Spoken Hook` 分离及语料分层筛选。

触发示例：“从这些资料里按主题找适合的原文，保留出处，翻译成目标语言给我审核。”

1. **出处检索与上下文核对**：使用 `source`（文件检索）、`source-select`（或已有 `paragraph_fts` 索引）检索真实原文，保留书名/章节/行页、上下文和源文件 SHA256。严禁为模型编造内容伪造出处；跨段重组须逐句记录出处与顺序并由用户确认；`hook-copy` 与 `hook-preview` 互斥（二选一，见 [审核与钩子说明](references/review-and-hooks.md)）。
2. **可选译审模式（主动告知用户 Gemini 非强制）**：详见 [译审提供方与轻量模式说明](references/translation-provider-status.md)。
   - **轻量模式（免 Gemini，降低安装与使用成本）**：用户不想安装或配置 Gemini 时，可使用 `--no-gemini`，由 **Codex 起草并做括号/结构自检**，按需搭配 **Google Translate 盲回译**（`--use-google-backtranslation`）或纯离线（`--skip-backtranslation`）。版本与审稿包如实标注 `lightweight_no_gemini` 及实际提供方，**绝不冒充独立二校**。
   - **标准模式（可选 Gemini 独立二校）**：配置 `GEMINI_API_KEY` 后，先仅交原文取得独立译文，再结合盲回译与初译逐句比对漏译、增译、术语和原意；支持响应落盘缓存与 `fallback_models` 限流降级。
   - 若用户要求临时用 Gemini 代替 Google 回译，须先获明确同意并用 `--temporary-gemini-backtranslation --backtranslation-consent` 如实标注。
3. **口播与标题规则**：
   - **本地化表达与零括号**：译文须符合目标地区自然口语习惯，**口播初译、定稿与字幕严禁插入 `()` 或 `（）` 括号解释**（仅供查阅的释义放审稿备注或术语表）。
   - **上下文独立性**：首句须脱离原书即可独立听懂，禁止以缺指代对象的话头起稿。
   - **社会热点标题原则**：若关联真实新闻，先核实一手权威报道；**标题落在受苦者处境与观众换位体验（同理心优先、避免消费感）**，事件背景写在简介中。
   - **发布资料双语对照与公开脱敏**：`metadata` / 审核页中的所有目标语标题、简介、标签和封面文字均应附**审核语言（如中文）对照**；生成最终公开简介时自动剥离内部资料出处标注，同时保留 AI 合成披露声明。

---

## 3. 语速配置、HeyGen 校对上传与下载

触发示例：“把确认好的文案和视频上传到我的 HeyGen，给我网页校对入口。”

1. **账号检查**：优先使用官方 CLI OAuth（`heygen-web auth-check --expected-email <本人邮箱>`），禁止用浏览器点击代替脚本操作。
2. **语速一次性配置与老用户自动拉取**：
   - 上传准备前先运行 `python3 workflow.py speech get-profile --config <项目配置> --locale <目标语种>`：
     - **新用户 / 新语种**：**主动提醒用户一次性填入目标语种语速**（可直接提供数值、确认语言估算平均值或用 `speech calibrate` 样本测算），并用 `speech save-profile` 写入项目配置；
     - **老用户 / 已保存语种**：**自动拉取已保存的语速配置并明确告知用户**（“已自动读取你保存的 `<lang>` 语速配置，如需调整请告知”），无需每批重复询问。
   - 严格区分 `words_per_minute`（`whitespace_tokens`）与 `effective_characters_per_minute`（如 `unicode_letters_and_decimal_digits`）及自然停顿秒数，**严禁按候选视频总长强行铺满字幕**。真实成片返回后仍以实测音频对齐为准。
3. **切片原画幅与原画质上传**：
   - HeyGen 上传视频**必须保持已审切片的原始画幅比例、原始分辨率和原画质**（无论源片是横屏 16:9 还是其他画幅，均禁止误传 9:16 裁剪预览或低清代理）。
   - 若切片超过 CLI 50 MB 简单上传上限，用 `python3 workflow.py upload-video --source <切片> --out <新目录>/upload.mp4 --verify-ssim` 制作 `<=48 MB`、**保持原分辨率与帧率**的 H.264/AAC 上传副本，并核验全帧 SSIM ≥ 0.98。
4. **按语速合并单段 SRT 并随视频同创草稿（强制双闸门 + 完整选项）**：
   - 用户审定翻译且已取得一次性语速配置后，运行 `python3 workflow.py speech prepare --text <批准文案.txt> --clip <上传视频.mp4> --profile <语速配置.json> --out <预检目录> --single-cue`，按语速将全文合并为**单段（1 cue）SRT**（`single-cue.srt`，默认起点 `0.4s`，结束时间按语速算出且不得超过视频时长，绝不按画面总长硬铺满），并生成 `pause_seconds=0.0` 的单段语速绑定模板 `single-cue-timing-binding.json`（不改写原保存配置中的句间停顿）；按 [INTEGRATIONS](INTEGRATIONS.md) 补齐 `item_id`、`text_sha256` 与实际授权的 `approval_evidence` 组装为 `<语速绑定.json>` 后送入 `speech-gate`。
   - 通过 `visual-gate` 与 `speech-gate` 后，**先分别上传视频（`upload-asset`）与该单段 SRT（`upload-target-srt`）取得两个 `asset_id`**；
   - 创建草稿（`create-draft`）时，必须按 [Proofread 配置示例](config/heygen-proofread.example.json) 在 `proofread.json` 中同时填写 `"video"` 与 `"srt"` 两个 `asset_id` 及规范建项选项（`mode: "precision"`、`enable_video_stretching: false`、`speaker_num: 1`、`enable_speech_enhancement: false`、`keep_the_same_format: true`），并传入 `--srt-asset-receipt`、`--visual-gate-receipt` 与 `--speech-gate-receipt`——脚本强校验完整文件哈希链与双闸门通过状态，在建项时直接锁定远端为单段结构。
   - 若同一任务中用户**已明确指令“翻译好即可上传 HeyGen”且账号余额充足**，可直接视作本批 Proofread 校对草稿上传授权，不再反复追问；但画面、语速闸门或哈希绑定任一不通过时**必须阻断**。正式成片生成与 YouTube 公开发布仍需单独确认。
5. **创建后回读核验、网页修改与幂等恢复**：
   - 草稿创建完成后，必须运行 `heygen-web download-srt --proofread-id <ID> --expected-email <本人邮箱> --out <新目录>/readback.srt --approved-srt <single-cue.srt> --expect-single-cue` 核验远端实际输出为唯一单段、正文与获批译稿一致且时间窗匹配；不一致时停止后续生成（不以 `initial_srt_attached=true` 冒充远端已采用）。
   - 使用整段校对模式时，禁止为迁就接口原有段数而把长段碎拆；`update-target-srt` 会在提交前先核对远端段数，若段数不一致直接报错停机，不发必败请求。
   - 用户在网页试听改字后，用 `download-srt` 取回当前稿，修订批准后沿用**原 Proofread 草稿**更新，不重建草稿。
   - 若请求超时或状态未知，先查远端是否已创建，再用 `heygen-web retry-intent` 沿用**原 `idempotency_key` 最多重试 2 次**（严禁换新 key 重提）。

---

## 4. 本地包装、成片质检与 YouTube 私密上传

### A. 音频对齐与本地包装

1. **真实音频对齐与防串片**：下载 HeyGen 成片后运行 `qc` 与 `align`（按实际音频对齐，保留大小写与标点，无词级时间轴时用句级 `--phrase-alignment`）；**建议额外对成片音频做无文本提示的独立 ASR 抽核**，确认口播内容与该条文稿一致，防止跨条串片。
2. **构图与剪辑细节**：
   - 使用 `captions`（默认 `--template auto` 先评估背景对比并选定全屏竖版模板，新输出默认 `--shift-up 80`，正文以画幅水平中轴 `x=540` 居中）；
   - **机位硬切与边缘触发平滑跟随**：若成片存在原片机位切换，保留剪口并逐机位分别竖裁；单机位优先固定构图，仅在人物头部即将贴边时做最小幅度平滑横移并保持；
   - **中段与尾段无声嘴动处理**：除 `silent-mouth` 尾段检查外，若中段停顿出现明显“无声音但嘴在动”区间，可定点剪除该无声区间并等量前移后续字幕时间码，不删任何口播文字；
   - **帧精确封装**：最终混流导出使用帧精确编码（避免流复制 B 帧导致片尾时长漂移）。
3. **成片检查**：用 `post-heygen-qc` 核算逐句显示速度并记录人工听审与手机尺寸画面检查结果。

### B. YouTube 私密上传与发布后运营闭环

1. **授权与上传**：先运行 `youtube auth` / `verify` 核对账号、GCP 项目与目标频道；再通过 `publication-review` 绑定当前成片、封面、双语定稿资料（公开简介已去除内部出处，保留 AI 披露）后执行 `youtube upload-private` 与 `wait-processing`。
2. **容错与 403 排查**：若上传后即时回读出现 tags 延迟，间隔数秒复读核验，不要重复上传；若设置封面遇 403，优先核对频道电话验证与“中级功能/自定义缩略图”功能资格及处理状态，不盲目循环 OAuth 扩容权限。结果未知先查原视频。
3. **公开发布须另行明确授权**；日常短视频若采用轻量化快速发布策略，可先私密入库并集中精力打磨重点片/长课封面。

> **发布后必看入口（运营扩展）**：私密上传与发布完成后，按需读取 [频道运营与增长：发布后库存节奏与双轨数据闭环](references/channel-operations.md#二发布后库存节奏与双轨数据闭环)，管理 `>=14 天` 库存蓄水池、社区帖测温、短长挂链及双轨数据回灌。

---

## 边界与安全底线

- 个人配置、路径、素材、账号、OAuth 凭据与运行产物一律留在包外项目目录或系统安全凭据库，**绝不提交回共享 Skill 仓库**。
- `delivery` 统一清单按需使用；不用统一清单时也必须保留语速、画面、译审与上传的真实回执链。
- 任何情况下**不得**在未获用户明确指令时自动提交付费正式成片生成或将视频设为公开。
