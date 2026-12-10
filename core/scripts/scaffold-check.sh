#!/usr/bin/env bash
# scaffold-check.sh [refs]
#
# 开发流程骨架（技能引用 / 角色定义 / 受控脚本 / Markdown 路径 / 拦截规则）机械体检。
#
# 用法：
#   scaffold-check.sh [refs]    跑引用与拦截规则自检（带不带 refs 相同）
#
# 第 10 项起查仓库形态与写法, [FAIL] 计入失败数:
#   10 规则与交付文档写法: 见 rules_text_check.py 头部 (级别标签、改库语句、设计文档照模板、装饰、来历词与教训条目引用);
#   11 交付记录文件名: 主仓库与各功能工作区 delivery-records/ 下 specs decisions reviews plans 的文件名以 YYYY-MM-DD-<需求短名> 开头,
#      功能工作区里 main 上没有的文件以该工作区的 RECORD_PREFIX (分支名去掉 feat-/fix-) 开头;
#   12 版本库形态: 已跟踪却被 .gitignore 忽略的文件加进白名单; 主仓库根停在 main (开发走 .worktrees/);
#      已跟踪的二进制文件 (sqlite/db/parquet/npz/图片/模型权重/压缩包等) 移出版本库并在 .gitignore 加 <目录>/*.<扩展名> 排除;
#   13 框架脚本: agent-framework/ 下的 .sh/.py 不写 git reset --hard / checkout -- / checkout . / restore / revert / stash / clean -f,
#      临时改文件再还原用 cp 备份还原 (用户手动触发的部署回滚 deploy.sh --rollback 放行); 可执行脚本要开 set -o pipefail;
#   14 三端适配目录 (.claude/ .dsh/ .agents/) 下已跟踪的 .md 超过 20 行即复制了规则正文, 改成指向中立正文的薄适配;
#   15 部署与运行配置: infra/ 里的日志文件名照 <哪块>-<做什么>.log 全小写横线 (实盘账号名与容器名照原样);
#      各 *_gateway/external-gateway-config/ 目录与其 AGENTS.md 占位在版本库里; app/web/static/vendor/ 下目录名不带版本号;
#      deploy.sh 的同步排除 *.env; MasterClientID 保持未配置 (compose、.env.example 与本地 .env 里没有 TWS_MASTER_CLIENT_ID); 功能工作区不在根 web-preview/ 新增截图、录像、日志
#      (本批临时产物放 <FEAT_WT>/runtime/web-preview/<轮次>/)。
#   16 文档里的命令过得了拦截规则: 见 doc_commands_check.py 头部 (规则、角色、技能、各级 AGENTS.md 与业务说明的 bash 代码块)。
#   17 框架不用系统 python3: agent-framework/ (guard/ 除外)、各级 AGENTS.md 与 business-knowledge/ 里已跟踪的文件不写裸 python3,
#      跑 Python 用主仓库 .venv/bin/python (shell 脚本里取 controlled-common.sh 的 project_python); .venv/bin/python3 与服务器项目解释器
#      /srv/my-app/.venv/bin/python3 放行, 跑全局拦截执行器 ~/.agent-framework/guard/ 的那行与写明「系统…python3」的说明行放行。
#   18 框架脚本过 shellcheck: agent-framework/ 下已跟踪的 .sh 按警告级别 (-S warning) 跑 shellcheck, 报出即 FAIL; 环境缺 shellcheck
#      (uv tool install shellcheck-py) 也算 FAIL; 只被 source 的公共片段首行写 # shellcheck shell=bash。
#
# Exit codes（沿用本目录 coverage-gate.sh 的分配风格）：
#   0 = 全过
#   2 = 用法错误 / 找不到要检查的文件
#   3 = 引用或拦截规则有问题

set -euo pipefail

# 脚本物理只存在主 repo（agent-framework/ 不进旧稀疏工作区时）——
# 用 git rev-parse --show-toplevel 会随调用时 cwd 漂移解析到 wt，改锚定脚本自身路径规避
# 这条已知坑（同目录 lessons-check.sh 同款写法，理由见该脚本注释）
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
source "${SCRIPT_DIR}/controlled-common.sh"
PY="$(project_python)" || exit 2

# ============================================================
# 第一块：refs（引用体检）
# ============================================================

# 已知的"非技能斜杠词"（文件系统路径前缀和网页路由），会命中
# 技能名正则 `/[a-z][a-z0-9-]*`，需要显式排除。`/Users/...` 首字母大写，正则本身就
# 不匹配，不需要收进这张表。两侧留空格方便下面用子串匹配判断"整词命中"
FS_PATH_EXCLUDE=" tmp root my-project positions sectors ops-panel "

