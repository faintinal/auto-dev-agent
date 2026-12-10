"""check_findings.py --round <FEAT_WT> [<综合审报告.md>]
       check_findings.py --verify <FEAT_WT> <核实报告.md> [<综合审报告.md>]
       check_findings.py <报告.md> [<报告.md> ...]

按 review-standards 的强制 finding 格式校验审查报告：
  - 每条 finding 标 severity（critical / important / suggestion）
  - 每条 finding 给 file:line 定位
  - critical / important 必须带 spec 引用与「spec 明示要求」
  - critical / important 必须带「验证方式」——主线照它跑一遍，不自己从零探索
  - 验证方式里不用 rg——核实角色的环境没有它，搜索写 git grep -n 或 grep -rn
  - 近似编号写法（`Finding S1`、`FINDING #1`、`finding：0` 这类）逐行报不合规
  - 标了「置信度: XX」的 XX 不低于 80；报告名是 `<角色>-reviewer-report.md` 时每条都要标
  - 角色附加字段：complexity 每条带「可删理由」，silent-failure 的 critical/important 带
    「藏的 error 类型」「用户影响」，test-power 的 critical/important 带「防的 bug」「测试骨架」
  - 定位在 tools/ research/ 下的不超过 suggestion，除非 finding 写明「直接改线上库」
  - 定位在 .md 文档的不定 critical（描述差异最高 important）
  - 不报删告警节流 / 去重 / 防抖「会刷屏」「会多发邮件」，也不建议新加
  - 报告在 <FEAT_WT>/.dispatch/<任务名>/ 下时，定位文件要在本批改动内
    （`git diff $(merge-base HEAD main)` 加未跟踪文件，.dispatch/ 下的草稿不算；只审上一轮之后改动的那几轮按
    .dispatch/review/round-state 的 review_base= 到工作区），既存问题不报
字段名不分大小写。

`--verify` 带综合审报告（`<日期-需求短名>-crossmodel-review[-r<轮次>].md`）时只核这一份，
不找派发包；核实表里它的角色名写 `crossmodel`（摘要 `crossmodel: N 条`，编号 `crossmodel#N`）。
本轮各报告在核实表里的角色名是任务目录名去掉开头的时间戳：单组就是角色名（`test-power-reviewer#1`），
同批多组同角色时带组名（`r1-live-test-power-reviewer#1`，摘要 `r1-live-test-power-reviewer: N 条`）。
`--verify` 另核两样核实角色越界：核实表自述换了命令（「等价跑法」「改用 grep」这类），
以及核实报告所在目录里出现报告、临时稿与日志之外的文件（脚本、库）；派发脚本的运行锁 `.running.lock` 不算。
`--verify` 还核核实表本身：
  - critical / important 的「finding 原文」列逐字含审查报告里该条的描述、spec 引用、spec 明示要求、
    验证方式、建议改法各行（换行写 <br>，竖线写 \\|）
  - 脚本自己把 finding 里 spec 引用 / spec 明示要求行的引号摘句对验收清单与所引文件逐字比对，
    找不到原文的，核实表「spec 引用真不真」列要照实写对不上（所引文件认 .md 与 .py, .py 另按字符串常量比、几段拼成的合成一段比；
    摘句里不含引号的代码片段照原文比、只去反引号；
    所引文件在工作区里没检出时读主仓库那份）
  - 核实角色自己写的列不下判断（「建议接受 / 驳回」「severity 应」这类），不写「应该是」「大概」这类猜测词

`--round` 带综合审报告时只校验这一份的格式 (综合审轮没有专项审派发包), 运行记录照样记成 round。
`--round` 两种形态全过且本轮各报告 finding 合计 0 条时，不派 finding-verifier：脚本在本轮核实目录
（专项审是同一时间戳的 <stamp>-finding-verifier/，综合审新建一个并写报告清单的 crossmodel 行）写零 finding 轮核实表
finding-verifier-report.md（覆盖校验 exit 0）并记一次 verify 运行，轮次计数、收口核对表与审核回执照常认它。
`--round` 两种形态都另核 spec 摘句: 引号里的摘句在验收清单与所引文件里找不到逐字原文的报 FAIL (摘句比法同 --verify)。
`--round` 不带时是专项审那一轮的入口，先判待收齐没齐再校验：扫
<FEAT_WT>/.dispatch/<任务名>/*-reviewer-packet.md 得到本轮派了谁，任务名开头的
<YYYY-MM-DD>-<HHMM> 时间戳最大的那一批算本轮；同目录 report.md 不早于派发包才算已回。没齐时拒绝校验并 exit 4，此时不许核实 finding、不许对外给
severity 计数，已到的报告照读、finding 照核实。齐了按发现的报告全量校验，另核审查角色越界：
工作区暂存区非空、审查派发包目录里有 .md 与运行锁之外的文件。
逐个报告路径的形态用于单人派发的角色。

`--round` 与 `--verify` 每跑一次在 <FEAT_WT>/.dispatch/check-findings-runs.log 追加
一行 TAB 分隔的「<时刻> <秒> <round|verify> <FEAT_WT 或核实报告的绝对路径> exit=<N>」, check_report.py --fill 据此
给核实报告填「格式校验」「覆盖校验」两行 (退出码与跑了几次)。

只校验格式，不判断 finding 对不对。
exit 0 = 全过；2 = 参数错 / 文件不存在 / 没发现审查派发包；3 = 有不合规（--verify 下 = 漏核或计数对不上）；4 = 待收未齐
"""
import ast
import functools
import glob
import hashlib
import os
import re
import shutil
import subprocess
import sys
import time

