#!/usr/bin/env bash
# lint-gate.sh <FEAT_WT> [compare_branch]
# lint-gate.sh <FEAT_WT> --files <comma-separated relative paths>
# 只考核本次改动文件的 lint 门禁：碰到的文件里有问题就报，顺着一次改干净。
# 受检文件里 app/ 下的 .py 另整份跑 mypy 类型检查 (配置同目录 lint-mypy.ini: 函数参数与返回值写全类型、可能为空的值先判再用、
#   读不存在的字段; 被导入但不受检的文件照常推类型、不报它们自己的问题), 结果记成「MYPY-<错误码>」与 ruff 一并阻断。
# 改动的页面脚本 app/web/static/js/*.js (vendor/ 除外) 整份跑 eslint (规则与浏览器全局名见本脚本 ESLINT_RULES / ESLINT_GLOBALS:
#   未定义的名字、没用到的变量与 catch 参数、重复声明与重复键、走不到的代码等), 结果记成「ESLINT-<规则>」一并阻断。
# --files: 盘点入口, 不比 merge-base, 对给定文件整份考核, 全部问题全量列出, 末尾按规则码给总数。
# 完整输出落盘 /tmp/lint-gate-<wt basename>.log (最新一份, 收尾时整份换入, --files 盘点不换入; 运行中写本次那份, 并发运行互不读到对方写了一半的输出), 每次另存
# /tmp/lint-gate-<wt basename>-<YYYYMMDD-HHMMSS>-<进程号>.log; stdout 只出摘要, 末尾打印两个路径。日志末行 GATE_RESULT 记退出码、模式与代码树。
# 摘要截断, 日志归档与 --files 盘点的口径见 agent-framework/rules/ops-manual.md 的 门禁执行与诊断。
#
# 选中的规则全部阻断，含函数复杂度、函数规模与时区：拆函数的拆前拆后同一组测试全绿、
# 变异验证覆盖拆出的每一段；时区显式写出代码当前实际使用的那个时区, 不借机换时区。
#
# 比 merge-base 模式另查本批新增的免检 (阻断, 与 ruff 结果合并判定):
#   lint-mypy.ini 放宽类型检查 (关掉上面三项、ignore_errors、disable_error_code、follow_imports = skip、按模块的段): 不能登记放行;
#   .py 里新增 # noqa / # type: ignore、页面脚本里新增 eslint-disable 注释 (同一文件同一写法的条数比基线多才算新增), ruff.toml 新增 per-file-ignores 规则码:
#     要在验收清单「已知代价」某条编号判据里写「用户 YYYY-MM-DD 批准」并逐个写一行「新增免检: <文件路径或 per-file-ignores 的键>」,
#     主线先行决定的「待决策复核」不算; 先跟用户说明加在哪、压哪条、为什么必须压, 用户同意后再登记;
#   ruff.toml 全局 ignore / extend-ignore 新增规则码, 或新增的 per-file-ignores 键不是精确到单个 .py 文件: 不能登记放行,
#     改成精确到文件的 per-file-ignores。
# 开跑先打印判据版本 (lint-gate.sh、accepted_debt.py 的提交号与有无未提交改动) 与 ruff 版本; 「判据可作出口: 否」时本次结论不作出口判断。
#
# Exit codes:
#   0 = 改动文件无问题, 或剩余问题全部是验收清单已知代价登记的旧账（accepted_debt.py 逐文件逐类核对, 仅比 merge-base 模式）
#   2 = 参数错 / 环境缺 ruff 或 mypy (uv tool install mypy==2.4.0) / 受检有页面脚本而环境缺 eslint (npm install -g eslint@10.13.0)
#   3 = 改动文件存在阻断问题, 或本批新增免检没有用户批准登记

set -euo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../core/scripts" && pwd)/controlled-common.sh" && follow_worktree_framework "$@"

PREVIEW_LINES=25
DOC_POINTER="摘要截断, 日志归档与 --files 盘点的口径见 agent-framework/rules/ops-manual.md 的 门禁执行与诊断"

usage() {
  echo "usage: lint-gate.sh <FEAT_WT> [compare_branch]" >&2
  echo "       lint-gate.sh <FEAT_WT> --files <comma-separated relative paths>" >&2
  echo "口径见 agent-framework/rules/ops-manual.md 的 门禁执行与诊断" >&2
  exit 2
}

