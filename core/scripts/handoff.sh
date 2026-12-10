#!/usr/bin/env bash
# handoff.sh <FEAT_WT> <1|3>
# handoff.sh 0 <设计文档绝对路径>   方案设计阶段收尾用，此时还没有工作区
# handoff.sh <FEAT_WT> 4            收尾阶段出口与部署前跑，只做检查、不出交接词
#
# 出骨架前先跑交接前检查，有一项不过就只打印不合规项、exit 3、不出交接词，按报错改完重跑：
#   阶段 0：check_records.py --design（不预写实现代码、设计五样各一节、业界做法一节有来源链接、网页版与设计文档一致）；设计文档已提交到 main 且没有未提交改动；
#           主仓库 git status 干净（先用 safe-commit.sh 提交设计文档，别的未提交改动先处理掉再交接）
#   阶段 1：check_acceptance.py <清单>；check_records.py <FEAT_WT> 1；已有决策记录时 check_decisions.py --wt <FEAT_WT> --stage 1
#   阶段 3：check_acceptance.py <清单> --wt <FEAT_WT>；check_records.py <FEAT_WT> <阶段>；
#           check_decisions.py --wt <FEAT_WT> --stage <阶段>；最终代码跑过全量检查（controlled-common.sh 的 gates_cover_code full）
#   阶段 4：check_records.py <FEAT_WT> 4
# 各检查项与改法见各脚本头部说明（check-list.sh check_records.py check_decisions.py check_acceptance.py）。
#
# 出阶段交接词的骨架：路径、分支、提交号这些从 git 和目录里查得到的部分直接填好，
# 判断产物（本批做什么、拍板过的判据、已接受的代价）留占位给主线补。
#
# 阶段号就是刚走完的那一段：0 方案设计 → 1 验收清单 → 3 实现与审核（检查项含原 2、3 两段）；4 收尾不给交接词。
# 阶段号 2 已并入 3: 实现与审核是一个阶段, 走完跑 3。
#
# 首行固定是 /zda、任务名、下一阶段与阶段文件绝对路径，新会话据此进入 zda 流程并按「任务名 第N阶段名称」起会话名；
# 任务名取交付记录首行标题去掉「交付记录」字样，取不到写占位让主线填。
# 整段已包在 ```text 围栏里，主线原样贴进回复即可——用户要的是一键复制转发到新会话。
# 工作区还有本批预览服务在跑时 WARN; 阶段 3 另数决策记录「未复核」与验收清单「待决策复核」, 不是 0 就 WARN 报条数。
#
# Exit codes:
#   0 = 交接前检查全过并出骨架（找不到的条目会在骨架里写「没找到」，不影响退出码）；阶段 4 = 检查全过
#   2 = 参数错 / 工作区不存在 / 不是 git 工作区
#   3 = 交接前检查没过，没出交接词
set -uo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/controlled-common.sh" && follow_worktree_framework "$@"

usage() { echo "usage: handoff.sh <FEAT_WT> <1|3|4> | handoff.sh 0 <设计文档绝对路径>" >&2; }
SCRIPTS="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPTS}/controlled-common.sh"
PY="$(project_python)" || exit 2
GATE_FAIL=0
gate() {  # gate <检查名> <命令...> —— 跑一项交接前检查, 不过就把输出转到 stderr 并记失败
  local name="$1" out rc
  shift
  out="$("$@" 2>&1)"
  rc=$?
  if [[ ${rc} -ne 0 ]]; then
    GATE_FAIL=1
    { echo "----- 交接前检查没过: ${name} (exit ${rc})"; printf '%s\n' "${out}"; } >&2
  fi
  return 0
}
gate_end() {
  if [[ ${GATE_FAIL} -ne 0 ]]; then
    echo "ERROR: 交接前检查没过，按上面的报错改完再跑 handoff.sh，没有出交接词" >&2
    exit 3
  fi
}

