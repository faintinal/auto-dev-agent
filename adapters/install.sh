#!/usr/bin/env bash
# install.sh: 不看代码的自动开发 Agent 跨终端安全挂载脚本
# 特点：只创建软链接指向开源底座真相源，遇到已存在的普通文件或目录立即拒绝覆盖并保留原物。
# 用法：
#   挂载到当前项目: bash adapters/install.sh --project /path/to/your-project [--client all|claude|antigravity|dsh]
#   挂载到用户全局: bash adapters/install.sh --global [--client all|claude|antigravity|dsh]

set -euo pipefail

FW_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MODE=""
TARGET_DIR=""
CLIENT="all"

while [[ "$#" -gt 0 ]]; do
  case "$1" in
    --project)
      MODE="project"
      TARGET_DIR="$2"
      shift 2
      ;;
    --global)
      MODE="global"
      TARGET_DIR="${HOME}"
      shift
      ;;
    --client)
      CLIENT="$2"
      shift 2
      ;;
    -h|--help)
      echo "用法: bash adapters/install.sh --project <项目目录> | --global [--client all|claude|antigravity|dsh]"
      exit 0
      ;;
    *)
      echo "未知参数: $1" >&2
      exit 2
      ;;
  esac
done

if [[ -z "${MODE}" ]]; then
  echo "请指定 --project <项目目录> 或 --global" >&2
  exit 2
fi

link_safe() {
  local src="$1"
  local dst="$2"
  mkdir -p "$(dirname "${dst}")"
  if [[ -e "${dst}" && ! -L "${dst}" ]]; then
    echo "跳过（已存在普通文件或目录，不覆盖）: ${dst}"
    return 0
  fi
  ln -sfn "${src}" "${dst}"
  echo "已挂载: ${dst} -> ${src}"
}

CORE_SKILLS=("auto-dev" "auto-dev-init" "internalize-lessons" "harness-slimming" "local-finish")

if [[ "${MODE}" == "project" ]]; then
  TARGET_DIR="$(cd "${TARGET_DIR}" && pwd)"
  for sk in "${CORE_SKILLS[@]}"; do
    src="${FW_ROOT}/core/skills/${sk}"
    [[ -d "${src}" ]] || continue
    if [[ "${CLIENT}" == "all" || "${CLIENT}" == "antigravity" || "${CLIENT}" == "dsh" ]]; then
      link_safe "${src}" "${TARGET_DIR}/.agents/skills/${sk}"
    fi
    if [[ "${CLIENT}" == "all" || "${CLIENT}" == "claude" ]]; then
      link_safe "${src}" "${TARGET_DIR}/.claude/skills/${sk}"
    fi
  done
  echo "项目级技能挂载完成：${TARGET_DIR}"
else
  for sk in "harness-slimming" "auto-dev-init"; do
    src="${FW_ROOT}/core/skills/${sk}"
    [[ -d "${src}" ]] || continue
    if [[ "${CLIENT}" == "all" || "${CLIENT}" == "claude" ]]; then
      link_safe "${src}" "${TARGET_DIR}/.claude/skills/${sk}"
    fi
    if [[ "${CLIENT}" == "all" || "${CLIENT}" == "antigravity" ]]; then
      link_safe "${src}" "${TARGET_DIR}/.gemini/config/skills/${sk}"
    fi
    if [[ "${CLIENT}" == "all" || "${CLIENT}" == "dsh" ]]; then
      link_safe "${src}" "${TARGET_DIR}/.dsh/skills/${sk}"
    fi
  done
  echo "用户级公共技能挂载完成。"
fi
