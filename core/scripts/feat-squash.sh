#!/usr/bin/env bash
# feat-squash.sh <feat_wt> <commit_msg>
# squash feat wt 所有 commit 到 main merge-base → 一句话 commit
# reset --soft 到 merge-base 再提交一次: 只改提交历史, 文件树不变; 要求 worktree 干净。
# squash 前核两项, 不满足不 squash:
#   分支落后 main: 报落后提交数与双方都改过的文件, 先 git -C <wt> rebase main、核对交集 (主干新增的配置与拓扑、本分支引用主干事实的注释) 后重跑门禁再 squash;
#   分支改了 requirements.txt: 依赖清单只在主仓库 main 上改, 从分支撤掉这处改动 (在 main 上另行提交) 后再 squash。
#
# Exit codes:
#   0 = 成功或已经是目标单提交
#   2 = 参数、路径或提交状态无效
#   3 = worktree 不干净
#   4 = squash 后校验失败
#   5 = 分支落后 main, 未 squash
#   6 = 分支改了 requirements.txt, 未 squash

set -euo pipefail

if [ "$#" -ne 2 ]; then
    echo "ERROR: usage: feat-squash.sh <feat_wt> <commit_msg>" >&2
    exit 2
fi

FEAT_WT="$1"
COMMIT_MSG="$2"

case "$FEAT_WT" in
    /*) ;;
    *)
        echo "ERROR: feat worktree 必须传绝对路径: $FEAT_WT" >&2
        exit 2
        ;;
esac

if [ ! -d "$FEAT_WT" ]; then
    echo "ERROR: feat worktree 不存在: $FEAT_WT" >&2
    exit 2
fi

FEAT_WT="$(cd "$FEAT_WT" && pwd -P)"
if ! git -C "$FEAT_WT" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    echo "ERROR: 不是 Git 工作区: $FEAT_WT" >&2
    exit 2
fi

if [ -n "$(git -C "$FEAT_WT" status --short)" ]; then
    echo "ERROR: squash 只处理已提交状态，worktree 当前不干净:" >&2
    git -C "$FEAT_WT" status --short >&2
    exit 3
fi

MAIN_BASE=$(git -C "$FEAT_WT" merge-base HEAD main) || {
    echo "ERROR: 取不到与 main 的合并基点（main 分支或仓库有问题）: $FEAT_WT" >&2
    exit 2
}
COMMIT_COUNT=$(git -C "$FEAT_WT" rev-list --count "$MAIN_BASE"..HEAD)

if [ "$COMMIT_COUNT" -eq 0 ]; then
    echo "ERROR: main 基线之上没有可 squash 的提交" >&2
    exit 2
fi

# shellcheck source=controlled-common.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/controlled-common.sh"
BEHIND=$(behind_main_line "$FEAT_WT" main)
if [ -n "$BEHIND" ]; then
    echo "ERROR: 未 squash: $BEHIND" >&2
    exit 5
fi
if git -C "$FEAT_WT" diff --name-only "$MAIN_BASE" HEAD -- requirements.txt | grep -q .; then
    echo "ERROR: 未 squash: 分支改了 requirements.txt; 依赖清单只在主仓库 main 上改, 从分支撤掉这处改动、在 main 上另行提交后再 squash" >&2
    exit 6
fi

if [ "$COMMIT_COUNT" -eq 1 ]; then
    CURRENT_MESSAGE=$(git -C "$FEAT_WT" log -1 --format=%s)
    if [ "$CURRENT_MESSAGE" = "$COMMIT_MSG" ]; then
        SQUASH_STATUS="ALREADY_SINGLE"
    else
        git -C "$FEAT_WT" commit --amend -m "$COMMIT_MSG"
        SQUASH_STATUS="AMENDED_SINGLE"
    fi
else
    git -C "$FEAT_WT" reset --soft "$MAIN_BASE"
    git -C "$FEAT_WT" commit -m "$COMMIT_MSG"
    SQUASH_STATUS="SQUASHED"
fi

FINAL_COUNT=$(git -C "$FEAT_WT" rev-list --count "$MAIN_BASE"..HEAD)
if [ "$FINAL_COUNT" -ne 1 ] || [ -n "$(git -C "$FEAT_WT" status --short)" ]; then
    echo "ERROR: squash 后校验失败：应为一个提交且 worktree 干净" >&2
    exit 4
fi

SHA=$(git -C "$FEAT_WT" rev-parse HEAD)
echo "SQUASH=$SQUASH_STATUS"
echo "SHA=$SHA"
echo "COMMIT_COUNT=$FINAL_COUNT"
echo "MESSAGE=$COMMIT_MSG"
