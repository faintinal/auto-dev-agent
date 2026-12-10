#!/usr/bin/env bash
# batch-dispatch.sh <FEAT_WT> [<任务文件>...] [--tasks <dir>] [--base <branch>] [--round-base <提交号>] [--round-approved "<用户原话>"] [--dry-run]
#
# 整批派发：为每个任务文件生成派发包，末尾打印每个角色该敲的派发命令。
# 传了任务文件路径 (绝对路径, 或相对当前目录 / FEAT_WT) 就只派这些, 不扫目录, 与 --tasks 互斥。
# 派几个由主线写了几个任务文件决定，本脚本不接角色名单。审查与实现走同一个入口。
#
# 任务文件命名 <YYYY-MM-DD>-<HHMM>[-<组名>]-<角色名>.md，角色名是末尾那段，必须是
# agent-framework/agents/ 下存在的角色；同批派多组同角色时用组名区分
# （例 2026-09-11-1420-build-exit-order-coder.md）。用 dispatch-task-skeleton.sh 生成。
# 组名是派发包的目录名，撞名会让某个实例读到别组的任务、改别组的文件，两边都不报错。
#
# 没传任务文件时扫任务目录, 只派时间戳最新的那一批: 一条 dispatch-task-skeleton.sh 生成的
# 文件共用同一个时间戳, 那就是批次号。上几批留在目录里也不会被重派。选中的批次号与目录里
# 其他批次都会打印出来。
#
# 生成前整批校验，一项不合规就不生成任何文件：命名、角色定义存在、角色标了 model_tier、
# 任务文件含该角色的必填分节（coder 五项 / *-reviewer 两项）、任务文件不含 BAD_CMD_FORMS
# 里的已知错误命令形态（否定句里提到也拒）、任务文件不留骨架占位「（主线填：」、
# 同批各 coder 任务「改哪里」「测试文件」两节点名的文件两两不相交（只取两节里以路径开头的行,
# 正文里顺带提到的路径不算）、这两节不点名工作区外的绝对路径（工作区外文件由主线自己改）、
# 这两节行首的路径写成 <FEAT_WT>/ 下的绝对路径（相对路径拒; 行首是文件名、反引号文件名或「路径::用例」的都按文件声明认, 说明行以中文词开头）。另核:
#   - coder 任务有一行「任务类型: 」, 取值是 A 从零实现 / B 修 finding / 研究工具 / 只改测试 之一
#   - 本批验收清单在工作区时, finding-verifier 之外的任务文件不另抄 *acceptance*.md 路径, 只写「清单第 N 条」
#     (coder 派发包自动带清单路径); 「清单第 N 条」的条目号在清单里都有
#   - 本批有 *-reviewer 时同批要有 finding-verifier, 且按第 3 阶段必派表机械判 (见 check_dispatch_batch.py 的 review):
#     命中的审查角色本批没有就拒, 打印命中的 文件:行; 本轮比对范围 = 上一次出审查包时的 HEAD..工作区
#     (记在 <wt>/.dispatch/review/round-state; 同一 HEAD 重出包沿用上次范围; 变基过时从上次内容落到当前主干上的那一版算起; 第一轮与记录对不上时用分叉点),
#     --round-base 指定时以它为准
#   - 审查轮次 = 已出核实表的专项审轮数加 1 (check_decisions.py --prev-critical --kind special 的 ROUNDS_DONE, 与收口核对表同一数法;
#     本轮核实员还没出报告前重出包、补派、变基或 squash 后重出都不加轮), 记进 round-state 的 round=; 同一 HEAD 重出包沿用上次审查范围;
#     第 3 轮起且上一轮核实表没有 critical (决策记录判驳回的不算, check_decisions.py --prev-critical 判) 时
#     材料包只含本轮比对范围 (上一轮之后的改动), 否则审整个 feature; 审查范围记在 review_base= 供 check_findings.py 核定位
#   - 本批有 *-reviewer 且不是 --dry-run 时, 当前代码要跑过检查 (controlled-common.sh 的 gates_cover_code: lint、写法检查 diff 模式与
#     覆盖率 (带不带 --touched 都认) 最新一次都通过, 之后代码没再改)
#   - 审查最多 10 轮: 第 11 轮起要带 --round-approved "<用户原话>" (第 10 轮处置后仍要改生产代码逻辑时先问用户换方案还是再审)
#   - 本批有 decision-auditor 时决策记录 <wt>/delivery-records/decisions/<工作区名去前缀>-decisions.md 在,
#     「回执处置 / 综合审处置 / 专项审处置」各节填完 (不留「（主线填：」), 综合审与专项审两节都在,
#     并过 check_decisions.py --wt (决策记录格式)
#   - 功能分支相对分叉点的改动不含 requirements.txt (依赖清单只在主仓库 main 上改)
# 本批任一任务或已知改动路径涉及 app/web/、tests/web/、web-preview、前端或页面时, 必读清单加前端规范, 代码与审查角色的规则族加 S。
#
# coder 派发包另带: 本批验收清单路径 (<wt>/delivery-records/specs/<工作区名去掉 feat-/fix-/chore->-acceptance.md)
# 与跑目标测试的命令; 子系统规则按改动文件与任务文件点名的路径逐级向上找最近的 AGENTS.md,
# 工作区里有那份就取工作区的。必读清单按任务文件里的「任务类型:」行裁剪: 研究工具 只读编码规范的
# 「错误处理」「检查器不能静默失效」两节, 只改测试 只读测试规范, 不写或写别的按从零实现两份都读。
#
# 这批里有 *-reviewer 角色时才生成共用材料包（改动清单 + 完整 diff + 验收清单与
# 决策记录路径），落 <wt>/.dispatch/review/，四类审查共用一份。
#
# 报告草稿 <角色>-report-draft.md 同目录预建 (已有不覆盖): *-reviewer 照 review-report.md 模板; coder 只建「绕过自检：（待填）」
# 一行与末尾「## 脚本填的事实」节、finding-verifier 只建「格式校验:」「覆盖校验:」两行, 占位「（脚本填）」由 publish-artifact.sh 转正时填。
#
# 默认任务目录 <wt>/.dispatch/tasks/，派发包落 <wt>/.dispatch/<任务名>/<角色>-packet.md，
# 与 dispatch-dsh.sh 的取包路径一致；dispatch-dsh.sh 只读这里生成好的包，不自己生成。
# 同目录另出 <角色>-checks.md: 派发时跑 check-list.sh 存下的检查脚本说明全文, 列进派发包必读 (命令输出过长会被执行端截断)。
#
# Exit codes:
#   0 = 全部生成成功
#   2 = 参数错 / 工作区不存在 / 任务目录为空 / 整批校验不通过
#   3 = 材料包生成失败

