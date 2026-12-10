---
name: E-ruff-global-ignore
enabled: true
target: file
action: block
pattern: (?:^|\n)[ \t]*(?:extend-)?ignore[ \t]*=[ \t]*\[(?:\s|#[^\n]*|["'](?:RUF001|RUF002|RUF003|PLC0415|TRY003|S608|PLR0402)["'][ \t]*,?)*["'](?!(?:RUF001|RUF002|RUF003|PLC0415|TRY003|S608|PLR0402)["'])
path_pattern: (?:^|/)\.?ruff\.toml$
---

[方法] 拦用写文件工具往 `ruff.toml` 的全局 `ignore` / `extend-ignore` 列表里加现有 7 个码（`RUF001` `RUF002` `RUF003` `PLC0415` `TRY003` `S608` `PLR0402`）之外的规则码：全局关规则会让全项目同类问题都不报。只看新写入内容里带列表头那一段，只改列表中间几行的编辑看不见。

[方法] **正确路径**：有意为之的例外先在对话里取得用户同意，再在 `[lint.per-file-ignores]` 下精确到文件写 `"<相对路径>" = ["<规则码>"]`；全局列表只减不增，删码时同步改本规则的码表。
