"""doc_commands_check.py [文件...]

文档里写的命令必须过得了拦截规则：取规则、角色定义、技能说明、各级 AGENTS.md 与业务说明里
bash / sh / shell / zsh 代码块的每条命令，交给拦截执行器（~/.agent-framework/guard/guard.py，加载全局与本项目规则）判定，
会被拦下的报出「文件:行 规则名」，改成被拦时提示里的正确写法。拦截规则目录与归档目录不扫；传了文件就只查这些。
由 scaffold-check.sh 调用。

exit 0 = 没有会被拦的命令；2 = 找不到拦截执行器；3 = 有会被拦的命令
"""
import importlib.util
import os
import re
import shutil
import subprocess
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
GIT = shutil.which("git")
GUARD = os.path.expanduser("~/.agent-framework/guard/guard.py")
FENCE = re.compile(r"^\s*```\s*(bash|sh|shell|zsh)\s*$")
FENCE_END = re.compile(r"^\s*```\s*$")
SCAN = (":(glob)**/AGENTS.md", ":(glob)agent-framework/rules/*.md", ":(glob)agent-framework/agents/*.md",
        ":(glob)agent-framework/skills/**/*.md", ":(glob)business-knowledge/*.md")
SKIP = ("agent-framework/guard/", "/archive/", ".worktrees/")


def load_guard():
    spec = importlib.util.spec_from_file_location("guard", GUARD)
    module = importlib.util.module_from_spec(spec)
    sys.modules["guard"] = module
    spec.loader.exec_module(module)
    return module


def doc_files():
    out = subprocess.run([GIT, "-C", REPO, "ls-files", "--", *SCAN], capture_output=True, text=True, check=True)
    return [f for f in out.stdout.splitlines() if not any(s in f for s in SKIP)]


def commands(path):
    cmds, inside, buf, start = [], False, "", 0
    with open(path if os.path.isabs(path) else os.path.join(REPO, path), encoding="utf-8") as fh:
        for lineno, line in enumerate(fh, 1):
            text = line.rstrip("\n")
            if not inside:
                inside = bool(FENCE.match(text))
                continue
            if FENCE_END.match(text):
                inside = False
                continue
            stripped = text.strip()
            if not buf and (not stripped or stripped.startswith("#")):
                continue
            if not buf:
                start = lineno
            buf += (" " if buf else "") + stripped.removesuffix("\\")
            if not stripped.endswith("\\"):
                cmds.append((start, buf))
                buf = ""
    return cmds


def main():
    if not os.path.isfile(GUARD):
        print(f"ERROR: 找不到拦截执行器 {GUARD}", file=sys.stderr)
        return 2
    guard = load_guard()
    rules = guard.load_rules({"cwd": REPO})
    fails = []
    for path in sys.argv[1:] or doc_files():
        for lineno, cmd in commands(path):
            payload = {"tool_name": "bash", "tool_input": {"command": cmd}, "cwd": REPO}
            blocked = [rule.name for rule in guard.evaluate(payload, rules) if rule.action == "block"]
            if blocked:
                fails.append(f"{path}:{lineno} 文档里的命令会被拦截规则 {', '.join(blocked)} 拦下，改成被拦时提示里的正确写法: {cmd[:80]}")
    for line in fails:
        print(line)
    return 3 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
