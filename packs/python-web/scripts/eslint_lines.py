"""eslint_lines.py <eslint 的 JSON 输出> <工作区>: 由 lint-gate.sh 调用, 把 eslint 结果逐条转成
「<相对路径>:<行>:<列>: ESLINT-<规则> <说明>」, 与 ruff 的结果行同一格式, 打印到 stdout。
"""

import json
import os
import sys

with open(sys.argv[1], encoding="utf-8") as fh:
    results = json.load(fh)
for result in results:
    rel = os.path.relpath(result["filePath"], sys.argv[2])
    for msg in result["messages"]:
        rule = msg.get("ruleId") or "parse"
        print(f"{rel}:{msg.get('line', 0)}:{msg.get('column', 0)}: ESLINT-{rule} {msg['message']}")
