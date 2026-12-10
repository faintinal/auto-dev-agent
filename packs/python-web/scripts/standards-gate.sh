#!/usr/bin/env bash
# standards-gate.sh <FEAT_WT> [compare_branch]
# standards-gate.sh <FEAT_WT> --files <comma-separated relative paths>
# 代码和测试规范门禁：查 ruff 查不到的项目约定。与 lint-gate.sh 同一思路——
# 考核本次改动文件中的全部问题, 包括存量问题。
# --files: 盘点入口, 不比 merge-base, 对给定文件整份考核, 全部问题全量列出, 末尾按类给总数。
# 完整输出落盘 /tmp/standards-gate-<wt basename>.log (最新一份, 收尾时整份换入, --files 盘点不换入; 运行中写本次那份, 并发运行互不读到对方写了一半的输出), 每次另存
# /tmp/standards-gate-<wt basename>-<YYYYMMDD-HHMMSS>-<进程号>.log; stdout 只出摘要, 末尾打印两个路径。日志末行 GATE_RESULT 记退出码、模式与代码树。
# 开跑先打印判据版本 (standards-gate.sh、standards_check.py、accepted_debt.py 的提交号与有无未提交改动); 「判据可作出口: 否」时本次结论不作出口判断。
# 摘要截断, 日志归档与 --files 盘点的口径见 agent-framework/rules/ops-manual.md 的 门禁执行与诊断。
#
# 判据正文见 agent-framework/rules/testing-standards.md 与 coding-standards.md。
# --files 里已删的路径跳过并逐个打印。
# 框架目录 agent-framework/ 不在考核范围: 两种模式都跳过并列出跳过数, 不计入退出码。
# 受检文件有 app/web/ 下的文件时另跑 web-field-check.sh (前后端字段名比对): 它 exit 3 本门禁也 exit 3, 不走已知代价登记;
#   它 exit 2 (网页测试没全绿等) 本门禁 exit 2。
#
# Exit codes:
#   0 = 改动文件无阻断项（可能有提示类）, 或剩余阻断项全部是验收清单已知代价登记的旧账（accepted_debt.py 逐文件逐类核对, 仅比 merge-base 模式）
#   2 = 参数错 / 门禁自身无法判定
#   3 = 改动文件存在阻断项

set -euo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../core/scripts" && pwd)/controlled-common.sh" && follow_worktree_framework "$@"

usage() {
  echo "usage: standards-gate.sh <FEAT_WT> [compare_branch]" >&2
  echo "       standards-gate.sh <FEAT_WT> --files <comma-separated relative paths>" >&2
  echo "口径见 agent-framework/rules/ops-manual.md 的 门禁执行与诊断" >&2
  exit 2
}

