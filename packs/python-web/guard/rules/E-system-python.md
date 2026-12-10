---
name: E-system-python
enabled: true
target: command
action: block
pattern: <CMD>(?<!\.venv/bin/)python(?:3(?:\.\d+)?)?(?:\s+(?:-[WX]\s+\S+|-(?![cm](?:\s|$))[A-Za-z]+))*\s+(?:-m\s+(?:app|tests|tools)\.|(?:-m\s+[^\s;&|]+\s+)?['"]?(?![^\s'";&|]*\.agent-framework/)(?:[^\s'";&|]*/)?(?:agent-framework|app|tests|tools)/[^\s'";&|]*\.py\b)
---

[方法] 拦用系统自带的 `python` / `python3`（含 `/usr/bin/python3`）跑本项目的 `agent-framework/`、`app/`、`tests/`、`tools/` 下的 `.py` 或 `-m app|tests|tools.*`：系统那份版本旧、没有项目依赖，跑出来的结果与项目解释器不一致。全局拦截执行器 `~/.agent-framework/` 下的脚本不管。

[方法] **正确路径**：用主仓库的项目解释器 `<主仓库绝对路径>/.venv/bin/python <脚本> [参数]`，在功能工作区里也用主仓库那份；框架 shell 脚本里取解释器用 `agent-framework/scripts/controlled-common.sh` 的 `project_python`。
