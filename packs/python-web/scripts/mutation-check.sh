#!/usr/bin/env bash
# mutation-check.sh <FEAT_WT> --spec <spec 文件>
# mutation-check.sh <FEAT_WT> --one <文件> <原文> <改成> <pytest 目标>
# mutation-check.sh --rerun-touched <FEAT_WT> [--base <ref>]
# mutation-check.sh --save-history <FEAT_WT>
# mutation-check.sh <FEAT_WT> --retarget <旧目标> <新目标> | --drop
# mutation-check.sh <FEAT_WT> --drop-entry <文件> <原文> <改成> <pytest 目标> [<锚点>]
# mutation-check.sh <FEAT_WT> --probe <文件> <原文> <改成> <pytest 目标、测试文件或目录> [<锚点>]
# mutation-check.sh <FEAT_WT> --self <自己的派发包目录> --probe <同上>
#
# --self: 只配 --probe, 清单设计这类自己还没转正的 coder 试跑自己写的清单时用: 开跑前「报告还没转正」的检查不算这一个包, 别的包照查。
# --probe: 核实与修前补证用的单条探针, 同 --one 但只跑不入库: 目标可以是整个测试文件或目录, 原文短也不要求锚点;
#   留痕写 <时间戳>-probe.{spec,results}, --rerun-touched、--save-history 与回执都不读它。
# --drop-entry: 从库删掉单条 (判过等价、或「改成」靠已删的列名才变红的), 记进 <wt>/.dispatch/mutations/dropped-entries.tsv,
#   --rerun-touched 与 --save-history 不再从历史留痕把它捞回; 之后 --spec / --one 重新跑红的同一条照常入库并撤掉这条记录.
# --retarget: 用例改名或几个用例合并成一个后, 把变异清单库里指向旧目标的条目改指新目标: 改指后的条目先逐条校验,
#   全过才把旧条目移出库, 再按 --spec 流程跑一遍, 变红的并回库; 仍绿的说明新用例抓不住这条, 修测试后用 --spec 重录.
#   --drop 只用于用例连同它守的判断一起删了: 指向旧目标的条目直接从库删掉.
# 逐条变异验证：把实现改回缺陷形态，确认对应测试变红，再还原。
# 每条变异在工作区的临时副本 /tmp/mutation-check-<wt>/copy<N>/ 里改、跑、还原 (复制时不带版本库元数据、.venv、.dispatch、
# mutations、data、交付记录与缓存), 工作区本身的文件全程不改; 副本最多 6 份 (CPU 核数的四分之三), 各跑分到的变异, 同时进行。
# 备份还原全程用 cp，不碰版本控制。
#
# spec 文件每行一条变异，TAB 分隔；空行与 # 开头跳过：
#   <相对 FEAT_WT 的文件><TAB><原文><TAB><改成><TAB><pytest 目标>[<TAB><锚点>]
# 原文与改成按字面替换，原文必须在该文件中恰好出现一次。
# 原文出现多次时写第 5 列锚点: 锚点在文件里恰好出现一次, 替换锚点起第一次出现的原文;
# 锚点所在行是 def / async def / class 时, 只在这个函数或类里找 (到下一行缩进不深于它的代码为止),
# 落在它外面的算找不到 (函数改写后原文挪进别的函数, 库条目按 --rerun-touched 剔除、计入 DROPPED)。
# TAB 与换行是字段分隔符，原文里不能含这两个字符。原文与改成要跨行时用 ⏎ 表示换行 (读入时还原成真换行,
# 跨行的原文写全每一行、续行带原缩进); 字面 \n 照字面不当换行。
#
# 开跑前逐条校验, 任一条不合格则一条都不执行, 逐条列出 "第 N 条: 原因" 后 exit 2:
#   4 列或带锚点 5 列; 文件列是相对 FEAT_WT 的路径且文件存在; 原文与改成不含被当成换行的字面 \n (跨行用 ⏎);
#   原文按子串恰好出现 1 次 (有锚点时锚点恰好 1 次且其后、锚点所在函数或类里找得到原文), 以空白开头时命中处从行首开始;
#   pytest 目标含 ::, 不含 [ ] 与空格, 在工作区 --collect-only 收集得到;
#   原文去首尾空白后不足 20 字时必须带锚点;
#   --spec 清单不在 <wt>/.dispatch/mutations/ 下; --one 4 个参数或带锚点 5 个.
#
# --rerun-touched: 本轮改动 = 工作区相对 <ref> 的差异 (含未提交与未跟踪, <ref> 默认 HEAD, 即还没提交的这一轮),
# 收集变异清单库与 <wt>/.dispatch/mutations/ 下历史留痕里最近一次变红的条目中, 原文落在本轮改动行上的,
# 以及目标用例本身本轮改过的 (按用例判: 用例函数含装饰器改了, 或它用到的同文件辅助定义、同目录及以上 conftest.py 里的定义改了;
# 新增或解析不了的测试文件整份算)
# (留痕里判过等价的绿条目、换掉的旧目标不收; 未跟踪文件整份算改动, 纯删除算删除处上下相邻两行),
# 按 文件 + 去首尾空白的原文与改成 + 目标 + 锚点 去重, 校验不合格的剔除并逐条打印
# (原文在当前文件里不唯一的另打印「原文不唯一」), 余下合成 /tmp 下的临时清单按 --spec 流程跑; 一条都没有时 exit 0.
# 末尾打印 DROPPED=<被删掉或目标已不在而没重跑的条目数>: 只报数, 含只在留痕里、不在库的旧原文, 库里实删几条看「从变异清单库删掉」;
# 这次从库删掉、又在本工作区留痕里录过的 (本批录入的) 逐条全字段打印「待判重录」并存成 <wt>/.dispatch/mutations/<时间戳>-rerun-rerecord.tsv,
# 打印 RERECORD_FILE=<路径>: 原文被本轮改写或搬走的按新原文写进本轮新增清单重录, 判断已删掉的不重录; 改动前就有的旧条目失效不重录。
#
# 变异清单库 <wt>/mutations/: 按 pytest 目标所在测试文件各一份 TSV (tests/<子路径>.py 对应 mutations/<子路径>.tsv),
# 只收变红的条目, 同一条只留一份、按行排序. --spec / --one 跑完 exit 0 或 3 时把本次变红的并进库,
# exit 2 时一条不并 (--retarget 已移出的旧条目在内), 末尾打印未入库条数并追加进 .results, 用 --save-history 补入;
# --rerun-touched 同时从库里挑条目, 代码或测试文件已删、原文已找不到、校验不过的库条目从库里删掉;
# 测试文件本轮改过且目标收集不到 (用例删了、改名或合并) 的留在库里, 用 --retarget 改指或删; 入库按同一去重键, 只差首尾空白的同一条只留一份,
# 锚点写法不同但落在同一业务行的同一条 (文件、业务行、原文、改成、目标相同) 也只留一份; 新入库的与因锚点写法不同被拦下的逐条打印,
# 入库输出 (含并库失败的报错) 追加进本次 .results 留痕;
# --save-history 把 <wt>/.dispatch/mutations/ 下历次留痕里最近一次变红、且按当前代码校验通过的条目并进库.
# 工作区没有 mutations/ 目录时不入库也不读库.
#
# 判定口径：基线必须 pytest exit 0，变异后必须 exit 1 才算变红。
# 其他退出码记 SKIP 而不是变红——pytest exit 5 是没收集到测试，
# 把它当变红会让写错测试目标的变异看起来通过了。
# 基线 exit 4/5 记 ERROR (基线收集失败).
# 变异后的 .py 文件先在进程内编译, 编译不过记 SKIP 不跑测试 (语法错让用例失败不算变红).
# 基线按 pytest 目标每次运行只跑一次, 同一目标的各条变异共用 (每条跑完都还原并核对); 每次跑测试（基线与变异后）硬超时 60 秒 (MUTATION_RUN_TIMEOUT_S 可改): 到点连同全部子进程强停,
# 记 SKIP 并注明超时; 测试自带的超时停不掉的空转由它兜住.
#
# stdout 每条变异一行 MUT=<N> FILE= RESULT=RED|GREEN|SKIP, 带 AT=<文件>:<行号> (实际改到的那一行), GREEN 与 SKIP 另带 LOG=<日志>;
# 末尾汇总行 MUTATIONS= RED= GREEN= SKIP= ERROR=；pytest 完整输出与开跑前备份 mut<N>-<文件名>.bak
# 落盘 /tmp/mutation-check-<wt>/。变异后失败的是 NameError / ImportError 而不是断言失败的记 SKIP。
# 清单与结果同时留痕到 <wt>/.dispatch/mutations/<YYYY-MM-DD-HHMMSS>-mutations.{spec,results}，
# 供收口时按新代码重跑同一批变异（结论绑定当时的代码状态）。
#
# 开跑前拒跑 (exit 2, 一条都不执行; --save-history 不受限):
#   <FEAT_WT> 是主仓库根: 变异只在功能工作区跑;
#   <wt>/.dispatch/ 下有 coder 或 *-reviewer 派发包的正式报告还不存在 (--self 给的那个包不算; 那一路可能还在跑, 补的测试会被还原覆盖、红绿失真):
#     等它转正 (publish-artifact.sh) 再跑; 确认那一路已中止的, 主线把它的草稿补完转正后再跑;
#   上次运行中途被强停、留下的变异态还在文件里 (/tmp/mutation-check-<wt>/inflight 记着且文件仍是变异态):
#     按报错给的 cp 命令用开跑前备份还原, 再跑。
# 变异后用例在夹具准备或清理阶段报错 (ERROR at setup/teardown) 记 SKIP: 红在夹具上不算, 换目标或改法;
# 变红但最终异常 (日志里最后一行 <文件>.py:<行>: <异常名>) 栈底在 tests/ 下且不是断言失败 (AssertionError 或 pytest 的 Failed) 的, RED 行带 NOTE、照常入库:
# 打开日志判, 坏法造成的业务后果直接导致的算红, 红在与坏法无关的取下标、按键取行或替身配错上的不算、换观察方式;
# tests/conftest.py 的 wait_signal / wait_thread 把超时转成 AssertionError, 不带 NOTE。
# --rerun-touched 每次跑完 (含一条都没有) 在 <wt>/.dispatch/mutations/ 留 <时间戳>-rerun-touched.done, safe-commit.sh 据此核本轮提交前跑过;
#   真跑了变异的, 记录在全部被变异文件还原并核完指纹之后才写, 记录时刻晚于还原后的文件修改时刻。
#   记录内容: base=、exit=、本脚本判据版本, 与合成清单时的统计行 (落在改动行上几条、本次重跑几条、从库删掉几条、DROPPED=);
#   同一时间戳的 .spec / .results 是这次重跑的清单与结果, dispatch-manager.sh --fill-facts 据此填回执。
#
# Exit codes:
#   0 = 全部变异都让测试变红
#   2 = 参数错 / 环境问题 / 清单校验不过 / 基线不绿或收集失败 / 还原失败 / 有条目记 SKIP / 开跑前拒跑
#   3 = 有变异后测试仍绿（该行为点没有判别力的测试守着）

