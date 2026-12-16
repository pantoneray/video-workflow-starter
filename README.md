# Video Workflow Starter

供团队与个人创作者在 Mac / Windows + Codex 中使用的短视频制作工作流 Skill：**批量切片与连续审核、带出处选文与轻量/双模型译审、语速与画面双强闸门、HeyGen 网页校对与下载、真实音频字幕包装、YouTube 私密上传**，并附带可选的 **频道运营与增长模块** 与 **Dagu 单次隔离编排指南**。保留各自的剪辑软件，机械执行与强校验由包内脚本完成，内容定稿与账号/付费/公开发布由本人确认。

**当前版本：v2.4.1。** 从下方入口安装，按需要选择功能。

- [下载安装包](https://github.com/pantoneray/video-workflow-starter/releases/tag/v2.4.1)（下载命名为 `video-workflow-starter-2.4.1.zip` 的附件及 `.sha256` 校验文件）
- [新版安装、步骤介绍与可复制指令](GETTING_STARTED.md)
- [普通使用说明](普通使用说明.md) · [老用户升级与回滚](UPGRADE.md)
- [Notion 一等审核交付指南](references/notion-review-setup.md) · [译审模式与可选 Gemini 说明](references/translation-provider-status.md)
- [内置知识库：安装、更新和选文](references/knowledge-library.md) · [平台账号配置](INTEGRATIONS.md)
- [可选进阶：频道运营与增长（场景匹配 / Outlier / 双轨复盘）](references/channel-operations.md)

## 复制给 Codex，开始安装

```text
请帮我安装并配置视频工作流 Skill：
https://github.com/pantoneray/video-workflow-starter

请先读 README.md、GETTING_STARTED.md、UPGRADE.md、SKILL.md 和 INTEGRATIONS.md。
本次安装 v2.4.1，请从该版本 Release 下载完整 ZIP 及对应 SHA256 文件，
核对 SHA256 后安装，不要另行克隆私有依赖。

识别我的系统。先问我需要哪些功能：批量切片、资料选文与译审、
HeyGen 校对制作、字幕包装、YouTube 私密上传；按需安装依赖。
Mac 使用 install.sh；Windows 使用 install.ps1，HeyGen 网页校对路线需 WSL。

如有旧安装，先备份旧 Skill，检查并保留个人配置、账号文件、已保存语速和产物；
不要复用搬迁后的虚拟环境。保留原素材，把个人配置放在 Skill 目录外。
引导我设置素材、资料库、输出目录及目标语言，并提醒我一次性填入目标语种语速
（若我以前已经填过，请自动读取并告知我即可）；然后运行 project init（老项目用 project sync）。

如需要内置知识库，检查 Git 并运行 library setup 下载到我的项目“资料库”目录，
已有本地副本就复用，不用知识库时可跳过。

译审配置请告知我：Gemini 独立二校和 Google Translate 盲回译都是可选的。
如果我不想额外安装/配置 Gemini，可直接使用 Codex 起草（可选配 Google 盲回译）的轻量模式，
以降低使用与配置成本；如果我选择开启 Gemini/Google，请分别引导在本机安全保存密钥。

审核交付优先推荐我配置 Notion 一等审核入口（单轮单页批量审核）；如果我暂不用 Notion，
则使用包内本地 HTML 审核入口。
顺便向我简要介绍可选的「频道运营与增长模块（references/channel-operations.md）」，
说明我可以在后续「选题前」和「发布后」随时按需调用。

安装后执行环境检查和可离线样本测试，报告已可用功能、缺项和加载 Skill 的方法。
安装不代表同意上传视频、公开发布或提交付费生成。
```

## 能力全景：4 项核心制作 + 2 项可选进阶

| 模块 | 当前能力 | 需要本人做什么 |
| --- | --- | --- |
| **1. 批量切片与连续审核** | 文件夹全片扫描、分段重叠覆盖、保留切片**原始画幅比例与分辨率**、连续预览与 `visual-gate` 全帧审核门禁（拒绝仅 5 帧或 3fps 放行） | 给素材路径；核对连续画面与自然动作（不误杀普通眨眼与短扫视） |
| **2. 选文、翻译与审核** | 带出处/上下文检索、**可选轻量模式（`--no-gemini` 免装 Gemini）**或标准 Gemini 二校 + 盲回译、双语发布资料对照、**推荐 Notion 一等审核页**（或本地 HTML）与 `classify-next` 并行分流 | 确认原文与译稿、发布资料；通过项与返修项分开推进 |
| **3. 语速配置与 HeyGen** | 首次提醒**一次性保存**语速、老用户**自动拉取**并告知；`speech-gate` + `visual-gate` 双强闸门、**保持切片原画幅与原画质**上传（超 50 MB 自动做保持原分辨率的 `<=48 MB` 副本并核 SSIM）、幂等恢复 | 提供本人账号；确认网页试听、正式生成与公开发布授权 |
| **4. 包装与 YouTube 上传** | 实际音频对齐 + 可选防串片 ASR、6 套字幕模板自动评估、机位分裁/局部平滑跟随、中段无声嘴动裁剪、YouTube 频道核验与私密上传 | 听审最终成片与手机画面；提供本人 OAuth 配置并最终确认公开 |
| **可选 A：频道运营与增长** | 五要素场景卡、`On-Screen Hook` / `Spoken Hook` 双钩子分离、小号 Outlier 扫描思路、14 天库存池、短长联动与双轨数据闭环 | 在**选题前**与**发布后**按需调用 `references/channel-operations.md` |
| **可选 B：Dagu 隔离编排** | 单次隔离 DAG 依赖模板、双闸门前置拦截、译审落盘缓存与限流降级、分条锁与原幂等键恢复 | 多条批产需要编排时参考 `references/dagu-orchestration.md` |

## 使用时需要注意

- **审核与分流**：**推荐优先使用 Notion** 作为单轮单页一等审核入口（[指南](references/notion-review-setup.md)），也保留本地 HTML；读完总复选框不等于全部通过。每次审核后可用 `classify-next` 让过审项立即出池、待改项单独返修。
- **Gemini 可选、不强制**：不想配置 Gemini Key 或希望降低使用成本时，可随时选用 `--no-gemini` 轻量模式，脚本会如实标注实际提供方。
- **HeyGen 画面要求**：上传视频必须保持已审切片的原始画幅比例、原始分辨率和原画质，不得误传 9:16 裁剪预览或低清代理。
- **数据安全与隐私**：个人路径、素材、账号、OAuth 客户端和密钥均保存在包外项目目录或系统凭据库，绝不提交回共享仓库。