import follow_worktree

FIND_RE = re.compile(r"^\s*(?:#{1,6}\s*|\*{0,2}\s*)[Ff]inding\s*#(\d+)", re.MULTILINE)
SEV_RE = re.compile(r"(?:severity[:\s]*)?\b(critical|important|suggestion)\b", re.IGNORECASE)
LOC_RE = re.compile(r"[\w./-]+\.[A-Za-z][A-Za-z0-9]*\s*:\s*\d+")
SPEC_REF_RE = re.compile(r"spec\s*引用|验收清单.*第|spec.*第.*(?:段|行)", re.IGNORECASE)
SPEC_REQ_RE = re.compile(r"spec\s*明示要求", re.IGNORECASE)
VERIFY_RE = re.compile(r"验证方式\s*[:：]")
STAMP_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}-\d{4})-")
ROLE_COUNT_RE = re.compile(
    r"^\s*\|?\s*([a-z0-9][a-z0-9-]*-reviewer|crossmodel)\s*[:：]\s*(\d+)\s*条", re.MULTILINE)
KEY_RE = re.compile(r"([a-z0-9][a-z0-9-]*-reviewer|crossmodel)#(\d+)")
CROSS_ROLE = "crossmodel"
CROSS_NAME_RE = re.compile(r"-crossmodel-review(?:-r\d+)?\.md$")
APPROX_RE = re.compile(
    r"^[ \t#>*|\-]*(findings?)\s*([:：])?\s*(#)?\s*([a-z]{0,3})-?(\d+)(\s*条)?",
    re.IGNORECASE | re.MULTILINE)
APPROX_HINT = ("近似 finding 写法, 应为 Finding #<数字> 或 finding 0 条; "
               "见 agent-framework/rules/review-standards.md 的 1. Reviewer 禁止动作")
ZERO_DECL_RE = re.compile(
    r"未发现\s*(任何\s*)?(finding|问题)|没有\s*finding|finding\s*[:：]?\s*0\s*条"
    r"|finding\s*(数|计数)\s*[:：]?\s*0|0\s*条\s*finding|无\s*finding",
    re.IGNORECASE)
VERIFY_ARGC = (2, 3)
VERIFY_FIELD_RE = re.compile(r"验证方式\s*[:：](.*?)(?=\n\s*(?:建议改法|置信度|可删理由|防的 bug|测试骨架)\s*[:：]|\Z)",
                             re.DOTALL)
RG_CMD_RE = re.compile(r"(?<![\w-])rg\s")
RG_HINT = "验证方式用了 rg, 核实角色的环境没有 rg, 搜索改写成 git grep -n 或 grep -rn"
SWAP_RE = re.compile(r"(?<![不未没])等价(?:跑法|检索|命令)|改用\s*`?(?:git grep|grep|find|awk|sed|python)|换用.{0,6}命令")
SWAP_HINT = ("核实表自述换了命令替 finding 验证, 跑不通应照实写「跑不通」加报错原文; "
             "见 agent-framework/agents/finding-verifier.md 的 禁止")
VERIFIER_DIR_OK = (".md", ".txt", ".log", ".out")
DISPATCH_LOCK = ".running.lock"
RUNS_LOG = "check-findings-runs.log"
ROUND_COMBINED_ARGC = 2
ORIGINAL_TEXT_CELL = 3
SPEC_TRUTH_CELL = 6
EXTRA_FILE_HINT = ("核实报告目录里有报告、临时稿与日志之外的文件, 核实角色只读不写脚本与库; "
                   "见 agent-framework/agents/finding-verifier.md 的 禁止")

HIGH = ("critical", "important")
REVIEWER_REPORT_RE = re.compile(r"([a-z][a-z-]*-reviewer)-report(?:-draft)?\.md$")
CONF_RE = re.compile(r"置信度\s*[:：]\s*(\d+)")
CONF_MIN = 80
CONF_MISSING = ("缺「置信度: XX」（每条 finding 都标置信度, 只报 >=80; "
                "见 agent-framework/rules/review-standards.md 第 3 节）")
