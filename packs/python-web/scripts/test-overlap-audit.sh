#!/usr/bin/env bash
# test-overlap-audit.sh <工作区绝对路径> [--since <提交> [--merge-only]]
# 重复测试体检: 全量跑一次测试并按用例记录覆盖 (pytest-cov 的 --cov-context=test), 对照变异清单库, 列出
#   待合并组: 同一测试文件里覆盖的业务代码行一行不差的几个用例, 要写成一个测试 (输入不同的参数化, 输入相同的并成几条断言);
#   变异条目指向的用例已不在: 用例改名、合并或删掉后变异清单库没跟着改, 每条打印「MUT_TARGET_GONE <库文件> <目标>」;
#   重复候选: 不在待合并组里、没有任何变异条目指向、它覆盖到的业务代码行每一行都还有别的用例覆盖;
#     按覆盖行数从多到少逐条判, 判成候选的当作已删再判下一条, 候选全删掉后每行业务代码仍有用例覆盖 (待合并组按合并后的一个算);
#   各测试文件与业务模块的用例数、测试代码行数、重复候选占比.
# --since <提交>: 只判本批相关测试文件里的用例 (实现与修复阶段用, 给与 main 的分叉点): 那个提交以来改过或新建的测试文件,
#   加上那个提交以来改过的 app/ 下模块对应的测试文件 (tests/**/test_<模块名>__*.py); 每个待合并组打印一行
#   「MERGE <用例> | <用例> ...」, 每条候选打印一行「CANDIDATE <用例>」,
#   末尾打印 RELATED_FILES=<相关测试文件数>、MERGE_GROUPS=<组数> 与 BATCH_CANDIDATES=<条数>; 规范见 agent-framework/rules/testing-standards.md 的「保留哪几类、一个行为只在一层测」.
# --merge-only (只能跟在 --since <提交> 后, 出变异清单前用): 只报本批相关测试文件里的待合并组, 照上面格式打印 MERGE 行与 RELATED_FILES=、MERGE_GROUPS=;
#   不判也不打印重复候选与 MUT_TARGET_GONE (变异未入库前新用例必成候选, 不作数); 不顶替变异入库后不带它的那次体检.
# 入口测试 (test_*__entrypoints.py) 在子进程里跑业务代码, 覆盖记不到, 单列不判; 一行业务代码都没覆盖到的用例同样单列.
# 不改工作区里受版本管理的文件; 覆盖数据与报告落 <工作区>/.dispatch/test-audit/;
# 运行日志落 /tmp/test-overlap-audit-<工作区目录名>.log 并另存带时间的一份, 末行 GATE_RESULT (mode=related、merge 或 full).
#
# Exit codes:
#   0 = 报告已生成 (--since 时相关测试文件里没有待合并组也没有候选; --merge-only 时没有待合并组)
#   2 = 参数或环境错
#   3 = 测试有失败或没跑完 (报告仍生成, 失败用例的覆盖不完整)
#   4 = --since 时相关测试文件里有待合并组或重复候选, 或变异清单库里有条目指向的用例已不在: 待合并组写成一个测试,
#       候选删掉或补一条让它变红的变异条目, 指向已不在的用 mutation-check.sh --retarget 改指或删;
#       --merge-only 时只看待合并组, 末行打印并组提示

set -uo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../core/scripts" && pwd)/controlled-common.sh" && follow_worktree_framework "$@"

