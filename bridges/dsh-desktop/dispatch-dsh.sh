#!/usr/bin/env bash
# dispatch-dsh.sh <任务文件> [--dry-run] [--timeout <秒>]
# dispatch-dsh.sh <FEAT_WT> <工单绝对路径> [--dry-run] [--timeout <秒>] [--redispatch "<用户原话>"]
# dispatch-dsh.sh --crossmodel <FEAT_WT> <date-name> <本次具体资金风险> --scope <本批做的清单条目> [--local "<用户指定原话>"] --main-family anthropic|deepseek|google [--dry-run]
# dispatch-dsh.sh --crossmodel <FEAT_WT> --again [--round-approved "<用户原话>"] [--dry-run]
# dispatch-dsh.sh --crossmodel <FEAT_WT> --finish
#
# 投到 DSH 的唯一入口, 所有角色与综合审都走它: 给任务文件派该角色, 给工作区加工单按工单类型派开发经理或审核经理 (原样转给 dispatch-manager.sh,
# 工单校验、回执草稿、投递记号与回执校验都在那里), 以 --crossmodel 开头派综合审 (其后参数原样转给
# skills/zda/dispatch-cross-model.sh, 输入校验、交接词、报告编号、单独提交与格式核对都在那里)。
# 档位取角色定义的 model_tier。
#
# 把角色任务投进 DSH 图形界面会话并等报告。工作区与角色从任务文件路径反推；
# 派发包由 batch-dispatch.sh 先生成，本脚本只读不生成。投递件见同目录 dsh-gui-dispatch.sh，
# 接收端见 .dsh/plugins/zda-dispatch-rule.mjs。
# DSH 会话标题取任务文件名去掉开头时间戳的那段 (<组名>-<角色名>)。
#
# 主线后台跑它、结束回合，完成通知回来再核报告。
#
# Exit codes:
#   0 = 报告已落盘
#   2 = 参数/路径/派发包/档位错 (派经理时退出码同 dispatch-manager.sh)
#   3 = 投递失败
#   4 = 同一派发包已有实例在跑
#   5 = 等待窗口到点且连续无文件活动, 报告仍未转正
#   8 = 被派会话出错或被中止结束而报告没转正 (同 dsh-gui-dispatch.sh 的 8), 按派发链路故障报用户

# 启动快照: 执行 mktemp 副本, 运行中改原文件不影响本进程; 副本启动即删, 路径仍按原文件求
if [[ "${BASH_SOURCE[0]}" == "${0}" && "${DISPATCH_SNAPSHOT_FILE:-}" != "${BASH_SOURCE[0]}" ]]; then
  SNAPSHOT="$(mktemp "${TMPDIR:-/tmp}/dispatch-snapshot.XXXXXX")" && cp "${BASH_SOURCE[0]}" "${SNAPSHOT}" \
    && DISPATCH_SNAPSHOT_ORIG="${BASH_SOURCE[0]}" DISPATCH_SNAPSHOT_FILE="${SNAPSHOT}" exec "${BASH}" "${SNAPSHOT}" "$@"
  [[ -n "${SNAPSHOT:-}" ]] && rm -f "${SNAPSHOT}"
  echo "WARN: 启动快照失败, 直接运行原文件" >&2
fi
SELF_PATH="${BASH_SOURCE[0]}"
if [[ -n "${DISPATCH_SNAPSHOT_FILE:-}" && "${DISPATCH_SNAPSHOT_FILE}" == "${BASH_SOURCE[0]}" ]]; then
  SELF_PATH="${DISPATCH_SNAPSHOT_ORIG}"
  rm -f "${DISPATCH_SNAPSHOT_FILE}"
fi
unset DISPATCH_SNAPSHOT_ORIG DISPATCH_SNAPSHOT_FILE SNAPSHOT

set -uo pipefail
source "$(cd "$(dirname "${SELF_PATH}")" && pwd)/controlled-common.sh" && follow_worktree_framework "$@"

REPO="$(cd "$(dirname "${SELF_PATH}")/../.." && pwd)"
DEFAULT_TIMEOUT=7200
source "$REPO/agent-framework/scripts/dsh-gui-dispatch.sh"

usage() {
  echo "usage: dispatch-dsh.sh <任务文件> [--dry-run] [--timeout <秒>]" >&2
  echo "       dispatch-dsh.sh <FEAT_WT> <工单绝对路径> [--dry-run] [--timeout <秒>] [--redispatch \"<用户原话>\"]" >&2
  echo "       dispatch-dsh.sh --crossmodel <FEAT_WT> <date-name> <本次具体资金风险> --scope <本批做的清单条目> [--local \"<用户指定原话>\"] --main-family anthropic|deepseek|google [--dry-run]" >&2
  echo "       dispatch-dsh.sh --crossmodel <FEAT_WT> --again [--round-approved \"<用户原话>\"] [--dry-run]" >&2
  echo "       dispatch-dsh.sh --crossmodel <FEAT_WT> --finish" >&2
}

if [[ "${1:-}" == --crossmodel ]]; then
  shift
  exec bash "$REPO/agent-framework/skills/zda/dispatch-cross-model.sh" "$@"
fi
if [[ -n "${DSH_SESSION_ID:-}" ]]; then
  echo "ERROR: 主线就在 DSH 会话里 (DSH_SESSION_ID 已设), 子代理只走本端: 两位经理与各角色照派发包用本端子代理工具派" >&2
  echo "  (subagent_strong / subagent_fast, 档位按角色 model_tier);" >&2
  echo "  经理用 dispatch-manager.sh <FEAT_WT> <工单> --print-prompt 取提示词; 见 agent-framework/rules/dispatch-standards.md 的 子代理走哪条路线" >&2
  exit 2
