---
name: handoff
description: 显式选择本技能或发送 $handoff，在 Codex 桌面端保存上下文并新建接续对话。沿用已选 Local 项目或保持未选文件夹。提及、维护或测试不触发。
---

# Handoff

单独调用即授权保存交接包与历史、新建一个对话并接续。引用旧调用、附件或维护请求不授权交接。用户同时要求维护和交接时按指定顺序执行，先交接则把未完工作留给接收端。

沿用真实授权与访问边界。不增设审批、不改权限或全局设置，不创建 worktree、迁移文件、归档或跳转来源对话，也不递归交接。

## 选定目标

正常只读本文，复用当前任务 ID、cwd 和上下文。不扫描历史、读脚本、重查已知信息或为交接补做业务研究。

- 已知未选文件夹或用户明确不选，直接用 `projectless`。不查项目，不指定 `directoryName` 或接收 cwd。来源文件不代表项目选择。
- 其他情况取一次新鲜 `list_projects`，可并行核对缺失的身份、cwd 和必要 Git 信息。按同主机已核实项目 ID 或唯一规范路径匹配，将子目录映射至保存根，核实同一 checkout。仅当选择状态未知、无已核实 ID 且清单无匹配时用 `projectless`。清单失败、ID 失配、歧义、迁移或 checkout 存疑按[目标恢复](references/destination.md)处理。已选项目无法核实则停止派发。

## 交接内容

用真实值和用户时区替换示例，尊重指定标题。缺请求 ID 时只生成并保存一次 UUID。

```json
{
  "workspace": "来源实际绝对 cwd",
  "output_dir": "来源 cwd/work/handoffs 的绝对路径",
  "source_thread_id": "当前任务 ID",
  "source_host": "local",
  "target_type": "projectless",
  "invocation_id": "本次请求 ID",
  "title": "目标简称 · 接续 YYYYMMDD-HHmm",
  "summary": "目标、最新决定、进展和限制",
  "next_action": "已授权下一步与完成标准，或缺失输入、无待办",
  "continuation": "continue_now"
}
```

- 项目用 `target_type: "project"`，另传已核实的 `project_id` 与 `destination_workspace`（保存根），默认标题前加 `项目名 ·`。同项目沿用既定 `output_dir` 和 `history_dir`，默认项目根下 `work/handoffs` 及其 `history/`，根不可写可用来源子目录。projectless 省略项目 ID 和目的地，在当前 cwd 内保存，旧包和历史仅供恢复。
- 用原对话语言写事实，通常 150–400 个中文字或相近篇幅。区分用户决定与建议、已做与已验证，保留未决事项、身份与访问限制、必要的共享改动、进程、路径和证据。**继承的相对文件路径按原基准转为绝对路径**。不写凭据，不截断必要信息，不重复脚本附加的规则。复杂摘要见[交接包](references/packet.md)。
- 有授权待办用 `continue_now`，缺输入或用户要求等候用 `wait_for_user`，无待办用 `complete`。交付限制不转为待办。
- 只传用户仍有效的明确选择，核对当前工具支持的 `model`、`thinking`、`speed`（`standard`、`fast`、`ultrafast`）。其余省略，不推测运行时偏好。

## 一次连续编排

发现所需工具并核实目标后，默认在一次编排中完成以下步骤。无需逐步返回模型解析输出或重抄提示。

1. JSON 经 stdin 传给 `python3 -S <skill-dir>/scripts/prepare_handoff.py --compact`。仅当 `may_create: true`，用返回的 `create_args` 原样调用一次原生 `create_thread`。否则恢复原操作。
2. 真实创建结果经 JSON stdin 传给 `python3 -S <skill-dir>/scripts/native_result.py --receipt <receipt> --attempt-id <attempt_id>`。结果无错误、身份无冲突才并行取一次 `wait_threads` 快照，`timeoutMs: 0`。用 `targets: [{threadId}]`（含 `content.text` 中的 JSON 身份）。仅有 `clientThreadId` 且宿主支持时改用 `targets: [{clientThreadId}]`，确切匹配后按[收据协议](references/dispatch.md)更新同一尝试。身份不明不取快照。
3. 报告已确认的对话链接和实际启动或排队状态，结束来源工作。不轮询、不等业务完成。

## 接收与恢复

新提示已含上下文，无需另读包或本文。项目采用环境 cwd，缺失才随首次业务读取核对，冲突时停止依赖写入并报告。projectless 接受宿主 cwd，不绑定来源目录。相对业务路径按来源 cwd 解析。按状态简短确认后同轮续做、等待真实输入，或仅确认无待办，不重验或重展已完成交付物。

保留原目录、调用、摘要和收据。原 `.request.json` 可作准备 stdin。冻结后缺收据、内容冲突或结果不明先核对，不重建、不换接口重试。报告阶段、必要的脱敏错误、已有目的地或包与收据，区分未创建、结果不明和已创建但启动未确认。直接修复授权内的本地问题，无需用户重说交接。

按需查阅[收据与恢复](references/dispatch.md)、[历史冲突](references/continuity.md)、[权限与维护](references/setup.md)。仅项目模式原生能力缺失时考虑[备用路径](references/app-server-fallback.md)。projectless 缺原生能力时报告限制，不要求登记。修改提醒时查[设计参考](references/research.md)，提醒不授权交接。
