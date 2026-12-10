#!/usr/bin/env bash
# review-packet.sh <FEAT_WT> [--base <branch>] [--since <提交号>]
#
# 生成审查材料包：把本批改动整理成一份材料交给审查角色，省掉四类审查各自
# 定位、各自跑 diff 的重复开销。范围是本批：与 base 分支的 merge-base 到
# 当前工作区，含未提交改动与未跟踪文件。--since 给了时范围改为 <提交号> 到当前工作区
# (batch-dispatch.sh 在第 3 轮起且上一轮没有 critical 时传上一轮出包时的 HEAD, 只审上一轮之后的改动), 未跟踪文件照样整份纳入。
#
# 产出三件，落 <wt>/.dispatch/review/：
#   diff.patch    完整 diff；未跟踪文件按新增文件形式追加，二进制只留文件名
#   diffstat.txt  git diff --stat
#   packet.md     材料文件：路径、改动清单、扩围许可
#
# 只生成客观定位，不写对改动的解释；"相关文件与行范围"由主线写在各角色的任务文件里。
# 材料落 <wt>/.dispatch/review/，被白名单 .gitignore 覆盖，不进 git status。
#
# 生成前先跑 lint-gate.sh 与 standards-gate.sh（按主仓库当前判据），任一非 0 不生成：审查对象是门禁清零后的代码。
#
# Exit codes:
#   0 = 生成成功
#   2 = 参数错 / 不是 git 工作区 / 找不到 merge-base
#   4 = 门禁未清零（lint 或写法检查非 0）

set -uo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/controlled-common.sh" && follow_worktree_framework "$@"

usage() {
  echo "usage: review-packet.sh <FEAT_WT> [--base <branch>] [--since <提交号>]" >&2
}

