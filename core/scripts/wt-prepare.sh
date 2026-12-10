#!/usr/bin/env bash
# wt-prepare.sh <kind> <date_name>          kind = feat / fix (开发) 或 chore (框架维护、提炼教训)
# wt-prepare.sh --list-others   只列其他进行中的功能工作区，不建工作区（方案设计阶段用）
# chore 工作区完整检出、不建交付记录骨架, 前置只核主仓库干净 (不核主分支全绿与设计文档批次表)。
# feat / fix 工作区稀疏检出白名单: app tests mutations tools web-preview trading_view infra qc_backtest 与
# delivery-records/ 下 specs plans decisions reviews designs 五个子目录 (archive 与 business-knowledge 不在内)。
# 按模板建好交付记录 specs/<date_name>.md、验收清单 specs/<date_name>-acceptance.md、
# 决策记录 decisions/<date_name>-decisions.md 的骨架, 已存在不覆盖。
#
# 末尾列出其他进行中的功能工作区: 各自相对 main 改了哪些文件 (含未提交), 以及它的验收清单与决策记录,
# 设计与切批次前对着看有没有同一文件、对方是否已就同一处拍过板。
#
# 在主仓库根执行 (当前目录在功能工作区里时报错退出)。新建工作区前逐项核, 任一不满足就不建、逐项报出:
#   主仓库 git status 干净: 有未提交改动先照原样单独提交 (不管谁改的都可以提交);
#   主分支全绿: /tmp/coverage-gate-<主仓库目录名>.log 末行 GATE_RESULT 是 exit=0 mode=full、且晚于主分支最近一次改代码的提交
#     (app/ tests/ requirements.txt pytest.ini, 不含 .md); 不满足就先跑 bash agent-framework/scripts/coverage-gate.sh <主仓库路径>;
#   分支名写在已提交到 main 的设计文档批次表里 (delivery-records/designs/*.md 或 agent-framework/*-design.md 的「## 批次」节,
#     表里的 <开工日期> 这类占位按 YYYY-MM-DD 匹配): 找不到就先把批次与分支名写进设计文档、提交到 main 再建。
#
# Exit codes:
#   0 = 成功（stdout 输出 BRANCH= + FEAT_WT= + RECORD_PREFIX=；wt 已存在时幂等直接返回，不重复建）
#   2 = 参数错（kind 非 feat/fix/chore，或 date_name 不是 YYYY-MM-DD-<短名>）/ 当前目录不在主仓库根
#   3 = 建工作区的前置条件不满足（主仓库不干净 / 主分支没有晚于最近代码提交的全绿测试日志 / 分支名不在设计文档批次表）

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=controlled-common.sh
source "${SCRIPT_DIR}/controlled-common.sh"

LIST_ONLY=""
if [[ "${1:-}" == "--list-others" ]]; then
  LIST_ONLY=1
  set -- feat 0000-00-00-list-others
fi
KIND="${1:?usage: wt-prepare.sh <kind> <date_name> | wt-prepare.sh --list-others}"
DATE_NAME="${2:?usage: wt-prepare.sh <kind> <date_name> | wt-prepare.sh --list-others}"

case "$KIND" in
  feat|fix|chore) ;;
  *) echo "ERROR: kind must be feat, fix or chore, got: $KIND" >&2; exit 2 ;;
esac

# date_name 同时决定分支名和交付记录文件名前缀，两者必须完全一致：deploy 归档时
# 从分支名去掉 feat-/fix- 前缀推短名，再要求 delivery-records/ 下的文件都以该短名开头。
# 日期写成紧凑格式（20260901）会跟项目惯例的文件名（2026-09-01-xxx）对不上，归档整批拒绝，
# 那时分支已提交、squash 过，只能改分支名重来（2026-09-03 实测踩过）。
case "$DATE_NAME" in
  [0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]-?*) ;;
  *)
    echo "ERROR: date_name 必须是 YYYY-MM-DD-<短名>，收到: $DATE_NAME" >&2
    echo "       日期用带横线格式，跟 delivery-records/ 的文件命名惯例一致" >&2
    echo "       例：wt-prepare.sh feat 2026-09-01-live-sync-hardening" >&2
    exit 2
    ;;