fi
if [[ $# -ge 2 && -d "$1" && "$2" != -* ]]; then
  exec bash "$REPO/agent-framework/scripts/dispatch-manager.sh" "$@"
fi

TASK_FILE=""; DRY_RUN=0; TIMEOUT="$DEFAULT_TIMEOUT"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run) DRY_RUN=1; shift ;;
    --timeout) TIMEOUT="${2:-}"; shift 2 ;;
    -*) echo "ERROR: 未知参数: $1" >&2; usage; exit 2 ;;
    *)
      if [[ -z "$TASK_FILE" ]]; then TASK_FILE="$1"; else usage; exit 2; fi
      shift ;;
  esac
done
[[ -n "$TASK_FILE" ]] || { usage; exit 2; }
[[ "$TIMEOUT" =~ ^[0-9]+$ ]] || { echo "ERROR: --timeout 要给正整数秒" >&2; exit 2; }

[[ -f "$TASK_FILE" ]] || { echo "ERROR: 任务文件不存在: $TASK_FILE" >&2; exit 2; }
TASK_FILE="$(cd "$(dirname "$TASK_FILE")" && pwd)/$(basename "$TASK_FILE")"

TASKS_DIR="$(dirname "$TASK_FILE")"
if [[ "$(basename "$TASKS_DIR")" != "tasks" || "$(basename "$(dirname "$TASKS_DIR")")" != ".dispatch" ]]; then
  echo "ERROR: 任务文件不在 <FEAT_WT>/.dispatch/tasks/ 下，推不出工作区: $TASK_FILE" >&2
  exit 2
fi
FEAT_WT="$(cd "$TASKS_DIR/../.." && pwd)"

TASK_NAME="$(basename "$TASK_FILE" .md)"
ROLE=""
for role_file in "$REPO/agent-framework/agents"/*.md; do
  cand="$(basename "$role_file" .md)"
  [[ "$TASK_NAME" == *"-$cand" ]] || continue
  [[ ${#cand} -gt ${#ROLE} ]] && ROLE="$cand"
done
if [[ -z "$ROLE" ]]; then
  echo "ERROR: 从文件名推不出角色，末尾要是 -<角色名>: $TASK_NAME" >&2
  exit 2
fi
ROLE_DEF="$REPO/agent-framework/agents/$ROLE.md"

TIER="$(awk '/^---$/{n++;next} n==1 && /^model_tier:/{print $2;exit}' "$ROLE_DEF")"
if [[ "$TIER" != "fast" && "$TIER" != "strong" ]]; then
  echo "ERROR: $ROLE 的 model_tier 是 '${TIER:-未标注}'，只认 strong 或 fast" >&2
  exit 2
fi

PACKET_DIR="$FEAT_WT/.dispatch/$TASK_NAME"
PACKET="$PACKET_DIR/$ROLE-packet.md"
[[ -f "$PACKET" ]] || {
  echo "ERROR: 派发包不存在: $PACKET" >&2
  echo "  先跑 bash $REPO/agent-framework/scripts/batch-dispatch.sh $FEAT_WT 生成" >&2
  exit 2; }
[[ "$TASK_FILE" -nt "$PACKET" ]] && {
  echo "ERROR: 派发包比任务文件旧，任务改过但没重新生成包: $PACKET" >&2
  exit 2; }

REPORT="$PACKET_DIR/$ROLE-report.md"
TASK_LABEL="$(printf '%s' "$TASK_NAME" | sed -E 's/^[0-9]{4}-[0-9]{2}-[0-9]{2}-[0-9]{4}-//')"
PROMPT="${TASK_LABEL}
读 ${PACKET}，严格按它执行。报告随写随存在包里给的草稿路径，全部做完后最后一次工具调用必须是包里给的转正命令，转正成功再回复；不直接写正式报告路径。回复第一行原样写「任务名：${TASK_LABEL}」。"

if [[ $DRY_RUN -eq 1 ]]; then
  echo "=== dry-run: 不发送 ==="
  echo "task file      $TASK_FILE"
  echo "推出的工作区   $FEAT_WT"
  echo "推出的角色     $ROLE"
  echo "派发档位       ${TIER}"
  echo "packet         $PACKET"
  echo "report         $REPORT"
  echo "=== 将要投递的任务文本 ==="
  printf '%s\n' "$PROMPT"
  exit 0
fi

[[ -e "$REPORT" ]] && { echo "ERROR: 报告已存在，先挪走再派: $REPORT" >&2; exit 2; }

LOCK="$PACKET_DIR/.running.lock"
if [[ -f "$LOCK" ]]; then
  OLD_PID="$(head -n 1 "$LOCK" 2>/dev/null)"
  if [[ -n "$OLD_PID" ]] && kill -0 "$OLD_PID" 2>/dev/null; then
    echo "ERROR: 同一派发包已有实例在跑（PID ${OLD_PID}）: $PACKET" >&2
    exit 4
  fi
  rm -f "$LOCK"
fi
printf '%s\n' "$$" >"$LOCK"
trap 'rm -f "$LOCK"' EXIT

dsh_gui_dispatch "$FEAT_WT" "$TASK_LABEL" "$PROMPT" "$REPORT" "$TIMEOUT" "${TIER}"
rc=$?
if [[ ${rc} -eq 5 ]]; then
  echo "等待超时: 窗口到点且连续无文件活动, 按停滞处置, 不等于跑完; 按 agent-framework/rules/dispatch-standards.md 的 派发后 报给用户" >&2
fi
if [[ $rc -eq 0 ]]; then
  echo "=== 报告已落盘: $REPORT ==="
  echo "下一步核对实际改动，报告不是完成证明："
  echo "  bash $REPO/agent-framework/scripts/dispatch-check.sh $FEAT_WT --files <指派文件逗号分隔>"
fi

exit $rc
