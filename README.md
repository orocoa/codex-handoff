# Handoff — Codex conversation handoff

**Send `$handoff` once. Continue in a fresh chat.**

[简体中文](README.zh-CN.md)

Handoff opens a new chat in **Codex desktop on macOS** with the context it needs to continue your work. It keeps the selected Local project or leaves the folder unselected. No copy-paste or follow-up message is needed.

## Usage

Send this in the chat you want to leave.

```text
$handoff
```

You can also type `@handoff` or `@任务交接` and select **Codex 任务交接**. The skill returns a link when the new chat is confirmed, or reports that the request is still queued.

- Carries goals, latest decisions, done / todo, constraints, file paths, and evidence.
- Original files stay in place; necessary context goes into the new prompt; the receiver reads files as needed.
- The new chat continues authorized work, waits for missing input, or briefly acknowledges that the task is complete.
- Handoff runs only on explicit invocation — not on casual mentions, edits, or skill tests.

## Install

Requires **macOS Codex desktop**, **Python 3.9+**, write access for handoff records, and native chat tools. A saved Local project is optional; chats without a selected folder stay projectless.

Ask Codex to install the full `handoff/` directory:

```text
$skill-installer Install handoff from https://github.com/orocoa/codex-handoff/tree/main/handoff .
If an install already exists, back it up and update that directory instead of creating a duplicate.
```

The link above tracks `main`. To pin the build, download the [alpha.21 pre-release](https://github.com/orocoa/codex-handoff/releases/tag/v0.1.0-alpha.21) and extract the complete `handoff/` directory into `$CODEX_HOME/skills/` (default `~/.codex/skills/`). Back up any older copy outside your skills directory first.

## Boundaries

Handoff also compresses information; summary quality depends on the source agent. You choose when to switch and what state to carry; a new thread does not guarantee zero drift. Stay in the original thread when you still need continuous fine detail.

Local records default to `work/handoffs/` in the source workspace and can contain summaries and local paths. Review them before committing project files. Handoff leaves permissions unchanged. An uncertain outcome, missing receipt for a frozen request, or conflicting destination requires reconciliation before another attempt.

Benchmarks cover local preparation and synthetic result recording. Full desktop handoff latency, including model and host scheduling, has not been measured.

## More

[Setup & recovery](handoff/references/setup.md) · [Changelog](CHANGELOG.md) · [Benchmarks](docs/benchmarks.md) · [Related work](docs/related-work.md) · [MIT License](LICENSE)
