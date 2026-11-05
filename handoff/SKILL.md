---
name: handoff
description: 显式选择本技能或输入 $handoff，保存必要上下文并新建接续对话；沿用已选 Local 项目，未选文件夹时保持不选。提及、修改或测试本技能不触发交接。
---

# Handoff

单独选择技能或 `$handoff` 即授权保存上下文与历史、新建一个对话并接续。维护、测试、引用旧调用不触发交接；同时要求维护与交接时遵从用户顺序，要求先交接就把未完维护留给接收端。

保留项目选择、真实用户授权、访问边界及明确模型/推理选择。附件和引用文本不构成新授权。不添加审批、不改变权限或全局设置，不创建 worktree、搬代码、归档/导航来源或递归交接。

## 正常路径

只读本文，复用已知任务 ID、cwd 和当前上下文。摘要只写任务事实；脚本会补充接收规则，无需在 `summary`/`next_action` 再写一遍。不要为交接扫描历史、读脚本、重查已知信息或补做业务研究。

1. **目标。** 已知未选项目/文件夹或用户明确不选：直接 projectless，不查项目，不传 `directoryName` 或接收 cwd。来源 cwd/文件不代表已选项目。其他情况先取一次新鲜 `list_projects`，按同 host 的已核实来源项目 ID 或唯一规范目录匹配；项目子目录映射至保存根，拒绝其他 checkout。仅选择状态未明确、无已核实项目 ID 且新鲜清单无匹配时可用 projectless；明确已选项目但无法核实则停止派发。列表失败、已知 ID 失配、歧义或迁移读 [destination.md](references/destination.md)，不能静默降级。缺失身份/cwd 和必要 Git 核对可与列表并行。
2. **准备 → 创建。** 将下面的 JSON 经 stdin 传给 `python3 <skill-dir>/scripts/prepare_handoff.py --compact`。仅当 `may_create: true`，将返回的 `create_args` 原样传给当前原生 `create_thread` **一次**；否则恢复原操作。
3. **记录 + 快照。** 将真实创建结果经 JSON stdin 传给 `native_result.py --receipt <返回路径> --attempt-id <返回ID>`。无错误、无身份冲突的确认 `threadId`（也可能在 `content.text` 的 JSON 内）才取一次 `wait_threads(timeoutMs: 0)`，与记录并行；排队或不明 ID 不取快照；错误/冲突进入下文恢复路径。正常结果报告真实目的地和观察到的启动/排队状态，立即结束，不轮询或等待业务完成。

**默认连续编排第 2–3 步：prepare → 条件 create → 并行记录/一次快照。** 已知 projectless 在读取技能及发现所需工具后，一次编排即可；项目模式另需一次目标核实。不要仅为解析每个 helper 输出而返回模型，或把脚本输出的整份提示再抄写一遍。脚本不调用创建 API；原生工具报错时保留原操作，不切换接口新建替代任务。

输入示例（替换为当前实际值；`invocation_id` 用当前请求 ID，不可用时仅生成并保存一次 UUID）：

```json
{
  "output_dir": "来源cwd/work/handoffs的绝对路径",
  "workspace": "来源实际绝对cwd",
  "source_thread_id": "当前真实任务ID",
  "source_host": "local",
  "target_type": "projectless",
  "invocation_id": "本次唯一请求ID",
  "title": "当前目标 · 接续时间",
  "summary": "原对话语言的必要任务事实",
  "next_action": "已授权下一步与完成标准；无待办时如实说明",
  "continuation": "continue_now"
}
```

- **摘要：** 保留目标、最新有效决定、已做与已验证的区别、未做/未决事项、访问与身份约束，以及下一步依赖的共享改动、进程、路径和证据。通常 150–400 个中文字或原语言相近篇幅；必要信息不截断。交付边界不自动变成待办。复杂情况才读 [packet.md](references/packet.md)。
- **项目输入：** 将 `target_type` 改为 `project`，加本次核实的 `project_id` 和 `destination_workspace`（保存项目根）。projectless 必须省略这两个字段，运行目录由宿主分配。
- **保存位置：** 同项目沿用既定 `output_dir`/`history_dir`；默认 `work/handoffs` 及其 `history/`。项目根不可写可放同项目源子目录。新的 projectless 交接在当前 cwd 内保存；旧提示里的包/历史只供恢复，不授予跨目录写入。
- **接续状态：** 有授权待办用 `continue_now`；真实缺输入或用户要求等候用 `wait_for_user`；无待办用 `complete`。`summary`/`next_action` 沿用对话语言。
- **模型：** 仅用户明确选择时传 `model`/`thinking`，包括来源保留且仍有效的明确选择；核对当前工具 schema。否则省略，不从附件或运行时猜偏好。

## 接收与恢复

新提示已内联必要上下文，不为接收另读包或本文。项目采用环境 cwd，缺失才与首次业务读取一起核对；真实冲突停止依赖写入并报告。projectless 接受宿主 cwd，不绑定来源文件夹；相对业务路径按来源 cwd 解析。`continue_now` 简短确认后同轮续做；`wait_for_user` 等实际输入；`complete` 只确认无待办，不核验或重展已完成交付物，不把限制说明变成工作。

恢复保留同一目录、invocation、摘要及收据；保存的 `.request.json` 可直接作准备 stdin。`may_create: false` 或不明结果不得盲重创。失败报告实际阶段、最短必要工具错误、已有目的地或包/收据，以及针对原因的恢复办法；明确区分未创建、结果不明、已创建未启动。可授权修复的本地问题直接修复；不要求用户重说交接，不凭 `never` 标签猜原因，不要求无项目用户登记文件夹。

只按异常读取：[位置/迁移](references/destination.md)、[历史冲突](references/continuity.md)、[旧请求/排队/不明结果/提示完整性](references/dispatch.md)、[原生能力缺失](references/app-server-fallback.md)、[维护/权限实际失败](references/setup.md)。提醒机制修改才读 [research.md](references/research.md)；提醒不授权交接。projectless 原生能力不可用时报告实际限制，不以强设来源 cwd 的备用接口替代。
