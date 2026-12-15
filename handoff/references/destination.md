# 项目选择、位置恢复与命名

沿用用户的项目选择及同一份本地文件。不创建 worktree、fork、替代目录，不迁移文件。编辑或测试技能不授权创建接收对话。

## 先确定选择状态

- 已知未选项目或用户要求不选文件夹时直接用 `target_type: "projectless"`，不查项目。原生目标仅为 `{"type":"projectless"}`，省略 `directoryName`、`projectId`、`environment` 和接收 cwd。宿主分配运行目录。来源 cwd、代码、附件和历史引用都不代表选择项目。
- 已选项目时获取一次新鲜 `list_projects`，非 Git 项目也一样。已核实来源项目 ID 必须在同一主机匹配。只有项目模式原生能力确实缺失时才考虑 [App Server](app-server-fallback.md)。它需要指定 cwd，无法替代原生 projectless。
- 选择状态未知时，只有无已核实项目 ID 且本次成功取得的清单无匹配，才按 projectless 处理。列表失败、歧义、已选项目缺失或无法核实 checkout 均需保留记录，报告实际原因，不静默降级。

## 核实 Local 项目

用实际任务 ID、主机和当前 cwd。若已核实来源项目 ID，先按该 ID 筛选。按规范路径优先取精确匹配，否则选唯一且最深的包含来源的保存根。同名、前缀相近和相同远端 URL 都不足以确认身份。

Git 项目用 `git rev-parse --show-toplevel` 核实同一 checkout。即使保存根为普通文件夹，也要排除来源子目录中的独立仓库。Git 探测异常、权限不足或损坏的 `.git` 可能导致 `source_git_checkout_unverified`。保留现场，诊断实际问题，不能当作已确认的非 Git 目录。无需遍历无关项目或逐个调用 Git。

需要辅助判定时，将当前清单解码为 JSON 交给只读规划器。替换路径、主题与时间，已核实来源项目 ID 才加 `--verified-source-project-id <id>`。

```text
python3 -S <skill-dir>/scripts/resolve_target.py --projects-json <fresh-projects.json> --workspace <actual-directory> --host-id local --topic '最终模型核对' --stamp 20260913-1300
```

规划器不登记项目、改 Git 或创建任务。它只知道传入的身份与目录，调用方还要遵守上述选择状态。`unresolved` 不派发。

| 规划结果 | 准备输入 | 原生目标 |
| --- | --- | --- |
| 已核实项目 | `workspace` 取 `source_workspace`，`destination_workspace` 取 `expected_cwd`，另传 `target_type: "project"` 与 `project_id` | `{"type":"project","projectId":"<id>","environment":{"type":"local"}}` |
| 未选项目 | 保留 `workspace`，传 `target_type: "projectless"`，省略 `project_id` 和 `destination_workspace` | `{"type":"projectless"}` |

原生创建原样传递准备结果中的 `create_args`，不添加分支、起始状态或 worktree 设置。仅用户明确指定且宿主支持时传 `model`、`thinking` 或 `speed`。手动备用派发另按该协议核实 `projectId` 和规范 cwd。

## 恢复已更新的目录位置

仅在已选项目位置异常时使用。旧包或失败记录中的路径可能已经过时。

1. 只核对实际 cwd、已知工作空间、用户指定路径及提供方当前项目记录。不要扫描磁盘找同名目录。
2. 若同一已核实 ID 已指向新路径，解析符号链接并核实当前实现与 checkout。用新位置准备、运行和核对，保留旧路径、新路径、ID 与匹配依据。无需复制文件、创建链接或修改配置。
3. 若清单仍指向消失的目录，刷新一次。只有真实证据表明旧 ID 已过时且当前关联改变，才可用唯一的当前规范路径匹配，记录原因。不得忽略仍有效的来源 ID 来绕过失配。
4. 若仍无有效关联、存在多个合理位置或当前实现属于另一 checkout，保留摘要并报告具体差异。不要登记替代项目。已有冻结操作按[原收据](dispatch.md)恢复，不在新目录重复创建。

## 标题与接收

优先遵守用户指定的命名。默认标题为 `项目名 · 目标简称 · 接续 YYYYMMDD-HHmm`，projectless 省去项目名前缀。使用核实的项目名和用户时区的准备时间，重试保留原标题。

来源端保留共享改动和活动进程，按[收据协议](dispatch.md)记录结果、观察一次并停止已转交的工作。不自动停止其他进程、归档来源、提交、合并或同步。

接收端使用已暴露的元数据。项目模式预期 cwd 是保存根，projectless 接受宿主 cwd。缺失信息不能声称已核实。只在依赖前核对相关文件和必要检查，连续换对话的文件基准见[交接包](packet.md)。发生冲突则报告并停止依赖写入，在授权内做独立工作。更改标题或侧边栏不能修复 cwd，不能另建对话或把工作重定向到第二处。