esac

require_main_repo_cwd
REPO_ROOT=$(git rev-parse --show-toplevel)
BRANCH="${KIND}-${DATE_NAME}"
FEAT_WT="$REPO_ROOT/.worktrees/$BRANCH"

list_other_worktrees() {
  local wt base files n=0
  echo "=== 其他进行中的功能工作区 ==="
  while IFS= read -r wt; do
    [[ "$wt" == "$REPO_ROOT/.worktrees/"* && "$wt" != "$FEAT_WT" ]] || continue
    n=$((n + 1))
    base=$(git -C "$wt" merge-base main HEAD 2>/dev/null || true)
    echo "--- $wt"
    if [[ -n "$base" ]]; then
      files=$({ git -C "$wt" diff --name-only "$base"; git -C "$wt" ls-files -o --exclude-standard; } | LC_ALL=C sort -u)
      echo "  改动文件 $(printf '%s' "$files" | grep -c . || true) 个（列前 40 个）"
      printf '%s\n' "$files" | grep . | head -40 | sed 's/^/  改动 /' || true
    fi
    find "$wt/delivery-records/specs" "$wt/delivery-records/decisions" -maxdepth 1 -type f \( -name '*-acceptance.md' -o -name '*-decisions.md' \) 2>/dev/null | sed 's/^/  记录 /' || true
  done < <(git -C "$REPO_ROOT" worktree list --porcelain | sed -n 's/^worktree //p')
  [[ $n -gt 0 ]] || echo "  无"
}

if [[ -n "${LIST_ONLY}" ]]; then
  list_other_worktrees
  exit 0
fi

# 幂等：同名工作区已存在时直接复用，避免重复建报错
if [[ -d "$FEAT_WT" ]]; then
  echo "BRANCH=$BRANCH"
  echo "FEAT_WT=$FEAT_WT"
  echo "RECORD_PREFIX=$DATE_NAME"
  list_other_worktrees
  exit 0
fi