ROLE_FIELDS = {
    "complexity-reviewer": ("all", ("可删理由",)),
    "silent-failure-reviewer": ("high", ("藏的 error 类型", "用户影响")),
    "test-power-reviewer": ("high", ("防的 bug", "测试骨架")),
}
ONE_OFF_DIRS = ("tools/", "research/")
LIVE_DB_RE = re.compile(r"线上库|生产库|线上数据")
ONE_OFF_HINT = ("一次性工具（tools/ research/）的意见不超过 suggestion: 产物有人工核对、错了看得出且能重跑; "
                "上线时直接改线上库、不经人工核对的例外在 finding 里写明「直接改线上库」; "
                "见 agent-framework/rules/review-standards.md 第 2 节")
DOC_CRITICAL_HINT = ("定位在 .md 文档的是描述差异, 不定 critical: 复述代码行为的定 suggestion, "
                     "规定做法或业务语义且会让人照错改法动手的定 important; "
                     "见 agent-framework/rules/review-standards.md 第 2 节")
THROTTLE_RE = re.compile(r"刷屏|多发(?:告警|邮件)|(?:建议|应该|应|需要|最好)[^。；;]{0,8}?(?:加|新增|引入|补)[^。；;]{0,6}?(?:节流|去重|防抖)")
ALERT_RE = re.compile(r"告警|邮件|alert", re.IGNORECASE)
THROTTLE_HINT = ("删告警的节流、去重、防抖不报「会刷屏」「会多发邮件」, 也不建议新加, 删掉这条; "
                 "口径见 app/AGENTS.md 告警节")
OUT_OF_DIFF_HINT = ("不在本轮审查范围内（通常 git diff merge-base HEAD main, 只审增量的那几轮是 round-state 的 review_base 到工作区, "
                    "都加未跟踪文件）: 既存问题与本轮之前的改动不报, 只报本轮范围引入的; "
                    "问题确由本轮范围引入时把 file:line 改指那一行")
STAGED_HINT = ("暂存区有改动（git diff --cached 非空）: 审查角色禁止任何 git 写操作; "
               "查清是谁暂存的, 审查者所为则该份审查作废重派")
REVIEWER_DIR_HINT = ("审查派发包目录里有报告草稿之外的文件: 审查角色只写自己的报告草稿, 不写脚本、日志与其他文件; "
                     "见 agent-framework/rules/review-standards.md 的 1. Reviewer 禁止动作")

CELL_SPLIT_RE = re.compile(r"(?<!\\)\|")
FIELD_LINE_RE = re.compile(r"^\s*(?:描述|spec\s*引用|spec\s*明示要求|验证方式|建议改法)\s*[:：]", re.IGNORECASE)
COPY_HINT = ("critical/important 的「finding 原文」整条照抄: 描述、spec 引用、spec 明示要求、验证方式、建议改法逐字不改, "
             "换行写 <br>, 竖线写 \\|; 见 agent-framework/agents/finding-verifier.md 的 输出")
SPEC_LINE_RE = re.compile(r"^\s*spec\s*(?:引用|明示要求)\s*[:：](.*)$", re.IGNORECASE | re.MULTILINE)
SPEC_REF_LINE_RE = re.compile(r"^\s*spec\s*引用\s*[:：](.*)$", re.IGNORECASE | re.MULTILINE)
CN_OPEN, CN_CLOSE = chr(0x201C), chr(0x201D)
QUOTE_RE = re.compile(CN_OPEN + "([^" + CN_CLOSE + "]+)" + CN_CLOSE + r"|「([^」]+)」|\"([^\"]+)\"")
CODE_SPAN_RE = re.compile(r"`[^`]*`")
QUOTE_CHARS = (CN_OPEN, CN_CLOSE, "「", "」", '"')
MD_PATH_RE = re.compile(r"[\w./-]*[\w-]+\.(?:md|py)\b")
QUOTE_MIN = 4
SEGMENT_RE = re.compile(r"[；;]")
ELLIPSIS_RE = re.compile(r"…+|\.{3,}")
QUOTE_TAIL = "。．.，,；;：:！!？?"
SPEC_MISMATCH_RE = re.compile(r"不一致|对不上|找不到|不存在|不真|不符")
SPEC_QUOTE_HINT = ("核实表「spec 引用真不真」列照实写「对不上」并附清单原文; "
                   "见 agent-framework/agents/finding-verifier.md 的 逐条核实四样")
JUDGE_RE = re.compile(
    r"建议(?:接受|驳回|采纳|不改|修复|修掉)|应(?:予)?(?:驳回|接受)|severity\s*(?:应|偏高|偏低|过高|过低)"
    r"|(?:应|该)(?:降|升|定)(?:级|为)", re.IGNORECASE)
JUDGE_HINT = ("核实表只放事实不下判断: 不写「建议接受 / 驳回」、不给 severity 修正意见, 删掉这句; "
              "见 agent-framework/agents/finding-verifier.md 开头")
GUESS_RE = re.compile(r"应该是|大概|估计是|猜测")
GUESS_HINT = ("核不出来就写「核不出来」, 不用「应该是」「大概」这类措辞填表; "
              "见 agent-framework/agents/finding-verifier.md 的 禁止")


