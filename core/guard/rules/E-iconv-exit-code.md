---
name: E-iconv-exit-code
enabled: true
target: command
action: block
scope: local
pattern: <CMD>iconv\b(?=[^;&|\n]*(?:-f\s*|--from-code[=\s])['"]?utf-?8\b)(?=[^;&|\n]*(?:-t\s*|--to-code[=\s])['"]?utf-?8\b)
---

[事实] 拦本机 `iconv -f UTF-8 -t UTF-8`：macOS 上它的退出码 1 跟文件编码无关，拿来判编码会误判。

[方法] **正确路径**：逐行判 `perl -ne 'utf8::decode(my $s = $_) or print "$.\n"' <文件>`（打出的是非 UTF-8 的行号），或 `file <文件>` 看编码。