set -o pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/controlled-common.sh" && follow_worktree_framework "$@"

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SCRIPTS="$REPO/agent-framework/scripts"

usage() {
  echo "usage: batch-dispatch.sh <FEAT_WT> [<任务文件>...] [--tasks <dir>] [--base <branch>] [--round-base <提交号>] [--round-approved \"<用户原话>\"] [--dry-run]" >&2
}

# 已知错误命令形态: 每行 <扩展正则><TAB><名称><TAB><提示>, 任务文件有一行命中即整批拒绝生成 (否定句里提到也拒)
BAD_CMD_FORMS='\.venv/bin/ruff	.venv/bin/ruff	ruff 是全局工具, 从 PATH 取; 删掉那句即可; 见 agent-framework/agents/dev-manager.md 的 派人
(^|[^A-Za-z0-9_./-])rg[[:space:]]	rg 命令	执行侧不一定有 rg: 只说按哪个符号名检索, 确实要给命令只用 POSIX grep -E / awk
grep[[:space:]]+-[A-Za-z]*P	grep -P	BSD grep 不支持 -P: 改用 grep -E 或 awk
全项目|完整矩阵	全项目 / 完整矩阵	验证与搜索范围写死上限和绝对路径 (读哪些文件、哪几段), 不写无上限授权'
CODER_KINDS_RE='^任务类型(:|：)[[:space:]]*(A[[:space:]]*从零实现|B[[:space:]]*修[[:space:]]*finding|研究工具|只改测试)[[:space:]]*$'

