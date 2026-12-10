#!/usr/bin/env bash
# dispatch-cross-model.sh <worktree> <date-name> <本次具体资金风险> --scope <本批做的清单条目> [--local "<用户指定原话>"] --main-family anthropic|deepseek|google [--dry-run]
# dispatch-cross-model.sh <worktree> --again [--round-approved "<用户原话>"] [--dry-run]
# dispatch-cross-model.sh <worktree> --finish
#   --again: 照本工作区上一次派发的参数重派（每次实际派发时存到 <worktree>/.dispatch/crossmodel-args.txt）, 先打印沿用的资金风险与范围;
#     清单条目范围或资金风险变了 (用户加了清单条目、撤了机制) 不用它, 按完整参数派
# 轮次与范围跟专项审同一套: 最多 10 轮, 第 11 轮起要带 --round-approved "<用户原话>"; 第 3 轮起且上一轮核实表没有 critical
#   (check_decisions.py --prev-critical --kind combined 判) 时交接词只让审上一轮之后的改动 (git diff <上一轮派发时的代码树> HEAD),
#   每轮派发时的代码树记在 <worktree>/.dispatch/crossmodel-r<轮次>-tree.txt
#
# 审核经理经 agent-framework/scripts/dispatch-dsh.sh --crossmodel <下列参数> 调到这里, 不直接调本脚本。
# 校验输入 → 构造交接词 → 交给审核经理派成它的子代理 → 子代理回来后 --finish 核报告落盘。综合审查员一律是审核经理的子代理, 不另开会话:
#   不带 --local: 综合审团队是 DeepSeek, 审核经理在 DSH 里 (DSH_SESSION_ID 已设) 派 subagent_strong;
#     不在 DSH 会话里拒绝 (综合审团队选 DeepSeek 时主线把审核经理投进 DSH)。
#   --local "<用户选家族的原话>": 综合审团队是主线本端家族 (Claude Code 的 Claude) 时用, 派本端 strong 档通用子代理。
#   交接词落 <worktree>/.dispatch/crossmodel-r<轮次>-prompt.md, 派发状态落 .dispatch/crossmodel-local-state.txt, 打印交给子代理的那句话后 exit 0;
#   子代理回来后跑 --finish 做落盘核对、单独提交与格式校验。
# --main-family 记开发团队家族, 只写进报告。
#
# 输入校验：worktree 干净、main 基线之上恰好一个提交、验收清单存在、本批范围非空、severity 三档
# 从 review-standards 提取、已有报告不覆盖而是往后开一轮。
# --scope 里的数字 (日期 YYYY-MM-DD 除外) 逐个当清单条目号核: 验收清单里没有「**N.**」那条就拒绝 (整份写「全部」); 用户当场加的范围先写进清单再列进 --scope。
# 门禁核对: controlled-common.sh 的 gates_cover_code (不带 full): lint、写法检查与覆盖率 (带不带 --touched 都认) 最新一次对已提交代码都通过、
#   之后代码没再改; 不满足就拒绝派发 (--dry-run 只提示): 跑 lint-gate.sh && coverage-gate.sh --touched && standards-gate.sh 后再派
#   (收单不改代码, 与门禁先后不限)。全量检查只在实现与审核阶段收尾跑一次 (handoff.sh 3 核)。
# 主干之上要恰好一个提交: 由主线在发综合审工单前跑 feat-squash.sh 收单, 审核经理不跑, 不是一笔就写卡住交回主线。
# 报告落盘时 HEAD 或工作区 (reviews 目录以外) 与派发时不同就 exit 8: 交出综合审到审查开始前不动代码, 这份报告不作数, 改完按 --again 重派。
#
# 报告不是完成证明，跑完自己读那份报告。
# 报告落 <worktree>/delivery-records/reviews/<date-name>-crossmodel-review.md (第 1 轮), 再送一轮 (--again) 落 <date-name>-crossmodel-review-r<轮次>.md。
#
# Exit codes:
#   0 = 报告已转正落盘
#   2 = 参数错 / 输入校验不通过
#   3 = --finish 时报告不存在 (没审成, 不能当 0 finding)
# 报告落盘后由本脚本单独提交这一份 (safe-commit.sh), 下一张修复工单开工时工作区是干净的.
#   6 = 报告已落盘但 finding 格式不合 check_findings.py（逐条报出; 照报告内容处置前先让核实角色按原文对上计数）
#   7 = 报告已落盘、格式校验已跑 (结果照常打印), 但单独提交失败 (DSH 沙箱写不了主仓库 .git 时必然如此): 回执「需要主线判的」写明「综合审报告未提交, 由主线补提交」与报告路径, 主线用 safe-commit.sh 补提交
#   8 = 报告已落盘但派发后 HEAD 或工作区动过 (报告审的不是当前代码, 不提交、不作数)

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

