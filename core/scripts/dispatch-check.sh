#!/usr/bin/env bash
# dispatch-check.sh <FEAT_WT> --files <逗号分隔的相对路径> [--expect <字面串>]... [--expect-in <文件> <字面串>]... [--frozen <逗号分隔的相对路径>]
#                   [--coords <coder 报告>]... [--head <派发时的提交号>]
#
# 机械核对 agent 的完成报告与工作区实际改动，三件事：
#   1. 实际改动是否超出指派范围（并发写同一 wt 时互相覆盖靠这条抓）
#   2. 指派的文件是否真的动了
#   3. --expect 给的字面串是否真的出现在指派文件里 (任一份即算命中); --expect-in 只在给定那份文件里找,
#      多个文件共有的串 (同一句引用、同一句配日志) 用它绑定到具体文件
# 给了 --frozen 时再核第四件: 这些文件相对 HEAD 有没有任何改动 (未暂存 / 已暂存 / 未跟踪新建 /
# 删除都算), 逐个打印 FROZEN_CHANGED=<路径>, 都没动打印 FROZEN_CHANGED=0。
# 这一项的范围是 HEAD, 不是下面的本轮范围。
# 给了 --coords 时核第五件: coder 报告「机制坐标」节每行「关键行: <相对路径>:<行号>  <原文>」的原文逐字在工作区
# 那一行里 (首尾空白与包住原文的反引号不计; 写成 <路径>:<行号> / :<行号> 的逐处核; 每组 coder 收回时就跑, 后几组改同一文件会让行号漂移), 逐条打印 COORD=HIT / COORD=MISS, 末尾 COORD_TOTAL= COORD_MISS=;
# 报告缺「机制坐标」节也记一条 MISS; 同目录 coder-packet.md 的任务类型不是 A / B 的报告跳过 (与 check_report.py 同口径)。MISS 时按报告里的文件:行打开那一行, 把原文改成逐字照抄或改对行号。
# 给了 --head 时核第六件: 当前 HEAD 还是派发时那笔, 变了打印 HEAD_MOVED=<派发时>..<当前> 与新增提交
# (执行者不做 git 写操作, 提交归开发经理或主线)。
#
# 核对范围是**本轮**改动：工作区相对暂存区的差异加未跟踪文件。实现者不提交，
# 交回来的东西就在工作区里。
#
# 一个批次要跑实现、审、修好几轮，**必须有轮次边界这个范围才成立**：
#   主线每轮验收后提交一笔（feat-squash.sh 本来就按"把多个提交压成一个"设计），
#   之后未提交的就精确等于当前轮。
# 退路是每轮 `git add -A` 只暂存不提交，本脚本同样识别；但 feat-squash.sh 要求
# 工作区干净、而 git status 把已暂存也算不干净，所以收口前仍得先提交。
# 两种边界都没有时，前几轮的文件会被算进本轮报成越界——这不是脚本能补的，
# 没记录过的轮次边界事后还原不出来。
#
# stdout 只出摘要与 diffstat，不打印 diff 全文；要看 diff 由主线单独跑。
# 开头打印本脚本的判据版本; 参数校验过后的全部输出另存 /tmp/dispatch-check-<wt 目录名>.log (最新一份) 并每次归档
# /tmp/dispatch-check-<wt 目录名>-<YYYYMMDD-HHMMSS>.log, 日志末行 GATE_RESULT 记退出码与模式 (带 --coords 的 coords,
# 否则 landing, 即开发经理的落地自检), stdout 末尾打印两个路径; dispatch-manager.sh --fill-facts 从归档取落地自检那一行。
# 要看整个批次至今的全部改动用 git status，本脚本不管那个范围。
#
# 路径不支持含空格。变异清单库 mutations/ 由 mutation-check.sh 维护, 不算进本轮改动;
# --files 里列了 mutations/ 下的路径也直接略过, 提交清单可原样传进来; --expect-in 绑到 mutations/ 下的文件时直接在那份文件里找。
# --expect / --expect-in 的串含换行时 exit 2: 一条只核一行。
# 另打印 STAGED=<暂存区相对 HEAD 有改动的路径数> 与清单: 执行者不碰暂存区, 本轮没人标过边界时应为 0。
# 摘要行 CLAIMED= CHANGED= UNEXPECTED=(越界) UNTOUCHED=(指派了没动), 给了 --expect 时另有 EXPECT_MISS=;
# 被 git 忽略的文件 (如 .dispatch/ 下的审查报告) 不算改动, 列进 --files 必报 UNTOUCHED。
#
# Exit codes:
#   0 = 声明与实际一致
#   2 = 参数错 / 不是 git 工作区
#   3 = 有越界文件 / 有指派了却没动的文件 / 有 --expect 串没命中 / 有 --frozen 文件被改 / 有 --coords 原文对不上 / HEAD 变了