[[ $# -ge 1 ]] || { usage; exit 2; }
FEAT_WT="$1"
shift
TASKS_DIR=""
TASK_ARGS=""
BASE_BRANCH="main"
ROUND_BASE_ARG=""
ROUND_APPROVED=""
DRY_RUN=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --tasks) [[ $# -ge 2 ]] || { usage; exit 2; }; TASKS_DIR="$2"; shift 2 ;;
    --base) [[ $# -ge 2 ]] || { usage; exit 2; }; BASE_BRANCH="$2"; shift 2 ;;
    --round-base) [[ $# -ge 2 ]] || { usage; exit 2; }; ROUND_BASE_ARG="$2"; shift 2 ;;
    --round-approved) [[ $# -ge 2 ]] || { usage; exit 2; }; ROUND_APPROVED="$2"; shift 2 ;;
    --dry-run) DRY_RUN=1; shift ;;
    -*) echo "ERROR: 未知参数: $1" >&2; usage; exit 2 ;;
    *) TASK_ARGS="${TASK_ARGS}${1}"$'\n'; shift ;;
  esac
done
if [[ -n "${TASK_ARGS}" && -n "${TASKS_DIR}" ]]; then
  echo "ERROR: 任务文件路径与 --tasks 只能二选一" >&2; usage; exit 2
fi

[[ -d "$FEAT_WT" ]] || { echo "ERROR: wt not exist: $FEAT_WT" >&2; exit 2; }
FEAT_WT="$(cd "$FEAT_WT" && pwd)"
git -C "$FEAT_WT" rev-parse --git-common-dir >/dev/null 2>&1 || {
  echo "ERROR: not a git worktree: $FEAT_WT" >&2; exit 2; }
WT_NAME="$(basename "$FEAT_WT")"
SHORT_NAME="$(printf '%s' "$WT_NAME" | sed -E 's/^(feat|fix|chore)-//')"
ACCEPTANCE="$FEAT_WT/delivery-records/specs/${SHORT_NAME}-acceptance.md"
DECISIONS="$FEAT_WT/delivery-records/decisions/${SHORT_NAME}-decisions.md"
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/controlled-common.sh"
PY="$(project_python)" || exit 2

FRONTEND_RULES="${REPO}/agent-framework/rules/frontend-standards.md"
[[ -f "${FRONTEND_RULES}" ]] || { echo "ERROR: 缺少前端页面规范" >&2; exit 2; }
GATE_REPAIR_RULES="$(awk '/^#### 门禁阻断处置$/{active=1} active && /^#### 门禁执行与诊断$/{exit} active{print}' "${REPO}/agent-framework/rules/ops-manual.md")"
[[ -n "${GATE_REPAIR_RULES}" ]] || { echo "ERROR: 缺少门禁阻断处置规则" >&2; exit 2; }

# 已知角色集合；角色名本身带连字符，所以按"最长后缀命中"取，组名怎么写都不会误切
KNOWN_ROLES=""
while IFS= read -r rf; do
  KNOWN_ROLES="$KNOWN_ROLES $(basename "$rf" .md)"
done < <(find "$REPO/agent-framework/agents" -maxdepth 1 -type f -name '*.md' | sort)

PREFIX_RE='^([0-9]{4}-[0-9]{2}-[0-9]{2}-[0-9]{4})-'

# CANDIDATES: 本次要派的任务文件绝对路径, 一行一个
CANDIDATES=""
SKIPPED=0
if [[ -n "${TASK_ARGS}" ]]; then
  SEEN_STEMS=""
  while IFS= read -r arg; do
    [[ -n "${arg}" ]] || continue
    p="${arg}"
    [[ -f "${p}" ]] || p="${FEAT_WT}/${arg}"
    [[ -f "${p}" ]] || { echo "ERROR: 任务文件不存在: ${arg}" >&2; exit 2; }
    [[ "${p}" == *.md ]] || { echo "ERROR: 任务文件要是 .md: ${arg}" >&2; exit 2; }
    p="$(cd "$(dirname "${p}")" && pwd)/$(basename "${p}")"
    stem="$(basename "${p}" .md)"
    case $'\n'"${CANDIDATES}" in *$'\n'"${p}"$'\n'*) continue ;; esac
    if [[ " ${SEEN_STEMS} " == *" ${stem} "* ]]; then
      echo "ERROR: 两个任务文件同名, 派发包目录会撞车: ${stem}" >&2; exit 2
    fi
    SEEN_STEMS="${SEEN_STEMS} ${stem}"
    CANDIDATES="${CANDIDATES}${p}"$'\n'
  done <<< "${TASK_ARGS}"
  BATCH_DESC="指定的任务文件"
else
  [[ -n "$TASKS_DIR" ]] || TASKS_DIR="$FEAT_WT/.dispatch/tasks"
  [[ -d "$TASKS_DIR" ]] || {
    echo "ERROR: 任务目录不存在: $TASKS_DIR" >&2
    echo "  主线先用 dispatch-task-skeleton.sh 在这里生成任务文件，派几个生成几个" >&2
    exit 2; }
  TASKS_DIR="$(cd "$TASKS_DIR" && pwd)"

  # 时间戳最大的那一批算本批，其余是上几批的留存
  STAMP=""
  ALL_STAMPS=""
  while IFS= read -r f; do
    stem="$(basename "$f" .md)"
    [[ "$stem" =~ $PREFIX_RE ]] || continue
    ALL_STAMPS="${ALL_STAMPS}${BASH_REMATCH[1]}"$'\n'
    [[ "${BASH_REMATCH[1]}" > "$STAMP" ]] && STAMP="${BASH_REMATCH[1]}"
  done < <(find "$TASKS_DIR" -maxdepth 1 -type f -name '*.md' | sort)

  [[ -n "$STAMP" ]] || {
    echo "ERROR: 任务目录里没有命名合规的任务文件: $TASKS_DIR" >&2
    echo "  要 <YYYY-MM-DD>-<HHMM>[-<组名>]-<角色名>.md，用 dispatch-task-skeleton.sh 生成" >&2
    exit 2; }

  while IFS= read -r f; do
    if [[ "$(basename "${f}" .md)" == "${STAMP}"-* ]]; then
      CANDIDATES="${CANDIDATES}${f}"$'\n'
    else
      SKIPPED=$((SKIPPED + 1))
    fi
  done < <(find "$TASKS_DIR" -maxdepth 1 -type f -name '*.md' | sort)
  BATCH_DESC="${STAMP}, 跳过上几批留存 ${SKIPPED} 份"

  echo "选中批次 ${STAMP} (目录里时间戳最大的一批): ${TASKS_DIR}"
  OTHER_STAMPS="$(printf '%s' "${ALL_STAMPS}" | grep -v -x -F "${STAMP}" | sort | uniq -c || true)"
  if [[ -n "${OTHER_STAMPS}" ]]; then
    echo "目录里另有批次 (不派):"
    printf '%s\n' "${OTHER_STAMPS}" | awk '{print "  " $2 "  " $1 " 份"}'
    echo "如非本次生成的, 直接传任务文件路径: bash ${SCRIPTS}/batch-dispatch.sh ${FEAT_WT} <任务文件>..."
  fi
  echo
fi

# 整批校验；一条记录一行、字段用制表符分隔存进 PLAN，
# 不用多个并行数组——bash 3.2 在 set -u 下展开空数组会报 unbound 并中断循环
PLAN=""
NAMED=""
BAD=""
HAS_REVIEWER=0
N_TASK=0
while IFS= read -r tf; do
  [[ -n "${tf}" ]] || continue
  stem="$(basename "$tf" .md)"
  N_TASK=$((N_TASK + 1))
  if [[ ! "${stem}" =~ ${PREFIX_RE} ]]; then
    BAD="${BAD}${stem}  命名不合规, 要 <YYYY-MM-DD>-<HHMM>[-<组名>]-<角色名>.md"$'\n'; continue
  fi
  role=""
  for cand in $KNOWN_ROLES; do
    if [[ "$stem" == *"-$cand" && ${#cand} -gt ${#role} ]]; then
      role="$cand"
    fi
  done
  if [[ -z "$role" ]]; then
    BAD="${BAD}${stem}  末尾不是已知角色名，可选：${KNOWN_ROLES# }"$'\n'; continue
  fi
  NAMED="${NAMED}${tf}	${role}"$'\n'
  role_def="$REPO/agent-framework/agents/$role.md"
  tier="$(sed -n 's/^model_tier:[[:space:]]*//p' "$role_def" | head -n 1 | tr -d '[:space:]')"
  case "$tier" in
    fast|strong) ;;
    *) BAD="${BAD}${stem}  角色定义没标 model_tier（fast / strong）: ${role_def}"$'\n'; continue ;;
  esac
  marks=""
  case "$role" in
    coder) marks="## 改哪里|## 测试文件|## fixture|## 镜像坐标|## 不该改" ;;
    *-reviewer) marks="## 审什么|## 相关文件与行范围" ;;
    finding-verifier) marks="## 报告清单|## 验收清单绝对路径" ;;
    usage-enumerator) marks="## 业务量清单|## 搜索范围与上限" ;;
  esac
  missing=""
  if [[ -n "$marks" ]]; then
    old_ifs="$IFS"; IFS='|'
    for mark in $marks; do
      grep -qF "$mark" "$tf" || missing="$missing $mark"
    done
    IFS="$old_ifs"
  fi
  bad_form=0
  while IFS=$'\t' read -r form label hint; do
    [[ -n "${form}" ]] || continue
    hit_line="$(grep -nE -- "${form}" "${tf}" | head -n 1 | cut -d: -f1)"
    if [[ -n "${hit_line}" ]]; then
      BAD="${BAD}${stem}:${hit_line}  含已知错误命令形态 ${label}: ${hint}"$'\n'
      bad_form=1
    fi
  done <<< "${BAD_CMD_FORMS}"
  if [[ "${role}" == "coder" ]] && ! grep -qE -- "${CODER_KINDS_RE}" "${tf}"; then
    BAD="${BAD}${stem}  缺「任务类型: 」行或取值不在四种之内: 单独写一行 任务类型: A 从零实现 / B 修 finding / 研究工具 / 只改测试 (选一)"$'\n'
    bad_form=1
  fi
  if [[ "${role}" != "finding-verifier" && -f "${ACCEPTANCE}" ]]; then
    acc_line="$(grep -nE -- '[A-Za-z0-9_./-]*acceptance[A-Za-z0-9_.-]*\.md' "${tf}" | head -n 1 | cut -d: -f1)"
    if [[ -n "${acc_line}" ]]; then
      BAD="${BAD}${stem}:${acc_line}  另抄了验收清单路径: 只写「清单第 N 条」, 清单路径由派发包自动带上"$'\n'
      bad_form=1
    fi
  fi
  if [[ -n "$missing" ]]; then
    BAD="${BAD}${stem}  缺必填分节（本次没有的写\"无\"）:${missing}"$'\n'; continue
  fi
  if [[ "${role}" == "correctness-reviewer" ]] && migration_batch "${FEAT_WT}"; then
    mig_body="$(awk '/^## 镜像迁移实跑/{f=1;next} /^## /{f=0} f' "${tf}" | tr -d '[:space:]')"
    if [[ -z "${mig_body}" || "${mig_body}" == "无" ]]; then
      BAD="${BAD}${stem}  本批改已有库（清单写了迁移类字样，或建库函数表结构有改动）, 缺「## 镜像迁移实跑」节或内容为空、为「无」: 写清复制哪几个库、迁移与建库命令、迁完按新逻辑跑几轮什么 (见 agents/review-manager.md 的 review 节)"$'\n'; continue
    fi
  fi
  [[ ${bad_form} -eq 0 ]] || continue
  if grep -qF '（主线填：' "${tf}"; then
    BAD="${BAD}${stem}  还留着骨架占位「（主线填：…）」, 任务文件没写进去或没填完, 填完再派"$'\n'; continue
  fi
  [[ "$role" == *-reviewer ]] && HAS_REVIEWER=1
  PLAN="${PLAN}${tf}	${role}	${tier}"$'\n'
