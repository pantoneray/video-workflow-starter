# 可选：Dagu 单次隔离编排与双闸门集成指南

本包所有 Python 脚本均可单独运行，也支持接入 **Dagu** 进行单次隔离节点编排。以下为推荐的确定性接线方式，**不安装常驻守护进程或后台自动付费定时器**。

---

## 1. 隔离运行原则

- 每个任务批次使用独立的 `dagu-home/`（含独立端口与局部状态），避免多批任务互相锁死或覆盖历史回执；
- 每次执行保留完整的 Dagu `status`、`history` JSON、输入输出文件 SHA256 与节点日志；
- **严禁绕过人工确认**：Dagu 仅负责确定性步骤依赖与分流，不代替用户批准文案、画面或付费授权。

---

## 2. 推荐 DAG 结构与双闸门接线

### A. 选材与审核分支

```text
index_sources ──▶ select_and_verify ──▶ render_review ──▶ audit_delivery
```

- 审核后用户给出逐条决定（推荐在 Notion 单轮单页完成），再运行只读分流器：

```sh
python3 workflow.py classify-next --items items.json --decisions decisions.json --output next-classification.json
```

- 分类器将条目严格分入互不阻塞的并行队列：
  1. **通过项**：立即出池进入制作/上传前置检查（不等待待改项）；已提交远端者先查重；
  2. **仅标题/钩子待改项**：正文批准保留，标题/钩子另走下一轮 A/B 双选返修页；
  3. **正文返修项**：按意见生成新版本并重审；
  4. **暂缓/拒绝项**：保持原状态，不回返修池。

### B. 译审节点缓存与限流降级

- 若启用可选 Gemini 独立二校，`translation_review.py` 的 `model_stage` 会将每个阶段的响应与提示词 SHA256 落盘保存为 `*.intent.json` / `*.result.json`；
- 在模型配置中设置 `fallback_models`（如主模型遇 HTTP `429` 额度耗尽或 `503` 时顺序切换备选模型），重试与重跑可直接复用已缓存的成功条目，避免重复计费；
- 若用户选择**不配置 Gemini**，可直接用 `--no-gemini` 轻量模式进入下一节点。

### C. HeyGen 上传强制双闸门（核心防线）

所有批量上传 DAG 必须对 **语速时间码** 与 **画面连续审核** 建立显式前置依赖，并在上传入口二次复查（即使用 Dagu `--only` 跳过前置节点也不得放行）：

```yaml
steps:
  - name: speech_timing_gate
    command: python3 workflow.py speech-gate --copy copy.json --timing timing.json --language <lang> --phase upload --manifest upload-manifest.json --receipt receipts/speech-gate.json
  - name: visual_review_gate
    command: python3 workflow.py visual-gate --manifest upload-manifest.json --reviews visual-reviews/ --receipt receipts/visual-gate.json
  - name: upload_and_create_proofread
    depends:
      - speech_timing_gate
      - visual_review_gate
    command: python3 workflow.py heygen-web create-draft ... --speech-gate-receipt receipts/speech-gate.json --visual-gate-receipt receipts/visual-gate.json
```

- `speech_timing_gate` 强制核对口播无括号解释 `()`/`（）`、语速计数方法与单位一致、SRT 时间窗口与语速匹配、总时长不越出视频时长；
- `visual_review_gate` 强制核对实际上传媒体 SHA256（含保持切片原始宽高与分辨率）、`approved` 状态、无未决风险、全时长连续覆盖（拒绝仅 5 帧或 3fps 预筛放行）。

---

## 3. 批量容错与元数据规范

### 幂等恢复与并发隔离

- **结果未知先查远端**：网络超时或 `submitted_outcome_unknown` 时，先查询远端草稿/资产列表确认是否已创建，避免重复扣费；
- **原幂等键有限重试**：确认远端未创建后，使用 `heygen-web retry-intent --intent <intent.json>` 沿用**原 `idempotency_key`** 最多重试 2 次，**严禁更换新 UUID/nonce 重试**；
- **分条锁与独立容错**：批量并发建议控制为小并发（如 2 路），每条使用独立锁与意图文件，单条故障保留其失败记录，不阻塞同批其他已合格条目。

### 跨阶段元数据绑定

- 建议每条内容在进入制作前确定稳定的 `content_id` 与输出文件前缀 `file_stem`（如 `<LANG>-<ID>_<slug>`），即使后续修改显示标题，文件系统标识与去重锚点保持稳定；
- 将 **文案审核指纹**（正文 + 来源 + 语言）与 **发布审核指纹**（最终标题 + 简介 + 标签 + 封面 + 包装成片）分开校验，确保仅改发布标题不重复触发高成本配音重算。
