# 包内字幕模板与成片检查

六套字幕模板已随包提供，使用者无需 Git、GitHub 登录、仓库权限或下载源码。字体与许可证也已包含。安装一次 `packaging` 依赖：

```sh
# Mac，在本 Skill 目录运行
sh ./install.sh packaging
sh ./check-env --with-captions
```

```powershell
# Windows，原生 PowerShell
powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1 packaging
.\check-env.ps1 --with-captions
```

脚本优先使用具备 libass 的本机 FFmpeg；缺少时使用 `imageio-ffmpeg` 安装的本地可执行文件。可用 `--ffmpeg` 或 `VIDEO_WORKFLOW_FFMPEG` 指定本机路径。FFprobe 仍须在 PATH（或设置 `VIDEO_WORKFLOW_FFPROBE`）。安装依赖需要联网，运行模板不访问仓库或外部服务。

## 直接说

> 用 video-workflow-starter，为这条成片应用包内 D 字幕样式，保留审定稿的大小写和标点。画面用全屏竖版，头部安全时保持不动；若存在原片机位切换则按机位分别竖裁，中段如有无声嘴动先剪除并前移字幕。检查字幕位置、静音口型和结尾，输出到新目录。

Agent 先读 [制作规则](production-rules.md)，核对真实音频对齐（及可选无提示独立 ASR 防串片检查）和画面，再执行：

```sh
python3 workflow.py captions --video "成片.mp4" --words "词级对齐.json" \
  --approved-text "审定稿.txt" --language en --template D --out "新的包装目录"
```

Windows 将 `python3` 换为 `python`。`--words` 使用 WhisperX/stable-whisper 风格的真实词级数据：`{"segments":[{"words":[{"word":"Hello,","start":0.1,"end":0.5}]}]}`。用包内 `align` 对齐时，读取其缓存的完整 `full.json`；应用锚点修订后须采用修订后的词级时间戳，不能沿用旧缓存。无可靠词级对齐就停在句级字幕路线（`--phrase-alignment`），不伪造词时长。

`captions` 校验词级文字与审定稿一致、时间戳有效，调用随包的 `apply_template.py`，输出 `final.mp4`、`final.ass`、预览图、日志和 `receipt.json`，拒绝覆盖已有输出目录。回执的 `technical_pass_visual_review_pending` 只表示技术检查通过。还需观看人脸、字幕、口型、抽检手机尺寸画幅并测量响度。

完整保留 A–F 供了解模板能力；本工作流使用 B–F 全屏版。A 的横版窗口布局不符合默认要求，入口拒绝它。入口默认关掉自动推拉和节奏放大，保留大小写与标点，暂不添加会挡住前段字幕的 F 开场文字。需要更改字号、字体或分句长度时复制所选 `specs/*.json` 到项目目录，用 `--spec` 指定。模板字体覆盖拉丁、西里尔和中文；其他文字须自行配置具备授权的字体并检查字形。

## 机位切换、局部跟随与静音嘴动处理

- **固定优先与边缘触发局部跟随**：单机位片段人物头部安全时锁定居中裁切框；只有头部即将贴边出框时，才做最小幅度平滑横移并到位保持。若原片本身包含**机位硬切**，应保留原剪口并按机位分别计算竖裁位置，避免人物切机位后出框。
- **中段与尾段无声嘴动**：可用 `silent-mouth` 检查尾段异常嘴动并在安全切点剪尾；若在**中段停顿**发现“无声音但嘴在动”的异常片段，应精准切除该段静止无声区间并将后续所有字幕时间戳等量前移，不删任何口播正文或改变语速。
- **帧精确封装**：最终混流导出建议使用帧精确编码而非裸 streamcopy，防止 B 帧参考导致片尾时长漂移。

## Mac 可选视觉检查

以下两个入口复用本机 Python + Swift/Vision 脚本。需要 macOS 和 Xcode Command Line Tools（`xcode-select --install`），与基本切片/模板渲染分开安装。Windows 不执行这两项 Apple 检测，可人工检查同样规则。

```sh
sh ./check-env --with-visual-checks
python3 workflow.py frame-check "成片.mp4" "实际对齐.srt"
python3 workflow.py silent-mouth inspect "竖版成片.mp4" "实际对齐.srt" "新检查目录"
# 只有 inspect 回执明确 action=trim_tail 时执行：
python3 workflow.py silent-mouth trim "竖版成片.mp4" "实际对齐.srt" "同一检查目录"
python3 workflow.py silent-mouth verify "竖版成片.mp4" "实际对齐.srt" "同一检查目录"
```

`frame-check` 只给出构图建议，不渲染跟随。静音口型结果为 `review` 时不能自动裁切；缺失人脸、检测不足或中段问题保留复核。原视频保留；剪尾或中段裁剪均另存新文件并重检。

## 随包版本与默认字幕字号（2.3.20+ 沿用）

模板 v1.4，提交 `2e8c0e06740f5a1e8fa21a7519ece85561bdc79a`。代码 MIT、字体 SIL OFL，见包内 LICENSE 和 fonts 的许可文件。上游逐文件哈希见 `caption-upstream.json`。

以 1080×1920 画幅为基准：A 72、B 84、C 64、D 82、E 74、F 54。字幕正文以画幅水平中轴 `x=540` 居中、左右对称留白。不同语言长词可能需要断行或缩短每组字幕，不能删改审定稿。

## 位置、颜色、角标与自动背景评估

- 新输出 `--shift-up 80` 为默认，相对所选 spec 上移 80px；`--shift-up 0` 保持旧位置。当前渲染器支持字幕中心 1300–1560，超出时报错，不静默夹断。
- 重点色模板可用 `--highlight yellow|green|#RRGGBB`；没有重点色的模板会报错。对比处理可选 `--contrast outline|box` 或 `--contrast template`。
- 模板入口默认 `--template auto`，对实际字幕位置抽 9 个时间点评估后从建议中选择全屏竖版模板并应用建议对比，每轮保存 `background-check.json`；显式指定模板或自备 spec 时保持用户选择。评估失败即非零停止，不静默回退。
- 课程名称角标默认不显示。需同时提供 `--course-name`、`--course-source`、`--course-confirmed`，且仍需人工核查是否遮挡面部或平台 UI。