done <<< "${CANDIDATES}"

[[ $N_TASK -gt 0 ]] || { echo "ERROR: 本批 ${BATCH_DESC} 没有任务文件" >&2; exit 2; }

CODER_TASKS="$(printf '%s' "${NAMED}" | awk -F'\t' '$2=="coder"{print $1}')"
if [[ -n "${CODER_TASKS}" ]]; then
  OVERLAP="$("${PY}" - "${CODER_TASKS}" "${FEAT_WT}" <<'PY'
import os, re, sys
PATH_RE = r"[\w./-]+\.(?:py|html|css|js|sql|sh|md|toml|ini|yaml|yml|json)\b"
LIST_PATH_RE = re.compile(r"^\s*(?:[-*]\s+|\d+\.\s+)?\x60?(" + PATH_RE + ")", re.M)
owners = {}
relative = set()
for task in sys.argv[1].split("\n"):
    text = open(task, encoding="utf-8").read()
    files = set()
    for sec in ("## 改哪里", "## 测试文件"):
        m = re.search(re.escape(sec) + r"\n(.*?)(?=\n## |\Z)", text, re.S)
        if m:
            for f in LIST_PATH_RE.findall(m.group(1)):
                if f.startswith("/") and not os.path.realpath(f).startswith(os.path.realpath(sys.argv[2]) + "/"):
                    print(f"{f} 在工作区外, 开发经理与 coder 写不进, 出现在 {task.rsplit('/', 1)[-1]}")
                    continue
                if not f.startswith("/") and (task, f) not in relative:
                    relative.add((task, f))
                    print(f"{f} 是相对路径, 出现在 {task.rsplit('/', 1)[-1]} 的「{sec[3:]}」节: 是要改的文件就写成 {sys.argv[2]}/{f}; 是说明行就让行首以中文词开头 (行首是文件名或反引号文件名的都按文件声明认)")
                rel = re.search(r"(?:^|/)((?:app|tests)/.*)$", f)
                files.add(rel.group(1) if rel else f)
    for f in files:
        owners.setdefault(f, []).append(task.rsplit("/", 1)[-1])
for f, tasks in sorted(owners.items()):
    if len(tasks) > 1:
        print(f"{f} 同时出现在 {', '.join(tasks)}")
PY
)"
  if [[ -n "${OVERLAP}" ]]; then
    while IFS= read -r line; do
      BAD="${BAD}coder 写入集合不合规: ${line}（同一文件只派给一组; 工作区外文件由主线自己改; 两节行首路径写工作区绝对路径）"$'\n'
    done <<< "${OVERLAP}"
  fi
fi

ALL_TASKS="$(printf '%s' "${NAMED}" | awk -F'\t' 'NF{print $1}')"
ROLES_IN_BATCH="$(printf '%s' "${PLAN}" | awk -F'\t' 'NF{print $2}' | sort -u | paste -sd, -)"
CHECK_BATCH="${SCRIPTS}/check_dispatch_batch.py"
if [[ -n "${ALL_TASKS}" && -f "${ACCEPTANCE}" ]]; then
  REF_MISS="$(printf '%s\n' "${ALL_TASKS}" | tr '\n' '\0' | xargs -0 "${PY}" "${CHECK_BATCH}" refs "${ACCEPTANCE}")"
  while IFS= read -r line; do
    [[ "${line}" == MISS* ]] && BAD="${BAD}${line#MISS }"$'\n'
  done <<< "${REF_MISS}"
fi