[[ $# -ge 1 ]] || usage
FEAT_WT="$1"
FILES_ARG=""
if [[ "${2:-}" == "--files" ]]; then
  [[ $# -eq 3 && -n "${3}" ]] || usage
  FILES_ARG="${3}"
fi
COMPARE_BRANCH="${2:-main}"

[[ -d "$FEAT_WT" ]] || { echo "ERROR: wt not exist: $FEAT_WT" >&2; exit 2; }
FEAT_WT="$(cd "$FEAT_WT" && pwd)"
git -C "$FEAT_WT" rev-parse --git-common-dir >/dev/null 2>&1 || {
  echo "ERROR: not a git worktree: $FEAT_WT" >&2; exit 2; }

# ruff 是 uv tool 装的全局工具，不在项目 venv 里；不写死安装路径，避免绑死单机环境
RUFF_BIN=$(command -v ruff || true)
[[ -n "$RUFF_BIN" ]] || { echo "ERROR: ruff not found in PATH（uv tool install ruff）" >&2; exit 2; }
MYPY_BIN=$(command -v mypy || true)
[[ -n "$MYPY_BIN" ]] || { echo "ERROR: mypy not found in PATH（uv tool install mypy==2.4.0）" >&2; exit 2; }

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CORE_SCRIPTS_DIR="$(cd "${SCRIPT_DIR}/../../../core/scripts" && pwd)"
PYTHON_BIN="$(project_python "${FEAT_WT}")" || exit 2
[[ -x "$PYTHON_BIN" ]] || { echo "ERROR: python not found: $PYTHON_BIN" >&2; exit 2; }
# shellcheck source=controlled-common.sh
source "${CORE_SCRIPTS_DIR}/controlled-common.sh"
CRITERIA_VERSION="$(report_criteria_version "${SCRIPT_DIR}/lint-gate.sh" "${CORE_SCRIPTS_DIR}/accepted_debt.py" "${SCRIPT_DIR}/lint-mypy.ini"; echo "ruff 版本: $("$RUFF_BIN" --version)"; echo "mypy 版本: $("$MYPY_BIN" --version)")"

WT_NAME=$(basename "$FEAT_WT")
LATEST_LOG="/tmp/lint-gate-${WT_NAME}.log"
CHANGED_LINES="/tmp/lint-gate-${WT_NAME}-$$.lines"
RUFF_OUT="/tmp/lint-gate-${WT_NAME}-$$.ruff"
MYPY_OUT="/tmp/lint-gate-${WT_NAME}-$$.mypy"
ESLINT_OUT="/tmp/lint-gate-${WT_NAME}-$$.eslint"
ESLINT_RULES='{"no-undef":"error","no-unused-vars":"error","no-redeclare":"error","no-dupe-keys":"error","no-unreachable":"error","no-dupe-args":"error","no-func-assign":"error","no-self-assign":"error","no-const-assign":"error","use-isnan":"error","valid-typeof":"error"}'
ESLINT_GLOBALS="window,document,console,Chart,getComputedStyle,requestAnimationFrame,cancelAnimationFrame,setTimeout,clearTimeout,setInterval,clearInterval,location,navigator,HTMLElement,Element,Node,Event,CustomEvent,AbortController,URL,URLSearchParams,fetch,alert,confirm,FormData,Headers,Response,Request,KeyboardEvent,MouseEvent,MutationObserver,ResizeObserver,IntersectionObserver,performance,localStorage,sessionStorage"
RUN_TS=$(date +%Y%m%d-%H%M%S)
ARCHIVE_LOG="/tmp/lint-gate-${WT_NAME}-${RUN_TS}-$$.log"
LOG="${ARCHIVE_LOG}"

archive_log() {
  local rc=$?
  gate_result_line "$FEAT_WT" "$rc" "$GATE_MODE" >>"${LOG}"
  if [[ "${GATE_MODE}" == files ]]; then
    echo "--files 盘点不换入最新一份日志 ${LATEST_LOG} (派发与交接只认 diff 模式)"
  else
    { cp "${LOG}" "${LATEST_LOG}.$$" && mv -f "${LATEST_LOG}.$$" "${LATEST_LOG}"; } \
      || echo "WARN: 更新最新一份日志失败: ${LATEST_LOG}" >&2
    echo "完整日志: ${LATEST_LOG}"
  fi
  echo "本次归档: ${ARCHIVE_LOG}"
}

# exempt_scan <BASE>: 本批新增免检核对, stdout 逐条报出, exit 0 无问题 / 3 有问题 / 2 判不了
exempt_scan() {
  "$PYTHON_BIN" - "$PWD" "$1" "$SCRIPT_DIR" <<'PY'
import configparser
import re
import subprocess
import sys
import tomllib
from collections import Counter

from pathlib import Path
wt, base, script_dir = sys.argv[1], sys.argv[2], sys.argv[3]
sys.path.insert(0, str(Path(script_dir).resolve().parents[2] / "core" / "scripts"))
sys.path.insert(0, script_dir)
from accepted_debt import APPROVED, ITEM_RE, find_acceptance, known_cost_items
from pathlib import Path

MARK = re.compile(r"#\s*(noqa\b(?::\s*[A-Z]+[0-9]+(?:\s*,\s*[A-Z]+[0-9]+)*)?|type:\s*ignore\b(?:\[[^\]]*\])?)"
                  r"|(?://|/\*)\s*(eslint-disable[\w-]*(?:\s+[\w/@-]+(?:\s*,\s*[\w/@-]+)*)?)")
REG = re.compile(r"^新增免检:\s*(\S+)")


def git(*args):
    return subprocess.run(["git", *args], cwd=wt, capture_output=True, text=True, check=True).stdout


def mark_key(m):
    return re.sub(r"\s+", "", m.group(m.lastindex))


def marks(text):
    return Counter(mark_key(m) for m in MARK.finditer(text))


need, hard = [], []
diff = git("diff", "-U0", "--no-color", "--diff-filter=d", base, "--", "*.py", "app/web/static/js/*.js")
added, cur, lineno = {}, None, 0
for line in diff.splitlines():
    if line.startswith("+++ "):
        cur = line[6:] if line.startswith("+++ b/") else None
        continue
    if line.startswith("@@"):
        lineno = int(re.match(r"@@ -\S+ \+(\d+)", line).group(1))
        continue
    if cur and line.startswith("+"):
        if MARK.search(line):
            added.setdefault(cur, []).append((lineno, line[1:].strip()))
        lineno += 1
for path in git("ls-files", "--others", "--exclude-standard", "--", "*.py", "app/web/static/js/*.js").splitlines():
    text = Path(wt, path).read_text(encoding="utf-8", errors="replace")
    hits = [(i, ln.strip()) for i, ln in enumerate(text.splitlines(), 1) if MARK.search(ln)]
    if hits:
        added[path] = hits
for path, hits in sorted(added.items()):
    try:
        old = marks(git("show", f"{base}:{path}"))
    except subprocess.CalledProcessError:
        old = Counter()
    grown = {k for k, n in marks(Path(wt, path).read_text(encoding="utf-8", errors="replace")).items() if n > old[k]}
    lines = [(i, t) for i, t in hits if any(mark_key(m) in grown for m in MARK.finditer(t))]
    if lines:
        need.append((path, [f"{path}:{i}: {t}" for i, t in lines]))


def ruff_cfg(text):
    data = tomllib.loads(text) if text else {}
    lint = data.get("lint", {})
    glob = set(data.get("ignore", [])) | set(data.get("extend-ignore", [])) | set(lint.get("ignore", [])) | set(lint.get("extend-ignore", []))
    pfi = {**data.get("per-file-ignores", {}), **lint.get("per-file-ignores", {})}
    return glob, {k: set(v) for k, v in pfi.items()}


if Path(wt, "ruff.toml").is_file():
    try:
        base_text = git("show", f"{base}:ruff.toml")
    except subprocess.CalledProcessError:
        base_text = ""
    try:
        old_g, old_p = ruff_cfg(base_text)
        new_g, new_p = ruff_cfg(Path(wt, "ruff.toml").read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as e:
        print(f"ERROR: ruff.toml 解析失败, 判不了新增免检: {e}")
        sys.exit(2)
    for code in sorted(new_g - old_g):
        hard.append(f"ruff.toml 全局 ignore 新增 {code}: 全局关规则不能登记放行, 改成精确到文件的 per-file-ignores")
    for key in sorted(new_p):
        codes = sorted(new_p[key] - old_p.get(key, set()))
        if not codes:
            continue
        if key not in old_p and (not key.endswith(".py") or any(c in key for c in "*?[")):
            hard.append(f"ruff.toml per-file-ignores 新增键 {key} 不是精确到单个 .py 文件: 改成逐个文件的键")
        else:
            need.append((key, [f"ruff.toml per-file-ignores \"{key}\" 新增 {', '.join(codes)}"]))

MYPY_STRICT = ("check_untyped_defs", "disallow_untyped_defs", "disallow_incomplete_defs")


def mypy_loose(text):
    cp = configparser.ConfigParser()
    cp.read_string(text)
    out = {f"[{sec}] 按模块的段" for sec in cp.sections() if sec != "mypy"}
    for sec in cp.sections():
        for key, val in cp[sec].items():
            val = val.strip().lower()
            if (key == "ignore_errors" and val in ("true", "1", "yes", "on")) or key == "disable_error_code" \
                    or (key == "follow_imports" and val == "skip") \
                    or (key in MYPY_STRICT and val in ("false", "0", "no", "off")):
                out.add(f"[{sec}] {key} = {val}")
    main = cp["mypy"] if cp.has_section("mypy") else {}
    out |= {f"[mypy] 去掉 {key}" for key in MYPY_STRICT if key not in main}
    return out


MYPY_CFG = "agent-framework/scripts/lint-mypy.ini"
if Path(wt, MYPY_CFG).is_file():
    try:
        base_mypy = git("show", f"{base}:{MYPY_CFG}")
    except subprocess.CalledProcessError:
        base_mypy = ""
    try:
        old_m = mypy_loose(base_mypy) if base_mypy else set()
        new_m = mypy_loose(Path(wt, MYPY_CFG).read_text(encoding="utf-8"))
    except configparser.Error as e:
        print(f"ERROR: {MYPY_CFG} 解析失败, 判不了新增免检: {e}")
        sys.exit(2)
    for item in sorted(new_m - old_m):
        hard.append(f"{MYPY_CFG} 放宽类型检查 {item}: 不能登记放行, 改回去")

approved = set()
acc = find_acceptance(Path(wt))
if acc is not None:
    for item in known_cost_items(acc.read_text(encoding="utf-8")):
        if ITEM_RE.match(item[0].strip()) and APPROVED.search("\n".join(item)):
            approved |= {m.group(1) for ln in item if (m := REG.match(ln.strip()))}

missing = [(key, lines) for key, lines in need if key not in approved]
for msg in hard:
    print(f"[免检] {msg}")
for key, lines in missing:
    for ln in lines:
        print(f"[免检] 本批新增, 验收清单已知代价没有用户批准的登记: {ln}")
    print(f"[免检]   用户同意后在验收清单「已知代价」某条写「用户 YYYY-MM-DD 批准」与一行「新增免检: {key}」")
sys.exit(3 if hard or missing else 0)
PY
}

# 本批其余项通过时, 有未登记的新增免检仍判不通过
pass_or_exempt_fail() {
  if [[ -n "${EXEMPT_OUT:-}" ]]; then
    echo "结果: 不通过 — 本批新增免检没有用户批准登记"
    printf '%s\n' "$EXEMPT_OUT"
    exit 3
  fi
  echo "$1"
  exit 0
}

cd "$FEAT_WT"

# 逐行填数组而非 mapfile：macOS 自带 bash 3.2 没有 mapfile
FILE_ARR=()
JS_ARR=()

GATE_MODE="diff"
[[ -z "${FILES_ARG}" ]] || GATE_MODE=files
if [[ -n "${FILES_ARG}" ]]; then
  echo "===== lint-gate (wt=$WT_NAME mode=files) =====" >"$LOG"
  trap archive_log EXIT
  printf '%s\n' "$CRITERIA_VERSION" | tee -a "$LOG"
  SKIPPED=()
  IFS=',' read -r -a PARTS <<<"${FILES_ARG}"
  [[ ${#PARTS[@]} -gt 0 ]] || usage
  LISTED=$(for p in "${PARTS[@]}"; do
    p=$(printf '%s' "${p}" | tr -d '[:space:]')
    if [[ -n "${p}" ]]; then printf '%s\n' "${p#./}"; fi
  done | sort -u)
  [[ -n "${LISTED}" ]] || usage
  while IFS= read -r f; do
    if [[ "${f}" == /* || "${f}" == ".." || "${f}" == ../* || "${f}" == */../* || ! -f "${f}" ]]; then
      echo "ERROR: --files 里不是工作区内已存在文件的相对路径: ${f}" >&2
      exit 2
    fi
    if [[ "${f}" == *.py ]]; then
      FILE_ARR+=("${f}")
    elif [[ "${f}" == app/web/static/js/*.js && "${f}" != */vendor/* ]]; then
      JS_ARR+=("${f}")
    else
      SKIPPED+=("${f}")
    fi
  done <<<"${LISTED}"

  echo "[lint-gate] wt=$WT_NAME mode=files"
  echo "受检: ${#FILE_ARR[@]} 个 Python 文件、${#JS_ARR[@]} 个页面脚本 (--files 盘点: 整份考核, 全量列出)"
  [[ ${#SKIPPED[@]} -gt 0 ]] && echo "跳过其余文件 ${#SKIPPED[@]} 个: ${SKIPPED[*]}"
  if [[ ${#FILE_ARR[@]} -eq 0 && ${#JS_ARR[@]} -eq 0 ]]; then
    echo "结果: 通过（清单里没有 Python 文件与页面脚本）"
    exit 0
  fi
else
  BASE=$(git merge-base "$COMPARE_BRANCH" HEAD 2>/dev/null || true)
  [[ -n "$BASE" ]] || { echo "ERROR: 找不到与 $COMPARE_BRANCH 的共同祖先" >&2; exit 2; }

  echo "===== lint-gate (wt=$WT_NAME base=$COMPARE_BRANCH@${BASE:0:8}) =====" >"$LOG"
  trap archive_log EXIT
  printf '%s\n' "$CRITERIA_VERSION" | tee -a "$LOG"

  # ── 0. 本批新增免检 ──
  set +e
  EXEMPT_OUT=$(exempt_scan "$BASE" 2>&1)
  EXEMPT_EXIT=$?
  set -e
  case "$EXEMPT_EXIT" in
    0) EXEMPT_OUT="" ;;
    3) printf '%s\n' "$EXEMPT_OUT" >>"$LOG" ;;
    *) echo "ERROR: 新增免检核对失败（exit=${EXEMPT_EXIT}），门禁无法判定" >&2; printf '%s\n' "$EXEMPT_OUT" >&2; exit 2 ;;
  esac

  # ── 1. 收集改动文件：已提交 + 未提交 + 未跟踪 ──
  # 比 merge-base 而非 HEAD，工作区未提交改动一并纳入，开发过程中随时可跑
  : >"$CHANGED_LINES"

  # --unified=0 让 hunk 头精确到改动行；--diff-filter=d 排除已删除文件（ruff 无法检查）
  DIFF_RAW=$(git diff --unified=0 --diff-filter=d "$BASE" -- '*.py' 2>&1) || {
    echo "ERROR: git diff 失败，门禁无法判定改动范围" >&2
    printf '%s\n' "$DIFF_RAW" >&2
    exit 2
  }
  printf '%s\n' "$DIFF_RAW" | awk '
    /^\+\+\+ b\// { f = substr($0, 7); next }
    /^@@/ {
      plus = $3
      sub(/^\+/, "", plus)
      split(plus, a, ",")
      start = a[1] + 0
      cnt = (a[2] == "" ? 1 : a[2] + 0)
      for (i = 0; i < cnt; i++) print f ":" (start + i)
    }
  ' >>"$CHANGED_LINES"

  # 未跟踪的新文件整份纳入：新写的代码没有历史遗留可言
  UNTRACKED=$(git ls-files --others --exclude-standard -- '*.py') || {
    echo "ERROR: 枚举未跟踪文件失败，门禁无法判定改动范围" >&2
    exit 2
  }
  if [[ -n "$UNTRACKED" ]]; then
    while IFS= read -r uf; do
      [[ -f "$uf" ]] || continue
      total=$(awk 'END{print NR}' "$uf")
      for ((i = 1; i <= total; i++)); do echo "$uf:$i"; done
    done <<<"$UNTRACKED" >>"$CHANGED_LINES"
  fi

  N_LINES=$(wc -l <"$CHANGED_LINES" | tr -d ' ')
  CHANGED_FILES=$(cut -d: -f1 <"$CHANGED_LINES" | sort -u || true)
  N_FILES=$(printf '%s' "$CHANGED_FILES" | grep -c . || true)

  while IFS= read -r _f; do
    [[ -n "$_f" && -f "$_f" && "$_f" != */vendor/* ]] && JS_ARR+=("$_f")
  done < <({ git diff --name-only --diff-filter=d "$BASE" -- 'app/web/static/js/*.js'; git ls-files --others --exclude-standard -- 'app/web/static/js/*.js'; } | sort -u)

  echo "[lint-gate] wt=$WT_NAME base=$COMPARE_BRANCH"
  echo "改动: ${N_FILES:-0} 个 Python 文件 / ${N_LINES:-0} 行, ${#JS_ARR[@]} 个页面脚本"

  if [[ "${N_LINES:-0}" -eq 0 && ${#JS_ARR[@]} -eq 0 ]]; then
    pass_or_exempt_fail "结果: 通过（本次未改动 Python 文件与页面脚本）"
  fi

  while IFS= read -r _f; do [[ -n "$_f" ]] && FILE_ARR+=("$_f"); done <<<"$CHANGED_FILES"
  # 空数组会让 ruff 退化成扫描整个当前目录，把 1429 条历史遗留全报成本次问题
  [[ "${N_LINES:-0}" -eq 0 || ${#FILE_ARR[@]} -gt 0 ]] || {
    echo "ERROR: 改动行非空但文件列表为空，门禁无法判定" >&2
    exit 2
  }
fi

# ── 2. 只对受检文件跑检查 ──
: >"$RUFF_OUT"
RUFF_EXIT=0
if [[ ${#FILE_ARR[@]} -gt 0 ]]; then
  set +e
  "$RUFF_BIN" check --output-format=concise --no-fix "${FILE_ARR[@]}" >>"$RUFF_OUT" 2>&1
  RUFF_EXIT=$?
  set -e
fi
# ruff 约定：0=干净 1=有问题 >1=工具自身失败（配置语法错、文件读不了）。
# 后者若当成"0 问题"，门禁会在自己坏掉时报通过——正是它该拦的那类静默失败。
if [[ "$RUFF_EXIT" -gt 1 ]]; then
  echo "ERROR: ruff 执行失败（exit=${RUFF_EXIT}），门禁无法判定" >&2
  tail -n 20 "$RUFF_OUT" >&2
  exit 2
fi

MYPY_FILES=()
for f in "${FILE_ARR[@]+"${FILE_ARR[@]}"}"; do
  if [[ "${f}" == app/*.py ]]; then MYPY_FILES+=("${f}"); fi
done
if [[ ${#MYPY_FILES[@]} -gt 0 ]]; then
  set +e
  "$MYPY_BIN" --config-file "${SCRIPT_DIR}/lint-mypy.ini" --python-executable "$PYTHON_BIN" --cache-dir "/tmp/lint-gate-mypy-${WT_NAME}" \
    --show-column-numbers --no-error-summary --no-pretty "${MYPY_FILES[@]}" >"$MYPY_OUT" 2>&1
  MYPY_EXIT=$?
  set -e
  # mypy 约定: 0=干净 1=有问题 >1=工具自身失败
  if [[ "$MYPY_EXIT" -gt 1 ]]; then
    echo "ERROR: mypy 执行失败（exit=${MYPY_EXIT}），门禁无法判定" >&2
    tail -n 20 "$MYPY_OUT" >&2
    exit 2
  fi
  { echo "===== mypy (${#MYPY_FILES[@]} 个 app/ 文件) ====="; cat "$MYPY_OUT"; } >>"$LOG"
  sed -nE 's/^([^:]+\.py:[0-9]+:[0-9]+): error: (.*)  \[([a-z-]+)\]$/\1: MYPY-\3 \2/p' "$MYPY_OUT" >>"$RUFF_OUT"
  rm -f "$MYPY_OUT"
fi
if [[ ${#JS_ARR[@]} -gt 0 ]]; then
  ESLINT_BIN=$(command -v eslint || true)
  [[ -n "$ESLINT_BIN" ]] || { echo "ERROR: eslint not found in PATH（npm install -g eslint@10.13.0）" >&2; exit 2; }
  echo "eslint 版本: $("$ESLINT_BIN" --version)" | tee -a "$LOG"
  set +e
  "$ESLINT_BIN" --no-config-lookup --global "$ESLINT_GLOBALS" --rule "$ESLINT_RULES" --parser-options sourceType:script \
    -f json "${JS_ARR[@]}" >"$ESLINT_OUT" 2>>"$LOG"
  ESLINT_EXIT=$?
  set -e
  # eslint 约定: 0=干净 1=有问题 >1=工具自身失败
  if [[ "$ESLINT_EXIT" -gt 1 ]]; then
    echo "ERROR: eslint 执行失败（exit=${ESLINT_EXIT}），门禁无法判定" >&2
    tail -n 20 "$LOG" >&2
    exit 2
  fi
  "$PYTHON_BIN" "$SCRIPT_DIR/eslint_lines.py" "$ESLINT_OUT" "$PWD" >>"$RUFF_OUT"
  rm -f "$ESLINT_OUT"
fi
cat "$RUFF_OUT" >>"$LOG"

# ── 3. 收下受检文件的全部问题 ──
# ruff 只对受检文件跑过（第 2 步已按文件名限定），输出即结果，不再按行取交集
set +e
HITS=$(grep -E '^[^:]+\.(py|js):[0-9]+:[0-9]+: ' "$RUFF_OUT")
GREP_EXIT=$?
set -e
# grep 无匹配返回 1 是正常的（0 问题）；>1 是它自己失败，吞掉会让门禁在坏掉时报通过
if [[ "$GREP_EXIT" -gt 1 ]]; then
  echo "ERROR: 读取检查结果失败（grep exit=${GREP_EXIT}），门禁无法判定" >&2
  exit 2
fi

{
  echo
  echo "===== 改动文件的问题 ====="
  printf '%s\n' "$HITS"
} >>"$LOG"

if [[ -z "$HITS" ]]; then
  if [[ -n "${FILES_ARG}" ]]; then
    echo "结果: 通过（受检文件 0 问题）"
  else
    pass_or_exempt_fail "结果: 通过（改动文件 0 问题）"
  fi
  exit 0
fi

# ── 4. 全部阻断, 已知代价登记的旧账逐文件逐类对上才放行 ──
BLOCKING="$HITS"
N_BLOCKING=$(printf '%s' "$BLOCKING" | grep -c . || true)

if [[ -z "${FILES_ARG}" ]]; then
  set +e
  DEBT_OUT=$("$PYTHON_BIN" "$CORE_SCRIPTS_DIR/accepted_debt.py" "$PWD" lint "$LOG" 2>&1)
  DEBT_EXIT=$?
  set -e
  printf '%s\n' "$DEBT_OUT" | tee -a "$LOG"
  case "$DEBT_EXIT" in
    0) pass_or_exempt_fail "结果: 通过（改动文件剩余 ${N_BLOCKING} 条全部是验收清单已知代价登记的旧账）" ;;
    3) ;;
    *) echo "ERROR: 已知代价登记核对失败（exit=${DEBT_EXIT}），门禁无法判定" >&2; exit 2 ;;
  esac
fi

if [[ -n "${FILES_ARG}" ]]; then
  echo "结果: 不通过 — 受检文件有 ${N_BLOCKING} 条阻断问题"
  printf '%s\n' "$BLOCKING"
  echo
  echo "按规则码总数:"
  printf '%s\n' "$BLOCKING" | awk '{c = $2; sub(/:$/, "", c); n[c]++} END {for (c in n) print n[c], c}' \
    | sort -k1,1nr -k2,2 | awk '{print "  " $2 ": " $1}'
  echo "${DOC_POINTER}"
else
  echo "结果: 不通过 — 改动文件有 ${N_BLOCKING} 条阻断问题"
  if [[ "${N_BLOCKING}" -gt "${PREVIEW_LINES}" ]]; then
    echo "共 ${N_BLOCKING} 条, 以下只列前 ${PREVIEW_LINES} 条, 全量见日志 (${DOC_POINTER})"
  fi
  printf '%s\n' "$BLOCKING" | sed -n "1,${PREVIEW_LINES}p"
  [[ -z "${EXEMPT_OUT:-}" ]] || printf '%s\n' "$EXEMPT_OUT"
fi
echo
echo "本门禁只报告，不改代码。加免检标记前必须先跟用户说明位置与理由并获批准。"
exit 3