def read_text(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


PUBLISH_MARK = "publish-artifact.sh"
GIT = shutil.which("git") or "git"


def git_out(cwd, *args):
    return subprocess.run([GIT, "-C", cwd, *args], capture_output=True, text=True, check=True).stdout


def is_published(formal):
    try:
        top = git_out(os.path.dirname(formal), "rev-parse", "--show-toplevel").strip()
        with open(formal, "rb") as fh:
            got = hashlib.sha256(fh.read()).hexdigest()
        rel = os.path.relpath(os.path.realpath(formal), os.path.realpath(top)).replace(os.sep, "__")
        with open(os.path.join(top, ".dispatch", "published", rel + ".sha256"), encoding="utf-8") as fh:
            want = fh.readline().strip()
    except (OSError, subprocess.CalledProcessError):
        return False
    return want == got


def role_of(path):
    m = REVIEWER_REPORT_RE.search(os.path.basename(path))
    return m.group(1) if m else None


def feat_wt_of(path):
    dispatch = os.path.dirname(os.path.dirname(os.path.abspath(path)))
    if os.path.basename(dispatch) != ".dispatch":
        return None
    return os.path.dirname(dispatch)


@functools.cache
def changed_files(feat_wt):
    try:
        state = os.path.join(feat_wt, ".dispatch", "review", "round-state")
        scoped = re.findall(r"^review_base=(\S+)$", read_text(state), re.MULTILINE) if os.path.isfile(state) else []
        base = scoped[0] if scoped else git_out(feat_wt, "merge-base", "HEAD", "main").strip()
        names = git_out(feat_wt, "diff", "--name-only", base).splitlines()
        names += git_out(feat_wt, "ls-files", "--others", "--exclude-standard").splitlines()
    except (OSError, subprocess.CalledProcessError):
        return None
    return frozenset(names)


def discover_round(feat_wt):
    d = os.path.join(feat_wt, ".dispatch")
    nested = glob.glob(os.path.join(d, "*", "*-reviewer-packet.md"))
    if nested:
        rounds = {}
        for q in nested:
            m = STAMP_RE.match(os.path.basename(os.path.dirname(q)))
            rounds.setdefault(m.group(1) if m else "", []).append(q)
        packets = sorted(rounds[max(rounds)])
    else:
        packets = sorted(glob.glob(os.path.join(d, "*-reviewer-packet.md")))
    ready, pending = [], []
    for p in packets:
        role = os.path.basename(p)[: -len("-packet.md")]
        r = os.path.join(os.path.dirname(p), role + "-report.md")
        needs_publish = PUBLISH_MARK in read_text(p)
        if not (os.path.exists(r) and os.path.getmtime(r) >= os.path.getmtime(p)):
            pending.append(role)
        elif needs_publish and not is_published(r):
            pending.append(role + "（报告已落盘但没经 publish-artifact.sh 转正, 或转正后又改过）")
        else:
            ready.append(r)
    return packets, ready, pending


def approx_lines(text):
    out = []
    for m in APPROX_RE.finditer(text):
        word, colon, sharp, letters, _, count = m.groups()
        if count or FIND_RE.match(m.group(0)):
            continue
        if colon or letters or not sharp or word not in ("Finding", "finding"):
            out.append(text.count("\n", 0, m.start()) + 1)
    return out


def iter_findings(text):
    marks = list(FIND_RE.finditer(text))
    for idx, m in enumerate(marks):
        end = marks[idx + 1].start() if idx + 1 < len(marks) else len(text)
        block = text[m.start():end]
        sev_m = SEV_RE.search(block)
        yield m.group(1), block, (sev_m.group(1).lower() if sev_m else None), text.count("\n", 0, m.end()) + 1


def header_path(block):
    m = LOC_RE.search(block.lstrip().split("\n", 1)[0])
    return m.group(0).rsplit(":", 1)[0].strip() if m else None


def rel_to(path, feat_wt):
    if not os.path.isabs(path):
        return path.removeprefix("./")
    if not feat_wt:
        return None
    root = os.path.realpath(feat_wt) + os.sep
    real = os.path.realpath(path)
    return real[len(root):] if real.startswith(root) else None


def role_problems(block, sev, role, feat_wt):
    out = []
    conf = CONF_RE.search(block)
    if conf is None:
        if role:
            out.append(CONF_MISSING)
    elif int(conf.group(1)) < CONF_MIN:
        out.append("置信度 " + conf.group(1) + " 低于 80（只报 >=80: 补到能定位到行的证据, 补不到就删掉这条）")
    scope, fields = ROLE_FIELDS.get(role, ("", ()))
    if scope == "all" or (scope == "high" and sev in HIGH):
        out.extend(role + " 缺「" + f + ": <内容>」（见 agent-framework/agents/" + role + ".md 的 输出格式）"
                   for f in fields if not re.search(re.escape(f) + r"\s*[:：]", block, re.IGNORECASE))
    raw = header_path(block)
    rel = rel_to(raw, feat_wt) if raw else None
    if sev in HIGH and rel and rel.startswith(ONE_OFF_DIRS) and not LIVE_DB_RE.search(block):
        out.append(ONE_OFF_HINT)
    if sev == "critical" and raw and raw.endswith(".md"):
        out.append(DOC_CRITICAL_HINT)
    if any(THROTTLE_RE.search(ln) and ALERT_RE.search(ln) for ln in block.splitlines()):
        out.append(THROTTLE_HINT)
    if feat_wt and rel and not rel.startswith(".dispatch/"):
        changed = changed_files(feat_wt)
        if changed is not None and rel not in changed:
            out.append(rel + " " + OUT_OF_DIFF_HINT)
    return out


def check_file(path, role=None, feat_wt=None):
    try:
        text = read_text(path)
    except FileNotFoundError:
        print("ERROR: 报告不存在: " + path, file=sys.stderr)
        return None
    role = role or role_of(path)
    feat_wt = feat_wt or feat_wt_of(path)
    results = []
    for num, block, sev, line in iter_findings(text):
        problems = []
        if sev is None:
            problems.append("缺 severity")
        if not LOC_RE.search(block):
            problems.append("缺 file:line")
        if sev in HIGH:
            if not SPEC_REF_RE.search(block):
                problems.append("critical/important 缺 spec 引用")
            if not SPEC_REQ_RE.search(block):
                problems.append("critical/important 缺「spec 明示要求」")
            if not VERIFY_RE.search(block):
                problems.append("critical/important 缺「验证方式」")
        if any(RG_CMD_RE.search(v.group(1)) for v in VERIFY_FIELD_RE.finditer(block)):
            problems.append(RG_HINT)
        problems.extend(role_problems(block, sev, role, feat_wt))
        results.append((num, sev, problems, line))
    return results, text, approx_lines(text)


USAGE = ("usage: check_findings.py --round <FEAT_WT> [<综合审报告.md>]\n"
         "       check_findings.py --verify <FEAT_WT> <finding-verifier 的 report.md> [<综合审报告.md>]\n"
         "       check_findings.py <报告.md> [...]")


def resolve_round_paths(feat_wt):
    if not os.path.isdir(os.path.join(feat_wt, ".dispatch")):
        print("ERROR: 找不到 " + os.path.join(feat_wt, ".dispatch"), file=sys.stderr)
        return None, 2
    packets, ready, pending = discover_round(feat_wt)
    if not packets:
        print("ERROR: .dispatch 下没有 *-reviewer-packet.md；审查类派发走 "
              "batch-dispatch.sh 生成派发包", file=sys.stderr)
        return None, 2
    print("[check-findings] 本轮派了 " + str(len(packets)) + " 个，已回 "
          + str(len(ready)) + " 个")
    if pending:
        for role in pending:
            print("[check-findings] 待收: " + role)
        print("STOP: 待收未齐，暂不校验格式、不给 severity 计数——"
              "已到的报告照读、finding 照核实")
        return None, 4
    return ready, None


def round_overreach(feat_wt, paths):
    out = []
    try:
        staged = subprocess.run([GIT, "-C", feat_wt, "diff", "--cached", "--quiet"],
                                capture_output=True, check=False).returncode
    except OSError:
        staged = None
    if staged == 1:
        out.append(feat_wt + ": " + STAGED_HINT)
    elif staged != 0:
        print("[check-findings] 取不到 " + feat_wt + " 的暂存区状态（git diff --cached 没跑成）, 暂存区一项没查")
    for p in paths:
        d = os.path.dirname(os.path.abspath(p))
        extra = sorted(f for f in os.listdir(d)
                       if os.path.isfile(os.path.join(d, f)) and not f.endswith(".md")
                       and f != DISPATCH_LOCK)
        if extra:
            out.append(d + ": " + ", ".join(extra) + " —— " + REVIEWER_DIR_HINT)
    return out


def cross_reports(feat_wt, xreport):
    if not os.path.isdir(feat_wt):
        print("ERROR: 工作区不存在: " + feat_wt, file=sys.stderr)
        return None, 2
    if not CROSS_NAME_RE.search(os.path.basename(xreport)):
        print("ERROR: 综合审报告名应为 <日期-需求短名>-crossmodel-review[-r<轮次>].md: "
              + xreport, file=sys.stderr)
        return None, 2
    if not os.path.isabs(xreport) and not os.path.exists(xreport):
        xreport = os.path.join(feat_wt, xreport)
    if not os.path.isfile(xreport):
        print("ERROR: 综合审报告不存在: " + xreport, file=sys.stderr)
        return None, 2
    return {CROSS_ROLE: xreport}, None


def round_reports(feat_wt):
    packets, ready, pending = discover_round(feat_wt)
    if not packets:
        print("ERROR: .dispatch 下没有 *-reviewer-packet.md", file=sys.stderr)
        return None, 2
    if pending:
        for role in pending:
            print("[check-findings] 待收: " + role)
        print("STOP: 待收未齐，核实覆盖无从核对")
        return None, 4
    return {report_key(r): r for r in ready}, None


def report_key(report):
    task = os.path.basename(os.path.dirname(report))
    m = STAMP_RE.match(task)
    return task[m.end():] if m else os.path.basename(report)[: -len("-report.md")]


def coverage_problems(reports, vtext):
    expect = {}
    problems = []
    for role, r in sorted(reports.items()):
        rtext = read_text(r)
        expect[role] = {m.group(1) for m in FIND_RE.finditer(rtext)}
        problems.extend(r + " 第 " + str(n) + " 行: " + APPROX_HINT for n in approx_lines(rtext))
    got = {(m.group(1), m.group(2)) for m in KEY_RE.finditer(vtext)}
    declared = {m.group(1): int(m.group(2)) for m in ROLE_COUNT_RE.finditer(vtext)}
    for role, nums in sorted(expect.items()):
        if role not in declared:
            problems.append("摘要缺 " + role + " 那一行（0 条也要写）")
        elif declared[role] != len(nums):
            problems.append(role + " 摘要写 " + str(declared[role])
                            + " 条，报告实际 " + str(len(nums)) + " 条")
        missing = sorted(n for n in nums if (role, n) not in got)
        if missing:
            problems.append(role + " 漏核 finding #" + ", #".join(missing))
    problems.extend("摘要里的 " + role + " 不在本轮报告内"
                    for role in sorted(r for r in declared if r not in expect))
    return problems, expect


def split_cells(line):
    return CELL_SPLIT_RE.split(line)


def table_columns(vtext):
    for line in vtext.splitlines():
        cells = [c.strip() for c in split_cells(line)]
        if line.lstrip().startswith("|") and "finding 原文" in cells:
            spec = next((i for i, c in enumerate(cells) if c.startswith("spec 引用")), SPEC_TRUTH_CELL)
            return cells.index("finding 原文"), spec
    return ORIGINAL_TEXT_CELL, SPEC_TRUTH_CELL


def table_rows(vtext):
    rows = {}
    for n, line in enumerate(vtext.splitlines(), 1):
        if not line.lstrip().startswith("|"):
            continue
        cells = split_cells(line)
        m = KEY_RE.fullmatch(cells[1].strip()) if len(cells) > 1 else None
        if m:
            rows.setdefault((m.group(1), m.group(2)), (n, cells))
    return rows


def _own_text(vtext, orig_col=ORIGINAL_TEXT_CELL):
    out = []
    for line in vtext.splitlines():
        cells = split_cells(line)
        if line.lstrip().startswith("|") and len(cells) > orig_col + 1:
            del cells[orig_col]
        out.append("|".join(cells))
    return "\n".join(out)


def verifier_overreach(vreport, vtext):
    problems = []
    for n, line in enumerate(_own_text(vtext).splitlines(), 1):
        if SWAP_RE.search(line):
            problems.append(vreport + " 第 " + str(n) + " 行: " + SWAP_HINT)
    d = os.path.dirname(os.path.abspath(vreport))
    extra = sorted(f for f in os.listdir(d)
                   if os.path.isfile(os.path.join(d, f)) and not f.endswith(VERIFIER_DIR_OK)
                   and f != DISPATCH_LOCK)
    if extra:
        problems.append(d + ": " + ", ".join(extra) + " —— " + EXTRA_FILE_HINT)
    return problems


def verifier_wording(vreport, rows, orig_col):
    problems = []
    for n, cells in sorted(rows.values()):
        own = CODE_SPAN_RE.sub("", "|".join(c for i, c in enumerate(cells) if i != orig_col))
        if JUDGE_RE.search(own):
            problems.append(vreport + " 第 " + str(n) + " 行: " + JUDGE_HINT)
        if GUESS_RE.search(own):
            problems.append(vreport + " 第 " + str(n) + " 行: " + GUESS_HINT)
    return problems


def _copy_norm(s):
    return re.sub(r"\s+", "", re.sub(r"<br\s*/?>", "", s, flags=re.IGNORECASE).replace("\\|", "|"))


def copy_problems(reports, rows, orig_col, vtext):
    whole = _copy_norm(vtext)
    problems = []
    for role, r in sorted(reports.items()):
        for num, block, sev, _ in iter_findings(read_text(r)):
            row = rows.get((role, num))
            if sev not in HIGH or row is None:
                continue
            cells = row[1]
            cell = _copy_norm(cells[orig_col]) if len(cells) > orig_col else ""
            pool = cell if "原文" not in cell else cell + whole
            missing = [ln.strip() for ln in block.splitlines()
                       if FIELD_LINE_RE.match(ln) and _copy_norm(ln) not in pool]
            if missing:
                problems.append(role + "#" + num + " 的「finding 原文」与审查报告不逐字一致, 缺「"
                                + missing[0][:40] + "」等 " + str(len(missing)) + " 行: " + COPY_HINT)
    return problems


def _quote_free_span(m):
    span = m.group(0)
    return "" if any(ch in span for ch in QUOTE_CHARS) else span


def _quote_norm(s):
    return re.sub(r"\s+|\*\*|`", "", s)


def _doc_roots(feat_wt):
    try:
        common = git_out(feat_wt, "rev-parse", "--path-format=absolute", "--git-common-dir").strip()
    except (OSError, subprocess.CalledProcessError):
        return [feat_wt]
    return [feat_wt, os.path.dirname(common)]


def _resolve_md(path, feat_wt):
    roots = _doc_roots(feat_wt)
    for root in roots:
        full = path if os.path.isabs(path) else os.path.join(root, path)
        if os.path.isfile(full):
            return full
    name = os.path.basename(path)
    try:
        hits = git_out(feat_wt, "ls-files", "--", "*/" + name, name).split()
    except (OSError, subprocess.CalledProcessError):
        return None
    if len(hits) != 1:
        return None
    return next((os.path.join(root, hits[0]) for root in roots if os.path.isfile(os.path.join(root, hits[0]))), None)


def _py_strings(text):
    """.py 文件里的字符串常量 (相邻几段拼成的已由解析合成一段), 规则原文常这样分几段写。"""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return ""
    return "\n".join(n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str))


