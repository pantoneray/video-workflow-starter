# 平台集成说明

四项核心能力可按用户提示词分步执行。以下命令主要供 Codex 调用；使用者负责登录、实际审核和明确授权，Agent 可如实记录用户回复及其来源，不要求用户手写技术 JSON，也不得把未表达的意见记为通过。

离线切片、语速与画面双闸门、字幕结构检查和成片技术质检均不依赖平台。HeyGen **网页人工审核**默认走官方 CLI OAuth；独立 API Key 脚本保留为程序化 SRT 路线，未验收其草稿在网页编辑器中的可见性。凭据和个人配置留在各自设备。推荐统一用 `python3 workflow.py <阶段>` 启动；它会为 API Key、YouTube、包装和封面阶段选择包内虚拟环境。网页 CLI 路线只需标准库。

## 安装

Mac：`sh ./install.sh heygen` 在包内 `.tools/bin` 安装经官方校验和验证的 HeyGen CLI；`sh ./install.sh youtube` 安装 YouTube API 依赖；私密上传前另运行 `sh ./install.sh packaging` 检查封面。Windows 的基础处理可原生运行，HeyGen CLI 需在 **WSL** 终端进入本包目录运行 `bash ./install.sh heygen`；PowerShell 的 `install.ps1 heygen` 会提示这一步。API Key 旧路线另用 `sh ./install.sh heygen-api` 或 PowerShell `install.ps1 heygen-api`。`sh ./check-env --with-heygen` 检查 CLI 二进制、Proofread/SRT/Precision/动态时长命令 schema 和 `HEYGEN_API_KEY` 覆盖风险。基础功能无需安装平台工具。

## 每次付费提交的授权记录

创建草稿、最终生成和 API Key 直译是不同操作，须分别由本人确认。先用统一入口生成待确认的本地记录；使用者明确确认后，Agent 可根据真实回复填写人审字段并标明来源，不能自行批准：

```bash
python3 workflow.py paid-authorization prepare-create --operation cli_oauth_proofread_create --expected-email <本人邮箱> --preflight <预检目录>/preflight.json --payload <个人proofread.json> --out <新目录>/paid-create.json
python3 workflow.py paid-authorization prepare-generate --operation cli_oauth_proofread_generate --expected-email <本人邮箱> --draft-receipt <回执目录>/draft.json.result.json --approved-srt <批准的reviewed.srt> --proofread-id <ID> --out <新目录>/paid-generate.json
```

> **同任务草稿上传授权口径**：若同一任务中用户已明确指令“翻译好正文即可上传 HeyGen”且当前账号余额充足，可直接绑定该指令来源填写本次 `paid-create.json` 的授权记录以完成 Proofread 校对草稿上传（`speech-gate` 与 `visual-gate` 硬闸门仍必须全部通过，绝不上传坏画面或未校准时间码）。正式成片生成与 YouTube 公开发布仍须单独确认。

API Key 备用路线把 `--operation` 改为 `api_key_proofread_create` 或 `api_key_proofread_generate`，`--draft-receipt` 指向 `proofread.json.result.json`；直译只运行 `prepare-create --operation api_key_direct_translation`。每个提交命令都要传 `--paid-authorization <本次人工批准.json> --confirm-paid`。脚本在远端提交前比对授权范围并为授权文件建立一次性 `.claimed.json` 标记；相同授权不能再次提交。

## 默认：CLI OAuth → HeyGen 网页 Review & Edit