# 启动快照: 执行 mktemp 副本, 运行中改原文件不影响本进程; 副本启动即删, 路径仍按原文件求
if [[ "${BASH_SOURCE[0]}" == "${0}" && "${DISPATCH_SNAPSHOT_FILE:-}" != "${BASH_SOURCE[0]}" ]]; then
  SNAPSHOT="$(mktemp "${TMPDIR:-/tmp}/mutation-check-snapshot.XXXXXX")" && cp "${BASH_SOURCE[0]}" "${SNAPSHOT}" \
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

SCRIPT_DIR="$(cd "$(dirname "${SELF_PATH}")" && pwd)"
FOOTER="清单写法见 agent-framework/rules/testing-standards.md 的 变异设计"

usage() {
  echo "usage: mutation-check.sh <FEAT_WT> --spec <spec 文件>" >&2
  echo "       mutation-check.sh <FEAT_WT> --one <文件> <原文> <改成> <pytest 目标> [<锚点>]" >&2
  echo "       mutation-check.sh --rerun-touched <FEAT_WT> [--base <ref>]" >&2
  echo "       mutation-check.sh --save-history <FEAT_WT>" >&2
  echo "       mutation-check.sh <FEAT_WT> --retarget <旧目标> <新目标> | --drop" >&2
  echo "       mutation-check.sh <FEAT_WT> --drop-entry <文件> <原文> <改成> <pytest 目标> [<锚点>]" >&2
  echo "       mutation-check.sh <FEAT_WT> --probe <文件> <原文> <改成> <pytest 目标、测试文件或目录> [<锚点>]" >&2
  echo "       mutation-check.sh <FEAT_WT> --self <自己的派发包目录> --probe <同上>" >&2
}

