---
name: E-git-theirs
enabled: true
target: command
action: block
pattern: <GIT>(?:checkout|restore|merge|rebase|cherry-pick|pull|revert)\b[^;&|\n]*\s(?:--(?:theirs|ours)\b|-X\s*['"]?(?:theirs|ours)\b|--strategy-option(?:=|\s+)['"]?(?:theirs|ours)\b)
---

[方法] 拦合并冲突用 `--theirs` / `--ours` / `-X theirs` / `-X ours` / `--strategy-option=theirs|ours` 整体接受一边：另一边的改动被静默丢掉。

[方法] **正确路径**：读两边 diff 逐段手工解冲突（用编辑工具改冲突块）；解完再核每个辅助函数的调用方与每句事实描述在合并后是否成立。
