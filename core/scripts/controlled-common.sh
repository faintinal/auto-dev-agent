# shellcheck shell=bash
# controlled-common.sh: 受控脚本公共片段, 由受控脚本 source, 不单独执行。
# require_main_repo_cwd: 按工作目录解析仓库根的脚本开头调用; 当前目录不在主仓库根 (在功能工作区里或不在仓库里) 时报错 exit 2。
#   做法: 回主仓库根执行, 工作区路径用参数传, 不跨调用持久 cd。
# report_criteria_version <判据文件绝对路径>...: 门禁开跑时调用, 每个判据文件打印一行「判据版本: <文件> @ <最近提交号>」,
#   有未提交改动的标「有未提交改动」; 末行「判据可作出口: 是|否」。为否时本次结论不作本批出口判断: 先提交判据脚本, 再重跑门禁。
# gate_result_line <FEAT_WT> <退出码> <模式>: 门禁日志末行「GATE_RESULT exit= mode= tree= dirty=」, 记退出码、模式 (full|touched|diff|files)、
#   HEAD 的树对象与工作区有无未提交改动; 有未提交改动时另记 wtree= (连同未跟踪文件的工作区内容树; 新对象只写 gate_objects_dir 给的临时目录, 不写仓库, 目录留着供 gates_cover_code 借读)。
# gates_cover_code <FEAT_WT> [full]: 核 lint-gate (diff)、standards-gate (diff)、coverage-gate 最新日志末行 GATE_RESULT 都是 exit=0,
#   且跑时的代码树 (dirty=0 取 tree, dirty=1 取 wtree, 主线随后原样提交的未提交改动因此照认) 跟 HEAD 在代码上没有差别 (交付记录、教训队列、需求池、业务知识、变异库的改动不算); 覆盖率不带 full 时 touched 或 full 都认,
#   带 full 时只认 full; 当时的树对象在仓库与 gate_objects_dir 里都读不到 (临时目录被清) 时单独报出, 重跑门禁。不满足的逐条打印, return 1。每轮综合审与专项审派审前 (dispatch-cross-model.sh、batch-dispatch.sh) 不带 full 核;
#   实现与审核阶段交接前 (handoff.sh 3) 带 full 核, 不满足时先跑 lint-gate.sh <wt> && coverage-gate.sh <wt> (不带 --touched) && standards-gate.sh <wt>。
# rebased_rev <FEAT_WT> <提交>: 提交是 HEAD 的祖先时原样打印; 不是 (分支变基过、squash 过) 时打印它的分支内容落到当前主干上的那一版
#   (以当前分叉点为父、只含那份树的提交对象, 下游按提交用),
#   作「上一轮以来」比对的起点, 主干带进来的改动不算; 算不出 return 1。
# behind_main_line <FEAT_WT> <对比分支>: 分支落后对比分支时打印「落后 <分支> N 个提交」与双方都改过的文件; 不落后时不打印。
# migration_batch <FEAT_WT>: 工作区 delivery-records/specs/ 下的验收清单写了存量迁移、迁移脚本、数据迁移, 或提到旧表、旧库、删列删表补列加列、跑一次建库 (建库函数改造已有库表),
#   或本批改了建库函数里的表结构 (相对 main 分叉点 app/db_init.py 有建删改表或列定义的增删行, 与 check_acceptance.py 的 SCHEMA_DDL 同一判法) 时 return 0;
#   batch-dispatch.sh 据此要求 correctness-reviewer 任务带「## 镜像迁移实跑」节, dispatch-task-skeleton.sh 据此出这一节骨架。
# follow_worktree_framework "$@": 入口脚本 set 之后第一句调用。参数里有本仓库功能工作区的路径 (工作区本身或其中的文件)、且本脚本是
#   主仓库那份时, 改由该工作区里同一路径的那份执行 (exec, 参数不变), 让一批的检查用该批分支里的框架; 工作区里没有这份、本脚本已是
#   工作区那份、或环境变量 FRAMEWORK_FOLLOWED 已设时照常往下跑; 工作区有这份却没检出 agent-framework/agents 或 lessons 时报错 exit 2。带启动快照的脚本 (先把自己复制到临时目录再执行) 在调用前设好
#   SELF_PATH 为原文件路径, 本函数按它认「本脚本」, 不按临时副本。Python 检查脚本走 follow_worktree.py, 同一口径。
# project_python: 打印主仓库项目解释器 .venv/bin/python 的绝对路径 (在功能工作区与独立工作区里同样指主仓库那份), 没有时报错 return 2;
#   框架脚本跑 Python 一律用它: PY="$(project_python)" || exit 2。系统自带的 python3 版本旧, 不用。