set -euo pipefail
source "$(cd "$(dirname "${SELF_PATH}")/../../scripts" && pwd)/controlled-common.sh" && follow_worktree_framework "$@"

usage() {
  echo "usage: dispatch-dsh.sh --crossmodel <worktree> <date-name> <本次具体资金风险> --scope <本批做的清单条目> [--local \"<用户指定原话>\"] --main-family anthropic|deepseek|google [--dry-run]" >&2
  echo "       dispatch-dsh.sh --crossmodel <worktree> --again [--round-approved \"<用户原话>\"] [--dry-run]" >&2
  echo "       dispatch-dsh.sh --crossmodel <worktree> --finish" >&2
}

SCRIPT_DIR="$(cd "$(dirname "${SELF_PATH}")" && pwd -P)"
REPO="$(cd "$SCRIPT_DIR/../../.." && pwd -P)"
source "${REPO}/agent-framework/scripts/controlled-common.sh"
PY="$(project_python)" || exit 2

# finish_report <worktree> <派发时 HEAD> <报告路径> <提交说明里写的路线>: 报告落盘后的核对、单独提交与格式校验, 退出码见文件头
finish_report() {
  local wt="$1" start_head="$2" report="$3" route="$4" moved out_dir commit_msg format_log
  moved="$(git -C "${wt}" status --porcelain | grep -vE ' (delivery-records/reviews/|\.dispatch/)' || true)"
  if [[ "$(git -C "${wt}" rev-parse HEAD)" != "${start_head}" || -n "${moved}" ]]; then
    echo "ERROR: 派发后代码动过 (派发时 HEAD ${start_head:0:8}, 现在 $(git -C "${wt}" rev-parse --short HEAD)):" >&2
    [[ -z "${moved}" ]] || printf '  %s\n' "${moved}" >&2
    echo "  交出综合审到审查开始前不动代码; 这份报告审的不是当前代码, 未提交、不作数 (留在 ${report} 由主线判), 改完提交后按 --again 重派" >&2
    exit 8
  fi
  out_dir="${TMPDIR:-/tmp}/crossmodel-dispatch"
  mkdir -p "${out_dir}"
  commit_msg="${out_dir}/$(basename "${report%.md}")-commit-msg.txt"
  printf '综合审报告：%s（%s）\n' "$(basename "${report}")" "${route}" >"${commit_msg}"
  format_log="${out_dir}/$(basename "${report%.md}")-format-check.log"
  format_ok=1
  if ! "${PY}" "${REPO}/agent-framework/scripts/check_findings.py" "${report}" >"${format_log}" 2>&1; then
    format_ok=0
    echo "ERROR: 报告 finding 格式不合校验脚本（明细 ${format_log}）:" >&2
    grep -E '^(FAIL|  )' "${format_log}" | head -20 >&2
    echo "  报告内容照常处置; 派 finding-verifier 时写明本份格式不合, 计数以它逐条核出的为准" >&2
  fi
  if ! bash "${REPO}/agent-framework/scripts/safe-commit.sh" "${wt}" --files "${report#"${wt}"/}" -F "${commit_msg}" >"${commit_msg%.txt}.log" 2>&1; then
    echo "ERROR: 报告已落盘、格式校验已跑, 但单独提交失败（明细 ${commit_msg%.txt}.log）" >&2
    echo "  回执「需要主线判的」写明「综合审报告未提交, 由主线补提交」: ${report}" >&2
    echo "REPORT_UNCOMMITTED=${report}"
    echo "下一步: ${PY} ${REPO}/agent-framework/scripts/check_findings.py --round ${wt} ${report}"
    echo "有 finding 时派核实员: bash ${REPO}/agent-framework/scripts/dispatch-task-skeleton.sh ${wt} finding-verifier （报告清单写 crossmodel<TAB>${report}）再 batch-dispatch.sh 出包按 fast 档派"
    exit 7
  fi
  rm -f "${wt}/.dispatch/crossmodel-local-state.txt"
  echo "下一步: ${PY} ${REPO}/agent-framework/scripts/check_findings.py --round ${wt} ${report}"
  echo "有 finding 时派核实员: bash ${REPO}/agent-framework/scripts/dispatch-task-skeleton.sh ${wt} finding-verifier （报告清单写 crossmodel<TAB>${report}）再 batch-dispatch.sh 出包按 fast 档派"
  [[ ${format_ok} -eq 1 ]] || exit 6
  exit 0
}

