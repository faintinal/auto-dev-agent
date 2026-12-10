---
name: E-git-add-all-main
enabled: true
target: command
action: block
pattern: ^(?:\((?![^()]*\bgit\b[^()]*\badd\b)[^()]*\)|(?=\([^()]*\bgit\b[^()]*\badd\b|\([^)]*$)(?!\(\s*(?:cd|pushd)\s+['"]?[^\s;&|)'"]*\.worktrees/)\(|(?!(?:^|[;&|\n]|\b(?:then|do)\s)\s*(?:cd|pushd)\s+['"]?[^\s;&|)'"]*\.worktrees/)[^(])*?<CMD>git(?:\s+(?-i:-C)\s+['"]?(?:<PROJECT_ROOT>|\.)/?['"]?(?=\s)|\s+(?-i:-c)\s+[^\s;&|]+|\s+--no-pager|\s+--no-optional-locks)*\s+add(?=[^;&|\n]*?\s(?:(?-i:-[a-zA-Z]*[Au][a-zA-Z]*)|--all|--update|\.|:/)(?=\s|$|[;&|)]))(?:\s+(?:-[^\s;&|]+|\.|:/))*\s*(?=$|[;&|)\n]|\d?>|&>)
---

[方法] 拦在主仓库根（没有 `-C` 指到 `.worktrees/` 下、也没有先 `cd` 进 `.worktrees/`）执行 `git add -A` / `--all` / `-u` / `--update` / `.`：主仓库里常有别人的未提交改动，会被一起装进本次提交。

[方法] **正确路径**：

- [方法] 提交用 `bash agent-framework/scripts/safe-commit.sh <repo|wt> --files <逗号分隔的相对路径> -F <提交信息文件>`，只 add 声明的文件
- [方法] 全是本轮改动的功能工作区：`git -C <FEAT_WT> add -A`
