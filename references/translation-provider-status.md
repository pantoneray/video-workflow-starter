# 译审模式与提供方选择指南

本工作流支持按实际成本、安装便利度与质量要求灵活选择译审模式：**Gemini 独立二校与 Google Translate 盲回译均为可选配置，不再作为强制安装门槛**。无论选择哪种组合，版本文件与审稿包都会如实标注实际使用的提供方，绝不以单模型自检冒充第三方独立复核。

---

## 三种可用模式对比

| 模式 | 所需外部密钥 | 工作方式 | 适用场景 |
| --- | --- | --- | --- |
| **1. 轻量纯本地起草（`--no-gemini --skip-backtranslation`）** | 无（零额外 API 密钥） | 由 Codex（或人工译者）起草，脚本执行括号解释等结构自检，配合人工母语审核 | 想最快跑通流程、零外部模型/API 安装成本、已有人工母语把关 |
| **2. 轻量＋盲回译（`--no-gemini --use-google-backtranslation`）** | 仅 `GOOGLE_TRANSLATE_API_KEY` | Codex 起草 + Google Cloud Translation NMT 仅接收目标语做盲回译，零原文泄露 | 不想配置 Gemini，但希望借助客观盲回译快速排查漏译/误义 |
| **3. 标准双模型复核（默认推荐高敏感内容）** | `GEMINI_API_KEY`（＋ `GOOGLE_TRANSLATE_API_KEY` 或经同意临时 Gemini 回译） | 先由 Codex/初译模型起草；Gemini **仅看原文**独立翻译，再结合盲回译对照核查漏译、增译、术语与语气 | 对教义/专业准确性要求高、需要第三方独立模型交叉验证 |

---

## 一、免 Gemini 轻量模式用法

使用 `--no-gemini` 时不需要配置 `GEMINI_API_KEY` 或填写 `models.json` 中的 Gemini 模型：

```bash
# 方式 A：纯 Codex 起草 + 结构/括号自检（零外部 API）
python3 workflow.py review create --source source.json --language id-ID \
  --draft draft.txt --draft-author Codex \
  --no-gemini --skip-backtranslation --out v1.json

# 方式 B：Codex 起草 + Google Translate 盲回译
python3 workflow.py review create --source source.json --language id-ID \
  --draft draft.txt --draft-author Codex \
  --no-gemini --use-google-backtranslation --confirm-external --out v1.json
```

- 轻量模式生成的文件明确标记 `review_mode: "lightweight_no_gemini"`；
- 口播文本若包含 `()` 或 `（）` 括号解释，批准关口会自动拦截并要求改为可直接朗读的自然口语。

---

## 二、标准模式配置与限流容错

如果选择启用 Gemini 独立二校和 Google Translate 盲回译：

1. **环境变量（密钥留在本机，严禁写入配置文件或聊天）**：
   - `GEMINI_API_KEY`：Google Gemini API Key
   - `GOOGLE_TRANSLATE_API_KEY`：Google Cloud Translation Basic API Key（官方说明见 [Cloud Translation](https://docs.cloud.google.com/translate/docs/setup)）
2. **模型配置文件（`models.json`）**：参考 `config/models.example.json`，填写 `translation_model`、`review_model` 及可选 `fallback_models`：
   - 阶段级磁盘缓存（`*.intent.json` / `*.result.json`）：每条成功响应自动落盘保存，任务中断续跑时直接复用已成功缓存，**零重复计费**；
   - 限流自动降级：遇到 HTTP `429`（单日/分钟配额受限）或 `503` 时，若配置了 `fallback_models` 列表则按序切换备选模型，并在结果回执中如实记录 `actual_model`。
3. **缺少 Google 回译配置时**：`review create/revise` 会返回 `needs_backtranslation_choice`，保留已有任务不覆盖。可选择：补配 Google 密钥、改用 `--no-gemini --skip-backtranslation`、或经本人明确同意后添加 `--temporary-gemini-backtranslation --backtranslation-consent "<本次同意原话>"` 临时使用 Gemini 回译。

---

## 三、盲回译隔离与审定原则

- **盲回译仅接收目标语正文**：绝不向盲回译服务发送中文原文、术语表或本机路径；
- **盲回译只是核对线索**：不同语言间可能存在词义偏差，应结合上下文与实际语感判断，不能仅凭回译字面直接否决或覆盖审定稿；
- **未知状态不盲目重发**：超时或网络结果未知时先查核，再显式传 `--retry-unknown` 恢复。