[[ $# -ge 2 ]] || { usage; exit 2; }
if [[ "$1" == "--rerun-touched" || "$1" == "--save-history" ]]; then
  MODE="$1"
  FEAT_WT="$2"
else
  FEAT_WT="$1"
  MODE="$2"
fi
shift 2
SELF_DIR=""
if [[ "${MODE}" == "--self" ]]; then
  [[ $# -ge 2 && "$2" == "--probe" && -d "$1" ]] || { echo "ERROR: --self 后面跟自己的派发包目录, 再跟 --probe" >&2; usage; exit 2; }
  SELF_DIR="$(cd "$1" && pwd -P)"
  MODE="$2"
  shift 2
fi

BASE_REF="HEAD"
PROBE=""
if [[ "${MODE}" == "--probe" ]]; then
  PROBE=1
  MODE="--one"
fi
export MUT_PROBE="${PROBE}"
case "${MODE}" in
  --spec)
    [[ $# -eq 1 ]] || { usage; exit 2; }
    ;;
  --one)
    if [[ $# -ne 4 && $# -ne 5 ]]; then
      echo "ERROR: 清单校验不通过, 一条变异都没执行:" >&2
      echo "参数: --one 收到 ${#} 个参数, 应为 4 个或带锚点 5 个; 多半是引号把参数拆开了" >&2
      echo "${FOOTER}" >&2
      exit 2
    fi
    ;;
  --save-history)
    [[ $# -eq 0 ]] || { usage; exit 2; }
    ;;
  --retarget)
    [[ $# -eq 2 ]] || { usage; exit 2; }
    ;;
  --drop-entry)
    [[ $# -eq 4 || $# -eq 5 ]] || { usage; exit 2; }
    ;;
  --rerun-touched)
    if [[ $# -eq 2 && "$1" == "--base" ]]; then
      BASE_REF="$2"
    elif [[ $# -ne 0 ]]; then
      usage
      exit 2
    fi
    ;;
  *)
    usage
    exit 2
    ;;
esac

[[ -d "$FEAT_WT" ]] || { echo "ERROR: wt not exist: $FEAT_WT" >&2; exit 2; }
FEAT_WT="$(cd "$FEAT_WT" && pwd)"

# pytest 取法同 test-runner.sh: 工作区 .venv, 缺失时用主仓库 .venv
resolve_pytest() {
  local common
  if [[ -x "${FEAT_WT}/.venv/bin/pytest" ]]; then
    echo "${FEAT_WT}/.venv/bin/pytest"
    return 0
  fi
  common=$(git -C "${FEAT_WT}" rev-parse --path-format=absolute --git-common-dir 2>/dev/null) || return 1
  [[ -x "$(dirname "${common}")/.venv/bin/pytest" ]] || return 1
  echo "$(dirname "${common}")/.venv/bin/pytest"
}
PYTEST_BIN=$(resolve_pytest) || { echo "ERROR: 找不到 pytest: ${FEAT_WT}/.venv/bin/pytest" >&2; exit 2; }
PROJECT_PY="$(dirname "${PYTEST_BIN}")/python"
[[ -x "${PROJECT_PY}" ]] || { echo "ERROR: 找不到项目解释器: ${PROJECT_PY}" >&2; exit 2; }

WT_NAME=$(basename "$FEAT_WT")
WORK_DIR="/tmp/mutation-check-${WT_NAME}"

if [[ "${MODE}" != "--save-history" ]]; then
  WT_GIT_DIR=$(git -C "${FEAT_WT}" rev-parse --path-format=absolute --git-dir 2>/dev/null || true)
  WT_COMMON_DIR=$(git -C "${FEAT_WT}" rev-parse --path-format=absolute --git-common-dir 2>/dev/null || true)
  if [[ -n "${WT_GIT_DIR}" && "${WT_GIT_DIR}" == "${WT_COMMON_DIR}" ]]; then
    echo "ERROR: ${FEAT_WT} 是主仓库根, 变异只在功能工作区跑 (传 .worktrees/<分支> 的路径)" >&2
    exit 2
  fi
  PENDING=""
  for PACKET in "${FEAT_WT}"/.dispatch/*/coder-packet.md "${FEAT_WT}"/.dispatch/*/*-reviewer-packet.md; do
    [[ -f "${PACKET}" ]] || continue
    [[ -n "${SELF_DIR}" && "$(cd "$(dirname "${PACKET}")" && pwd -P)" == "${SELF_DIR}" ]] && continue
    [[ -f "${PACKET%-packet.md}-report.md" ]] || PENDING="${PENDING}
  ${PACKET%-packet.md}-report.md"
  done
  if [[ -n "${PENDING}" ]]; then
    echo "ERROR: 这些 coder / 审查角色的报告还没转正, 那一路可能还在跑, 变异用的是开跑时复制的副本, 还在补的测试赶不上、红绿失真:${PENDING}" >&2
    echo "  等它们转正 (publish-artifact.sh) 再跑; 确认那一路已中止的, 主线把它的草稿补完转正后再跑" >&2
    exit 2
  fi
fi

# shellcheck source=verify-lock.sh
source "${SCRIPT_DIR}/verify-lock.sh"
# shellcheck source=controlled-common.sh
source "$(cd "${SCRIPT_DIR}/../../../core/scripts" && pwd)/controlled-common.sh"
verify_lock_acquire "${FEAT_WT}"
trap verify_lock_release EXIT
if [[ -f "${WORK_DIR}/inflight" ]]; then
  IFS=$'\t' read -r LEFT_TARGET LEFT_BACKUP LEFT_SHA <"${WORK_DIR}/inflight" || true
  LEFT_NOW=$("${PROJECT_PY}" -c 'import hashlib, sys; print(hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest())' "${LEFT_TARGET}" 2>/dev/null || true)
  if [[ -n "${LEFT_SHA}" && "${LEFT_NOW}" == "${LEFT_SHA}" && -f "${LEFT_BACKUP}" ]]; then
    echo "ERROR: 上次变异中途被强停, ${LEFT_TARGET} 仍是变异态; 先用开跑前备份还原再跑:" >&2
    echo "  cp '${LEFT_BACKUP}' '${LEFT_TARGET}'" >&2
    exit 2
  fi
fi
rm -rf "$WORK_DIR"
mkdir -p "$WORK_DIR"

# 留痕目录：批次目录下按时间戳命名的清单与结果，不进 git（.dispatch/ 被忽略）
MUT_DIR="$FEAT_WT/.dispatch/mutations"
mkdir -p "$MUT_DIR"
MUT_STAMP="$(TZ=Asia/Shanghai date +%Y-%m-%d-%H%M%S)"
while compgen -G "${MUT_DIR}/${MUT_STAMP}-*" >/dev/null; do
  sleep 1
  MUT_STAMP="$(TZ=Asia/Shanghai date +%Y-%m-%d-%H%M%S)"
done
MUT_KIND="mutations"
[[ -z "${PROBE}" ]] || MUT_KIND="probe"
MUT_SPEC_OUT="$MUT_DIR/${MUT_STAMP}-${MUT_KIND}.spec"
MUT_RESULT_OUT="$MUT_DIR/${MUT_STAMP}-${MUT_KIND}.results"

# validate check-spec <spec> | check-one <文件> <原文> <改成> <目标> | rerun <改动文件清单> <输出清单>
# check-*: stdout 每个不合格项一行, exit 0 全部合格 / 1 有不合格 / 3 校验自身出错
# rerun: stdout 打印剔除项与计数, 合格条目写入输出清单
validate() {
  "${PROJECT_PY}" - "${FEAT_WT}" "${PYTEST_BIN}" "$@" <<'PY'
import ast
import functools
import glob
import os
import re
import subprocess
import sys
import traceback

NL_MARK = "⏎"
NL_REASON = "字面 \\n 不会被解释成换行: 跨行处写 ⏎ (读入时还原成真换行)"
FIELD_NAMES = ("文件", "原文", "改成", "pytest 目标")


def decoded(value):
    return value.replace(NL_MARK, "\n")


def load_entries(path):
    with open(path, encoding="utf-8") as fh:
        lines = fh.read().split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return [
        (lineno, line.split("\t"))
        for lineno, line in enumerate(lines, 1)
        if line != "" and not line.startswith("#")
    ]


def first_error(output):
    lines = [ln.strip() for ln in output.splitlines() if ln.strip()]
    for ln in lines:
        if ln.startswith("ERROR") or "Error" in ln:
            return ln[:200]
    return lines[-1][:200] if lines else ""


def locate(text, needle):
    starts = []
    pos = text.find(needle)
    while pos != -1:
        starts.append(pos)
        pos = text.find(needle, pos + len(needle))
    return starts


def anchor_block_end(text, start):
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", start)
    head = text[line_start:line_end if line_end != -1 else len(text)]
    body = head.lstrip()
    if line_end == -1 or not body.startswith(("def ", "async def ", "class ")):
        return len(text)
    indent = len(head) - len(body)
    pos = line_end
    while pos != -1:
        nxt = text.find("\n", pos + 1)
        line = text[pos + 1:nxt if nxt != -1 else len(text)]
        stripped = line.lstrip()
        if stripped and not stripped.startswith(("#", ")")) and len(line) - len(stripped) <= indent:
            return pos + 1
        pos = nxt
    return len(text)


def find_after_anchor(text, needle, anchor_pos):
    pos = text.find(needle, anchor_pos)
    return pos if pos != -1 and pos + len(needle) <= anchor_block_end(text, anchor_pos) else -1


def line_of(text, pos):
    return text.count("\n", 0, pos) + 1


def check_needle(text, needle, anchor=""):
    if anchor:
        anchors = locate(text, anchor)
        if len(anchors) != 1:
            return [f"锚点在文件里出现 {len(anchors)} 次 (必须恰好 1 次)"]
        pos = find_after_anchor(text, needle, anchors[0])
        if pos == -1:
            if text.find(needle, anchors[0]) != -1:
                return ["锚点所在的函数或类里找不到原文 (锚点后的原文落在别的函数里; 函数改写过就按新位置重录)"]
            return ["锚点之后找不到原文"]
        starts = [pos]
    else:
        starts = locate(text, needle)
    if len(starts) != 1:
        where = ", ".join(str(line_of(text, s)) for s in starts)
        suffix = f", 行号: {where}" if where else ""
        reasons = [f"原文在文件里出现 {len(starts)} 次 (必须恰好 1 次){suffix}"]
        if "\\n" in needle:
            reasons.insert(0, NL_REASON)
        return reasons
    start = starts[0]
    if needle[0] not in " \t":
        return []
    head = text[text.rfind("\n", 0, start) + 1 : start]
    if not head:
        return []
    lineno = line_of(text, start)
    if head.strip() == "":
        return [f"缩进对不上, 命中的是更深缩进那一行的后缀 (第 {lineno} 行)"]
    return [f"原文以空白开头, 命中处 (第 {lineno} 行) 前面同一行还有别的字符, 原文从行首写起"]


class Checker:
    def __init__(self, wt, pytest_bin):
        self.wt = wt
        self.pytest_bin = pytest_bin
        self.collected = {}

    def collect(self, target):
        if target not in self.collected:
            env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
            cmd = [self.pytest_bin, "--collect-only", "-q", "-p", "no:randomly", "-p", "no:cacheprovider", target]
            try:
                proc = subprocess.run(cmd, cwd=self.wt, env=env, capture_output=True, text=True, timeout=300)
            except subprocess.TimeoutExpired:
                self.collected[target] = (None, [], "收集超时 300s")
            else:
                ids = [ln.strip() for ln in proc.stdout.splitlines() if "::" in ln and not ln.startswith("ERROR")]
                self.collected[target] = (proc.returncode, ids, first_error(proc.stdout + "\n" + proc.stderr))
        return self.collected[target]

    def check_target(self, target):
        reasons = []
        if "::" not in target and not PROBE:
            reasons.append("pytest 目标要写到测试函数级 (路径::函数名), 缺 ::")
        if "[" in target or "]" in target:
            reasons.append("参数化用例 id 会被通配展开, 换成普通测试函数名")
        if " " in target:
            reasons.append("一次只收一个用例 id")
        if reasons:
            return reasons
        code, ids, err = self.collect(target)
        if code == 0 and ids:
            return []
        parts = target.split("::")
        if len(parts) == 2:
            for nodeid in self.collect(parts[0])[1]:
                bare = nodeid.split("[", 1)[0]
                if bare.count("::") >= 2 and bare.endswith("::" + parts[1]):
                    return [f"目标收集不到: {parts[1]} 是类方法, 写成 路径::类名::函数名, 即 {bare}"]
        return [f"目标收集不到 (pytest --collect-only exit={code}): {err}; 类方法要写成 路径::类名::函数名"]

    def target_gone(self, target):
        """测试文件整份收集成功且其中没有这个用例返回 True; 整份收集失败判不了返回 None。"""
        test_file = target.split("::", 1)[0]
        code, ids, _ = self.collect(test_file)
        if code != 0:
            return None
        bare_ids = {nodeid.split("[", 1)[0] for nodeid in ids}
        return target not in bare_ids

    def check_fields(self, fields):
        if len(fields) not in (4, 5):
            return [f"有 {len(fields)} 列, 应为 4 列或带锚点 5 列 TAB 分隔"]
        rel, needle, repl, target = fields[:4]
        anchor = fields[4] if len(fields) == 5 else ""
        reasons = [f"{name}列为空" for name, value in zip(FIELD_NAMES + ("锚点",), fields) if value == ""]
        if repl == "":
            reasons.append("「改成」不能为空: 拿掉一行写成非空的等价改法, 如整行换成 pass、条件换成 False、返回值换成 None")
        if any("\t" in value or "\n" in value for value in fields):
            reasons.append("字段里含 TAB 或换行, 留痕清单存不下, 改成单行等价写法")
            return reasons
        text = None
        if rel:
            path = os.path.join(self.wt, rel)
            if os.path.isabs(rel):
                reasons.append("文件列要写相对工作区的路径")
            elif not os.path.isfile(path):
                reasons.append(f"文件不存在: {rel}")
            else:
                try:
                    with open(path, encoding="utf-8") as fh:
                        text = fh.read()
                except UnicodeDecodeError:
                    reasons.append(f"文件不是 UTF-8 文本: {rel}")
        if needle and needle == repl:
            reasons.append("原文与改成相同")
        if needle and text is not None:
            reasons.extend(check_needle(text, decoded(needle), anchor))
        if needle and not anchor and not PROBE and len(decoded(needle).strip()) < SHORT_NEEDLE:
            reasons.append(f"原文不足 {SHORT_NEEDLE} 字, 带第 5 列锚点 (否则入库后 --rerun-touched 判不出位置、不重跑)")
        elif "\\n" in needle:
            reasons.append(NL_REASON)
        if "\\n" in repl and repl.count("\\n") > needle.count("\\n") and NL_REASON not in reasons:
            reasons.append(NL_REASON)
        if target:
            reasons.extend(self.check_target(target))
        return reasons


HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


def changed_ranges(hunks_file):
    """git diff -U0 输出 → {相对路径: [(起行, 止行)]}, 行号是改动后的文件; 纯删除记删除处上下相邻两行 (删断言、删参数组算改了所在用例)。"""
    ranges, current = {}, None
    with open(hunks_file, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line.startswith("+++ "):
                path = line[4:].rstrip("\n")
                current = None if path == "/dev/null" else os.path.normpath(path[2:] if path.startswith("b/") else path)
                if current is not None:
                    ranges.setdefault(current, [])
                continue
            m = HUNK_RE.match(line)
            if m and current is not None:
                start, count = int(m.group(1)), int(m.group(2) or 1)
                if count:
                    ranges[current].append((start, start + count - 1))
                else:
                    ranges[current].append((max(start, 1), start + 1))
    return ranges


def _node_start(node):
    return min([node.lineno] + [d.lineno for d in getattr(node, "decorator_list", [])])


def _node_names(node):
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return {node.name}
    if isinstance(node, (ast.Assign, ast.AnnAssign)):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        return {n.id for tg in targets for n in ast.walk(tg) if isinstance(n, ast.Name)}
    return set()


def _used_names(node):
    names = set()
    for n in ast.walk(node):
        if isinstance(n, ast.Name):
            names.add(n.id)
        elif isinstance(n, ast.arg):
            names.add(n.arg)
        elif isinstance(n, ast.Attribute):
            names.add(n.attr)
    return names


def _is_test_def(node):
    return isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test")


def _test_defs(tree):
    """顶层 test 函数与 Test 类里的 test 方法: (目标里 :: 之后那段, 节点)。"""
    for node in tree.body:
        if _is_test_def(node):
            yield node.name, node
        elif isinstance(node, ast.ClassDef):
            for sub in node.body:
                if _is_test_def(sub):
                    yield f"{node.name}::{sub.name}", sub


def _spread_names(tree, names):
    """同一文件里用到改过名字的顶层非测试定义也算改过, 一直扩到不再变。"""
    helpers = [n for n in tree.body if not _is_test_def(n) and not isinstance(n, ast.ClassDef)]
    while True:
        more = {x for n in helpers if _used_names(n) & names for x in _node_names(n)} - names
        if not more:
            return names
        names |= more


def _parse(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return ast.parse(fh.read())
    except (OSError, SyntaxError, UnicodeDecodeError):
        return None


def _changed_in_test_file(rel, tree, hit):
    targets, helpers = set(), set()
    for node in tree.body:
        if not hit(node):
            continue
        if _is_test_def(node):
            targets.add(f"{rel}::{node.name}")
        elif isinstance(node, ast.ClassDef):
            tests = [s for s in node.body if _is_test_def(s)]
            whole_class = hit(node, end=_node_start(node.body[0]) - 1) or any(hit(s) for s in node.body if s not in tests)
            targets |= {f"{rel}::{node.name}::{s.name}" for s in tests if whole_class or hit(s)}
        else:
            helpers |= _node_names(node)
    if helpers:
        helpers = _spread_names(tree, helpers)
        targets |= {f"{rel}::{name}" for name, fn in _test_defs(tree) if _used_names(fn) & helpers}
    return targets


def _span_hit(rel, spans, whole):
    def hit(node, end=None):
        last = node.end_lineno if end is None else end
        return rel in whole or any(a <= last and _node_start(node) <= b for a, b in spans)
    return hit


def _conftest_targets(wt, folder, names):
    targets = set()
    for dp, _, files in os.walk(os.path.join(wt, folder)):
        for name in (f for f in files if f.startswith("test_") and f.endswith(".py")):
            tree = _parse(os.path.join(dp, name))
            if tree is not None:
                rel = os.path.relpath(os.path.join(dp, name), wt)
                targets |= {f"{rel}::{t}" for t, fn in _test_defs(tree) if _used_names(fn) & names}
    return targets


def touched_targets(wt, ranges, whole):
    """本轮改过的用例: 测试函数本身 (含装饰器) 改了, 或它用到的同文件辅助定义、同目录及以上 conftest.py 里的定义改了。
    返回 (用例目标集合 <文件>::<名>, 整份算改过的测试文件集合: 新增或解析不了的)。"""
    targets, whole_files = set(), set()
    for rel in sorted(r for r in set(ranges) | whole if r.startswith("tests" + os.sep) and r.endswith(".py")):
        base = os.path.basename(rel)
        is_test = base.startswith("test_")
        tree = None if rel in whole and is_test else _parse(os.path.join(wt, rel))
        if tree is None:
            whole_files |= {rel} if is_test else set()
            continue
        hit = _span_hit(rel, ranges.get(rel, []), whole)
        if base == "conftest.py":
            names = set().union(*(_node_names(n) for n in tree.body if hit(n)))
            targets |= _conftest_targets(wt, os.path.dirname(rel), _spread_names(tree, names)) if names else set()
        elif is_test:
            targets |= _changed_in_test_file(rel, tree, hit)
    return targets, whole_files


def _target_key(target):
    path, _, rest = target.partition("::")
    return f"{os.path.normpath(path)}::{rest}"


def on_changed_lines(wt, rel, fields, spans):
    """条目原文在当前文件里的行落在改动行段上; 原文已找不到返回 None。"""
    if len(fields) < 2 or not fields[1]:
        return True
    needle = decoded(fields[1])
    try:
        with open(os.path.join(wt, rel), encoding="utf-8") as fh:
            text = fh.read()
    except (OSError, UnicodeDecodeError):
        return True
    if len(fields) == 5 and fields[4]:
        anchors = locate(text, fields[4])
        pos = find_after_anchor(text, needle, anchors[0]) if len(anchors) == 1 else -1
        starts = [pos] if pos != -1 else []
    else:
        starts = locate(text, needle)
    if not starts:
        return None
    for pos in starts:
        first, last = line_of(text, pos), line_of(text, pos + len(needle))
        if any(first <= hi and lo <= last for lo, hi in spans):
            return True
    return False


RESULT_RE = re.compile(r"^MUT=(\d+) FILE=\S+ RESULT=(\w+)")
SHORT_NEEDLE = 20
PROBE = os.environ.get("MUT_PROBE") == "1"


def registry_file(reg_dir, target):
    """pytest 目标所在测试文件对应的那份库清单: tests/<子路径>.py -> mutations/<子路径>.tsv。"""
    test = target.split("::", 1)[0]
    rel = test[len("tests/"):] if test.startswith("tests/") else test
    return os.path.join(reg_dir, os.path.splitext(rel)[0] + ".tsv")


def read_registry(path):
    return {tuple(fields) for _, fields in load_entries(path)} if os.path.isfile(path) else set()


def write_registry(path, entries):
    if not entries:
        if os.path.isfile(path):
            os.remove(path)
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.writelines("\t".join(fields) + "\n" for fields in sorted(entries))
    os.replace(tmp, path)


def dedup_key(fields):
    """同一条变异: 文件、去首尾空白的原文与改成、目标、锚点都相同。"""
    fields = tuple(fields)
    return (fields[0], fields[1].strip(), fields[2].strip(), fields[3], fields[4] if len(fields) == 5 else "")


@functools.lru_cache(maxsize=None)
def _source(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return None


def placed_key(wt, fields):
    """同一条变异落到的位置: 文件、改到的业务行、去首尾空白的原文与改成、目标; 定位不到返回 None。"""
    text = _source(os.path.join(wt, fields[0]))
    if text is None:
        return None
    needle = decoded(fields[1])
    anchor = fields[4] if len(fields) == 5 else ""
    if check_needle(text, needle, anchor):
        return None
    pos = find_after_anchor(text, needle, locate(text, anchor)[0]) if anchor else locate(text, needle)[0]
    return (fields[0], line_of(text, pos), fields[1].strip(), fields[2].strip(), fields[3])


def merge_registry(wt, reg_dir, entries):
    """条目并进各自测试文件那份库清单, 只差首尾空白、或锚点写法不同但落在同一业务行的同一条不重复入库,
    新入库的与因锚点写法不同被拦下的逐条打印, 返回 (新增条数, 涉及份数)。"""
    by_file = {}
    for fields in entries:
        by_file.setdefault(registry_file(reg_dir, fields[3]), set()).add(tuple(fields))
    added = 0
    for path, new in by_file.items():
        old = read_registry(path)
        merged = {dedup_key(fields): fields for fields in sorted(old)}
        placed = {placed_key(wt, fields) for fields in old} - {None}
        for fields in sorted(new):
            if dedup_key(fields) in merged:
                continue
            spot = placed_key(wt, fields)
            if spot in placed:
                print(f"不入库: 锚点写法不同、落在同一业务行的同一条已在库 | {' | '.join(f.strip() for f in fields)}")
                continue
            merged[dedup_key(fields)] = fields
            if spot is not None:
                placed.add(spot)
            added += 1
            print(f"新入库: {' | '.join(f.strip() for f in fields)}")
        write_registry(path, set(merged.values()))
    return added, len(by_file)


def run_results(spec, results):
    """一次留痕的 [(条目, 红绿)]; 编号按清单里非空、非注释行的顺序。"""
    entries = [tuple(fields) for _, fields in load_entries(spec)]
    out = []
    with open(results, encoding="utf-8") as fh:
        for line in fh:
            m = RESULT_RE.match(line)
            if m and 0 < int(m.group(1)) <= len(entries):
                out.append((entries[int(m.group(1)) - 1], m.group(2)))
    return out


DROPPED_NAME = "dropped-entries.tsv"


def read_dropped(mut_dir):
    path = os.path.join(mut_dir, DROPPED_NAME)
    return {dedup_key(f) for _, f in load_entries(path)} if os.path.isfile(path) else set()


def update_dropped(mut_dir, add=(), remove=()):
    path = os.path.join(mut_dir, DROPPED_NAME)
    old = [tuple(f) for _, f in load_entries(path)] if os.path.isfile(path) else []
    gone = {dedup_key(f) for f in remove}
    kept = {dedup_key(f): f for f in old if dedup_key(f) not in gone}
    kept.update((dedup_key(f), tuple(f)) for f in add)
    if not kept and not os.path.isfile(path):
        return
    os.makedirs(mut_dir, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.writelines("\t".join(f) + "\n" for f in sorted(kept.values()))


def stale_in_registry(wt, fields):
    """库条目的代码文件或测试文件已不存在。"""
    test = fields[3].split("::", 1)[0] if len(fields) > 3 else ""
    return not os.path.isfile(os.path.join(wt, fields[0])) or not os.path.isfile(os.path.join(wt, test))


def main():
    wt, pytest_bin, cmd = sys.argv[1], sys.argv[2], sys.argv[3]
    checker = Checker(wt, pytest_bin)
    mut_dir = os.path.realpath(os.path.join(wt, ".dispatch", "mutations"))
    reg_dir = os.path.join(wt, "mutations")

    if cmd == "check-one":
        fields = sys.argv[4:9]
        if len(fields) == 5 and fields[4] == "":
            fields = fields[:4]
        reasons = checker.check_fields(fields)
        for reason in reasons:
            print(f"第 1 条: {reason}")
        return 1 if reasons else 0

    if cmd == "check-spec":
        spec = sys.argv[4]
        bad = False
        if os.path.realpath(spec).startswith(mut_dir + os.sep):
            print("清单: 清单不能放在留痕目录, 会被留痕文件覆盖, 放到工作区外")
            bad = True
        for idx, (lineno, fields) in enumerate(load_entries(spec), 1):
            for reason in checker.check_fields(fields):
                print(f"第 {idx} 条 (清单第 {lineno} 行): {reason}")
                bad = True
        return 1 if bad else 0

    if cmd == "record":
        if not os.path.isdir(reg_dir):
            print("变异清单库: 工作区没有 mutations/ 目录, 本次变红的条目不入库")
            return 0
        reds = [fields for fields, status in run_results(sys.argv[4], sys.argv[5]) if status == "RED"]
        added, files = merge_registry(wt, reg_dir, reds)
        update_dropped(mut_dir, remove=reds)
        print(f"变异清单库: 本次变红 {len(reds)} 条, 新入库 {added} 条, 涉及 {files} 份")
        return 0

    if cmd == "save-history":
        if not os.path.isdir(reg_dir):
            print(f"工作区没有 mutations/ 目录: {reg_dir}; 稀疏检出的工作区先把 mutations 加进检出范围再建这个目录")
            return 1
        specs = sorted(glob.glob(os.path.join(mut_dir, "*-mutations.spec")))
        latest = {}
        for spec in specs:
            results = spec[: -len(".spec")] + ".results"
            if os.path.isfile(results):
                for fields, status in run_results(spec, results):
                    latest.pop(fields, None)
                    latest[fields] = status
        dropped = read_dropped(mut_dir)
        reds = [fields for fields, status in latest.items() if status == "RED" and dedup_key(fields) not in dropped]
        kept = []
        for fields in reds:
            reasons = checker.check_fields(list(fields))
            if reasons:
                print(f"不入库: {fields[0]} | {fields[1][:40]} | {'; '.join(reasons)}")
            else:
                kept.append(fields)
        added, files = merge_registry(wt, reg_dir, kept)
        print(
            f"历史留痕 {len(specs)} 份, 不重复条目 {len(latest)} 条, 最近一次变红 {len(reds)} 条, "
            f"按当前代码校验不过 {len(reds) - len(kept)} 条, 新入库 {added} 条, 涉及 {files} 份"
        )
        return 0

    if cmd == "drop-entry":
        fields = tuple(sys.argv[4:9])
        path = registry_file(reg_dir, fields[3])
        entries = read_registry(path)
        hit = {f for f in entries if dedup_key(f) == dedup_key(fields)}
        if not hit:
            print(f"变异清单库里没有这一条 ({os.path.relpath(path, wt)}): 文件、原文、改成、目标、锚点逐字照库里那行写")
            return 1
        write_registry(path, entries - hit)
        update_dropped(mut_dir, add=hit)
        print(f"从库删掉 {len(hit)} 条, 记进 {os.path.join(mut_dir, DROPPED_NAME)}, 重跑与补入不再从历史留痕捞回")
        return 0

    if cmd == "retarget":
        old, new, out_spec = sys.argv[4], sys.argv[5], sys.argv[6]
        path = registry_file(reg_dir, old)
        entries = sorted(f for f in read_registry(path) if len(f) > 3 and f[3] == old)
        if not entries:
            print(f"变异清单库里没有指向 {old} 的条目 ({os.path.relpath(path, wt)})")
            return 1
        if new == "--drop":
            write_registry(path, read_registry(path) - set(entries))
            print(f"从库删掉指向 {old} 的 {len(entries)} 条")
            return 0
        moved = [f[:3] + (new,) + f[4:] for f in entries]
        bad = []
        for fields in moved:
            reasons = checker.check_fields(list(fields))
            if reasons:
                bad.append(f"{fields[0]} | {fields[1][:40]} | {'; '.join(reasons)}")
        if bad:
            print("改指后校验不过, 库没改:")
            print("\n".join(bad))
            return 1
        write_registry(path, read_registry(path) - set(entries))
        with open(out_spec, "w", encoding="utf-8") as fh:
            fh.writelines("\t".join(fields) + "\n" for fields in moved)
        print(f"指向 {old} 的 {len(entries)} 条已移出库, 改指 {new} 重跑, 变红的并回库")
        return 0

    if cmd == "rerun":
        hunks_file, untracked_file, out_spec = sys.argv[4], sys.argv[5], sys.argv[6]
        ranges = changed_ranges(hunks_file)
        with open(untracked_file, encoding="utf-8") as fh:
            whole = {os.path.normpath(ln) for ln in fh.read().split("\n") if ln}
        real_wt = os.path.realpath(wt)
        specs = sorted(glob.glob(os.path.join(mut_dir, "*-mutations.spec")))
        reg_files = sorted(glob.glob(os.path.join(reg_dir, "**", "*.tsv"), recursive=True))
        in_files, gone, picked = 0, set(), []
        reg_of, reg_drop = {}, {}
        latest = {}
        for spec in specs:
            results = spec[: -len(".spec")] + ".results"
            if os.path.isfile(results):
                for fields, status in run_results(spec, results):
                    latest.pop(fields, None)
                    latest[fields] = status
        dropped = read_dropped(mut_dir)
        history = [fields for fields, status in latest.items() if status == "RED" and dedup_key(fields) not in dropped]
        touched_tests = set(ranges) | whole
        changed_targets, whole_tests = touched_targets(wt, ranges, whole)
        by_test = 0
        target_gone, collect_failed = [], set()
        sources = [(None, fields) for fields in history]
        for src in reg_files:
            sources.extend((src, tuple(fields)) for _, fields in load_entries(src))
        for src, fields in sources:
            is_reg = src is not None
            if is_reg and stale_in_registry(wt, fields):
                reg_drop.setdefault(src, set()).add(fields)
                continue
            if is_reg and len(fields) > 3 and os.path.normpath(fields[3].split("::", 1)[0]) in touched_tests:
                gone_target = checker.target_gone(fields[3])
                if gone_target is None:
                    collect_failed.add(fields[3].split("::", 1)[0])
                elif gone_target:
                    target_gone.append((src, fields))
                    continue
            rel = fields[0]
            key = os.path.relpath(os.path.realpath(rel), real_wt) if os.path.isabs(rel) else os.path.normpath(rel)
            test_touched = len(fields) > 3 and (
                _target_key(fields[3]) in changed_targets
                or os.path.normpath(fields[3].split("::", 1)[0]) in whole_tests)
            hit = False
            if key in ranges or key in whole:
                in_files += 1
                hit = True if key in whole else on_changed_lines(wt, key, fields, ranges[key])
                if hit is None:
                    gone.add(fields)
                    if is_reg:
                        reg_drop.setdefault(src, set()).add(fields)
                    continue
            if hit or test_touched:
                by_test += 0 if hit else 1
                picked.append(fields)
                if is_reg:
                    reg_of.setdefault(fields, []).append(src)
        seen, unique = set(), []
        for fields in picked:
            if dedup_key(fields) not in seen:
                seen.add(dedup_key(fields))
                unique.append(fields)
        kept, unplaced, reanchor = [], [], []
        for fields in unique:
            if len(fields[1].strip()) < SHORT_NEEDLE and (len(fields) < 5 or not fields[4]):
                unplaced.append(fields)
                print(f"判不出位置: {fields[0]} | {fields[1]} | 原文不足 {SHORT_NEEDLE} 字且没有锚点, 可能打到别处空跑成仍绿; "
                      "不重跑, 按本轮新增清单带锚点重写")
                continue
            reasons = checker.check_fields(list(fields))
            if reasons:
                needle = fields[1] if len(fields) > 1 else ""
                print(f"剔除: {fields[0]} | {needle[:40]} | {'; '.join(reasons)}")
                if any(r.startswith("原文在文件里出现") and not r.startswith("原文在文件里出现 0 次") for r in reasons):
                    reanchor.append(fields)
                for src in reg_of.get(fields, []):
                    reg_drop.setdefault(src, set()).add(fields)
            else:
                kept.append(fields)
        with open(out_spec, "w", encoding="utf-8") as fh:
            fh.writelines("\t".join(fields) + "\n" for fields in kept)
        for src, drop in reg_drop.items():
            write_registry(src, read_registry(src) - drop)
        print(f"变异清单库 {len(reg_files)} 份, 本批留痕清单 {len(specs)} 份, 本轮改动文件 {len(set(ranges) | whole)} 个, "
              f"改动行段 {sum(len(v) for v in ranges.values())} 段")
        print(f"从变异清单库删掉 {sum(len(v) for v in reg_drop.values())} 条 "
              "(代码或测试文件已删、原文已找不到、校验不过)")
        print(
            f"历史条目落在改动文件上 {in_files} 条, 落在改动行上 {len(picked) - by_test} 条, "
            f"目标用例本轮改过 (含用到改过的辅助定义或 conftest 定义的) {by_test} 条, 去重后 {len(unique)} 条, "
            f"剔除 {len(unique) - len(kept) - len(unplaced)} 条, 判不出位置 {len(unplaced)} 条, 本次重跑 {len(kept)} 条"
        )
        for src, drop in sorted(reg_drop.items()):
            for fields in sorted(drop):
                print(f"从库删掉: {os.path.relpath(src, wt)} | {fields[0]} | {fields[1]}")
        removed = set().union(*reg_drop.values()) if reg_drop else set()
        hist_keys = {dedup_key(fields) for fields in history}
        rerecord = sorted(fields for fields in removed if dedup_key(fields) in hist_keys)
        with open(out_spec + ".rerecord", "w", encoding="utf-8") as fh:
            fh.writelines("\t".join(fields) + "\n" for fields in rerecord)
        print(f"本批录入、这次从库删掉的 {len(rerecord)} 条 (原文被本轮改写或搬走的按新原文写进本轮新增清单重录, "
              "判断已删掉的不重录; 全字段见 RERECORD_FILE)")
        for fields in rerecord:
            print(f"待判重录: {' | '.join(fields)}")
        print(f"改动文件上原文已找不到的历史条目 {len(gone)} 条 (库里 {len(gone & removed)} 条已删掉, 其余只在本批留痕里、不在库)")
        for fields in sorted(gone):
            print(f"原文已找不到: {fields[0]} | {fields[1]}")
        print(f"测试文件本轮改过、目标用例收集不到的库条目 {len(target_gone)} 条 (用例删了、改名或合并; 留在库里: 改名或合并的用 --retarget <旧目标> <新目标> 改指, 用例连同判断删了的用 --retarget <旧目标> --drop)")
        for src, fields in sorted(target_gone):
            print(f"目标已不在: {os.path.relpath(src, wt)} | {fields[3]} | {fields[1]}")
        for test_file in sorted(collect_failed):
            print(f"测试文件整份收集失败, 没判它名下库条目的目标在不在: {test_file}")
        print(f"原文变得不唯一的条目 {len(reanchor)} 条 (已从库删掉; 本批录入的见上面「待判重录」, 重录时带锚点)")
        for fields in sorted(reanchor):
            print(f"原文不唯一: {fields[0]} | {fields[1]} | 目标 {fields[3]}")
        print(f"DROPPED={len(gone) + len(target_gone) + len(reanchor) + len(unplaced)} "
              "(原文已找不到、目标已不在、原文不唯一、判不出位置四类合计, 含只在留痕里的旧原文, 脚本只删不跑; "
              "目标已不在的按上面用 --retarget 改指或删)")
        return 0

    print(f"unknown validate command: {cmd}", file=sys.stderr)
    return 3


try:
    sys.exit(main())
except Exception:
    traceback.print_exc()
    sys.exit(3)
PY
}

if [[ "${MODE}" == "--save-history" ]]; then
  validate save-history
  exit $?
fi

if [[ "${MODE}" == "--drop-entry" ]]; then
  validate drop-entry "$@"
  exit $?
fi

if [[ "${MODE}" == "--retarget" ]]; then
  RETARGET_SPEC="${WORK_DIR}/retarget.spec"
  validate retarget "$1" "$2" "${RETARGET_SPEC}" || exit 2
  [[ "$2" == "--drop" ]] && exit 0
  set -- "${RETARGET_SPEC}"
  MODE="--spec"
fi

SPEC=""
if [[ "${MODE}" == "--rerun-touched" ]]; then
  git -C "${FEAT_WT}" rev-parse --verify --quiet "${BASE_REF}^{commit}" >/dev/null || {
    echo "ERROR: --base 不是可用的提交: ${BASE_REF}" >&2
    exit 2
  }
  UNTRACKED="${WORK_DIR}/touched-untracked.txt"
  HUNKS="${WORK_DIR}/touched-hunks.diff"
  if ! git -C "${FEAT_WT}" -c core.quotePath=false diff -U0 --no-color --no-ext-diff "${BASE_REF}" -- >"${HUNKS}" \
    || ! git -C "${FEAT_WT}" -c core.quotePath=false ls-files --others --exclude-standard >"${UNTRACKED}"; then
    echo "ERROR: 取本轮改动失败" >&2
    exit 2
  fi
  SPEC="${WORK_DIR}/rerun-touched.spec"
  RERUN_OUT="$(validate rerun "${HUNKS}" "${UNTRACKED}" "${SPEC}")"
  VRC=$?
  printf '%s\n' "${RERUN_OUT}"
  [[ ${VRC} -eq 0 ]] || { echo "ERROR: 重跑清单合成出错 (exit=${VRC})" >&2; exit 2; }
  if [[ -s "${SPEC}.rerecord" ]]; then
    cp "${SPEC}.rerecord" "${MUT_DIR}/${MUT_STAMP}-rerun-rerecord.tsv"
    echo "RERECORD_FILE=${MUT_DIR}/${MUT_STAMP}-rerun-rerecord.tsv"
  fi
  RERUN_STAMP="${MUT_DIR}/${MUT_STAMP}-rerun-touched.done"
  # write_rerun_stamp <退出码>: 写 --rerun-touched 记录 (内容见脚本头)
  write_rerun_stamp() {
    {
      printf 'base=%s\nexit=%s\n' "${BASE_REF}" "$1"
      report_criteria_version "${SELF_PATH}"
      printf '%s\n' "${RERUN_OUT}" | grep -E '^(历史条目落在改动文件上|从变异清单库删掉|DROPPED=)' || true
    } >"${RERUN_STAMP}"
  }
  if [[ ! -s "${SPEC}" ]]; then
    write_rerun_stamp 0
    echo "结论: 本轮改动行上没有历史变异 (计数与剔除原因见上), 一条都没执行"
    exit 0
  fi
  MODE="--spec"
else
  if [[ "${MODE}" == "--spec" ]]; then
    SPEC="$1"
    [[ -f "${SPEC}" ]] || { echo "ERROR: spec 文件不存在: ${SPEC}" >&2; exit 2; }
    INVALID=$(validate check-spec "${SPEC}")
  else
    INVALID=$(validate check-one "$1" "$2" "$3" "$4" "${5:-}")
  fi
  VRC=$?
  if [[ ${VRC} -eq 1 ]]; then
    {
      echo "ERROR: 清单校验不通过, 一条变异都没执行:"
      printf '%s\n' "${INVALID}"
      echo "${FOOTER}"
    } >&2
    exit 2
  elif [[ ${VRC} -ne 0 ]]; then
    { echo "ERROR: 清单校验自身出错 (exit=${VRC})"; printf '%s\n' "${INVALID}"; } >&2
    exit 2
  fi
fi

# 每条变异都在工作区的临时副本里改与跑, 工作区本身的文件不改; 副本并行, 每份同一时刻只跑一条
trap verify_lock_release EXIT
RUN_TIMEOUT_S="${MUTATION_RUN_TIMEOUT_S:-60}"
RUN_TIMEOUT_EXIT=124
MAX_WORKERS=6
COPY_EXCLUDES=(--exclude=/.git --exclude=/.venv --exclude=/.dispatch --exclude=/mutations --exclude=/runtime
  --exclude=/web-preview --exclude=/data --exclude=/delivery-records --exclude=__pycache__ --exclude=.pytest_cache
  --exclude='.testmondata*' --exclude='.coverage*')
WORKER_PIDS=()

kill_tree() {
  local child
  for child in $(pgrep -P "$1" 2>/dev/null); do
    kill_tree "${child}"
  done
  kill -"${2:-TERM}" "$1" 2>/dev/null
}

# 收到 INT/TERM: 停掉全部工作进程及其子进程, 按信号退出码退出 (副本由 finish_batch 删掉)
on_interrupt() {
  local pid
  for pid in ${WORKER_PIDS[@]+"${WORKER_PIDS[@]}"}; do
    kill_tree "${pid}"
  done
  exit "$1"
}

# count_literal <文件> <原文> [<锚点>]: 无锚点打印原文出现次数; 有锚点时锚点恰好 1 次且其后找得到原文打印 1, 否则 0
count_literal() {
  "${PROJECT_PY}" - "$1" "$2" "${3:-}" <<'PY'
import pathlib
import sys

def find_after_anchor(text, needle, anchor_pos):
    line_start = text.rfind("\n", 0, anchor_pos) + 1
    line_end = text.find("\n", anchor_pos)
    head = text[line_start:line_end if line_end != -1 else len(text)]
    body = head.lstrip()
    end = len(text)
    if line_end != -1 and body.startswith(("def ", "async def ", "class ")):
        indent = len(head) - len(body)
        pos = line_end
        while pos != -1:
            nxt = text.find("\n", pos + 1)
            line = text[pos + 1:nxt if nxt != -1 else len(text)]
            stripped = line.lstrip()
            if stripped and not stripped.startswith(("#", ")")) and len(line) - len(stripped) <= indent:
                end = pos + 1
                break
            pos = nxt
    found = text.find(needle, anchor_pos)
    return found if found != -1 and found + len(needle) <= end else -1


path, needle, anchor = sys.argv[1], sys.argv[2], sys.argv[3]
needle = needle.replace("⏎", "\n")
text = pathlib.Path(path).read_text(encoding="utf-8")
if not anchor:
    print(text.count(needle))
else:
    print(1 if text.count(anchor) == 1 and find_after_anchor(text, needle, text.find(anchor)) != -1 else 0)
PY
}

apply_literal() {
  "${PROJECT_PY}" - "$1" "$2" "$3" "${4:-}" <<'PY'
import pathlib
import sys

def find_after_anchor(text, needle, anchor_pos):
    line_start = text.rfind("\n", 0, anchor_pos) + 1
    line_end = text.find("\n", anchor_pos)
    head = text[line_start:line_end if line_end != -1 else len(text)]
    body = head.lstrip()
    end = len(text)
    if line_end != -1 and body.startswith(("def ", "async def ", "class ")):
        indent = len(head) - len(body)
        pos = line_end
        while pos != -1:
            nxt = text.find("\n", pos + 1)
            line = text[pos + 1:nxt if nxt != -1 else len(text)]
            stripped = line.lstrip()
            if stripped and not stripped.startswith(("#", ")")) and len(line) - len(stripped) <= indent:
                end = pos + 1
                break
            pos = nxt
    found = text.find(needle, anchor_pos)
    return found if found != -1 and found + len(needle) <= end else -1


path, needle, repl, anchor = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
needle, repl = needle.replace("⏎", "\n"), repl.replace("⏎", "\n")
p = pathlib.Path(path)
text = p.read_text(encoding="utf-8")
if anchor:
    if text.count(anchor) != 1:
        sys.exit(9)
    pos = find_after_anchor(text, needle, text.find(anchor))
elif text.count(needle) == 1:
    pos = text.find(needle)
else:
    pos = -1
if pos == -1:
    sys.exit(9)
p.write_text(text[:pos] + repl + text[pos + len(needle):], encoding="utf-8")
PY
}

# 删掉被变异文件同目录 __pycache__ 下与它同名的 .pyc（不递归、不碰源码）, 防止同大小同秒的变异读到旧字节码
purge_pyc() {
  local abs="$1" dir base
  dir="$(dirname "$abs")"
  base="$(basename "$abs" .py)"
  rm -f "$dir/__pycache__/${base}.cpython-"*.pyc
}

# run_target <根目录> <pytest 目标> <日志>: 在根目录下跑 pytest (随机序取上次种子、单条 30 秒超时),
# 字节码与 Numba 缓存指到本次新建的临时目录; 完整输出写 <日志去掉 .log>-pytest.log, 退出码写入 RUN_EXIT, 超时强停时为 RUN_TIMEOUT_EXIT
run_target() {
  local root="$1" target="$2" log="$3" marker="${3%.log}.timeout" cache pid watchdog
  rm -f "${marker}"
  : >"${log}"
  cache="$(mktemp -d "${TMPDIR:-/tmp}/mutation-check-cache.XXXXXX")" || { RUN_EXIT=2; echo "建缓存临时目录失败" >>"${log}"; return; }
  (cd "${root}" && PYTHONDONTWRITEBYTECODE=1 PYTHONPYCACHEPREFIX="${cache}" NUMBA_CACHE_DIR="${cache}" \
    exec "${PYTEST_BIN}" "${target}" --randomly-seed=last -v --timeout=30) >"${log%.log}-pytest.log" 2>&1 &
  pid=$!
  ( sleep "${RUN_TIMEOUT_S}" && : >"${marker}" && kill_tree "${pid}" KILL ) &
  watchdog=$!
  wait "${pid}"
  RUN_EXIT=$?
  kill_tree "${watchdog}"
  wait "${watchdog}" 2>/dev/null
  if [[ -e "${marker}" ]]; then
    RUN_EXIT="${RUN_TIMEOUT_EXIT}"
    echo "单条运行超过 ${RUN_TIMEOUT_S} 秒, 连同子进程强停" >>"${log}"
  fi
  echo "pytest ${target} 在 ${root} 下 exit=${RUN_EXIT}" >>"${log}"
  rm -rf "${cache}"
}

# nonassert_failure <pytest 完整日志>: 失败原文里没有断言失败、只有名字未定义或导入失败时打印那个错误类型
nonassert_failure() {
  [[ -f "$1" ]] || return 1
  grep -qE '^E +(assert\b|AssertionError|Failed:)' "$1" && return 1
  grep -m 1 -oE '^E +(NameError|ImportError|ModuleNotFoundError)\b' "$1" | awk '{print $2}'
}

# collect_failed <pytest 完整日志>: 收集阶段就失败时返回 0
collect_failed() {
  [[ -f "$1" ]] || return 1
  grep -qE 'ERROR collecting|ImportError while loading conftest|errors? during collection' "$1"
}
COLLECT_HINT="收集阶段就失败: 改坏的是模块加载层(模块顶层、函数体里的引用、测试总入口)时, 目标换成在子进程里加载模块的启动守卫用例, 见 agent-framework/rules/testing-standards.md 的 变异设计"

base_log_of() {
  printf '%s/baseline-%s.log' "${WORK_DIR}" "$(printf '%s' "$1" | cksum | awk '{print $1 "-" $2}')"
}

# emit <编号> <RED|GREEN|SKIP|ERROR> <结果行>: 结果写进 res-<编号>, 全部跑完按编号顺序打印
emit() {
  printf '%s\t%s\n' "$2" "$3" >"${WORK_DIR}/res-$1"
}

# run_one <副本> <编号> <文件> <原文> <改成> <目标> [<锚点>]: 在副本里变异、跑目标、还原; 副本还原不成时返回 1
run_one() {
  local copy="$1" idx="$2" rel="$3" needle="$4" repl="$5" target="$6" anchor="${7:-}"
  local abs="${copy}/$3" backup hits base_exit base_log detail at mut_exit compile_log
  if [[ ! -f "$abs" ]]; then
    emit "$idx" SKIP "MUT=$idx FILE=$rel RESULT=SKIP REASON=文件不存在"
    return 0
  fi
  if [[ "$needle" == "$repl" ]]; then
    emit "$idx" SKIP "MUT=$idx FILE=$rel RESULT=SKIP REASON=原文与改成相同"
    return 0
  fi
  hits=$(count_literal "$abs" "$needle" "${anchor}")
  if [[ "$hits" != "1" ]]; then
    emit "$idx" SKIP "MUT=$idx FILE=$rel RESULT=SKIP REASON=原文出现 ${hits} 次（必须恰好 1 次; 有锚点时为锚点起定位失败）"
    return 0
  fi

  base_log="$(base_log_of "${target}")"
  base_exit="$(cat "${base_log%.log}.exit" 2>/dev/null || echo 没有结果)"
  case "${base_exit}" in
    0) ;;
    "${RUN_TIMEOUT_EXIT}")
      emit "$idx" SKIP "MUT=$idx FILE=$rel RESULT=SKIP REASON=基线单条超过 ${RUN_TIMEOUT_S} 秒被强停（目标测试本身太慢或空转, 换目标） LOG=${base_log}"
      return 0
      ;;
    4 | 5)
      detail=$(grep -m 1 -E '^ERROR' "${base_log%.log}-pytest.log" 2>/dev/null | cut -c 1-200)
      [[ -n "${detail}" ]] && detail=" DETAIL=${detail}"
      emit "$idx" ERROR "MUT=${idx} FILE=${rel} RESULT=ERROR REASON=基线收集失败: pytest exit=${base_exit} (4=用法错误或目标找不到, 5=没收集到用例), 校验时收集得到而在副本里收集不到, 查环境插件与目标写法${detail} TEST=${target} LOG=${base_log%.log}-pytest.log"
      return 0
      ;;
    *)
      emit "$idx" SKIP "MUT=$idx FILE=$rel RESULT=SKIP REASON=基线 pytest exit=${base_exit}（不是绿的，变异证明不了任何事） LOG=${base_log%.log}-pytest.log"
      return 0
      ;;
  esac

  backup="$WORK_DIR/mut${idx}-$(basename "$rel").bak"
  cp "$abs" "$backup"
  if ! apply_literal "$abs" "$needle" "$repl" "${anchor}"; then
    cp "$backup" "$abs"
    emit "$idx" SKIP "MUT=$idx FILE=$rel RESULT=SKIP REASON=替换失败"
    return 0
  fi
  at="${rel}:$(diff "${backup}" "${abs}" | head -n 1 | sed 's/[acd,].*//')"

  compile_log="${WORK_DIR}/mut${idx}-compile.log"
  mut_exit=""
  if [[ "${abs}" != *.py ]] || "${PROJECT_PY}" -c 'import sys; compile(open(sys.argv[1], encoding="utf-8").read(), sys.argv[1], "exec")' "${abs}" > "${compile_log}" 2>&1; then
    purge_pyc "$abs"
    run_target "${copy}" "${target}" "${WORK_DIR}/mut${idx}-mutated.log"
    mut_exit="${RUN_EXIT}"
  fi

  cp "$backup" "$abs"
  purge_pyc "$abs"
  if ! cmp -s "$backup" "$abs"; then
    emit "$idx" ERROR "MUT=${idx} FILE=${rel} RESULT=ERROR REASON=副本里还原失败 (${abs} 与备份 ${backup} 不一致), 这份副本上剩下的变异不再跑"
    return 1
  fi

  if [[ -z "${mut_exit}" ]]; then
    emit "$idx" SKIP "MUT=$idx FILE=$rel RESULT=SKIP REASON=变异后文件编译不过（语法错, 变红不算证据） LOG=${compile_log}"
    return 0
  fi

  local mut_log="${WORK_DIR}/mut${idx}-mutated-pytest.log" kind bottom note=""
  case "$mut_exit" in
    1)
      kind=$(nonassert_failure "${mut_log}")
      if [[ -n "${kind}" ]]; then
        emit "$idx" SKIP "MUT=$idx FILE=$rel RESULT=SKIP REASON=变异后失败的是 ${kind} 不是断言失败（名字未定义或导入失败不算测试抓到，换改法） AT=${at} LOG=${mut_log}"
      elif grep -qE '^_+ ERROR at (setup|teardown) of ' "${mut_log}" 2>/dev/null; then
        emit "$idx" SKIP "MUT=$idx FILE=$rel RESULT=SKIP REASON=变异后报错在夹具准备或清理阶段（红在夹具上不算，换目标或改法） AT=${at} LOG=${mut_log}"
      else
        bottom=$(grep -E '^[^ ]+\.py:[0-9]+: [A-Za-z_][A-Za-z0-9_]*$' "${mut_log}" 2>/dev/null | tail -n 1)
        if [[ "${bottom}" == tests/* && "${bottom}" != *": AssertionError" && "${bottom}" != *": Failed" ]]; then
          note=" NOTE=变异后失败栈底在测试代码且不是断言失败（${bottom}），打开日志判：坏法造成的业务后果直接导致的算红，红在与坏法无关的取下标、按键取行或替身配错上的不算、换观察方式 LOG=${mut_log}"
        fi
        emit "$idx" RED "MUT=$idx FILE=$rel RESULT=RED TEST=$target AT=${at}${note}"
      fi
      ;;
    0)
      emit "$idx" GREEN "MUT=$idx FILE=$rel RESULT=GREEN TEST=$target AT=${at} LOG=${mut_log}"
      ;;
    "${RUN_TIMEOUT_EXIT}")
      emit "$idx" SKIP "MUT=$idx FILE=$rel RESULT=SKIP REASON=变异后单条超过 ${RUN_TIMEOUT_S} 秒被强停（变异让代码空转, 判不了红绿, 换改法） AT=${at} LOG=${mut_log}"
      ;;
    *)
      if collect_failed "${mut_log}"; then
        emit "$idx" SKIP "MUT=$idx FILE=$rel RESULT=SKIP REASON=变异后 pytest exit=${mut_exit}, ${COLLECT_HINT} AT=${at} LOG=${mut_log}"
      else
        emit "$idx" SKIP "MUT=$idx FILE=$rel RESULT=SKIP REASON=变异后 pytest exit=${mut_exit}（不是 1，判不了红绿） AT=${at} LOG=${mut_log}"
      fi
      ;;
  esac
  return 0
}

# baseline_worker <工作进程号> <副本>: 跑分到本进程的各 pytest 目标的基线, 退出码写 baseline-<编号>.exit
baseline_worker() {
  local k="$1" copy="$2" tid target log
  while IFS=$'\t' read -r tid target; do
    (( tid % N_WORKERS == k )) || continue
    log="$(base_log_of "${target}")"
    run_target "${copy}" "${target}" "${log}"
    printf '%s\n' "${RUN_EXIT}" >"${log%.log}.exit"
  done <"${TARGETS_FILE}"
}

# mutation_worker <工作进程号> <副本>: 跑分到本进程的各条变异; 副本还原不成时停下
mutation_worker() {
  local k="$1" copy="$2" idx rel needle repl target anchor
  while IFS=$'\t' read -r idx rel needle repl target anchor; do
    (( idx % N_WORKERS == k )) || continue
    run_one "${copy}" "${idx}" "${rel}" "${needle}" "${repl}" "${target}" "${anchor:-}" || return 1
  done <"${TASKS_FILE}"
}

# run_workers <函数名>: 每份副本起一个工作进程跑该函数, 全部结束才返回
run_workers() {
  local k
  WORKER_PIDS=()
  for (( k = 0; k < N_WORKERS; k++ )); do
    "$1" "${k}" "${WORK_DIR}/copy${k}" &
    WORKER_PIDS+=($!)
  done
  for k in "${WORKER_PIDS[@]}"; do
    wait "${k}"
  done
  WORKER_PIDS=()
}

TOTAL=0
N_RED=0
N_GREEN=0
N_SKIP=0
N_ERROR=0
TASKS_FILE="${WORK_DIR}/tasks.tsv"
TARGETS_FILE="${WORK_DIR}/targets.tsv"

# 清单先落盘：--spec 原样复制，--one 重建一行 TSV
case "$MODE" in
  --spec) cp "${SPEC}" "$MUT_SPEC_OUT" ;;
  --one)
    if [[ -n "${5:-}" ]]; then
      printf '%s\t%s\t%s\t%s\t%s\n' "$1" "$2" "$3" "$4" "$5" >"$MUT_SPEC_OUT"
    else
      printf '%s\t%s\t%s\t%s\n' "$1" "$2" "$3" "$4" >"$MUT_SPEC_OUT"
    fi
    ;;
esac
echo "清单留痕: $MUT_SPEC_OUT"
echo "结果留痕: $MUT_RESULT_OUT"

# fingerprint record-spec <spec> | record <文件> | verify
# 被改文件的 sha256 记入 FP_FILE; verify 不一致时逐个写 stderr 并 exit 1, 一致时打印核对行
FP_FILE="${WORK_DIR}/fingerprints.tsv"
fingerprint() {
  "${PROJECT_PY}" - "${FEAT_WT}" "${FP_FILE}" "$@" <<'PY2'
import hashlib
import os
import sys

wt, fp_file, cmd = sys.argv[1], sys.argv[2], sys.argv[3]


def digest(rel):
    with open(os.path.join(wt, rel), "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


if cmd in ("record", "record-spec"):
    if cmd == "record":
        rels = [sys.argv[4]]
    else:
        with open(sys.argv[4], encoding="utf-8") as fh:
            rels = [ln.split("\t", 1)[0] for ln in fh.read().split("\n") if ln and not ln.startswith("#")]
    with open(fp_file, "w", encoding="utf-8") as fh:
        fh.writelines(f"{digest(rel)}\t{rel}\n" for rel in dict.fromkeys(rels))
    sys.exit(0)

total = bad = 0
with open(fp_file, encoding="utf-8") as fh:
    for line in fh.read().splitlines():
        before, rel = line.split("\t", 1)
        total += 1
        try:
            now = digest(rel)
        except OSError:
            now = "missing"
        if now != before:
            bad += 1
            print(
                f"指纹不一致: {rel} 开跑前 {before[:8]} 现在 {now[:8]}, "
                "被改文件没恢复成开跑前的样子, 或变异期间有别的进程改了它; "
                "见 agent-framework/rules/testing-standards.md 的 变异设计",
                file=sys.stderr,
            )
if bad:
    sys.exit(1)
summary = f"指纹核对: {total} 个文件与开跑前一致"
try:
    print(summary, flush=True)
except BrokenPipeError:
    os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
    print(summary, file=sys.stderr)
PY2
}

case "${MODE}" in
  --spec) fingerprint record-spec "${SPEC}" ;;
  --one) fingerprint record "$1" ;;
esac || { echo "ERROR: 开跑前记指纹失败" >&2; exit 2; }

# 整批退出时删掉副本、核工作区指纹 (变异只改副本, 工作区文件变了说明运行期间有别的进程改过它), 不一致则改为 exit 2;
# 中断时 tee 可能已退出, 忽略 SIGPIPE; 退出码另写 BATCH_EXIT_FILE, 主进程以它为准 (tee 被信号杀掉时管道退出码是 tee 的)
BATCH_EXIT_FILE="${WORK_DIR}/batch-exit"
finish_batch() {
  local rc=$?
  trap '' PIPE
  rm -rf "${WORK_DIR}"/copy*
  fingerprint verify || rc=2
  echo "${rc}" >"${BATCH_EXIT_FILE}"
  exit "${rc}"
}

{
# 本段在管道子 shell 里跑, 钩子要在这里重新挂
trap finish_batch EXIT
trap 'on_interrupt 130' INT
trap 'on_interrupt 143' TERM
echo "=== 变异清单 ==="
: >"${TASKS_FILE}"
case "$MODE" in
  --one)
    printf '1\t%s\t%s\t%s\t%s\t%s\n' "$1" "$2" "$3" "$4" "${5:-}" >"${TASKS_FILE}"
    ;;
  --spec)
    while IFS=$'\t' read -r f_rel f_needle f_repl f_target f_anchor || [[ -n "${f_rel:-}" ]]; do
      [[ -z "$f_rel" ]] && continue
      case "$f_rel" in \#*) continue ;; esac
      if [[ -z "${f_needle:-}" || -z "${f_repl:-}" || -z "${f_target:-}" ]]; then
        echo "ERROR: spec 行字段不足（需 4 个 TAB 分隔字段）: $f_rel" >&2
        exit 2
      fi
      TOTAL=$((TOTAL + 1))
      printf '%s\t%s\t%s\t%s\t%s\t%s\n' "${TOTAL}" "$f_rel" "$f_needle" "$f_repl" "$f_target" "${f_anchor:-}" >>"${TASKS_FILE}"
    done <"${SPEC}"
    ;;
esac
TOTAL=$(grep -c . "${TASKS_FILE}")
awk -F'\t' '!seen[$5]++ { print ++n "\t" $5 }' "${TASKS_FILE}" >"${TARGETS_FILE}"
N_WORKERS=$(( $(getconf _NPROCESSORS_ONLN) * 3 / 4 ))
(( N_WORKERS > MAX_WORKERS )) && N_WORKERS=${MAX_WORKERS}
(( N_WORKERS > TOTAL )) && N_WORKERS=${TOTAL}
(( N_WORKERS < 1 )) && N_WORKERS=1
for (( k = 0; k < N_WORKERS; k++ )); do
  mkdir -p "${WORK_DIR}/copy${k}"
  rsync -a "${COPY_EXCLUDES[@]}" "${FEAT_WT}/" "${WORK_DIR}/copy${k}/" || { echo "ERROR: 建副本失败: ${WORK_DIR}/copy${k}" >&2; exit 2; }
done
echo "副本 ${N_WORKERS} 份并行: 基线 $(grep -c . "${TARGETS_FILE}") 个目标, 变异 ${TOTAL} 条"
run_workers baseline_worker
run_workers mutation_worker
for (( idx = 1; idx <= TOTAL; idx++ )); do
  if [[ -f "${WORK_DIR}/res-${idx}" ]]; then
    IFS=$'\t' read -r kind line <"${WORK_DIR}/res-${idx}"
  else
    kind=ERROR
    line="MUT=${idx} RESULT=ERROR REASON=没有结果（所在副本先前还原失败停下, 或工作进程中途退出）"
  fi
  echo "${line}"
  case "${kind}" in
    RED) N_RED=$((N_RED + 1)) ;;
    GREEN) N_GREEN=$((N_GREEN + 1)) ;;
    SKIP) N_SKIP=$((N_SKIP + 1)) ;;
    *) N_ERROR=$((N_ERROR + 1)) ;;
  esac
done

echo "=== 汇总 ==="
echo "MUTATIONS=$TOTAL RED=$N_RED GREEN=$N_GREEN SKIP=$N_SKIP ERROR=${N_ERROR}"
echo "日志目录: $WORK_DIR"

if [[ "$TOTAL" -eq 0 ]]; then
  echo "结论：没有可执行的变异"
  exit 2
fi
if [[ "${N_ERROR}" -gt 0 ]]; then
  echo "结论: 有 ${N_ERROR} 条出错 (看上面 REASON: 基线收集失败、副本里还原失败或没有结果), 先修好再重跑"
  exit 2
fi
if [[ "$N_SKIP" -gt 0 ]]; then
  echo "结论：有 $N_SKIP 条判不了（看上面 REASON），先修变异本身再重跑"
  exit 2
fi
if [[ "$N_GREEN" -gt 0 ]]; then
  echo "结论：有 $N_GREEN 条变异后测试仍绿——这些行为点没有判别力的测试守着"
  exit 3
fi
echo "结论：$TOTAL 条变异全部变红"
exit 0
} | tee "$MUT_RESULT_OUT"
PIPE_RC=$?
[[ -s "${BATCH_EXIT_FILE}" ]] && PIPE_RC=$(cat "${BATCH_EXIT_FILE}")
if [[ -z "${PROBE}" && ( "${PIPE_RC}" == "0" || "${PIPE_RC}" == "3" ) ]]; then
  RECORD_OUT=$(validate record "${MUT_SPEC_OUT}" "${MUT_RESULT_OUT}" 2>&1)
  RECORD_RC=$?
  [[ ${RECORD_RC} -eq 0 ]] \
    || RECORD_OUT="${RECORD_OUT}"$'\n'"ERROR: 变红条目并进变异清单库失败 (exit=${RECORD_RC}), 上面「新入库」行不作数, 本次红绿结论不受影响; 修好后用 --save-history 补入"
  printf '%s\n' "${RECORD_OUT}" | tee -a "${MUT_RESULT_OUT}"
fi
if [[ -z "${PROBE}" && "${PIPE_RC}" == "2" ]]; then
  UNSAVED_RED=$(sed -nE 's/^MUTATIONS=[0-9]+ RED=([0-9]+) .*/\1/p' "${MUT_RESULT_OUT}" 2>/dev/null | tail -n 1)
  if [[ "${UNSAVED_RED:-0}" -gt 0 ]]; then
    echo "未入库: 本次变红 ${UNSAVED_RED} 条因整份 exit 2 没并进库 (--retarget 已移出的旧条目在内); 跳过的用 --one 定性后跑 mutation-check.sh --save-history ${FEAT_WT} 补入" \
      | tee -a "${MUT_RESULT_OUT}"
  fi
fi
[[ -n "${RERUN_STAMP:-}" ]] && write_rerun_stamp "${PIPE_RC}"
exit "${PIPE_RC}"