require_main_repo_cwd() {
  local top common main_root
  top="$(git rev-parse --show-toplevel 2>/dev/null)" || {
    echo "ERROR: 当前目录 $(pwd) 不在 git 仓库里; 回主仓库根执行, 工作区路径用参数传" >&2
    exit 2
  }
  common="$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null)" || {
    echo "ERROR: 取不到主仓库位置 (git rev-parse --git-common-dir 失败)" >&2
    exit 2
  }
  main_root="$(cd "$(dirname "${common}")" && pwd -P)"
  top="$(cd "${top}" && pwd -P)"
  if [[ "${top}" != "${main_root}" ]]; then
    echo "ERROR: 当前目录在 ${top}, 不在主仓库根 ${main_root}; 本脚本按工作目录解析仓库根, 在这里跑会落到错的仓库" >&2
    echo "  回主仓库根执行: (cd ${main_root} && bash <本脚本> <参数>), 工作区路径用参数传" >&2
    exit 2
  fi
}

follow_worktree_framework() {
  [[ -z "${FRAMEWORK_FOLLOWED:-}" ]] || return 0
  local self dir common main_root arg probe top target src
  src="${SELF_PATH:-${BASH_SOURCE[1]}}"
  dir="$(cd "$(dirname "${src}")" && pwd -P)"
  self="${dir}/$(basename "${src}")"
  common="$(git -C "${dir}" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)" || return 0
  main_root="$(cd "$(dirname "${common}")" && pwd -P)"
  top="$(git -C "${dir}" rev-parse --show-toplevel 2>/dev/null)" || return 0
  [[ "$(cd "${top}" && pwd -P)" == "${main_root}" ]] || return 0
  for arg in "$@"; do
    [[ -e "${arg}" ]] || continue
    probe="${arg}"
    [[ -d "${probe}" ]] || probe="$(dirname "${probe}")"
    top="$(git -C "${probe}" rev-parse --show-toplevel 2>/dev/null)" || continue
    top="$(cd "${top}" && pwd -P)"
    [[ "${top}" != "${main_root}" ]] || continue
    [[ "$(git -C "${top}" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)" == "${common}" ]] || continue
    target="${top}/${self#"${main_root}"/}"
    [[ -f "${target}" ]] || return 0
    if [[ ! -d "${top}/agent-framework/agents" || ! -d "${top}/lessons" ]]; then
      echo "ERROR: ${top} 只检出了部分框架, 跟随过去找不到角色定义与教训: git -C ${top} sparse-checkout add agent-framework lessons 后重跑" >&2
      exit 2
    fi
    break
  done
  [[ -n "${target:-}" && -f "${target}" ]] || return 0
  FRAMEWORK_FOLLOWED=1 exec bash "${target}" "$@"
}

report_criteria_version() {
  local f dir rel sha dirty exit_ok=1
  for f in "$@"; do
    dir="$(dirname "${f}")"
    rel="$(git -C "${dir}" ls-files --full-name -- "$(basename "${f}")" 2>/dev/null)"
    if [[ -z "${rel}" ]]; then
      echo "判据版本: ${f} @ 未跟踪"
      exit_ok=0
      continue
    fi
    sha="$(git -C "${dir}" log -1 --format=%h -- "$(basename "${f}")" 2>/dev/null)"
    dirty="$(git -C "${dir}" status --porcelain -- "$(basename "${f}")" 2>/dev/null)"
    if [[ -n "${dirty}" ]]; then
      echo "判据版本: ${rel} @ ${sha:-无提交} (有未提交改动)"
      exit_ok=0
    else
      echo "判据版本: ${rel} @ ${sha:-无提交}"
    fi
  done
  if [[ "${exit_ok}" -eq 1 ]]; then
    echo "判据可作出口: 是"
  else
    echo "判据可作出口: 否 (判据脚本未跟踪或有未提交改动; 先提交判据脚本, 再重跑本门禁作出口判断)"
  fi
}

