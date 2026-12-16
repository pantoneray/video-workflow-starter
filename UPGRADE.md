# 已安装用户升级到 v2.4.1

不升级不影响现有使用。升级前请备份旧 Skill 目录与个人配置，个人配置、已保存语速、账号文件与运行产物均保留在包外项目目录。

## v2.4.1 升级前后主要变化

0. **按一次性语速合并单段 SRT 并随视频同创 HeyGen 草稿（v2.4.1 补丁重点）**：
   - 修复此前先空建草稿被 HeyGen 自动切多段、再用 `PUT /srt` 更新本地单段字幕时触发“段数不一致”报错的问题；
   - 审定翻译并读取一次性语速后，使用 `speech prepare --single-cue` 合并为单段 `single-cue.srt`（自动产出 `pause_seconds=0.0` 绑定文件而不改原配置），先上传视频和单段 SRT，再按规范选项（`mode: "precision"`、`enable_video_stretching: false`、`speaker_num: 1`、`enable_speech_enhancement: false`、`keep_the_same_format: true`）一起提交 `create-draft` 锁定单段结构，建项后用 `download-srt --approved-srt ... --expect-single-cue` 独立回读核验。

### v2.4.0 基础升级亮点

1. **语速强闸门＋一次性配置自动沿用**：
   - 新增 `speech-gate` 强校验（拦截括号解释与按视频全长硬铺满字幕）；
   - 新增 `speech get-profile` / `speech save-profile`：老用户可把常用语种语速一次性写入项目配置 `speech_profiles.<lang>`，后续批次自动读取并提示，无需每批重复确认。
2. **Gemini 设为可选，免安装即可开跑**：
   - 若你不想额外配置 Gemini API Key 或消耗对应额度，可使用 `review --no-gemini` 轻量模式（Codex 起草 + 结构自检，可选搭配 Google Translate 盲回译），大幅降低配置成本。已配置 Gemini 的用户可继续沿用标准双模型模式（支持缓存与 `fallback_models` 限流降级）。
3. **画面连续审核升级与原画幅原画质上传**：
   - 新增 `visual-gate`（支持人工连续播放、SSIM 核验代理、全帧视频模型复核，拒绝 5 帧或 3fps 预筛放行）；
   - 明确 HeyGen 上传必须保持切片**原始画幅比例、分辨率与原画质**（不限特定比例，`upload-video --verify-ssim` 默认保留原分辨率并支持全帧 SSIM 核验）。
4. **Notion 主动推荐为一等审核交付入口 + 并行分流**：
   - 推荐优先用 Notion 单轮单页集中审阅（本地 HTML 仍保留并列可选），新增 `classify-next` 支持通过项立即出池、T1 仅标题/钩子待改项单独返修而不拖延正文。
5. **新增可选进阶模块**：
   - 新增 [频道运营与增长指南](references/channel-operations.md)（选题前场景卡/双钩子/Outlier 与发布后库存池/双轨复盘）与 [Dagu 隔离编排指南](references/dagu-orchestration.md)。
6. **既有能力保留**：字幕默认 `--template auto` 与 `--shift-up 80`、共享知识库 `library setup/update` 及历史任务产物均不受影响；旧任务审批不自动迁移到新轮次。

---

## 一键发给 Codex 的升级指令

```text
请从 pantoneray/video-workflow-starter 的 v2.4.1 Release 更新我的 Skill。
先阅读 UPGRADE.md 和 README.md，备份旧技能目录，并检查个人配置、账号文件、产物是否混放其中。
保留它们和全部原素材，把个人文件留在包外项目目录。

核对新版 ZIP 的 SHA256，使用完整包替换技能代码，在最终目录重建需要的依赖
（Mac 用 install.sh，Windows 用 install.ps1 / WSL）。不要搬运旧虚拟环境，
也不要把 .env、OAuth 文件或个人配置提交到仓库。

如果我之前用过某些语种的语速配置，请帮我核对并保留到项目配置的 speech_profiles 中
（如尚未保存，请提醒我一次性填入方便以后自动读取）。
保留我现有的译审偏好（告知我 Gemini 是可选的，也可切到 --no-gemini 轻量模式）
和审核入口选择（推荐 Notion，或保留本地 HTML）。

如有已登记的共享知识库，保留原目录并在项目配置中核对；已有项目运行 project sync
刷新受管规则，保留已有规则和个人备注。完成后做环境和离线检查，告诉我实际可用功能、
可选运营增长模块的调用时机及注意事项。安装期间不上传、不付费生成。
```

## 手动执行参考命令

在替换后的新版 Skill 目录运行（仅安装你用到的功能，不必全装）：

```bash
sh ./install.sh base
# 按需：packaging / align / heygen / youtube / corpus-pdf
python3 workflow.py project sync --config <项目/video-config.json> --project-root <项目目录>
python3 workflow.py guide --config <项目/video-config.json>
```

## 回滚

停止本次本地审核服务，保留新任务产物与收据；将新版 Skill 移至备份目录，恢复此前备份的旧版目录并重建其依赖，刷新 Codex；如改过包外配置，恢复升级前的配置备份即可。

## 以后如何获取更新

查看仓库 Releases 页面确认正式版本号与升级说明，再下载对应版本完整 ZIP 与 `.sha256` 文件核对安装。