# 已知的外部插件/官方技能白名单——不在本项目 agent-framework/skills/ 下但合法（装在全局配置里）。
# 新增外部技能引用时同步加这里，两侧留空格以整词匹配。
KNOWN_EXTERNAL_SKILLS=" "

REFS_FAIL=0

refs_pass() { echo "[PASS] $1"; }
refs_fail() { echo "[FAIL] $1"; REFS_FAIL=$((REFS_FAIL + 1)); }

# 只读取文件开头 YAML frontmatter 中某个顶层标量。角色定义与两端薄适配的
# model 配置都放在这里；不扫正文，避免示例或说明文字误判成真实配置。
frontmatter_value() {
  local file="$1" key="$2"
  awk -v key="$key" '
    NR == 1 {
      if ($0 != "---") exit
      in_frontmatter = 1
      next
    }
    in_frontmatter && $0 == "---" { exit }
    in_frontmatter && index($0, key ":") == 1 {
      value = $0
      sub("^[^:]*:[[:space:]]*", "", value)
      sub("[[:space:]]*$", "", value)
      print value
      exit
    }
  ' "$file"
}

# 技能/角色定义/Markdown 引用要扫描的四类骨架文件，一行一个绝对路径。
# 根与子目录 AGENTS.md 是指令真相源。
# 指令文件允许缺失（测试骨架可能只搭一部分），此时输出空列表而不是报错。
collect_skeleton_files() {
  local f
  while IFS= read -r f; do
    [[ -n "$f" ]] && echo "$f"
  done < <(find "$REPO_ROOT" \
    \( -path "$REPO_ROOT/.git" -o -path "$REPO_ROOT/.worktrees" -o -path "$REPO_ROOT/.local-artifacts" \) -prune -o \
    -type f -name 'AGENTS.md' -print)
  for f in "$REPO_ROOT"/agent-framework/skills/*/SKILL.md; do
    [[ -e "$f" ]] || continue
    echo "$f"
  done
  for f in "$REPO_ROOT"/agent-framework/agents/*.md; do
    [[ -e "$f" ]] || continue
    echo "$f"
  done
  return 0
}

# 引用体检公共骨架：扫骨架文件里的路径引用，目标文件不存在即 FAIL。
# $1 检查项名（fail / pass 行）$2 失败行前缀 $3 引用正则 $4 失败原因（接在“引用 <路径>，”之后）
# $5 传 quiet 时不出没找到文件的 fail 与 pass——第 3 项前半段由同项的适配校验统一给结论
scan_refs() {
  local label="$1" fail_label="$2" pattern="$3" reason="$4" quiet="${5:-}"
  local files hits bad=0 line file_part rest linenum_part ref_path

  files=$(collect_skeleton_files)
  if [[ -z "$files" ]]; then
    [[ "$quiet" == quiet ]] || refs_fail "${label}：没找到可扫描的骨架文件"
    return 0
  fi

  local rc=0
  hits=$(printf '%s\n' "$files" | tr '\n' '\0' | xargs -0 grep -noE "$pattern" -- 2>/dev/null) || rc=$?
  if [[ $rc -gt 1 ]]; then
    refs_fail "${fail_label}：扫描没跑成（grep 退出码 ${rc}），本轮结论不可信"
    return 1
  fi
  if [[ -z "$hits" ]]; then
    [[ "$quiet" == quiet ]] || refs_pass "${label}：未发现引用"
    return 0
  fi

  while IFS= read -r line; do
    [[ -z "$line" ]] && continue
    file_part="${line%%:*}"
    rest="${line#*:}"
    linenum_part="${rest%%:*}"
    ref_path="${rest#*:}"
    if [[ ! -f "$REPO_ROOT/$ref_path" ]]; then
      refs_fail "${fail_label} ${file_part}:${linenum_part} 引用 ${ref_path}，${reason}"
      bad=$((bad + 1))
    fi
  done <<<"$hits"

  if [[ "$bad" -eq 0 && "$quiet" != quiet ]]; then
    refs_pass "${label}：全部可解析"
  fi
  return 0
}

# 1. 符号链接是否可解析——放第一项，历史上这是断得最久、最没人发现的一类
check_symlinks() {
  echo "--- 1. 符号链接是否可解析 ---"
  local link broken=0 checked=0

  local adapter_dir
  for adapter_dir in "$REPO_ROOT/.agents/skills" "$REPO_ROOT/.claude/skills"; do
    [[ -d "$adapter_dir" ]] || continue
    while IFS= read -r link; do
      [[ -z "$link" ]] && continue
      checked=$((checked + 1))
      if [[ ! -e "$link" ]]; then
        refs_fail "符号链接 $link -> $(readlink "$link")（目标不存在）"
        broken=$((broken + 1))
      fi
    done < <(find "$adapter_dir" -maxdepth 2 -type l)
  done

  # 拦截规则目录被改成软链后断裂无人发现，这里兜底
  for rules_dir in "$REPO_ROOT/agent-framework/guard/rules" "$HOME/.agent-framework/guard/rules"; do
    [[ -d "$rules_dir" ]] || continue
    while IFS= read -r link; do
      [[ -z "$link" ]] && continue
      checked=$((checked + 1))
      if [[ ! -e "$link" ]]; then
        refs_fail "符号链接 $link -> $(readlink "$link")（目标不存在）"
        broken=$((broken + 1))
      fi
    done < <(find "$rules_dir" -maxdepth 1 -type l)
  done

  if [[ "$checked" -eq 0 ]]; then
    refs_fail "符号链接：两端 Skill 适配目录与拦截规则目录下均未找到链接"
    return 0
  fi
  if [[ "$broken" -eq 0 ]]; then
    refs_pass "符号链接：共 $checked 个，全部可解析"
  fi
  return 0
}

# 2. 技能引用是否存在——反引号包裹、斜杠开头、小写字母数字连字符
check_skill_refs() {
  echo "--- 2. 技能引用是否存在 ---"
  local files
  files=$(collect_skeleton_files)
  if [[ -z "$files" ]]; then
    refs_fail "技能引用：没找到可扫描的骨架文件（各层 AGENTS.md / SKILL.md / agents/*.md 均缺失）"
    return 0
  fi

  local hits
  hits=$(echo "$files" | xargs grep -noE '`/[a-z][a-z0-9-]*`' -- || true)
  if [[ -z "$hits" ]]; then
    refs_pass "技能引用：未发现引用"
    return 0
  fi

  local bad=0 line file_part rest linenum_part match_part name
  while IFS= read -r line; do
    [[ -z "$line" ]] && continue
    file_part="${line%%:*}"
    rest="${line#*:}"
    linenum_part="${rest%%:*}"
    match_part="${rest#*:}"
    name="${match_part#\`/}"
    name="${name%\`}"

    [[ "$FS_PATH_EXCLUDE" == *" $name "* ]] && continue
    [[ "$KNOWN_EXTERNAL_SKILLS" == *" $name "* ]] && continue
    if [[ -d "$REPO_ROOT/agent-framework/skills/$name" ]]; then
      continue
    fi

    refs_fail "技能引用 ${file_part}:${linenum_part} 引用 \`/$name\`，agent-framework/skills/$name 不存在，也不在已知外部技能白名单"
    bad=$((bad + 1))
  done <<<"$hits"

  if [[ "$bad" -eq 0 ]]; then
    refs_pass "技能引用：全部可解析"
  fi
  return 0
}

# 3. 角色定义引用是否存在——agent-framework/agents/<名字>.md（不含 lessons/ rules/ scripts/ 子目录，
# 文字类不含 "/" 天然把多层路径挡在外面）
check_agent_refs() {
  echo "--- 3. 角色定义引用是否存在 ---"
  scan_refs "角色定义引用" "角色定义引用" 'agent-framework/agents/[a-zA-Z0-9_-]+\.md' '文件不存在' quiet

  local bad=0 canonical name claude_adapter checked=0
  local tier expected_claude_model actual_model actual_effort
  local EXPECTED_CLAUDE_EFFORT="xhigh"
  for canonical in "$REPO_ROOT"/agent-framework/agents/*.md; do
    [[ -e "$canonical" ]] || continue
    checked=$((checked + 1))
    name="$(basename "$canonical" .md)"
    claude_adapter="$REPO_ROOT/.claude/agents/$name.md"

    tier="$(frontmatter_value "$canonical" "model_tier")"
    expected_claude_model=""
    case "$tier" in
    strong)
      expected_claude_model="claude-opus-5-5"
      EXPECTED_CLAUDE_EFFORT="high"
      ;;
    fast)
      expected_claude_model="claude-opus-5-5"
      EXPECTED_CLAUDE_EFFORT="low"
      ;;
    *)
      refs_fail "角色 $name 的 YAML frontmatter 必须含 model_tier: strong 或 model_tier: fast（当前为：${tier:-缺失}）"
      bad=$((bad + 1))
      ;;
    esac

    if [[ ! -f "$claude_adapter" ]]; then
      refs_fail "角色 $name 缺 Claude Code 薄适配：$claude_adapter"
      bad=$((bad + 1))
    else
      if ! grep -Fq "agent-framework/agents/$name.md" "$claude_adapter"; then
        refs_fail "角色 $name 的 Claude Code 薄适配未指向中立正文"
        bad=$((bad + 1))
      fi
      if ! grep -Fq "git-common-dir" "$claude_adapter"; then
        refs_fail "角色 $name 的 Claude Code 薄适配要按 git-common-dir 解析主仓库根（功能工作区里没有 agent-framework/，见 agent-framework/rules/dispatch-standards.md 硬门禁）"
        bad=$((bad + 1))
      fi
      if [[ -n "$expected_claude_model" ]]; then
        actual_model="$(frontmatter_value "$claude_adapter" "model")"
        if [[ "$actual_model" != "$expected_claude_model" ]]; then
          refs_fail "角色 $name 的 Claude Code 模型应为 model: ${expected_claude_model}（model_tier: ${tier}），当前为：${actual_model:-缺失}"
          bad=$((bad + 1))
        fi
      fi
      actual_effort="$(frontmatter_value "$claude_adapter" "effort")"
      if [[ "$actual_effort" != "$EXPECTED_CLAUDE_EFFORT" ]]; then
        refs_fail "角色 $name 的 Claude Code 档位应为 effort: ${EXPECTED_CLAUDE_EFFORT}，当前为：${actual_effort:-缺失}（留空会继承会话档位）"
        bad=$((bad + 1))
      fi
    fi

  done

  if [[ "$bad" -eq 0 ]]; then
    refs_pass "角色定义引用：$checked 个中立角色均有 Claude Code 薄适配，模型与思考档位全部一致"
  fi
  return 0
}

# 4. 受控脚本引用是否存在——公共 scripts/ 与各 Skill 自带脚本都检查
check_script_refs() {
  echo "--- 4. 受控脚本引用是否存在 ---"
  scan_refs "受控脚本引用" "受控脚本引用" 'agent-framework/(scripts|skills/[a-zA-Z0-9_-]+)/[a-zA-Z0-9_./-]+\.(sh|py)' '文件不存在'
}

# 5. 三类根级资料的 Markdown 路径引用是否存在。
# 字符类里故意不含 <>：形如 delivery-records/specs/<date>-<name>.md 的模板占位符会在 "<" 处断掉
# 匹配（后面凑不出 \.md 收尾），天然被排除，不需要额外判断"是不是占位符"
check_markdown_refs() {
  echo "--- 5. 根级资料 Markdown 路径引用是否存在 ---"
  scan_refs "根级资料 Markdown 路径引用" "Markdown 路径引用" '(agent-framework|business-knowledge|delivery-records)/[a-zA-Z0-9_./-]+\.md' '文件不存在（是否已移动或归档？）'
}

# 6. 每个角色定义都有对应的 lessons 文件（反向不检查：lessons 目录里允许有受控
# 脚本的教训文件，没有同名角色是正常的）
check_lessons_coverage() {
  echo "--- 6. 角色定义是否都有对应 lessons 文件 ---"
  local bad=0 checked=0 f name lf

  for f in "$REPO_ROOT"/agent-framework/agents/*.md; do
    [[ -e "$f" ]] || continue
    name="$(basename "$f" .md)"
    checked=$((checked + 1))
    lf="$REPO_ROOT/lessons/agents/${name}.md"
    if [[ ! -e "$lf" ]]; then
      refs_fail "lessons 覆盖 $f 没有对应的 lessons/agents/${name}.md"
      bad=$((bad + 1))
    fi
  done

  if [[ "$checked" -eq 0 ]]; then
    refs_fail "lessons 覆盖：没找到任何角色定义文件（agent-framework/agents/*.md 为空）"
    return 0
  fi
  if [[ "$bad" -eq 0 ]]; then
    refs_pass "lessons 覆盖：共 $checked 个角色定义，全部有对应 lessons 文件"
  fi
  return 0
}

# 7. 引用的段名在目标文件里存不存在——路径对但段名不存在的引用，读的人（尤其是
# 子代理）会按那个段名去找，找不到就照着引用里的描述把规则原文编出来
check_section_refs() {
  echo "--- 7. 引用的段名是否存在 ---"
  # `|| rc=$?` 不能省：set -e 下命令替换返回非 0 会让整个脚本就地退出，
  # 结果是有死引用时第 7 项一个字都不打印、汇总行也不出
  local out rc=0
  out="$("${PY}" "$SCRIPT_DIR/section_refs_check.py" 2>&1)" || rc=$?
  if [[ "$rc" -eq 0 ]]; then
    echo "$out"
  else
    while IFS= read -r line; do
      [[ -z "$line" ]] && continue
      case "$line" in
        "[FAIL] "*) refs_fail "${line#\[FAIL\] }" ;;
        *) echo "$line" ;;
      esac
    done <<<"$out"
  fi
  return 0
}

# 8. Skill 适配是否齐全——每个技能在 .claude/skills（Claude Code）与 .agents/skills
# （DSH）各一条整目录软链，指向中立正文。退回逐文件挂载、某一端漏挂、
# 指错目标、适配目录里留下已删技能、或重新出现 .dsh/skills 这类多余入口，这一项都报。
check_skill_mounts() {
  echo "--- 8. Skill 适配是否齐全 ---"
  local adapters=(".claude/skills" ".agents/skills")
  local skill_path name adapter_dir link resolved expected entry checked=0 bad=0

  for skill_path in "$REPO_ROOT"/agent-framework/skills/*/; do
    [[ -d "$skill_path" ]] || continue
    name=$(basename "$skill_path")
    expected=$(cd "$skill_path" && pwd -P)
    for adapter_dir in "${adapters[@]}"; do
      link="$REPO_ROOT/$adapter_dir/$name"
      checked=$((checked + 1))
      if [[ ! -L "$link" ]]; then
        if [[ -d "$link" ]]; then
          refs_fail "Skill 适配 $adapter_dir/$name 是真实目录，应为指向中立正文的整目录软链"
        else
          refs_fail "Skill 适配 $adapter_dir/$name 缺失"
        fi
        bad=$((bad + 1))
        continue
      fi
      resolved=$(cd "$link" 2>/dev/null && pwd -P) || resolved=""
      if [[ "$resolved" != "$expected" ]]; then
        refs_fail "Skill 适配 $adapter_dir/$name -> $(readlink "$link")，没指向 agent-framework/skills/$name"
        bad=$((bad + 1))
      fi
    done
  done

  for adapter_dir in "${adapters[@]}"; do
    [[ -d "$REPO_ROOT/$adapter_dir" ]] || continue
    while IFS= read -r entry; do
      [[ -z "$entry" ]] && continue
      name=$(basename "$entry")
      if [[ ! -d "$REPO_ROOT/agent-framework/skills/$name" ]]; then
        refs_fail "Skill 适配 $adapter_dir/$name 在 agent-framework/skills/ 下没有对应正文"
        bad=$((bad + 1))
      fi
    done < <(find "$REPO_ROOT/$adapter_dir" -mindepth 1 -maxdepth 1 \( -type l -o -type d \))
  done

  if [[ -d "$REPO_ROOT/.dsh/skills" ]]; then
    refs_fail "Skill 适配 .dsh/skills 是多余入口：DSH 扫 .agents/skills，两处并存会让同一技能被发现两遍"
    bad=$((bad + 1))
  fi

  if [[ "$checked" -eq 0 ]]; then
    refs_fail "Skill 适配：agent-framework/skills/ 下没有技能正文"
    return 0
  fi
  if [[ "$bad" -eq 0 ]]; then
    refs_pass "Skill 适配：共 $checked 条，全部是指向中立正文的整目录软链"
  fi
  return 0
}

