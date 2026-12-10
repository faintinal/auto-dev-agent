"""check_report.py <正式路径> [<内容文件>]
       check_report.py --fill <正式路径> <草稿>

按正式路径识别报告角色，查该角色报告的必填节与禁用措辞；publish-artifact.sh 转正前传草稿作内容文件，
缺省读正式路径。路径形态 <FEAT_WT>/.dispatch/<时间>-[<组名>-]<角色>/<角色>[-<后缀>]-report.md，
识别不出角色的不查。
--fill: publish-artifact.sh 转正前先调, 把草稿里的机械字段填成实际值 (每次整段重写, 角色不手抄也不手改), 别的角色不动:
  coder               末尾「## 脚本填的事实」节 (没有就补在末尾): 工作区未暂存改动与未跟踪文件里属于派发包「改哪里」
                      「测试文件」的改动文件、派发包列了没改的文件、对这些改动文件当场跑 lint-gate.sh --files 与
                      standards-gate.sh --files 的 exit 与归档日志、派发包生成 (返工时为上一轮报告转正) 以来 <wt>/.dispatch/mutations/*-mutations.results
                      里被变异文件或目标测试属于本组文件的 MUT= 行与汇总行
  finding-verifier    首部「格式校验: exit N（共跑 M 次）」「覆盖校验: exit N（共跑 M 次）」两行 (没有就补在首部摘要末尾):
                      取 <wt>/.dispatch/check-findings-runs.log 里派发包生成以来 --round <FEAT_WT> 与 --verify <本报告或草稿> 的记录
  exit 0 = 已填或不是这两个角色; 2 = 推不出 FEAT_WT / 读不了草稿 / coder 派发包读不到
必填节与禁用措辞, 每条 FAIL 写明违规在哪一行、该怎么改：
  *-reviewer          finding 格式与角色附加字段，判据同 check_findings.py
  coder               全部任务类型不宣称「全绿」「测试通过」「验收通过」;
                      派发包「任务类型: A / B」时另查: 「改哪里」有以 app/ 路径开头的行时有走的路（TDD 写红在哪一步,
                      或 --fill 填进的 MUT= 清单行与 MUTATIONS= 汇总行）、A 写「第 N 条」、
                      B 在派发包给了 finding 编号（F1、#1）时写修掉的编号、
                      「机制坐标」节且每个「关键行: <路径>:<行号>  <原文>」与工作区那一行逐字一致;
                      全部任务类型都写且只写一行「绕过自检：<结论>」(行首、全角冒号, 代码块与「脚本填的事实」节里的不算),
                      回执填事实时按这一行逐组照抄;
                      coder 报告 (不分任务类型) 写且只写一行「必读自检：已读完」(行首、全角冒号, 代码块与「脚本填的事实」节里的不算):
                      派发包「开工第一步必读」全部读完才写, 冒号后写成别的 (没读完、只统计字数、只核了相关行) 或缺这一行都报, 读完再改、再转正;
                      派发包「改哪里」涉及 app/web/templates、app/web/static 或 web-preview 时写明是否启动服务、用了浏览器
  bug-investigator    四节: ## 根因 / ## 关键证据 / ## 复现步骤 / ## 不确定的地方
  decision-auditor    首行「## 关键决策 N 条」, 或首行是 0 条固定句、其后逐条列复核过的决策 (只有那一句不算); N 条时每条五字段齐、
                      末尾「共 N 条重要决策」与首行一致, 业务问题 / 可选方案 / 主线选择 / 选择理由
                      四行用业务语言, 不出现下划线名、驼峰名、带括号的函数名、.py 文件名
  external-checker    三节: ## 验证通过 / ## 验证不通过 / ## 需用户判断, 每条 `- ` 行按节带齐 | 分隔字段
  usage-enumerator    首部摘要「<量>: <n> 处」+「盲区文件: <n> 个」+「搜过未命中: <n> 条」, 盲区清单节,
                      摘要里每个量在正文有标题加表, 「搜过但没命中」节, 不写「等等」「其余类似」
                      「应该没有别的了」「应该改」「单位不同」
禁用措辞只看正文, 反引号与代码块里的不算。
exit 0 = 通过或识别不出角色；2 = 参数错 / 文件读不了；3 = 有不合规
"""
import glob
import os
import re
import shutil
import subprocess
import sys

