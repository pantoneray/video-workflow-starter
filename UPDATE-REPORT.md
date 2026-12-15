# v2.4.0 更新报告

本版本将近期实际多语种批产与频道运营中沉淀的确定性防线和提效流程正式并入公开 Skill，并保持个人数据与开源包严格隔离。

## 核心更新

1. **双强质量闸门与 Dagu 接线就绪**：
   - 新增 `speech_timing_gate.py`（`workflow.py speech-gate`）：强制校验语速单位/计数口径、SRT 连续性与时长、拦截口播括号解释 `()`/`（）` 与按画面全长铺满未校准字幕；
   - 新增 `visual_review_gate.py`（`workflow.py visual-gate`）：强制绑定实际上传媒体 SHA256 与全时长连续审核（`continuous_playback`、`user_approved_proxy`、`model_full_motion_video` 0.8x 24fps 重叠分窗 + SSIM ≥ 0.98），拒绝仅 5 帧或 3fps 预筛放行；
   - 新增 `references/dagu-orchestration.md` 说明单次隔离 DAG 接线、双闸门前置依赖、原幂等键重试与响应落盘缓存。
2. **一次性语速配置自动拉取 & 原画幅原画质上传**：
   - `speech_plan.py` 新增 `get-profile` / `save-profile`：新用户首次使用某语种时主动提示一次性填写，老用户自动读取已保存配置并告知，不再每批追问；
   - 明确 HeyGen 上传必须保持切片原始画幅比例、分辨率和原画质（不限特定比例）；`prepare_upload_video.py` 默认保留原分辨率并支持 `--verify-ssim`（≥ 0.98）核验；
   - `heygen_web.py` 增加可选 `--visual-gate-receipt` / `--speech-gate-receipt` 阻断检查及 `retry-intent` 原幂等键恢复（最多 2 次，禁换 nonce）。
3. **Gemini 设为可选增强（支持 `--no-gemini` 轻量模式）**：
   - `translation_review.py` 新增 `--no-gemini` 轻量模式（支持纯 Codex 起草 + 结构自检，或配合 Google Translate 盲回译），大幅降低安装与使用门槛；标准模式继续支持 Gemini 独立二校与 `fallback_models` 限流降级。
4. **Notion 一等审核交付与并行分流**：
   - 主动推荐 Notion 作为一等审核交付入口（更新 `references/notion-review-setup.md`，保留本地 HTML 并列可选）；
   - 新增 `review_classifier.py`（`workflow.py classify-next`）：自动将正文通过项立即出池、T1 仅标题/钩子返修项、正文返修项与暂缓/拒绝项并行分流，互不卡死。
5. **包装增强与可选「频道运营与增长」模块**：
   - 补充无提示独立 ASR 防串片、机位硬切分裁/边缘触发平滑跟随、中段无声嘴动定点裁剪、帧精确封装、公开简介自动剥离内部出处及 YouTube 403/延迟复读处理；
   - 新增 `references/channel-operations.md`，将五要素场景卡、双钩子分离、小号 Outlier 逆推、`>=14 天` 库存池、短长联动与双轨数据闭环系统化，并挂载在“首次速览 + 选题前 + 发布后”三个关键位置。
