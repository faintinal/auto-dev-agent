---
name: C-git-push
enabled: true
target: command
action: block
pattern: <GIT>push\b|<GIT>config\b[^;&|\n]*\balias\.\S+[\s=][^;&|\n]*\bpush\b|<CMD>git\s+(?:-\S+\s+)*-c\s*['"]?alias\.[^\s=]+=[^;&|\n]*\bpush\b
---

[红线] 拦 AI 执行 `git push`：含 git 全局选项、环境变量前缀、绝对路径、子 shell、`bash -c` / `eval`、`timeout` / `time` 前缀、`if` / `then` 里，以及用 `git config alias.*` 或 `git -c alias.*` 把别名指向 push。

[红线] **正确路径**：AI 不主动 push；部署走 项目受控部署流程，push 由 `deploy.sh` 内部执行（用户审批整个部署流程后才跑）。

[红线] 用 Python / Node 等脚本间接推送同样不做，由 C-python-bypass 拦。
