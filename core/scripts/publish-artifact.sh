#!/usr/bin/env bash
# publish-artifact.sh <正式路径>
# publish-artifact.sh --check <正式路径>
# publish-artifact.sh --reopen <正式路径>...
# publish-artifact.sh --wait <正式路径>...
#
# --reopen: 发返工前用。删掉这些正式文件的转正记号, 让它们回到「没交」, 返工方改完重新转正才算交.
# --wait: 发返工后用, 前台跑, 不结束回合。每 15 秒核一次, 全部转正 exit 0; 到 PUBLISH_WAIT_S 秒 (默认 540) 还有没转正的
#   逐个打印、exit 5, 再跑一次接着等; 等的期间返工方的消息照常送达.
# --check: 只核不改。正式文件已转正、转正后没改过、不含「（待填）」「（脚本填）」时 exit 0, 否则 exit 5.
#
# 把草稿转正成正式产物（回执、报告）。草稿固定在正式路径同目录、文件名去掉 .md 加 -draft.md，
# 干活期间随写随存；全部做完后跑本脚本一次，这是最后一次工具调用。
#   1. 草稿存在、非空; 先由脚本填草稿里的机械字段 (每次整行重写, 不手抄):
#      开发经理回执 (<wt>/.dispatch/receipts/<工单同名>.md 且 <wt>/.dispatch/orders/ 下有同名工单) 走 check_receipt.py facts,
#      coder 与 finding-verifier 报告走 check_report.py --fill (各填什么见那两个脚本头部); 填不了 exit 2
#   2. 填完不含「（待填）」「（脚本填）」
#   3. 正式路径是 .dispatch/<时间>-[<组名>-]<角色>/<角色>-report.md 形态时，草稿过 check_report.py 的
#      本角色必填节与禁用措辞检查（各角色查什么见该脚本头部）；报出的按每条 FAIL 括号里的做法改草稿再跑。
#      识别不出角色的（回执等）只查前两步
#   4. 草稿整份改名到正式路径（同目录内改名，一步到位）
#   5. 在所在仓库的 .dispatch/published/ 下记正式文件的 sha256
# 等产物的一方（dsh-gui-dispatch.sh、check_findings.py --round）只认记号在、哈希对得上的正式文件：
# 直接写正式路径、转正后又改过，都不算完成。
#
# Exit codes:
#   0 = 已转正
#   2 = 参数错 / 草稿不合格（含角色必填项不合规） / 机械字段填不了 / 不在 git 仓库里 / 写记号失败
#   5 = --check 时还没转正, 或转正后改过, 或还有「（待填）」「（脚本填）」; --wait 到点还有没转正的

set -euo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/controlled-common.sh" && follow_worktree_framework "$@"

MODE=publish
case "${1:-}" in
  --check) MODE=check; shift ;;
  --reopen) MODE=reopen; shift ;;
  --wait) MODE="wait"; shift ;;