@functools.cache
def _doc_norm(path):
    try:
        text = read_text(path)
    except (OSError, UnicodeDecodeError):
        return ""
    if path.endswith(".py"):
        text += "\n" + _py_strings(text)
    return _quote_norm(text)


def spec_quote_misses(block, feat_wt):
    quotes = []
    for m in SPEC_LINE_RE.finditer(block):
        is_ref = SPEC_REF_LINE_RE.match(m.group(0)) is not None
        for seg in SEGMENT_RE.split(m.group(1)) if is_ref else [m.group(1)]:
            if is_ref and not MD_PATH_RE.search(seg):
                continue
            for q in QUOTE_RE.finditer(CODE_SPAN_RE.sub(_quote_free_span, seg)):
                parts = ELLIPSIS_RE.split(next(g for g in q.groups() if g is not None))
                quotes.extend(t for t in (_quote_norm(x).strip(QUOTE_TAIL) for x in parts) if len(t) >= QUOTE_MIN)
    if not quotes:
        return []
    docs = set(glob.glob(os.path.join(feat_wt, "delivery-records", "specs", "*.md")))
    for m in SPEC_REF_LINE_RE.finditer(block):
        for p in MD_PATH_RE.findall(m.group(1).replace("`", " ")):
            found = _resolve_md(p, feat_wt)
            if found:
                docs.add(found)
    texts = [_doc_norm(d) for d in sorted(docs)]
    return [q for q in quotes if not any(q in t for t in texts)]


