#!/usr/bin/env bash
# safe-commit.sh <repo|wt> --files <逗号分隔的相对路径> -F <提交信息文件> [--dry-run] [--framework]
#
# 只 add 声明的文件、commit 后回显实际内容并与声明比对。
# 防的是 git add -A 把工作区里别人的改动一起装进本次提交——提交那一刻没有任何征兆。
#
# 提交前另核四项 (--dry-run 同样核), 不满足就不提交、逐条报出, exit 4:
#   框架规则 (agent-framework/ .claude/ .agents/ .dsh/) 的改动要加 --framework: 只由主线在本批工作区里、或框架管理员在
#     chore 工作区里提交; 两位经理与子代理不加, 遇到框架问题交主线 (agent-framework/skills/zda/SKILL.md 的 框架维护);
#     在 feat- / fix- 工作区里提交框架规则时, 提交信息要有「用户 YYYY-MM-DD 确认」(改前用户确认过);
#   二进制文件 (sqlite/db/parquet/npz/npy/pkl/图片/模型权重/压缩包/表格/pdf 等扩展名) 不进版本库: 在 .gitignore 加 <目录>/*.<扩展名> 排除;
#   在主仓库根且当前分支是 main 时只提交 delivery-records/ (设计文档)、backlog.md、lessons/ (教训队列)、requirements.txt
#     与 tests/test_db_init__integration.py (上线建库、重拉镜像后撤待上线登记);
#     其余开工作区: 框架维护与提炼教训 wt-prepare.sh chore <日期-短名>, 开发按 /zda 建 feat / fix;
#   backlog.md 有新增或改写的表格行时, 提交信息要有「用户 YYYY-MM-DD」与用户原话「」 (需求池条目要用户同意; 只删行不查);
#   在 chore-* 分支上只提交框架维护与文档路径 (agent-framework/ lessons/ backlog.md business-knowledge/ delivery-records/
#     mutations/ .claude/ .agents/ .dsh/ .gitattributes .gitignore 与各处 AGENTS.md、CLAUDE.md); 改代码、页面、工具与配置
#     按 /zda 建 feat / fix 工作区 (agent-framework/skills/zda/SKILL.md 的 两套开发模式);
#   在功能工作区且有 mutations/ 目录、change_tier.py 批次级判完整 (或判不出) 时, 声明里有 app/ 下的 .py 就要有晚于这些文件最后修改时间的 mutation-check.sh --rerun-touched
#     记录 (<wt>/.dispatch/mutations/*-rerun-touched.done): 先跑 mutation-check.sh --rerun-touched <wt> (前几轮一起算加 --base <上一轮提交号>)。
#
# Exit codes:
#   0 = 提交完成且与声明一致
#   2 = 参数错 / 不是 git 工作区 / 声明文件没有改动 / 暂存区里已有声明之外的改动（不提交）
#   3 = 实际提交内容与声明不一致
#   4 = 提交前核对不通过（二进制文件 / main 上提交了允许范围外的文件 / chore 分支提交了框架维护与文档以外的文件 / 本轮没跑 --rerun-touched）, 未提交
# -F 的相对路径按调用处的当前目录解析; 放在 /tmp 下、30 分钟前写的提交信息文件拒收 (exit 2): 多半是别的会话留下的同名旧文件, 用带本批短名与时刻的新路径重写。提交后打印工作区剩余未提交路径: 声明一致不代表声明齐全。
set -uo pipefail

usage() {
  echo "usage: safe-commit.sh <repo|wt> --files <a,b> -F <msg file> [--dry-run] [--framework]" >&2
}

