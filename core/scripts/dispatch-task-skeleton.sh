#!/usr/bin/env bash
# dispatch-task-skeleton.sh <FEAT_WT> [--terms "词1,词2"] <派发项>...
#
# 一次生成本批要派的全部任务文件，主线只填空。审查与实现同一条命令。
#
# 派发项写成 <角色>[:<组名>][=<源文件相对路径>]：
#   coder:build-exit-order=app/core_service/risk_scan.py   带源文件的角色，调研项由脚本查好
#   coder:build-sector-risk=app/core_service/sector.py     同批多组同角色靠组名区分
#   silent-failure-reviewer                              不带源文件的角色，出空模板
# 同批同一角色出现两次以上时组名要写成 <轮次>-<改什么>: 轮次是 build、fix 或 r<N>（第 N 轮审核）,
# 例 build-wiring、r2-entry、fix-web; 不合规整批不生成。
#
# 骨架分节按角色给：带源文件的出五项必填（候选测试文件、现成 fixture、镜像侧命中
# 位置由脚本摆好，主线填改哪里、不该改与「任务类型:」那一行；路径一律写工作区绝对路径）；*-reviewer 出「审什么 / 相关文件与行范围」，
# 审查角色另出「本轮重点提交」（分支相对 main 的提交, 脚本列好）与已处置不重审一句;
# 验收清单有一行写了存量迁移类字样 (controlled-common.sh 的 MIGRATION_TERMS, 同一分句里前面带「不 / 无 / 没有 / 未」的不算) 或本批改了建库函数里的表结构的批次 correctness-reviewer 另出「镜像迁移实跑」；
# 其余角色出「任务 / 范围与上限」。分节标记与 batch-dispatch.sh 的必填校验对齐。
# 候选测试文件与 fixture 只对 app/<子系统>/ 下的源文件推得出; 镜像侧只搜 app/ 下的 .py,
# CSS、JS、模板与 agent-framework/ 里的镜像侧搜不到, 空结果不代表没有。=<源文件> 要已存在。
#
# 文件落 <wt>/.dispatch/tasks/<YYYY-MM-DD>-<HHMM>[-<组名>]-<角色名>.md，文件名由脚本
# 按规范拼，主线不手拼。一条命令生成的全部文件共用同一个时间戳，那个时间戳就是批次号。
# 结束时打印带本次文件清单的 batch-dispatch.sh 命令, 填完空后照抄, 只派这些文件。
#
# Exit codes:
#   0 = 全部生成成功
#   2 = 参数错 / 角色不存在 / 源文件不存在 / 组名非法 / 同批多组同角色组名不是 <轮次>-<改什么> / 同批内组名与角色撞车
set -o pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/controlled-common.sh" && follow_worktree_framework "$@"

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SCRIPTS="$REPO/agent-framework/scripts"
source "$SCRIPTS/controlled-common.sh"

usage() {
  echo "usage: dispatch-task-skeleton.sh <FEAT_WT> [--terms \"词1,词2\"] <角色>[:<组名>][=<源文件>]..." >&2
}

