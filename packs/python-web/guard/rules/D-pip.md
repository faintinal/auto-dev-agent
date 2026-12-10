---
name: D-pip
enabled: true
target: command
action: block
pattern: <CMD>(?:pip[\d.]*|python[\d.]*(?:\s+-\S+)*\s+-m\s+pip)(?:\s+(?:-[^\s;&|]+(?:\s+(?!(?:install|uninstall|freeze|download|wheel)\b)(?:'[^']*'|"[^"]*"|[^\s;&|-][^\s;&|]*))?))*\s+(?:install|uninstall|freeze|download|wheel)\b|<CMD>python[\d.]*\b[\s\S]*?(?:subprocess|os\.system|os\.popen|Popen)[\s\S]*?['"]pip[\d.]*['"]?\s*,?\s*['"]?(?:install|uninstall)\b
---

[事实] 拦非 uv 的 pip 操作：`pip` / `pip3.11` 这类带版本号写法、`python -m pip`、Python 子进程调 pip。

[方法] **正确路径**：用 uv（`uv add <包>`、`uv pip sync --python .venv/bin/python requirements.txt`、`uv tool install <工具>`）；项目根 `AGENTS.md` 规定了依赖清单与同步方式的，按项目规定执行。