usage() { echo "usage: test-overlap-audit.sh <工作区绝对路径> [--since <提交> [--merge-only]]" >&2; exit 2; }
[[ $# -eq 1 || $# -eq 3 || $# -eq 4 ]] || usage
WT="$1"
NEW_SINCE=""
MERGE_ONLY=""
if [[ $# -ge 3 ]]; then
  [[ "$2" == "--since" && -n "$3" ]] || usage
  NEW_SINCE="$3"
fi
if [[ $# -eq 4 ]]; then
  [[ "$4" == "--merge-only" ]] || usage
  MERGE_ONLY=1
fi
[[ -d "${WT}" ]] || { echo "ERROR: wt not exist: ${WT}" >&2; exit 2; }
WT="$(cd "${WT}" && pwd)"
if [[ -n "${NEW_SINCE}" ]]; then
  git -C "${WT}" rev-parse --verify -q "${NEW_SINCE}^{commit}" >/dev/null || { echo "ERROR: 提交不存在: ${NEW_SINCE}" >&2; exit 2; }
fi
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$(cd "${SCRIPT_DIR}/../../../core/scripts" && pwd)/controlled-common.sh"
PY="$(project_python)" || exit 2
PYTEST_BIN="$(dirname "${PY}")/pytest"
[[ -x "${PYTEST_BIN}" ]] || { echo "ERROR: pytest not found: ${PYTEST_BIN}" >&2; exit 2; }

OUT_DIR="${WT}/.dispatch/test-audit"
mkdir -p "${OUT_DIR}" || { echo "ERROR: 建不了 ${OUT_DIR}" >&2; exit 2; }
STAMP="$(date +%Y%m%d-%H%M%S)"
COV_FILE="${OUT_DIR}/${STAMP}.coverage"
PYTEST_LOG="${OUT_DIR}/${STAMP}-pytest.log"
REPORT="${OUT_DIR}/${STAMP}-report.md"
WT_NAME="$(basename "${WT}")"
LOG="/tmp/test-overlap-audit-${WT_NAME}.log"
ARCHIVE_LOG="/tmp/test-overlap-audit-${WT_NAME}-${STAMP}.log"
MODE="full"
[[ -n "${NEW_SINCE}" ]] && MODE="related"
[[ -n "${MERGE_ONLY}" ]] && MODE="merge"
MERGE_HINT="待合并组写成一个测试（输入不同的参数化、给既有判断补触发点或样本的并进原用例参数组，输入相同的并成几条断言），并完再出变异清单"

PYCACHE_DIR="$(mktemp -d "${TMPDIR:-/tmp}/test-audit-pycache.XXXXXX")" || { echo "ERROR: 建字节码临时目录失败" >&2; exit 2; }
finish() {
  local rc=$?
  gate_result_line "${WT}" "${rc}" "${MODE}" >>"${LOG}"
  cp "${LOG}" "${ARCHIVE_LOG}" || echo "WARN: 归档日志失败: ${ARCHIVE_LOG}" >&2
  rm -rf "${PYCACHE_DIR}"
  echo "完整日志: ${LOG}"
  [[ "${MODE}" != "merge" || ${rc} -ne 4 ]] || echo "${MERGE_HINT}"
}
trap finish EXIT
export PYTHONPYCACHEPREFIX="${PYCACHE_DIR}"
export NUMBA_CACHE_DIR="${PYCACHE_DIR}"
unset PYTHONDONTWRITEBYTECODE

{
  echo "===== test-overlap-audit (wt=${WT_NAME}, mode=${MODE}${NEW_SINCE:+, since=${NEW_SINCE}}) ====="
  echo "全量跑测试并按用例记录覆盖 (pytest 输出 ${PYTEST_LOG})"
} >"${LOG}"
(cd "${WT}" && COVERAGE_FILE="${COV_FILE}" "${PYTEST_BIN}" tests --cov=./app --cov-context=test --cov-report= \
  -p no:randomly -p no:cacheprovider --timeout=30 -n auto -q) >"${PYTEST_LOG}" 2>&1
PYTEST_RC=$?
tail -n 3 "${PYTEST_LOG}" >>"${LOG}"

"${PY}" - "${WT}" "${COV_FILE}" "${REPORT}" "${PYTEST_RC}" "${NEW_SINCE}" "${MERGE_ONLY}" >>"${LOG}" 2>&1 <<'PY'
import ast
import collections
import glob
import os
import subprocess
import sys

import coverage

wt, cov_file, report, pytest_rc, new_since, merge_only = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4]), sys.argv[5], sys.argv[6]
data = coverage.CoverageData(basename=cov_file)
data.read()

test_lines = collections.defaultdict(set)
line_tests = collections.defaultdict(set)
for path in data.measured_files():
    rel = os.path.relpath(path, wt)
    if not rel.startswith("app/"):
        continue
    for lineno, contexts in (data.contexts_by_lineno(path) or {}).items():
        for ctx in contexts:
            if not ctx:
                continue
            nodeid = ctx.split("|", 1)[0]
            test_lines[nodeid].add((rel, lineno))
            line_tests[(rel, lineno)].add(nodeid)

mut_targets = set()
mut_entries = []
for lib in glob.glob(os.path.join(wt, "mutations", "**", "*.tsv"), recursive=True):
    with open(lib, encoding="utf-8") as fh:
        for line in fh:
            fields = line.rstrip("\n").split("\t")
            if len(fields) >= 4 and not line.startswith("#"):
                mut_targets.add(fields[3])
                mut_entries.append((os.path.relpath(lib, wt), fields[3]))


def test_functions(rel, source):
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return {}
    found = {}
    for node in tree.body:
        items = [(node, rel)]
        if isinstance(node, ast.ClassDef):
            items = [(sub, f"{rel}::{node.name}") for sub in node.body]
        for fn, prefix in items:
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) and fn.name.startswith("test_"):
                found[f"{prefix}::{fn.name}"] = (fn.end_lineno or fn.lineno) - fn.lineno + 1
    return found


test_size = {}
related_files = set()
if new_since:
    changed = subprocess.run(["git", "-C", wt, "diff", "--name-only", new_since], capture_output=True, text=True).stdout.split()
    changed += subprocess.run(["git", "-C", wt, "ls-files", "--others", "--exclude-standard"],
                             capture_output=True, text=True).stdout.split()
    modules = {os.path.basename(c)[:-3] for c in changed if c.startswith("app/") and c.endswith(".py")}
    for c in changed:
        if c.startswith("tests/") and os.path.basename(c).startswith("test_") and c.endswith(".py"):
            related_files.add(c)
    for module in modules:
        for path in glob.glob(os.path.join(wt, "tests", "**", f"test_{module}__*.py"), recursive=True):
            related_files.add(os.path.relpath(path, wt))
    related_files = {f for f in related_files if "__entrypoints" not in f and os.path.isfile(os.path.join(wt, f))}
for path in glob.glob(os.path.join(wt, "tests", "**", "test_*.py"), recursive=True):
    rel = os.path.relpath(path, wt)
    with open(path, encoding="utf-8") as fh:
        test_size.update(test_functions(rel, fh.read()))
all_tests = set(test_size)
dead_targets = sorted({(lib, t) for lib, t in mut_entries if t not in all_tests})


def bare(nodeid):
    return nodeid.split("[", 1)[0]


covered_bare = collections.defaultdict(set)
for nodeid, lines in test_lines.items():
    covered_bare[bare(nodeid)] |= lines

entry = sorted(t for t in all_tests if "__entrypoints" in t)
no_cov = sorted(t for t in all_tests if t not in covered_bare and "__entrypoints" not in t)
line_owners = {key: {bare(t) for t in tests} for key, tests in line_tests.items()}
same_cover = collections.defaultdict(list)
for nodeid, lines in covered_bare.items():
    if "__entrypoints" not in nodeid:
        same_cover[(nodeid.split("::", 1)[0], frozenset(lines))].append(nodeid)
merge_groups = sorted(sorted(g) for g in same_cover.values() if len(g) > 1)
in_group = {t for g in merge_groups for t in g}
entity = {t: g[0] for g in merge_groups for t in g}
left = {key: {entity.get(t, t) for t in owners} for key, owners in line_owners.items()}
candidates = []
for nodeid in sorted(covered_bare, key=lambda t: (-len(covered_bare[t]), t)):
    if nodeid in mut_targets or "__entrypoints" in nodeid or nodeid in in_group:
        continue
    lines = covered_bare[nodeid]
    if all(len(left[key]) > 1 for key in lines):
        for key in lines:
            left[key].discard(nodeid)
        candidates.append(nodeid)
candidates.sort()
candidate_set = set(candidates)

by_file = collections.defaultdict(lambda: [0, 0, 0, 0])
for nodeid in all_tests:
    rec = by_file[nodeid.split("::", 1)[0]]
    rec[0] += 1
    rec[1] += test_size.get(nodeid, 0)
    if nodeid in candidate_set:
        rec[2] += 1
        rec[3] += test_size.get(nodeid, 0)

by_module = collections.defaultdict(lambda: [set(), set()])
for (rel, lineno), tests in line_tests.items():
    by_module[rel][0].add(lineno)
    by_module[rel][1] |= line_owners[(rel, lineno)]
depth = {rel: sum(len(line_owners[(rel, ln)]) for ln in lines) / max(len(lines), 1)
         for rel, (lines, _) in by_module.items()}

new_candidates = [t for t in candidates if t.split("::", 1)[0] in related_files] if new_since else []
batch_groups = [g for g in merge_groups if g[0].split("::", 1)[0] in related_files] if new_since else []
group_lines = sum(test_size.get(t, 0) for g in merge_groups for t in g)
cand_lines = sum(test_size.get(t, 0) for t in candidates)
all_lines = sum(test_size.values())
out = [
    "# 测试重叠体检",
    "",
    f"- 测试运行退出码: {pytest_rc}" + ("" if pytest_rc == 0 else "（有失败或没跑完，覆盖不完整）"),
    f"- 测试用例（函数级，参数化算一个）: {len(all_tests)}；用例函数体合计 {all_lines} 行",
    f"- 有变异条目指向的用例: {len(mut_targets & all_tests)}",
    f"- 待合并组（同一文件里覆盖的业务代码一行不差）: {len(merge_groups)} 组，涉及 {len(in_group)} 个用例，函数体合计 {group_lines} 行",
    f"- 重复候选（不在待合并组、无变异指向、覆盖的每一行都有别的用例覆盖）: {len(candidates)}，函数体合计 {cand_lines} 行",
    f"- 入口测试（子进程跑，覆盖记不到，不判）: {len(entry)}",
    f"- 一行业务代码都没覆盖到的用例（另看）: {len(no_cov)}",
]
if new_since:
    out.append(f"- {new_since} 以来本批相关测试文件 {len(related_files)} 个，其中待合并组 {len(batch_groups)} 组、重复候选 {len(new_candidates)} 条")
    if merge_only:
        out.append("- 只报待合并组（--merge-only）：变异未入库前新用例必成候选，本次重复候选与变异指向已不在两项不作数")
    out += [""] + [f"- 本批待合并: {' | '.join(g)}" for g in batch_groups]
    out += [f"- 本批候选: {t}（{test_size.get(t, 0)} 行）" for t in new_candidates]
out += [
    "",
    "## 重复候选最多的测试文件",
    "",
    "| 测试文件 | 用例 | 函数体行 | 候选 | 候选行 |",
    "|---|---|---|---|---|",
]
for rel, (n, size, c, csize) in sorted(by_file.items(), key=lambda kv: -kv[1][3])[:40]:
    if c:
        out.append(f"| {rel} | {n} | {size} | {c} | {csize} |")
out += ["", "## 业务模块被测深度（每行业务代码平均被几个用例覆盖）", "",
        "| 业务模块 | 覆盖到的行 | 涉及用例 | 平均每行用例数 |", "|---|---|---|---|"]
for rel, d in sorted(depth.items(), key=lambda kv: -kv[1])[:40]:
    out.append(f"| {rel} | {len(by_module[rel][0])} | {len(by_module[rel][1])} | {d:.1f} |")
out += ["", "## 变异条目指向的用例已不在", ""] + [f"- {lib}: {t}" for lib, t in dead_targets]
out += ["", "## 待合并组全表", ""] + [f"- {' | '.join(g)}" for g in merge_groups]
out += ["", "## 重复候选全表", ""] + [f"- {t}（{test_size.get(t, 0)} 行）" for t in candidates]
out += ["", "## 一行业务代码都没覆盖到的用例", ""] + [f"- {t}" for t in no_cov]
with open(report, "w", encoding="utf-8") as fh:
    fh.write("\n".join(out) + "\n")
if merge_only:
    for g in batch_groups:
        print("MERGE " + " | ".join(g))
    print(f"RELATED_FILES={len(related_files)}")
    print(f"MERGE_GROUPS={len(batch_groups)}")
    print(f"REPORT={report}")
    sys.exit(4 if batch_groups else 0)
print(f"候选 {len(candidates)} / 用例 {len(all_tests)}; 候选函数体 {cand_lines} / {all_lines} 行; "
      f"待合并 {len(merge_groups)} 组 {len(in_group)} 个用例; 零覆盖用例 {len(no_cov)} 条 (不是候选)")
if not new_since:
    print("全量模式: 退出码不看候选与待合并组, 归零与否看上一行的数")
for lib, t in dead_targets:
    print(f"MUT_TARGET_GONE {lib} {t}")
print(f"MUT_TARGET_GONE={len(dead_targets)}")
for g in batch_groups:
    print("MERGE " + " | ".join(g))
for t in new_candidates:
    print(f"CANDIDATE {t}")
if new_since:
    print(f"RELATED_FILES={len(related_files)}")
    print(f"MERGE_GROUPS={len(batch_groups)}")
    print(f"BATCH_CANDIDATES={len(new_candidates)}")
print(f"REPORT={report}")
sys.exit(4 if new_candidates or batch_groups or (new_since and dead_targets) else 0)
PY
PY_RC=$?
grep -E "^(候选|全量模式|MUT_TARGET_GONE|MERGE|CANDIDATE|RELATED_FILES|BATCH_CANDIDATES|REPORT)" "${LOG}"
[[ ${PY_RC} -eq 0 || ${PY_RC} -eq 4 ]] || { echo "ERROR: 分析失败 (退出码 ${PY_RC}), 明细见 ${LOG}" >&2; exit 2; }
[[ ${PYTEST_RC} -eq 0 ]] || exit 3
exit "${PY_RC}"
