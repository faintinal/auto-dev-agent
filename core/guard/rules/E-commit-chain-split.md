---
name: E-commit-chain-split
enabled: true
target: command
action: block
pattern: <GIT>add\b(?:[^;&|\n]|(?<=>)&|&(?=>))*(?=[;\r\n])(?:(?:;|\r?\n)[ \t]*(?:_+|#[^\n]*)?)*(?=[;\r\n])<GIT>commit\b|<CMD>(?:(?:bash|sh|zsh)(?:\s+-(?!c\b)\S+)*\s+|(?:python[\d.]*|uv\s+run(?:\s+-\S+)*(?:\s+python[\d.]*)?)(?:\s+-(?!c\b|m\b)\S+)*\s+)?(?:[^\s;&|()'"`<>]*/)?(?:check_(?:decisions|acceptance|records|findings|receipt|review_receipt|report)\.py|standards_check\.py|(?:lint|coverage|standards)-gate\.sh|(?:dispatch|lessons|scaffold|mutation)-check\.sh|test-runner\.sh|web-field-check\.sh|handoff\.sh)\b(?:[^;&|\n]|(?<=>)&|&(?=>))*(?=[;\r\n])(?:(?:;|\r?\n)[ \t]*(?:_+|#[^\n]*)?)*(?=[;\r\n])(?:<CMD>(?:(?:bash|sh|zsh)(?:\s+-\S+)*\s+)?(?:[^\s;&|()'"`<>]*/)?safe-commit\.sh\b|<GIT>commit\b)
---

[方法] 拦 `git add` 或检查/门禁脚本（`check_*.py`、`standards_check.py`、`*-gate.sh`、`*-check.sh`、`test-runner.sh`、`web-field-check.sh`、`handoff.sh`）之后用 `;` 或换行接 `git commit` / `safe-commit.sh`：前置步骤失败时提交仍会照常执行，把未预期或不合规内容提交进仓库。

[方法] **正确路径**：用 `&&` 串联（前置步骤退出码为 0 才提交），或分两条命令先确认退出码为 0 再跑 `bash agent-framework/scripts/safe-commit.sh <repo|wt> --files <逗号分隔的相对路径> -F <提交信息文件>`。
