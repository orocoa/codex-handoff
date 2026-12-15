# Codex 桌面端安装、权限与维护

适用于可共享访问来源文件的本机 Codex 桌面端。已测试平台为 macOS，需要 Python 3.9+，用 POSIX `fcntl` 加锁。不支持 Windows、远程或跨设备转移。优先使用原生对话工具，仅已选 Local 项目在原生能力缺失时有 [App Server 备用路径](app-server-fallback.md)。

安装完整 `handoff/` 到用户配置的技能目录，更新前检查已有安装并保留必要备份，避免重复安装同名技能。必要时刷新技能发现或开新对话。显式选择 **Codex 任务交接** 或发送 `$handoff` 即可一次完成保存和创建。不需要第二条“继续”，不要求登记文件夹。维护、测试、提及或引用调用不触发。没有独立的仅记录模式。

## 快速原生准备

正常只读 [SKILL.md](../SKILL.md)。已知未选项目跳过清单，项目模式核实一次[目标](destination.md)。发现工具后连续编排准备、条件创建、并行记录与一次即时快照。本地脚本仅使用标准库，`python3 -S` 跳过 `site` 启动。

1. `prepare_handoff.py --compact` 经 JSON stdin 接收目标与必要任务事实，发布包、历史、内联提示、收据和冻结请求，完成一次认领。`--compact` 仅省去 stdout 里重复的顶层字段。脚本本身不创建对话。
2. 只有 `may_create: true` 才原样将 `create_args` 交给原生 `create_thread` 一次。核对当前宿主支持的显式 `model`、`thinking` 和 `speed`，未指定的字段省略。不要为加快交接擅自指定模型或速度。
3. `native_result.py` 记录实际创建结果。无错误、无冲突的就绪 ID 可以取一次零等待快照。只有客户端 ID 时按宿主支持情况取这一次快照，明确匹配才更新原收据。详细规则见[收据协议](dispatch.md)。

接收端用已内联的必要事实同轮接手，不为交接另读文件。使用原语言，保留最新决定、授权和原文件。连续交接时，把沿用的旧相对文件路径按原基准写成绝对路径。见[交接包](packet.md)。

<a id="permissions-and-recovery"></a>

## 权限与恢复

原生交接需要可写的本地记录目录和原生工具执行权限。文件系统与 MCP 审批独立控制，无需 Full Access。当前轮次的实际权限优先，已保存的 `config.toml` 不证明当前对话采用了相同配置。准备不预检审批，不接收已停用的 `--approval-policy` 或 `--sandbox-mode`。只有实际遇到权限问题时才诊断。

| 生效模式 | 交接行为 |
| --- | --- |
| `workspace-write` + `on-request`，审核者 `user` | 在可写边界内保存，需要时沿用宿主审批。 |
| `workspace-write` + `on-request`，审核者 `auto_review` | 文件边界相同，符合条件的请求可自动审核，结果由宿主决定。 |
| `workspace-write` + `never` | 正常准备和调用一次原生工具。由宿主执行已允许操作或拒绝无法获得审批的操作。 |
| `read-only` | 缺少记录目录写权限时无法完成准备，报告限制，不擅自写到别处。 |
| Full Access | `danger-full-access` 与 `never` 组合，仍可能受独立工具或组织策略限制。 |

**写入位置**。已选项目使用项目内的既定目录，默认项目根下 `work/handoffs`，历史为其 `history/`。若仅来源子目录可写，冻结前可在该子目录保存，`destination_workspace` 仍为核实的项目根。新的 projectless 交接在当前来源 cwd 内保存。旧包和历史仅供恢复，不扩大写入权限。不要改写已安装技能、全局配置、受保护的 `.codex`、`.git` 或 `.agents`，也不要挪动冻结操作绕过访问失败。

