#!/usr/bin/env bash
# dispatch-followup.sh <FEAT_WT> <工单绝对路径> <续发文字> [--timeout <秒>] [--dry-run]
# 给 DSH 图形会话里还在跑或已交回的那位经理再发一条提示, 叫回原经理接着做同一张工单 (agent-framework/rules/dispatch-standards.md 的 每张工单一个经理)。
# 会话编号取投递记号 <FEAT_WT>/.dispatch/receipts/<工单同名>-dispatched.txt 的 session= 行 (dispatch-manager.sh 走 DSH 路线投递时写);
# 发送后等回执 <FEAT_WT>/.dispatch/receipts/<工单同名>.md 在发送之后重新转正才退出, 结果仍只认回执文件。主线后台跑它、结束回合, 完成通知回来跑 dispatch-manager.sh --check。
# 投递件与等待写法见同目录 dsh-gui-dispatch.sh, 接收端见 .dsh/plugins/zda-dispatch-rule.mjs。
#
# Exit codes:
#   0 = 回执已在续发之后重新转正
#   2 = 参数错 / 工单或投递记号不存在 / 投递记号没有 session= 行 (不是 DSH 路线或插件版本旧)
#   3 = 投递失败 (端点非 202, 或会话已不存在)
#   5 = 等待窗口到点且连续无文件活动, 回执没有重新转正
#   7 = 原经理在本次续发之后又转正了提问文件 <回执同名去掉 .md>-question.md, 打印提问全文, 主线再用本脚本答复
#   8 = 原经理会话在续发之后出错或被中止结束而回执没重新转正 (同 dsh-gui-dispatch.sh 的 8), 按派发链路故障报用户

set -uo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/../../core/scripts" && pwd)/controlled-common.sh" && follow_worktree_framework "$@"
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/dsh-gui-dispatch.sh"

usage() { echo "usage: dispatch-followup.sh <FEAT_WT> <工单绝对路径> <续发文字> [--timeout <秒>] [--dry-run]" >&2; exit 2; }
[[ $# -ge 3 ]] || usage
FEAT_WT="$1"; ORDER="$2"; MESSAGE="$3"; shift 3
TIMEOUT=7200; DRY=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --timeout) [[ $# -ge 2 ]] || usage; TIMEOUT="$2"; shift 2 ;;
    --dry-run) DRY=1; shift ;;
    *) usage ;;
  esac
done
[[ "${TIMEOUT}" =~ ^[0-9]+$ ]] || { echo "ERROR: --timeout 要是秒数" >&2; exit 2; }
[[ -d "${FEAT_WT}" ]] || { echo "ERROR: 工作区不存在: ${FEAT_WT}" >&2; exit 2; }
[[ -f "${ORDER}" ]] || { echo "ERROR: 工单不存在: ${ORDER}" >&2; exit 2; }
[[ -n "${MESSAGE// /}" ]] || { echo "ERROR: 续发文字为空" >&2; exit 2; }
FEAT_WT="$(cd "${FEAT_WT}" && pwd)"
RECEIPT="${FEAT_WT}/.dispatch/receipts/$(basename "${ORDER}")"
MARK="${RECEIPT%.md}-dispatched.txt"
[[ -f "${MARK}" ]] || { echo "ERROR: 投递记号不存在: ${MARK} (这张工单没投递过)" >&2; exit 2; }
SESSION="$(sed -n 's/^session=//p' "${MARK}" | tail -n 1)"
[[ -n "${SESSION}" ]] || { echo "ERROR: 投递记号没有 session= 行: ${MARK} (不是 DSH 路线投递, 或投递时插件还不返回会话编号)" >&2; exit 2; }

if [[ ${DRY} -eq 1 ]]; then
  echo "=== dry-run: 不发送 ==="
  echo "会话     ${SESSION}"
  echo "回执     ${RECEIPT}"
  echo "超时     ${TIMEOUT}s"
  echo "续发文字 ${MESSAGE}"
  exit 0
fi

QUESTION="${RECEIPT%.md}-question.md"
ZDA_DISPATCH_QUESTION_FILE="${QUESTION}" dsh_gui_followup "${FEAT_WT}" "${SESSION}" "${MESSAGE}" "${RECEIPT}" "${TIMEOUT}"
rc=$?
if [[ ${rc} -eq 7 ]]; then
  echo "=== 原经理又提问: ${QUESTION} ==="
  cat "${QUESTION}"
fi
[[ ${rc} -eq 5 ]] && echo "等待超时: 窗口到点且连续无文件活动, 按停滞处置, 不等于跑完; 按 agent-framework/rules/dispatch-standards.md 的 派发后 报给用户" >&2
[[ ${rc} -eq 0 ]] && echo "=== 回执已重新转正: ${RECEIPT}，跑 dispatch-manager.sh --check 核内容 ==="
exit ${rc}
