---
name: D-git-revert
enabled: true
target: command
action: block
pattern: <GIT>(?:checkout\b(?=[^;&|\n]*\s(?:--(?=\s|$)|\.(?=[\s/]|$)|-f\b|--force\b|-p\b|--patch\b))|checkout(?![^;&|\n]*\s-(?:[bB]|-orphan)\b)(?:\s+-\S+)*\s+[^\s;&|<>\-]\S*\s+(?!\d*[<>])[^\s;&|<>\-]|restore\b(?![^;&|\n]*\s(?-i:--staged|-S)\b)|restore\b(?=[^;&|\n]*\s(?-i:--worktree|-\w*W)\b)|switch\b(?=[^;&|\n]*\s(?:-f|--force|--discard-changes)\b)|reset\b(?=[^;&|\n]*\s--(?:hard|merge|keep)\b)|revert\b|stash\b(?!\s+(?:list|show)\b)|clean\b(?![^;&|\n]*\s(?-i:-\w*n|--dry-run)\b)|worktree\s+remove\b(?=[^;&|\n]*\s(?:-f|--force)\b)|branch\b(?=[^;&|\n]*\s(?:(?-i:-D)|--delete\s+--force|--force\s+--delete)(?=\s|$))|checkout(?![^;&|\n]*\s-(?:[bB]|-orphan)\b)(?:\s+-\S+)*\s+[^\s;&|<>\-]\S*\.(?:py|md|json|toml|txt|sh|html|css|js|mjs|yml|yaml|ini|cfg|sql|tsv|csv|pine)(?=\s|$|[;&|)]))
---

[红线] 未经用户同意不回退、不丢弃任何代码改动，以下命令一律被拦：

- [红线] 丢弃未提交改动：`git checkout -- <file>`、`git checkout .`、`git checkout <rev> <path>`、`git checkout <单个文件>`、`git worktree remove --force`、`git restore`（只取消暂存的 `--staged` 除外）、`git switch -f` / `--discard-changes`
- [红线] 硬回退：`git reset --hard` / `--merge` / `--keep`
- [红线] 撤销已提交：`git revert`
- [红线] 暂存或丢弃改动：`git stash`（`list` / `show` 除外）
- [红线] 强删未合并分支：`git branch -D`
- [红线] 删除未跟踪文件：`git clean`（`-n` 预演除外）
- [红线] 带 git 全局选项（`-C`、`--no-pager` 等）的同类命令同样拦

[红线] **正确路径**：回退由用户手动操作或在用户明确授权后执行；临时改文件再还原用 `cp` 备份还原。
