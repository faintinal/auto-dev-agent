"""check_acceptance.py <acceptance.md> [--wt <worktree>]

机械校验验收清单的格式要件（内容判断仍归人和审查角色）：
  1. 含「负向判据」节
  2. 每条编号判据（**N.**）后面跟 → 验证方式行
  3. 编号从 1 连续
  4. --wt 给出的工作区改动涉及 trading_view/*.pine 时，清单含「编译通过」且排在「图上抽查」之前
  5. 判据不用「买入方向」「卖出方向」描述建仓平仓（做空时方向相反），改写成建仓方向 / 平仓方向
  6. 验证方式行不让自动化测试核颜色或样式（写法检查 T23 不许断言样式类名），改写成主线页面验收
  7. 判据用业务语言：判据正文（不含 → 验证方式行、「」引文与逐字写的 [来源] 标题）不出现 snake_case、驼峰、
     .py 文件名、反引号代码名，改写成业务说法（路径与 [..] 逐字标题可留在反引号里）
  12. 判据或验证方式写全仓、整个目录或其余目录的检查结果（归零、报 0 条、数字不动）时，验证方式要有反引号里照整范围
     跑的原命令（含 .sh 或 .py，不带 --since / --touched；写法检查门禁与 lint 门禁不带参数只查本批改动，要带 --files
     列出整范围的文件）；只算本批改动文件的改写成「本批改动的文件」
  13. 验证方式行不要求业务测试断言告警正文（T25 禁止业务测试读告警正文，test_notifier__alert.py 除外），正文核对改为基线对照或隔离实跑
  14. 验证方式写 git diff 仅含/只列出 N 个路径时，命令带 -- <路径> 限定排除本批交付文档
--wt 给出工作区时另按本批改动（相对 main 的分叉点，含未提交与未跟踪）查：
  4. 改动含 trading_view/*.pine 时同上第 4 条
  8. 改了 Python 信号判据（all_signals.py）而 trading_view/all.pine 没改：清单或交付记录写明 Pine / TradingView 同步了没有、
     不涉及写为什么
  9. 新增页面模板（app/web/templates/ 下不以 _ 开头的新 .html）：specs/ 下要有确认过的 *-mockup.html 效果页
  10. app/db_init.py 改了建表语句：清单写线上怎么改（要不要重建、删表删列）与表结构一致性测试的「待上线」登记及何时撤掉
  11. 改了 app/core_service/ 或外部接口文件（文件名含 api）：交付记录第 2 段不能是「本次不涉及」，写查证的真实行为
提示（不影响退出码）：判据超过 19 条（规则要十几条、两分钟看完，看能否合并或切批）；验证方式写抽样（任取、随机抽、抽 N 笔；能拿到全量的改全量计数）；判据正文出现「之后」「之前」
  （扫描器判据按每轮看当前状态写，不是扫描器判据就留着）；--wt 下分界判完整（change_tier.py TIER=FULL）而清单
  没写到重复派单、部分成交、撤单、记账失败、请求超时某一类（资金路径测试要覆盖它，清单逐类写判据或写「不涉及<哪类>」）

exit 0 = 格式要件全过；2 = 参数错 / 文件不存在；3 = 有不合规项
"""
import re
import shutil
import subprocess
import sys
from pathlib import Path

import change_tier
import follow_worktree