check_guard_rules() {
  echo
  echo "--- 9. 拦截规则回归 ---"
  local runner="$HOME/.agent-framework/guard/run-tests.py"
  if [[ ! -f "$runner" ]]; then
    refs_fail "拦截规则：未找到回归入口 $runner"
    return 0
  fi
  local out
  if out=$(cd "$REPO_ROOT" && python3 "$HOME/.agent-framework/guard/run-tests.py" 2>&1); then
    refs_pass "拦截规则：$(printf '%s' "$out" | tail -1)"
  else
    refs_fail "拦截规则回归未通过"
    printf '%s\n' "$out" | sed 's/^/        /'
  fi
  return 0
}

# 第 10 项: 规则与交付文档写法, 判据在 rules_text_check.py
check_rules_text() {
  echo
  echo "--- 10. 规则与交付文档写法 ---"
  local out rc=0 line
  out="$("${PY}" "$SCRIPT_DIR/rules_text_check.py" 2>&1)" || rc=$?
  while IFS= read -r line; do
    [[ -z "$line" ]] && continue
    case "$line" in
      "[FAIL] "*) refs_fail "${line#\[FAIL\] }" ;;
      *) echo "$line" ;;
    esac
  done <<<"$out"
  if [[ "$rc" -ne 0 && "$rc" -ne 3 ]]; then
    refs_fail "规则与交付文档写法: rules_text_check.py 没跑成 (exit ${rc}), 本项结论不可信"
  fi
  return 0
}