[[ $# -ge 1 ]] || { usage; exit 2; }
REPO="$1"; shift
FILES_RAW=""; MSG_FILE=""; DRY=0; FRAMEWORK=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --files) [[ $# -ge 2 ]] || { usage; exit 2; }; FILES_RAW="$2"; shift 2 ;;
    -F) [[ $# -ge 2 ]] || { usage; exit 2; }; MSG_FILE="$2"; shift 2 ;;
    --dry-run) DRY=1; shift ;;
    --framework) FRAMEWORK=1; shift ;;
    *) echo "ERROR: 未知参数: $1" >&2; usage; exit 2 ;;
  esac
done

[[ -n "$FILES_RAW" && -n "$MSG_FILE" ]] || { usage; exit 2; }
git -C "$REPO" rev-parse --git-common-dir >/dev/null 2>&1 || { echo "ERROR: not a git worktree: $REPO" >&2; exit 2; }
[[ -f "$MSG_FILE" ]] || { echo "ERROR: 提交信息文件不存在: $MSG_FILE" >&2; exit 2; }
[[ "$MSG_FILE" == /* ]] || MSG_FILE="$(pwd)/$MSG_FILE"
case "$MSG_FILE" in
  /tmp/* | /private/tmp/*)
    if [[ -n "$(find "$MSG_FILE" -mmin +30 2>/dev/null)" ]]; then
      echo "ERROR: 提交信息文件是 30 分钟前写的, 多半是别的会话留下的同名旧文件: $MSG_FILE" >&2
      echo "  用带本批短名与时刻的新路径重写 (mktemp 或 /tmp/__<短名>_msg_<时分>.txt), 写成功后再提交" >&2
      exit 2
    fi ;;
esac

TMP=$(mktemp); UNTRACKED=$(mktemp)
trap 'rm -f "$TMP" "$UNTRACKED"' EXIT
printf '%s' "$FILES_RAW" | tr ',' '\n' | sed -e 's#^\./##' -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//' | grep -v '^$' | LC_ALL=C sort -u >"$TMP"
git -C "$REPO" ls-files --others --exclude-standard >"$UNTRACKED"

echo "[safe-commit] 声明提交 $(grep -c . "$TMP") 个文件"

MISSING=""
while IFS= read -r f; do
  [[ -z "$f" ]] && continue
  if ! git -C "$REPO" diff --name-only HEAD -- "$f" | grep -q . && ! grep -qxF "$f" "$UNTRACKED"; then
    MISSING="$MISSING $f"
  fi
done <"$TMP"
if [[ -n "$MISSING" ]]; then
  echo "ERROR: 声明的文件没有改动:$MISSING" >&2
  exit 2
fi

STAGED_EXTRA=$(git -C "$REPO" diff --cached --name-only --no-renames | LC_ALL=C sort -u | LC_ALL=C comm -23 - "$TMP")
if [[ -n "$STAGED_EXTRA" ]]; then
  echo "ERROR: 暂存区里已有声明之外的改动, 提交会把它们一起带上, 未提交:" >&2
  printf '  %s\n' $STAGED_EXTRA >&2
  echo "  这些是别人暂存的就先照原样单独提交一笔 (不管谁改的都可以提交, 说明写明代提交), 再提交本次; 确属本次提交就列进 --files" >&2
  exit 2
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
POLICY_FAIL=()
while IFS= read -r f; do
  [[ -n "$f" && -e "$REPO/$f" ]] || continue
  if [[ "$(printf '%s' "$f" | tr '[:upper:]' '[:lower:]')" =~ \.(sqlite|sqlite3|db|parquet|feather|npz|npy|pkl|pickle|h5|pt|pth|onnx|ckpt|png|jpe?g|gif|bmp|ico|webp|zip|gz|tgz|tar|7z|xlsx?|pdf)$ ]]; then
    POLICY_FAIL+=("$f: 二进制文件不进版本库, 在 .gitignore 加 $(dirname "$f")/*.${f##*.} 排除")
  fi
done <"$TMP"

if [[ ${FRAMEWORK} -eq 0 ]]; then
  while IFS= read -r f; do
    case "$f" in
      agent-framework/* | .claude/* | .agents/* | .dsh/*)
        POLICY_FAIL+=("$f: 框架规则改动要加 --framework, 只由主线 (本批工作区) 或框架管理员 (chore 工作区) 提交; 两位经理与子代理不提交, 写进回执交主线 (agent-framework/skills/zda/SKILL.md 的 框架维护)") ;;
    esac
  done <"$TMP"
elif [[ "$(git -C "$REPO" symbolic-ref --short -q HEAD)" =~ ^(feat|fix)- ]] \
    && grep -qE '^(agent-framework|\.claude|\.agents|\.dsh)/' "$TMP" \
    && ! grep -qE '用户 [0-9]{4}-[0-9]{2}-[0-9]{2} 确认' "$MSG_FILE"; then
  POLICY_FAIL+=("框架规则改动的提交信息没有「用户 YYYY-MM-DD 确认」: 改框架前先用提问工具摆给用户、用户点头后再改, 提交信息写这一句与用户原话 (agent-framework/skills/zda/SKILL.md 的 框架维护)")
fi

if grep -qx 'backlog.md' "$TMP" && git -C "$REPO" diff HEAD -- backlog.md | grep -qE '^\+\| ' \
    && ! { grep -qE '用户 ?[0-9]{4}-[0-9]{2}-[0-9]{2}' "$MSG_FILE" && grep -qE '「.+」' "$MSG_FILE"; }; then
  POLICY_FAIL+=("需求池新增或改写条目要用户同意: 问题尽量在本批解决, 实在要放需求池的先问用户, 提交信息写「用户 YYYY-MM-DD」与用户原话「」 (AGENTS.md 的 工作流)")
fi

GIT_DIR_ABS=$(git -C "$REPO" rev-parse --path-format=absolute --git-dir)
GIT_COMMON_ABS=$(git -C "$REPO" rev-parse --path-format=absolute --git-common-dir)
CUR_BRANCH="$(git -C "$REPO" symbolic-ref --short -q HEAD)"
if [[ "$GIT_DIR_ABS" == "$GIT_COMMON_ABS" && "$CUR_BRANCH" == "main" ]]; then
  while IFS= read -r f; do
    case "$f" in
      "" | delivery-records/* | backlog.md | lessons/* | requirements.txt | tests/test_db_init__integration.py) ;;
      *) POLICY_FAIL+=("$f: main 上只提交设计文档与交付记录、需求池、教训队列、依赖清单与撤待上线登记; 框架维护与提炼教训用 wt-prepare.sh chore <日期-短名> 建工作区, 开发按 /zda 建 feat / fix 工作区") ;;
    esac
  done <"$TMP"
elif [[ "$CUR_BRANCH" == chore-* ]]; then
  while IFS= read -r f; do
    case "$f" in
      "" | agent-framework/* | lessons/* | backlog.md | business-knowledge/* | delivery-records/* | mutations/* | .claude/* | .agents/* | .dsh/* \
        | .gitattributes | .gitignore | AGENTS.md | */AGENTS.md | CLAUDE.md | */CLAUDE.md) ;;
      *) POLICY_FAIL+=("$f: chore 工作区只提交框架维护与文档; 改代码、页面、工具与配置按 /zda 建 feat / fix 工作区 (agent-framework/skills/zda/SKILL.md 的 两套开发模式)") ;;
    esac
  done <"$TMP"
elif [[ "$GIT_DIR_ABS" != "$GIT_COMMON_ABS" && -d "$REPO/mutations" ]]; then
  NEWEST=0
  while IFS= read -r f; do
    case "$f" in app/*.py) ;; *) continue ;; esac
    [[ -f "$REPO/$f" ]] || continue
    M=$(stat -f %m "$REPO/$f" 2>/dev/null || stat -c %Y "$REPO/$f")
    [[ "$M" -gt "$NEWEST" ]] && NEWEST="$M"
  done <"$TMP"
  if [[ "$NEWEST" -gt 0 ]]; then
    STAMP=$(ls -t "$REPO"/.dispatch/mutations/*-rerun-touched.done 2>/dev/null | head -n 1)
    STAMP_M=0
    [[ -n "$STAMP" ]] && STAMP_M=$(stat -f %m "$STAMP" 2>/dev/null || stat -c %Y "$STAMP")
    TIER_OUT=""
    if [[ ! -f "$REPO/.dispatch/tier-full" ]]; then
      # shellcheck source=controlled-common.sh
      source "$SCRIPT_DIR/controlled-common.sh"
      PY="$(project_python)" && TIER_OUT=$("$PY" "$SCRIPT_DIR/change_tier.py" "$REPO" 2>/dev/null)
    fi
    if [[ "$STAMP_M" -lt "$NEWEST" ]] && ! grep -qx 'TIER=FAST' <<<"$TIER_OUT"; then
      POLICY_FAIL+=("分界判完整, 声明里有 app/ 下的 .py, 但没有晚于它们最后修改的 --rerun-touched 记录: 先跑 bash $SCRIPT_DIR/mutation-check.sh --rerun-touched $REPO (前几轮改动一起算加 --base <上一轮提交号>) 再提交")
    fi
  fi
fi
if [[ ${#POLICY_FAIL[@]} -gt 0 ]]; then
  echo "ERROR: 提交前核对不通过, 未提交:" >&2
  printf '  %s\n' "${POLICY_FAIL[@]}" >&2
  exit 4
fi

if [[ $DRY -eq 1 ]]; then
  echo "[safe-commit] dry-run：只 add 下面这些，不提交"
  sed 's/^/  /' "$TMP"
  exit 0
fi

while IFS= read -r f; do
  [[ -z "$f" ]] && continue
  # 已暂存的删除：工作区与暂存区都没有这个路径，git add 会报 pathspec 不匹配
  if [[ ! -e "$REPO/$f" ]] && ! git -C "$REPO" ls-files --error-unmatch -- "$f" >/dev/null 2>&1; then
    continue
  fi
  git -C "$REPO" add -- "$f" || exit 2
done <"$TMP"
git -C "$REPO" commit -F "$MSG_FILE" >/dev/null || { echo "ERROR: commit 失败" >&2; exit 2; }

SHA=$(git -C "$REPO" rev-parse --short HEAD)
ACTUAL=$(mktemp)
git -C "$REPO" show --no-renames --pretty=format: --name-only "$SHA" | grep -v '^$' | LC_ALL=C sort -u >"$ACTUAL"
EXTRA=$(LC_ALL=C comm -13 "$TMP" "$ACTUAL")
ABSENT=$(LC_ALL=C comm -23 "$TMP" "$ACTUAL")
rm -f "$ACTUAL"

echo "[safe-commit] 提交 $SHA"
git -C "$REPO" show --stat --oneline "$SHA" | head -20
if [[ -n "$EXTRA" || -n "$ABSENT" ]]; then
  [[ -n "$EXTRA" ]] && { echo "FAIL: 提交里多出声明之外的文件:"; printf '%s\n' "$EXTRA"; }
  [[ -n "$ABSENT" ]] && { echo "FAIL: 声明了但没进提交:"; printf '%s\n' "$ABSENT"; }
  exit 3
fi
echo "[safe-commit] 实际提交内容与声明一致"
LEFT=$(git -C "$REPO" status --short -uall | grep -c . || true)
if [[ "$LEFT" -gt 0 ]]; then
  echo "[safe-commit] 提交后工作区仍有 ${LEFT} 个未提交路径, 逐个确认不属于本次提交:"
  git -C "$REPO" status --short -uall | head -20
fi
exit 0
