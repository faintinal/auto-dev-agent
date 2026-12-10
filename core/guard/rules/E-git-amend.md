---
name: E-git-amend
enabled: true
target: command
action: block
pattern: <GIT>commit\b[^;&|\n]*\s--amend\b
---

[方法] 拦 `git commit --amend`：改写已提交内容会让引用原提交号的交付记录、回执与决策记录失效。

[方法] **正确路径**：改已提交的内容用一笔新提交，走 `bash agent-framework/scripts/safe-commit.sh <repo|wt> --files <逗号分隔的相对路径> -F <提交信息文件>`。
