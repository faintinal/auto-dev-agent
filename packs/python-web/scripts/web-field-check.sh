#!/usr/bin/env bash
# web-field-check.sh <工作区绝对路径>
# 前后端字段名比对: 整目录跑一遍 tests/web (多进程、随机序、单条 30 秒超时), 用 web_field_capture.py 记下各数据接口在测试里
#   真实返回的字段, 再由 web_field_check.py 对已纳入页面的页面脚本读的字段逐个比对; 纳入哪些页面与脚本见 web_field_check.py 的 PAGES。
# 页面脚本读字段只认「点号加写死的字段名」一种写法 (standards_check.py 的 S18 管写法), 读了数据接口没返回的字段即报。
# standards-gate.sh 在受检文件有 app/web/ 下的文件时调用; 也可单独跑。
# 完整输出落 /tmp/web-field-check-<工作区目录名>-<YYYYMMDD-HHMMSS>-<进程号>.log, stdout 只出比对结果与日志路径。
#
# Exit codes:
#   0 = 已纳入页面的字段都对得上
#   2 = 参数错 / 网页测试没全绿 (比对不作数, 先修测试) / 一条接口返回都没收到
#   3 = 页面脚本读了数据接口没返回的字段, 或该页数据接口在网页测试里没被请求过

set -uo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../core/scripts" && pwd)/controlled-common.sh" && follow_worktree_framework "$@"

[[ $# -eq 1 ]] || { echo "usage: web-field-check.sh <工作区绝对路径>" >&2; exit 2; }
WT="$1"
[[ -d "${WT}/tests/web" ]] || { echo "ERROR: ${WT}/tests/web 不存在" >&2; exit 2; }
WT="$(cd "${WT}" && pwd)"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PY="$(project_python)" || exit 2
LOG="/tmp/web-field-check-$(basename "${WT}")-$(date +%Y%m%d-%H%M%S)-$$.log"
CAPTURE="$(mktemp -d "${TMPDIR:-/tmp}/web-field-capture.XXXXXX")" || { echo "ERROR: 建收集目录失败" >&2; exit 2; }
PYCACHE="$(mktemp -d "${TMPDIR:-/tmp}/web-field-pycache.XXXXXX")" || { echo "ERROR: 建字节码临时目录失败" >&2; exit 2; }
trap 'rm -rf "${CAPTURE}" "${PYCACHE}"' EXIT

(cd "${WT}" && WEB_FIELD_CAPTURE_DIR="${CAPTURE}" PYTHONPYCACHEPREFIX="${PYCACHE}" NUMBA_CACHE_DIR="${PYCACHE}" \
  PYTHONPATH="${SCRIPT_DIR}${PYTHONPATH:+:${PYTHONPATH}}" \
  "${PY}" -m pytest tests/web -q -p web_field_capture -p no:testmon --randomly-seed="$(pytest_randomly_seed "${WT}")" -n auto --timeout=30) >"${LOG}" 2>&1
RC=$?
if [[ "${RC}" -ne 0 ]]; then
  echo "ERROR: 网页测试没全绿 (pytest exit ${RC}), 字段比对不作数; 先修测试"
  echo "完整日志: ${LOG}"
  exit 2
fi
"${PY}" "${SCRIPT_DIR}/web_field_check.py" "${WT}" "${CAPTURE}" 2>&1 | tee -a "${LOG}"
RC=${PIPESTATUS[0]}
echo "完整日志: ${LOG}"
exit "${RC}"