[[ $# -ge 1 ]] || usage
FEAT_WT="$1"
FILES_ARG=""
if [[ "${2:-}" == "--files" ]]; then
  [[ $# -eq 3 && -n "${3}" ]] || usage
  FILES_ARG="${3}"
fi
COMPARE_BRANCH="${2:-main}"

[[ -d "$FEAT_WT" ]] || { echo "ERROR: wt not exist: $FEAT_WT" >&2; exit 2; }
FEAT_WT="$(cd "$FEAT_WT" && pwd)"
git -C "$FEAT_WT" rev-parse --git-common-dir >/dev/null 2>&1 || {
  echo "ERROR: not a git worktree: $FEAT_WT" >&2; exit 2; }

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CORE_SCRIPTS_DIR="$(cd "${SCRIPT_DIR}/../../../core/scripts" && pwd)"
PYTHON_BIN="$(project_python "${FEAT_WT}")" || exit 2
[[ -x "$PYTHON_BIN" ]] || { echo "ERROR: python not found: $PYTHON_BIN" >&2; exit 2; }
# shellcheck source=controlled-common.sh
source "${CORE_SCRIPTS_DIR}/controlled-common.sh"
GATE_MODE="diff"
[[ -z "${FILES_ARG}" ]] || GATE_MODE=files

WT_NAME=$(basename "$FEAT_WT")
LATEST_LOG="/tmp/standards-gate-${WT_NAME}.log"
RUN_TS=$(date +%Y%m%d-%H%M%S)
ARCHIVE_LOG="/tmp/standards-gate-${WT_NAME}-${RUN_TS}-$$.log"
LOG="${ARCHIVE_LOG}"

archive_log() {
  local rc=$?
  gate_result_line "$FEAT_WT" "$rc" "$GATE_MODE" >>"${LOG}"
  if [[ "${GATE_MODE}" == files ]]; then
    echo "--files 盘点不换入最新一份日志 ${LATEST_LOG} (派发与交接只认 diff 模式)"
  else
    { cp "${LOG}" "${LATEST_LOG}.$$" && mv -f "${LATEST_LOG}.$$" "${LATEST_LOG}"; } \
      || echo "WARN: 更新最新一份日志失败: ${LATEST_LOG}" >&2
    echo "完整日志: ${LATEST_LOG}"
  fi
  echo "本次归档: ${ARCHIVE_LOG}"
}

if [[ -n "${FILES_ARG}" ]]; then
  echo "[standards-gate] wt=$WT_NAME mode=files"
  KEPT=""
  while IFS= read -r rel; do
    [[ -n "${rel}" ]] || continue
    if [[ -e "${FEAT_WT}/${rel}" ]]; then
      KEPT="${KEPT:+${KEPT},}${rel}"
    else
      echo "[standards-gate] 跳过已删路径: ${rel}"
    fi
  done < <(printf '%s\n' "${FILES_ARG}" | tr ',' '\n')
  [[ -n "${KEPT}" ]] || { echo "ERROR: --files 给的路径都不存在" >&2; exit 2; }
  FILES_ARG="${KEPT}"
  CHECK_ARGS=("$FEAT_WT" --files "${FILES_ARG}")
else
  echo "[standards-gate] wt=$WT_NAME base=$COMPARE_BRANCH"
  CHECK_ARGS=("$FEAT_WT" "$COMPARE_BRANCH")
fi

: >"${LOG}"
trap archive_log EXIT
CRITERIA_VERSION="$(report_criteria_version "${SCRIPT_DIR}/standards-gate.sh" "${SCRIPT_DIR}/standards_check.py" "${CORE_SCRIPTS_DIR}/accepted_debt.py")"
printf '%s\n' "$CRITERIA_VERSION"
set +e
"$PYTHON_BIN" "$SCRIPT_DIR/standards_check.py" "${CHECK_ARGS[@]}" >"$LOG" 2>&1
CHECK_EXIT=$?
set -e

# 检查器坏掉时报通过比没有检查更危险：只认它自己定义的三个退出码，其余一律当无法判定
case "$CHECK_EXIT" in
  0|3) ;;
  2)   echo "ERROR: 门禁无法判定，见下方原文" >&2; cat "$LOG" >&2; exit 2 ;;
  *)   echo "ERROR: 检查器异常退出（exit=${CHECK_EXIT}），门禁无法判定" >&2
       tail -n 20 "$LOG" >&2; exit 2 ;;
esac

# 全量明细标记之后的部分只留在日志里
awk '$0 == "===== 全量明细 =====" { exit } { print }' "$LOG"
printf '%s\n' "$CRITERIA_VERSION" >>"$LOG"

if [[ -n "${FILES_ARG}" ]]; then
  WEB_TOUCHED="$(printf '%s\n' "${FILES_ARG}" | tr ',' '\n' | grep -c '^app/web/' || true)"
else
  WEB_BASE="$(git -C "$FEAT_WT" merge-base "$COMPARE_BRANCH" HEAD)"
  WEB_TOUCHED="$({ git -C "$FEAT_WT" diff --name-only "$WEB_BASE" -- app/web; git -C "$FEAT_WT" ls-files --others --exclude-standard -- app/web; } | grep -c . || true)"
fi
FIELD_EXIT=0
if [[ "${WEB_TOUCHED:-0}" -gt 0 ]]; then
  set +e
  FIELD_OUT="$(bash "$SCRIPT_DIR/web-field-check.sh" "$FEAT_WT" 2>&1)"
  FIELD_EXIT=$?
  set -e
  { echo "===== 前后端字段名比对 (web-field-check.sh exit ${FIELD_EXIT}) ====="; printf '%s\n' "$FIELD_OUT"; } | tee -a "$LOG"
  case "$FIELD_EXIT" in
    0|3) ;;
    *) echo "ERROR: 前后端字段名比对无法判定（exit=${FIELD_EXIT}），门禁无法判定" >&2; exit 2 ;;
  esac
fi

if [[ "$CHECK_EXIT" -eq 3 && -z "${FILES_ARG}" ]]; then
  set +e
  DEBT_OUT=$("$PYTHON_BIN" "$CORE_SCRIPTS_DIR/accepted_debt.py" "$FEAT_WT" standards "$LOG" 2>&1)
  DEBT_EXIT=$?
  set -e
  printf '%s\n' "$DEBT_OUT"
  case "$DEBT_EXIT" in
    0) [[ "$FIELD_EXIT" -eq 0 ]] || exit 3; echo "结果: 通过（剩余阻断项全部是验收清单已知代价登记的旧账）"; exit 0 ;;
    3) ;;
    *) echo "ERROR: 已知代价登记核对失败（exit=${DEBT_EXIT}），门禁无法判定" >&2; exit 2 ;;
  esac
fi
[[ "$FIELD_EXIT" -eq 0 ]] || exit 3
exit "$CHECK_EXIT"