import check_findings
import follow_worktree

ARGC = (2, 3)
FILL_ARGC = 4
RUN_FIELDS = 5
GIT = shutil.which("git") or "git"
BASH = shutil.which("bash") or "/bin/bash"
SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
FACTS_TITLE = "脚本填的事实"
LIST_PATH_RE = re.compile(
    r"^\s*(?:[-*]\s+|\d+\.\s+)?`?([\w./-]*\.?(?:[\w-]+\.)+(?:py|html|css|js|sql|sh|md|toml|ini|yaml|yml|json|conf|example|pine|txt|cfg)\b)",
    re.MULTILINE)
PATH_RE = re.compile(
    r"/\.dispatch/\d{4}-\d{2}-\d{2}-\d{4}-(?:[a-z0-9-]+-)?(?P<role>[a-z]+(?:-[a-z]+)*)"
    r"/(?P=role)(?:-[a-z0-9]+)*-report\.md$")
SINGLE_ROLES = ("coder", "bug-investigator", "decision-auditor", "external-checker",
                "usage-enumerator", "finding-verifier")
FENCE_RE = re.compile(r"^\s*(```|~~~)")
CODE_SPAN_RE = re.compile(r"`[^`]*`")
HEADING_RE = re.compile(r"^#{1,6}\s*(.*?)\s*$")

TASK_TYPE_RE = re.compile(r"^[-*\s]*任务类型\s*[:：]\s*(\S.*)$", re.MULTILINE)
CHANGE_SECTION_RE = re.compile(r"^##\s*改哪里\s*$(.*?)(?=^##\s|\Z)", re.MULTILINE | re.DOTALL)
PAGE_PATH_RE = re.compile(r"app/web/(?:templates|static)|web-preview")
APP_LINE_RE = re.compile(r"^\s*(?:[-*]\s*)?`?(?:\S*/)?app/\S+", re.MULTILINE)
CLAIM_RE = re.compile(r"全绿|测试通过|验收通过")
NEGATION = "不未没非无"
CLAIM_HINT = "不宣称「全绿」「测试通过」「验收通过」, 测试照实写输出行与数字（如 39 passed）, 删掉这句"
RED_RE = re.compile(r"RED|红")
MUT_LINE_RE = re.compile(r"MUT=\d+\s.*RESULT=")
MUT_SUM_RE = re.compile(r"MUTATIONS=\d+\s+RED=\d+")
ROUTE_HINT = ("缺走的哪条路: 走 TDD 写红在哪一步（例「RED: 新用例首跑 3 failed, 缺 X」）; "
              "走变异补救的跑 mutation-check.sh, MUT= 清单行与 MUTATIONS= 汇总行由转正时填进「脚本填的事实」节, 不手抄")
ITEM_NO_RE = re.compile(r"第\s*\d+(?:\s*[-~、,，/至到]\s*\d+)*\s*条")
FINDING_NO_RE = re.compile(r"(?<![A-Za-z0-9])F\d+(?![0-9])|#\d+|finding\s*\d+", re.IGNORECASE)
MODE_A_HINT = "模式 A 返回写已实现的清单条目（例「第 3-5 条实现完成」）; 改动文件由转正时填进「脚本填的事实」节"
MODE_B_HINT = "模式 B 返回写修掉的 finding 编号（例「修了 F1 / F3」）; 改动文件由转正时填进「脚本填的事实」节"
BYPASS_LINE_RE = re.compile(r"^绕过自检：[ \t]*(\S.*?)\s*$", re.MULTILINE)
BYPASS_HINT = ("绕过自检结论写且只写一行, 行首「绕过自检：」(全角冒号) 后接结论, 回执按这一行逐组照抄: "
               "逐处看过为消掉报出而改的地方后写「没有用等价写法绕过检查」, "
               "或列出用了的位置与原因")
