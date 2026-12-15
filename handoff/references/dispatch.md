# 派发收据与恢复

正常路径按 [SKILL.md](../SKILL.md) 连续编排。仅排队转就绪、结果不明、存档冲突、旧版恢复或备用派发需要下面的细节。所有命令都以真实调用为前提，示例不授权新建对话。

## 一次调用、一个收据

同一次交接复用来源任务、`invocation_id`、目录、原摘要和收据。优先使用真实请求或轮次 ID，否则只生成一次 UUID。不要更换时间戳、ID、目录或接口来重试。新的用户调用才开始另一份独立交接。

| `dispatch_state` | 可以做什么 |
| --- | --- |
| `prepared` | 尚未认领。按原计划完成准备和认领。 |
| `dispatching`、`uncertain` | 可能已创建。核对本次尝试，不重新认领。 |
| `queued` | 已有客户端 ID。只跟踪这一项，不能再创建。 |
| `created` | 已有目的地。即使首轮未启动或失败，也保留原对话。 |
| `failed` | 已证实未创建。修复原因为前提，按原请求重新认领。 |
| `orphaned` | 仅适用于下述已证实未持久化的 App Server 例外。 |

`claim` 加锁并原子保存 `dispatching` 和 `attempt_id`。只有本次返回 `may_create: true` 的调用方能用该尝试创建一次。收据路径在加锁前规范化，硬链接收据被拒绝。这个保证只适用于共享同一收据的协作调用者。本地写入和外部创建没有跨系统事务，结果保存失败也不允许重创。

## 记录并观察一次

实际 `create_thread` 结果以 JSON stdin 交给 `python3 -S <skill-dir>/scripts/native_result.py --receipt <receipt.json> --attempt-id <attempt>`。不要把快照当创建响应。无错误、无冲突且身份明确时，在同次编排中并行记录和取一次快照。若不能可靠判断原始响应（含 `content.text` 中的 JSON），先记录，再用返回的 `destination` 和状态决定是否观察。

- 就绪 ID 用 `wait_threads({targets: [{threadId}], timeoutMs: 0})`，有 `hostId` 时一起传入。即使同时有客户端 ID 也只取这一次。
- 只有 `clientThreadId` 时，若当前宿主支持客户端目标，用 `wait_threads({targets: [{clientThreadId}], timeoutMs: 0})`。不支持、缺失或无明确匹配时保留 `queued`。不能把客户端 ID 填入 `threadId`。
- 身份冲突、错误或结果不明时不取快照。所有路径都不轮询，不因等待超时重创。

若排队快照**明确且唯一**把同一客户端 ID 对应到就绪 `threadId`，主机及其他身份无冲突，先确认原结果已记为 `queued`，再更新同一尝试。无需再取一次快照。无 `hostId` 时省略该参数。

```text
python3 -S <skill-dir>/scripts/dispatch.py finish --receipt <receipt.json> --attempt-id <attempt> --outcome created --client-id <same-clientThreadId> --thread-id <verified-threadId> --host-id <verified-hostId>
```

只报告观测到的结果。运行中证明已启动，排队表示等待。就绪 ID 的快照空闲、缺失或失败时报告“已创建，启动未确认”，保留链接并说明实际快照错误。仅有客户端 ID 时不要编造任务链接。

## 创建失败或结果不明

使用 `dispatch.py show --receipt <receipt.json>` 查看已有收据。原生助手将矛盾身份、超时、未知错误或带身份的错误记为 `uncertain`，中断也可能留下 `dispatching`。`observed_destinations` 是有限的候选证据，`observed_error` 为截取的工具信息。报告时隐去敏感细节，未知原因保持未知。

