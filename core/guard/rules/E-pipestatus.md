---
name: E-pipestatus
enabled: true
target: command
action: block
scope: local
ignore: single-quoted
pattern: (?-i:\$\{?PIPESTATUS\b)
---

[事实] 拦本机命令里展开 `$PIPESTATUS` / `${PIPESTATUS[...]}`：本机 shell 是 zsh，它展开成空串，取到的退出码是假的。

[方法] **正确路径**：zsh 下取管道某一段退出码用 `$pipestatus[1]`（从 1 计）；要跨 shell 通用就不用管道取退出码，分两步写 `<命令> >/tmp/<名>.out 2>&1; echo "rc=$?"`，再读文件。