BASE_SHA="$(git -C "$FEAT_WT" merge-base "$BASE_BRANCH" HEAD 2>/dev/null || true)"
HEAD_SHA="$(git -C "$FEAT_WT" rev-parse HEAD)"
ROUND_STATE="$FEAT_WT/.dispatch/review/round-state"
ROUND_BASE=""
ROUND_NOTE=""
ROUND_NO=0
REVIEW_BASE="${BASE_SHA}"
REVIEW_NOTE="整个 feature"
if [[ $HAS_REVIEWER -eq 1 && $DRY_RUN -eq 0 ]] && ! GATES_OUT="$(gates_cover_code "$FEAT_WT")"; then
  BAD="${BAD}派专项审前要对当前代码跑过检查 (lint-gate.sh <wt> && coverage-gate.sh <wt> --touched && standards-gate.sh <wt>), 核对不通过:"$'\n'"${GATES_OUT}"$'\n'
fi
if [[ $HAS_REVIEWER -eq 1 ]]; then
  PC_OUT="$("${PY}" "${SCRIPTS}/check_decisions.py" --prev-critical "${FEAT_WT}" --kind special)"
  ROUNDS_DONE="$(printf '%s\n' "${PC_OUT}" | sed -n 's/^ROUNDS_DONE=//p')"
  PREV_CRITICAL="$(printf '%s\n' "${PC_OUT}" | sed -n 's/^PREV_CRITICAL=//p')"
  [[ "${ROUNDS_DONE}" =~ ^[0-9]+$ && -n "${PREV_CRITICAL}" ]] \
    || { echo "ERROR: 轮次判定没跑出结果: check_decisions.py --prev-critical" >&2; exit 2; }
  ROUND_NO=$((ROUNDS_DONE + 1))
  [[ ",${ROLES_IN_BATCH}," == *",finding-verifier,"* ]] \
    || BAD="${BAD}本批有审查角色却没有 finding-verifier: 出任务文件时带上 finding-verifier (填报告清单与验收清单路径), 与审查角色一次生成派发包"$'\n'
  if [[ -n "${ROUND_BASE_ARG}" ]]; then
    ROUND_BASE="$(git -C "$FEAT_WT" rev-parse --verify --quiet "${ROUND_BASE_ARG}^{commit}")" \
      || { echo "ERROR: --round-base 给的提交号不存在: ${ROUND_BASE_ARG}" >&2; exit 2; }
    ROUND_NOTE="--round-base 指定"
  elif [[ -f "${ROUND_STATE}" ]]; then
    prev_head="$(sed -n 's/^head=//p' "${ROUND_STATE}")"
    prev_base="$(sed -n 's/^base=//p' "${ROUND_STATE}")"
    if [[ "${prev_head}" == "${HEAD_SHA}" && -n "${prev_base}" ]]; then
      ROUND_BASE="${prev_base}"; ROUND_NOTE="同一 HEAD 重出包, 沿用上次范围"
      prev_review="$(sed -n 's/^review_base=//p' "${ROUND_STATE}")"
      [[ -n "${prev_review}" ]] && REVIEW_BASE="${prev_review}" && REVIEW_NOTE="同一 HEAD 重出包, 沿用上次审查范围"
    elif [[ -n "${prev_head}" ]] && git -C "$FEAT_WT" merge-base --is-ancestor "${prev_head}" HEAD 2>/dev/null; then
      ROUND_BASE="${prev_head}"; ROUND_NOTE="上一次出审查包时的 HEAD"
    elif [[ -n "${prev_head}" ]] && ROUND_BASE="$(rebased_rev "$FEAT_WT" "${prev_head}")"; then
      ROUND_NOTE="上一次出审查包时的内容换到当前主干上 (分支变基过)"
    else
      ROUND_BASE=""
    fi
  fi
  if [[ -z "${ROUND_BASE}" ]]; then
    ROUND_BASE="${BASE_SHA}"; ROUND_NOTE="与 ${BASE_BRANCH} 的分叉点 (第一轮)"
  fi
  if [[ ${ROUND_NO} -gt 10 && -z "${ROUND_APPROVED}" ]]; then
    BAD="${BAD}这是第 ${ROUND_NO} 轮审查, 超过 10 轮上限: 先问用户换方案还是再审, 用户同意再审后加 --round-approved \"<用户原话>\" 重出"$'\n'
  fi
  if [[ ${ROUND_NO} -ge 3 && "${REVIEW_NOTE}" == "整个 feature" ]]; then
    if [[ "${PREV_CRITICAL}" == "0" ]]; then
      REVIEW_BASE="${ROUND_BASE}"; REVIEW_NOTE="第 3 轮起且上一轮没有 critical, 只审上一轮之后的改动"
    else
      REVIEW_NOTE="上一轮核实表有 critical ${PREV_CRITICAL} 条, 仍审整个 feature"
    fi
  fi
  REVIEW_TABLE="$("${PY}" "${CHECK_BATCH}" review "${FEAT_WT}" "${ROUND_BASE}" "${ROLES_IN_BATCH}")"
  [[ $? -le 1 ]] || { echo "ERROR: 必派表判定失败: ${CHECK_BATCH}" >&2; exit 2; }
  while IFS= read -r line; do
    [[ "${line}" == MISS* ]] && BAD="${BAD}${line#MISS } (本轮比对范围 ${ROUND_BASE:0:8}..工作区: ${ROUND_NOTE}; 范围不对用 --round-base 指定)"$'\n'
  done <<< "${REVIEW_TABLE}"
fi

if [[ ",${ROLES_IN_BATCH}," == *",decision-auditor,"* ]]; then
  if [[ ! -f "${DECISIONS}" ]]; then
    BAD="${BAD}派 decision-auditor 但决策记录不存在: ${DECISIONS}"$'\n'
  else
    for seg in 综合审处置 专项审处置; do
      grep -qE "^## .*${seg}" "${DECISIONS}" || BAD="${BAD}决策记录缺「${seg}」节: ${DECISIONS}; 三段 (回执处置、综合审处置、专项审处置) 填完才派复核"$'\n'
    done
    UNFILLED="$(awk '/^## /{sec=$0; next} sec ~ /回执处置|综合审处置|专项审处置/ && /（主线填：/ {print sec}' "${DECISIONS}" | sort -u)"
    while IFS= read -r sec; do
      [[ -n "${sec}" ]] && BAD="${BAD}决策记录「${sec#\#\# }」还留着「（主线填：」: 三段填完才派 decision-auditor (${DECISIONS})"$'\n'
    done <<< "${UNFILLED}"
    if ! DEC_OUT="$("${PY}" "${SCRIPTS}/check_decisions.py" --wt "${FEAT_WT}" 2>&1)"; then
      BAD="${BAD}决策记录格式检查没过, 按报错补齐再派 decision-auditor:"$'\n'"${DEC_OUT}"$'\n'
    fi
  fi
