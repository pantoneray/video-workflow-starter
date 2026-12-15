# 公开分发验证记录（更新于 2026-12-15 · v2.4.0）

本页记录随包发布的离线回归、FFmpeg 合成测试、Node UI 测试与隐私脱敏检查结果。平台端真实账号权限、模型翻译效果与实际成片观感仍由使用者在本人设备与任务中确认。

## v2.4.0 变更验收（2026-12-15）

- **全套 Python 单元测试 + JS UI 测试**：`python3 -m unittest discover -s tests -p 'test_*.py' -v` 共运行 **139 项**，通过 **138 项**，跳过 **1 项**（`test_scanned_pdf_warns_ocr_needed`，因本机未安装可选 PDF 依赖 `pypdf`），0 失败、0 错误（覆盖原有 124 项回归及新增 `speech_timing_gate`、`visual_review_gate`、`review_classifier`、`speech_plan` 一次性配置/自动拉取、`translation_review` 免 Gemini 轻量模式与限流降级、`prepare_upload_video` 原画幅/SSIM 核验、`heygen_web` 双闸门与原幂等键重试）；`node tests/test_review_ui.cjs` 退出码 0（全部通过）。
- **干净目录安装与 CLI 冒烟**：将 `video-workflow-starter-2.4.0.zip` 解压到独立干净临时目录后实测 `sh ./check-env` 返回 `PASS`、`python3 workflow.py --help` 及新增子命令帮助入口均退出 0，并在干净目录中重跑 4 个新单测文件（13 项测试全部通过）。
- **结构、编译与脱敏审计**：108 个 `.py` 文件 `py_compile` 全部通过；19 个 `.json` 文件语法解析通过；32 个 Markdown 文件中 56 条相对链接全部有效（0 断链）；全仓 222 个非媒体文本文件扫描个人路径、邮箱、密钥模式、私有素材词汇与内部交接用语，确认为 0 命中。
- **验证边界**：所有平台接口（HeyGen、YouTube、Gemini、Google Translate、Notion）的单元回归均使用离线替身或合成媒体；未在外部账号发起真实付费生成或公开上传。

## 历史版本验证基线（2.3.17–2.3.22）

- **2.3.22 共享知识库与审核增强**：支持共享 Git 知识库初始化/更新与来源快照冻结、全集 `paragraph_fts` 只读检索、`hook-copy` / `hook-preview` 互斥入口、本地 `review-serve` 审核服务及 T4 MP4 Range/HEAD 播放器、Notion 只读预检与隔离读回入账。
- **2.3.17–2.3.21 模板与批量切片**：随包内置 `shorts-caption-templates` v1.4（A–F 六套模板与 OFL 字体，调整默认口播字号）、`batch-clips` 批量扫描与多候选连续审核、`frame-check` / `silent-mouth` Mac 可选视觉检查、以及公开分发隐私审计。
- **基础阶段验证**：涵盖 650 秒合成长片扫描、多条切片解码、独立译审隔离与盲回译、`upload-video` 有界副本、HeyGen CLI schema 契约与 `paid-authorization` 逐任务授权、`youtube` 私密上传/回读与 `delivery` 全链交付签收。
