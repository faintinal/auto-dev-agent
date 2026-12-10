#!/usr/bin/env bash
# lessons-check.sh [--inventory | --verify <规则关键字>]
# 无参数：统计根 lessons/ 全部待提炼条目数，合计与每个文件各一行，只报数不设门槛
# --inventory：列出根 lessons/ 全部文件、行数与案例数，并核对角色 lessons 是否齐全
# --verify：核对规则侧已写入、且 lessons 队列里该条目已删
#
# 统计对象：lessons/ 下全部 .md（README、归档 archive.md 与规则效果台账 rule-ledger.md 除外）
# 无参数与 --inventory 另查提炼存根：条目里写「已提炼到 / 已提炼至 / 已内化到 / 已迁移到 / 已写入规则」这类去向说明的，
# 逐行报 STUB=<文件>:<行>；提炼完的条目整条移进 lessons/archive.md，队列里不留去向说明。
# 无参数与 --inventory 另查「该拦的一道：」行：日期 >= LAYER_SINCE 的条目在下一个 ### 之前没有以它开头的行，
# 逐条报 LAYER_MISSING=<文件>:<行>（写法见 lessons/README.md 条目格式）。
#
# Exit codes:
#   0 = 统计完成
#   2 = 参数错 / 环境问题
#   4 = 角色 lessons 文件缺失
#   5 = --verify 核对不通过
#   6 = lessons 里有提炼存根
#   7 = 有条目缺「该拦的一道：」行

set -euo pipefail

# 脚本物理只存在主 repo（agent-framework/ 不进旧稀疏工作区时）——
# 用 git rev-parse --show-toplevel 会随调用时 cwd 漂移解析到 wt，改锚定脚本自身路径规避这条已知坑
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(git rev-parse --show-toplevel 2>/dev/null || (cd "$SCRIPT_DIR/../.." && pwd))"

TOTAL=0
PER_FILE=""
LAYER_SINCE="2026-10-18"

# 数教训条目数不数行数：空壳文件的样板文字会把行数撑起来。
# 全部 lessons 文件统一格式：一条待提炼教训 = 一个 `### YYYY-MM-DD：标题`。
# `## ` 只作大类分组不计数，README 是索引不计数。
count_entries() {
  local matches
  matches=$(grep -c '^### ' "$1" || true)
  echo "${matches:-0}"
}

count_cases() {
  case "$1" in
    "$REPO_ROOT"/lessons/README.md | "$REPO_ROOT"/lessons/archive.md | "$REPO_ROOT"/lessons/rule-ledger.md)
      echo 0
      ;;
    *)
      count_entries "$1"
      ;;
  esac
}

# 提炼完不留存根: 有存根时逐行打印并返回 1
report_stubs() {
  local hits
  hits=$(find "$REPO_ROOT/lessons" -type f -name '*.md' ! -name 'README.md' ! -path "$REPO_ROOT/lessons/archive.md" ! -path "$REPO_ROOT/lessons/rule-ledger.md" -print0 \
    | xargs -0 grep -HnE '已提炼(到|至)|已内化(到|至)|已迁移(到|至)|已写入规则' 2>/dev/null || true)
  [ -n "$hits" ] || return 0
  printf '%s\n' "$hits" | while IFS= read -r line; do
    echo "STUB=${line#"$REPO_ROOT"/}"
  done
  echo "ERROR: lessons 里有提炼存根（提炼完的条目整条移进 lessons/archive.md，队列里不留去向说明）" >&2
  return 1
}

# 新条目要写本该由哪一道拦住: 缺的逐条打印并返回 1
report_missing_layer() {
  local hits
  hits=$(find "$REPO_ROOT/lessons" -type f -name '*.md' ! -name 'README.md' ! -path "$REPO_ROOT/lessons/archive.md" ! -path "$REPO_ROOT/lessons/rule-ledger.md" -print | LC_ALL=C sort | while IFS= read -r f; do
    awk -v since="${LAYER_SINCE}" -v file="${f#"$REPO_ROOT"/}" '
      function flush() { if (open && !seen) print "LAYER_MISSING=" file ":" start; open = 0 }
      /^### / { flush(); d = substr($2, 1, 10); if (d >= since) { open = 1; seen = 0; start = NR }; next }
      open && /^该拦的一道：/ { seen = 1 }
      END { flush() }' "$f"
  done)
  [ -n "$hits" ] || return 0
  printf '%s\n' "$hits"
  echo "ERROR: lessons 里有条目缺「该拦的一道：」行（本该在设计、验收清单、测试、审查、门禁、拦截规则哪一道拦住，不是漏网写「无」；见 lessons/README.md）" >&2
  return 1
}