if [[ "${1:-}" == "0" ]]; then
  [[ $# -eq 2 ]] || { usage; exit 2; }
  DESIGN="$2"
  [[ -f "$DESIGN" ]] || { echo "ERROR: 设计文档不存在: $DESIGN" >&2; exit 2; }
  DESIGN="$(cd "$(dirname "$DESIGN")" && pwd)/$(basename "$DESIGN")"
  ROOT="$(git -C "$(dirname "$DESIGN")" rev-parse --show-toplevel 2>/dev/null)"
  [[ -n "$ROOT" ]] || { echo "ERROR: 设计文档不在 git 仓库里: $DESIGN" >&2; exit 2; }
  REL="${DESIGN#"$ROOT"/}"
  COMMIT="$(git -C "$ROOT" log -1 --format='%h' main -- "$REL" 2>/dev/null)"
  gate "设计文档格式" "${PY}" "${SCRIPTS}/check_records.py" --design "$DESIGN"
  if [[ -z "$COMMIT" ]]; then
    GATE_FAIL=1
    echo "----- 交接前检查没过: 设计文档还没提交到 main（用 safe-commit.sh 提交到 main 再交接）" >&2
  fi
  if [[ -n "$(git -C "$ROOT" status --porcelain -- "$REL")" ]]; then
    GATE_FAIL=1
    echo "----- 交接前检查没过: 设计文档有未提交改动（提交到 main 再交接）" >&2
  fi
  ROOT_DIRTY="$(git -C "$ROOT" status --porcelain | head -20)"
  if [[ -n "${ROOT_DIRTY}" ]]; then
    GATE_FAIL=1
    { echo "----- 交接前检查没过: 主仓库有未提交改动，提交或处理干净再切会话:"; printf '%s\n' "${ROOT_DIRTY}"; } >&2
  fi
  gate_end
  echo '```text'
  echo "/zda （主线填任务名，照设计文档批次表） 第 1 阶段（验收清单）：先读 $ROOT/agent-framework/skills/zda/phase-1-design.md，按它走"
  echo
  echo "设计文档 ${DESIGN}（main 上最近一次提交 ${COMMIT}）"
  echo "本批分支名 （主线填，照设计文档批次表）"
  echo
  echo "用户原话：（主线填，逐字照抄，交付记录第 1 段用）"
  echo "本批做什么：（主线填）"
  echo "本批不做什么：（主线填）"
  echo "用户拍板过、下一段不许再改的判据：（主线填）"
  echo '```'
  exit 0
fi

[[ $# -eq 2 ]] || { usage; exit 2; }
WT="$1"; STAGE="$2"
[[ -d "$WT" ]] || { echo "ERROR: 工作区不存在: $WT" >&2; exit 2; }
WT="$(cd "$WT" && pwd)"
git -C "$WT" rev-parse --git-dir >/dev/null 2>&1 || { echo "ERROR: 不是 git 工作区: $WT" >&2; exit 2; }
case "$STAGE" in 1|3|4) ;; 2) echo "ERROR: 实现与审核是一个阶段, 走完跑 handoff.sh <FEAT_WT> 3" >&2; exit 2 ;; *) echo "ERROR: 阶段号只能是 0 / 1 / 3 / 4" >&2; exit 2 ;; esac

BRANCH="$(git -C "$WT" branch --show-current)"
# 主仓库根——交接词末行必须给绝对路径：工作区稀疏检出不含 agent-framework，只有主仓库读得到
ROOT="$(git -C "$WT" worktree list --porcelain | sed -n '1s/^worktree //p')"
[[ -n "$ROOT" ]] || { echo "ERROR: 找不到主仓库根" >&2; exit 2; }
DIRTY="$(git -C "$WT" status --porcelain | head -1)"
CLEAN="工作区干净"
[[ -n "$DIRTY" ]] && CLEAN="**工作区有未提交改动，先处理掉**"
PREVIEWS="$(ps -ax -o pid=,command= | grep 'web-preview/run.py' | grep -v grep | grep -F -- "--root ${WT}/" || true)"
if [[ -n "${PREVIEWS}" ]]; then
  echo "WARN: 本批还有预览服务在跑，交接前先停掉（见 agent-framework/rules/frontend-standards.md 的预览启动规则）:" >&2
  printf '%s\n' "${PREVIEWS}" | cut -c1-200 >&2
fi

SPECS="$WT/delivery-records/specs"
pick() {  # pick <glob> —— 取唯一命中；多个或没有都如实说
  local hits n
  hits="$(ls -1 $1 2>/dev/null)"
  n="$(printf '%s' "$hits" | grep -c . || true)"
  if [[ "$n" == "1" ]]; then printf '%s' "$hits"
  elif [[ "$n" == "0" ]]; then printf '（没找到，主线填）'
  else printf '（命中 %s 个，主线挑一个）：%s' "$n" "$(printf '%s' "$hits" | tr '\n' ' ')"
  fi
}
ACC="$(pick "$SPECS/*-acceptance.md")"
case "$BRANCH" in
  feat-*|fix-*) REC="$(pick "$SPECS/${BRANCH#*-}.md")" ;;
  *) REC="（无法从分支定位，主线填）" ;;
esac
DEC="$(pick "$WT/delivery-records/decisions/*.md")"
TASK="（主线填任务名）"
if [[ -f "${REC}" ]]; then
  TITLE="$(head -n 1 "${REC}" | sed -e 's/^#[[:space:]]*//' -e 's/^交付记录[：:][[:space:]]*//' -e 's/[[:space:]]*交付记录$//' -e 's/：/ /g')"
  [[ -n "${TITLE}" ]] && TASK="${TITLE}"
fi
if [[ -f "${ACC}" ]]; then
  case "$STAGE" in
    1) gate "验收清单格式" "${PY}" "${SCRIPTS}/check_acceptance.py" "${ACC}" ;;
    3) gate "验收清单格式与本批改动" "${PY}" "${SCRIPTS}/check_acceptance.py" "${ACC}" --wt "$WT" ;;
  esac
