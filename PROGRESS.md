# 四项核心能力与扩展模块状态（v2.4.1）

交付目标是供个人与团队自行安装使用的便携视频工作流 Skill。四项核心制作能力按需分步触发，两项可选进阶模块按需读取；个人路径、配置、素材和账号由使用者在包外项目管理。

| 能力 / 模块 | 包内实现 | 使用条件与验证边界 |
| --- | --- | --- |
| **1. 自主批量切片与连续审核** | 全片扫描（`scan` / `scan-long` / `batch-clips`）、保持切片原画幅与分辨率、连续预览与强闸门 `visual-gate`（支持人工连续播放、SSIM≥0.98 代理、全帧模型重叠分窗复核） | 离线 FFmpeg 合成视频扫描、裁切、解码与门禁阻断回归通过；实际素材起止与自然动作仍须按连续画面审核。 |
| **2. 选文、翻译与审核（Gemini 可选）** | 带出处检索（文件 / `paragraph_fts` 索引）、`--no-gemini` 轻量模式（免装 Gemini）、标准模式（Gemini + Google 盲回译 + 缓存与 `fallback_models` 降级）、`classify-next` 并行分流、Notion 指南与本地 HTML 服务 | 本地原文、轻量/标准模式、括号拦截与分流器离线回归通过；Notion 推荐为主审核入口（API 读写须由使用者配置 `NOTION_API_KEY` 或连接器）。 |
| **3. 语速配置、HeyGen 校对与下载** | `speech get-profile/save-profile`（首次一次填写、老用户自动读取）、`speech-gate` 双阶段强闸门、`upload-video --verify-ssim`（原分辨率 `<=48 MB` 副本）、`heygen-web` 双闸门校验与 `retry-intent` 原幂等键恢复 | 离线门禁、SSIM 副本与 CLI 替身回归通过；需本人 HeyGen OAuth 账号、实际试听与付费确认。 |
| **4. 音频对齐、字幕包装与 YouTube 上传** | `align` 对齐、`captions` 6 套模板自动评估（居中与避脸）、机位/局部跟随与中段静音剪除规则、`post-heygen-qc`、`publication-review` 与 `youtube` 私密上传/回查 | 离线合成样本对齐、模板渲染与发布校验通过；需本人 YouTube OAuth 与频道权限验证，公开发布须单独确认。 |
| **可选 A：频道运营与增长指南** | `references/channel-operations.md`：五要素场景卡、双钩子分离、小号 Outlier 思路、14 天库存池、短长联动与双轨闭环 | 为运营方法论与人机配合提示词规范；Outlier 抓取与 Studio CSV 合并需使用者自备 API 与台账配合。 |
| **可选 B：Dagu 单次隔离编排** | `references/dagu-orchestration.md`：Dagu 单次隔离 DAG 与双闸门依赖集成规范 | 面向批产编排用户参考，不安装常驻守护进程或后台定时器。 |