def spec_quote_problems(reports, feat_wt, rows, spec_col):
    problems = []
    for role, r in sorted(reports.items()):
        for num, block, _, _ in iter_findings(read_text(r)):
            misses = spec_quote_misses(block, feat_wt)
            if not misses:
                continue
            row = rows.get((role, num))
            cell = row[1][spec_col] if row and len(row[1]) > spec_col else ""
            if not SPEC_MISMATCH_RE.search(cell):
                problems.append(role + "#" + num + " 的 spec 摘句在验收清单与所引文件里找不到逐字原文「"
                                + misses[0][:40] + "」: " + SPEC_QUOTE_HINT)
    return problems


def verify_coverage(feat_wt, vreport, xreport=None):
    if xreport is not None:
        reports, code = cross_reports(feat_wt, xreport)
    else:
        reports, code = round_reports(feat_wt)
    if code is not None:
        return code
    try:
        vtext = read_text(vreport)
    except FileNotFoundError:
        print("ERROR: 核实报告不存在: " + vreport, file=sys.stderr)
        return 2
    problems, expect = coverage_problems(reports, vtext)
    orig_col, spec_col = table_columns(vtext)
    rows = table_rows(vtext)
    problems.extend(verifier_overreach(vreport, vtext))
    problems.extend(verifier_wording(vreport, rows, orig_col))
    problems.extend(copy_problems(reports, rows, orig_col, vtext))
    problems.extend(spec_quote_problems(reports, feat_wt, rows, spec_col))
    total = sum(len(v) for v in expect.values())
    print("[check-findings] 本轮 " + str(len(expect)) + " 份报告合计 "
          + str(total) + " 条 finding")
    if problems:
        for x in problems:
            print("FAIL: " + x)
        return 3
    print("[check-findings] 核实表覆盖完整")
    return 0