# 第 16 项: 文档里的命令过得了拦截规则, 判据在 doc_commands_check.py
check_doc_commands() {
  echo
  echo "--- 16. 文档里的命令过得了拦截规则 ---"
  local out rc=0 line
  out="$("${PY}" "$SCRIPT_DIR/doc_commands_check.py" 2>&1)" || rc=$?
  while IFS= read -r line; do
    [[ -n "$line" ]] && refs_fail "$line"
  done <<<"$out"
  if [[ "$rc" -ne 0 && "$rc" -ne 3 ]]; then
    refs_fail "文档里的命令: doc_commands_check.py 没跑成 (exit ${rc}), 本项结论不可信"
  elif [[ "$rc" -eq 0 ]]; then
    refs_pass "文档里的命令: 都过得了拦截规则"
  fi
  return 0
}

# 第 17 项: 框架不用系统 python3
check_system_python() {
  echo
  echo "--- 17. 框架不用系统 python3 ---"
  local hits line
  hits="$(git -C "$REPO_ROOT" grep -nwE 'python[3]' -- ':(glob)agent-framework/**' ':(exclude)agent-framework/guard/**' \
    ':(glob)**/AGENTS.md' ':(glob)business-knowledge/**' | grep -vE '/bin/python3|\.agent-framework/guard/|系统[^ ]* python3' || true)"
  while IFS= read -r line; do
    [[ -n "$line" ]] && refs_fail "框架里写了系统 python3, 改用主仓库 .venv/bin/python (shell 脚本用 controlled-common.sh 的 project_python): $(printf '%s' "$line" | cut -c1-160)"
  done <<<"$hits"
  [[ -z "$hits" ]] && refs_pass "框架不用系统 python3: 没有裸 python3"
  return 0
}

