#!/usr/bin/env bash
# debug-cleanup.sh <debug_wt>
# 删 debug wt + 删对应分支——fix spec 现已落在正式 feat wt 里，debug 分支留不住任何有价值的东西，
# 不顺手删会随每次 bug 调查在仓库里累积陈旧分支。
# 强制删：wt 内的改动与新增文件（复现脚本、探针、临时报告）一律丢弃，调查结论由主线拷进交付记录
# 在主仓库根执行 (当前目录在功能工作区里时报错 exit 2, 回主仓库根再跑)。
#
# Exit codes:
#   0 = 成功（分支若因未合并 commit 删不掉会打警告但仍算成功——wt 清理是本脚本的硬要求，残留分支不该卡住整条流程）
#   2 = 参数错 / wt 不存在 / 当前目录不在主仓库根

set -euo pipefail

if [[ $# -lt 1 ]]; then
  echo "usage: debug-cleanup.sh <debug_wt>" >&2
  exit 2
fi
DEBUG_WT="$1"

# shellcheck source=controlled-common.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/controlled-common.sh"
require_main_repo_cwd
REPO_ROOT=$(git rev-parse --show-toplevel)

[[ -d "$DEBUG_WT" ]] || { echo "ERROR: debug wt not exist: $DEBUG_WT" >&2; exit 2; }

# debug-prepare.sh 建 wt 时目录名和分支名同名，basename 是纯字符串运算，不依赖目录还存不存在
DEBUG_BRANCH=$(basename "$DEBUG_WT")

git -C "$REPO_ROOT" worktree remove --force "$DEBUG_WT"

# 用 -d 不用 -D：debug 分支设计上只是调查过程，理应没有需要保留的 commit；
# 但万一调查中间意外落了未合并的 commit，宁可留着让用户自己确认后删，不能在自动化脚本里静默丢弃
if ! git -C "$REPO_ROOT" branch -d "$DEBUG_BRANCH"; then
    echo "WARNING: branch '$DEBUG_BRANCH' has unmerged commits, kept as-is." >&2
    echo "  Inspect with: git log $DEBUG_BRANCH" >&2
    echo "  If confirmed safe to discard, delete manually: git branch -D $DEBUG_BRANCH" >&2
fi
