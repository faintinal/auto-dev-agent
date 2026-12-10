#!/usr/bin/env bash
# check-list.sh [--families <all|none|PTSC组合>] <脚本名>...
# 列出框架脚本查什么、怎么用、退出码含义：打印每个脚本的头部说明（shell 取首行之后的注释块，Python 取模块 docstring）；
# 脚本名不带目录，在 agent-framework/scripts/ 与 agent-framework/skills/*/ 下找。
# standards-gate.sh 或 standards_check.py 另附检查项，默认 all 全量；none 只给违规提示；PTSC 组合保留任一匹配族的完整行。
# 缺少的类别按需用 --families all 查全；遇违规按检查器报错定位与修复。
# 改本脚本或 batch-dispatch.sh 的材料分配前后都跑 check-list-selftest.py。
#
# Exit codes:
#   0 = 全部列出
#   2 = 参数错或有脚本找不到
#   其他非零 = 底层脚本失败，原退出码传播

set -uo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/controlled-common.sh"
PY="$(project_python)" || exit 2

FAMILIES=all
NAMES=()
while [[ $# -gt 0 ]]; do
  case "${1}" in
    --families)
      [[ $# -ge 2 ]] || { echo "ERROR: --families 缺少规则族" >&2; exit 2; }
      FAMILIES="${2}"
      [[ "${FAMILIES}" == all || "${FAMILIES}" == none || "${FAMILIES}" =~ ^[PTSC]+$ ]] || {
        echo "ERROR: 规则族只接受 all、none 或 PTSC 组合" >&2; exit 2; }
      shift 2 ;;
    -*) echo "ERROR: 未知参数 ${1}" >&2; exit 2 ;;
    *) NAMES+=("${1}"); shift ;;
  esac
done
[[ ${#NAMES[@]} -gt 0 ]] || { echo "usage: check-list.sh [--families <all|none|PTSC组合>] <脚本名>..." >&2; exit 2; }

RC=0
for NAME in "${NAMES[@]}"; do
  FOUND=""
  for CAND in "${REPO}/agent-framework/scripts/${NAME}" "${REPO}"/agent-framework/skills/*/"${NAME}"; do
    [[ -f "${CAND}" ]] && { FOUND="${CAND}"; break; }
  done
  if [[ -z "${FOUND}" ]]; then
    echo "ERROR: 找不到脚本 ${NAME}" >&2
    RC=2
    continue
  fi
  echo "===== ${NAME} ====="
  case "${FOUND}" in
    *.py)
      "${PY}" -c 'import ast, sys; print(ast.get_docstring(ast.parse(open(sys.argv[1], encoding="utf-8").read())) or "")' "${FOUND}" || exit $? ;;
    *)
      awk 'NR == 1 && /^#!/ { next } /^#/ { sub(/^# ?/, ""); print; next } { exit }' "${FOUND}" || exit $? ;;
  esac
  case "${NAME}" in
    standards-gate.sh | standards_check.py)
      if [[ "${FAMILIES}" == none ]]; then
        echo "遇违规按检查器报错定位与修复；缺少类别时用 check-list.sh --families all standards-gate.sh 按需查全。"
      else
        RULES="$("${PY}" "${REPO}/agent-framework/scripts/standards_check.py" --list-rules)" || exit $?
        if [[ "${FAMILIES}" == all ]]; then
          echo "----- 全部检查项 -----"
          printf '%s\n' "${RULES}"
        else
          echo "----- 检查项 (${FAMILIES}) -----"
          printf '%s\n' "${RULES}" | "${PY}" -c 'import re, sys
families = set(sys.argv[1])
for line in sys.stdin:
    prefix = re.match(r"^(?:[PTSC][0-9]+\s+)+", line)
    if prefix and families.intersection(re.findall(r"([PTSC])[0-9]+", prefix[0])):
        print(line, end="")' "${FAMILIES}" || exit $?
        fi
      fi ;;
  esac
  echo
done
exit "${RC}"
