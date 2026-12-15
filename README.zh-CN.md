# Handoff 对话交接

**输入一次 `$handoff`，换个对话，接着做。**

[English](README.md)

在 **Codex 桌面端**自动创建新对话，带上必要上下文，继续已有授权的下一步。已选本地项目就沿用，没选文件夹就保持不选。不用复制摘要、登记项目或再发一句“继续”。

## 使用

在要交出的对话中发送

```text
$handoff
```

也可以输入 `@handoff` 或 `@任务交接`，选中 **Codex 任务交接** 后发送。创建确认后可直接打开返回的对话链接。若仍在排队，会说明实际状态。

- 携带目标、最新决定、已完成与待办、必要限制、文件路径和证据。
- 原文件留在原处；必要上下文直接进入新提示，接收端按业务需要读文件。
- 有待办就继续，缺输入就等待，已完成就只确认接收。
- 仅明确调用时交接；普通提及、编辑或测试技能不创建对话。

## 安装

需要 **macOS Codex 桌面端、Python 3.9+**，以及交接记录写入和原生对话工具权限。已保存的本地项目为可选项；未选文件夹时保持不选。

让 Codex 安装完整的 `handoff/` 目录：

```text
$skill-installer 从 https://github.com/orocoa/codex-handoff/tree/main/handoff 安装 handoff。
如果已有安装，请先备份并更新原目录，避免同名重复安装。
```

上面的链接跟随 `main`。也可下载 [alpha.21 预发布包](https://github.com/orocoa/codex-handoff/releases/tag/v0.1.0-alpha.21)，解压后将完整的 `handoff/` 放入 `$CODEX_HOME/skills/`（默认 `~/.codex/skills/`）。已有安装先备份到技能目录之外，避免同名重复。

## 边界

Handoff 也会压缩信息，摘要准确性依赖来源智能体。它让你主动选择何时切换、带走哪些必要状态；新对话不能保证消除偏移。同一问题仍需要连续细节时，可以留在原对话。

交接记录默认保存在来源工作区的 `work/handoffs/`，可能含摘要和本机路径。提交项目改动前请检查这些文件。技能不自行改权限。结果不明、旧请求缺收据或目标不一致时，先核对原操作，避免重复创建。

已测量本地准备和模拟结果记录耗时。真实桌面端整次交接还取决于模型与宿主调度，尚未量测。

## 更多

[使用环境与恢复](handoff/references/setup.md) · [更新记录](CHANGELOG.md) · [性能测量](docs/benchmarks.md) · [同类项目](docs/related-work.md) · [MIT 许可证](LICENSE)