1. **账号身份检查**：在有交互终端的 Mac/WSL 中运行 `./.tools/bin/heygen auth login --oauth`，由使用者亲自在官方授权页选择正确的 HeyGen 账号。先取消当前终端的 `HEYGEN_API_KEY`，否则 CLI 会优先使用 API Key；不要共享 `~/.heygen/credentials`。运行 `python3 workflow.py heygen-web auth-check --expected-email <本人HeyGen邮箱>`，须看到 `credential_type: oauth` 和 `expected_account_verified: true`。
2. **一次性语速配置与老用户自动拉取**：
   - 先运行 `python3 workflow.py speech get-profile --config <项目/video-config.json> --locale <语种>`：
     - 返回 `needs_initial_rate` 时，**主动提醒用户一次性填入目标语种语速**（可直接提供有效字符/分钟或词/分钟、确认平均值估算，或运行 `speech calibrate` 测算），然后用 `python3 workflow.py speech save-profile --config <项目/video-config.json> --locale <语种> --rate <数值> --unit words_per_minute|effective_characters_per_minute --pause <秒> --tolerance <秒> --basis "<依据说明>"` 写入项目配置；
     - 返回 `loaded_saved_profile` 时，**自动拉取已保存配置并明确告知用户**（“已自动读取你保存的 `<locale>` 语速配置，如需调整随时说明”），无需每批重复询问。
   - 用 `speech prepare --single-cue` 按语速将审定全文合并为**单段（1 cue）SRT**（`single-cue.srt`，默认起点 `0.4s`，结束时间按语速计算且不超过视频时长），同时产出 `pause_seconds=0.0` 的**单段绑定模板** `single-cue-timing-binding.json`（保留原保存配置中的句间停顿不变）。
   - 将该模板包装为 `speech-gate --timing` 所需的顶层结构 `{"language": "<语种>", "items": [...]}`，在对应条目中填入 `item_id`、`text_sha256`（等于合并后批准文稿的 UTF-8 SHA256）以及指向实际用户批准记录的 `approval_evidence: {"path": "<rate-approval.json>", "sha256": "<SHA256>"}`（该文件须含 `approved: true`、`source_ref`、`language`、`voice_ref` 与匹配的 `rate_profile`；缺失批准证据时闸门自动拒绝），再运行语速强闸门核验无括号解释且时间窗与语速匹配：

```bash
python3 workflow.py speech prepare --text <批准文案.txt> --clip <上传视频.mp4> --profile <语速配置.json> --out <预检目录> --single-cue
python3 workflow.py speech-gate --copy <批准文稿.json> --timing <组装后的语速绑定.json> --language <语种> --phase prepare --receipt <回执目录>/speech-prepare.json
```

3. **保持切片原画幅与原画质准备上传副本**：
   - HeyGen 上传视频**必须保持已审切片的原始画幅比例、原始分辨率和原画质**（禁止传 9:16 裁剪预览或低清代理）。
   - 本机已安装 CLI 的视频简单上传上限为 **50 MB**。超限时运行 `python3 workflow.py upload-video --source <已切片.mp4> --out <新目录>/upload.mp4 --verify-ssim` 制作默认 `<=48 MB` 的 H.264/AAC 副本（保持原始分辨率、帧率与原速原声，并核验全帧 SSIM ≥ 0.98）；不得覆盖原片。
4. **通过画面与语速双强闸门后，先分别上传视频与单段 SRT 资产**：

```bash
python3 workflow.py visual-gate --manifest <upload-manifest.json> --reviews <visual-reviews目录> --receipt <回执目录>/visual-gate.json
python3 workflow.py speech-gate --copy <批准文稿.json> --timing <语速绑定.json> --language <语种> --phase upload --manifest <upload-manifest.json> --receipt <回执目录>/speech-upload.json
python3 workflow.py heygen-web upload-asset --file <视频.mp4> --preflight <预检目录>/preflight.json --expected-email <本人邮箱> --receipt <新回执目录>/video-asset.json --visual-gate-receipt <回执目录>/visual-gate.json
python3 workflow.py heygen-web upload-target-srt --file <预检目录>/single-cue.srt --text <批准文案.txt> --preflight <预检目录>/preflight.json --expected-email <本人邮箱> --receipt <新回执目录>/srt-asset.json --review-version <vN.json> --review-decision <decision.json>
```

5. **按规范选项随视频与单段 SRT 一起创建 Proofread 草稿并回读核验**：
   - 将视频与单段 SRT 的两个 `asset_id` 填入 [Proofread 配置示例](config/heygen-proofread.example.json)，并严格保持建项选项：`mode: "precision"`、`enable_video_stretching: false`、`speaker_num: 1`、`enable_speech_enhancement: false`、`keep_the_same_format: true`（漏选或错选选项可能导致远端分段或翻译偏离预期）。
   - 创建草稿时必须同时传入 `--srt-asset-receipt`、`--visual-gate-receipt` 与 `--speech-gate-receipt`（脚本会强校验 `single-cue.srt` → `preflight` → `speech-gate` → `srt-asset` → `payload.srt.asset_id` 完整哈希链）：