fi

if [[ -n "${BASE_SHA}" ]] && { git -C "$FEAT_WT" diff --name-only "${BASE_SHA}"; git -C "$FEAT_WT" ls-files -o --exclude-standard; } | grep -qx 'requirements.txt'; then
  BAD="${BAD}功能分支改了 requirements.txt: 依赖清单只在主仓库 main 上改 (见项目根 AGENTS.md), 先把它从本分支改动里去掉"$'\n'
fi

if [[ -n "$BAD" ]]; then
  echo "ERROR: 任务文件校验不通过，整批未生成：" >&2
  printf '%s' "$BAD" | sed 's#^#  #' >&2
  exit 2
fi

MATERIAL="$FEAT_WT/.dispatch/review/packet.md"

# 本批改动与任务文件点名的路径涉及哪些子系统，就把那几份子目录规则加进必读清单：逐级向上找
# 最近的 AGENTS.md，工作区里有就取工作区那份（本分支可能改过），去重。
SUBDIR_RULES=""
TASK_PATHS="$(printf '%s' "${PLAN}" | awk -F'\t' 'NF{print $1}' | while IFS= read -r tf; do
  grep -oE '[A-Za-z0-9_./-]+/[A-Za-z0-9_.-]+' "${tf}" 2>/dev/null
done | sed -e "s#^${FEAT_WT}/##" -e "s#^${REPO}/##" | grep -v '^/' || true)"
while IFS= read -r chg; do
  [[ -n "$chg" ]] || continue
  d="$(dirname "$chg")"
  while [[ "$d" != "." && "$d" != "/" ]]; do
    if [[ -f "$FEAT_WT/$d/AGENTS.md" ]]; then
      SUBDIR_RULES="${SUBDIR_RULES}${FEAT_WT}/${d}/AGENTS.md"$'\n'
      break
    elif [[ -f "$REPO/$d/AGENTS.md" ]]; then
      SUBDIR_RULES="${SUBDIR_RULES}${REPO}/${d}/AGENTS.md"$'\n'
      break
    fi
    d="$(dirname "$d")"
  done
done < <(if [[ -n "$BASE_SHA" ]]; then
           git -C "$FEAT_WT" diff --name-only "$BASE_SHA" 2>/dev/null
           git -C "$FEAT_WT" ls-files -o --exclude-standard 2>/dev/null
         fi
         printf '%s\n' "${TASK_PATHS}")
SUBDIR_RULES="$(printf '%s' "$SUBDIR_RULES" | sort -u)"

FRONTEND_BATCH=0
FRONTEND_PATTERN='app/web/|tests/web/|web-preview|前端|页面'
while IFS= read -r tf; do
  [[ -n "${tf}" ]] || continue
  if grep -qE "${FRONTEND_PATTERN}" "${tf}"; then FRONTEND_BATCH=1; fi
done <<< "${ALL_TASKS}"
CHANGED_PATHS="$(git -C "${FEAT_WT}" diff --name-only "${BASE_SHA:-HEAD}"; git -C "${FEAT_WT}" ls-files -o --exclude-standard)" || exit 2
if printf '%s\n%s\n' "${CHANGED_PATHS}" "${TASK_PATHS}" | grep -E "${FRONTEND_PATTERN}" >/dev/null; then FRONTEND_BATCH=1; fi

if [[ $DRY_RUN -eq 1 ]]; then
  echo "=== dry-run: 不生成任何文件 ==="
  echo "工作区      $FEAT_WT"
  echo "任务来源    ${TASKS_DIR:-命令行指定的任务文件}"
  echo "本批        ${BATCH_DESC}"
  if [[ $HAS_REVIEWER -eq 1 ]]; then
    echo "材料包      ${MATERIAL}（第 ${ROUND_NO} 轮, 审查范围 ${REVIEW_BASE:0:8}..工作区: ${REVIEW_NOTE}）"
    echo "必派表      本轮比对范围 ${ROUND_BASE:0:8}..工作区（${ROUND_NOTE}）"
    printf '%s\n' "${REVIEW_TABLE}" | sed 's#^#  #'
  else
    echo "材料包      不生成（这批没有审查角色）"
  fi
  echo "将生成 $N_TASK 份派发包："
  printf '%s' "$PLAN" | while IFS=$'\t' read -r tf role tier; do
    [[ -z "$role" ]] && continue
    echo "  ${role}（${tier}）  ←  $(basename "$tf")"
  done
  exit 0
fi

HANDOFF_RULES="$(awk '
  /^### 报告与完成交接$/ { in_section = 1; next }
  in_section && /^### / { exit }
  in_section && NF { print }
' "$REPO/agent-framework/rules/dispatch-standards.md")"
[[ -n "$HANDOFF_RULES" ]] || {
  echo "ERROR: 派发规则缺少报告与完成交接，整批未生成" >&2
  exit 2
}

if [[ $HAS_REVIEWER -eq 1 ]]; then
  PACKET_ARGS=(--base "$BASE_BRANCH")
  [[ "${REVIEW_BASE}" != "${BASE_SHA}" ]] && PACKET_ARGS+=(--since "${REVIEW_BASE}")
  bash "$SCRIPTS/review-packet.sh" "$FEAT_WT" "${PACKET_ARGS[@]}" || exit 3
  printf 'head=%s\nbase=%s\nround=%s\nreview_base=%s\napproved=%s\n' "${HEAD_SHA}" "${ROUND_BASE}" "${ROUND_NO}" "${REVIEW_BASE}" "${ROUND_APPROVED}" >"${ROUND_STATE}" \
    || { echo "ERROR: 写不了本轮比对范围记录: ${ROUND_STATE}" >&2; exit 3; }
  echo "第 ${ROUND_NO} 轮审查, 材料包审查范围 ${REVIEW_BASE:0:8}..工作区（${REVIEW_NOTE}）"
  echo "必派表（本轮比对范围 ${ROUND_BASE:0:8}..工作区: ${ROUND_NOTE}）:"
  printf '%s\n' "${REVIEW_TABLE}" | sed 's#^#  #'
  echo
