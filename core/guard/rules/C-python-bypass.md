---
name: C-python-bypass
enabled: true
target: command
action: block
pattern: <CMD>(?:python[\d.]*|pypy3?|node|nodejs|deno|bun|perl|ruby)\b(?=[\s\S]*?(?:subprocess|\bos\.(?:system|popen|exec\w*|spawn\w*)|Popen|child_process|exec(?:File)?Sync|spawnSync|\bsystem\s*\(|\bpty\.spawn))(?=[\s\S]*?(?:['"`\[,]\s*(?:rsync|scp|sftp)\b|['"`]git['"`]\s*,\s*(?:['"`][^'"`]*['"`]\s*,\s*)*['"`]push\b|['"`\s]git\s+(?:-\S+\s+)*push\b))
---

[红线] 拦用 Python / Node / Perl / Ruby 脚本间接执行文件传输（`rsync` / `scp` / `sftp`）或 `git push`：`subprocess`（含 `import subprocess as s`）、`os.system`、`child_process.execSync` 等，`-c` / `-e` 单行与 heredoc 多行脚本都算。

[红线] **正确路径**：

- [红线] 部署代码到服务器：项目受控部署流程；推送由部署脚本内部执行
- [红线] 拉服务器 db 到本地：项目受控数据同步脚本
- [红线] 一次性脚本单传：`项目受控上传脚本 <本地脚本名>`
