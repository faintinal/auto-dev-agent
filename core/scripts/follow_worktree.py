"""follow_worktree.follow(__file__): 检查脚本入口第一句调用。

命令行参数里有本仓库功能工作区的路径（工作区本身或其中的文件）、且本脚本是主仓库那份时，
改由该工作区里同一路径的那份执行（参数不变，退出码照传），让一批的检查用该批分支里的框架；
工作区里没有这份、本脚本已是工作区那份、或环境变量 FRAMEWORK_FOLLOWED 已设时照常往下跑；
工作区有这份却没检出 agent-framework/agents 或 lessons 时报错退出（退出码 1）。
与 controlled-common.sh 的 follow_worktree_framework 同一口径。
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

GIT = shutil.which("git") or "git"


def _git(cwd, *args):
    out = subprocess.run([GIT, "-C", str(cwd), *args], capture_output=True, text=True, check=False)
    return out.stdout.strip() if out.returncode == 0 else ""


def _common(path):
    return _git(path, "rev-parse", "--path-format=absolute", "--git-common-dir")


def _top(path):
    top = _git(path, "rev-parse", "--show-toplevel")
    return Path(top).resolve() if top else None


def follow(script):
    if os.environ.get("FRAMEWORK_FOLLOWED"):
        return
    here = Path(script).resolve()
    common = _common(here.parent)
    if not common:
        return
    main_root = Path(common).parent.resolve()
    if _top(here.parent) != main_root:
        return
    for arg in sys.argv[1:]:
        p = Path(arg)
        try:
            if not p.exists():
                continue
        except OSError:
            continue
        top = _top(p if p.is_dir() else p.parent)
        if top is None or top == main_root or _common(top) != common:
            continue
        target = top / here.relative_to(main_root)
        if not target.is_file():
            return
        if not (top / "agent-framework" / "agents").is_dir() or not (top / "lessons").is_dir():
            sys.exit(f"ERROR: {top} 只检出了部分框架, 跟随过去找不到角色定义与教训: "
                     f"git -C {top} sparse-checkout add agent-framework lessons 后重跑")
        env = {**os.environ, "FRAMEWORK_FOLLOWED": "1"}
        sys.exit(subprocess.run([sys.executable, str(target), *sys.argv[1:]], env=env, check=False).returncode)