fi

# 派发包正文：必读清单按角色拼，审查角色多一段材料包指向
write_packet() {
  local role="$1" task_abs="$2" packet="$3" report="$4" material="$5"
  local role_def="$REPO/agent-framework/agents/$role.md"
  # coder 的必读清单按任务类型裁剪：任务文件里写 `任务类型: 研究工具` 时不必读测试规范
  local task_kind=""
  task_kind="$(sed -n -E 's/^任务类型(:|：)[[:space:]]*//p' "$task_abs" | head -n 1 | tr -d '[:space:]')"
  local read_list="- $role_def   角色行为单一真相源"
  case "$role" in
    coder)
      case "$task_kind" in
        研究工具|工具)
          read_list="$read_list
- $REPO/agent-framework/rules/coding-standards.md   写代码的硬约束（读「错误处理」「检查器不能静默失效」两节）" ;;
        只改测试|测试)
          read_list="$read_list
- $REPO/agent-framework/rules/testing-standards.md   写测试的硬约束" ;;
        *)
          read_list="$read_list
- $REPO/agent-framework/rules/coding-standards.md   写生产代码的硬约束
- $REPO/agent-framework/rules/testing-standards.md   写测试的硬约束" ;;
      esac ;;
    *-reviewer)
      read_list="$read_list
- $REPO/agent-framework/rules/review-standards.md   审核分级与 finding 格式" ;;
    decision-auditor)
      read_list="$read_list
- $REPO/agent-framework/rules/decision-audit.md   复核判断标准与输出格式
- $REPO/agent-framework/rules/review-standards.md   severity 判定标准" ;;
  esac
  if [[ -n "$SUBDIR_RULES" ]]; then
    while IFS= read -r rule; do
      [[ -n "$rule" ]] || continue
      read_list="$read_list
- $rule   本批改动涉及的子系统规则"
    done <<< "$SUBDIR_RULES"
  fi
  if [[ "$role" == "coder" ]]; then
    if [[ -f "$ACCEPTANCE" ]]; then
      read_list="$read_list
- $ACCEPTANCE   本批验收清单（任务里引用的「第 N 条」在这里）"
    else
      read_list="$read_list
- 本批验收清单：工作区里没找到 ${ACCEPTANCE}，任务文件里引用清单条目时写了绝对路径就读那份"
    fi
  fi
  local checks=""
  case "$role" in
    coder) checks="standards-gate.sh lint-gate.sh test-runner.sh mutation-check.sh check_report.py" ;;
    *-reviewer) checks="standards-gate.sh lint-gate.sh check_findings.py check_report.py" ;;
    finding-verifier) checks="check_findings.py check_report.py" ;;
    *) checks="check_report.py" ;;
  esac
  local families=none
  case "${role}" in
    coder)
      case "${task_kind}" in
        研究工具|工具) families=PC ;;
        只改测试|测试) families=TC ;;
        *) families=PTC ;;
      esac ;;
    correctness-reviewer|silent-failure-reviewer) families=PC ;;
    test-power-reviewer) families=TC ;;
    complexity-reviewer) families=PTC ;;
  esac
  if [[ "${FRONTEND_BATCH}" -eq 1 && "${families}" != none ]]; then families="${families}S"; fi
  local checks_file="${packet%-packet.md}-checks.md"
  bash "${SCRIPTS}/check-list.sh" --families "${families}" ${checks} >"${checks_file}" 2>&1 || {
    echo "ERROR: 生成检查脚本说明失败 (check-list.sh --families ${families} ${checks}), 明细 ${checks_file}" >&2; exit 3; }
  read_list="$read_list
- ${checks_file}   按角色列出的检查材料（check-list.sh --families ${families} ${checks}）；遇违规看报错，缺少类别时按需跑 bash ${SCRIPTS}/check-list.sh --families all standards-gate.sh 查全"
  local lessons
  lessons="$(dirname "$(git -C "$REPO" rev-parse --path-format=absolute --git-common-dir)")/lessons/agents/$role.md"
  [[ -f "$lessons" ]] && read_list="$read_list
- $lessons   本角色尚未提炼的教训"
  [[ "${FRONTEND_BATCH}" -eq 1 ]] && read_list="$read_list
