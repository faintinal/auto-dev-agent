#!/usr/bin/env bash
# coverage-gate.sh <FEAT_WT> [compare_branch] [--touched]
# zda 第 4 道硬门禁执行者：跑覆盖率测试 + diff-cover 卡改动行覆盖，完整输出落盘 /tmp/coverage-gate-<wt basename>.log，stdout 只出摘要
# --touched: 只跑改动涉及的测试目录（app/<包>/ 与 tests/<包>/ 对应 tests/<包>/）；改到 app/ 或 tests/ 顶层的 Python 文件
#   （公共模块、conftest.py）时全部测试目录按改动挑, 其中 app/<包>/ 下改了非 Python 文件的 tests/<包> 整目录跑;
#   改到 app/ 或 tests/ 顶层的非 Python 文件、测试配置或依赖清单，或对应目录没有测试时回退全量。不带时跑全量。
#   --touched 在这些目录里再按改动挑测试: 用 pytest-testmon 比对主仓库根的挑测试记录 .testmondata, 只跑执行过
#   与那份记录相比改动了的代码的用例, 目录下的入口测试 test_*__entrypoints.py 另整跑一段、覆盖率合并; 一条都没挑中、
#   主仓库没有记录时整目录跑; 与 compare_branch 分叉以来对应业务包 (tests/<包>/ 对应 app/<包>/) 或 app/ 根下改了
#   非 Python 文件 (说明文档 .md 不算) 的那几个目录整目录跑, 其余照样挑; 摘要「测试范围」行逐个写明走哪种。
#   在主仓库根跑全量时顺带重建这份记录 (--testmon-noselect, 照样全跑)。功能工作区不打开主仓库那份: 由 testmon_snapshot.py
#   复制成临时目录里的一致副本再挑, 取不到一致副本 exit 2; 副本随本次运行结束删除。
#   摘要「执行段」逐段列 pytest 参数、退出码与统计行, 有段内部错误或没出统计行时标「没跑完」。
# 该日志为最新一份; 每次另存 /tmp/coverage-gate-<wt basename>-<YYYYMMDD-HHMMSS>-<进程号>.log, stdout 末尾打印两个路径。
# 日志口径见 agent-framework/rules/ops-manual.md 的 门禁执行与诊断。
# 覆盖率只考核 app/ (qc_backtest/、trading_view/、根 tools/、根 research/ 不纳入); diff-cover 考核
# compare_branch 的 merge-base 到工作区 (含暂存、未暂存与未跟踪的改动)。
# 跑测试前用 uv pip sync --dry-run --offline 核主仓库 .venv 与主仓库根 requirements.txt, 不一致时列出差异与对齐命令。
# 开跑先打印判据版本 (coverage-gate.sh、coverage-function-check.py 的提交号与有无未提交改动); 「判据可作出口: 否」时本次结论不作出口判断。
# 分支落后 compare_branch 时打印落后提交数与双方都改过的文件; 主干新提交改了 app/ tests/ requirements.txt pytest.ini
# (不含 .md) 或本门禁脚本时, 其余都过也报 exit 10, 变基后重跑; 只改了别的文件时照常出结论, 可作出口。
# 日志末行 GATE_RESULT 记退出码、测试范围 (full|touched)、HEAD 的树对象与工作区有无未提交改动。
#
# Exit codes:
#   0 = 测试全绿且改动行覆盖率 100%
#   2 = 参数错
#   3 = 测试失败（此时不跑 diff-cover，直接报）
#   4 = 测试绿但有改动行未被覆盖
#   5 = 前面都过，但函数级覆盖补查发现有改动文件根本不在覆盖率数据里（从未被任何测试导入）
#   6 = 函数级覆盖补查发现本次改动行有未覆盖、与 diff-cover 结论矛盾（先查门禁本身）
#   7 = 函数级覆盖补查发现本次动过的函数里有未覆盖行（形态 B），要补测试
#   8 = 主仓库虚拟环境与主仓库根目录 requirements.txt 不一致（或清单缺失），不跑测试
#   9 = 前面都过，但本分支改过的测试文件里有用例单个阶段（准备、执行、收尾）超过耗时上限:
#       入口测试文件 test_*__entrypoints.py 每阶段 SLOW_ENTRY_LIMIT_S 秒, 其余 SLOW_TEST_LIMIT_S 秒; 本次运行里超过的用例单独复跑一次
#       (即时编译缓存已热、不统计覆盖率、单进程), 复跑仍超的才拦;
#       改慢的: 真实等待换成事件通知或可推进的假时钟, 同一文件里重复的昂贵准备改成一次准备多条共用, 能在一个子进程里查完的合并
#  10 = 前面都过, 但分支落后 compare_branch 且主干新提交改过代码或本门禁脚本: 变基后重跑

