---
name: E-cd-worktree
enabled: true
target: command
action: block
pattern: ^\s*(?:cd|pushd)\s+['"]?[^\s;&|'"]*\.worktrees/[^\s;&|'"]*['"]?\s*;?\s*$
---

[方法] 拦整条命令只有 `cd <.worktrees/...>`：跨调用持久切目录，之后的命令会漂回主仓库跑成主分支的旧代码，假绿。

[方法] **正确路径**：

- [方法] 跑测试：`bash agent-framework/scripts/test-runner.sh <FEAT_WT>`；lint：`bash agent-framework/scripts/lint-gate.sh <FEAT_WT>`
- [方法] git：`git -C <FEAT_WT> <子命令>`
- [方法] 其他要在工作区内执行的命令：同一条命令里的子 shell `(cd <FEAT_WT> && <命令>)`