- ${FRONTEND_RULES}   本批任务或已知改动涉及前端页面或预览工具, 开工前完整读取"

  echo "# 派发包：$role @ $WT_NAME"
  echo
  echo "- 生成时间：$(date '+%Y-%m-%d %H:%M:%S')"
  echo "- 工作区：$FEAT_WT"
  echo "- 任务文件：$task_abs"
  [[ -n "$task_kind" ]] && echo "- 任务类型：${task_kind}（必读清单按此裁剪）"
  echo
  echo "## 开工第一步必读（第一条回复里同时发起读下面全部文件，一次读完，不一个一个读；读完之前不写任何代码、不产出结论）"
  echo
  echo "$read_list"
  echo
  echo "## 工作边界"
  echo
  echo "- 工作目录是 ${FEAT_WT}，只改这个目录内的文件"
  echo "- 读文件（含规范与日志）用 Read 带 offset/limit 分页；搜索带行数上限"
  echo "- 看改动先 git diff --stat 定规模"
  if [[ "${role}" == "coder" ]]; then
    echo "- 跑目标测试只用：bash $SCRIPTS/test-runner.sh $FEAT_WT <测试文件或 路径::测试名>（不直接敲 python、pytest 或 uv run）"
  fi
  echo "- 任务涉及前端页面或预览工具时, 开工前完整读取 ${FRONTEND_RULES}; 其余任务无需读取。"
  echo
  if [[ "${role}" == "coder" ]]; then
    echo "${GATE_REPAIR_RULES}"
    echo
  fi
  echo "## 输出纪律"
  echo
  echo "- 命令输出全文落文件、回传只带关键行（失败给报错行与末尾摘要，成功给结论行）"
  echo "- [方法] 在报告中说明改了哪些文件、每个文件改了什么，不贴完整 diff"
  echo
  if [[ -n "$material" ]]; then
    echo "## 材料包"
    echo
    echo "- 材料文件：$material"
    echo "- 完整 diff 与改动清单的路径写在材料文件里"
    echo "- 材料只标客观定位；需要的材料不在包内时自行扩大范围，并在 finding 里注明扩了哪些"
    echo
  fi
  echo "## 任务"
  echo
  cat "$task_abs"
  echo
  echo "## 完成后的回传"
  echo
  echo "- [方法] 报告指定路径：${report}（正式路径，不直接写）"
  if [[ "$role" == *-reviewer ]]; then
    echo "- [方法] 草稿路径：${report%.md}-draft.md，已按模板建好骨架：照骨架把每处「（待填）」换成实际内容；干活期间随写随存"
  elif [[ "$role" == coder ]]; then
    echo "- [方法] 草稿路径：${report%.md}-draft.md，干活期间随写随存；「绕过自检：」一行照 coder.md 的写法填（回执逐组照抄），「必读自检：」一行开工必读全部读完才填「已读完」；草稿末尾「## 脚本填的事实」节的「（脚本填）」由转正时 publish-artifact.sh 填（改动文件、派发包列了没改的文件、对改动文件跑 lint-gate.sh 与 standards-gate.sh --files 的退出码与日志、本组变异的 MUT= 行与汇总行），这些不手抄，报告正文写在这一节之前"
  elif [[ "$role" == finding-verifier ]]; then
    echo "- [方法] 草稿路径：${report%.md}-draft.md，干活期间随写随存；首部「格式校验:」「覆盖校验:」两行的「（脚本填）」由转正时 publish-artifact.sh 按 check_findings.py 的运行记录填（退出码与跑了几次），不手抄"
  else
    echo "- [方法] 草稿路径：${report%.md}-draft.md，干活期间随写随存"
  fi
  echo "- [方法] 全部做完后最后一次工具调用：bash $SCRIPTS/publish-artifact.sh ${report}（草稿转正, 失败按提示改草稿再跑）"
  echo "$HANDOFF_RULES"
  echo "- 报告首部 10 行内写结论摘要：做了什么、改了哪些文件、有没有未决或阻塞；审查类再给 finding 数与 severity 分布"
  echo "- [方法] 最终输出只需一句「报告已转正到 <路径>」；主线先读摘要，需要细节再读全文"
  echo
  echo "## 核对"
  echo
  echo "主线会跑 dispatch-check.sh 核对实际改动与指派范围；报告不是完成证明。"
}

echo "=== 派发包 (本批 ${BATCH_DESC}) ==="
CMDS=""
while IFS=$'\t' read -r tf role tier; do
  [[ -z "$role" ]] && continue
  task_name="$(basename "$tf" .md)"
  out_dir="$FEAT_WT/.dispatch/$task_name"
  mkdir -p "$out_dir" || { echo "ERROR: 派发包目录建不出来: $out_dir" >&2; exit 2; }
  packet="$out_dir/$role-packet.md"
  report="$out_dir/$role-report.md"
  material=""
  [[ "$role" == *-reviewer ]] && material="$MATERIAL"
  write_packet "$role" "$tf" "$packet" "$report" "$material" >"$packet"
  [[ -s "$packet" ]] || { echo "ERROR: 派发包没写出来: $packet" >&2; exit 2; }
  if [[ "$role" == *-reviewer && ! -e "${report%.md}-draft.md" ]]; then
    sed "s/<ROLE>/${role}/" "$REPO/agent-framework/templates/review-report.md" >"${report%.md}-draft.md" \
      || { echo "ERROR: 报告草稿骨架建不出来: ${report%.md}-draft.md" >&2; exit 2; }
  elif [[ "$role" == coder && ! -e "${report%.md}-draft.md" ]]; then
    printf '# coder 报告：%s\n\n绕过自检：（待填）\n\n必读自检：（待填）\n\n## 脚本填的事实\n\n（脚本填）\n' "${task_name}" >"${report%.md}-draft.md" \
      || { echo "ERROR: 报告草稿骨架建不出来: ${report%.md}-draft.md" >&2; exit 2; }
  elif [[ "$role" == finding-verifier && ! -e "${report%.md}-draft.md" ]]; then
    printf '%s\n' "格式校验: （脚本填）" "覆盖校验: （脚本填）" >"${report%.md}-draft.md" \
      || { echo "ERROR: 报告草稿骨架建不出来: ${report%.md}-draft.md" >&2; exit 2; }
  fi
  echo "[$task_name] ${role}（${tier}） → $packet"
  if [[ "$role" == "coder" ]]; then
    CMDS="${CMDS}  开发经理用本端子代理派 coder（DSH 按 agent-framework/README.md 的当前主模型 fast 档映射）：读 ${packet} 并严格按它执行（不要跑 dispatch-dsh.sh）"$'\n'
  else
    CMDS="${CMDS}  DSH 路线: bash $SCRIPTS/dispatch-dsh.sh $tf"$'\n'
    CMDS="${CMDS}  本端模型路线: 读 $packet 并严格按它执行（交给本端 ${tier} 档 ${role} 子代理, 通知回来跑 publish-artifact.sh --check ${report}）"$'\n'
  fi
done <<EOF
$PLAN
EOF

echo
echo "=== 照抄这些命令派发（$N_TASK 个）==="
printf '%s' "$CMDS"
echo
echo "回来后核对实际改动，报告不是完成证明："
echo "  bash $SCRIPTS/dispatch-check.sh $FEAT_WT --files <指派文件逗号分隔>"
