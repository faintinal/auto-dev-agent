---
name: E-checker-pipe
enabled: true
target: command
action: block
pattern: ^(?![\s\S]*<CMD>(?:set\s+(?:-[a-zA-Z]+\s+)*-[a-zA-Z]*o\s+pipefail|setopt\s+(?:[^\s;&|\n]+\s+)*pipefail)\b)[\s\S]*?(?<!\$)<CMD>(?:(?:bash|sh|zsh|python[\d.]*|uv\s+run(?:\s+-\S+)*(?:\s+python[\d.]*)?)(?:\s+-(?!m\s)\S+)*\s+(?:-m\s+)?(?:[^\s;&|()'"`<>]*/)?)?(?:[\w-]*(?:-gate|-check)\.sh|test-runner\.sh|handoff\.sh|[\w-]*check[\w-]*\.py|(?:pytest|py\.test)(?![^;&|\n]*\s(?:--collect-only|--co|--version|--help|-h|--fixtures|--markers|--setup-show|--setup-plan|--setup-only)(?=\s|$|[;&|)])))(?=\s|$|[;&|)])(?:'[^'\n]*'|"(?:[^"\\\n]|\\.)*"|[^;&|\n'"]|(?<=>)&|&(?=>))*\|(?!\|)
---

[方法] 拦检查器（门禁脚本 `*-gate.sh` / `*-check.sh`、`test-runner.sh`、`handoff.sh`、`check_*.py` 等检查脚本、`pytest`）在命令位置执行后直接接管道 `|`、同一条命令里没有 `set -o pipefail`：管道退出码只看最后一环，检查器自己失败也会被当成通过。

[方法] **正确路径**：

- [方法] 只想少看输出：`<检查器> >/tmp/<名>.log 2>&1; echo "rc=$?"`，再读日志文件
- [方法] 确实要接管道：命令开头先写 `set -o pipefail;`
- [方法] 门禁脚本本身只打摘要，直接跑、不接管道
- [方法] 引号内的竖线（如期望串里的 `float | None`）不算管道
