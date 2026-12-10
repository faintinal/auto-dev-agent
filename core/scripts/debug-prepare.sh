#!/usr/bin/env bash
# debug-prepare.sh
# 清理残留 debug wt + 建新 debug wt（sparse-checkout 5 目录白名单）
# 在主仓库根执行 (当前目录在功能工作区里时报错 exit 2, 回主仓库根再跑)。
#
# Exit codes:
#   0 = 成功（stdout 输出 debug wt 绝对路径）
#   1 = git 层面错
#   2 = 当前目录不在主仓库根

set -euo pipefail

# shellcheck source=controlled-common.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/controlled-common.sh"
require_main_repo_cwd
REPO_ROOT=$(git rev-parse --show-toplevel)

# 清理残留 debug wt（强制：调查过程留下的复现脚本与临时文件一律丢弃）
DEBUG_WTS=$(git -C "$REPO_ROOT" worktree list | grep -o '\.worktrees/debug-[0-9]*' || true)
if [[ -n "$DEBUG_WTS" ]]; then
  echo "$DEBUG_WTS" | xargs -I{} git -C "$REPO_ROOT" worktree remove --force {}
fi

# 建新 wt
TS=$(date +%s)
DEBUG_WT="$REPO_ROOT/.worktrees/debug-${TS}"
git -C "$REPO_ROOT" worktree add --no-checkout -b "debug-${TS}" "$DEBUG_WT" HEAD
git -C "$DEBUG_WT" sparse-checkout init --cone
git -C "$DEBUG_WT" sparse-checkout set app tests tools trading_view infra
git -C "$DEBUG_WT" checkout

echo "$DEBUG_WT"