check_shellcheck() {
  echo
  echo "--- 18. 框架脚本过 shellcheck ---"
  local files=() f out line
  if ! command -v shellcheck >/dev/null 2>&1; then
    refs_fail "环境缺 shellcheck: uv tool install shellcheck-py"
    return 0
  fi
  while IFS= read -r f; do
    [[ -n "$f" && -f "$REPO_ROOT/$f" ]] && files+=("$REPO_ROOT/$f")
  done < <(git -C "$REPO_ROOT" ls-files -- ':(glob)agent-framework/**/*.sh')
  out="$(shellcheck -f gcc -S warning "${files[@]}" 2>&1 || true)"
  while IFS= read -r line; do
    [[ -n "$line" ]] && refs_fail "shellcheck: ${line#"$REPO_ROOT"/}"
  done <<<"$out"
  [[ -z "$out" ]] && refs_pass "框架脚本过 shellcheck: ${#files[@]} 份 0 条"
  return 0
}

# 第 11 项: 交付记录文件名
check_record_names() {
  echo "--- 11. 交付记录文件名 ---"
  local root wt_name prefix sub f name bad=0 checked=0
  for root in "$REPO_ROOT" "$REPO_ROOT"/.worktrees/*; do
    [[ -d "$root/delivery-records" ]] || continue
    wt_name="$(basename "$root")"
    prefix=""
    case "$wt_name" in feat-* | fix-*) [[ "$root" != "$REPO_ROOT" ]] && prefix="${wt_name#*-}" ;; esac
    for sub in specs decisions reviews plans; do
      [[ -d "$root/delivery-records/$sub" ]] || continue
      while IFS= read -r f; do
        [[ -n "$f" ]] || continue
        name="$(basename "$f")"
        checked=$((checked + 1))
        if [[ ! "$name" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}-[A-Za-z0-9] ]]; then
          refs_fail "交付记录文件名 ${f#"$REPO_ROOT"/} 不以 YYYY-MM-DD-<需求短名> 开头"
          bad=$((bad + 1))
        elif [[ -n "$prefix" && "$name" != "$prefix"* ]] && ! git -C "$root" cat-file -e "main:delivery-records/$sub/$name" 2>/dev/null; then
          refs_fail "交付记录文件名 ${f#"$REPO_ROOT"/} 不以本工作区的 RECORD_PREFIX=${prefix} 开头"
          bad=$((bad + 1))
        fi
      done < <(find "$root/delivery-records/$sub" -maxdepth 1 -type f ! -name '.*')
    done
  done
  [[ "$bad" -eq 0 ]] && refs_pass "交付记录文件名：共 $checked 个，全部带日期与需求短名"
  return 0
}

# 第 12 项: 版本库形态
check_repo_state() {
  echo "--- 12. 版本库形态 ---"
  local bad=0 out branch f
  out="$(cd "$REPO_ROOT" && git ls-files -z | xargs -0 git check-ignore --no-index 2>/dev/null || true)"
  while IFS= read -r f; do
    [[ -n "$f" && -f "$REPO_ROOT/$f" ]] || continue
    refs_fail "已跟踪却被 .gitignore 忽略: ${f}（在 .gitignore 白名单里放行它所在的目录或文件）"
    bad=$((bad + 1))
  done <<<"$out"
  branch="$(git -C "$REPO_ROOT" symbolic-ref --short -q HEAD || echo "（游离 HEAD）")"
  if [[ "$(git -C "$REPO_ROOT" rev-parse --path-format=absolute --git-dir)" == "$(git -C "$REPO_ROOT" rev-parse --path-format=absolute --git-common-dir)" \
        && "$branch" != "main" ]]; then
    refs_fail "主仓库根停在 ${branch}，不在 main（根工作区永远保持 main，开发走 .worktrees/）"
    bad=$((bad + 1))
  fi
  while IFS= read -r f; do
    [[ -n "$f" && -f "$REPO_ROOT/$f" ]] || continue
    refs_fail "已跟踪的二进制文件: ${f}（移出版本库，在 .gitignore 加 $(dirname "$f")/*.${f##*.} 排除）"
    bad=$((bad + 1))
  done < <(git -C "$REPO_ROOT" ls-files | grep -iE '\.(sqlite|sqlite3|db|parquet|feather|npz|npy|pkl|pickle|h5|pt|pth|onnx|ckpt|png|jpe?g|gif|bmp|ico|webp|zip|gz|tgz|tar|7z|xlsx?|pdf)$' || true)
  [[ "$bad" -eq 0 ]] && refs_pass "版本库形态：无忽略中的已跟踪文件，主仓库在 main，无已跟踪二进制文件"
  return 0
}

# 第 13 项: 框架脚本里的回退命令与管道失败设置
ROLLBACK_ALLOW=" agent-framework/skills/deploy/deploy.sh "
check_script_rollback() {
  echo "--- 13. 框架脚本的回退命令 ---"
  local bad=0 f hit
  while IFS= read -r f; do
    [[ -n "$f" && -f "$REPO_ROOT/$f" ]] || continue
    while IFS= read -r hit; do
      [[ -n "$hit" ]] || continue
      [[ "$ROLLBACK_ALLOW" == *" $f "* && "$hit" == *"git revert"* ]] && continue
      refs_fail "脚本写了回退命令 $f:${hit%%:*}（临时改文件再还原用 cp 备份还原，不碰版本控制）: $(printf '%s' "${hit#*:}" | sed 's/^[[:space:]]*//' | cut -c1-80)"
      bad=$((bad + 1))
    done < <(grep -nE 'git( +-[Cc] +[^ ]+)* +(reset +--hard|checkout +(-- |\. *$|[^ -][^ ]* +-- )|restore( |$)|revert( |$)|stash( |$)|clean +-[a-z]*f)' "$REPO_ROOT/$f" \
      | grep -vE '^[0-9]+:[[:space:]]*(#|echo |printf )' || true)
    case "$f" in
      *.sh)
        if head -n 1 "$REPO_ROOT/$f" | grep -q '^#!' && ! grep -q 'pipefail' "$REPO_ROOT/$f" \
          && ! head -n 5 "$REPO_ROOT/$f" | grep -q 'source'; then
          refs_fail "脚本没开 set -o pipefail: ${f}（管道前段失败会被当成通过）"
        fi
        while IFS= read -r hit; do
          [[ -n "${hit}" ]] || continue
          refs_fail "脚本里变量后紧跟中文字符 ${f}:${hit%%:*}（非 UTF-8 区域设置下会被并进变量名, 写成 \${VAR}）"
          bad=$((bad + 1))
        done < <(perl -ne 'print "$.:$_" if /(?<![\\\$])\$[A-Za-z_]\w*[^\x00-\x7F]/' "$REPO_ROOT/$f")
        ;;
    esac
  done < <(git -C "$REPO_ROOT" ls-files ':(glob)agent-framework/**/*.sh' ':(glob)agent-framework/**/*.py')
  [[ "$bad" -eq 0 ]] && refs_pass "框架脚本：没有回退命令"
  return 0
}

