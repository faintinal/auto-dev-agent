#!/usr/bin/env bash
# dispatch-manager.sh <FEAT_WT> <工单文件绝对路径> [--dry-run] [--timeout <秒>]
# dispatch-manager.sh <FEAT_WT> <工单文件绝对路径> --print-prompt | --check | --check-draft | --fill-facts
# 以上两种投递形态都可加 --redispatch "<用户定重派的原话>": 这张工单投递过、原经理叫不回来 (会话没了、续发送不到) 且用户定了重派时用;
#   没做完中断的先续发叫回原经理 (agent-framework/rules/dispatch-standards.md 的 每张工单一个经理),
#   先把投递记号、已转正回执、回执草稿与提交信息文件挪进 <回执目录>/superseded/<工单同名>-<时刻>/ 并记下用户原话, 再照常投递.
# 工单类型 (文件名末段) 决定派给谁: build / fix 给开发经理 (dev-manager, 回执模板 receipt.md, 回执由 check_receipt.py 核);
#   review / crossmodel 给审核经理 (review-manager, 回执模板 review-receipt.md, 回执由 check_review_receipt.py 核, 没有 --fill-facts 要填的字段).
#
# --print-prompt: 本端模型路线用。同样校验工单, 打印 RECEIPT=<回执路径> 与派发提示词, 不投递.
# --check: 本端模型路线收通知时用。回执已转正且没有「（待填）」「（脚本填）」再核回执内容, 全过 exit 0;
#   开发经理回执核过 (本端 --check 与 DSH 路线回执落盘) 后自动跑一次 change_tier.py 打出分界判定;
#   没转正 exit 5; 内容不合格 exit 6, 把报错原文发回原经理补回执草稿、重新转正, 不新派.
# --fill-facts: 把回执草稿里的机械字段 (判据脚本、落地自检与三道门禁各行、清单留痕、--rerun-touched、「## 提交」整节)
#   按派单以来的门禁日志 (/tmp 下归档)、变异留痕与 git 状态填成实际值, 每次整行重写; 取哪些记录见 check_receipt.py 的 facts 段.
#   填不了 (没有投递记号、草稿缺节) exit 2. 开发经理只填「（待填）」, 不手抄也不手改这些字段.
# --check-draft: 开发经理转正前自检回执草稿: 先同 --fill-facts 填事实, 再做同 --check 的内容校验, 全过 exit 0, 不合格 exit 6 按报错改草稿.
#   publish-artifact.sh 转正回执前同样再填一次事实.
# DSH 路线等到回执转正后同样核回执内容, 不合格 exit 6. 回执内容校验项见 check_receipt.py 的 receipt 段
# (节名照模板、该跑的门禁跑过、完成与非 0 退出码不并存、对照表两向齐全且原文对得上行号、提交信息文件写了、
# 不碰 delivery-records/、不写「用户已同意」、代码块不超过 10 行等).
#
# 把一张工单投进 DSH 图形界面会话并等回执 (主线统一经 dispatch-dsh.sh <FEAT_WT> <工单> 调到这里,
# 开发经理按 strong 档派)。Claude Code 与 DSH 主线后台跑它、结束回合，
# 完成通知回来再核回执。投递件见同目录 dsh-gui-dispatch.sh。
#
# 工单校验 (--print-prompt 同样做, 不过即 exit 2): 含「## 干什么」「## 材料在哪」「## 不给什么」三节;
# 「## 干什么」不提工作区外的内容 (主仓库、agent-framework/、business-knowledge/、lessons/、backlog.md、
# requirements.txt 或工作区外的绝对路径); 不留「## 干完回传什么」节; 另按 check_receipt.py 的 order 段核
# (文件名与首行类型、「材料在哪」四个绝对路径、fix 工单不写坐标、提交号与「清单第 N 条」现查得到、
# 工作区未提交改动都列进「材料在哪」、不写 rg / grep -P / 全项目 / 完整矩阵), 不过即 exit 2 并逐条打印该怎么改。
# 回执路径由脚本推导: <FEAT_WT>/.dispatch/receipts/<工单同名>.md。
# 投递 (含 --print-prompt) 时在回执同目录记投递记号 <工单同名>-dispatched.txt (派单时 HEAD、时刻、路线, DSH 路线另记 session=<会话编号> 供 dispatch-followup.sh 续发);
# 记号在就拒发 exit 2: 主线会话重开后不重跑、一张工单只派一路, 只等回执转正, 中断了续发叫回原经理, 原经理叫不回来且用户定了重派才带 --redispatch; 投递失败 (exit 2/3) 时脚本自己删记号.
# 工单涉及 app/web/templates、app/web/static、web-preview/、前端或页面时, 提示词要求开工前完整读取前端规范.
#
# Exit codes:
#   0 = 回执已落盘、填完且内容校验通过（骨架里还有「（待填）」「（脚本填）」的按 5 算）; --fill-facts 已填
#   2 = 参数/路径/工单/环境错 / 这张工单已投递过 / --fill-facts 填不了
#   3 = 投递失败（端点非 202）
#   5 = 等待窗口到点且连续无文件活动, 回执仍未转正
#   6 = 回执已转正但内容校验不过（逐条打印在哪、该怎么改）
#   7 = DSH 路线经理中途转正了提问文件 <回执同名去掉 .md>-question.md, 打印提问全文; 主线答复用 dispatch-followup.sh 续发给原经理, 投递记号保留
#   8 = DSH 路线经理会话出错或被中止结束而回执没转正 (同 dsh-gui-dispatch.sh 的 8), 按派发链路故障报用户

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
source "$REPO/agent-framework/scripts/dsh-gui-dispatch.sh"