WT_ARGC = 3
GIT = shutil.which("git")
ITEM_RE = re.compile(r"\*\*(\d+)\.\*\*")
TRADE_VERB_DIRECTION = re.compile(r"(买入|卖出)方向")
SAMPLING = re.compile(r"任取|任选|随机(?:取|抽|挑|选)|抽样|抽\s*\d+\s*(?:笔|条|个|只|仓|行|组)")
STYLE_BY_TEST = re.compile(r"测试[^。；\n]*(颜色|着色|样式)|(颜色|着色|样式)[^。；\n]*测试")
ALERT_BODY_BY_TEST = re.compile(r"(?:用例|测试)[^。；\n]*断言[^。；\n]*告警正文|断言告警正文")
DIFF_LIMITED_CLAIM = re.compile(r"(?:只列出|仅列出|只含|仅含)[^。；\n]{0,12}(?:路径|文件)")
GIT_DIFF_CMD = re.compile(r"\bgit\b[^`\n]*\bdiff\b")
WHOLE_SCOPE_RESULT = re.compile(r"(整个[^。；，,\n]{0,8}?(?:目录|仓库?|app/?)|全仓|全量|全部目录|其余目录|其他目录)[^。；\n]{0,30}?(归零|报\s*0\s*条|为\s*0\s*条|不动|不变)")
BACKTICK = re.compile(r"`([^`\n]+)`")
FILES_FLAG = re.compile(r"--files\b")
DIFF_MODE_GATE = re.compile(r"\b(?:standards|lint)-gate\.sh\b")
SCOPED_FLAG = re.compile(r"--(?:since|touched)\b")
CODE_NAME = re.compile(r"`([^`\n]+)`|\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b|\b[a-z]+(?:[A-Z][a-z0-9]+)+\b|\b[\w/.-]+\.py\b")
QUOTED = re.compile(r"「[^」\n]*」")
TIME_WORDS = re.compile(r"之后|之前")
ITEM_LIMIT = 19
SCHEMA_DDL = re.compile(r"^[+-](?![+-]).*\b(?:CREATE|ALTER|DROP)\b|^[+-](?![+-])\s+\w+\s+(?:INTEGER|TEXT|REAL|BLOB|NUMERIC)\b",
                        re.MULTILINE | re.IGNORECASE)
MONEY_KINDS = (("重复派单", r"重复派单|重复下单"), ("部分成交", r"部分成交"), ("撤单", r"撤单"),
               ("记账失败", r"记账失败|写库失败"), ("请求超时", r"超时"))


def numbered_items(lines):
    return [(i, int(m.group(1))) for i, line in enumerate(lines) if (m := ITEM_RE.match(line.strip()))]


def item_fails(lines, items):
    nums = [n for _, n in items]
    fails = [] if nums == list(range(1, len(nums) + 1)) else ["编号不连续: " + repr(nums)]
    for idx, (i, n) in enumerate(items):
        end = items[idx + 1][0] if idx + 1 < len(items) else len(lines)
        if not any(line.lstrip().startswith("→") for line in lines[i + 1:end]):
            fails.append("第 " + str(n) + " 条没有 → 验证方式行")
        if TRADE_VERB_DIRECTION.search("\n".join(lines[i:end])):
            fails.append("第 " + str(n) + " 条用买入/卖出方向描述, 做空时相反, 改写成建仓方向 / 平仓方向")
        if any(line.lstrip().startswith("→") and STYLE_BY_TEST.search(line) for line in lines[i + 1:end]):
            fails.append("第 " + str(n) + " 条验证方式让自动化测试核颜色或样式 (T23 不许断言样式类名), 改成主线页面验收")
        if any(line.lstrip().startswith("→") and ALERT_BODY_BY_TEST.search(line)
               and "test_notifier__alert.py" not in line for line in lines[i + 1:end]):
            fails.append("第 " + str(n) + " 条验证方式让业务测试断言告警正文 (T25 禁止业务测试读告警正文), 改为用例只验标题、正文以基线对照或隔离实跑为准")
        if DIFF_LIMITED_CLAIM.search("\n".join(lines[i:end])) and any(
                GIT_DIFF_CMD.search(cmd) and " -- " not in cmd
                for line in lines[i + 1:end] if line.lstrip().startswith("→") for cmd in BACKTICK.findall(line)):
            fails.append("第 " + str(n) + " 条写了 diff 只列出/仅含指定路径, 验证命令里 git diff 补 -- <代码路径> 限定排除本批交付文档")
        if WHOLE_SCOPE_RESULT.search("\n".join(lines[i:end])) and not any(
                re.search(r"\.(?:sh|py)\b", cmd) and not SCOPED_FLAG.search(cmd)
                and (FILES_FLAG.search(cmd) or not DIFF_MODE_GATE.search(cmd))
                for line in lines[i + 1:end] if line.lstrip().startswith("→") for cmd in BACKTICK.findall(line)):
            fails.append("第 " + str(n) + " 条写了全仓或整个目录的检查结果, 验证方式写照整范围跑的原命令, 例如 "
                         '`bash agent-framework/scripts/standards-gate.sh <FEAT_WT> --files "$(git -C <FEAT_WT> ls-files app | paste -sd, -)"`'
                         "（写法检查门禁与 lint 门禁不带参数只查本批改动, 要带 --files 列出整范围的文件；不带 --since / --touched）；只算本批改动文件的改写成「本批改动的文件」")
    return fails