elif [[ "$STAGE" != "4" ]]; then
  GATE_FAIL=1
  echo "----- 交接前检查没过: 找不到唯一一份验收清单: ${ACC}" >&2
fi
gate "交付文档" "${PY}" "${SCRIPTS}/check_records.py" "$WT" "$STAGE"
case "$STAGE" in
  1) if compgen -G "$WT/delivery-records/decisions/*.md" >/dev/null; then
       gate "决策记录" "${PY}" "${SCRIPTS}/check_decisions.py" --wt "$WT" --stage 1
     fi ;;
  3) gate "决策记录" "${PY}" "${SCRIPTS}/check_decisions.py" --wt "$WT" --stage "$STAGE"
       gate "最终代码跑过全量检查" gates_cover_code "$WT" full ;;
esac
gate_end
if [[ "$STAGE" == "4" ]]; then
  echo "[handoff] 收尾出口检查全过（阶段 4 不出交接词）"
  exit 0
fi

MUT="$(ls -t "$WT"/.dispatch/mutations/*.spec 2>/dev/null | head -1)"
[[ -n "$MUT" ]] || MUT="（没找到，主线填）"

case "$STAGE" in
  1) NEXT_NO=2; NEXT_NAME=实现与审核; NEXT_FILE=phase-2-build-review.md ;;
  3) NEXT_NO=3; NEXT_NAME=收尾; NEXT_FILE=phase-3-wrapup.md ;;
esac

echo '```text'
echo "/zda ${TASK} 第 ${NEXT_NO} 阶段（${NEXT_NAME}）：先读 $ROOT/agent-framework/skills/zda/${NEXT_FILE}，按它走"
echo
echo "工作区 $WT"
echo "分支 ${BRANCH}，$CLEAN"
echo

case "$STAGE" in
1)
  echo "验收清单 $ACC"
  echo "交付记录 ${REC}（下一段填第 6 段）"
  echo "设计文档 （主线填路径）"
  echo
  echo "本批做什么：（主线填）"
  echo "本批不做什么：（主线填）"
  echo "用户拍板过、下一段不许再改的判据：（主线填）"
  echo "已接受的代价：（主线填形态、触发面、后果、由谁在什么时候关掉；没有就写「无」）"
  ;;
3)
  SQUASH=$(git -C "$WT" rev-list --reverse main..HEAD 2>/dev/null | head -n 1)
  if [[ -n "$SQUASH" ]]; then
    echo "squash 后的代码提交 $(git -C "$WT" log -1 --format='%h %s' "$SQUASH")"
    echo "其后的记录提交："
    git -C "$WT" log --reverse --format='  %h %s' "$SQUASH..HEAD" | grep . || echo "  无"
  else
    echo "squash 后的代码提交 （查不到，主线填）"
  fi
  echo
  echo "决策记录 $DEC"
  echo "验收清单 $ACC"
  echo "交付记录 $REC"
  PENDING_DEC=0
  PENDING_ACC=0
  [[ -f "$DEC" ]] && PENDING_DEC=$(grep -cE '^[[:space:]]*-[[:space:]]+(修复|接受|等待|维持|不改|关闭)[^`]*\[[^]`]*未复核\]' "$DEC" || true)
  [[ -f "$ACC" ]] && PENDING_ACC=$(grep -c '待决策复核' "$ACC" || true)
  if [[ "$PENDING_DEC" != "0" || "$PENDING_ACC" != "0" ]]; then
    echo "WARN: 决策记录还有 ${PENDING_DEC} 条未复核、验收清单还有 ${PENDING_ACC} 条待决策复核，第 11 步出口判据要求本阶段改完再交接" >&2
  fi
  echo
  echo "还要用户拍板、本段没拍完的：（主线填；没有就写「无」）"
  ;;
esac
echo '```'