[[ $# -ge 1 ]] || { usage; exit 2; }
WT="$1"; shift
TERMS=""
SPECS=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    --terms) [[ $# -ge 2 ]] || { usage; exit 2; }; TERMS="$2"; shift 2 ;;
    -*) echo "ERROR: 未知参数: $1" >&2; usage; exit 2 ;;
    *) SPECS[${#SPECS[@]}]="$1"; shift ;;
  esac
done

[[ -d "$WT" ]] || { echo "ERROR: wt not exist: $WT" >&2; exit 2; }
WT="$(cd "$WT" && pwd)"
[[ ${#SPECS[@]} -gt 0 ]] || { echo "ERROR: 没给派发项，派几个写几个" >&2; usage; exit 2; }

TASKS_DIR="$WT/.dispatch/tasks"

# 先整批校验，一项不合规就不生成任何文件。
# 一条记录一行、字段用制表符分隔存进 PLAN，不用多个并行数组——
# bash 3.2 在 set -u 下展开空数组会报 unbound 并中断循环，多组只会生成第一组。
PLAN=""
SEEN=""
BAD=""
for spec in "${SPECS[@]}"; do
  src=""; head="$spec"
  if [[ "$spec" == *"="* ]]; then
    head="${spec%%=*}"; src="${spec#*=}"
  fi
  role="$head"; group=""
  if [[ "$head" == *":"* ]]; then
    role="${head%%:*}"; group="${head#*:}"
  fi
  if [[ ! -f "$REPO/agent-framework/agents/$role.md" ]]; then
    BAD="${BAD}${spec}  角色定义不存在: agent-framework/agents/${role}.md"$'\n'; continue
  fi
  if [[ -n "$group" && ! "$group" =~ ^[a-z0-9]+(-[a-z0-9]+)*$ ]]; then
    BAD="${BAD}${spec}  组名只能用小写字母数字和连字符"$'\n'; continue
  fi
  if [[ -n "$src" && ! -f "$WT/$src" ]]; then
    BAD="${BAD}${spec}  源文件不存在: ${WT}/${src}"$'\n'; continue
  fi
  key="${group:+$group-}$role"
  if [[ " $SEEN " == *" $key "* ]]; then
    BAD="${BAD}${spec}  同批里组名与角色撞车了（${key}），给它一个不同的组名"$'\n'; continue
  fi
  SEEN="$SEEN $key"
  PLAN="${PLAN}${role}	${group}	${src}"$'\n'
done

while IFS=$'\t' read -r role group src; do
  [[ -n "$role" ]] || continue
  n_same="$(printf '%s' "$PLAN" | awk -F'\t' -v r="$role" '$1 == r' | wc -l | tr -d ' ')"
  [[ "$n_same" -ge 2 ]] || continue
  if [[ ! "$group" =~ ^(build|fix|r[0-9]+)-[a-z0-9]+(-[a-z0-9]+)*$ ]]; then
    BAD="${BAD}${role}:${group:-（没给组名）}  同批 ${n_same} 组 ${role}, 组名要写成 <轮次>-<改什么>（build-wiring、r2-entry、fix-web）"$'\n'
  fi
done <<EOF
$PLAN
EOF

if [[ -n "$BAD" ]]; then
  echo "ERROR: 派发项校验不通过，整批未生成：" >&2
  printf '%s' "$BAD" | sed 's#^#  #' >&2
  exit 2
fi

mkdir -p "$TASKS_DIR" || { echo "ERROR: 任务目录建不出来: $TASKS_DIR" >&2; exit 2; }
STAMP="$(date '+%Y-%m-%d-%H%M')"

# 带源文件的角色：调研项由脚本查好
write_src_skeleton() {
  local src="$1"
  local sub base test_dir total hits
  sub="$(printf '%s' "$src" | sed -E 's#^app/([^/]+)/.*#\1#')"
  [[ "$sub" == "$src" ]] && sub=""
  test_dir="$WT/tests/${sub}"
  base="$(basename "$src" .py)"

  echo "任务类型: （主线填：A 从零实现 / B 修 finding / 研究工具 / 只改测试 选一）"
  echo
  echo "## 改哪里"
  echo
  if [[ -n "$src" ]]; then
    echo "$WT/$src:行号（主线补：哪个函数、第几行、改成什么；另起的说明行以中文词开头，行首是文件名或相对路径的按文件声明拒发）"
  else
    echo "（主线填：新建哪个文件，或改哪个文件的哪个函数第几行、改成什么；文件行行首写 $WT/ 下的绝对路径，说明行以中文词开头）"
  fi
  echo
  echo "## 测试文件"
  echo
  if [[ -n "$sub" && -d "$test_dir" ]]; then
    total="$(ls "$test_dir"/test_*.py 2>/dev/null | wc -l | tr -d ' ')"
    hits="$(grep -rl "$base" "$test_dir"/*.py 2>/dev/null | head -8)"
    if [[ -n "$hits" ]]; then
      echo "提到 ${base} 的测试（该目录共 ${total} 个）："
      printf '%s\n' "$hits" | sed 's#^#- #'
    else
      echo "没有测试直接提到 ${base}（该目录共 ${total} 个）："
      ls "$test_dir"/test_*.py 2>/dev/null | head -12 | sed 's#^#- #'
    fi
  else
    echo "（源文件不在 app/<子系统>/ 下或没有对应 tests 目录，脚本推不出候选；主线补）"
  fi
  echo
  echo "## fixture"
  echo
  if [[ -n "$sub" && -d "$test_dir" ]]; then
    grep -rn -A1 "@pytest.fixture" "$test_dir"/*.py 2>/dev/null | grep "def " | head -15 | sed 's#^#- #'
    echo
    echo "（上面是该目录现成的 fixture；主线选用哪个）"
  else
    echo "（主线补）"
  fi
  echo
  echo "## 镜像坐标"
  echo
  if [[ -n "$TERMS" ]]; then
    printf '%s' "$TERMS" | tr ',' '\n' | while IFS= read -r t; do
      [[ -z "$t" ]] && continue
      echo "- 关键词 $t 命中："
      grep -rn --include=*.py "$t" "$WT/app" 2>/dev/null | head -5 | sed 's#^#    #'
    done
    echo
    echo "（只搜了 app/ 下的 .py；CSS、JS、模板与 agent-framework/ 的镜像侧另查，无命中不代表没有镜像侧）"
    echo "（主线从上面挑出真正的镜像侧，写清文件与行号）"
  else
    echo "（给 --terms 关键词可由脚本列出命中位置；主线也可直接填）"
  fi
  echo
  echo "## 不该改"
  echo
  echo "（主线填：同文件中相似但不该改的地方）"
}

write_reviewer_skeleton() {
  echo "## 审什么"
  echo
  echo "（主线填：这个角色本批盯什么，一两句说清）"
  echo
  echo "## 相关文件与行范围"
  echo
  echo "（主线填：改动涉及的上游调用点、镜像侧文件、同文件中相似但不该改的地方，按行范围写；只放客观定位，不放对改动的解释）"
  echo
  echo "## 本轮重点提交"
  echo
  local commits
  commits="$(git -C "$WT" log --oneline main..HEAD)"
  if [[ -n "$commits" ]]; then printf '%s\n' "$commits" | sed 's/^/- /'; else echo "（分支上没有相对 main 的提交）"; fi
  echo
  echo "上一轮及更早已处置的 finding（见决策记录）不重审，只看它们的修复有没有引入新问题。"
}

write_migration_skeleton() {
  echo
  echo "## 镜像迁移实跑"
  echo
  echo "（主线填：复制主仓库 data/ 下哪几个库、迁移与建库命令、迁完按新逻辑跑几轮什么；迁移脚本与建库代码本轮没改的写「本轮未改，沿用第 N 轮实跑结果」）"
}

write_verifier_skeleton() {
  echo "## 报告清单"
  echo
  echo "（主线填：本批每个审查角色一行，格式 <角色名><TAB><FEAT_WT>/.dispatch/<本批时间戳>-<角色名>/<角色名>-report.md；每个角色各有独立派发包目录，路径给全它照着读）"
  echo
  echo "## 验收清单绝对路径"
  echo
  echo "（主线填：本批验收清单的绝对路径，核 spec 引用真假要用）"
}

write_enumerator_skeleton() {
  echo "## 业务量清单"
  echo
  echo "（主线填：本次改动涉及的每个业务量一行，写清是什么 + 已知的别名 / 字段名 / 列名；漏一个量它就不会去找）"
  echo
  echo "## 搜索范围与上限"
  echo
  echo "（主线填：搜哪些目录、要不要含 trading_view/ 与模板，写绝对路径与上限）"
}

write_plain_skeleton() {
  echo "## 任务"
  echo
  echo "（主线填：要这个角色做什么）"
  echo
  echo "## 范围与上限"
  echo
  echo "（主线填：读哪些文件、读哪几段、搜索范围上限，写绝对路径）"
}

N=0
GENERATED=""
while IFS=$'\t' read -r role group src; do
  [[ -z "$role" ]] && continue
  task_file="$TASKS_DIR/${STAMP}${group:+-$group}-${role}.md"
  if [[ -n "$src" ]]; then
    write_src_skeleton "$src" >"$task_file"
  elif [[ "$role" == coder ]]; then
    write_src_skeleton "" >"$task_file"
  elif [[ "$role" == *-reviewer ]]; then
    write_reviewer_skeleton >"$task_file"
    if [[ "$role" == correctness-reviewer ]] && migration_batch "$WT"; then
      write_migration_skeleton >>"$task_file"
    fi
  elif [[ "$role" == finding-verifier ]]; then
    write_verifier_skeleton >"$task_file"
  elif [[ "$role" == usage-enumerator ]]; then
    write_enumerator_skeleton >"$task_file"
  else
    write_plain_skeleton >"$task_file"
  fi
  [[ -s "$task_file" ]] || { echo "ERROR: 任务文件没写出来: $task_file" >&2; exit 2; }
  N=$((N + 1))
  GENERATED="${GENERATED} ${task_file}"
  echo "  $task_file"
done <<EOF
$PLAN
EOF

echo "[task-skeleton] 批次 $STAMP 生成 $N 份任务文件（上面这些）"
echo "[task-skeleton] 下一步：挨个填空，全部填完后整批派发 (只派本次生成的这些文件)"
echo "  bash ${SCRIPTS}/batch-dispatch.sh ${WT}${GENERATED}"
