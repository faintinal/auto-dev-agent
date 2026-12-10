"""section_refs_check.py [文件...]

查规则体系里指向不存在段落的引用。不传文件则扫全部规则、角色定义、Skill 与 AGENTS.md，
外加 agent-framework/scripts/ 与 agent-framework/skills/ 下的 .sh / .py。

抓三种形态：
  1. `某文件.md` 的「某段名」——去那个文件里搜段名，搜不到就是死引用
  2. § 编号（`§ 2.2` 这类）——本项目文档不用编号章节，写了必然对不上
  3. 脚本按标题名从 .md 取原文（awk / sed / grep 的 `^## 段名` 模式、`"## 段名"` 字面量）——
     目标文件里没有匹配的标题行就是死引用；抽不出目标文件或段名的列为「未识别」，不影响退出码。
     只有层级没有段名的边界模式（`/^### /`）不算引用。

死引用比没有引用更贵：读的人（尤其是子代理）会按那个段名去找，找不到就照着引用里的描述
把规则原文编出来，而编出来的那条读起来跟真的一样。

Exit codes:
  0 = 没有死引用
  2 = 参数错 / 找不到要扫的文件
  3 = 有死引用
"""
import os
import re
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))

# `<文件>.md` 后面紧跟「段名」，中间最多一个"的"和空格。逗号、句号会断开匹配，
# 所以 "见 `X.md`，「Y」这个概念" 这种非引用写法不会被误抓。
SEC_RE = re.compile(r"`([^`\n]*\.md)`\s*(?:的)?\s*[「『]([^」』\n]{1,30})[」』]")
# § 编号只在真的拿它当引用时才算（前面有引用动词），且反引号里的先挖掉——
# "编造 `§5.1` 这类段落号" 是在举例说明什么叫幻觉引用，不是引用
PARA_RE = re.compile(r"(?:见|按|照|参见|依据|详见)[^。；\n]{0,20}§\s*[\d.]+")
CODE_RE = re.compile(r"`[^`\n]*`")

SKIP_DIRS = {".git", ".worktrees", "archive", "node_modules", ".venv", "__pycache__"}
MD_DIRS = tuple(os.path.join("agent-framework", d) for d in ("rules", "agents", "skills"))

SCRIPT_DIRS = (os.path.join("agent-framework", "scripts"),
               os.path.join("agent-framework", "skills"))
SCRIPT_EXTS = (".sh", ".py")
HEAD_PAT_RE = re.compile(r"(?<!s#)\^#(?:\\.|[^/'\"\\\n])*")
HEAD_LIT_RE = re.compile(r"(?<![\w$])([\"'])((?:#{2,6} [^\"'|\n]+?\|?)+)\1")
ECHO_BEFORE_RE = re.compile(r"\b(?:echo|printf)\s+(?:-\w+\s+)*$")
HEREDOC_RE = re.compile(r"(?<!<)<<-?\s*['\"]?(\w+)['\"]?")
MD_PATH_RE = re.compile(r"(?:\$\{?\w+\}?/)?(?:[\w.-]+/)*[\w-][\w.-]*\.md\b")
VAR_ARG_RE = re.compile(r"\"\$\{?(\w+)\}?\"")
NAME_CHAR_RE = re.compile(r"[A-Za-z一-鿿]")
REPO_VARS = ("REPO", "REPO_ROOT", "ROOT")
HERE_VARS = ("SCRIPT_DIR", "HERE")
MAX_STMT_LINES = 30
SCRIPT_HINT = ("改规则文件的格式或挪小节前, 先改这些脚本; "
               "见 agent-framework/rules/rules-layout.md 的 九条写法硬规矩")