set -uo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/controlled-common.sh" && follow_worktree_framework "$@"

usage() {
  echo "usage: dispatch-check.sh <FEAT_WT> --files <逗号分隔的相对路径> [--expect <字面串>]... [--expect-in <文件> <字面串>]... [--frozen <逗号分隔的相对路径>] [--coords <coder 报告>]... [--head <提交号>]" >&2
}

[[ $# -ge 3 ]] || { usage; exit 2; }
FEAT_WT="$1"
shift

[[ -d "$FEAT_WT" ]] || { echo "ERROR: wt not exist: $FEAT_WT" >&2; exit 2; }
FEAT_WT="$(cd "$FEAT_WT" && pwd)"
git -C "$FEAT_WT" rev-parse --git-common-dir >/dev/null 2>&1 || {
  echo "ERROR: not a git worktree: $FEAT_WT" >&2; exit 2; }

CLAIMED_RAW=""
FROZEN_RAW=""
COORD_REPORTS=""
HEAD_AT_DISPATCH=""
EXPECTS_FILE="$(mktemp)"
trap 'rm -f "$EXPECTS_FILE"' EXIT

while [[ $# -gt 0 ]]; do
  case "$1" in
    --files)
      [[ $# -ge 2 ]] || { usage; exit 2; }
      CLAIMED_RAW="$2"
      shift 2
      ;;
    --expect)
      [[ $# -ge 2 ]] || { usage; exit 2; }
      [[ "$2" != *$'\n'* ]] || { echo "ERROR: --expect 一条只传单行原文, 多行拆成几条" >&2; exit 2; }
      printf '\037%s\n' "$2" >>"$EXPECTS_FILE"
      shift 2
      ;;
    --expect-in)
      [[ $# -ge 3 ]] || { usage; exit 2; }
      [[ "$3" != *$'\n'* ]] || { echo "ERROR: --expect-in 一条只传单行原文, 多行拆成几条" >&2; exit 2; }
      printf '%s\037%s\n' "${2#./}" "$3" >>"$EXPECTS_FILE"
      shift 3
      ;;
    --frozen)
      [[ $# -ge 2 ]] || { usage; exit 2; }
      FROZEN_RAW="${FROZEN_RAW},${2}"
      shift 2
      ;;
    --coords)
      [[ $# -ge 2 ]] || { usage; exit 2; }
      [[ -f "$2" ]] || { echo "ERROR: --coords 报告不存在: $2" >&2; exit 2; }
      COORD_REPORTS="${COORD_REPORTS}${2}"$'\n'
      shift 2
      ;;
    --head)
      [[ $# -ge 2 ]] || { usage; exit 2; }
      HEAD_AT_DISPATCH="$2"
      shift 2
      ;;
    *)
      echo "ERROR: 未知参数: $1" >&2
      usage
      exit 2
      ;;
  esac
done

[[ -n "$CLAIMED_RAW" ]] || { echo "ERROR: --files 必填" >&2; usage; exit 2; }

CLAIMED_FILE="$(mktemp)"
CHANGED_FILE="$(mktemp)"
trap 'rm -f "$EXPECTS_FILE" "$CLAIMED_FILE" "$CHANGED_FILE"' EXIT

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=controlled-common.sh
source "${SCRIPT_DIR}/controlled-common.sh"
WT_NAME="$(basename "$FEAT_WT")"
LOG="/tmp/dispatch-check-${WT_NAME}.log"
RUN_TS="$(date +%Y%m%d-%H%M%S)"
ARCHIVE_LOG="/tmp/dispatch-check-${WT_NAME}-${RUN_TS}.log"
[[ -e "${ARCHIVE_LOG}" ]] && ARCHIVE_LOG="/tmp/dispatch-check-${WT_NAME}-${RUN_TS}-$$.log"
CHECK_MODE=landing
[[ -n "${COORD_REPORTS}" ]] && CHECK_MODE=coords
exec 3>&1 >"${LOG}"
finish_log() {
  local rc=$?
  rm -f "$EXPECTS_FILE" "$CLAIMED_FILE" "$CHANGED_FILE"
  cat "${LOG}" >&3
  gate_result_line "$FEAT_WT" "$rc" "$CHECK_MODE" >>"${LOG}"
  cp "${LOG}" "${ARCHIVE_LOG}" || echo "WARN: 归档日志失败: ${ARCHIVE_LOG}" >&2
  echo "完整日志: ${LOG}" >&3
  echo "本次归档: ${ARCHIVE_LOG}" >&3
  exit "${rc}"
}
trap finish_log EXIT
report_criteria_version "${SCRIPT_DIR}/dispatch-check.sh"

# 逗号分隔转逐行，顺带去掉 ./ 前缀，好跟 git status 的输出对齐
printf '%s' "$CLAIMED_RAW" | tr ',' '\n' | sed -e 's#^\./##' -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//' \
  | grep -v -e '^$' -e '^mutations/' | LC_ALL=C sort -u >"$CLAIMED_FILE"

# 本轮改动 = 工作区相对暂存区的差异 + 未跟踪文件。
# 不用 git status 的全部未提交改动：一个批次要跑实现、审、修好几轮而全程不提交，
# 那样算会把前几轮的文件全报成本轮越界。
# 主线每轮验收后 git add -A 标记边界，未暂存的就精确等于当前轮；
# 一次都没暂存时暂存区与 HEAD 相同，结果跟原来一致。
{
  git -C "$FEAT_WT" diff --name-only
  git -C "$FEAT_WT" ls-files --others --exclude-standard
} | grep -v -e '^$' -e '^mutations/' | LC_ALL=C sort -u >"$CHANGED_FILE"

N_CLAIMED=$(wc -l <"$CLAIMED_FILE" | tr -d ' ')
N_CHANGED=$(wc -l <"$CHANGED_FILE" | tr -d ' ')

UNEXPECTED=$(LC_ALL=C comm -13 "$CLAIMED_FILE" "$CHANGED_FILE")
UNTOUCHED=$(LC_ALL=C comm -23 "$CLAIMED_FILE" "$CHANGED_FILE")

N_UNEXPECTED=$(printf '%s' "$UNEXPECTED" | grep -c . || true)
N_UNTOUCHED=$(printf '%s' "$UNTOUCHED" | grep -c . || true)

echo "=== 指派与实际 ==="
echo "CLAIMED=$N_CLAIMED CHANGED=$N_CHANGED UNEXPECTED=$N_UNEXPECTED UNTOUCHED=$N_UNTOUCHED"
if [[ "$N_UNEXPECTED" -gt 0 ]]; then
  echo "--- 越界改动（不在指派范围） ---"
  printf '%s\n' "$UNEXPECTED"
  if git -C "$FEAT_WT" diff --cached --quiet; then
    echo "--- 未检测到轮次边界，上面的越界清单不可信 ---"
    echo "暂存区与 HEAD 相同，说明还没有任何一轮 git add -A 或提交标记过边界，上面的越界文件很可能混入了前几轮的改动，不是本轮真的越界。"
    echo "先去标记边界：本轮验收通过后执行 git add -A（或提交一笔），再重新跑本脚本看这份报告。"
    echo "这一步脚本自己补不了——没记录过的轮次边界事后还原不出来。"
  fi
fi
if [[ "$N_UNTOUCHED" -gt 0 ]]; then
  echo "--- 指派了但没动 ---"
  printf '%s\n' "$UNTOUCHED"
fi
STAGED_LIST=$(git -C "$FEAT_WT" diff --cached --name-only)
N_STAGED=$(printf '%s' "$STAGED_LIST" | grep -c . || true)
echo "STAGED=$N_STAGED"
if [[ "$N_STAGED" -gt 0 ]]; then
  echo "--- 暂存区相对 HEAD 有改动（执行者不碰暂存区；不是主线标的轮次边界就查是谁动的） ---"
  printf '%s\n' "$STAGED_LIST"
fi

N_EXPECT=$(grep -c . "$EXPECTS_FILE" || true)
N_MISS=0
if [[ "$N_EXPECT" -gt 0 ]]; then
  echo "=== 字面串核对（只在指派文件里找） ==="
  while IFS=$'\037' read -r only needle; do
    [[ -z "$needle" ]] && continue
    hit=0
    if [[ "$only" == mutations/* ]]; then
      [[ -f "$FEAT_WT/$only" ]] && grep -Fq -- "$needle" "$FEAT_WT/$only" && hit=1
    fi
    [[ "$hit" -eq 0 ]] && while IFS= read -r rel; do
      [[ -z "$only" || "$rel" == "$only" ]] || continue
      [[ -f "$FEAT_WT/$rel" ]] || continue
      if grep -Fq -- "$needle" "$FEAT_WT/$rel"; then
        hit=1
        break
      fi
    done <"$CLAIMED_FILE"
    label="$needle"
    [[ -n "$only" ]] && label="${only}: ${needle}"
    if [[ "$hit" -eq 1 ]]; then
      echo "EXPECT=HIT $label"
    else
      echo "EXPECT=MISS $label"
      N_MISS=$((N_MISS + 1))
    fi
  done <"$EXPECTS_FILE"
  echo "EXPECT_TOTAL=$N_EXPECT EXPECT_MISS=$N_MISS"
fi

# 相对 HEAD 有任何改动即返回 0
frozen_changed() {
  local rel="$1"
  if git -C "${FEAT_WT}" cat-file -e "HEAD:${rel}" 2>/dev/null; then
    git -C "${FEAT_WT}" diff --quiet HEAD -- "${rel}" || return 0
    git -C "${FEAT_WT}" diff --cached --quiet -- "${rel}" || return 0
    [[ -n "$(git -C "${FEAT_WT}" ls-files --others --exclude-standard -- "${rel}")" ]] && return 0
    return 1
  fi
  [[ -e "${FEAT_WT}/${rel}" || -L "${FEAT_WT}/${rel}" ]] && return 0
  [[ -n "$(git -C "${FEAT_WT}" ls-files -- "${rel}")" ]] && return 0
  return 1
}

N_FROZEN_CHANGED=0
if [[ -n "${FROZEN_RAW}" ]]; then
  echo "=== 冻结文件核对 (相对 HEAD) ==="
  while IFS= read -r rel; do
    if frozen_changed "${rel}"; then
      echo "FROZEN_CHANGED=${rel}"
      N_FROZEN_CHANGED=$((N_FROZEN_CHANGED + 1))
    fi
  done < <(printf '%s' "${FROZEN_RAW}" | tr ',' '\n' | sed -e 's#^[[:space:]]*##' -e 's#[[:space:]]*$##' -e 's#^\./##' \
    | grep -v '^$' | LC_ALL=C sort -u)
  if [[ "${N_FROZEN_CHANGED}" -eq 0 ]]; then
    echo "FROZEN_CHANGED=0"
  else
    echo "工单写明不许动的文件被改了, 见 agent-framework/agents/dev-manager.md 的 禁止"
  fi
fi

N_COORD_MISS=0
if [[ -n "${COORD_REPORTS}" ]]; then
  echo "=== 机制坐标核对 (关键行原文对工作区那一行) ==="
  N_COORD=0
  while IFS= read -r report; do
    [[ -n "${report}" ]] || continue
    if ! grep -qE '^[-*[:space:]]*任务类型[[:space:]]*[:：][[:space:]]*[AB]' "$(dirname "${report}")/coder-packet.md" 2>/dev/null; then
      echo "COORD=SKIP ${report}: 派发包任务类型不是 A / B, 不要求「机制坐标」节"
      continue
    fi
    if ! grep -qF '机制坐标' "${report}"; then
      echo "COORD=MISS ${report}: 报告缺「机制坐标」节 (没有适用对象也写一节「不适用」)"
      N_COORD_MISS=$((N_COORD_MISS + 1))
      continue
    fi
    while IFS=$'\t' read -r rel lineno text; do
      [[ -n "${rel}" ]] || continue
      extra="$(printf '%s' "${text}" | sed -n -E 's#^((/[[:space:]]*:[0-9]+[[:space:]]*)+).*#\1#p' | grep -oE '[0-9]+' | tr '\n' ' ')"
      text="$(printf '%s' "${text}" | sed -E -e 's#^(/[[:space:]]*:[0-9]+[[:space:]]*)+##' -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//' -e 's/^`(.*)`$/\1/')"
      for n in ${lineno} ${extra}; do
        N_COORD=$((N_COORD + 1))
        actual=""
        [[ -f "${FEAT_WT}/${rel}" ]] && actual="$(sed -n "${n}p" "${FEAT_WT}/${rel}")"
        if [[ -n "${text}" && "${actual}" == *"${text}"* ]]; then
          echo "COORD=HIT ${rel}:${n}"
        else
          echo "COORD=MISS ${rel}:${n}  报告写「${text}」, 工作区这一行是「$(printf '%s' "${actual}" | sed 's/^[[:space:]]*//')」"
          N_COORD_MISS=$((N_COORD_MISS + 1))
        fi
      done
    done < <(sed -n -E 's/^[[:space:]]*关键行(:|：)[[:space:]]*([^[:space:]]+):([0-9]+)[[:space:]]+(.*)$/\2	\3	\4/p' "${report}")
  done <<< "${COORD_REPORTS}"
  echo "COORD_TOTAL=${N_COORD} COORD_MISS=${N_COORD_MISS}"
fi

HEAD_MOVED=0
if [[ -n "${HEAD_AT_DISPATCH}" ]]; then
  echo "=== HEAD 核对 (执行者不提交) ==="
  OLD_HEAD="$(git -C "${FEAT_WT}" rev-parse --verify --quiet "${HEAD_AT_DISPATCH}^{commit}")" \
    || { echo "ERROR: --head 给的提交号不存在: ${HEAD_AT_DISPATCH}" >&2; exit 2; }
  NOW_HEAD="$(git -C "${FEAT_WT}" rev-parse HEAD)"
  if [[ "${OLD_HEAD}" == "${NOW_HEAD}" ]]; then
    echo "HEAD_MOVED=0"
  else
    HEAD_MOVED=1
    echo "HEAD_MOVED=${OLD_HEAD:0:8}..${NOW_HEAD:0:8}"
    git -C "${FEAT_WT}" log --oneline "${OLD_HEAD}..${NOW_HEAD}" 2>/dev/null | head -n 20
    echo "派发之后多了提交: 执行者不做 git 写操作, 查是谁提交的, 写进回执「需要主线判的」"
  fi
fi

echo "=== diffstat（本轮，不含未跟踪文件） ==="
git -C "$FEAT_WT" diff --stat || true

if [[ "$N_UNEXPECTED" -gt 0 || "$N_UNTOUCHED" -gt 0 || "$N_MISS" -gt 0 || "${N_FROZEN_CHANGED}" -gt 0 || "${N_COORD_MISS}" -gt 0 || "${HEAD_MOVED}" -gt 0 ]]; then
  FROZEN_NOTE=""
  [[ -n "${FROZEN_RAW}" ]] && FROZEN_NOTE=" / 冻结被改 ${N_FROZEN_CHANGED}"
  [[ -n "${COORD_REPORTS}" ]] && FROZEN_NOTE="${FROZEN_NOTE} / 坐标对不上 ${N_COORD_MISS}"
  [[ -n "${HEAD_AT_DISPATCH}" ]] && FROZEN_NOTE="${FROZEN_NOTE} / HEAD 变了 ${HEAD_MOVED}"
  echo "结论：声明与实际不一致（越界 $N_UNEXPECTED / 没动 $N_UNTOUCHED / 串没命中 ${N_MISS}${FROZEN_NOTE}）→ 读 diff 再定"
  exit 3
fi
echo "结论：声明与实际一致"
exit 0