gate_objects_dir() {
  echo "/tmp/__gate_objects-$(basename "$1")"
}

gate_result_line() {
  local tree dirty=0 idx tmp objs common wtree
  tree="$(git -C "$1" rev-parse 'HEAD^{tree}' 2>/dev/null || echo none)"
  [[ -z "$(git -C "$1" status --porcelain 2>/dev/null)" ]] || dirty=1
  if [[ "${dirty}" == 0 ]]; then
    echo "GATE_RESULT exit=$2 mode=$3 tree=${tree} dirty=${dirty}"
    return 0
  fi
  idx="$(git -C "$1" rev-parse --path-format=absolute --git-path index)"
  common="$(git -C "$1" rev-parse --path-format=absolute --git-common-dir)"
  tmp="/tmp/__gate_index.$$.${RANDOM}"
  objs="$(gate_objects_dir "$1")"
  mkdir -p "${objs}"
  if [[ -f "${idx}" ]]; then cp "${idx}" "${tmp}"; fi
  if wtree="$(export GIT_INDEX_FILE="${tmp}" GIT_OBJECT_DIRECTORY="${objs}" GIT_ALTERNATE_OBJECT_DIRECTORIES="${common}/objects"
    git -C "$1" add -A . && git -C "$1" write-tree)"; then :; else wtree=none; fi
  rm -f "${tmp}"
  echo "GATE_RESULT exit=$2 mode=$3 tree=${tree} dirty=${dirty} wtree=${wtree}"
}

gates_cover_code() {
  local wt="$1" cov="full|touched" pair gate mode log line tree rc=0
  local -x GIT_ALTERNATE_OBJECT_DIRECTORIES
  GIT_ALTERNATE_OBJECT_DIRECTORIES="$(gate_objects_dir "${wt}")"
  [[ "${2:-}" == full ]] && cov="full"
  for pair in "lint-gate:diff" "standards-gate:diff" "coverage-gate:${cov}"; do
    gate="${pair%%:*}"
    mode="${pair##*:}"
    log="/tmp/${gate}-$(basename "${wt}").log"
    line="$(grep '^GATE_RESULT ' "${log}" 2>/dev/null | tail -n 1 || true)"
    tree="$(sed -n 's/.* tree=\([0-9a-f]*\) .*/\1/p' <<<"${line}")"
    [[ "${line}" == *" dirty=1 wtree="* ]] && tree="$(sed -n 's/.* wtree=\([0-9a-f]*\)$/\1/p' <<<"${line}")"
    if [[ -z "${line}" ]]; then
      echo "${gate}: 没有带 GATE_RESULT 的日志 ${log}"
      rc=1
    elif [[ "${line}" != *" exit=0 "* || ! "${line}" =~ \ mode=(${mode})\  || ! "${line}" =~ \ dirty=(0$|1\ wtree=[0-9a-f]+$) || -z "${tree}" ]]; then
      echo "${gate}: 最新一次不是对已提交代码的 mode=${mode} 通过结果: ${line}"
      rc=1
    elif ! git -C "${wt}" cat-file -e "${tree}^{tree}" 2>/dev/null; then
      echo "${gate}: 当时的树 ${tree:0:12} 已读不到 (临时目录 ${GIT_ALTERNATE_OBJECT_DIRECTORIES} 被清), 重跑这道门禁"
      rc=1
    elif ! git -C "${wt}" diff --quiet "${tree}" HEAD -- . ':(exclude)delivery-records' ':(exclude)lessons' \
        ':(exclude)backlog.md' ':(exclude)business-knowledge' ':(exclude)mutations' 2>/dev/null; then
      echo "${gate}: 最新一次通过之后代码又改过 (当时树 ${tree:0:12})"
      rc=1
    fi
  done
  return "${rc}"
}