def read_text(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def default_files():
    out = []
    for base, dirs, names in os.walk(REPO):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        rel = os.path.relpath(base, REPO)
        in_md_dir = rel.startswith(MD_DIRS)
        out.extend(os.path.join(base, n) for n in names
                   if n.endswith(".md") and (n == "AGENTS.md" or in_md_dir))
    return sorted(out)


def resolve(ref, src):
    """引用里的文件名解析成绝对路径：带斜杠按仓库根算，裸文件名在仓库里按 basename 找。"""
    if "/" in ref:
        cand = os.path.join(REPO, ref)
        return cand if os.path.isfile(cand) else None
    hits = []
    for base, dirs, names in os.walk(REPO):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        if ref in names:
            hits.append(os.path.join(base, ref))
    if len(hits) == 1:
        return hits[0]
    # 同名多份（各目录的 AGENTS.md）时，优先取引用者自己那一份
    same = [h for h in hits if os.path.dirname(h) == os.path.dirname(src)]
    if len(same) == 1:
        return same[0]
    return None


def default_scripts():
    out = []
    for d in SCRIPT_DIRS:
        for base, dirs, names in os.walk(os.path.join(REPO, d)):
            dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
            out.extend(os.path.join(base, n) for n in names if n.endswith(SCRIPT_EXTS))
    return sorted(out)


def py_statements(lines):
    """.py 一行一句，跳过注释与三引号字符串。"""
    out, in_doc = [], False
    for i, ln in enumerate(lines, 1):
        quotes = ln.count('"""') + ln.count("'''")
        if not in_doc and not quotes and not ln.lstrip().startswith("#"):
            out.append((i, [ln]))
        if quotes % 2:
            in_doc = not in_doc
    return out


def sh_code_lines(lines):
    """跳过 heredoc 正文，返回 (行号, 行)。"""
    out, heredoc = [], None
    for i, ln in enumerate(lines, 1):
        if heredoc is not None:
            heredoc = None if ln.strip() == heredoc else heredoc
            continue
        out.append((i, ln))
        m = HEREDOC_RE.search(ln)
        if m and ln.count("'") % 2 == 0:
            heredoc = m.group(1)
    return out


def sh_statements(lines):
    """.sh 按单引号配对与续行合并，跳过注释。"""
    out, cur, start, open_q = [], [], 0, False
    for i, ln in sh_code_lines(lines):
        if not open_q and ln.lstrip().startswith("#"):
            continue
        if not cur:
            start = i
        cur.append(ln)
        open_q ^= ln.count("'") % 2 == 1
        done = not open_q and not ln.rstrip().endswith("\\")
        if done or len(cur) >= MAX_STMT_LINES:
            out.append((start, cur))
            cur, open_q = [], False
    if cur:
        out.append((start, cur))
    return out


def statements(path, lines):
    """切成 (起始行号, 行列表)。"""
    return py_statements(lines) if path.endswith(".py") else sh_statements(lines)


def assigned(lines, var, before):
    """`var=` 在 before 行之前最后一次赋值的右值，去掉外层引号。"""
    rx = re.compile(r"^\s*(?:local\s+|readonly\s+|export\s+)?" + var + r"=(.*)$")
    val = None
    for ln in lines[:before]:
        m = rx.match(ln)
        if m:
            val = m.group(1).strip().strip("\"'")
    return val


def resolve_path(raw, script):
    """脚本里的 .md 路径解析成绝对路径；含解析不了的变量返回 None。"""
    s = raw
    here = os.path.dirname(script)
    for names, value in ((REPO_VARS, REPO), (HERE_VARS, here)):
        for v in names:
            s = s.replace("${" + v + "}", value).replace("$" + v, value)
    if "$" in s:
        return None
    return os.path.normpath(s if os.path.isabs(s) else os.path.join(REPO, s))


def stmt_targets(text, lines, script, at):
    raws = [m.group(0) for m in MD_PATH_RE.finditer(text)]
    for m in VAR_ARG_RE.finditer(text):
        if m.group(1) in REPO_VARS + HERE_VARS:
            continue
        val = assigned(lines, m.group(1), at)
        if val and val.endswith(".md"):
            raws.append(val)
    return {p for p in (resolve_path(r, script) for r in raws) if p}


def stmt_patterns(start, body):
    """(行号, 模式, 是否正则) 列表，只收带段名的。"""
    out = []
    for k, ln in enumerate(body):
        out.extend((start + k, m.group(0).replace("\\/", "/"), True)
                   for m in HEAD_PAT_RE.finditer(ln))
        for m in HEAD_LIT_RE.finditer(ln):
            if not ECHO_BEFORE_RE.search(ln[:m.start()]):
                out.extend((start + k, lit, False) for lit in m.group(2).split("|") if lit)
    return [p for p in out if NAME_CHAR_RE.search(p[1])]


def heading_found(pat, is_re, text):
    if not is_re:
        return pat in text
    return re.search(pat.replace("[[:space:]]", r"\s"), text, re.MULTILINE) is not None


def check_patterns(rel, trel, text, pats, out):
    """逐个段名模式核对目标正文；out = (死引用行, 依赖行, 未识别行) 三个列表。"""
    fails, deps, unknown = out
    for ln_no, pat, is_re in pats:
        shown = pat.lstrip("^").rstrip("$")
        where = f"{rel}:{ln_no} 按段名从 {trel} 取「{shown}」"
        if text is None:
            fails.append(f"[FAIL] {where}, 那个文件不存在")
            continue
        try:
            ok = heading_found(pat, is_re, text)
        except re.error:
            unknown.append(f"[未识别] {rel}:{ln_no} 段名模式解析不了: {pat}")
            continue
        if not ok:
            fails.append(f"[FAIL] {where}, 那个文件里没有这个标题")
        deps.append(f"  {rel}:{ln_no} → {trel}「{shown}」")


def check_scripts(scripts):
    """返回 (死引用行, 依赖行, 未识别行)。"""
    out = ([], [], [])
    for f in scripts:
        rel = os.path.relpath(f, REPO)
        lines = read_text(f).split("\n")
        for start, body in statements(f, lines):
            pats = stmt_patterns(start, body)
            if not pats:
                continue
            tgts = stmt_targets("\n".join(body), lines, f, start)
            if len(tgts) != 1:
                why = "抽不出目标文件" if not tgts else "目标文件不唯一"
                out[2].append(f"[未识别] {rel}:{start} {why}: {body[0].strip()[:80]}")
                continue
            tgt = tgts.pop()
            text = read_text(tgt) if os.path.isfile(tgt) else None
            check_patterns(rel, os.path.relpath(tgt, REPO), text, pats, out)
    return out


def report_scripts(scripts):
    fails, deps, unknown = check_scripts(scripts)
    for x in fails + unknown:
        print(x)
    print(f"=== 脚本按段名取原文: {len(deps)} 处, 死引用 {len(fails)} 处, 未识别 {len(unknown)} 处 ===")
    print(SCRIPT_HINT)
    for d in deps:
        print(d)
    return len(fails)


def check_md(files):
    """返回 (死引用数, 退出码)，退出码非 None 时直接返回它。"""
    bad = 0
    cache = {}
    for f in files:
        try:
            text = read_text(f)
        except OSError as e:
            print(f"ERROR: 读不了 {f}: {e}", file=sys.stderr)
            return bad, 2
        rel = os.path.relpath(f, REPO)
        for i, line in enumerate(text.split("\n"), 1):
            for m in PARA_RE.finditer(CODE_RE.sub("", line)):
                print(f"[FAIL] {rel}:{i} 引用 {m.group(0).strip()}——本项目文档没有编号章节，改成引用文件路径")
                bad += 1
            for m in SEC_RE.finditer(line):
                ref, sec = m.group(1), m.group(2)
                tgt = resolve(ref, f)
                if tgt is None:
                    continue  # 路径存在性归 scaffold-check 第 5 项管
                if tgt not in cache:
                    cache[tgt] = read_text(tgt)
                if sec not in cache[tgt]:
                    print(f"[FAIL] {rel}:{i} 引用 {ref} 的「{sec}」，那个文件里没有这个段名")
                    bad += 1
    return bad, None


def main(argv):
    files = argv[1:] or (default_files() + default_scripts())
    files = [f for f in files if os.path.isfile(f)]
    if not files:
        print("ERROR: 没有可扫描的文件", file=sys.stderr)
        return 2
    scripts = [f for f in files if f.endswith(SCRIPT_EXTS)]
    bad = report_scripts(scripts) if scripts else 0
    md_bad, code = check_md([f for f in files if not f.endswith(SCRIPT_EXTS)])
    if code is not None:
        return code
    bad += md_bad
    if bad:
        print(f"=== 段名引用体检：{bad} 处死引用 ===")
        return 3
    print("[PASS] 段名引用：全部可解析")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
