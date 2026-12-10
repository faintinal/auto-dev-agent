---
name: E-decision-record-main
enabled: true
target: file
action: block
pattern: ^
path_pattern: ^(?!/tmp/__)(?![^\n]*/\.worktrees/)(?:[^\n]*/|\./)?delivery-records/decisions/
---

[方法] 拦用写文件工具写主仓库的 `delivery-records/decisions/`：决策记录住在功能工作区里，跟代码一起合并，主仓库禁写。

[方法] **正确路径**：写工作区路径 `<FEAT_WT>/delivery-records/decisions/<date>-<name>-decisions.md`（`<FEAT_WT>` 是 `/path/to/your-project/.worktrees/<分支名>`）；开发经理正在跑时攒到回执回来提交时一起写。