esac
USAGE="usage: publish-artifact.sh [--check] <正式路径> | --reopen <正式路径>... | --wait <正式路径>..."
if [[ "${MODE}" == publish || "${MODE}" == check ]]; then
  [[ $# -eq 1 ]] || { echo "${USAGE}" >&2; exit 2; }
else
  [[ $# -ge 1 ]] || { echo "${USAGE}" >&2; exit 2; }
fi
for FORMAL in "$@"; do
  case "${FORMAL}" in
    /*.md) ;;
    *) echo "ERROR: 正式路径要写以 .md 结尾的绝对路径: ${FORMAL}" >&2; exit 2 ;;
  esac
done
FORMAL="$1"
CHECK=0
[[ "${MODE}" == check ]] && CHECK=1
DRAFT="${FORMAL%.md}-draft.md"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/controlled-common.sh"
PY="$(project_python)" || exit 2

# mark_path <文件>: 打印该文件的记号路径; 不在 git 仓库或算不出相对位置时返回 1
mark_path() {
  local top real rel
  top="$(git -C "$(dirname "$1")" rev-parse --show-toplevel 2>/dev/null)" || return 1
  real="$(cd "$(dirname "$1")" && pwd -P)/$(basename "$1")"
  rel="${real#"${top}"/}"
  [[ "${rel}" != "${real}" ]] || return 1
  echo "${top}/.dispatch/published/${rel//\//__}.sha256"
}

# is_published <正式路径>: 记号在、哈希对得上、没有占位
is_published() {
  local mark
  mark="$(mark_path "$1" 2>/dev/null)" && [[ -f "$1" && -f "${mark}" ]] \
    && [[ "$(head -n 1 "${mark}")" == "$(shasum -a 256 "$1" | awk '{print $1}')" ]] \
    && ! grep -qE '（待填）|（脚本填）' "$1"
}

if [[ "${MODE}" == reopen ]]; then
  for FORMAL in "$@"; do
    MARK="$(mark_path "${FORMAL}")" || { echo "ERROR: 算不出记号路径 (不在 git 仓库里?): ${FORMAL}" >&2; exit 2; }
    rm -f "${MARK}"
    echo "REOPENED=${FORMAL}"
  done
  exit 0
fi

if [[ "${MODE}" == wait ]]; then
  DEADLINE=$(( $(date +%s) + ${PUBLISH_WAIT_S:-540} ))
  while :; do
    PENDING=()
    for FORMAL in "$@"; do
      is_published "${FORMAL}" || PENDING+=("${FORMAL}")
    done
    if [[ ${#PENDING[@]} -eq 0 ]]; then
      printf 'PUBLISHED=%s\n' "$@"
      exit 0
    fi
    if [[ $(date +%s) -ge ${DEADLINE} ]]; then
      printf 'PENDING=%s\n' "${PENDING[@]}"
      echo "还有 ${#PENDING[@]} 份没转正, 再跑一次 --wait 接着等" >&2
      exit 5
    fi
    sleep 15
  done
fi

if [[ ${CHECK} -eq 1 ]]; then
  is_published "${FORMAL}" && { echo "PUBLISHED=${FORMAL}"; exit 0; }
  echo "还没转正, 或转正后改过, 或还有「（待填）」「（脚本填）」: ${FORMAL}; 按没交处理" >&2
  exit 5
fi

[[ -s "${DRAFT}" ]] || { echo "ERROR: 草稿不存在或为空: ${DRAFT}（完整内容先写进草稿）" >&2; exit 2; }
FORMAL_DIR="$(dirname "${FORMAL}")"
ORDER_FILE="$(dirname "${FORMAL_DIR}")/orders/$(basename "${FORMAL}")"
if [[ "$(basename "${FORMAL_DIR}")" == receipts && -f "${ORDER_FILE}" && "${FORMAL}" =~ -(review|crossmodel)\.md$ ]]; then
  :
elif [[ "$(basename "${FORMAL_DIR}")" == receipts && -f "${ORDER_FILE}" ]]; then
  "${PY}" "${SCRIPT_DIR}/check_receipt.py" facts "$(dirname "$(dirname "${FORMAL_DIR}")")" "${ORDER_FILE}" "${DRAFT}" /tmp \
    || { echo "ERROR: 回执草稿的机械字段没填成, 按上面的报错补齐后重跑: ${DRAFT}" >&2; exit 2; }
else
  "${PY}" "${SCRIPT_DIR}/check_report.py" --fill "${FORMAL}" "${DRAFT}" \
    || { echo "ERROR: 报告草稿的机械字段没填成, 按上面的报错补齐后重跑: ${DRAFT}" >&2; exit 2; }
fi
if grep -q '（待填）' "${DRAFT}"; then
  echo "ERROR: 草稿里还有「（待填）」占位, 填完再转正: ${DRAFT}" >&2
  exit 2
fi
if grep -q '（脚本填）' "${DRAFT}"; then
  echo "ERROR: 草稿里还有「（脚本填）」占位, 由脚本填的机械字段没填上: ${DRAFT}" >&2
  exit 2
fi
if ! "${PY}" "${SCRIPT_DIR}/check_report.py" "${FORMAL}" "${DRAFT}" >&2; then
  echo "ERROR: 草稿不合本角色报告的必填项, 按上面每条 FAIL 改草稿后重跑: ${DRAFT}" >&2
  exit 2
fi

TOP="$(git -C "$(dirname "${FORMAL}")" rev-parse --show-toplevel 2>/dev/null)" || {
  echo "ERROR: 正式路径不在 git 仓库里, 记号无处可放: ${FORMAL}" >&2
  exit 2
}
REAL="$(cd "$(dirname "${FORMAL}")" && pwd -P)/$(basename "${FORMAL}")"
REL="${REAL#"${TOP}"/}"
[[ "${REL}" != "${REAL}" ]] || { echo "ERROR: 算不出正式路径在仓库里的相对位置: ${REAL}" >&2; exit 2; }
MARK_DIR="${TOP}/.dispatch/published"
MARK="${MARK_DIR}/${REL//\//__}.sha256"
mkdir -p "${MARK_DIR}"

rm -f "${MARK}"
mv -f "${DRAFT}" "${FORMAL}"
SHA="$(shasum -a 256 "${FORMAL}" | awk '{print $1}')"
[[ -n "${SHA}" ]] || { echo "ERROR: 算不出正式文件的哈希: ${FORMAL}" >&2; exit 2; }
printf '%s\n' "${SHA}" >"${MARK}.tmp"
mv -f "${MARK}.tmp" "${MARK}"
echo "PUBLISHED=${FORMAL}"
