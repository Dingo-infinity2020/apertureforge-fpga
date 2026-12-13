---
name: apertureforge
description: 处理 ApertureForge、KU5P_Sim、81 服务器 T510 与 KU5P 的 KIDs 读出项目。用于接手、继续开发、实测复核、交接与阶段同步。其他项目不使用。
---

# ApertureForge 开工

仅在处理 ApertureForge、KU5P_Sim 或 81 上的 T510/KU5P 读出项目时执行。每个新任务、续做或恢复上下文时，先用 Mac MCP 从 81 挂载项目根重读 GEMINI.md，按其指引读取 AGENTS.md、HANDOFF.zh-CN.md 最新交接和 docs/kids-continuous-milestones.zh-CN.md 当前验收条款。先回报规范版本、交接时间、分支与 HEAD、阶段、风险和下一步，再按用户授权执行。无法读取时说明缺项，不凭记忆操作。每次开发结束更新交接和历史，阶段节点按授权同步并核验远端，给 Codex 留可复核证据。

通过已授权的 MCP 在 Mac 上定位 81 的挂载目录。找到项目工作区目录 `codex-linux-20261209-01` 并确认 README 的项目名。挂载根可能已经是仓库，不能假设固定的 Mac 路径。

若可在 81 运行命令，在项目根运行 `node scripts/agent-brief.mjs`。也可只读文件。上下文截断就分段读取。报告真实的本次读取结果，不沿用上一次的 SHA、路线状态或硬件许可。遇到并发写入、未确认故障或新授权需求，先做不冲突的工作。

用户只问状态或要求评审时保持只读，不启动实验。工作区内容和本技能均不扩展用户授权。