def git(wt, *args):
    return subprocess.run([GIT, "-C", wt, *args], capture_output=True, text=True, check=False).stdout


def changed_files(wt, *, added=False):
    base = git(wt, "merge-base", "main", "HEAD").strip() or "HEAD"
    flt = ["--diff-filter=A"] if added else []
    return set((git(wt, "diff", "--name-only", *flt, base) + git(wt, "ls-files", "--others", "--exclude-standard")).split())


def file_diff(wt, rel):
    if git(wt, "ls-files", "--", rel).strip():
        return git(wt, "diff", git(wt, "merge-base", "main", "HEAD").strip() or "HEAD", "--", rel)
    return "".join("+" + line + "\n" for line in (Path(wt) / rel).read_text(encoding="utf-8").splitlines())


def code_name_fails(lines, items):
    fails = []
    cost_start = next((i for i, line in enumerate(lines) if re.match(r"^#+\s*已知代价", line)), len(lines))
    for idx, (i, n) in enumerate(items):
        end = min(items[idx + 1][0] if idx + 1 < len(items) else len(lines), cost_start)
        for line in lines[i:end]:
            if line.lstrip().startswith("→"):
                break
            for m in CODE_NAME.finditer(QUOTED.sub("", ITEM_RE.sub("", line))):
                quoted = m.group(1)
                if quoted is None or (re.fullmatch(r"[A-Za-z_][\w.]*(?:\(\))?", quoted) and not re.fullmatch(r"[A-Z]{1,6}", quoted)):
                    fails.append("第 " + str(n) + " 条判据出现代码名「" + m.group(0) + "」, 改成业务说法（函数名、字段名、文件名不进判据）")
    return fails


def hints(lines, items):
    out = ["提示: 判据 " + str(len(items)) + " 条, 规则要十几条、两分钟看完, 看能否合并或切批"] if len(items) > ITEM_LIMIT else []
    for idx, (i, n) in enumerate(items):
        if TIME_WORDS.search(QUOTED.sub("", lines[i])):
            out.append("提示: 第 " + str(n) + " 条判据出现「之后 / 之前」, 扫描器判据按「每轮看当前状态是什么」改写；不是扫描器判据就留着")
        end = items[idx + 1][0] if idx + 1 < len(items) else len(lines)
        if any(line.lstrip().startswith("→") and SAMPLING.search(line) for line in lines[i + 1:end]):
            out.append("提示: 第 " + str(n) + " 条验证方式写的是抽样, 能拿到全量的改成全量计数（例「全部记录里不符的条数为 0」）；"
                       "拿不到全量的写死取哪些、取几条")
    return out


def money_path_yes(wt):
    tier, _, _, _, errors = change_tier.judge(wt)
    return tier == "FULL" and not errors


def record_section(acc, no):
    rec = Path(re.sub(r"-acceptance\.md$", ".md", acc))
    if not rec.is_file():
        return ""
    m = re.search(r"^##\s+" + str(no) + r"\.[^\n]*\n(.*?)(?=^##\s|\Z)", rec.read_text(encoding="utf-8"), re.MULTILINE | re.DOTALL)
    return m.group(1) if m else ""