inventory() {
  local file relative lines cases missing expected role

  echo "=== lessons 文件盘点 ==="
  while IFS= read -r file; do
    relative="${file#"$REPO_ROOT"/}"
    lines=$(wc -l < "$file" | tr -d ' ')
    cases=$(count_cases "$file")
    printf 'FILE=%s LINES=%s CASES=%s\n' "$relative" "$lines" "$cases"
  done < <(find "$REPO_ROOT/lessons" -type f -name '*.md' -print | LC_ALL=C sort)

  echo "=== 角色 lessons 完整性 ==="
  missing=0
  for file in "$REPO_ROOT"/agent-framework/agents/*.md; do
    [ -e "$file" ] || continue
    role=$(basename "$file" .md)
    expected="$REPO_ROOT/lessons/agents/$role.md"
    if [ -f "$expected" ]; then
      echo "ROLE_LESSON=OK $role"
    else
      echo "ROLE_LESSON=MISSING $role"
      missing=$((missing + 1))
    fi
  done

  echo "MISSING_ROLE_LESSONS=$missing"
  if [ "$missing" -gt 0 ]; then
    exit 4
  fi
  report_stubs || exit 6
  report_missing_layer || exit 7
}

verify_refined() {
  local keyword="$1" rule_matches leftover

  rule_matches=$(grep -RFn --include='*.md' -- "$keyword" \
    "$REPO_ROOT/AGENTS.md" \
    "$REPO_ROOT/agent-framework" \
    "$REPO_ROOT/business-knowledge" \
    "$REPO_ROOT/app" || true)
  leftover=$(grep -RFn --include='*.md' --exclude='archive.md' --exclude='rule-ledger.md' -- "$keyword" "$REPO_ROOT/lessons" || true)

  if [ -z "$rule_matches" ]; then
    echo "ERROR: 现行规则未命中关键字: $keyword" >&2
    exit 5
  fi
  # 提炼完队列里就不该再有这条；留着会随规则搬家变成死引用
  if [ -n "$leftover" ]; then
    echo "ERROR: lessons 里仍有该条目，提炼后应删除:" >&2
    echo "$leftover" >&2
    exit 5
  fi

  echo "=== 现行规则命中 ==="
  echo "$rule_matches"
  echo "VERIFY=OK（lessons 队列已清）"
}

case "${1:-}" in
  "")
    if [ "$#" -ne 0 ]; then
      echo "ERROR: usage: lessons-check.sh [--inventory | --verify <规则关键字>]" >&2
      exit 2
    fi
    ;;
  --inventory)
    if [ "$#" -ne 1 ]; then
      echo "ERROR: --inventory 不接受其他参数" >&2
      exit 2
    fi
    inventory
    exit 0
    ;;
  --verify)
    if [ "$#" -ne 2 ]; then
      echo "ERROR: usage: lessons-check.sh --verify <规则关键字>" >&2
      exit 2
    fi
    verify_refined "$2"
    exit 0
    ;;
  *)
    echo "ERROR: 未知参数: $1" >&2
    exit 2
    ;;
esac

check_file() {
  local file="$1" label="$2" count
  count=$(count_entries "$file")
  TOTAL=$((TOTAL + count))
  (( count > 0 )) && PER_FILE="${PER_FILE}  ${label} ${count} 条"$'\n'
  return 0
}

while IFS= read -r f; do
  check_file "$f" "${f#"$REPO_ROOT"/}"
done < <(find "$REPO_ROOT/lessons" -type f -name '*.md' ! -name 'README.md' ! -path "$REPO_ROOT/lessons/archive.md" ! -path "$REPO_ROOT/lessons/rule-ledger.md" -print | LC_ALL=C sort)

echo "lessons 待提炼教训：合计 ${TOTAL} 条"
printf '%s' "${PER_FILE}"
report_stubs || exit 6
report_missing_layer || exit 7
exit 0