READ_LINE_RE = re.compile(r"^必读自检：[ \t]*(\S.*?)\s*$", re.MULTILINE)
READ_DONE = "已读完"
READ_HINT = ("必读自检写且只写一行「必读自检：已读完」(行首、全角冒号): 派发包「开工第一步必读」全部读完再写这一行, "
             "没读完的先读完、按读到的规范复核改动后再转正")
COORD_RE = re.compile(r"机制坐标")
COORD_HINT = ("缺「机制坐标」节: 本次引入或改变行为的每个准入业务机制各写 机制 / 关键行 / 守它的测试 三行, "
              "没有适用对象写「不适用」")
KEY_LINE_RE = re.compile(r"^\s*关键行\s*[:：]\s*(.*)$", re.MULTILINE)
KEY_LOC_RE = re.compile(r"^(\S+?):(\d+(?:-\d+)?(?:\s*/\s*:\d+(?:-\d+)?)*)\s+(.*)$")
KEY_PARTS_RE = re.compile(r"`\s*/\s*`")
KEY_FORMAT_HINT = "关键行写成「关键行: <相对 FEAT_WT 的路径>:<行号>  <那一行原文, 逐字>」"
SERVE_HINT = ("页面任务写明本轮是否启动服务、用了浏览器: 用过的列服务、端口与是否已停, 没用写未启动, "
              "核不了写未知交主线; 见 agent-framework/rules/frontend-standards.md")

BUG_SECTIONS = ("根因", "关键证据", "复现步骤", "不确定的地方")
AUDIT_HEAD_RE = re.compile(r"^##\s*关键决策\s*(\d+)\s*条\s*$")
AUDIT_ZERO = "0 关键决策 —— 所有 finding 已由主线按规则自决，无需用户复核。可继续下一步。"
AUDIT_FIELDS = ("业务问题", "可选方案", "主线选择", "原则编号", "选择理由")
AUDIT_PLAIN_FIELDS = ("业务问题", "可选方案", "主线选择", "选择理由")
AUDIT_TOTAL_RE = re.compile(r"共\s*(\d+)\s*条重要决策")
CODE_NAME_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:[A-Za-z]+_[A-Za-z0-9_]+|[A-Za-z0-9_]+\.py(?![A-Za-z0-9_])"
    r"|[a-z]+[A-Z][A-Za-z0-9]*|[A-Za-z_][A-Za-z0-9_]*\(\))")
AUDIT_FORMAT = "见 agent-framework/rules/decision-audit.md 第 3 节"
EXT_SECTIONS = {
    "验证通过": ("假设", "实测", "证据"),
    "验证不通过": ("假设", "实测", "spec 假设", "证据"),
    "需用户判断": ("事项", "为什么归用户"),
}
EXT_HINT = "见 agent-framework/agents/external-checker.md 的 返回"
NONE_ITEM_RE = re.compile(r"^\s*-\s*(无|没有|暂无)\s*[。.]?\s*$")
USAGE_COUNT_RE = re.compile(r"^\s*(?:\d+\s+)?(\S.*?)\s*[:：]\s*\d+\s*处\s*$")
BLIND_LINE_RE = re.compile(r"^\s*盲区文件\s*[:：]\s*\d+\s*个\s*$", re.MULTILINE)
MISS_LINE_RE = re.compile(r"^\s*搜过未命中\s*[:：]\s*\d+\s*条\s*$", re.MULTILINE)
USAGE_BANNED_RE = re.compile(r"等等|其余类似|应该没有别的了|应该改|单位不同")
USAGE_HINT = "见 agent-framework/agents/usage-enumerator.md 的 输出 与 禁止"


