---
name: E-curly-quotes
enabled: true
target: file
action: block
pattern: [“”‘’]
path_pattern: \.py$
---

[事实] 拦写入 `.py` 的新内容里含中文弯引号（`“` `”` `‘` `’`），会导致 SyntaxError；Edit 只看替换后的新内容。

[方法] **正确路径**：把新内容里的弯引号改成直引号 `"` `'` 后重试。
