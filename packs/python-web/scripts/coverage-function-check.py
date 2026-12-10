"""coverage-gate.sh 的函数级覆盖补查：diff-cover 报 100% 不等于本次动过的代码都被考核。

由 coverage-gate.sh 在 diff-cover 通过后调用，不单独使用（依赖它跑出来的 .coverage）。

两种漏网形态：
  A 零测试引用的文件——从未被任何测试导入的文件根本不进覆盖率数据，diff-cover 静默
    跳过并照样报「未覆盖 0 行」，输出形态跟真正全覆盖时一模一样。**阻断**。
    只在本次对该文件的改动含可覆盖语句行时判；改动全落在注释、docstring 与空行上的
    文件列出来但不阻断。语句行口径与覆盖率一致（静态解析，不依赖运行数据）。
  B 搬运型改动——合并重复实现 / 把代码搬进新函数时，被保留的那份内容跟旧代码逐字
    相同，diff 的行级对齐把它们算成上下文行，整段不进考核面。机械分不出「搬进来
    没测过」和「本来就没测过的历史行」，两者都要补测试，**阻断**。

覆盖率数据用 .coverage（sqlite，存绝对路径），不用 cov.xml：xml 只有文档级的
<source> 根，class 节点不带根信息，多个根下的同名文件在 filename 层面无法区分。

用法：coverage-function-check.py <FEAT_WT> <compare_branch>
改动范围与 lint-gate.sh 同口径：merge-base 到工作区（含未提交改动与未跟踪新文件），不是到 HEAD。
Exit: 0 = 无阻断问题；2 = 参数错 / 环境问题；5 = 有改动文件不在覆盖率数据里；
      6 = 本次改动行有未覆盖、与 diff-cover 的结论矛盾（先查门禁本身）；
      7 = 动过的函数里有未覆盖行（形态 B）
"""
import ast
import os
import re
import shutil
import subprocess
import sys

try:
    import coverage
    from coverage.parser import PythonParser
except ImportError:
    print("ERROR: 未装 coverage，无法做函数级覆盖补查", file=sys.stderr)
    sys.exit(2)

# 纳入考核的顶层目录，跟 coverage-gate.sh 的 --cov 参数一致
COV_ROOTS = ('app',)
GIT = shutil.which('git')


def git(wt, *args):
    return subprocess.check_output([GIT, '-C', wt, *args], text=True)


def changed_py_files(wt, base, line_map):
    """本次改动的 .py：已跟踪的比 merge-base 到工作区，未跟踪的新文件整份纳入。"""
    files = [f for f in git(wt, 'diff', '--name-only', '--diff-filter=d', base).split()
             if f.endswith('.py') and f.split('/')[0] in COV_ROOTS]
    out = git(wt, 'ls-files', '--others', '--exclude-standard', '--', '*.py')
    for f in out.split():
        if f in files or f.split('/')[0] not in COV_ROOTS:
            continue
        full = os.path.join(wt, f)
        if not os.path.isfile(full):
            continue
        files.append(f)
        with open(full, encoding='utf-8') as fh:
            line_map[f] = set(range(1, sum(1 for _ in fh) + 1))
    return files


def changed_line_map(wt, base):
    """本次改动到的行号（新文件侧），按仓库相对路径分组。"""
    diff = git(wt, 'diff', '-U0', base)
    out, cur = {}, None
    for line in diff.splitlines():
        if line.startswith('+++ b/'):
            cur = line[6:]
        elif line.startswith('@@') and cur:
            m = re.match(r'@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@', line)
            if m:
                start, count = int(m.group(1)), int(m.group(2) or 1)
                out.setdefault(cur, set()).update(range(start, start + count))
    return out


def has_executable_change(path, changed_lines):
    """本次对该文件的改动里有没有落在语句行上的。

    解析不了时返回 True——判不了要按「有代码改动」走，不能静默放行。
    """
    if not changed_lines:
        return False
    try:
        parser = PythonParser(filename=path)
        parser.parse_source()
    except (coverage.CoverageException, OSError, SyntaxError, UnicodeDecodeError):
        return True
    return bool(changed_lines & parser.statements)