def read_text(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def role_of(formal):
    m = PATH_RE.search(os.path.abspath(formal))
    if not m:
        return None
    role = m.group("role")
    return role if role in SINGLE_ROLES or role.endswith("-reviewer") else None


def prose_lines(text):
    out, fenced = [], False
    for n, line in enumerate(text.splitlines(), 1):
        if FENCE_RE.match(line):
            fenced = not fenced
            continue
        if not fenced:
            out.append((n, CODE_SPAN_RE.sub("", line)))
    return out


def headings(text):
    return [(n, m.group(1)) for n, line in prose_lines(text)
            for m in [HEADING_RE.match(line)] if m]


def section(text, title):
    lines = text.splitlines()
    for i, line in enumerate(lines):
        m = re.match(r"^(#{1,6})\s*(.*?)\s*$", line)
        if m and title in m.group(2):
            level = len(m.group(1))
            body = []
            for nxt in lines[i + 1:]:
                h = re.match(r"^(#{1,6})\s", nxt)
                if h and len(h.group(1)) <= level:
                    break
                body.append(nxt)
            return "\n".join(body)
    return None


def coder_task(formal):
    packet = os.path.join(os.path.dirname(os.path.abspath(formal)), "coder-packet.md")
    try:
        ptext = read_text(packet)
    except OSError:
        return None, False, False, False
    m = TASK_TYPE_RE.search(ptext)
    kind = m.group(1).strip()[:1].upper() if m else None
    change = CHANGE_SECTION_RE.search(ptext)
    where = change.group(1) if change else ""
    return kind, bool(PAGE_PATH_RE.search(where)), bool(APP_LINE_RE.search(where)), bool(FINDING_NO_RE.search(ptext))


def key_line_problems(text, feat_wt):
    out = []
    for m in KEY_LINE_RE.finditer(text):
        n = text.count("\n", 0, m.start()) + 1
        loc = KEY_LOC_RE.match(m.group(1).strip())
        if not loc:
            out.append((n, KEY_FORMAT_HINT))
            continue
        path, spec, quoted = loc.groups()
        quoted = quoted.strip()
        if len(quoted) > 1 and quoted.startswith("`") and quoted.endswith("`"):
            quoted = quoted[1:-1]
        parts = [x.strip() for x in KEY_PARTS_RE.split(quoted)]
        full = path if os.path.isabs(path) else os.path.join(feat_wt or "", path)
        try:
            src = read_text(full).splitlines()
        except (OSError, UnicodeDecodeError):
            out.append((n, "关键行的文件读不到: " + full + "（路径写相对 FEAT_WT 的路径）"))
            continue
        nums = []
        for part in re.findall(r"(\d+)(?:-(\d+))?", spec):
            lo = int(part[0])
            nums.extend(range(lo, int(part[1] or lo) + 1))
        got = [src[k - 1].strip() for k in nums if 0 < k <= len(src)]
        if not all(x in got for x in parts) and quoted.strip() != " ".join(got):
            out.append((n, "关键行原文与 " + path + ":" + spec + " 不逐字一致（工作区那一行是「"
                        + (got[0][:60] if got else "<超出文件行数>") + "」）, 照工作区当前那一行逐字抄"))
    return out


def check_coder(text, formal, feat_wt):
    out = [(n, CLAIM_HINT) for n, line in prose_lines(text)
           if any(not set(line[max(0, m.start() - 4):m.start()]) & set(NEGATION) for m in CLAIM_RE.finditer(line))]
    kind, page, business, packet_ids = coder_task(formal)
    if kind is None:
        print("[check-report] 同目录 coder-packet.md 缺或没有「任务类型:」行, 只查宣称措辞与页面一项")
    if kind in ("A", "B"):
        own = put_facts_section(text, [])
        if business and not (RED_RE.search(own) or (MUT_LINE_RE.search(text) and MUT_SUM_RE.search(text))):
            out.append((1, ROUTE_HINT))
        if kind == "A" and not ITEM_NO_RE.search(text):
            out.append((1, MODE_A_HINT))
        elif kind == "B" and packet_ids and not FINDING_NO_RE.search(text):
            out.append((1, MODE_B_HINT))
        coord = section(text, "机制坐标")
        no_coord = not COORD_RE.search(text) if coord is None else (
            not KEY_LINE_RE.search(coord) and "不适用" not in coord)
        if no_coord:
            out.append((1, COORD_HINT))
        out.extend(key_line_problems(text, feat_wt))
    if page and not any("服务" in line and "浏览器" in line for _, line in prose_lines(text)):
        out.append((1, SERVE_HINT))
    if len(bypass_lines(text)) != 1:
        out.append((1, BYPASS_HINT))
    read = marked_lines(text, READ_LINE_RE)
    if read != [READ_DONE]:
        got = "冒号后写的是「" + read[0] + "」" if len(read) == 1 else "现有 " + str(len(read)) + " 行"
        out.append((1, READ_HINT + " (" + got + ")"))
    return out


def marked_lines(text, pattern):
    own = put_facts_section(text, [])
    return [m.group(1) for n, line in prose_lines(own) for m in [pattern.match(line)] if m]


def bypass_lines(text):
    return marked_lines(text, BYPASS_LINE_RE)


def check_bug(text):
    titles = [t for _, t in headings(text)]
    return [(1, "缺「## " + s + "」节（返回四节: 根因 / 关键证据 / 复现步骤 / 不确定的地方, 没有写「无」; "
             "见 agent-framework/agents/bug-investigator.md 的 返回）")
            for s in BUG_SECTIONS if not any(t.startswith(s) for t in titles)]


def check_auditor_zero(stripped):
    if any(ln.strip() for ln in stripped.splitlines()[1:]):
        return []
    return [(1, "0 条关键决策时首行写「" + AUDIT_ZERO + "」, 其后逐条列复核过的决策 (条目号、核了哪些代码位置、"
             "清单条目与回执、结论); 一行结论不算交齐; " + AUDIT_FORMAT)]


def check_auditor(text):
    stripped = text.strip()
    first = stripped.splitlines()[0] if stripped else ""
    if first.strip() == AUDIT_ZERO:
        return check_auditor_zero(stripped)
    head = AUDIT_HEAD_RE.match(first)
    if not head:
        return [(1, "首行写「## 关键决策 N 条」; 0 条时首行写「" + AUDIT_ZERO + "」、其后逐条列复核过的决策; " + AUDIT_FORMAT)]
    n = int(head.group(1))
    out = []
    for f in AUDIT_FIELDS:
        got = len(re.findall(r"^\s*\d+\.\s*" + f + r"\s*[:：]", text, re.MULTILINE))
        if got != n:
            out.append((1, "首行写 " + str(n) + " 条, 「" + f + "：」字段有 " + str(got) + " 处: 每条五字段 "
                        "业务问题 / 可选方案 / 主线选择 / 原则编号 / 选择理由 都写; " + AUDIT_FORMAT))
    totals = AUDIT_TOTAL_RE.findall(text)
    if not totals:
        out.append((1, "末尾缺统计「共 N 条重要决策。」; " + AUDIT_FORMAT))
    elif int(totals[-1]) != n:
        out.append((1, "末尾「共 " + totals[-1] + " 条重要决策」与首行 " + str(n) + " 条不一致; " + AUDIT_FORMAT))
    field_re = re.compile(r"^\s*\d+\.\s*(?:" + "|".join(AUDIT_PLAIN_FIELDS) + r")\s*[:：]")
    for ln, line in prose_lines(text):
        if field_re.match(line):
            hit = CODE_NAME_RE.search(line)
            if hit:
                out.append((ln, "决策描述出现代码名「" + hit.group(0) + "」: 用业务语言写改了什么业务行为、"
                            "影响什么业务结果, 不出现变量名、方法名、函数名、类名; " + AUDIT_FORMAT))
    return out


def check_external(text):
    out, seen, current = [], set(), None
    for n, line in prose_lines(text):
        h = HEADING_RE.match(line)
        if h:
            current = next((name for name in EXT_SECTIONS if h.group(1).startswith(name)), None)
            seen.add(current)
            continue
        if current is None or not line.lstrip().startswith("- ") or NONE_ITEM_RE.match(line):
            continue
        fields = EXT_SECTIONS[current]
        lacking = [f for f in fields if not re.search(r"(?:^|\|)\s*-?\s*" + re.escape(f) + r"\s*[:：]", line)]
        if lacking:
            out.append((n, "「" + current + "」每条一行、字段用 | 分隔, 缺 " + " / ".join(lacking)
                        + "（格式: " + " | ".join(f + ": <内容>" for f in fields) + "）; " + EXT_HINT))
    missing = [(1, "缺「## " + name + "」节（三节都写, 没有的写「- 无」）; " + EXT_HINT)
               for name in EXT_SECTIONS if name not in seen]
    return missing + out


def check_usage(text):
    out = []
    first_heading = next((n for n, _ in headings(text) if n > 1), None)
    head = "\n".join(text.splitlines()[: (first_heading or len(text.splitlines())) - 1])
    names = [m.group(1) for line in head.splitlines() for m in [USAGE_COUNT_RE.match(line)] if m]
    if not names:
        out.append((1, "首部摘要缺「<业务量>: <n> 处」行; " + USAGE_HINT))
    if not BLIND_LINE_RE.search(head):
        out.append((1, "首部摘要缺「盲区文件: <n> 个」行; " + USAGE_HINT))
    if not MISS_LINE_RE.search(head):
        out.append((1, "首部摘要缺「搜过未命中: <n> 条」行; " + USAGE_HINT))
    titles = headings(text)
    if not any("盲区" in t for _, t in titles):
        out.append((1, "缺盲区清单节: 开工跑的搜索盲区清单原样写进报告; " + USAGE_HINT))
    if not any("搜过但没命中" in t for _, t in titles):
        out.append((1, "缺「搜过但没命中」节: 列搜了哪些关键词、目录、文件类型, 结果为零; " + USAGE_HINT))
    for name in names:
        body = section(text, name)
        if body is None or not re.search(r"^\s*\|", body, re.MULTILINE):
            out.append((1, "摘要里的「" + name + "」在正文没有标题加表（每个量一张 位置 / 定义或使用 / 那一行原文 表）; "
                        + USAGE_HINT))
    out.extend((n, "出现「" + m.group(0) + "」: 不省略、不判断口径, 搜不动照实写范围与原因; " + USAGE_HINT)
               for n, line in prose_lines(text) for m in [USAGE_BANNED_RE.search(line)] if m)
    return out


def git_lines(feat_wt, *args):
    proc = subprocess.run([GIT, "-C", feat_wt, *args], capture_output=True, text=True, check=False)
    return [ln for ln in proc.stdout.splitlines() if ln]


def packet_files(ptext, feat_wt):
    files = []
    real_wt = os.path.realpath(feat_wt)
    for sec in ("改哪里", "测试文件"):
        m = re.search(r"^##\s*" + sec + r"\s*$(.*?)(?=^##\s|\Z)", ptext, re.MULTILINE | re.DOTALL)
        for f in LIST_PATH_RE.findall(m.group(1) if m else ""):
            rel = os.path.relpath(os.path.realpath(f), real_wt) if os.path.isabs(f) else os.path.normpath(f)
            if not rel.startswith("..") and rel not in files:
                files.append(rel)
    return files


def run_files_gate(script, feat_wt, files):
    proc = subprocess.run([BASH, os.path.join(SCRIPTS_DIR, script), feat_wt, "--files", ",".join(files)],
                          capture_output=True, text=True, check=False)
    log = re.search(r"^本次归档: (\S+)", proc.stdout, re.MULTILINE)
    return f"exit {proc.returncode}，日志 {log.group(1) if log else '（没打印归档路径）'}"


def mut_touches(line, files):
    file_m = re.search(r"\bFILE=(\S+)", line)
    test_m = re.search(r"\bTEST=([^\s:]+)", line)
    return bool(file_m and file_m.group(1) in files) or bool(test_m and test_m.group(1) in files)


def mut_lines(feat_wt, files, since):
    out = []
    for path in sorted(glob.glob(os.path.join(feat_wt, ".dispatch", "mutations", "*-mutations.results"))):
        if os.path.getmtime(path) < since:
            continue
        text = read_text(path)
        mine = [ln.strip() for ln in text.splitlines() if MUT_LINE_RE.search(ln) and mut_touches(ln, files)]
        if mine:
            total = MUT_SUM_RE.findall(text)
            out.append("  - " + path + "：" + (re.search(r"MUTATIONS=.*$", text, re.MULTILINE).group(0)
                                                if total else "没有汇总行（运行没跑完）"))
            out.extend("    - " + ln for ln in mine)
    return out


def coder_facts(formal, feat_wt):
    packet = os.path.join(os.path.dirname(os.path.abspath(formal)), "coder-packet.md")
    try:
        ptext = read_text(packet)
    except OSError:
        return None, "同目录 coder-packet.md 读不到, 改动文件按哪份清单核取不到"
    files = packet_files(ptext, feat_wt)
    changed = set(git_lines(feat_wt, "diff", "--name-only")) | set(
        git_lines(feat_wt, "ls-files", "--others", "--exclude-standard"))
    mine = [f for f in files if f in changed]
    alive = [f for f in mine if os.path.isfile(os.path.join(feat_wt, f))]
    body = ["转正时由 publish-artifact.sh 按工作区与记录填，每次整节重写，不手改。", "",
            "- 改动文件（工作区未暂存改动与未跟踪文件中，派发包「改哪里」「测试文件」列了的）："
            + ("、".join(mine) if mine else "无"),
            "- 派发包列了、工作区没改：" + ("、".join(f for f in files if f not in changed) or "无")]
    body.extend(f"- {script} --files（转正时对上面的改动文件跑）："
                + (run_files_gate(script, feat_wt, alive) if alive else "不跑：本组没有现存的改动文件")
                for script in ("lint-gate.sh", "standards-gate.sh"))
    since = max(os.path.getmtime(packet), os.path.getmtime(formal) if os.path.isfile(formal) else 0)
    muts = mut_lines(feat_wt, set(files), since)
    body.append("- 变异（派发包生成或上一轮报告转正以来、截至本次转正，被变异文件或目标测试属于本组的 mutation-check.sh 结果；"
                "转正之后的运行不在这里，以开发经理回执「## 变异」为准）：" + ("" if muts else "无"))
    body.extend(muts)
    return body, None


def verifier_facts(formal, draft, feat_wt):
    packet = os.path.join(os.path.dirname(os.path.abspath(formal)), "finding-verifier-packet.md")
    since = os.path.getmtime(packet) if os.path.isfile(packet) else 0
    runs_log = os.path.join(feat_wt, ".dispatch", check_findings.RUNS_LOG)
    rows = []
    if os.path.isfile(runs_log):
        for ln in read_text(runs_log).splitlines():
            parts = ln.split("\t")
            if len(parts) == RUN_FIELDS and parts[1].isdigit() and int(parts[1]) >= since:
                rows.append((parts[2], parts[3], parts[4].removeprefix("exit=")))
    targets = {"round": {os.path.realpath(feat_wt)},
               "verify": {os.path.realpath(draft), os.path.realpath(formal)}}
    lines = {}
    for mode, label, opt in (("round", "格式校验", "--round"), ("verify", "覆盖校验", "--verify")):
        got = [code for m, target, code in rows if m == mode and target in targets[mode]]
        lines[label] = (f"{label}: exit {got[-1]}（共跑 {len(got)} 次）" if got
                        else f"{label}: 没跑（派发包生成以来没有 check_findings.py {opt} 记录）")
    return lines


def put_verifier_lines(text, lines):
    out = text.splitlines()
    for label in ("格式校验", "覆盖校验"):
        at = next((i for i, ln in enumerate(out) if re.match(r"^\s*" + label + r"\s*[:：]", ln)), None)
        if at is not None:
            out[at] = lines[label]
            continue
        cover = next((i for i, ln in enumerate(out) if re.match(r"^\s*覆盖校验\s*[:：]", ln)), None)
        head = next((i for i, ln in enumerate(out) if HEADING_RE.match(ln) and ln.startswith("#")), len(out))
        at = cover if cover is not None else head
        while at > 0 and at == head and not out[at - 1].strip():
            at -= 1
        out.insert(at, lines[label])
    return "\n".join(out) + "\n"


def put_facts_section(text, body):
    out = text.splitlines()
    start = next((i for i, ln in enumerate(out) if re.match(r"^##\s*" + FACTS_TITLE + r"\s*$", ln)), None)
    if start is None:
        while out and not out[-1].strip():
            out.pop()
        out += ["", "## " + FACTS_TITLE]
        start, end = len(out) - 1, len(out)
    else:
        end = next((j for j in range(start + 1, len(out)) if re.match(r"^#{1,2}\s", out[j])), len(out))
    out[start + 1:end] = ["", *body, *([""] if end < len(out) else [])]
    return "\n".join(out) + "\n"


def fill(formal, draft):
    role = role_of(formal)
    if role not in ("coder", "finding-verifier"):
        return 0
    feat_wt = check_findings.feat_wt_of(formal)
    if feat_wt is None:
        print("ERROR: 从 " + formal + " 推不出 FEAT_WT (要在 <FEAT_WT>/.dispatch/<任务名>/ 下)", file=sys.stderr)
        return 2
    try:
        text = read_text(draft)
    except (OSError, UnicodeDecodeError) as exc:
        print("ERROR: 读不了 " + draft + ": " + str(exc), file=sys.stderr)
        return 2
    if role == "coder":
        body, err = coder_facts(formal, feat_wt)
        if err:
            print("ERROR: " + err, file=sys.stderr)
            return 2
        text = put_facts_section(text, body)
        shown = body
    else:
        lines = verifier_facts(formal, draft, feat_wt)
        text = put_verifier_lines(text, lines)
        shown = list(lines.values())
    with open(draft, "w", encoding="utf-8") as fh:
        fh.write(text)
    print("[check-report] " + role + " 报告草稿已填机械字段:")
    print("\n".join(shown))
    return 0


def main():
    argv = sys.argv
    if len(argv) == FILL_ARGC and argv[1] == "--fill":
        return fill(argv[2], argv[3])
    if len(argv) not in ARGC:
        print("usage: check_report.py <正式路径> [<内容文件>]\n       check_report.py --fill <正式路径> <草稿>", file=sys.stderr)
        return 2
    formal = argv[1]
    content = argv[2] if len(argv) == max(ARGC) else formal
    role = role_of(formal)
    if role is None:
        print("[check-report] 路径不是 .dispatch/<时间>-[<组名>-]<角色>/<角色>-report.md 形态, 识别不出角色, 不查必填节")
        return 0
    feat_wt = check_findings.feat_wt_of(formal)
    if role.endswith("-reviewer"):
        return check_findings.check_paths([content], role, feat_wt)
    try:
        text = read_text(content)
    except (OSError, UnicodeDecodeError) as exc:
        print("ERROR: 读不了 " + content + ": " + str(exc), file=sys.stderr)
        return 2
    checks = {
        "coder": lambda: check_coder(text, formal, feat_wt),
        "bug-investigator": lambda: check_bug(text),
        "decision-auditor": lambda: check_auditor(text),
        "external-checker": lambda: check_external(text),
        "usage-enumerator": lambda: check_usage(text),
    }
    problems = checks.get(role, list)()
    for n, msg in problems:
        print("FAIL: " + content + ":" + str(n) + " [" + role + "] " + msg)
    print("[check-report] " + role + " 报告: 不合规 " + str(len(problems)) + " 处")
    return 3 if problems else 0


if __name__ == "__main__":
    follow_worktree.follow(__file__)
    sys.exit(main())