# 第 14 项: 三端适配目录不复制规则正文
check_adapter_dirs() {
  echo "--- 14. 三端适配目录 ---"
  local bad=0 f n
  while IFS= read -r f; do
    [[ -n "$f" && -f "$REPO_ROOT/$f" && ! -L "$REPO_ROOT/$f" ]] || continue
    n=$(wc -l <"$REPO_ROOT/$f" | tr -d ' ')
    if [[ "$n" -gt 20 ]]; then
      refs_fail "适配目录里的 $f 有 $n 行，复制了规则正文（改成指向 agent-framework/ 中立正文的薄适配）"
      bad=$((bad + 1))
    fi
  done < <(git -C "$REPO_ROOT" ls-files ':(glob).claude/**/*.md' ':(glob).dsh/**/*.md' ':(glob).agents/**/*.md')
  [[ "$bad" -eq 0 ]] && refs_pass "三端适配目录：没有复制规则正文"
  return 0
}

# 第 15 项: 部署与运行配置
check_runtime_config() {
  echo "--- 15. 部署与运行配置 ---"
  local bad=0 f name gw d wt base
  while IFS= read -r f; do
    [[ -n "$f" && -f "$REPO_ROOT/$f" ]] || continue
    name="$(basename "$f")"
    if [[ ! "$name" =~ ^[a-z0-9]+(-([a-z0-9]+|live_[A-Za-z0-9]+|paper_[A-Za-z0-9]+))*\.log$ ]]; then
      refs_fail "日志文件名 $name 不合 <哪块>-<做什么>.log 全小写横线（实盘账号名与容器名照原样）"
      bad=$((bad + 1))
    fi
  done < <(cat "$REPO_ROOT"/infra/supervisor/*.ini "$REPO_ROOT"/infra/logrotate/* 2>/dev/null | grep -oE '/srv/my-app/logs/[^ "]+\.log' | sort -u)
  for gw in $(cd "$REPO_ROOT/app/core_service" && ls -d *_gateway); do
    if [[ ! -d "$REPO_ROOT/app/core_service/$gw/external-gateway-config" ]] \
      || ! git -C "$REPO_ROOT" ls-files --error-unmatch "app/core_service/$gw/external-gateway-config/AGENTS.md" >/dev/null 2>&1; then
      refs_fail "app/core_service/$gw/external-gateway-config/ 或其 AGENTS.md 占位不在版本库（bind mount 源目录严禁删除，恢复目录与占位）"
      bad=$((bad + 1))
    fi
  done
  for d in "$REPO_ROOT"/app/web/static/vendor/*/; do
    [[ -d "$d" ]] || continue
    name="$(basename "$d")"
    if [[ "$name" =~ [0-9]+\.[0-9]+|[-_@]v?[0-9] ]]; then
      refs_fail "前端依赖目录 app/web/static/vendor/$name 带版本号（目录名只写库名）"
      bad=$((bad + 1))
    fi
  done
  if [[ -f "$REPO_ROOT/agent-framework/skills/deploy/deploy.sh" ]] \
    && ! grep -qE -- "--exclude=['\"]?\*\.env['\"]?" "$REPO_ROOT/agent-framework/skills/deploy/deploy.sh"; then
    refs_fail "deploy.sh 的同步没有排除 *.env（部署脚本必须排除 *.env）"
    bad=$((bad + 1))
  fi
  while IFS= read -r f; do
    [[ -n "$f" && -f "$REPO_ROOT/$f" ]] || continue
    refs_fail "${f#"$REPO_ROOT"/} 里有 TWS_MASTER_CLIENT_ID（MasterClientID 保持未配置）"
    bad=$((bad + 1))
  done < <(grep -lE '^[[:space:]-]*TWS_MASTER_CLIENT_ID' "$REPO_ROOT"/app/core_service/*_gateway/docker-compose.yml \
    "$REPO_ROOT"/app/core_service/*_gateway/.env.example "$REPO_ROOT"/app/core_service/*_gateway/.env 2>/dev/null || true)
  for wt in "$REPO_ROOT"/.worktrees/*; do
    [[ -d "$wt/web-preview" ]] || continue
    base="$(git -C "$wt" merge-base main HEAD 2>/dev/null)" || continue
    while IFS= read -r f; do
      [[ -n "$f" ]] || continue
      refs_fail "功能工作区在根 web-preview/ 新增了临时产物: ${wt#"$REPO_ROOT"/}/${f}（本批临时产物放 <FEAT_WT>/runtime/web-preview/<轮次>/）"
    done < <({ git -C "$wt" diff --name-only --diff-filter=A "$base" -- web-preview; git -C "$wt" ls-files --others -- web-preview; } \
      | grep -iE '\.(png|jpe?g|gif|webp|mp4|webm|mov|log)$' | sort -u || true)
  done
  [[ "$bad" -eq 0 ]] && refs_pass "部署与运行配置：日志命名、网关目录、前端依赖目录、部署排除与 MasterClientID 全部合规"
  return 0
}

run_refs() {
  REFS_FAIL=0
  check_symlinks
  check_skill_refs
  check_agent_refs
  check_script_refs
  check_markdown_refs
  check_lessons_coverage
  check_section_refs
  check_skill_mounts
  check_guard_rules
  check_rules_text
  check_record_names
  check_repo_state
  check_script_rollback
  check_adapter_dirs
  check_runtime_config
  check_doc_commands
  check_system_python
  check_shellcheck
  echo
  if [[ "$REFS_FAIL" -eq 0 ]]; then
    echo "=== 框架自检汇总：全过 ==="
  else
    echo "=== 框架自检汇总：${REFS_FAIL} 项失败 ==="
  fi
  return 0
}

# ============================================================
# 入口
# ============================================================

usage() {
  echo "usage: scaffold-check.sh [refs]" >&2
}

MODE="${1:-all}"

case "$MODE" in
refs|all)
  run_refs
  if [[ "$REFS_FAIL" -eq 0 ]]; then
    exit 0
  else
    exit 3
  fi
  ;;
*)
  usage
  exit 2
  ;;
esac