rebased_rev() {
  local old new tree
  if git -C "$1" merge-base --is-ancestor "$2" HEAD; then echo "$2"; return 0; fi
  old="$(git -C "$1" merge-base "$2" main)" || return 1
  new="$(git -C "$1" merge-base HEAD main)" || return 1
  tree="$(git -C "$1" merge-tree --write-tree --merge-base="${old}" "${new}" "$2" | head -n 1)" || return 1
  [[ -n "${tree}" ]] || return 1
  git -C "$1" commit-tree "${tree}" -p "${new}" -m "rebased round base of $2" || return 1
}

behind_main_line() {
  local base n overlap
  base="$(git -C "$1" merge-base "$2" HEAD 2>/dev/null)" || return 0
  n="$(git -C "$1" rev-list --count "${base}..$2" 2>/dev/null || echo 0)"
  [[ "${n}" -gt 0 ]] || return 0
  overlap="$(LC_ALL=C comm -12 <(git -C "$1" diff --name-only "${base}" "$2" | LC_ALL=C sort) \
    <({ git -C "$1" diff --name-only "${base}"; git -C "$1" ls-files --others --exclude-standard; } | LC_ALL=C sort -u))"
  echo "落后 $2 ${n} 个提交: 先变基 (git -C $1 rebase $2), 核对下列交集后重跑"
  if [[ -n "${overlap}" ]]; then
    printf '  双方都改过: %s\n' ${overlap}
  else
    echo "  双方都改过: 无 (变基不会冲突)"
  fi
}

MIGRATION_TERMS='存量迁移|迁移脚本|数据迁移|换库|旧表|旧库|删列|删表|补列|加列|跑一次建库|ALTER TABLE|DROP COLUMN'
migration_batch() {
  local f py
  for f in "${1}"/delivery-records/specs/*-acceptance.md; do
    [[ -f "${f}" ]] || continue
    grep -E "${MIGRATION_TERMS}" "${f}" | grep -qvE "(不|无|无需|没有|未|保留|残留)[^，。；]{0,8}(${MIGRATION_TERMS})" && return 0
  done
  py="$(project_python)" || return 0
  "${py}" -c 'import sys; sys.path.insert(0, sys.argv[1]); import check_acceptance as c; wt = sys.argv[2]
sys.exit(0 if "app/db_init.py" in c.changed_files(wt) and c.SCHEMA_DDL.search(c.file_diff(wt, "app/db_init.py")) else 1)' \
    "$(dirname "${BASH_SOURCE[0]}")" "${1}"
}

# 随机测试顺序的种子由主进程读一次上次的值 (读不到新取) 以整数传给 pytest-randomly; 写成 last 时各并行子进程各自读写同一缓存文件, 读到别人清空未写完的空文件就另取种子, 收集顺序不一致整轮报错
pytest_randomly_seed() {
  local seed
  seed="$(tr -cd '0-9' 2>/dev/null <"${1}/.pytest_cache/v/randomly_seed")"
  [[ -n "${seed}" ]] || seed="$(od -An -N4 -tu4 /dev/urandom | tr -cd '0-9')"
  printf '%s\n' "${seed}"
}

project_python() {
  local probe common py
  for probe in "${1:-}" "${AUTO_DEV_PROJECT_DIR:-}" "${PWD}" "$(dirname "${BASH_SOURCE[0]}")"; do
    [[ -n "${probe}" && -e "${probe}" ]] || continue
    [[ -d "${probe}" ]] || probe="$(dirname "${probe}")"
    common="$(git -C "${probe}" rev-parse --path-format=absolute --git-common-dir 2>/dev/null || true)"
    [[ -n "${common}" ]] || continue
    py="$(dirname "${common}")/.venv/bin/python"
    if [[ -x "${py}" ]]; then
      printf '%s\n' "${py}"
      return 0
    fi
  done
  echo "ERROR: 找不到项目解释器 .venv/bin/python（请先在目标项目根目录初始化虚拟环境）" >&2
  return 2
}