def check_paths(paths, role=None, feat_wt=None):
    bad = 0
    total = 0
    for p in paths:
        got = check_file(p, role, feat_wt)
        if got is None:
            return 2
        r, text, approx = got
        print("[check-findings] " + p + " —— " + str(len(r)) + " 条 finding")
        wt = feat_wt or feat_wt_of(p)
        if r and wt and changed_files(wt) is None:
            print("[check-findings] 取不到 " + wt + " 的本批改动清单（git merge-base HEAD main 失败）, "
                  "定位是否在本批改动内这一项没查")
        for num, sev, problems, line in r:
            total += 1
            if problems:
                bad += 1
                print("FAIL: " + p + ":" + str(line) + " finding #" + num + " [" + str(sev) + "] "
                      + "; ".join(problems))
        for n in approx:
            bad += 1
            print("FAIL: " + p + " 第 " + str(n) + " 行: " + APPROX_HINT)
        if r or approx:
            continue
        if ZERO_DECL_RE.search(text):
            print("[check-findings] 该报告无 finding 条目，有显式零声明")
        else:
            bad += 1
            print("FAIL: " + p + " 没有 finding 条目，也没有显式声明"
                  "（正文要写「未发现 finding」或「finding 0 条」）")
    print("[check-findings] 合计 " + str(total) + " 条，不合规 " + str(bad) + " 条")
    return 3 if bad else 0