if [[ $# -eq 2 && "$2" == "--finish" ]]; then
  STATE_FILE="$1/.dispatch/crossmodel-local-state.txt"
  [[ -f "${STATE_FILE}" ]] || { echo "ERROR: 没有待收的综合审状态: ${STATE_FILE}（先派发综合审）" >&2; exit 2; }
  STATE=()
  while IFS= read -r LINE; do STATE+=("$LINE"); done <"${STATE_FILE}"
  [[ ${#STATE[@]} -eq 3 ]] || { echo "ERROR: 综合审派发状态文件格式不对: ${STATE_FILE}" >&2; exit 2; }
  WT_PATH="$(cd "$1" && pwd -P)"
  echo "报告落点: ${STATE[1]}"
  if [[ ! -f "${STATE[1]}" ]]; then
    echo "ERROR: 报告不存在, 综合审子代理没审成 (不能当 0 finding); 查子代理返回原文, 按派发链路故障报给用户" >&2
    exit 3
  fi
  echo "报告已生成（$(wc -l <"${STATE[1]}" | tr -d ' ') 行）。处置走 decision-rules，涉及验收清单条目或碰钱路径的不自决。"
  finish_report "${WT_PATH}" "${STATE[0]}" "${STATE[1]}" "${STATE[2]}"
fi

if [[ $# -ge 2 && "$2" == "--again" ]]; then
  ARGS_FILE="$1/.dispatch/crossmodel-args.txt"
  [[ -f "$ARGS_FILE" ]] || { echo "ERROR: 没有上一次派发的参数: ${ARGS_FILE}（第一轮综合审按完整参数派）" >&2; exit 2; }
  SAVED=()
  while IFS= read -r LINE; do SAVED+=("$LINE"); done <"$ARGS_FILE"
  [[ ${#SAVED[@]} -eq 6 || ${#SAVED[@]} -eq 8 ]] || { echo "ERROR: 上一次派发的参数文件格式不对: $ARGS_FILE" >&2; exit 2; }
  echo "再送一轮沿用上一轮的资金风险「${SAVED[1]}」与参数: ${SAVED[*]:2}" >&2
  echo "  工单里的清单条目范围或资金风险跟上面不同时不用 --again, 按工单写的完整参数派" >&2
  set -- "$1" "${SAVED[@]}" "${@:3}"
fi
[[ $# -ge 3 ]] || { usage; exit 2; }
WT_INPUT="$1"; DATE_NAME="$2"; MONEY_RISK="$3"; shift 3
DRY_RUN=0
LOCAL_APPROVAL=""
SCOPE=""
MAIN_FAMILY=""
ROUND_APPROVED=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run) DRY_RUN=1; shift ;;
    --round-approved)
      [[ $# -ge 2 && -n "${2// /}" ]] || { echo "ERROR: --round-approved 后面写用户同意再审的原话" >&2; exit 2; }
      ROUND_APPROVED="$2"
      shift 2 ;;
    --local)
      [[ $# -ge 2 && -n "${2// /}" ]] || { echo "ERROR: --local 后面写用户指定综合审走本端子代理的原话" >&2; exit 2; }
      LOCAL_APPROVAL="${2//$'\n'/ }"
      shift 2 ;;
    --main-family)
      [[ $# -ge 2 ]] || { usage; exit 2; }
      MAIN_FAMILY="$2"
      shift 2 ;;
    --scope)
      [[ $# -ge 2 ]] || { usage; exit 2; }
      SCOPE="$2"
      shift 2 ;;
    *) echo "ERROR: 未知参数: $1" >&2; usage; exit 2 ;;
  esac
done

# 主线家族按当前实际模型填写；已选定且符合规则的路线可沿用。
if [[ -z "$LOCAL_APPROVAL" && -z "${DSH_SESSION_ID:-}" ]]; then
  echo "ERROR: 不带 --local 时审核经理要在 DSH 会话里 (综合审查员是它的子代理): 综合审团队选 DeepSeek 时主线把审核经理投进 DSH;" >&2
  echo "  综合审团队是主线本端家族时加 --local \"<用户选家族的原话>\"" >&2
  exit 2
fi
case "$MAIN_FAMILY" in
  anthropic|deepseek|google) ;;
  *) echo "ERROR: --main-family 必须指定 anthropic / deepseek / google" >&2; exit 2 ;;
esac

# ---------- 输入校验 ----------

case "$WT_INPUT" in
  /*) ;;
  *) echo "ERROR: worktree 必须传绝对路径: $WT_INPUT" >&2; exit 2 ;;
esac
[[ -d "$WT_INPUT" ]] || { echo "ERROR: worktree 不存在: $WT_INPUT" >&2; exit 2; }
WT_PATH="$(cd "$WT_INPUT" && pwd -P)"
git -C "$WT_PATH" rev-parse --is-inside-work-tree >/dev/null 2>&1 \
  || { echo "ERROR: 不是 Git 工作区: $WT_PATH" >&2; exit 2; }

if [[ -n "$(git -C "$WT_PATH" status --short)" ]]; then
  echo "ERROR: 综合审只审已提交状态，worktree 当前不干净:" >&2
  git -C "$WT_PATH" status --short >&2
  echo "提示: 综合审报告也是交付记录，处置那一轮跟代码一起提交，不要留在未跟踪状态。" >&2
  exit 2
fi

MAIN_BASE="$(git -C "$WT_PATH" merge-base HEAD main)"
COMMIT_COUNT="$(git -C "$WT_PATH" rev-list --count "$MAIN_BASE"..HEAD)"
if [[ "$COMMIT_COUNT" -ne 1 ]]; then
  echo "ERROR: 综合审要求 main 基线之上恰好一个提交，当前为 $COMMIT_COUNT 个。" >&2
  echo "交主线收单: bash agent-framework/scripts/feat-squash.sh \"$WT_PATH\" \"<最终提交说明>\" (审核经理不跑, 写卡住交回主线)" >&2
  exit 2
fi

case "$DATE_NAME" in
  "" | */* | *..*) echo "ERROR: date-name 必须是无路径分隔符的需求短名: $DATE_NAME" >&2; exit 2 ;;
esac
[[ -n "$MONEY_RISK" ]] || { echo "ERROR: 必须写本次改动特有的资金风险，不能留空" >&2; exit 2; }
[[ -n "${SCOPE// /}" ]] || {
  echo "ERROR: 必须用 --scope 写明本批做了验收清单的哪些条目（整份都做写「全部」）" >&2
  echo "  用户在本批当场加的范围先写进验收清单, 再列进 --scope" >&2
  exit 2
}

ACCEPTANCE_FILE="$WT_PATH/delivery-records/specs/$DATE_NAME-acceptance.md"
PRIVATE_SPEC_FILE="$WT_PATH/delivery-records/specs/$DATE_NAME.md"
DECISIONS_DIR="$WT_PATH/delivery-records/decisions"
REVIEWS_DIR="$WT_PATH/delivery-records/reviews"
REVIEW_FILE="$REVIEWS_DIR/$DATE_NAME-crossmodel-review.md"

[[ -f "$ACCEPTANCE_FILE" ]] || { echo "ERROR: 验收清单不存在: $ACCEPTANCE_FILE" >&2; exit 2; }

SCOPE_MISSING=""
for N in $(printf '%s' "$SCOPE" | sed -E 's/[0-9]{4}-[0-9]{1,2}-[0-9]{1,2}//g' | grep -oE '[0-9]+' || true); do
  grep -qE "^\*\*${N}\.\*\*" "$ACCEPTANCE_FILE" || SCOPE_MISSING="${SCOPE_MISSING} ${N}"
done
if [[ -n "$SCOPE_MISSING" ]]; then
  echo "ERROR: --scope 里的条目号在验收清单里找不到:${SCOPE_MISSING}（清单 ${ACCEPTANCE_FILE}）" >&2
  echo "  --scope 只写清单条目号或「全部」; 用户在本批当场加的范围先写进验收清单, 再列进 --scope" >&2
  exit 2
fi

HEAD_TREE="$(git -C "$WT_PATH" rev-parse 'HEAD^{tree}')"
GATE_FAILS="$(gates_cover_code "$WT_PATH")" || true
if [[ -n "$GATE_FAILS" ]]; then
  if [[ $DRY_RUN -eq 1 ]]; then
    echo "WARN: 门禁核对不通过 (dry-run 不拦):${GATE_FAILS}" >&2
  else
    echo "ERROR: 综合审前要对当前代码跑过检查, 核对不通过:${GATE_FAILS}" >&2
    echo "  先跑 lint-gate.sh <wt> && coverage-gate.sh <wt> --touched && standards-gate.sh <wt>, 全部 exit 0 再派" >&2
    exit 2
  fi
fi

# 同一份清单可以综合审多轮（上一轮处置改了判据或补了测试，就该再审一遍当前状态）。
# 已有报告一律不覆盖：撞名就往后开一轮，报告各自独立成文件。
REVIEW_ROUND=1
PRIOR_REVIEWS=""
while [[ -e "$REVIEW_FILE" ]]; do
  PRIOR_REVIEWS="${PRIOR_REVIEWS}${PRIOR_REVIEWS:+
}$REVIEW_FILE"
  REVIEW_ROUND=$((REVIEW_ROUND + 1))
  if [[ "$REVIEW_ROUND" -gt 20 ]]; then
    echo "ERROR: 轮次已超过 20，先查 reviews 目录是不是有异常残留: $REVIEWS_DIR" >&2
    exit 2
  fi
  REVIEW_FILE="$REVIEWS_DIR/$DATE_NAME-crossmodel-review-r$REVIEW_ROUND.md"
done
if [[ "$REVIEW_ROUND" -gt 10 && -z "$ROUND_APPROVED" ]]; then
  echo "ERROR: 这是第 $REVIEW_ROUND 轮综合审, 超过 10 轮上限: 先问用户换方案还是再审, 用户同意再审后加 --round-approved \"<用户原话>\" 重派" >&2
  exit 2
fi
PREV_TREE=""
if [[ "$REVIEW_ROUND" -ge 3 ]]; then
  PC_OUT="$("${PY}" "${REPO}/agent-framework/scripts/check_decisions.py" --prev-critical "$WT_PATH" --kind combined)" \
    || { echo "ERROR: 轮次判定没跑出结果: check_decisions.py --prev-critical --kind combined" >&2; exit 2; }
  PREV_TREE_FILE="$WT_PATH/.dispatch/crossmodel-r$((REVIEW_ROUND - 1))-tree.txt"
  if [[ "$(printf '%s\n' "$PC_OUT" | sed -n 's/^PREV_CRITICAL=//p')" == "0" && -f "$PREV_TREE_FILE" ]]; then
    PREV_TREE="$(head -n 1 "$PREV_TREE_FILE")"
  fi
fi

# severity 三档与「必须引用依据」那条的真相源是 review-standards.md：这里只提取原文，不抄写。
# 抄一份进来不只是会过期——抄的那份当场就漏过几项，综合审拿着缩水的口径审了一轮。
# 分级口径的版面会变，按小节边界取整节原文，再机械校验三档行齐不齐；提不到就拒绝生成交接词。
SEVERITY_SOURCE="$SCRIPT_DIR/../../rules/review-standards.md"
[[ -f "$SEVERITY_SOURCE" ]] || { echo "ERROR: 找不到 severity 判定的真相源: $SEVERITY_SOURCE" >&2; exit 2; }
SEV_START=$(grep -n '^### .*Severity 判定标准' "$SEVERITY_SOURCE" | head -1 | cut -d: -f1 || true)
if [ -z "$SEV_START" ]; then
  echo "ERROR: $SEVERITY_SOURCE 里找不到「Severity 判定标准」那一节，格式变了，先对齐再跑" >&2
  exit 2
fi
SEV_END=$(awk -v s="$SEV_START" 'NR > s && /^#{2,3} /{print NR - 1; exit}' "$SEVERITY_SOURCE")
[ -n "$SEV_END" ] || SEV_END=$(wc -l < "$SEVERITY_SOURCE" | tr -d ' ')
SEVERITY_TABLE=$(sed -n "$((SEV_START + 1)),${SEV_END}p" "$SEVERITY_SOURCE")
SEVERITY_ROWS=$(printf '%s\n' "$SEVERITY_TABLE" | grep -cE '^\| *(critical|important|suggestion) *\|' || true)
if [ "$SEVERITY_ROWS" -ne 3 ]; then
  echo "ERROR: 从 $SEVERITY_SOURCE 的「Severity 判定标准」一节只提到 $SEVERITY_ROWS 档（要 3 档），格式变了" >&2
  exit 2
fi
SEVERITY_RULE=$(grep -E '^(\[[^]]+\] )?\*\*critical/important finding 必须引用 spec 依据\*\*' "$SEVERITY_SOURCE" | sed -E 's/^\[[^]]+\] //' || true)
if [ -z "$SEVERITY_RULE" ]; then
  echo "ERROR: $SEVERITY_SOURCE 里找不到「必须引用 spec 依据」那条，格式变了" >&2
  exit 2
fi

mkdir -p "$REVIEWS_DIR"

CHANGED_FILES=$(git -C "$WT_PATH" diff --name-only main...HEAD)
PRODUCTION_COUNT=0
TEST_COUNT=0
FRAMEWORK_COUNT=0
PRODUCTION_DIRS=""

while IFS= read -r file; do
  [ -n "$file" ] || continue
  case "$file" in
    tests/*) TEST_COUNT=$((TEST_COUNT + 1)) ;;
    agent-framework/*) FRAMEWORK_COUNT=$((FRAMEWORK_COUNT + 1)) ;;
    app/* | tools/* | trading_view/* | qc_backtest/*)
      PRODUCTION_COUNT=$((PRODUCTION_COUNT + 1))
      top_dir="${file%%/*}"
      case " $PRODUCTION_DIRS " in
        *" $top_dir "*) ;;
        *) PRODUCTION_DIRS="${PRODUCTION_DIRS}${PRODUCTION_DIRS:+, }$top_dir" ;;
      esac ;;
  esac
done <<EOF
$CHANGED_FILES
EOF

if [ -f "$PRIVATE_SPEC_FILE" ]; then
  PRIVATE_SPEC_RULE="$PRIVATE_SPEC_FILE"
else
  PRIVATE_SPEC_RULE="（本次没有独立方案文档）"
fi

# ---------- 交接词 ----------

build_prompt() {
  cat <<EOF
你的角色边界（先读这段）
你是综合审查者，不是这个项目的主线。这个仓库的 AGENTS.md 和开发流程文档
会被自动注入给你，里面的分阶段流程、实现派 coder、专项审派审查角色、出口门禁，
全部是写给主线的，对你不适用——读到也不要照着做，不要把本次任务当成一次开发。
本次审查你自己一个人做完：不派子 agent、不开并行任务、不触发任何项目流程或技能。
你的全部产出是文末那一个报告文件。

工作区（cd 到这里）
$WT_PATH

本次改动
main 基线之上恰好一个提交。自己跑 git log --oneline main..HEAD 确认那个提交号，
再用 git show <那个提交号> -- . ':(exclude)delivery-records' ':(exclude)lessons' ':(exclude)mutations' ':(exclude)backlog.md' 看改动（含框架目录 agent-framework/ 下的改动）。
**加上那串路径排除**：不排除的 git show 会把交付文档一起打印出来，
而下面明确要求你不要读 delivery-records/decisions ——那些文件就在同一个提交里。
不要相信任何转述给你的提交号，
包括这段交接词里出现的任何数字——你拿到这段话时代码可能已经又动过了。

EOF
  if [[ "$REVIEW_ROUND" -gt 1 ]]; then
    cat <<EOF
本次是第 $REVIEW_ROUND 轮综合审
同一份验收清单此前已经综合审过 $((REVIEW_ROUND - 1)) 轮，那些报告在同一个 reviews 目录、
文件名带 -r<轮次>。**不要读它们**——里面是上一轮的结论，读了会顺着走。
EOF
    if [[ -n "$PREV_TREE" ]]; then
      cat <<EOF
本轮只审上一轮之后的改动：用 git diff $PREV_TREE HEAD -- . ':(exclude)delivery-records' ':(exclude)lessons' ':(exclude)mutations' ':(exclude)backlog.md' 看，
需要上下文时再看整个提交；上一轮之前的部分已经审过，这次改动没影响到的不重复报。

EOF
    else
      cat <<EOF
验收清单和代码都可能因为上一轮的处置已经改过，你按当前状态独立地再看一遍整个提交，
不必也不要去推断改了哪些地方。

EOF
    fi
  fi
  cat <<EOF
验收清单（审查标准）
$ACCEPTANCE_FILE

本地镜像库（清单要在镜像上实跑的条目用它；工作区是稀疏检出，没有 data/）
$MIRROR_DIR 下的 *.sqlite：不在原处打开（只读打开也会报打不开），先整份复制到 /tmp/__test_crossmodel_r${REVIEW_ROUND}/ 再跑。

改动 $PRODUCTION_COUNT 个生产文件 + $TEST_COUNT 个测试文件 + $FRAMEWORK_COUNT 个框架文件（agent-framework/，检查脚本与规范也在审查范围内），生产文件位于 ${PRODUCTION_DIRS:-（无）}。

本批范围：$SCOPE
清单里不在本批范围的条目，本批没做是预期内，不按「未满足」报。

拿验收清单当标准审这个 commit，看四件事：本批范围内哪条没被满足、有没有
清单没要求的东西、有没有引入新的资金风险、测试能不能真守住清单条目。
本次重点资金风险：$MONEY_RISK
请引用清单条目编号，方便机械核对。

每条 finding 标一档 severity，用下面这三档，不要自创分级（自创的分级
我方还得手工映射一次，映射本身就会出错）。判定口径原文：

$SEVERITY_TABLE

$SEVERITY_RULE
上面这条里的「spec 依据」，本次就是那份验收清单的条目。

每条 finding 的格式是硬要求，我方用脚本逐条机械校验，标题行一字不改照这个写
（不写成「## Finding 1 — important」这类自拟标题；没有问题时正文写「finding 0 条」）：

$FINDING_FORMAT

不要读下面路径，里面是我方的推理过程，读了会顺着走：
$PRIVATE_SPEC_RULE
$DECISIONS_DIR
EOF
  if [[ -n "$PRIOR_REVIEWS" ]]; then
    printf '%s\n' "$PRIOR_REVIEWS"
  fi
  cat <<EOF

EOF
  cat <<EOF
结论随写随存在草稿（目录已建好）：
${REVIEW_FILE%.md}-draft.md
全部写完后最后一步跑这条命令把草稿转正到正式报告路径，转正成功再回复：
bash $REPO/agent-framework/scripts/publish-artifact.sh $REVIEW_FILE
只写这个草稿、只跑这一条命令，不直接写正式报告路径，不要改代码、不要 commit、不派子 agent。
工作区里的文件一律不改，临时改了再还原也不行：要证明某条测试能变红，把工作区复制到 /tmp 副本里改、在副本里跑。
EOF
}

MIRROR_DIR="$(dirname "$(git -C "$WT_PATH" rev-parse --path-format=absolute --git-common-dir)")/data"
FINDING_TEMPLATE="$SCRIPT_DIR/../../templates/review-report.md"
FINDING_FORMAT=$(grep '^    ' "$FINDING_TEMPLATE" 2>/dev/null || true)
[[ -n "$FINDING_FORMAT" ]] || { echo "ERROR: $FINDING_TEMPLATE 里找不到 finding 格式那段缩进样例，格式变了" >&2; exit 2; }
PROMPT="$(build_prompt)"
[[ -n "$PROMPT" ]] || { echo "ERROR: 交接词为空" >&2; exit 2; }
REPORT="$REVIEW_FILE"

# ---------- 后端 ----------

if [[ -n "$LOCAL_APPROVAL" ]]; then
  BACKEND_DESC="本端子代理，用户指定：${LOCAL_APPROVAL}"
  ROUTE_ARGS=(--local "$LOCAL_APPROVAL")
  LOCAL_TOOL="本端 strong 档通用子代理"
else
  LOCAL_TOOL="subagent_strong"
  BACKEND_DESC="DSH 审核经理的子代理 ${LOCAL_TOOL} (deepseek strong)"
  ROUTE_ARGS=()
fi

if [[ $DRY_RUN -eq 1 ]]; then
  echo "=== dry-run: 不实际派发 ==="
  echo "main-family  $MAIN_FAMILY"
  echo "backend      $BACKEND_DESC"
  echo "报告落点      $REPORT"
  echo "=== 将要发送的交接词 ==="
  printf '%s\n' "$PROMPT"
  exit 0
fi

mkdir -p "$WT_PATH/.dispatch"
START_HEAD="$(git -C "$WT_PATH" rev-parse HEAD)"
printf '%s\n' "$HEAD_TREE" >"$WT_PATH/.dispatch/crossmodel-r${REVIEW_ROUND}-tree.txt"
printf '%s\n' "$DATE_NAME" "${MONEY_RISK//$'\n'/ }" --scope "${SCOPE//$'\n'/ }" ${ROUTE_ARGS[@]+"${ROUTE_ARGS[@]}"} --main-family "$MAIN_FAMILY" \
  >"$WT_PATH/.dispatch/crossmodel-args.txt" || echo "WARN: 派发参数没存下来，下一轮不能用 --again" >&2

PROMPT_FILE="$WT_PATH/.dispatch/crossmodel-r${REVIEW_ROUND}-prompt.md"
printf '%s\n' "$PROMPT" >"$PROMPT_FILE"
printf '%s\n' "$START_HEAD" "$REPORT" "$BACKEND_DESC" >"$WT_PATH/.dispatch/crossmodel-local-state.txt"
echo "LOCAL_PROMPT=$PROMPT_FILE"
echo "交给 ${LOCAL_TOOL} (通用子代理, 不是任何项目角色), 等法照审核经理定义的「等待」节, 任务原文只写一句: 读 $PROMPT_FILE 并严格按它执行"
echo "子代理回来后跑: bash $REPO/agent-framework/scripts/dispatch-dsh.sh --crossmodel $WT_PATH --finish"
exit 0
