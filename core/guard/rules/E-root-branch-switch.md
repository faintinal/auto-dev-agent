---
name: E-root-branch-switch
enabled: true
target: command
action: block
pattern: ^(?:\((?![^()]*\bgit\b[^()]*\b(?:switch|checkout)\b)[^()]*\)|(?=\([^()]*\bgit\b[^()]*\b(?:switch|checkout)\b|\([^)]*$)(?!\(\s*(?:cd|pushd)\s+['"]?[^\s;&|)'"]*\.worktrees/)\(|(?!(?:^|[;&|\n]|\b(?:then|do)\s)\s*(?:cd|pushd)\s+['"]?[^\s;&|)'"]*\.worktrees/)[^(])*?<CMD>git(?:\s+(?-i:-C)\s+['"]?(?:<PROJECT_ROOT>|\.)/?['"]?(?=\s)|\s+(?-i:-c)\s+[^\s;&|]+|\s+--no-pager|\s+--no-optional-locks)*\s+(?:switch|checkout)\b(?![^;&|\n]*\s--(?=\s|$))(?![^;&|\n]*\s(?:-[a-zA-Z]*(?-i:[bBcC])\b|--(?:orphan|create|force-create)\b))(?!(?:\s+(?:-q|--quiet))*\s+main(?=\s|$|[;&|)]))(?=(?:\s+-\S+)*\s+(?:[^\s;&|<>-]|-(?=\s|$|[;&|)])))
---

[方法] 拦在主仓库根（没有 `-C` 指到 `.worktrees/` 下、也没有先 `cd` 进 `.worktrees/`）用 `git switch` / `git checkout` 切到 main 以外的已有分支或提交：根工作区永远保持在 main，功能工作区与门禁都按它读主分支。新建分支的写法（`checkout -b` / `switch -c`）放行。

[方法] **正确路径**：

- [方法] 开发新需求：`bash agent-framework/scripts/wt-prepare.sh` 建 `.worktrees/` 下的功能工作区
- [方法] 看别的分支或提交的内容：`git show <分支>:<路径>`、`git diff main..<分支>`，不切分支
- [方法] 在功能工作区里切换：`git -C <FEAT_WT> switch <分支>`
- [方法] 本意是丢弃某个文件的改动（`git checkout <文件>`）：同样不做，回退由用户操作，临时改动用 `cp` 备份还原