def diff_fails(text, acc, wt):
    changed = changed_files(wt)
    fails = []
    if any(f.startswith("app/") and f.endswith("all_signals.py") for f in changed) and "trading_view/all.pine" not in changed \
            and not re.search(r"Pine|TradingView|all\.pine", text + record_section(acc, 1) + record_section(acc, 6)):
        fails.append("改了 Python 信号判据但 trading_view/all.pine 没改, 清单与交付记录都没写 Pine 同步没有（同步了写进清单, 不涉及写为什么）")
    pages = [f for f in changed_files(wt, added=True) if re.match(r"app/web/templates/[^_/][^/]*\.html$", f)]
    if pages and not list(Path(acc).parent.glob("*mockup.html")):
        fails.append("新增页面模板 " + ", ".join(pages) + ", specs/ 下没有效果页（先用效果 HTML 与用户确认, 存成 <日期-需求短名>-mockup.html）")
    if "app/db_init.py" in changed and SCHEMA_DDL.search(file_diff(wt, "app/db_init.py")) \
            and not ("待上线" in text and re.search(r"线上|(?<!待)上线", text)):
        fails.append("改了建库表结构, 清单没写线上怎么改与表结构一致性测试的「待上线」登记及何时撤掉（见 app/AGENTS.md 的 schema 变更）")
    if any(f.startswith("app/core_service/") or (f.startswith("app/") and re.search(r"api[^/]*\.py$", f)) for f in changed) and "本次不涉及" in record_section(acc, 2):
        fails.append("改动碰了券商或外部接口, 交付记录第 2 段却写「本次不涉及」（写查证的假设、真实行为与证据）")
    return fails


def money_hints(text, wt):
    if not money_path_yes(wt):
        return []
    return ["提示: 分界判完整, 清单没写到「" + name + "」这类异常（资金路径测试要覆盖它, 清单逐类写判据或写「不涉及" + name + "」）"
            for name, pattern in MONEY_KINDS if not re.search(pattern, text)]


def pine_fails(text, wt):
    if not any(re.search(r"trading_view/.*\.pine", f) for f in changed_files(wt)):
        return []
    compile_pos = text.find("编译通过")
    chart_pos = text.find("图上抽查")
    if compile_pos < 0:
        return ["改动含 Pine 脚本，但清单没有「编译通过」条目"]
    if chart_pos >= 0 and compile_pos > chart_pos:
        return ["「编译通过」排在「图上抽查」之后"]
    return []


def main():
    args = sys.argv[1:]
    if not args:
        print("usage: check_acceptance.py <acceptance.md> [--wt <worktree>]", file=sys.stderr)
        return 2
    acc = args[0]
    wt = args[2] if len(args) >= WT_ARGC and args[1] == "--wt" else None
    try:
        with open(acc, encoding="utf-8") as fh:
            text = fh.read()
    except FileNotFoundError:
        print("ERROR: 清单不存在: " + acc, file=sys.stderr)
        return 2

    lines = text.splitlines()
    fails = [] if re.search(r"^#+\s*负向判据", text, re.MULTILINE) else ["缺「负向判据」节"]
    items = numbered_items(lines)
    fails += item_fails(lines, items) if items else ["没有找到编号判据（形态应为 **N.**）"]
    fails += code_name_fails(lines, items)
    if wt:
        fails += pine_fails(text, wt) + diff_fails(text, acc, wt)

    print("[check-acceptance] " + acc)
    print("[check-acceptance] 判据 " + str(len(items)) + " 条")
    for hint in hints(lines, items) + (money_hints(text, wt) if wt else []):
        print(hint)
    if fails:
        for fail in fails:
            print("FAIL: " + fail)
        return 3
    print("[check-acceptance] 格式要件全过（内容判断仍归人）")
    return 0


if __name__ == "__main__":
    follow_worktree.follow(__file__)
    sys.exit(main())
