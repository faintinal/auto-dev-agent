---
name: E-stderr-swallow-echo
enabled: true
target: command
action: block
pattern: (?:^|\n)(?:'[^'\n]*'|"(?:[^"\\\n]|\\.)*"|\\.|[^'"\\\n])*?(?:(?:\b2|&)>\s*/dev/null|\d?>\s*/dev/null\s+2>&1)\s*\|\|\s*(?:echo|printf)\b
---

[方法] 拦 `2>/dev/null`、`&>/dev/null` 或 `>/dev/null 2>&1` 配 `|| echo` / `|| printf` 的组合：报错被吞掉，工具没跑起来和「没找到」打出同一句话，输出被当成结论时会误判。

[方法] **正确路径**：

- [方法] 去掉 `2>/dev/null`，让报错原样出来
- [方法] 要给「不存在」兜底文案：先正向判前提再分支，`if [ -e <路径> ]; then <命令>; else echo "不存在"; fi`
- [方法] 只想少看输出：`<命令> >/tmp/<名>.out 2>&1; echo "rc=$?"`，再读文件