# 新建前核前置条件, 逐项列出不满足的, 一项不满足就不建
precheck_new_worktree() {
  local fails=() dirty log summary code_ts log_ts designs f pattern found=""
  dirty=$(git -C "$REPO_ROOT" status --porcelain)
  if [[ -n "$dirty" ]]; then
    fails+=("主仓库有未提交改动 (不管谁改的, 照原样单独提交一笔、说明写明代提交, 干净后再建工作区):")
    while IFS= read -r f; do fails+=("    $f"); done <<<"$dirty"
  fi

  if [[ "$KIND" == chore ]]; then
    if [[ ${#fails[@]} -gt 0 ]]; then
      echo "ERROR: 建工作区的前置条件不满足, 未建:" >&2
      printf '  %s\n' "${fails[@]}" >&2
      exit 3
    fi
    return 0
  fi

  log="/tmp/coverage-gate-$(basename "$REPO_ROOT").log"
  code_ts=$(git -C "$REPO_ROOT" log -1 --format=%ct main -- app tests requirements.txt pytest.ini ':(exclude,glob)**/*.md')
  if [[ ! -f "$log" ]]; then
    fails+=("没有主分支全量测试日志 $log: 先跑 bash $REPO_ROOT/agent-framework/scripts/coverage-gate.sh $REPO_ROOT")
  else
    summary=$(grep '^GATE_RESULT ' "$log" | tail -n 1 || true)
    log_ts=$(stat -f %m "$log" 2>/dev/null || stat -c %Y "$log")
    if [[ "$summary" != *" exit=0 mode=full "* ]]; then
      fails+=("主分支全量测试日志 $log 不是全量通过 (末行: ${summary:-无}): 先修绿再跑 coverage-gate.sh $REPO_ROOT")
    elif [[ -n "$code_ts" && "$log_ts" -lt "$code_ts" ]]; then
      fails+=("主分支全量测试日志 $log 早于主分支最近一次改代码的提交 $(git -C "$REPO_ROOT" log -1 --format=%h main -- app tests requirements.txt pytest.ini ':(exclude,glob)**/*.md'): 重跑 coverage-gate.sh $REPO_ROOT")
    fi
  fi

  designs=$(git -C "$REPO_ROOT" ls-files ':(glob)delivery-records/designs/*.md' ':(glob)agent-framework/*-design.md')
  while IFS= read -r f; do
    [[ -n "$f" ]] || continue
    while IFS= read -r pattern; do
      [[ -n "$pattern" ]] || continue
      if [[ "$BRANCH" =~ ^${pattern}$ ]]; then found="$f"; break; fi
    done < <(git -C "$REPO_ROOT" show "main:$f" | awk '/^## /{inb = ($0 ~ /^## 批次/); next} inb' \
      | grep -oE '`(feat|fix)-[^`]+`' | tr -d '`' \
      | sed -e 's/[.+]/\\&/g' -e 's/<[^>]*>/[0-9]{4}-[0-9]{2}-[0-9]{2}/g')
    [[ -n "$found" ]] && break
  done <<<"$designs"
  if [[ -z "$found" ]]; then
    fails+=("分支名 $BRANCH 不在任何已提交到 main 的设计文档「## 批次」表里: 先把批次与分支名写进设计文档 (delivery-records/designs/<name>-design.md), 提交到 main 再建")
  fi

  if [[ ${#fails[@]} -gt 0 ]]; then
    echo "ERROR: 建工作区的前置条件不满足, 未建:" >&2
    printf '  %s\n' "${fails[@]}" >&2
    exit 3
  fi
}
precheck_new_worktree

# 不拉远端：origin 只是备份镜像，远端从不领先本地，拉取只会引入网络依赖让建 wt 可能失败；多机同步由用户自己 pull
git -C "$REPO_ROOT" worktree add --no-checkout -b "$BRANCH" "$FEAT_WT" main
if [[ "$KIND" == chore ]]; then
  git -C "$FEAT_WT" checkout
  ln -sf "$REPO_ROOT/.venv" "$FEAT_WT/.venv"
  echo "BRANCH=$BRANCH"
  echo "FEAT_WT=$FEAT_WT"
  echo "RECORD_PREFIX=$DATE_NAME"
  list_other_worktrees
  exit 0
fi
git -C "$FEAT_WT" sparse-checkout init --cone
git -C "${FEAT_WT}" sparse-checkout set app tests mutations tools web-preview trading_view infra qc_backtest delivery-records/specs delivery-records/plans delivery-records/decisions delivery-records/reviews delivery-records/designs
git -C "$FEAT_WT" checkout

# git 不追踪空目录，main 上 delivery-records/specs、delivery-records/plans 当前为空导致 sparse-checkout 拉不出这两个目录，显式建出来供下游 agent 写文件
mkdir -p "$FEAT_WT/mutations" "$FEAT_WT/delivery-records/specs" "$FEAT_WT/delivery-records/plans" "$FEAT_WT/delivery-records/decisions" "$FEAT_WT/delivery-records/reviews" "$FEAT_WT/delivery-records/designs"

ln -sf "$REPO_ROOT/.venv" "$FEAT_WT/.venv"

# 交付记录、验收清单、决策记录的骨架按模板建好, 主线照骨架填; 已存在不覆盖
TPL="$REPO_ROOT/agent-framework/templates"
for PAIR in "$TPL/delivery-record.md:specs/${DATE_NAME}.md" "$TPL/acceptance.md:specs/${DATE_NAME}-acceptance.md" \
            "$REPO_ROOT/agent-framework/decision-tracking/_template.md:decisions/${DATE_NAME}-decisions.md"; do
  SRC="${PAIR%%:*}"
  DST="$FEAT_WT/delivery-records/${PAIR#*:}"
  [[ -e "$DST" ]] || sed "s/<RECORD_PREFIX>/${DATE_NAME}/g" "$SRC" >"$DST"
done

echo "BRANCH=$BRANCH"
echo "FEAT_WT=$FEAT_WT"
# 交付记录（spec / 验收清单 / decisions / reviews）的文件名必须以这个前缀开头，否则归档会整批拒绝
echo "RECORD_PREFIX=$DATE_NAME"
list_other_worktrees
