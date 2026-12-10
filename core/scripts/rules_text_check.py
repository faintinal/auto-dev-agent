"""rules_text_check.py

scaffold-check.sh 第 10 项调用：规则与交付文档的写法体检，只读，扫主仓库已跟踪文件。
规则文件 = 各处 AGENTS.md、agent-framework/rules|agents 下的 .md、agent-framework/skills/ 下的 .md。

阻断项（[FAIL]，计入 scaffold-check 失败数）：
  一段只标一种级别：同一段落或同一列表项里出现两种不同的 [红线]/[事实]/[方法]（反引号里的不算），按语义拆段分别标；
  规则落笔即标级别：规则文件里代码块、表格、标题、引用块以外的段落与列表项要以 [红线]/[事实]/[方法] 开头
    （列表项的子项与段落续行跟随所属那一项；只有粗体标签加冒号的引导行不算段落）；
  落盘文档不预写改数据或改结构的语句：规则文件、business-knowledge/、delivery-records/（archive 除外）与各功能工作区的
    delivery-records/ 里，反引号以外出现 UPDATE…SET / DELETE FROM / INSERT INTO / ALTER TABLE / CREATE TABLE / DROP TABLE|INDEX|VIEW，
    改用业务名词描述改哪个量、从哪取值；
  设计文档照模板：delivery-records/designs/ 下的设计文档文件名不带日期与批次号（<name>-design.md），
    agent-framework/templates/design.md 的每个「## 」节标题都要在设计文档里出现（模板之前的存量登记在 DESIGN_TEMPLATE_BASELINE，只减不增）；
  规则文件正文不写 emoji、装饰分隔线（--- *** ___ ===）与引用块；
  规则文件正文不写「历史上」「曾经」「原来是」「改成了」「以前是」这类来历词，只写当前是什么；
  规则文件不引用 lessons/ 里的具体条目（文件路径后跟段名或 #锚点），写成自足判据。

Exit codes:
  0 = 没有阻断项
  3 = 有阻断项
"""
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TAG = re.compile(r"\[(红线|事实|方法)\]")
ITEM = re.compile(r"^(\s*)(?:[-*+]|\d+\.)\s+")
LABEL = re.compile(r"^\*\*[^*]+\*\*\s*[：:]\s*$")
CODE = re.compile(r"`[^`\n]*`")
SQL = re.compile(
    r"\b(UPDATE\s+\w+\s+SET|DELETE\s+FROM|INSERT\s+(?:OR\s+\w+\s+)?INTO|ALTER\s+TABLE|CREATE\s+(?:UNIQUE\s+)?(?:TABLE|INDEX)"
    r"|DROP\s+(?:TABLE|INDEX|VIEW))\b"
)
DESIGN_TEMPLATE_BASELINE = {"delivery-records/designs/paper-control-loop-design.md"}
EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿⭐✅❌]")
RULER = re.compile(r"^\s*(-{3,}|\*{3,}|_{3,}|={3,}|─{3,})\s*$")
HISTORY = re.compile(r"历史上|曾经|原来是|改成了|以前是")
LESSON_REF = re.compile(r"lessons/[\w./-]+\.md(?:#|`?\s*(?:的)?\s*[「『])")
DATED = re.compile(r"\d{4}-\d{2}-\d{2}|batch\d|第\s*\d+\s*批")
CODE_INDENT = 4
GIT = shutil.which("git") or "/usr/bin/git"


def git_files(*specs):
    out = subprocess.run([GIT, "-C", str(REPO), "ls-files", *specs], capture_output=True, text=True, check=True).stdout
    return [f for f in out.splitlines() if f]


def rule_files():
    files = git_files("AGENTS.md", ":(glob)**/AGENTS.md", ":(glob)agent-framework/rules/*.md",
                      ":(glob)agent-framework/agents/*.md", ":(glob)agent-framework/skills/**/*.md")
    return sorted(set(files))


def body_lines(text):
    """(行号, 原行, 是否正文); 正文 = 不在 frontmatter 与代码块里。"""
    lines = text.split("\n")
    front = bool(lines) and lines[0] == "---"
    fence = False
    out = []
    for i, ln in enumerate(lines, 1):
        if front:
            if i > 1 and ln == "---":
                front = False
            out.append((i, ln, False))
            continue
        if ln.lstrip().startswith("```"):
            fence = not fence
            out.append((i, ln, False))
            continue
        out.append((i, ln, not fence))
    return out


def _joins(cur, kind, indent, tagged, prev_blank):
    """没带标签的这一行并进当前单元: 子项、项内续段、段落续行、紧跟段落或段落以冒号结尾的列举项。"""
    if cur is None or tagged:
        return False
    if kind == "item":
        if cur["kind"] == "item":
            return indent > cur["indent"]
        return not prev_blank or cur["enum"] or cur["text"].rstrip().endswith(("：", ":"))
    if not prev_blank:
        return True
    return cur["kind"] == "item" and indent > cur["indent"]