DEFAULT_TIMEOUT=7200
usage() {
  echo "usage: dispatch-manager.sh <FEAT_WT> <工单文件绝对路径> [--dry-run] [--timeout <秒>]" >&2
  echo "       dispatch-manager.sh <FEAT_WT> <工单文件绝对路径> --print-prompt | --check | --check-draft | --fill-facts" >&2
  echo "       投递形态另可加 --redispatch \"<用户定重派的原话>\"" >&2
}

FEAT_WT=""; ORDER=""; DRY=0; TIMEOUT="$DEFAULT_TIMEOUT"; LOCAL_MODE=""; REDISPATCH=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run) DRY=1; shift ;;
    --print-prompt|--check|--check-draft|--fill-facts) LOCAL_MODE="$1"; shift ;;
    --timeout) TIMEOUT="${2:-}"; shift 2 ;;
    --redispatch) [[ $# -ge 2 && -n "${2// /}" ]] || { echo "ERROR: --redispatch 后面写用户定重派的原话" >&2; exit 2; }
      REDISPATCH="${2//$'\n'/ }"; shift 2 ;;
    -*) echo "ERROR: 未知参数: $1" >&2; usage; exit 2 ;;
    *)
      if [[ -z "$FEAT_WT" ]]; then FEAT_WT="$1"
      elif [[ -z "$ORDER" ]]; then ORDER="$1"
      else usage; exit 2
      fi
      shift ;;
  esac
done
[[ -n "$FEAT_WT" && -n "$ORDER" ]] || { usage; exit 2; }
[[ "$TIMEOUT" =~ ^[0-9]+$ ]] || { echo "ERROR: --timeout 要给正整数秒" >&2; exit 2; }

