---
name: E-zsh-expansion
enabled: true
target: command
action: block
scope: local
ignore: single-quoted
pattern: <CMD>echo(?:\s+-[neE]+)*\s+=|\$(?:[A-Za-z_][A-Za-z0-9_]*|[0-9]):[aAehlpqQrtux]|\$[A-Za-z_][A-Za-z0-9_]*[一-鿿　-〿＀-￯]
---

[事实] 拦本机 zsh 会特殊展开的三种写法（单引号内不算）：参数以 `=` 开头（`echo ===`、`echo -n ===` 报 `= not found`），变量名后紧跟冒号加字母（`"$B:app/x"` 被当成修饰符），变量名后紧跟中文或全角标点（`"$p："` 会被并进变量名）。

[方法] **正确路径**：分隔行写 `echo '---'`，要打等号就加引号；变量一律写 `${B}`。