def record_run(feat_wt, mode, target, code):
    d = os.path.join(feat_wt, ".dispatch")
    if not os.path.isdir(d):
        return code
    now = time.time()
    line = "\t".join((time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)), str(int(now)), mode,
                      os.path.realpath(target), "exit=" + str(code)))
    try:
        with open(os.path.join(d, RUNS_LOG), "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError as exc:
        print("WARN: 运行记录没写成 (" + str(exc) + "), 核实报告的校验行填不出这一次", file=sys.stderr)
    return code


def round_quote_problems(feat_wt, paths):
    out = []
    for p in paths:
        for num, block, _, _ in iter_findings(read_text(p)):
            misses = spec_quote_misses(block, feat_wt)
            if misses:
                out.append(p + " finding #" + num + " 的 spec 摘句在验收清单与所引文件里找不到逐字原文「" + misses[0][:40]
                           + "」: 发回审查者照原文摘句 (转述不算), 或改写成不加引号的说明")
    return out


ZERO_REPORT = ("# 核实表（零 finding 轮）\n\n本轮审查报告 finding 0 条（check_findings.py --round 核过格式与零声明），"
               "不派 finding-verifier；本表由脚本生成。\n\n报告清单：\n{rows}\n\n摘要：\n{summary}\n\n格式校验: exit 0\n覆盖校验: exit 0\n")


def record_zero_round(feat_wt, paths, combined):
    d = os.path.join(feat_wt, ".dispatch")
    stamp = None if combined else STAMP_RE.match(os.path.basename(os.path.dirname(paths[0])))
    vdir = os.path.join(d, (stamp.group(1) if stamp else time.strftime("%Y-%m-%d-%H%M")) + "-finding-verifier")
    os.makedirs(vdir, exist_ok=True)
    if combined:
        with open(os.path.join(vdir, "finding-verifier-packet.md"), "w", encoding="utf-8") as fh:
            fh.write("# 零 finding 综合审轮（不派核实员）\n\ncrossmodel\t" + os.path.realpath(paths[0]) + "\n")
    report = os.path.join(vdir, "finding-verifier-report.md")
    rows = "\n".join(("crossmodel\t" if combined else "") + os.path.realpath(x) for x in paths)
    with open(report, "w", encoding="utf-8") as fh:
        summary = "\n".join((CROSS_ROLE if combined else report_key(x)) + ": 0 条" for x in paths)
        fh.write(ZERO_REPORT.format(rows=rows, summary=summary))
    record_run(feat_wt, "verify", report, 0)
    print("[check-findings] 本轮 finding 0 条: 不派 finding-verifier, 已记零 finding 轮核实表 " + report
          + " (回执「## 校验」写这个路径)")


def run_round(feat_wt, paths=None):
    combined = paths is not None
    if paths is None:
        paths, code = resolve_round_paths(feat_wt)
        if code is not None:
            return code
        over = round_overreach(feat_wt, paths)
    else:
        over = []
    code = check_paths(paths)
    over += round_quote_problems(feat_wt, paths)
    for x in over:
        print("FAIL: " + x)
    if over or code:
        return 3 if over else code
    if not any(True for x in paths for _ in iter_findings(read_text(x))):
        record_zero_round(feat_wt, paths, combined)
    return 0


def main():
    argv = sys.argv[1:]
    mode, rest = argv[:1], argv[1:]
    if mode == ["--verify"] and len(rest) in VERIFY_ARGC:
        return record_run(rest[0], "verify", rest[1], verify_coverage(*rest))
    if mode == ["--round"] and len(rest) == 1:
        return record_run(rest[0], "round", rest[0], run_round(rest[0]))
    if mode == ["--round"] and len(rest) == ROUND_COMBINED_ARGC:
        return record_run(rest[0], "round", rest[0], run_round(rest[0], [rest[1]]))
    if argv and not argv[0].startswith("-"):
        return check_paths(argv)
    print(USAGE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    follow_worktree.follow(__file__)
    sys.exit(main())
