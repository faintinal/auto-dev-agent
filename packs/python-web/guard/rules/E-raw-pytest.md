---
name: E-raw-pytest
enabled: true
target: command
action: block
pattern: (?<!\$)<CMD>(?:(?:python[\d.]*|uv\s+run(?:\s+-\S+)*\s+python[\d.]*)(?:\s+-(?!m\s)\S+)*\s+-m\s*|uv\s+run(?:\s+-\S+)*\s+)?(?:[^\s;&|()'"`<>]*/)?(?:pytest|py\.test)(?=\s|$|[;&|)])(?![^;&|\n]*\s(?:--collect-only|--co|--version|--help|-h|--fixtures|--markers|--setup-show|--setup-plan|--setup-only)(?=\s|$|[;&|)]))
---

[方法] 拦在命令位置直接跑 `pytest` / `python -m pytest` / `uv run pytest`（`--collect-only`、`--version`、`--help` 这类不跑用例的，与 `tests/AGENTS.md` 规定看夹具收尾顺序用的 `--setup-show` 除外）：绕开随机序、单条超时、独立缓存目录与落盘日志，跑出来的结论不作数。

[方法] **正确路径**：`bash agent-framework/scripts/test-runner.sh <主仓库或工作区绝对路径> [单个测试路径]`，用法跑 `bash agent-framework/scripts/check-list.sh test-runner.sh` 看；结论只认它的退出码，完整输出在它末尾打印的日志路径里。
