#!/usr/bin/env bash
# test-runner.sh <wt> <test_path>
# 跑 pytest，完整输出落盘本次独立的 /tmp/test-runner-<wt basename>-<YYYYMMDD-HHMMSS>-<pid>.log，stdout 只输出结果摘要
# 结束时复制一份到 /tmp/test-runner-<wt basename>.log 作最新一份; 同一工作区并发几组各写各的, stdout 末尾打印两个路径。
# 日志口径见 agent-framework/rules/ops-manual.md 的 门禁执行与诊断。
# pytest exit code 原样透传。带随机序 (沿用上次的种子, 由脚本读一次以整数传入) 与单条 30 秒超时;
# 字节码与 Numba 缓存 (PYTHONPYCACHEPREFIX、NUMBA_CACHE_DIR) 指到本次新建的临时目录, 运行期间允许写入 (不继承 PYTHONDONTWRITEBYTECODE), 入口探针子进程沿用这一份。
# 测试路径是单个文件或单条用例时单进程跑。是目录时多进程并行跑 (-n auto), 并按改动挑测试: 用 pytest-testmon 只跑执行过本工作区改动代码的用例
#   (记录在 <wt>/.testmondata, 已在忽略清单里; 没有记录时整跑建记录, 上次失败的总会重跑), 目录下的入口测试 test_*__entrypoints.py 另外整跑一段;
#   与 main 的分叉点以来, 测试目录对应的业务包 (tests/<包>/ 对应 app/<包>/) 或 app/ 根下改了非 Python 文件 (模板、页面脚本、配置,
#   说明文档 .md 不算) 时不挑, 整目录跑。stdout 的「挑测试」行写明本次走哪种。
#   全量 (tests/ 或工作区根) 不收, 全量只由 coverage-gate.sh 跑。
#
# Exit codes:
#   0 = pytest 全绿
#   非 0 = pytest 有 fail / error，或收集、运行异常（详情看 /tmp 日志）
#   2 = 参数错 (没给测试路径、给的是全量、一次给了多个测试路径) / wt 不存在

set -uo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../core/scripts" && pwd)/controlled-common.sh" && follow_worktree_framework "$@"