def touched_functions(path, changed_lines):
    """本次改动行落在哪些函数里，返回 {函数名: (起行, 止行)}。解析失败返回空。"""
    try:
        with open(path, encoding='utf-8') as fh:
            mod = ast.parse(fh.read())
    except (OSError, SyntaxError):
        return {}
    hit = {}
    for node in ast.walk(mod):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            span = range(node.lineno, (node.end_lineno or node.lineno) + 1)
            if changed_lines & set(span):
                hit[node.name] = (node.lineno, node.end_lineno or node.lineno)
    return hit


def scan_touched(cov, wt, present, line_map):
    """形态 B：动过的函数里有未覆盖行。

    区分本次改动行与历史行——前者非 0 说明跟 diff-cover 的结论矛盾（本该被它卡住），
    后者才是需要人判断的搬运嫌疑。返回 (提示行列表, 矛盾行列表)。
    """
    notes, contradictions = [], []
    for f in present:
        full = os.path.join(wt, f)
        try:
            # analysis2 返回 (文件名, 语句行, 排除行, 未覆盖行, 未覆盖行的紧凑写法)
            miss = set(cov.analysis2(full)[3])
        except coverage.CoverageException:
            continue
        if not miss:
            continue
        changed_here = line_map.get(f, set())
        touched = touched_functions(full, changed_here)
        for name, (lo, hi) in sorted(touched.items(), key=lambda kv: kv[1][0]):
            in_func = {n for n in miss if lo <= n <= hi}
            if not in_func:
                continue
            in_diff = in_func & changed_here
            if in_diff:
                contradictions.append(f"{f}::{name} 本次改动行未覆盖 {sorted(in_diff)}")
            notes.append(f"    {f}::{name}  未覆盖 {len(in_func)} 行"
                         f"（其中本次改动行 {len(in_diff)} 行）")
    return notes, contradictions


def _preflight(argv):
    try:
        _, wt, compare = argv
    except ValueError:
        print("usage: coverage-function-check.py <FEAT_WT> <compare_branch>", file=sys.stderr)
        return None
    data_file = os.path.join(wt, '.coverage')
    if not os.path.exists(data_file):
        print(f"ERROR: 没找到覆盖率数据 {data_file}", file=sys.stderr)
        return None
    if GIT is None:
        print("ERROR: PATH 里没有 git", file=sys.stderr)
        return None
    return wt, compare, data_file


def _classify(wt, changed, measured, line_map):
    absent, present, doc_only = [], [], []
    for f in changed:
        if os.path.realpath(os.path.join(wt, f)) in measured:
            present.append(f)
        elif has_executable_change(os.path.join(wt, f), line_map.get(f, set())):
            absent.append(f)
        else:
            doc_only.append(f)
    return absent, present, doc_only


def _print_list(title, items, indent='    '):
    if items:
        print(title)
        for item in items:
            print(f"{indent}{item}")


def _report(notes, contradictions, doc_only, absent):
    if notes:
        print(f"；动过的函数有 {len(notes)} 个含未覆盖行")
        _print_list("  ** 以下动过的函数里有未覆盖行，要补测试（形态 B）：", notes, indent='')
    else:
        print("；动过的函数零未覆盖行")
    _print_list("  ** 本次改动行有未覆盖，与 diff-cover 的结论矛盾，先查门禁本身：", contradictions)
    _print_list("  下列文件不在覆盖率数据里，但本次改动全落在注释、docstring 与空行上，不阻断：", doc_only)
    _print_list("  ** 下列文件不在覆盖率数据里 = 从未被任何测试导入，改动行一行都没被考核（形态 A）：", absent)
    for codes, exit_code in ((absent, 5), (contradictions, 6), (notes, 7)):
        if codes:
            return exit_code
    return 0


def main():
    args = _preflight(sys.argv)
    if args is None:
        return 2
    wt, compare, data_file = args
    base = git(wt, 'merge-base', compare, 'HEAD').strip()
    cov = coverage.Coverage(data_file=data_file)
    cov.load()
    measured = {os.path.realpath(f) for f in cov.get_data().measured_files()}
    line_map = changed_line_map(wt, base)
    changed = changed_py_files(wt, base, line_map)
    absent, present, doc_only = _classify(wt, changed, measured, line_map)
    print(f"函数级覆盖补查: 受考核文件 {len(present)}/{len(changed)} 进了覆盖率数据", end='')
    notes, contradictions = scan_touched(cov, wt, present, line_map)
    return _report(notes, contradictions, doc_only, absent)


if __name__ == '__main__':
    sys.exit(main())