def _skipped(s):
    return s.startswith(("#", "|", ">", "<!--")) or LABEL.match(s) or RULER.match(s)


def units(text):
    """段落与列表项: [(起始行号, 合并文本)]; 自带级别标签的段落与列表项各成一单元。"""
    result, cur, prev_blank = [], None, True
    for i, ln, body in body_lines(text):
        s = ln.strip()
        if not s:
            prev_blank = True
            continue
        if not body or _skipped(s):
            cur, prev_blank = None, True
            continue
        m = ITEM.match(ln)
        kind = "item" if m else "para"
        indent = len(m.group(1)) if m else len(ln) - len(ln.lstrip())
        if kind == "para" and indent >= CODE_INDENT and (cur is None or (prev_blank and cur["kind"] == "para")):
            cur, prev_blank = None, False
            continue
        tagged = bool(TAG.match(ITEM.sub("", s, count=1)))
        if _joins(cur, kind, indent, tagged, prev_blank):
            cur["text"] += " " + s
            cur["enum"] = cur["enum"] or (kind == "item" and cur["kind"] == "para")
        else:
            cur = {"line": i, "text": s, "indent": indent, "kind": kind, "enum": False}
            result.append(cur)
        prev_blank = False
    return [(u["line"], u["text"]) for u in result]


def check_levels(rel, text, fails):
    for i, t in units(text):
        plain = CODE.sub("", t)
        tags = sorted(set(TAG.findall(plain)))
        if len(tags) > 1:
            fails.append(f"{rel}:{i} 一段混了 {'/'.join(tags)} 几种级别（按语义拆段，一段一标）")
        if not TAG.match(ITEM.sub("", t, count=1)):
            fails.append(f"{rel}:{i} 段落没标级别（段首写 [红线]/[事实]/[方法]）: {t[:40]}")


def check_sql(rel, text, fails):
    for i, ln, body in body_lines(text):
        src = ln if not body else CODE.sub("", ln)
        if SQL.search(src):
            fails.append(f"{rel}:{i} 落盘文档预写了改数据或改结构的语句（改用业务名词写改哪个量、从哪取值）: {ln.strip()[:60]}")


def check_style(rel, text, fails):
    for i, ln, body in body_lines(text):
        if not body:
            continue
        plain = CODE.sub("", ln)
        if EMOJI.search(plain) or RULER.match(ln) or ln.lstrip().startswith(">"):
            fails.append(f"{rel}:{i} 规则文件正文写了 emoji、装饰分隔线或引用块: {ln.strip()[:40]}")
        if HISTORY.search(plain):
            fails.append(f"{rel}:{i} 规则文件写了来历词, 只写当前是什么: {ln.strip()[:50]}")
        if LESSON_REF.search(ln):
            fails.append(f"{rel}:{i} 规则文件引用了 lessons/ 的具体条目, 写成自足判据: {ln.strip()[:50]}")


def check_designs(fails):
    tpl = REPO / "agent-framework" / "templates" / "design.md"
    heads = [ln for ln in tpl.read_text(encoding="utf-8").splitlines() if ln.startswith("## ")] if tpl.is_file() else []
    for rel in git_files(":(glob)delivery-records/designs/*.md"):
        name = Path(rel).name
        if DATED.search(name) or not name.endswith("-design.md"):
            fails.append(f"{rel} 设计文档文件名写成 <name>-design.md，不带日期与批次号")
        have = set((REPO / rel).read_text(encoding="utf-8").splitlines())
        missing = [h for h in heads if h not in have]
        if missing and rel not in DESIGN_TEMPLATE_BASELINE:
            fails.append(f"{rel} 缺模板的节（照 agent-framework/templates/design.md 的骨架写）: {'、'.join(h[3:] for h in missing)}")


def delivery_docs():
    files = [REPO / f for f in git_files(":(glob)business-knowledge/**/*.md", ":(glob)delivery-records/**/*.md")
             if not f.startswith("delivery-records/archive/")]
    for wt in sorted((REPO / ".worktrees").glob("*/delivery-records")):
        files.extend(p for p in wt.rglob("*.md") if "archive" not in p.relative_to(wt).parts)
    return files


def main():
    fails = []
    rules = rule_files()
    for rel in rules:
        text = (REPO / rel).read_text(encoding="utf-8")
        check_levels(rel, text, fails)
        check_sql(rel, text, fails)
        check_style(rel, text, fails)
    for path in delivery_docs():
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        check_sql(str(path.relative_to(REPO)), text, fails)
    check_designs(fails)
    for f in fails:
        print(f"[FAIL] {f}")
    if not fails:
        print(f"[PASS] 规则与交付文档写法：{len(rules)} 个规则文件，无阻断项")
        return 0
    return 3


if __name__ == "__main__":
    sys.exit(main())