**实际拒绝**。原生返回无身份且完全匹配的 `MCP tool call requires approval, but approval policy is never` 时，助手记录 `failed`。经用户授权并确认权限已改变，才用原 `.request.json` 再次准备。只有新认领成功才能重试。其他拒绝、超时、未知错误或身份冲突按 `uncertain` 核对。已有 `queued`、`created`、`dispatching` 或 `uncertain` 不能重创。冻结后缺收据也必须停止核对。不要改用 App Server、CLI、其他工具或 UI 绕过拒绝。参见[冻结请求与旧版恢复](dispatch.md#frozen-request-and-prompt-integrity)。

**权限选择**。需要交互审批时，应用可能提供 **Ask for approval** 或 **Approve for me / Auto-review**。仅启用某模式未必改变已有对话。以下为可选用户配置，技能不会自动写入。

```toml
sandbox_mode = "workspace-write"
approval_policy = "on-request"
approvals_reviewer = "auto_review" # 手动审批时用 "user"
```

恢复前核实实际生效设置。仅在用户明确要求时使用已核实工具身份和受支持控件配置单项审批，不批量放行。组织策略可能限制可选项。备用适配器只保留已观察的受支持标量审批策略，不能补造设置。

2026-10-02 核查过的官方说明包括[权限模式](https://learn.chatgpt.com/docs/permission-modes)、[自动审核](https://learn.chatgpt.com/docs/sandboxing/auto-review)与[配置参考](https://learn.chatgpt.com/docs/config-file/config-reference)。以当前宿主实际能力和返回结果为准。

## 可选压缩提醒

交接本身不依赖 hook、后台监控或提醒。默认不主动扫描压缩记录。仅用户选择启用时，可在其指定的 AGENTS.md 写入以下指令，使用实际脚本路径。

> 在首次使用工具的轮次和从压缩恢复后，运行 `python3 -S <absolute-skill-dir>/scripts/context_check.py --claim-notice`。使用实际当前任务 ID，不按最近活跃顺序选择。若 `remind` 为 true，简短报告观察到的次数，建议显式选择交接技能或发送 `$handoff`，然后继续原工作。提醒不授权创建任务。缺失数据不阻碍工作，不编造计数。

默认每新增两条规范压缩记录提醒一次。计数来自本地 JSONL，无法推算剩余上下文百分比或丢失事实。格式变化可能影响统计。状态默认位于 `$CODEX_HOME/handoff-state` 或 `~/.codex/handoff-state`，仅保存提醒 ID、计数和私有扫描检查点，不含消息正文。先去重再展示，中断可能漏提醒，提醒状态不可写时可能重复。

普通诊断只读。使用 `--claim-notice` 或 `--state-dir` 时，小于 4 MiB 的日志直接扫描。较大日志在文件版本（device、inode、size、mtime、ctime）完全一致时复核已打开的文件和路径，再复用缓存。版本变化时先核验整个旧前缀，再解码新增完整行。替换、截断、旧前缀变化、缓存失效、忙碌或不可写时回退完整扫描。旧版 v1 检查点经核验后升级。

## 数据与移除

交接包、提示、请求和历史含任务摘要、ID 与路径。收据可能含错误摘录。不要保存凭据，提交项目改动前检查归档，私有文件权限不能防止误提交。原生准备脚本不访问网络，向新对话发送上下文由 Codex 执行。移除技能和可选 AGENTS.md 指令即可停用后续使用。仅在用户明确要求时删除历史与提醒状态。

## 可复现脚本检查

```text
python3 -m unittest discover -s <absolute-skill-dir>/tests -v
```

测试按其安装位置查找脚本，默认把合成夹具保留在当前目录 `work/` 下，可用 `HANDOFF_TEST_ROOT` 指定工件目录。快照中断测试会故意终止一个测试子进程。测试不创建真实对话、不修改真实项目、不发起网络调用。

回归覆盖项目与无项目路由、嵌套 checkout、提示和历史绑定、并发认领、重试与拒绝、旧版兼容、App Server 模拟和压缩缓存。测试不会代用户批准操作。应用内发现、实际创建和接收行为、端到端延迟需要单独证据，不能用本地模拟或文本体积替代。