[[ -d "$FEAT_WT" ]] || { echo "ERROR: 工作区不存在: $FEAT_WT" >&2; exit 2; }
FEAT_WT="$(cd "$FEAT_WT" && pwd)"
git -C "$FEAT_WT" rev-parse --git-dir >/dev/null 2>&1 || { echo "ERROR: 不是 git 工作区: $FEAT_WT" >&2; exit 2; }
[[ -f "$ORDER" ]] || { echo "ERROR: 工单不存在: $ORDER" >&2; exit 2; }
[[ "$ORDER" = /* ]] || { echo "ERROR: 工单要给绝对路径: $ORDER" >&2; exit 2; }

MISSING=""
for SEC in "## 干什么" "## 材料在哪" "## 不给什么"; do
  grep -qF "$SEC" "$ORDER" || MISSING="$MISSING $SEC"
done
[[ -z "$MISSING" ]] || { echo "ERROR: 工单缺节:$MISSING" >&2; exit 2; }

TASK_SECTION="$(awk '/^## 干什么/{active=1; next} active && /^## /{exit} active{print}' "${ORDER}")"
OUTSIDE_HITS=""
for TOKEN in "主仓库" "agent-framework/" "business-knowledge/" "lessons/" "backlog.md" "requirements.txt"; do
  grep -qF -- "${TOKEN}" <<< "${TASK_SECTION}" && OUTSIDE_HITS="${OUTSIDE_HITS} ${TOKEN}"
done
while IFS= read -r ABS_PATH; do
  [[ "${ABS_PATH}" == "${FEAT_WT}" || "${ABS_PATH}" == "${FEAT_WT}/"* ]] || OUTSIDE_HITS="${OUTSIDE_HITS} ${ABS_PATH}"
done < <(grep -oE -- "${REPO}(/[^[:space:]\`'\"）)，。；]*)?" <<< "${TASK_SECTION}")
if [[ -n "${OUTSIDE_HITS}" ]]; then
  echo "ERROR: 工单「## 干什么」节提到了工作区外的内容，命中:${OUTSIDE_HITS}" >&2
  echo "  开发经理写不进工作区外。主仓库的框架、规则、检查脚本、技能、依赖清单由主线自己改，放在派开发经理之前或开发经理回来之后；主仓库路径只写进「## 材料在哪」；不做的范围统一写「工作区外的文件一律不碰」" >&2
  exit 2
fi

case "$(basename "${ORDER}")" in
  *-build.md|*-fix.md) ROLE=dev-manager; ROLE_CN=开发经理 ;;
  *-review.md|*-crossmodel.md) ROLE=review-manager; ROLE_CN=审核经理 ;;
  *-audit.md) echo "ERROR: 决策复核不发工单, 主线照 phase-2-build-review.md 第 11 步直接派 decision-auditor: ${ORDER}" >&2; exit 2 ;;
  *) echo "ERROR: 工单文件名要以 -build / -fix / -review / -crossmodel .md 结尾: ${ORDER}" >&2; exit 2 ;;
esac
RECEIPT="$FEAT_WT/.dispatch/receipts/$(basename "$ORDER")"
ORDER_LABEL="$(basename "$ORDER" .md)"
DISPATCH_MARK="${RECEIPT%.md}-dispatched.txt"
source "${REPO}/agent-framework/scripts/controlled-common.sh"
PY="$(project_python)" || exit 2
CHECKER="${REPO}/agent-framework/scripts/check_receipt.py"
REVIEW_CHECKER="${REPO}/agent-framework/scripts/check_review_receipt.py"
[[ -f "${CHECKER}" ]] || { echo "ERROR: 缺少回执校验脚本: ${CHECKER}" >&2; exit 2; }
if [[ "${LOCAL_MODE}" != "--check" && "${LOCAL_MODE}" != "--check-draft" && "${LOCAL_MODE}" != "--fill-facts" ]]; then
  if ! ORDER_ERRORS="$("${PY}" "${CHECKER}" order "${FEAT_WT}" "${ORDER}")"; then
    echo "ERROR: 工单校验不通过, 改好工单再派:" >&2
    printf '%s\n' "${ORDER_ERRORS}" | sed 's#^ERROR: #  #' >&2
    exit 2
  fi
fi
mkdir -p "$(dirname "$RECEIPT")" || { echo "ERROR: 建不了回执目录" >&2; exit 2; }

FRONTEND_RULES="${REPO}/agent-framework/rules/frontend-standards.md"
[[ -f "${FRONTEND_RULES}" ]] || { echo "ERROR: 缺少前端页面规范" >&2; exit 2; }
GATE_REPAIR_RULES="$(awk '/^#### 门禁阻断处置$/{active=1} active && /^#### 门禁执行与诊断$/{exit} active{print}' "${REPO}/agent-framework/rules/ops-manual.md")"
[[ -n "${GATE_REPAIR_RULES}" ]] || { echo "ERROR: 缺少门禁阻断处置规则" >&2; exit 2; }
RECEIPT_TPL="${REPO}/agent-framework/templates/receipt.md"
[[ "${ROLE}" == review-manager ]] && RECEIPT_TPL="${REPO}/agent-framework/templates/review-receipt.md"
[[ -f "${RECEIPT_TPL}" ]] || { echo "ERROR: 缺少回执模板: ${RECEIPT_TPL}" >&2; exit 2; }
seed_receipt_draft() {
  local draft="${RECEIPT%.md}-draft.md" title
  [[ -e "${draft}" ]] && return 0
  title="$(head -n 1 "${ORDER}" | sed -E 's/^# 工单[ ：:]*/# 回执：/')（工单 ${ORDER_LABEL}）"
  { printf '%s\n' "${title}"
    tail -n +2 "${RECEIPT_TPL}" | awk -v p="${RECEIPT%.md}-commit-msg.txt" \
      '{ i = index($0, "<COMMIT_MSG>"); if (i) $0 = substr($0, 1, i - 1) p substr($0, i + 12); print }'
  } >"${draft}" || { echo "ERROR: 建不了回执草稿: ${draft}" >&2; exit 2; }
}
# refuse_redispatch: 这张工单投递过就拒发
refuse_redispatch() {
  [[ -e "${DISPATCH_MARK}" ]] || return 0
  echo "ERROR: 这张工单已投递过（投递记号 ${DISPATCH_MARK}: $(tr '\n' ' ' <"${DISPATCH_MARK}")）" >&2
  echo "  主线会话重开后不重跑派发脚本、一张工单只派一路: 只等回执转正（本端路线收通知后跑 --check）; 没做完中断的排除障碍后续发叫回原经理 (agent-framework/rules/dispatch-standards.md 的 每张工单一个经理), 原经理叫不回来且用户定了重派才原命令加 --redispatch \"<用户原话>\"" >&2
  exit 2
}
# supersede_previous: --redispatch 时把上一路的记号、回执、草稿与提交信息文件挪进 superseded/ 并记下用户原话
supersede_previous() {
  [[ -n "${REDISPATCH}" ]] || return 0
  [[ -e "${DISPATCH_MARK}" || -e "${RECEIPT}" ]] || { echo "ERROR: --redispatch 只用于投递过的工单: 没有投递记号也没有回执 (${DISPATCH_MARK})" >&2; exit 2; }
  local dest f
  dest="$(dirname "${RECEIPT}")/superseded/${ORDER_LABEL}-$(date '+%Y%m%d-%H%M%S')"
  mkdir -p "${dest}" || { echo "ERROR: 建不了 ${dest}" >&2; exit 2; }
  for f in "${DISPATCH_MARK}" "${RECEIPT}" "${RECEIPT%.md}-draft.md" "${RECEIPT%.md}-commit-msg.txt"; do
    [[ -e "${f}" ]] && { mv "${f}" "${dest}/" || { echo "ERROR: 挪不走 ${f}" >&2; exit 2; }; }
  done
  printf 'redispatch=%s\ntime=%s\n' "${REDISPATCH}" "$(date '+%Y-%m-%d %H:%M:%S')" >"${dest}/redispatch.txt" \
    || { echo "ERROR: 写不了 ${dest}/redispatch.txt" >&2; exit 2; }
  echo "上一路已挪进 ${dest}"
}
write_dispatch_mark() {
  printf 'head=%s\ntime=%s\nroute=%s\n' "$(git -C "${FEAT_WT}" rev-parse HEAD)" "$(date '+%Y-%m-%d %H:%M:%S')" "$1" >"${DISPATCH_MARK}" \
    || { echo "ERROR: 写不了投递记号: ${DISPATCH_MARK}" >&2; exit 2; }
}
# fill_facts: 回执草稿的机械字段按派单以来的日志与记录填成实际值, 填不了返回 2
fill_facts() {
  local draft="${RECEIPT%.md}-draft.md"
  [[ -f "${draft}" ]] || { echo "ERROR: 回执草稿不存在: ${draft}" >&2; return 2; }
  [[ "${ROLE}" == review-manager ]] && return 0
  "${PY}" "${CHECKER}" facts "${FEAT_WT}" "${ORDER}" "${draft}" /tmp && return 0
  echo "ERROR: 回执草稿的机械字段没填成: ${draft}; 按上面的报错补齐后重跑 --fill-facts" >&2
  return 2
}
# validate_receipt <回执或草稿>: 内容校验, 不过返回 6 并打印报错
validate_receipt() {
  local head="" out
  if [[ "${ROLE}" == review-manager ]]; then
    out="$("${PY}" "${REVIEW_CHECKER}" "${FEAT_WT}" "${ORDER}" "$1" "${RECEIPT_TPL}")" && return 0
    echo "回执内容校验不过: $1" >&2
    printf '%s\n' "${out}" | sed 's#^ERROR: #  #' >&2
    echo "  按上面逐条改回执草稿 ${RECEIPT%.md}-draft.md 再用 publish-artifact.sh 转正; 主线收到时把报错原文发回原审核经理补" >&2
    return 6
  fi
  [[ -f "${DISPATCH_MARK}" ]] && head="$(sed -n 's/^head=//p' "${DISPATCH_MARK}" | head -n 1)"
  if [[ -n "${head}" ]]; then
    out="$("${PY}" "${CHECKER}" receipt "${FEAT_WT}" "${ORDER}" "$1" "${RECEIPT_TPL}" --dispatch-head "${head}")"
  else
    out="$("${PY}" "${CHECKER}" receipt "${FEAT_WT}" "${ORDER}" "$1" "${RECEIPT_TPL}")"
  fi
  local rc=$?
  [[ ${rc} -eq 0 ]] && return 0
  echo "回执内容校验不过: $1" >&2
  printf '%s\n' "${out}" | sed 's#^ERROR: #  #' >&2
  echo "  按上面逐条改回执草稿 ${RECEIPT%.md}-draft.md 再用 publish-artifact.sh 转正; 主线收到时把这些报错原文发回原开发经理补, 不新派开发经理" >&2
  return 6
}
FRONTEND_LINE="任务涉及前端页面或预览工具时, 开工前完整读取 ${FRONTEND_RULES}; 其余任务无需读取。"
if grep -qE 'app/web/templates|app/web/static|web-preview|前端|页面' "${ORDER}"; then
  FRONTEND_LINE="本工单涉及前端页面或预览工具, 开工前完整读取 ${FRONTEND_RULES}, 派给 coder 的任务文件同样写明。"
fi
DRAFT_RULES="回执草稿 ${RECEIPT%.md}-draft.md 已按模板建好骨架：照骨架把每处「（待填）」换成实际内容，不适用的写「不适用」与依据；随写随存；"
FINISH_RULES="转正前跑 bash $REPO/agent-framework/scripts/dispatch-manager.sh ${FEAT_WT} ${ORDER} --check-draft 自检，exit 6 按报错改草稿到 exit 0；全部做完后最后一次工具调用必须是 bash $REPO/agent-framework/scripts/publish-artifact.sh ${RECEIPT} 把草稿转正，转正成功再回复；不直接写 ${RECEIPT}。回复第一行原样写「工单：${ORDER_LABEL}」。"
if [[ "${ROLE}" == dev-manager ]]; then
  PROMPT_HEAD="第一条回复里同时发起读 $REPO/agent-framework/agents/dev-manager.md、工单 ${ORDER}、$REPO/agent-framework/rules/dispatch-standards.md 与 $REPO/lessons/agents/dev-manager.md，一次读完、不一个一个读，严格按角色定义与工单执行。开工跑 bash $REPO/agent-framework/scripts/check-list.sh --families none batch-dispatch.sh dispatch-check.sh lint-gate.sh coverage-gate.sh standards-gate.sh mutation-check.sh publish-artifact.sh safe-commit.sh check_receipt.py check_report.py 看这些脚本查什么、怎么用。"
  PROMPT="${PROMPT_HEAD}${DRAFT_RULES}「（脚本填）」的门禁退出码、失败次数、日志路径、测试范围、判据版本、落地自检计数、变异留痕与 --rerun-touched 结果、提交清单不手抄，跑 bash $REPO/agent-framework/scripts/dispatch-manager.sh ${FEAT_WT} ${ORDER} --fill-facts 由脚本按日志与记录填（--check-draft 与转正时也会重填）；${FINISH_RULES}

以下是本工单的执行边界:
${FRONTEND_LINE}

${GATE_REPAIR_RULES}"
else
  PROMPT_HEAD="第一条回复里同时发起读 $REPO/agent-framework/agents/review-manager.md、工单 ${ORDER}、$REPO/agent-framework/rules/review-standards.md、$REPO/agent-framework/rules/decision-rules.md、$REPO/agent-framework/rules/dispatch-standards.md 与 $REPO/lessons/agents/review-manager.md，一次读完、不一个一个读，严格按角色定义与工单执行。开工跑 bash $REPO/agent-framework/scripts/check-list.sh --families none batch-dispatch.sh check_dispatch_batch.py check_findings.py check_decisions.py dispatch-dsh.sh publish-artifact.sh lint-gate.sh coverage-gate.sh standards-gate.sh feat-squash.sh 看这些脚本查什么、怎么用。"
  PROMPT="${PROMPT_HEAD}${DRAFT_RULES}${FINISH_RULES}

以下是本工单的执行边界:
${FRONTEND_LINE}"
fi

print_tier() {
  [[ "${ROLE}" == dev-manager ]] || return 0
  local out
  if out="$("${PY}" "${REPO}/agent-framework/scripts/change_tier.py" "${FEAT_WT}")"; then
    echo "=== 分界判定 (phase-2-build-review.md 第 7 步, 快速改判完整的从第 8 步接着走) ==="
    printf '%s\n' "${out}" | head -n 12
  else
    echo "WARN: 分界判定没跑出结论, 主线手跑 change_tier.py ${FEAT_WT} 看报错" >&2
  fi
}
if [[ "${LOCAL_MODE}" == "--fill-facts" ]]; then
  fill_facts || exit 2
  exit 0
fi
if [[ "${LOCAL_MODE}" == "--check-draft" ]]; then
  fill_facts || exit 2
  validate_receipt "${RECEIPT%.md}-draft.md" || exit 6
  echo "回执草稿内容校验通过: ${RECEIPT%.md}-draft.md"
  exit 0
fi
if [[ "${LOCAL_MODE}" == "--check" ]]; then
  if dsh_artifact_published "${RECEIPT}" && ! grep -qE '（待填）|（脚本填）' "${RECEIPT}"; then
    echo "RECEIPT=${RECEIPT}"
    validate_receipt "${RECEIPT}" || exit 6
    echo "回执已转正"
    print_tier
    exit 0
  fi
  echo "回执还没转正或还有「（待填）」「（脚本填）」: ${RECEIPT}; 按没做完处理, 等下一次完成通知" >&2
  exit 5
fi
if [[ "${LOCAL_MODE}" == "--print-prompt" ]]; then
  supersede_previous
  [[ -e "$RECEIPT" ]] && { echo "ERROR: 回执已存在: $RECEIPT; 用户定了重派就原命令加 --redispatch \"<用户原话>\"" >&2; exit 2; }
  refuse_redispatch
  seed_receipt_draft
  write_dispatch_mark local
  echo "RECEIPT=${RECEIPT}"
  echo "=== 派发提示词（原样交给本端 ${ROLE} 子代理）==="
  printf '%s\n' "${PROMPT}"
  exit 0
fi

if [[ $DRY -eq 1 ]]; then
  echo "=== dry-run: 不发送 ==="
  echo "工作区   $FEAT_WT"
  echo "工单     $ORDER"
  echo "回执     $RECEIPT"
  echo "超时     ${TIMEOUT}s"
  echo "档位     strong"
  echo "标题     ${ROLE_CN} $ORDER_LABEL"
  echo "提示词   $PROMPT"
  exit 0
fi

supersede_previous
[[ -e "$RECEIPT" ]] && { echo "ERROR: 回执已存在: $RECEIPT; 用户定了重派就原命令加 --redispatch \"<用户原话>\"" >&2; exit 2; }
refuse_redispatch
seed_receipt_draft
write_dispatch_mark dsh

QUESTION="${RECEIPT%.md}-question.md"
QUESTION_RULES="中途卡在要主线拍板才能往下做的事时（不答就做不下去）：把问题写进提问草稿 ${QUESTION%.md}-draft.md（写清要主线定的问题、可选做法与各自影响、已做到哪），跑 bash $REPO/agent-framework/scripts/publish-artifact.sh ${QUESTION} 转正后结束本轮，不写回执；主线会把答复续发到本会话，收到后接着做同一张工单，再卡住照样提问。不卡后续的事项照旧写进回执「需要主线判的」，不为它提问。"
ZDA_DISPATCH_SESSION_FILE="${DISPATCH_MARK}" ZDA_DISPATCH_QUESTION_FILE="${QUESTION}" dsh_gui_dispatch "$FEAT_WT" "${ROLE_CN} $ORDER_LABEL" "$PROMPT

${QUESTION_RULES}" "$RECEIPT" "$TIMEOUT" strong
rc=$?
if [[ ${rc} -eq 2 || ${rc} -eq 3 ]]; then
  rm -f "${DISPATCH_MARK}"
fi
if [[ ${rc} -eq 0 ]]; then
  validate_receipt "${RECEIPT}" || rc=6
fi
[[ ${rc} -eq 0 ]] && print_tier
if [[ ${rc} -eq 5 ]]; then
  echo "等待超时: 窗口到点且连续无文件活动, 按停滞处置, 不等于跑完; 按 agent-framework/rules/dispatch-standards.md 的 派发后 报给用户" >&2
fi
if [[ ${rc} -eq 7 ]]; then
  echo "=== ${ROLE_CN}中途提问: ${QUESTION} ==="
  cat "${QUESTION}"
  echo "=== 答复: bash $REPO/agent-framework/scripts/dispatch-followup.sh ${FEAT_WT} ${ORDER} \"<答复>\"（后台跑，同样会在下一次提问或回执转正时返回） ==="
fi
if [[ $rc -eq 0 || $rc -eq 6 ]]; then
  echo "=== 回执已落盘: $RECEIPT ==="
  sed -n '/^## 状态/,/^## /p' "$RECEIPT" | head -5
  echo "（全文读回执）"
fi

exit $rc