1. 在原生 `list_threads` 和 `read_thread` 中按唯一包路径与来源任务核对，能看到初始提示和环境时一并核验。只有唯一匹配可记录 `created`。多个匹配、相似标题、时间已过或有限列表中无结果都不足以下结论。
2. 仅有能够证明创建前被拒绝或确实未创建的证据时，才可用 `--outcome not-created --note <evidence>` 记为 `failed`。助手只自动识别无返回身份、完全匹配的执行前 `MCP tool call requires approval, but approval policy is never` 错误。它与自动审核拒绝不同。按[权限恢复](setup.md#permissions-and-recovery)核实生效变更，再提交原请求。不要切到备用接口绕过拒绝。
3. 不确定时保留原件并说明具体阻碍。手动记录用 `dispatch.py finish --receipt <receipt.json> --attempt-id <attempt>` 加相应结果参数。可用 `--outcome uncertain --note <failure>`、`--outcome queued --client-id <clientThreadId>` 或 `--outcome created --thread-id <threadId>`。保留已知主机与客户端 ID，不替换已登记的目的地。旧令牌不可更新新尝试。调用方负责核实证据。

<a id="frozen-request-and-prompt-integrity"></a>

## 冻结请求与提示完整性

新自动准备先发布包和历史，再保存提示绑定及提示，持久化 `prepared` 收据，发布 `.request.json` 后才能认领。请求沿用 `handoff-request-v2`，含完整计划和 `receiver_prompt_sha256`。新自动收据增加原请求字节的 `request_sha256`，项目模式另含 `project_id`。提示旁的 `.prompt-integrity.json` 绑定绝对路径、哈希和规范历史目录。收据记录包的身份与哈希。

- **原调用恢复**。在原目录使用保存的 v2 或兼容扁平 `.request.json` 作为 `prepare_handoff.py --compact` 的 stdin。保留原目标、标题、摘要、下一步、路径和明确的模型、推理、速度选择。不得改写冻结计划、手工补哈希或用新请求替换旧请求。
- **已有冻结请求却缺收据**。立即停止准备并核对原调用。缺件不能证明未派发。保留文件，查找原收据和原生证据，不以手动 `prepare`、删除文件、换 ID 等方式重建尝试。
- **内容冲突**。新旧计划、收据、交接包、已绑定历史目录或提示不一致时保留原件，按证据核对。已冻结提示在升级后仍复用原字节。丢失的绑定提示仅能按已知渲染方式重建并匹配原哈希。旧版未绑定提示须与已知原文完全一致，缺失或无法识别则停止。旧请求和已有附属文件不为升级重写。
- **冻结前中断**。仅在尚未绑定历史时，可修正不兼容的历史目录，保留调用、输出目录与交接包身份。已产生绑定后沿用原计划。历史冲突见[连续性](continuity.md)。

## 手动项目派发与旧版异常

手动命令仅用于独立准备的项目交接包，不用于补造自动收据。按[位置核实](destination.md)记录准确的目标、标题、来源 cwd、目的地 cwd 与依据，先核实包和历史。若来源为项目子目录，`prepare` 另加 `--destination-workspace <saved-project-root>`。旧项目收据未记录该字段时按来源目录处理。projectless 通过原准备脚本恢复，不用项目命令绑定目录。

```text
python3 -S <skill-dir>/scripts/dispatch.py prepare --receipt <receipt.json> --packet <packet.md> --invocation-id <request-id> --source-thread <actual-id> --source-workspace <absolute-path>
python3 -S <skill-dir>/scripts/dispatch.py claim --receipt <receipt.json>
```

旧版可能在历史发布失败前就冻结请求。仅在原收据完整、确证从未认领时处理此类失败。保留原请求、包和提示，在包旁添加不可变修正说明，写明原请求、修正归档、来源 cwd 和核实的目的地。用 `history.py` 按原 ID、标题、来源发布相同包。若旧提示误把子目录当成目的地，保留原文并另存指向原包和更正说明的恢复提示。只有已核实旧计划和原收据仍允许该恢复时才继续，绑定冲突立即停止。不得据此修改已认领操作或改变项目选择。

## App Server 专用例外

`created` 只表示有目的地。按[备用路径](app-server-fallback.md)查看同次 `.runtime.json` 中的任务、轮次、错误、`requestMethod` 和 `writerReleased`。需要用户处理时给出已有任务链接，不代答、不删除锁、不停止其他客户端。若结果不明而运行记录含任务 ID，核对同一个 ID。

仅当 `thread/start` 后进程在 `turn/start` 前退出，新连接确认 `thread/resume` 返回 **no rollout**，且完整 `thread/list` 中无该 ID，才可对原 `created` 使用 `--outcome not-persisted --note <exact-evidence>`。原 ID 会在下一次认领时保留于 `orphaned_destinations`。只有同一调用的新认领才允许一次替代尝试。超时、仍在运行、已有轮次或列表不完整均不适用。
