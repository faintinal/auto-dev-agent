#!/usr/bin/env bash
# run-gates.sh: 不看代码的自动开发 Agent 统一质量门禁调度器
# 用法: bash core/scripts/run-gates.sh <项目或工作区路径> [对比分支] [--touched]
# 行为: 读取项目薄配置 (.auto-dev/config.json)，自动调度已启用的语言门禁包或自定义命令；
#       未配置某项门禁或对应工具未安装时优雅跳过并给出清晰提示，不阻断陌生项目上手。

set -euo pipefail

if [[ "$#" -lt 1 ]]; then
  echo "用法: bash core/scripts/run-gates.sh <项目或工作区路径> [对比分支] [--touched]" >&2
  exit 2
fi

WT="$1"
shift
COMPARE="${1:-}"
EXTRA_ARGS=()
if [[ -n "${COMPARE}" && "${COMPARE}" != --* ]]; then
  shift
else
  COMPARE=""
fi
EXTRA_ARGS=("$@")

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
FW_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
CFG_PY="${FW_ROOT}/core/config/project_config.py"

if [[ -z "${COMPARE}" ]]; then
  COMPARE="$(python3 "${CFG_PY}" --project-dir "${WT}" --get default_branch 2>/dev/null || echo main)"
fi

PACKS="$(python3 "${CFG_PY}" --project-dir "${WT}" --get packs 2>/dev/null || echo '[]')"
CUSTOM_TEST="$(python3 "${CFG_PY}" --project-dir "${WT}" --get gates.custom_commands.test 2>/dev/null || true)"
CUSTOM_LINT="$(python3 "${CFG_PY}" --project-dir "${WT}" --get gates.custom_commands.lint 2>/dev/null || true)"
CUSTOM_TYPE="$(python3 "${CFG_PY}" --project-dir "${WT}" --get gates.custom_commands.typecheck 2>/dev/null || true)"

RC=0
echo "=== 统一质量门禁 ==="
echo "工作区: ${WT}"
echo "对比分支: ${COMPARE}"
echo "已启用语言包: ${PACKS}"

if [[ "${PACKS}" == *'"python-web"'* ]]; then
  PY_SCRIPTS="${FW_ROOT}/packs/python-web/scripts"
  PY_BIN_REL="$(python3 "${CFG_PY}" --project-dir "${WT}" --get gates.python_bin 2>/dev/null || echo .venv/bin/python)"
  if [[ -x "${WT}/${PY_BIN_REL}" ]] || command -v pytest >/dev/null 2>&1; then
    echo "--- [python-web] 代码规范检查 ---"
    if [[ -x "${PY_SCRIPTS}/lint-gate.sh" ]]; then
      bash "${PY_SCRIPTS}/lint-gate.sh" "${WT}" "${COMPARE}" || RC=1
    fi
    echo "--- [python-web] 自动写法检查 ---"
    if [[ -x "${PY_SCRIPTS}/standards-gate.sh" ]]; then
      bash "${PY_SCRIPTS}/standards-gate.sh" "${WT}" "${COMPARE}" || RC=1
    fi
    echo "--- [python-web] 改动行覆盖率门禁 ---"
    if [[ -x "${PY_SCRIPTS}/coverage-gate.sh" ]]; then
      bash "${PY_SCRIPTS}/coverage-gate.sh" "${WT}" "${COMPARE}" "${EXTRA_ARGS[@]}" || RC=1
    fi
  else
    echo "提示: 已启用 python-web 语言包，但未检测到项目虚拟环境 (${PY_BIN_REL}) 或 pytest；已跳过 Python 自动门禁。"
  fi
fi

if [[ -n "${CUSTOM_LINT}" ]]; then
  echo "--- [自定义规范检查] ${CUSTOM_LINT} ---"
  (cd "${WT}" && bash -lc "${CUSTOM_LINT}") || RC=1
fi

if [[ -n "${CUSTOM_TYPE}" ]]; then
  echo "--- [自定义类型检查] ${CUSTOM_TYPE} ---"
  (cd "${WT}" && bash -lc "${CUSTOM_TYPE}") || RC=1
fi

if [[ -n "${CUSTOM_TEST}" ]]; then
  echo "--- [自定义测试] ${CUSTOM_TEST} ---"
  (cd "${WT}" && bash -lc "${CUSTOM_TEST}") || RC=1
fi

if [[ "${PACKS}" == "[]" && -z "${CUSTOM_TEST}" && -z "${CUSTOM_LINT}" && -z "${CUSTOM_TYPE}" ]]; then
  echo "提示: 当前项目尚未配置语言门禁包或自定义检查命令，已按优雅降级放行；运行初始化向导可快速开启门禁。"
fi

exit "${RC}"