if [[ $# -lt 2 ]]; then
  echo "usage: test-runner.sh <wt> <test_path>  (单个测试文件或目录; 全量用 coverage-gate.sh)" >&2
  exit 2
fi
if [[ $# -gt 2 ]]; then
  echo "ERROR: 一次只收一个测试路径, 收到 $(( $# - 1 )) 个; 多个文件逐个跑, 或传它们共同的目录" >&2
  exit 2
fi
if [[ "${2:-}" == *" "* ]]; then
  echo "ERROR: 测试路径含空格: ${2}; 多半是几个路径拼进了一个变量 (zsh 不按空格拆), 逐个传" >&2
  exit 2
fi
WT="$1"
TEST_PATH="$2"

[[ -d "$WT" ]] || { echo "ERROR: wt not exist: $WT" >&2; exit 2; }
WT="$(cd "$WT" && pwd)"

if [[ ! -d "$WT/.venv" ]]; then
  MAIN_GIT_DIR=$(cd "$WT" && git rev-parse --git-common-dir 2>/dev/null || true)
  if [[ -n "$MAIN_GIT_DIR" ]]; then
    MAIN_ROOT=$(dirname "$MAIN_GIT_DIR")
    [[ -d "$MAIN_ROOT/.venv" ]] && ln -sf "$MAIN_ROOT/.venv" "$WT/.venv"
  fi
fi

WT_NAME=$(basename "$WT")
RUN_TS=$(date +%Y%m%d-%H%M%S)
if [[ -n "${TEST_RUNNER_LOG:-}" ]]; then
  LOG="${TEST_RUNNER_LOG}"
  LATEST_LOG=""
else
  LOG="/tmp/test-runner-${WT_NAME}-${RUN_TS}-$$.log"
  LATEST_LOG="/tmp/test-runner-${WT_NAME}.log"
fi
finish_log() {
  echo "完整输出: ${LOG}"
  [[ -n "${LATEST_LOG}" ]] || return 0
  cp "${LOG}" "${LATEST_LOG}" || echo "WARN: 复制最新一份失败: ${LATEST_LOG}" >&2
  echo "最新一份: ${LATEST_LOG}"
}

cd "$WT" || { echo "ERROR: cd failed: $WT" >&2; exit 2; }
SELECT_NOTE=""
if [[ -d "${TEST_PATH}" ]]; then
  TEST_DIR_ABS="$(cd "${TEST_PATH}" && pwd -P)"
  if [[ "${TEST_DIR_ABS}" == "$(pwd -P)" || "${TEST_DIR_ABS}" == "$(pwd -P)/tests" ]]; then
    echo "ERROR: ${TEST_PATH} 是全量; 全量只由 coverage-gate.sh 跑 (bash agent-framework/scripts/coverage-gate.sh <wt>), 这里只收单个测试文件或子目录" >&2
    exit 2
  fi
  BASE_REF="$(git merge-base main HEAD)" || { echo "ERROR: 取不到与 main 的分叉点, 判不了改动范围" >&2; exit 2; }
  TEST_PKG="${TEST_DIR_ABS#"$(pwd -P)/tests/"}"
  TEST_PKG="${TEST_PKG%%/*}"
  NON_PY="$({ git -c core.quotePath=false diff --name-only "${BASE_REF}" -- app; git -c core.quotePath=false ls-files --others --exclude-standard -- app; } | grep -vE '\.(py|md)$' | grep -E "^app/(${TEST_PKG}/|[^/]+$)" | head -n 1)"
  ENTRY_FILES=()
  while IFS= read -r f; do
    [[ -n "${f}" ]] && ENTRY_FILES+=("${f}")
  done < <(find "${TEST_PATH}" -name 'test_*__entrypoints.py' | sort)
fi
: >"${LOG}"
PYCACHE_DIR="$(mktemp -d "${TMPDIR:-/tmp}/test-runner-pycache.XXXXXX")" || { echo "ERROR: 建字节码临时目录失败" >&2; exit 2; }
export PYTHONPYCACHEPREFIX="${PYCACHE_DIR}"
export NUMBA_CACHE_DIR="${PYCACHE_DIR}"
unset PYTHONDONTWRITEBYTECODE
trap 'finish_log; rm -rf "${PYCACHE_DIR}"' EXIT

N_PART=0
PYTEST_EXIT=0
RANDOMLY_SEED="$(pytest_randomly_seed "$PWD")"
run_part() {
  local part rc
  N_PART=$((N_PART + 1))
  part="${LOG%.log}-part${N_PART}.log"
  .venv/bin/pytest "$@" --randomly-seed="${RANDOMLY_SEED}" -v --timeout=30 >"${part}" 2>&1
  rc=$?
  [[ "${rc}" -eq 5 && "$*" == *--testmon* ]] && rc=0
  { echo "===== pytest $* (exit=${rc}) ====="; cat "${part}"; } >>"${LOG}"
  rm -f "${part}"
  [[ "${PYTEST_EXIT}" -eq 0 ]] && PYTEST_EXIT="${rc}"
}
if [[ ! -d "${TEST_PATH}" ]]; then
  run_part "$TEST_PATH"
elif [[ -n "${NON_PY}" ]]; then
  SELECT_NOTE="整目录跑 (本目录对应的业务包或 app/ 根下改了非 Python 文件, 如 ${NON_PY})"
  run_part "$TEST_PATH" -n auto
else
  SELECT_NOTE="按改动挑测试 (pytest-testmon, 记录在工作区根 .testmondata) + 入口测试 ${#ENTRY_FILES[@]} 个文件整跑"
  run_part "$TEST_PATH" -n auto --testmon --ignore-glob='*__entrypoints.py'
  [[ ${#ENTRY_FILES[@]} -gt 0 ]] && run_part "${ENTRY_FILES[@]}" -n auto
fi

STATS=$(grep -E '^=+ .* in [0-9]+(\.[0-9]+)?s' "$LOG" | awk '
  { for (i = 1; i <= NF; i++) {
      w = $i; sub(/,$/, "", w)
      if (w ~ /^(passed|failed|errors?|warnings?|skipped)$/) { sub(/s$/, "", w); n[w] += $(i-1) }
      if ($i == "in" && $(i+1) ~ /^[0-9]+([.][0-9]+)?s$/) { t += $(i+1) + 0; seen = 1 }
  } }
  END {
    if (!seen) exit
    out = ""
    if (n["passed"]) out = out n["passed"] " passed, "
    if (n["failed"]) out = out n["failed"] " failed, "
    if (n["error"]) out = out n["error"] " errors, "
    if (n["warning"]) out = out n["warning"] " warnings, "
    if (n["skipped"]) out = out n["skipped"] " skipped, "
    sub(/, $/, "", out)
    if (out == "") out = "no tests ran"
    printf "%s in %.2fs\n", out, t
  }')

N_PASSED=$(printf '%s\n' "$STATS" | awk '{for (i=1; i<=NF; i++) if ($i ~ /^passed[,]?$/) print $(i-1)}' | head -n 1)
N_FAILED=$(printf '%s\n' "$STATS" | awk '{for (i=1; i<=NF; i++) if ($i ~ /^failed[,]?$/) print $(i-1)}' | head -n 1)
N_ERRORS=$(printf '%s\n' "$STATS" | awk '{for (i=1; i<=NF; i++) if ($i ~ /^errors[,]?$/) print $(i-1)}' | head -n 1)
if [[ -z "$N_ERRORS" ]]; then
  N_ERRORS=$(printf '%s\n' "$STATS" | awk '{for (i=1; i<=NF; i++) if ($i ~ /^error[,]?$/) print $(i-1)}' | head -n 1)
fi
N_WARNINGS=$(printf '%s\n' "$STATS" | awk '{for (i=1; i<=NF; i++) if ($i ~ /^warnings[,]?$/) print $(i-1)}' | head -n 1)
if [[ -z "$N_WARNINGS" ]]; then
  N_WARNINGS=$(printf '%s\n' "$STATS" | awk '{for (i=1; i<=NF; i++) if ($i ~ /^warning[,]?$/) print $(i-1)}' | head -n 1)
fi
N_SKIPPED=$(printf '%s\n' "$STATS" | awk '{for (i=1; i<=NF; i++) if ($i ~ /^skipped[,]?$/) print $(i-1)}' | head -n 1)
DURATION=$(printf '%s\n' "$STATS" | awk '{for (i=1; i<=NF; i++) if ($i == "in" && $(i+1) ~ /^[0-9]+([.][0-9]+)?s$/) print $(i+1)}' | head -n 1)

RESULT="NO_SUMMARY"
if [[ -n "$STATS" ]]; then
  if [[ "$PYTEST_EXIT" -eq 0 ]]; then
    if [[ "${N_FAILED:-0}" -eq 0 && "${N_ERRORS:-0}" -eq 0 ]]; then
      RESULT="PASS"
    fi
  else
    RESULT="FAIL"
  fi
fi

STATS_OUT="统计:"
[[ -n "$N_PASSED" ]] && STATS_OUT="$STATS_OUT passed=$N_PASSED"
[[ -n "$N_FAILED" ]] && STATS_OUT="$STATS_OUT failed=$N_FAILED"
[[ -n "$N_ERRORS" ]] && STATS_OUT="$STATS_OUT errors=$N_ERRORS"
[[ -n "$N_WARNINGS" ]] && STATS_OUT="$STATS_OUT warnings=$N_WARNINGS"
[[ -n "$N_SKIPPED" ]] && STATS_OUT="$STATS_OUT skipped=$N_SKIPPED"
[[ -n "$DURATION" ]] && STATS_OUT="$STATS_OUT in=$DURATION"

echo "[test-runner] wt=$WT_NAME test_path=$TEST_PATH exit=$PYTEST_EXIT"
[[ -n "${SELECT_NOTE}" ]] && echo "挑测试: ${SELECT_NOTE}"
echo "RESULT: $RESULT"
if [[ -n "$STATS" ]]; then
  echo "$STATS_OUT"
fi

FAILED_COUNT=$(grep -c '^FAILED ' "$LOG")
ERROR_COUNT=$(grep -c '^ERROR ' "$LOG")
if [[ "$PYTEST_EXIT" -ne 0 ]]; then
  echo "FAILED/ERROR 清单（仅非零时）:"
  if [[ "$FAILED_COUNT" -gt 0 ]]; then
    grep '^FAILED ' "$LOG" | head -n 15
    if [[ "$FAILED_COUNT" -gt 15 ]]; then
      echo "…共 $FAILED_COUNT 条"
    fi
  fi
  if [[ "$ERROR_COUNT" -gt 0 ]]; then
    grep '^ERROR ' "$LOG" | head -n 15
    if [[ "$ERROR_COUNT" -gt 15 ]]; then
      echo "…共 $ERROR_COUNT 条"
    fi
  fi
fi

if [[ "$RESULT" == "NO_SUMMARY" ]]; then
  echo "--- 日志最后 20 行 ---"
  tail -n 20 "$LOG"
fi

exit "$PYTEST_EXIT"