set -euo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../core/scripts" && pwd)/controlled-common.sh" && follow_worktree_framework "$@"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

TOUCHED=0
POSITIONAL=()
for ARG in "$@"; do
  case "$ARG" in
    --touched) TOUCHED=1 ;;
    -*) echo "ERROR: unknown option: $ARG" >&2; exit 2 ;;
    *) POSITIONAL+=("$ARG") ;;
  esac
done
if [[ ${#POSITIONAL[@]} -lt 1 || ${#POSITIONAL[@]} -gt 2 ]]; then
  echo "usage: coverage-gate.sh <FEAT_WT> [compare_branch] [--touched]" >&2
  exit 2
fi
FEAT_WT="${POSITIONAL[0]}"
COMPARE_BRANCH="${POSITIONAL[1]:-main}"

[[ -d "$FEAT_WT" ]] || { echo "ERROR: wt not exist: $FEAT_WT" >&2; exit 2; }
FEAT_WT="$(cd "$FEAT_WT" && pwd)"

# 解释器统一用主仓库 venv 绝对路径调用，不依赖工作区里的 .venv 链接
MAIN_GIT_DIR=$(cd "$FEAT_WT" && git rev-parse --path-format=absolute --git-common-dir 2>/dev/null || true)
[[ -n "$MAIN_GIT_DIR" ]] || { echo "ERROR: not a git worktree: $FEAT_WT" >&2; exit 2; }
MAIN_ROOT=$(dirname "$MAIN_GIT_DIR")
PYTEST_BIN="$MAIN_ROOT/.venv/bin/pytest"
DIFFCOVER_BIN="$MAIN_ROOT/.venv/bin/diff-cover"
PYTHON_BIN="$MAIN_ROOT/.venv/bin/python"
[[ -x "$PYTEST_BIN" ]] || { echo "ERROR: pytest not found: $PYTEST_BIN" >&2; exit 2; }
[[ -x "$DIFFCOVER_BIN" ]] || { echo "ERROR: diff-cover not found: $DIFFCOVER_BIN" >&2; exit 2; }
[[ -x "$PYTHON_BIN" ]] || { echo "ERROR: python not found: $PYTHON_BIN" >&2; exit 2; }

REQ_FILE="$MAIN_ROOT/requirements.txt"
if [[ ! -f "$REQ_FILE" ]]; then
  echo "结果: 不通过 — 主仓库根目录没有依赖清单 ${REQ_FILE}（exit 8）"
  exit 8
fi
set +e
ENV_CHECK_OUT=$(uv pip sync --dry-run --offline --no-cache --python "$PYTHON_BIN" "$REQ_FILE" 2>&1)
ENV_CHECK_EXIT=$?
set -e
if [[ "$ENV_CHECK_EXIT" -ne 0 ]] || ! printf '%s\n' "$ENV_CHECK_OUT" | grep -qx 'Would make no changes'; then
  echo "环境核对: $PYTHON_BIN 与 $REQ_FILE 不一致（uv exit=${ENV_CHECK_EXIT}）"
  NORM_REQ='{n=tolower($1); gsub(/[_.]/, "-", n); print n "==" $2}'
  ENV_DIFF=$(diff <(uv pip freeze --python "$PYTHON_BIN" | awk -F'==' "$NORM_REQ" | sort) <(awk -F'==' "$NORM_REQ" "$REQ_FILE" | sort) | grep -E '^[<>]' || true)
  if [[ -n "$ENV_DIFF" ]]; then
    echo "差异（< 本地已装 / > 清单要求）:"
    printf '%s\n' "$ENV_DIFF"
  else
    printf '%s\n' "$ENV_CHECK_OUT"
  fi
  echo "对齐命令（主线或用户执行）: uv pip sync --python $PYTHON_BIN $REQ_FILE"
  echo "结果: 不通过 — 本地环境与依赖清单不一致（exit 8）"
  exit 8
fi

WT_NAME=$(basename "$FEAT_WT")
# shellcheck source=controlled-common.sh
source "$(cd "${SCRIPT_DIR}/../../../core/scripts" && pwd)/controlled-common.sh"
GATE_MODE=full
# shellcheck source=verify-lock.sh
source "${SCRIPT_DIR}/verify-lock.sh"
verify_lock_acquire "${FEAT_WT}"
trap verify_lock_release EXIT
LATEST_LOG="/tmp/coverage-gate-${WT_NAME}.log"
COV_XML="/tmp/coverage-gate-${WT_NAME}.xml"

RUN_TS=$(date +%Y%m%d-%H%M%S)
ARCHIVE_LOG="/tmp/coverage-gate-${WT_NAME}-${RUN_TS}-$$.log"
LOG="${ARCHIVE_LOG}"
echo "===== pytest --cov (wt=$WT_NAME) =====" >"$LOG"
archive_log() {
  local rc=$?
  gate_result_line "$FEAT_WT" "$rc" "$GATE_MODE" >>"${LOG}"
  { cp "${LOG}" "${LATEST_LOG}.$$" && mv -f "${LATEST_LOG}.$$" "${LATEST_LOG}"; } \
    || echo "WARN: 更新最新一份日志失败: ${LATEST_LOG}" >&2
  echo "完整日志: ${LATEST_LOG}"
  echo "本次归档: ${ARCHIVE_LOG}"
}
PYCACHE_DIR="$(mktemp -d "${TMPDIR:-/tmp}/coverage-gate-pycache.XXXXXX")" || { echo "ERROR: 建字节码临时目录失败" >&2; exit 2; }
# 字节码与 Numba 缓存只活在本次运行里, 运行期间允许写入, 入口探针子进程沿用这一份
export PYTHONPYCACHEPREFIX="${PYCACHE_DIR}"
export NUMBA_CACHE_DIR="${PYCACHE_DIR}"
unset PYTHONDONTWRITEBYTECODE
TESTMON_SNAPSHOT_DIR=""
trap 'archive_log; rm -rf "${PYCACHE_DIR}" ${TESTMON_SNAPSHOT_DIR:+"${TESTMON_SNAPSHOT_DIR}"}; verify_lock_release' EXIT

# 输出要跑的测试路径，一行一个；输出 tests/ 即全量
touched_test_paths() {
  local f sub dir paths="" full=0 root=0
  while IFS= read -r f; do
    [[ -z "$f" ]] && continue
    dir=""
    case "$f" in
      *.md) continue ;;
      app/*/*) sub="${f#app/}"; dir="tests/${sub%%/*}" ;;
      tests/*/*) sub="${f#tests/}"; dir="tests/${sub%%/*}" ;;
      tests/test_*.py) [[ -f "$FEAT_WT/$f" ]] || continue; dir="$f" ;;
      app/*.py | tests/*.py) root=1; continue ;;
      app/* | tests/* | requirements.txt | pytest.ini | .numba_config.yaml) full=1; break ;;
      *) continue ;;
    esac
    if [[ "$dir" != *.py ]] && ! find "$FEAT_WT/$dir" -name 'test_*.py' -print -quit 2>/dev/null | grep -q .; then
      full=1
      break
    fi
    case " $paths " in
      *" $dir "*) ;;
      *) paths="$paths $dir" ;;
    esac
  done < <(
    cd "$FEAT_WT" && {
      git diff --name-only "${COMPARE_BRANCH}...HEAD"
      git diff --name-only HEAD
      git ls-files --others --exclude-standard
    } | sort -u
  )
  if [[ "$full" -eq 1 || ( -z "$paths" && "$root" -eq 0 ) ]]; then
    echo "tests/"
  elif [[ "$root" -eq 1 ]]; then
    echo "$ROOT_SELECT_MARK"
  else
    printf '%s\n' $paths
  fi
}

ROOT_SELECT_MARK="ROOT_SELECT"
ROOT_SELECT=0
TEST_PATHS=(tests/)
if [[ "$TOUCHED" -eq 1 ]]; then
  TEST_PATHS=()
  while IFS= read -r P; do
    if [[ "$P" == "$ROOT_SELECT_MARK" ]]; then ROOT_SELECT=1; TEST_PATHS=(tests/); else TEST_PATHS+=("$P"); fi
  done < <(touched_test_paths)
fi
if [[ "$ROOT_SELECT" -eq 1 ]]; then
  SCOPE_LINE="测试范围: 改了 app/ 或 tests/ 顶层的 Python 文件, 全部测试目录按改动挑（全量在审核阶段收尾跑一次）"
  GATE_MODE=touched
elif [[ "${TEST_PATHS[*]}" == "tests/" ]]; then
  SCOPE_LINE="测试范围: 全量"
else
  SCOPE_LINE="测试范围: 改动涉及的目录 ${TEST_PATHS[*]}（全量在审核阶段收尾跑一次）"
  GATE_MODE=touched
fi
SLOW_TEST_LIMIT_S=1
SLOW_ENTRY_LIMIT_S=3
DURATIONS_MIN_S=0.5
TESTMON_DB="${MAIN_ROOT}/.testmondata"
# --touched 时逐个测试目录定怎么跑: 对应业务包或 app/ 根下改了非 Python 文件 (说明文档 .md 不算)、或主仓库没有挑测试记录的整目录跑, 其余按改动挑
FULL_PATHS=()
SEL_PATHS=()
SEL_IGNORES=()
if [[ "$GATE_MODE" == touched && "$ROOT_SELECT" -eq 1 ]]; then
  BASE_REF="$(git -C "$FEAT_WT" merge-base "$COMPARE_BRANCH" HEAD)" || { echo "ERROR: 取不到与 ${COMPARE_BRANCH} 的分叉点" >&2; exit 2; }
  NON_PY_PKGS="$(cd "$FEAT_WT" && { git -c core.quotePath=false diff --name-only "${BASE_REF}" -- app; git -c core.quotePath=false ls-files --others --exclude-standard -- app; } | grep -vE '\.(py|md)$' | grep -E '^app/[^/]+/' | cut -d/ -f2 | sort -u || true)"
  if [[ ! -f "$TESTMON_DB" ]]; then
    FULL_PATHS=(tests/)
    SCOPE_LINE="${SCOPE_LINE}; tests/ 整目录跑 (主仓库没有挑测试记录 ${TESTMON_DB}, 先在主仓库跑一次全量本门禁)"
  else
    for PKG in $NON_PY_PKGS; do
      [[ -d "$FEAT_WT/tests/$PKG" ]] || continue
      FULL_PATHS+=("tests/$PKG")
      SEL_IGNORES+=("--ignore=tests/$PKG")
      SCOPE_LINE="${SCOPE_LINE}; tests/${PKG} 整目录跑 (app/${PKG}/ 下改了非 Python 文件)"
    done
    SEL_PATHS=(tests)
  fi
elif [[ "$GATE_MODE" == touched ]]; then
  BASE_REF="$(git -C "$FEAT_WT" merge-base "$COMPARE_BRANCH" HEAD)" || { echo "ERROR: 取不到与 ${COMPARE_BRANCH} 的分叉点" >&2; exit 2; }
  NON_PY_LIST="$(cd "$FEAT_WT" && { git -c core.quotePath=false diff --name-only "${BASE_REF}" -- app; git -c core.quotePath=false ls-files --others --exclude-standard -- app; } | grep -vE '\.(py|md)$' || true)"
  ROOT_NON_PY="$(printf '%s\n' "$NON_PY_LIST" | grep -E '^app/[^/]+$' | head -n 1 || true)"
  for P in "${TEST_PATHS[@]}"; do
    HIT="$ROOT_NON_PY"
    if [[ -z "$HIT" && "$P" != tests/*.py ]]; then
      PKG="${P#tests/}"
      PKG="${PKG%%/*}"
      HIT="$(printf '%s\n' "$NON_PY_LIST" | grep -E "^app/${PKG}/" | head -n 1 || true)"
    fi
    if [[ -n "$HIT" ]]; then
      FULL_PATHS+=("$P")
      SCOPE_LINE="${SCOPE_LINE}; ${P} 整目录跑 (改了非 Python 文件 ${HIT})"
    elif [[ ! -f "$TESTMON_DB" ]]; then
      FULL_PATHS+=("$P")
      SCOPE_LINE="${SCOPE_LINE}; ${P} 整目录跑 (主仓库没有挑测试记录 ${TESTMON_DB}, 先在主仓库跑一次全量本门禁)"
    else
      SEL_PATHS+=("$P")
    fi
  done
fi
PRE_LINES="$(report_criteria_version "${SCRIPT_DIR}/coverage-gate.sh" "${SCRIPT_DIR}/coverage-function-check.py"; behind_main_line "$FEAT_WT" "$COMPARE_BRANCH")"
printf '%s\n' "$PRE_LINES" | tee -a "$LOG"
BEHIND_CODE=""
if [[ "$PRE_LINES" == *"落后 ${COMPARE_BRANCH} "* ]]; then
  BEHIND_BASE="$(git -C "$FEAT_WT" merge-base "$COMPARE_BRANCH" HEAD)"
  BEHIND_CODE="$(git -C "$FEAT_WT" diff --name-only "$BEHIND_BASE" "$COMPARE_BRANCH" -- app tests requirements.txt pytest.ini \
    agent-framework/scripts/coverage-gate.sh agent-framework/scripts/coverage-function-check.py \
    ':(exclude,glob)**/*.md')"
  if [[ -n "$BEHIND_CODE" ]]; then
    echo "主干新提交改过代码或本门禁脚本, 本次结论不作出口 (其余都过也报 exit 10): $(echo ${BEHIND_CODE})" | tee -a "$LOG"
  else
    echo "主干新提交只改了代码与本门禁脚本以外的文件, 本次结论可作出口" | tee -a "$LOG"
  fi
fi
# --cov=./app 强制按路径解析：app/ 无 __init__.py，写成裸模块名 app 时随 cwd 与查找路径解析，有偏差时会静默丢覆盖率数据
# app/ 外的目录（qc_backtest/、trading_view/、tools/、research/）不写测试，不纳入覆盖范围
RANDOMLY_SEED="$(pytest_randomly_seed "$FEAT_WT")"
set +e
PYTEST_EXIT=0
PART_STATS=""
run_cov() {
  local datafile="$1" part rc
  shift
  part="$(mktemp "${TMPDIR:-/tmp}/coverage-gate-part.XXXXXX")"
  (cd "$FEAT_WT" && TESTMON_DATAFILE="${datafile}" "$PYTEST_BIN" "$@" --randomly-seed="${RANDOMLY_SEED}" -v --timeout=30 -n auto --durations=0 --durations-min="${DURATIONS_MIN_S}") >"${part}" 2>&1
  rc=$?
  [[ "${rc}" -eq 5 && "$*" == *--testmon* ]] && rc=0
  { echo "===== pytest $* (exit=${rc}) ====="; cat "${part}"; } >>"$LOG"
  PART_STATS="$(grep -E '^=+ .* in [0-9]+(\.[0-9]+)?s' "${part}" | tail -n 1 || true)"
  local verdict="${PART_STATS//=/}"
  grep -q '^INTERNALERROR' "${part}" && verdict="内部错误, 没跑完 (见完整日志 INTERNALERROR)"
  [[ -z "${verdict// /}" ]] && verdict="没有统计行, 没跑完"
  SEGMENT_LINES+=("  $(printf '%s ' "$@" | sed -E 's/ --cov[^ ]*//g; s/ +$//') — exit=${rc}; ${verdict# }")
  rm -f "${part}"
  [[ "${PYTEST_EXIT}" -eq 0 ]] && PYTEST_EXIT="${rc}"
  return 0
}
SEGMENT_LINES=()
if [[ ${#SEL_PATHS[@]} -gt 0 ]]; then
  TESTMON_SNAPSHOT_DIR="$(mktemp -d "${TMPDIR:-/tmp}/coverage-gate-testmon.XXXXXX")" || { echo "ERROR: 建挑测试记录临时目录失败" >&2; exit 2; }
  TESTMON_SNAPSHOT="$("$PYTHON_BIN" "$SCRIPT_DIR/testmon_snapshot.py" "$TESTMON_DB" "$TESTMON_SNAPSHOT_DIR" 2>&1)" || {
    echo "${TESTMON_SNAPSHOT}" | tee -a "$LOG"
    echo "结果: 不通过 — 取不到主仓库挑测试记录的一致副本, 按改动挑测试跑不了（exit 2）"
    exit 2
  }
  echo "挑测试记录: 主仓库 ${TESTMON_DB} 的临时副本 ${TESTMON_SNAPSHOT}（主仓库那份只复制、不打开）" | tee -a "$LOG"
fi
if [[ "$GATE_MODE" == touched ]]; then
  COV_APPEND=()
  if [[ ${#SEL_PATHS[@]} -gt 0 ]]; then
    run_cov "$TESTMON_SNAPSHOT" "${SEL_PATHS[@]}" ${SEL_IGNORES[@]+"${SEL_IGNORES[@]}"} --testmon --testmon-nocollect --ignore-glob='*__entrypoints.py' --cov=./app --cov-report=xml:"$COV_XML"
    if [[ "$PART_STATS" == *"no tests ran"* ]]; then
      SCOPE_LINE="${SCOPE_LINE}; ${SEL_PATHS[*]} 按改动挑测试一条都没挑中, 退回整目录跑"
      if [[ "$ROOT_SELECT" -eq 1 ]]; then FULL_PATHS=(tests/); else FULL_PATHS+=("${SEL_PATHS[@]}"); fi
      SEL_PATHS=()
    else
      SCOPE_LINE="${SCOPE_LINE}; ${SEL_PATHS[*]} 按改动挑测试 (pytest-testmon, 按主仓库记录 ${TESTMON_DB} 比对) + 入口测试整跑"
      COV_APPEND=(--cov-append)
    fi
  fi
  if [[ ${#FULL_PATHS[@]} -gt 0 ]]; then
    run_cov "" "${FULL_PATHS[@]}" --cov=./app ${COV_APPEND[@]+"${COV_APPEND[@]}"} --cov-report=xml:"$COV_XML"
    COV_APPEND=(--cov-append)
  fi
  if [[ ${#SEL_PATHS[@]} -gt 0 ]]; then
    ENTRY_FILES=()
    while IFS= read -r f; do
      [[ -n "$f" ]] && ENTRY_FILES+=("$f")
    done < <(cd "$FEAT_WT" && find "${SEL_PATHS[@]}" -name 'test_*__entrypoints.py' | sort \
               | grep -vE "^($(printf '%s/|' ${FULL_PATHS[@]+"${FULL_PATHS[@]}"} | sed 's/|$//'))" || true)
    [[ ${#ENTRY_FILES[@]} -gt 0 ]] && run_cov "" "${ENTRY_FILES[@]}" --cov=./app --cov-append --cov-report=xml:"$COV_XML"
  fi
elif [[ "$(cd "$FEAT_WT" && pwd -P)" == "$(cd "$MAIN_ROOT" && pwd -P)" ]]; then
  run_cov "$TESTMON_DB" "${TEST_PATHS[@]}" --testmon-noselect --cov=./app --cov-report=xml:"$COV_XML"
else
  run_cov "" "${TEST_PATHS[@]}" --cov=./app --cov-report=xml:"$COV_XML"
fi
set -e
echo "$SCOPE_LINE" >>"$LOG"

# 统计行解析：各段 pytest 统计行合成一行（不依赖 grep -o，兼容 macOS bash 3.2）
STATS=$(grep -E '^=+ .* in [0-9]+(\.[0-9]+)?s' "$LOG" | awk '
  { for (i = 1; i <= NF; i++) {
      w = $i; sub(/,$/, "", w)
      if (w ~ /^(passed|failed|errors?)$/) { sub(/s$/, "", w); n[w] += $(i-1) }
      if ($i == "in" && $(i+1) ~ /^[0-9]+([.][0-9]+)?s$/) { t += $(i+1) + 0; seen = 1 }
  } }
  END {
    if (!seen) exit
    out = ""
    if (n["passed"]) out = out n["passed"] " passed, "
    if (n["failed"]) out = out n["failed"] " failed, "
    if (n["error"]) out = out n["error"] " errors, "
    sub(/, $/, "", out)
    if (out == "") out = "no tests ran"
    printf "%s in %.2fs\n", out, t
  }' || true)
N_PASSED=$(printf '%s\n' "$STATS" | awk '{for (i=1; i<=NF; i++) if ($i ~ /^passed[,]?$/) print $(i-1)}' | head -n 1 || true)
N_FAILED=$(printf '%s\n' "$STATS" | awk '{for (i=1; i<=NF; i++) if ($i ~ /^failed[,]?$/) print $(i-1)}' | head -n 1 || true)
N_ERRORS=$(printf '%s\n' "$STATS" | awk '{for (i=1; i<=NF; i++) if ($i ~ /^errors[,]?$/) print $(i-1)}' | head -n 1 || true)
if [[ -z "$N_ERRORS" ]]; then
  N_ERRORS=$(printf '%s\n' "$STATS" | awk '{for (i=1; i<=NF; i++) if ($i ~ /^error[,]?$/) print $(i-1)}' | head -n 1 || true)
fi

TEST_OK=1
if [[ -n "$STATS" && "$PYTEST_EXIT" -eq 0 && "${N_FAILED:-0}" -eq 0 && "${N_ERRORS:-0}" -eq 0 ]]; then
  TEST_OK=0
fi

echo "[coverage-gate] wt=$WT_NAME compare_branch=$COMPARE_BRANCH"
echo "$SCOPE_LINE"
echo "执行段（逐段退出码; 合计数只算跑完的段）:"
printf '%s\n' ${SEGMENT_LINES[@]+"${SEGMENT_LINES[@]}"} | tee -a "$LOG"
echo "测试: passed=${N_PASSED:-0} failed=${N_FAILED:-0} errors=${N_ERRORS:-0}"

if [[ "$TEST_OK" -ne 0 ]]; then
  FAILED_COUNT=$(grep -c '^FAILED ' "$LOG" || true)
  ERROR_COUNT=$(grep -c '^ERROR ' "$LOG" || true)
  if [[ "$FAILED_COUNT" -gt 0 ]]; then
    echo "FAILED 清单:"
    grep '^FAILED ' "$LOG" | head -n 15
    [[ "$FAILED_COUNT" -gt 15 ]] && echo "…共 $FAILED_COUNT 条"
  fi
  if [[ "$ERROR_COUNT" -gt 0 ]]; then
    echo "ERROR 清单:"
    grep '^ERROR ' "$LOG" | head -n 15
    [[ "$ERROR_COUNT" -gt 15 ]] && echo "…共 $ERROR_COUNT 条"
  fi
  if [[ -z "$STATS" ]]; then
    echo "未拿到 pytest 统计行，日志末尾:"
    tail -n 20 "$LOG"
  fi
  if printf '%s\n' ${SEGMENT_LINES[@]+"${SEGMENT_LINES[@]}"} | grep -q '没跑完'; then
    echo "结果: 不通过 — 有执行段没跑完, 合计数不代表全部测试（exit 3）"
    exit 3
  fi
  echo "结果: 不通过 — 测试没有全绿（exit 3）"
  exit 3
fi

# 本分支改过的测试文件里超过耗时上限的用例阶段, 每行「秒数 阶段 用例」; 先从本次运行挑出, 再单独复跑这些用例, 复跑仍超的才算
CHANGED_TESTS="$(mktemp "${TMPDIR:-/tmp}/coverage-gate-changed.XXXXXX")"
(cd "$FEAT_WT" && { git diff --name-only "$(git merge-base "$COMPARE_BRANCH" HEAD)" -- tests; git ls-files --others --exclude-standard -- tests; } | sort -u) >"$CHANGED_TESTS"
slow_phases() {
  [[ -s "$CHANGED_TESTS" ]] || return 0
  awk -v entry="$SLOW_ENTRY_LIMIT_S" -v other="$SLOW_TEST_LIMIT_S" '
    NR == FNR { changed[$0] = 1; next }
    match($0, /^[0-9.]+s (setup|call|teardown) +tests\/[^ ]+/) {
      split($0, f, " +"); secs = f[1]; sub(/s$/, "", secs); id = f[3]; file = id; sub(/::.*/, "", file)
      limit = (file ~ /__entrypoints\.py$/) ? entry : other
      if ((file in changed) && secs + 0 > limit + 0) print f[1], f[2], id
    }' "$CHANGED_TESTS" "$1"
}
SLOW_LIST="$(slow_phases "$LOG")"
if [[ -n "$SLOW_LIST" ]]; then
  SLOW_IDS=()
  while IFS= read -r id; do SLOW_IDS+=("$id"); done < <(printf '%s\n' "$SLOW_LIST" | awk '{print $3}' | sort -u)
  RERUN_LOG="$(mktemp "${TMPDIR:-/tmp}/coverage-gate-slow-rerun.XXXXXX")"
  (cd "$FEAT_WT" && "$PYTEST_BIN" "${SLOW_IDS[@]}" --randomly-seed="${RANDOMLY_SEED}" -v --timeout=30 --durations=0 --durations-min="${DURATIONS_MIN_S}") >"$RERUN_LOG" 2>&1 || true
  { echo "===== 耗时超上限的用例单独复跑 ====="; cat "$RERUN_LOG"; } >>"$LOG"
  SLOW_LIST="$(slow_phases "$RERUN_LOG")"
  rm -f "$RERUN_LOG"
fi
rm -f "$CHANGED_TESTS"
if [[ -n "$SLOW_LIST" ]]; then
  echo "耗时超上限: $(printf '%s\n' "$SLOW_LIST" | grep -c .) 个用例阶段（入口测试每阶段 ${SLOW_ENTRY_LIMIT_S} 秒, 其余 ${SLOW_TEST_LIMIT_S} 秒）:"
  printf '%s\n' "$SLOW_LIST" | head -n 15
else
  echo "耗时超上限: 无"
fi

echo "===== diff-cover (wt=$WT_NAME, compare-branch=$COMPARE_BRANCH) =====" >>"$LOG"
set +e
(cd "$FEAT_WT" && "$DIFFCOVER_BIN" "$COV_XML" --compare-branch="$COMPARE_BRANCH" --include-untracked --fail-under=100) >>"$LOG" 2>&1
DIFFCOVER_EXIT=$?
set -e

# diff-cover 控制台模板固定输出 "Coverage: N%" / "Missing: N lines"（无改动行时两行都不出，只印一句 No lines...）
COVERAGE_PCT=$(grep -m1 '^Coverage: ' "$LOG" | sed -E 's/^Coverage: *//' || true)
MISSING_COUNT=$(grep -m1 '^Missing: ' "$LOG" | awk '{print $2}' || true)
NO_DIFF_LINES=$(grep -c '^No lines with coverage information in this diff\.$' "$LOG" || true)
UNCOVERED_LIST=$(grep ': Missing lines ' "$LOG" || true)

if [[ -n "$COVERAGE_PCT" ]]; then
  echo "覆盖率: ${COVERAGE_PCT}（未覆盖 ${MISSING_COUNT:-0} 行）"
elif [[ "${NO_DIFF_LINES:-0}" -gt 0 ]]; then
  echo "覆盖率: 100%（本次改动无可覆盖行）"
else
  echo "覆盖率: 解析失败，查日志（diff-cover exit=${DIFFCOVER_EXIT}）"
fi

if [[ -n "$UNCOVERED_LIST" ]]; then
  echo "未覆盖清单:"
  printf '%s\n' "$UNCOVERED_LIST"
else
  echo "未覆盖清单: (无)"
fi

if [[ "$DIFFCOVER_EXIT" -ne 0 ]]; then
  echo "结果: 不通过 — 有改动行没被测试覆盖（exit 4）"
  exit 4
fi

# diff-cover 通过不等于本次动过的代码都被考核，两种漏网形态见 coverage-function-check.py 头注释
echo "===== function-check (wt=$WT_NAME) =====" >>"$LOG"
set +e
FUNC_CHECK_OUT=$("$PYTHON_BIN" "$SCRIPT_DIR/coverage-function-check.py" "$FEAT_WT" "$COMPARE_BRANCH" 2>&1)
FUNC_CHECK_EXIT=$?
set -e
printf '%s\n' "$FUNC_CHECK_OUT" | tee -a "$LOG"

case "$FUNC_CHECK_EXIT" in
  0)
    if [[ -n "$SLOW_LIST" ]]; then
      echo "结果: 不通过 — 本分支改过的测试文件里有用例超过耗时上限（exit 9）"
      exit 9
    fi
    if [[ -n "$BEHIND_CODE" ]]; then
      echo "结果: 不通过 — 分支落后 ${COMPARE_BRANCH} 且主干新提交改过代码或本门禁脚本, 变基后重跑（exit 10）"
      exit 10
    fi
    echo "结果: 通过"
    ;;
  5) echo "结果: 不通过 — 有改动文件从未被任何测试导入（exit 5）" ;;
  6) echo "结果: 不通过 — 改动行未覆盖，与 diff-cover 结论矛盾，先查门禁本身（exit 6）" ;;
  7) echo "结果: 不通过 — 动过的函数里有未覆盖行，要补测试（exit 7）" ;;
  *) echo "结果: 无法判定 — 函数级覆盖补查自身出错（exit ${FUNC_CHECK_EXIT}）" ;;
esac
exit "$FUNC_CHECK_EXIT"