[[ $# -ge 1 ]] || { usage; exit 2; }
FEAT_WT="$1"
shift
BASE_BRANCH="main"
SINCE=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --base)
      [[ $# -ge 2 ]] || { usage; exit 2; }
      BASE_BRANCH="$2"; shift 2 ;;
    --since)
      [[ $# -ge 2 ]] || { usage; exit 2; }
      SINCE="$2"; shift 2 ;;
    *)
      echo "ERROR: 未知参数: $1" >&2; usage; exit 2 ;;
  esac
done

FEAT_WT="$(cd "$FEAT_WT" 2>/dev/null && pwd)" || { echo "ERROR: wt not exist" >&2; exit 2; }
git -C "$FEAT_WT" rev-parse --git-common-dir >/dev/null 2>&1 || {
  echo "ERROR: not a git worktree: $FEAT_WT" >&2; exit 2; }

BASE="$(git -C "$FEAT_WT" merge-base "$BASE_BRANCH" HEAD 2>/dev/null || true)"
[[ -n "$BASE" ]] || { echo "ERROR: 找不到与 $BASE_BRANCH 的共同祖先" >&2; exit 2; }
BASE_DESC="${BASE_BRANCH}@${BASE:0:8}（merge-base 到当前工作区，含未提交改动）"
if [[ -n "$SINCE" ]]; then
  BASE="$(git -C "$FEAT_WT" rev-parse --verify --quiet "${SINCE}^{commit}")" \
    || { echo "ERROR: --since 给的提交号不存在: $SINCE" >&2; exit 2; }
  BASE_DESC="${BASE:0:8} 到当前工作区，含未提交改动（只审上一轮之后的改动，既存问题与本轮之前的改动不报）"
fi

GATES_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
for gate in lint-gate.sh standards-gate.sh; do
  if ! bash "${GATES_DIR}/${gate}" "$FEAT_WT" "$BASE_BRANCH" >/dev/null 2>&1; then
    echo "ERROR: ${gate} 未通过, 门禁清零后再派审查; 日志见 /tmp/${gate%.sh}-$(basename "$FEAT_WT").log" >&2
    exit 4
  fi
done

WT_NAME="$(basename "$FEAT_WT")"
OUT_DIR="$FEAT_WT/.dispatch/review"
mkdir -p "$OUT_DIR" || { echo "ERROR: 材料目录建不出来: $OUT_DIR" >&2; exit 2; }

DIFF="$OUT_DIR/diff.patch"
STAT="$OUT_DIR/diffstat.txt"
PACKET="$OUT_DIR/packet.md"

# 排除 .dispatch/：材料包与派发包自身落在那里，不是本批改动。
# 工作区缺白名单 .gitignore 时它们会被当成未跟踪文件，而材料包正在往那里写——
# 不排除会把刚写出的 diff.patch 再读回来，无限自我追加。
untracked_list() {
  git -C "$FEAT_WT" ls-files --others --exclude-standard | grep -v '^\.dispatch/' || true
}

{
  git -C "$FEAT_WT" diff "$BASE"
  untracked_list | while IFS= read -r f; do
    [[ -n "$f" && -f "$FEAT_WT/$f" ]] || continue
    case "$f" in
      *.png|*.jpg|*.jpeg|*.gif|*.pdf|*.xlsx|*.xls|*.zip|*.gz|*.sqlite|*.db|*.bin|*.zstd)
        printf 'diff --git a/%s b/%s\nnew file mode 100644\n(binary or large file omitted)\n' "$f" "$f"
        continue ;;
    esac
    printf 'diff --git a/%s b/%s\nnew file mode 100644\n--- /dev/null\n+++ b/%s\n' "$f" "$f" "$f"
    sed 's/^/+/' "$FEAT_WT/$f"
  done
} >"$DIFF"

git -C "$FEAT_WT" diff --stat "$BASE" >"$STAT"

WT_KEY="${WT_NAME#feat-}"
WT_KEY="${WT_KEY#fix-}"
WT_KEY="${WT_KEY#chore-}"
ACCEPT="$(ls -t "$FEAT_WT"/delivery-records/specs/*"$WT_KEY"*acceptance*.md 2>/dev/null | head -n 1 || true)"
[[ -n "$ACCEPT" ]] || ACCEPT="$(ls -t "$FEAT_WT"/delivery-records/specs/*acceptance*.md 2>/dev/null | head -n 1 || true)"
DECISIONS="$(ls -t "$FEAT_WT"/delivery-records/decisions/*"$WT_KEY"*decisions*.md 2>/dev/null | head -n 1 || true)"
[[ -n "$DECISIONS" ]] || DECISIONS="$(ls -t "$FEAT_WT"/delivery-records/decisions/*decisions*.md 2>/dev/null | head -n 1 || true)"
MOCKUP="$(ls -t "$FEAT_WT"/delivery-records/specs/*"$WT_KEY"*mockup*.html 2>/dev/null | head -n 1 || true)"
[[ -n "$MOCKUP" ]] || MOCKUP="$(ls -t "$FEAT_WT"/delivery-records/specs/*mockup*.html 2>/dev/null | head -n 1 || true)"

{
  echo "# 审查材料包"
  echo
  echo "- 工作区：$FEAT_WT"
  echo "- 比对基准：${BASE_DESC}"
  echo "- 完整 diff：$DIFF"
  echo "- 改动清单：$STAT"
  echo "- 验收清单：${ACCEPT:-（主线补路径）}"
  echo "- 决策记录：${DECISIONS:-（主线补路径）}"
  echo "- 设计效果页：${MOCKUP:-（本批没有页面改动）}"
  echo "- 设计记录：（主线补路径）"
  echo
  echo "## 改动文件"
  echo
  echo '```'
  git -C "$FEAT_WT" diff --name-status "$BASE"
  untracked_list | sed 's/^/?\t/'
  echo '```'
  echo
  echo "## 扩围许可"
  echo
  echo "材料包只标出定位。需要看的材料不在包内时自行扩大范围，并在 finding 里注明扩了哪些。"
} >"$PACKET"

for _f in "$DIFF" "$STAT" "$PACKET"; do
  [[ -f "$_f" ]] || { echo "ERROR: 材料包产物没写出来: $_f" >&2; exit 2; }
done

N_FILES="$( { git -C "$FEAT_WT" diff --name-only "$BASE"; untracked_list; } | grep -c . || true)"
echo "[review-packet] wt=$WT_NAME base=${BASE_BRANCH}@${BASE:0:8}"
echo "[review-packet] 材料目录: $OUT_DIR"
echo "[review-packet] 改动文件: $N_FILES 个; diff 行数: $(wc -l <"$DIFF" | tr -d ' ')"
echo "[review-packet] 相关文件与行范围写在各角色的任务文件里；整批派发用 batch-dispatch.sh"
