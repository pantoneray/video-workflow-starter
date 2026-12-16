# 安装与逐步使用：v2.4.1

可以只用其中一个步骤，也可以按顺序完成制作。以下终端示例使用 Mac；Windows 使用包内 `install.ps1`，HeyGen 网页校对路线需 WSL，配置见 [INTEGRATIONS.md](INTEGRATIONS.md)。

## 1. 安装与项目配置

最方便的方法：把 [README 安装提示词](README.md#复制给-codex开始安装) 发给本机 Codex。下载 `v2.4.1` Release 的完整 ZIP 与 `.sha256` 文件，核对后解压。将完整目录放入 `~/.codex/skills/video-workflow-starter/`（Windows 为 `%USERPROFILE%\.codex\skills\video-workflow-starter\`），再安装依赖；不要搬运已有虚拟环境。

以下终端指令在 Skill 目录运行。尖括号是占位符，需替换为本人的真实路径；也可让 Codex 代执行：

```bash
sh ./check-env
sh ./install.sh base
# 复制 config.example.json 到包外项目目录并填入路径后：
python3 workflow.py env --with-library
python3 workflow.py library setup --config <项目/video-config.json>   # 不用内置共享库可跳过
python3 workflow.py project check --config <项目/video-config.json>
python3 workflow.py project init --config <项目/video-config.json> --project-root <项目目录>
# 已经初始化过的项目改用：
python3 workflow.py project sync --config <项目/video-config.json> --project-root <项目目录>
python3 workflow.py guide --config <项目/video-config.json>
```

基础依赖为 Python 3.9+、FFmpeg/FFprobe；本地音频对齐建议 Python 3.11/3.12。若本机有多个 FFmpeg，可通过环境变量 `VIDEO_WORKFLOW_FFMPEG` / `VIDEO_WORKFLOW_FFPROBE` 指定稳定路径。

## 2. 批量切片与画面连续审核

作用：从文件夹完整扫描视频，寻找多条自然连续画面，**保留切片原始画幅比例、分辨率和画质**，调用 FFmpeg 裁切并检查输出。原片只读保留，输出写新目录。

> 用 video-workflow-starter 扫描这个文件夹，优先清晰源片，总共选 10 条 30–45 秒切片，每个原视频最多 3 条，同时扫描 2 个视频，保留原画幅与原画质。按自然姿态规则做连续审核并运行 visual-gate，输出到新目录，给我确认。

- **姿态规则**：普通眨眼、短暂自然扫视和轻微说话动作正常保留；拦截持续或频繁低头、触头摸脸、喝水、明显手势、遮脸、黑帧与冻结（黑帧/冻结检测在真实高清切片上执行）。
- **硬门禁**：`python3 workflow.py visual-gate --help`；严禁仅用 5 帧抽帧或 3fps 预筛放行上传。

## 3. 选文、翻译与一等审核交付

> **可选运营进阶（选题前先看）**：若希望用场景匹配与爆款结构提升留存，先读 [频道运营与增长：选题前场景匹配与双钩子](references/channel-operations.md#一选题前场景匹配与双钩子)。

作用：从本地资料库或已登记知识库按主题检索真实原文，保留出处、哈希与上下文，完成译稿准备并送审。

> 列出我的主题库供我选择，从指定资料中找有出处且适合独立理解的候选。原文通过后按本地化口语表达翻译为目标语言（口播禁用括号解释）。我想用免 Gemini 轻量模式（或启用 Gemini 独立二校），整理带双语对照标题简介的审核页到 Notion（或本地 HTML）给我逐条审定。

- **Gemini 可选，降低成本**：不想安装/配置 Gemini 时，直接使用 `--no-gemini` 轻量模式（Codex 起草 + 结构自检，可选搭配 Google Translate 盲回译），在审稿记录中诚实标注提供方；若配置了 Gemini，支持落盘缓存与 `fallback_models` 限流降级。
- **推荐 Notion 一等审核**：优先发布到 Notion 单轮单页（详见 [Notion 审核指南](references/notion-review-setup.md)），暂不用 Notion 时用 `review-html` + `review-serve` 本地审阅。
- **并行分流**：审核完成后运行 `python3 workflow.py classify-next`，通过项立即出池准备上传，标题或正文待改项分开返修，互不等待。

## 4. 语速配置、双强闸门与 HeyGen 校对

作用：检查或一次性保存目标语种语速，通过 `speech-gate` 与 `visual-gate` 双强闸门后，按**切片原画幅与原画质**上传到本人 HeyGen 校对制作。

> 用我批准的文案和通过画面审核的视频，检查我是否已保存该语种语速；如未保存请提醒我填写一次，如已保存请自动拉取并告诉我。通过语速和画面双闸门后上传我的 HeyGen 创建 Proofread 草稿，给我网页校对入口。

- **一次性语速配置**：先运行 `python3 workflow.py speech get-profile --config <项目配置> --locale <语种>`；新用户提醒填一次并执行 `speech save-profile` 持久化，老用户自动读取并告知用户，无需每批重复问。
- **原画幅原画质上传**：超过 50 MB 时运行 `python3 workflow.py upload-video --source <切片.mp4> --out <新目录>/upload.mp4 --verify-ssim` 生成保持原分辨率与帧数的 `<=48 MB` 副本，不得把 9:16 竖版预览传给 HeyGen。
- **双强闸门**：上传与创建草稿前必须分别通过 `workflow.py speech-gate` 与 `workflow.py visual-gate` 并绑定回执。若同任务中已明确说“翻译好即可上传”且余额充足，可直接完成草稿上传；正式成片生成仍须单独确认。
- **整段与容错**：整段校对时不碎拆；超时先查远端再用 `heygen-web retry-intent` 沿原幂等键最多重试 2 次。

## 5. 实际音频对齐、包装及发布资料

作用：下载成片后按真实音频对齐（建议辅以无提示独立 ASR 防串片），使用包内字幕模板全屏竖版包装，生成双语对照发布资料。

> 下载我的 HeyGen 成片，按实际音频对齐审定文案（加做防串片语音核对），用自动选择的包内字幕模板做 9:16 包装。如原片有切机位则分机位竖裁，中段如有无声嘴动先剪除并前移字幕；输出带中文对照的标题、简介与标签给我审核，暂不上传。

- 按需安装：`sh ./install.sh align`、`sh ./install.sh packaging`。
- 默认使用帧精确编码封装，避免流复制 B 帧引起片尾时长漂移；`captions` 自动评估背景对比、默认 `--shift-up 80` 并水平居中。

## 6. YouTube 私密上传与发布后运营闭环

作用：核对本人授权频道，将审核后的成片、封面和已脱敏公开简介（剥离内部出处、保留 AI 披露）私密上传。

> 核对我授权的 YouTube 频道，用我确认的最终成片、封面和公开版标题简介做私密上传。完成后给我视频链接和处理结果，不公开发布。

- **403 与延迟容错**：设置封面遇 403 先核实频道电话验证与“中级功能”资格；上传回读若遇 tags 短暂延迟，间隔复读确认而不要重复上传。
- **可选运营进阶（发布后必看）**：私密入库或发布后，按需读取 [频道运营与增长：发布后库存节奏与双轨数据闭环](references/channel-operations.md#二发布后库存节奏与双轨数据闭环)，维护 `>=14 天` 库存池、社区帖测温与双轨数据复盘。

## 7. 保存与升级

所有任务输出独立保存；需要统一移交清单时使用 `python3 workflow.py delivery --help`。更新与回滚见 [UPGRADE.md](UPGRADE.md)；个人路径、配置和凭据绝不提交回仓库。