```bash
python3 workflow.py heygen-web create-draft --payload <个人proofread.json> --preflight <预检目录>/preflight.json --asset-receipt <回执目录>/video-asset.json.result.json --srt-asset-receipt <回执目录>/srt-asset.json.result.json --text <批准文案.txt> --review-version <vN.json> --review-decision <decision.json> --expected-email <本人邮箱> --receipt <回执目录>/draft.json --paid-authorization <本次人工批准.json> --confirm-paid --visual-gate-receipt <回执目录>/visual-gate.json --speech-gate-receipt <回执目录>/speech-upload.json
```

   - 草稿就绪后必须运行 `download-srt` 核验远端实际输出为唯一单段、正文与时间窗均一致（不以 `initial_srt_attached=true` 冒充远端已采用；不一致时停止后续生成）：

```bash
python3 workflow.py heygen-web download-srt --proofread-id <ID> --expected-email <本人邮箱> --out <新目录>/readback.srt --approved-srt <预检目录>/single-cue.srt --expect-single-cue
```

   - 仅当网页审改后或需在**段数一致**的前提下定点替换远端字幕时才使用 `update-target-srt`（脚本在提交前会先核验远端段数与本地段数是否一致，不一致则直接拦截报错，严禁为迁就远端多段而碎拆整段）。
6. **幂等恢复与超时处理**：
   - 若网络错误或超时导致状态为 `submitted_outcome_unknown`，**先查远端草稿/资产列表确认是否已创建**；确认未创建时，用 `heygen-web retry-intent --intent <intent.json> --expected-email <本人邮箱> --cli-args ...` 沿用**原 `idempotency_key` 最多重试 2 次**，严禁换新 nonce 重复提交。
7. **网页试听、改字与最终生成下载**：
   - 使用者在网页 Preview 试听并调整后，运行 `heygen-web download-srt` 取回当前稿。若网页改了正文，先返修译审并重新批准，刷新同一视频语速预检，沿用**原 Proofread ID** 继续（不重建草稿）。
   - 先运行 `prepare-web-review` 生成待确认记录，由审核人明确确认后，经单独授权运行 `generate-reviewed`（重新逐字节比对远端 Output SRT），再用 `video-status`、`download-video` 与 `check_output.py` 获取并检验成片。Agent 不通过浏览器点击操作 HeyGen。

## 通用 API Key 备用路线与成片质检

- **API Key 备用路线**（`heygen_portable.py`）：使用本机 `HEYGEN_API_KEY` 调用 v3 REST 接口，与 CLI OAuth 相互独立；需要网页人工审核的任务优先用 CLI OAuth。
- **成片检查**（`post-heygen-qc`）：成片下载并按实际音频对齐（建议同时跑无原文提示的独立 ASR 检查防止跨条串片）后，运行 `post-heygen-qc prepare` 计算逐句显示速度并列出异常句，由实际审核人播放核对口型、音画、自然度和收尾后运行 `post-heygen-qc verify`。

## YouTube

每人用自己的 Google Cloud 项目启用 YouTube Data API，创建 Desktop OAuth 客户端。把 [YouTube 配置示例](config/youtube.example.json) 复制到**包外**，填写客户端 JSON 路径、预期 GCP 项目 ID、Google 账号邮箱和频道 ID；凭据不打包。

1. 运行 `python3 workflow.py youtube auth --config <本人youtube.json>`，再用 `verify --config <本人youtube.json>` 分别核对客户端项目、Google 邮箱与 `channels.list(mine=true)` 频道。
2. 完成当前译稿、实际成片、封面与发布资料人审（`publication-review decide`）：审核阶段保持双语对照，**生成最终公开简介时自动剥离内部资料出处引用，保留 AI 合成披露**。
3. 执行 `youtube upload-private`、`wait-processing` 与 `set-thumbnail`。
   - **回读延迟容错**：上传后若即时回读出现 tags 短暂为空，间隔数秒再次 `reconcile` 复读核验，不要重复上传；
   - **403 排查边界**：设置封面若遇 403，优先核对频道电话验证状态、“中级功能/自定义缩略图”启用状态及视频 `processingStatus=succeeded`，不要盲目循环重跑 OAuth 扩容权限。
4. 公开发布需另行明确授权；入库后可按 [频道运营与增长指南](references/channel-operations.md#二发布后库存节奏与双轨数据闭环) 维护库存与复盘数据。
