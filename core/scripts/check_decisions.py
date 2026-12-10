"""check_decisions.py <决策记录.md> [--acceptance <验收清单.md>]
       check_decisions.py --wt <FEAT_WT> [--stage 1|2|3]
       check_decisions.py --closing-table <FEAT_WT> --kind combined|special
       check_decisions.py --prev-critical <FEAT_WT> --kind combined|special

决策记录的格式要件；判得对不对仍归主线与 decision-auditor。格式源：agent-framework/rules/decision-rules.md 的
「写进决策记录的格式」与模板 agent-framework/decision-tracking/_template.md。
接法：handoff.sh 1 与 3 交接前以 --wt 跑（--stage 取刚走完的阶段；1 不查子代理路线，没有决策记录时 handoff.sh 1 不跑），失败不出交接词；
派 decision-auditor 之前主线以 --wt 跑一次（不带 --stage 按 3 算），exit 0 才派，输出里「待决策复核的门禁放行」
那几条连同接受 / 维持项一起摆给用户。第 9 步专项审与第 10 步综合审宣布收口前跑 --closing-table（--kind 分别为 special / combined）
出收口核对表，原样贴给用户，不手填。

条目指以「- 修复 / 接受 / 等待 / 驳回 / 维持 / 不改 / 关闭」开头的行，连同其后缩进的续行。逐条查：
  E1  修复、接受、等待、维持、不改、关闭带 [..., 未复核] 或 [..., 已复核] 标签（写在编号后）
  E2  修复、等待、维持、不改、关闭的标签带原则号：[原则#X, 未复核]
  E3  修复写估算行数（约 N 行）与是否引入新问题（→ 不引入新问题 / 引入了什么）
  E4  修复写出修法位置：文件:行、文件名、反引号里的函数名或算式；驳回写依据：文件:行、文件名或「」原文；
      驳回在 → 后（或冒号后）写理由
  E5  接受的标签写拍板人：[用户 YYYY-MM-DD 批准, 未复核] 或 [主线, 未复核]；引用「已知代价第 N 条」时清单里要有这一条
      （按「已知代价」节里的序号或 **N.** 编号认；标签写了「已被…」的旧条目不查）；
      引用「清单第 N 条」或动钱代码所在文件（change_tier.py --money-files）的接受必须是用户拍板
  E6  接受、维持、不改、关闭写「不新增机制的改法：<找到的改法 / 没有及原因>」，标「本来就对」或「妥协」，
      妥协写消掉它的方案（本批范围外写「留下一批」）
  E7  等待在 → 后写等哪一步（为修它而存在的前置依赖或专门的批次 / 工单）
  E8  写「恢复基线」「不改外观」「与改动前相同 / 一致」的条目写主分支对照位置：main:<文件>:<行> 或「main 上 <文件>」
  E9  接受、等待里写了条数、次数、个数这类事实的，写依据位置：实跑命令（反引号）、报告 / 日志路径或 文件:行
  E10 不写「下一轮再问」；引用「全绿」标明修前 / 修后 / 未应用改动状态
  E11 非修复条目写「留下一批」「留到下一批」「需求池」的，要有用户拍板：「用户 YYYY-MM-DD 批准」或「用户」后跟的原话（「」）；
      主线不自判推迟，能本批修的本批修；不是本批引入的顺带发现同样要用户同意；已被改判的旧条目不查
  E12 「改判 / 作废 / 关闭 <编号>」所指的前面那条要写「已被 <哪条> 改判 / 作废 / 关闭」
  E13 同一 文件:行 出现在第 3 条修复里：去问用户「方案本身要不要换」，记录写用户原话（任一条带用户标签即算问过）
全文查：
  D0  处置一律写成顶格条目：缩进列表、编号列表或标题里写「：修复 / ——接受」这类处置的行报出来，改成条目格式
  D1  决策记录与验收清单不写「每次……手动……」（用户选了不做 X，只记风险与触发条件）；「待办」「以后再」同一行写批次号
  D2  验收清单「已知代价」里写了条数、次数、比例的条目写依据：实跑命令、报告或 文件:行
  D3  子代理路线：实现与审核阶段写一行「第 2 阶段（实现与审核）：开发团队 …、综合审团队 …、专项审团队 …」，同时认作实现与审核两段（不含第 1 阶段，它写在交付记录第 3 段）；
      走 DSH 的写实际模型档位
  D4  有综合审报告（--wt 下 delivery-records/reviews/*-crossmodel-review*.md，单文件模式看记录里有没有 crossmodel）时
      写综合审路线、模型与主线家族那一行（含「路线」与「家族」）
--wt 另查：
  W1  .dispatch/receipts/*.md（不含 -draft 临时稿）的「需要主线判的」有 N 条时，决策记录里写这份回执名的那一节逐条有「回执-#k」（k = 1..N）
  W2  核实表（.dispatch/*finding-verifier/finding-verifier-report.md）里「注入式验证未做」「跑不通」的 critical / important，
      对应轮次那一节写这条编号的条目里要有补证记录（补证 / 复现 / 补做 / 补齐）
  W4  验收清单里「主线 YYYY-MM-DD 决定，待决策复核」的门禁放行登记（accepted_debt.py 同一解析）逐条列出，
      且登记的文件要在决策记录里出现（decision-auditor 读决策记录，按需核验验收清单）
--closing-table：以本脚本的判据与实现为源，算出依据与结论（过 / 不过）；--kind special（专项审）六行，--kind combined（综合审）
  不含「四类各给结论」共五行：
  核实表覆盖完整：本轮覆盖校验 exit 0；四类各给结论：四类都派过，缺的在交付记录写未派理由；
  本轮 finding 逐条做过决策：本轮决策节存在且写到核实表的每条 finding，critical / important 没有待改生产代码；
  最后一轮审的处置没动生产代码：无生产逻辑变化，或本轮生产修复条目全标纯删减；
  改动面收敛：本轮文件数与增删行数均不超过上一轮 (只算代码与测试, 交付记录、教训、需求池、业务知识、变异库不算)；最后一轮真派过审：专项审本轮至少派出一个审查角色，综合审已出的
  综合审报告不少于轮数。
  轮次 = .dispatch 下该种审核的 finding-verifier 派发包按时间戳排序，本轮 = 最后一个；综合审的核实 = 任务文件
  （没有时看派发包）「报告清单」里有以 crossmodel 开头的那一行，其余算专项审，与目录组名无关, W2 同一判法；
  每轮基线 = 该轮派发包生成时间那一刻工作区 HEAD 指向的提交 (按 HEAD 引用日志取, 变基与 squash 之后仍取得到;
  引用日志不够早时退回生成时间之前最后一笔提交; 该提交已不是 HEAD 的祖先 (变基过) 时换成它的分支内容落到当前主干上的那一版)；本轮决策节 = 标题含「第 N 轮综合审」/「第 N 轮专项审」的那节, 找不到时这两行判不过；生产文件 = app/ 下 .py 且语法树有逻辑变化；
  「待改生产代码」= 本轮核实表 critical / important 里判修复、且条目没写「只改测试 / 文档 / 文字」的条数;
  条目写「只改一次性工具」、提到 tools/ 下文件且没提 app/ 的也不算 (两行同一判法);
  「最后一轮审的处置没动生产代码」: 本轮处置动了生产文件、但本轮改代码的修复条目都写了「纯删减」时算过。

--prev-critical：该种审核最近一轮核实表里的 critical 条数（决策记录该轮节里判驳回的不算），末两行打印 ROUNDS_DONE=<该种审核
  已出核实表的轮数> 与 PREV_CRITICAL=<条数>，还没有核实表时打印 PREV_CRITICAL=none；第 3 轮起据此定只审增量还是审整个 feature
  （专项审由 batch-dispatch.sh 调，综合审由 dispatch-cross-model.sh 调）。
exit 0 = 全过（--closing-table：各行都过）；2 = 参数错 / 文件找不到；3 = 有不合规项（--closing-table：有不过的行）
"""
import atexit
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from fnmatch import fnmatch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import change_tier
import follow_worktree
from accepted_debt import APPROVED, DECL, PENDING, find_acceptance, known_cost_items
from check_records import record_paths

REPO = Path(__file__).resolve().parents[2]
GIT = shutil.which("git") or "git"
DEFAULT_STAGE = 3
FIRST_ROUTE_STAGE = 2
THIRD_FIX = 3
MAX_HEADING = 6
ENTRY_HEAD = re.compile(r"^- (修复|接受|等待|驳回|维持|不改|关闭)(?=[\s\[：:])")
KEY = re.compile(r"(?:[a-z0-9][a-z0-9-]*-reviewer|crossmodel|finding-|回执-)#\d+[a-z]?")
TAG = re.compile(r"\[([^\]]*)\]")
REVIEW_MARK = re.compile(r"[未已]复核")
PRINCIPLE = re.compile(r"原则\s*#\s*\d")
LINES = re.compile(r"\d+\s*行|[+＋]\d+\s*/\s*[-−]\d+")
NEW_ISSUE = re.compile(r"引入.{0,3}问题")
LOC = re.compile(
    r"[\w./-]+\.(?:py|md|sh|html|js|css|json|sql|tsv|pine|toml|txt|log|sqlite)\b|(?<![\w:])[\w.]+:\d+"
    r"|第\s*\d+(?:\s*-\s*\d+)?\s*行|\d+\s*[×x*/÷]\s*\d+")
QUOTE = re.compile(r"「[^」]+」")
CODE_NAME = re.compile(r"`[^`\n]+`")
WHO = re.compile(r"用户|主线")
NO_NEW_MECH = "不新增机制的改法"
NATURE = re.compile(r"本来就对|妥协")
NOT_COMPROMISE = re.compile(r"不(?:算|是)妥协|非妥协")
ERASE = re.compile(r"消掉|留下一批")
STEP = re.compile(r"→[^→]*(?:批|步|阶段|工单|上线|合并|前置)")
REASON = re.compile(r"→\s*\S.{3,}|^[^：:\n]*[：:]\s*\S.{7,}")
BASELINE = re.compile(r"恢复基线|不改外观|[与跟]改动前(?:相同|一致|一样)")
MAIN_REF = re.compile(r"main\s*[:：]\s*\S|main\s*上|git show main|\b[0-9a-f]{7,40}\b[^。\n]{0,40}[\w./-]+\.\w+:\d+")
NEXT_ROUND = re.compile(r"下一?[轮次]再问|以后再问")
GREEN = "全绿"
GREEN_STATE = re.compile(r"修前|修后|未应用改动")
FACT_NUM = re.compile(r"(?<![第\d])(?<!第 )\d+\s*(?:条|次|个|张|仓|笔|%)")
FACT_BASIS = re.compile(LOC.pattern + r"|`[^`]+`|报告|日志|门禁|实跑|查询")
LIST_ITEM_REF = re.compile(r"(?<!代价)清单第\s*\d+")
COST_REF = re.compile(r"已知代价(?:」)?(?:第\s*)?(\d+)\s*条(?!\s*(?:删|已删|作废))")
DEFER = re.compile(r"留下一批|留到下一批|需求池")
USER_OK = re.compile(r"用户\s*\d{4}-\d{2}-\d{2}\s*批准|用户[^「\n]{0,12}「[^」]+」")
REJUDGE = re.compile(r"(?:改判|作废|关闭)了?\s*(" + KEY.pattern + ")")
ALREADY = "已被"
LOOSE_DISPOSITION = re.compile(
    r"^\s*(?:[-*]|\d+\.)\s.*(?:[：:]|——)\s*(?:修复|接受|驳回|等待)(?:现状)?(?=[\s，,。；：:（(\[]|$)"
    r"|^#{2,6}\s.*(?:修复|接受|驳回|等待)\s+" + KEY.pattern)
MANUAL = re.compile(r"每次[^。；\n]{0,30}手动")
TODO = re.compile(r"待办|以后再")
BATCH_NO = re.compile(r"第\s*\d+\s*批|batch\d|批次")
COST_ITEM = re.compile(r"^(?:- |\*\*\d+\.\*\*|\d+\.\s)")
ROUTE_WORDS = re.compile(r"本端|DSH|DeepSeek")
DSH_WORDS = re.compile(r"DSH|DeepSeek")
STAGE_NAMES = {2: r"第\s*2\s*阶段|实现", 3: r"审核"}
CROSS_ROUTE = re.compile(r"路线.*家族|家族.*路线")
CROSS_SOURCE_ROW = re.compile(r"^crossmodel\t", re.MULTILINE)
RECEIPT_ITEM = re.compile(r"^(?:\d+[.、]\s|- )")
RECEIPT_KEY = re.compile(r"回执-#(\d+)[a-z]?((?:/#\d+)*)|[（(](\d+)[）)]")
PROOF = re.compile(r"补证|复现|补做|补齐")
VERIFIER_ROW = re.compile(r"^\|\s*((?:[a-z0-9][a-z0-9-]*-reviewer|crossmodel)#\d+)\s*\|\s*(critical|important|suggestion)\s*\|(.*)$",
                          re.MULTILINE)
UNVERIFIED = re.compile(r"注入式验证未做|跑不通")
STAMP = re.compile(r"^(\d{4}-\d{2}-\d{2}-\d{4})-")
GEN_TIME = re.compile(r"生成时间：\s*(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})")
TEXT_FIX = re.compile(r"只改测试|只改文档|只改文字|只碰文档|只动文字|纯文字")
PURE_DELETE = re.compile(r"纯删减")
TOOLS_FIX = re.compile(r"只改一次性工具")
SEVERE = ("critical", "important")
REVIEW_ROLES = ("silent-failure-reviewer", "correctness-reviewer", "test-power-reviewer", "complexity-reviewer")
FORMAT = "格式见 agent-framework/rules/decision-rules.md 的「写进决策记录的格式」"


class Entry:
    def __init__(self, no, kind, lines):
        self.no, self.kind = no, kind
        self.head = lines[0]
        self.text = "\n".join(lines)
        tag = TAG.search(self.head)
        self.tag = tag.group(1) if tag else ""
        key = KEY.search(self.head)
        self.key = key.group(0) if key else ""


def read(path):
    return Path(path).read_text(encoding="utf-8")


def parse_entries(text):
    entries, current = [], None
    for no, line in enumerate(text.splitlines(), 1):
        if m := ENTRY_HEAD.match(line):
            current = (no, m.group(1), [line])
            entries.append(current)
        elif current is None or not line.strip():
            continue
        elif line[:1].isspace():
            current[2].append(line)
        else:
            current = None
    return [Entry(*e) for e in entries]


def is_compromise(e):
    return "妥协" in e.text and not NOT_COMPROMISE.search(e.text)


KEEP = {"接受", "维持", "不改", "关闭"}
ENTRY_RULES = (
    (lambda e: e.kind != "驳回", lambda e: REVIEW_MARK.search(e.tag),
     "缺 [..., 未复核] 标签，编号后写 [原则#X, 未复核]（接受写 [谁拍板, 未复核]）"),
    (lambda e: e.kind in {"修复", "等待", "维持", "不改", "关闭"}, lambda e: PRINCIPLE.search(e.tag),
     "标签缺原则号，写 [原则#X, 未复核]，X 取 decision-rules.md「8 条决策原则」"),
    (lambda e: e.kind == "修复", lambda e: LINES.search(e.text), "缺估算行数，方案后写（约 N 行）"),
    (lambda e: e.kind == "修复", lambda e: NEW_ISSUE.search(e.text), "缺是否引入新问题，末尾写「→ 不引入新问题」或写出引入了什么"),
    (lambda e: e.kind == "修复", lambda e: LOC.search(e.text) or CODE_NAME.search(e.text),
     "修法没写位置，写出读到的 文件:行、函数名或触发面算式"),
    (lambda e: e.kind == "驳回", lambda e: REASON.search(e.text), "→ 后没写理由，写审查者错在哪 / spec 不支持 / 场景为什么不可达"),
    (lambda e: e.kind == "驳回", lambda e: LOC.search(e.text) or QUOTE.search(e.text),
     "驳回依据既无 文件:行 也无「」原文，写自己 grep 出的源码位置或 spec / 清单原文"),
    (lambda e: e.kind == "接受", lambda e: WHO.search(e.tag), "标签缺拍板人，写 [用户 YYYY-MM-DD 批准, 未复核] 或 [主线, 未复核]"),
    (lambda e: e.kind == "接受" and LIST_ITEM_REF.search(e.text), lambda e: "用户" in e.tag,
     "意见涉及验收清单条目，必须用户拍板：摆给用户，标签写 [用户 YYYY-MM-DD 批准, ...]"),
    (lambda e: e.kind in KEEP, lambda e: NO_NEW_MECH in e.text, "缺「不新增机制的改法：<找到的改法 / 没有及原因>」"),
    (lambda e: e.kind in KEEP, lambda e: NATURE.search(e.text), "没标「本来就对」还是「妥协」"),
    (lambda e: e.kind in KEEP and is_compromise(e), lambda e: ERASE.search(e.text),
     "标了妥协却没写消掉它的方案，写消掉方案（本批范围外写「留下一批」）"),
    (lambda e: e.kind == "等待", lambda e: STEP.search(e.text), "→ 后没写等哪一步，写为修它而存在的前置依赖或专门的批次 / 工单"),
    (lambda e: BASELINE.search(e.text), lambda e: MAIN_REF.search(e.text),
     "判「恢复基线 / 与改动前相同」没写主分支对照位置，git show main:<文件> 读原文后写 main:<文件>:<行>"),
    (lambda e: e.kind in {"接受", "等待"} and FACT_NUM.search(e.text), lambda e: FACT_BASIS.search(e.text),
     "写了条数、次数这类事实却没写依据位置，写实跑命令、报告或 文件:行"),
    (lambda e: e.kind, lambda e: not NEXT_ROUND.search(e.text), "写了「下一轮再问」，要么当轮问用户，要么按四个选项之一定下来"),
    (lambda e: GREEN in e.text, lambda e: GREEN_STATE.search(e.text), "引用「全绿」没标修前还是修后，写明（修前）/（修后）/（未应用改动状态）"),
    (lambda e: e.kind != "修复" and DEFER.search(e.text) and ALREADY not in e.text,
     lambda e: USER_OK.search(e.text),
     "留下一批或记需求池却没有用户拍板：能本批修的本批修；确实要推迟的摆给用户，写「用户 YYYY-MM-DD 批准」或用户原话「」"),
)


def money_files():
    files, errors = change_tier.money_files(REPO)
    if errors:
        raise RuntimeError("change_tier.py 入口登记不全: " + "; ".join(errors))
    return files


def money_hit(text, files):
    return next((f for f in files if Path(f).name in text), None)


def cost_count(acc_text):
    lines = acc_text.splitlines()
    start = next((i for i, line in enumerate(lines) if re.match(r"^#+\s*已知代价", line)), None)
    if start is None:
        return 0, []
    items = []
    for line in lines[start + 1:]:
        if re.match(r"^#{1,2}\s", line):
            break
        if COST_ITEM.match(line):
            items.append(line)
        elif items and line.strip():
            items[-1] += line
    return len(items), items


def entry_fails(path, entries, acc_text):
    fails = []
    money = money_files()
    n_costs, valid = None, set()
    if acc_text is not None:
        n_costs, items = cost_count(acc_text)
        valid = set(range(1, n_costs + 1)) | {int(m.group(1)) for item in items if (m := re.match(r"\*\*(\d+)\.\*\*", item))}
    for e in entries:
        where = f"{path}:{e.no} {e.kind} {e.key or ''}".rstrip()
        fails += [f"{where}: {msg}（{FORMAT}）" for applies, ok, msg in ENTRY_RULES if applies(e) and not ok(e)]
        if e.kind == "接受" and (hit := money_hit(e.text, money)) and "用户" not in e.tag:
            fails.append(f"{where}: 意见涉及碰钱路径 {hit}，必须用户拍板：摆给用户，标签写 [用户 YYYY-MM-DD 批准, ...]")
        if n_costs is not None and ALREADY not in e.head:
            fails += [f"{where}: 引用已知代价第 {n} 条，验收清单「已知代价」只有 {n_costs} 条（先把代价写进清单再引用）"
                      for n in map(int, COST_REF.findall(e.text)) if n not in valid]
    return fails


def cross_entry_fails(path, entries):
    fails = []
    by_key = {}
    for e in entries:
        by_key.setdefault(e.key, []).append(e)
    for e in entries:
        for target in REJUDGE.findall(e.text):
            if target == e.key:
                continue
            fails += [f"{path}:{old.no}: {target} 已被 {path}:{e.no} 改判 / 作废 / 关闭，原条目没写「已被 <哪条> 改判」"
                      "（同一次编辑把被改那条的结论与标签一起改掉）"
                      for old in by_key.get(target, []) if old.no < e.no and ALREADY not in old.text]
    spots = Counter()
    owners = {}
    for e in (e for e in entries if e.kind == "修复"):
        for spot in set(re.findall(r"[\w./-]+\.\w+:\d+", e.text)):
            spots[spot] += 1
            owners.setdefault(spot, []).append(e)
    fails += [f"{path}: {spot} 已出现在 {n} 条修复里，同一处改到第三次要问用户「方案本身要不要换」并写用户原话"
              for spot, n in spots.items() if n >= THIRD_FIX and not any("用户" in o.tag for o in owners[spot])]
    return fails


def doc_line_fails(path, text, *, record):
    fails = []
    for no, line in enumerate(text.splitlines(), 1):
        if record and LOOSE_DISPOSITION.search(line) and not ENTRY_HEAD.match(line):
            fails.append(f"{path}:{no}: 处置没写成条目格式，逐条检查查不到它（改成顶格「- <处置> <编号> [标签]：业务问题 → …」，{FORMAT}）")
        if m := MANUAL.search(line):
            fails.append(f"{path}:{no}: 出现「{m.group(0)}」（用户选了不做 X 时只记风险与触发条件，不写每次手动做 X）")
        if TODO.search(line) and not BATCH_NO.search(line):
            fails.append(f"{path}:{no}: 「待办 / 以后再」没写由哪一批做（写批次号，或当场修掉、判接受写进已知代价）")
    return fails


def cost_basis_fails(acc_path, acc_text):
    return [f"{acc_path}: 已知代价「{item[:40]}」写了数量却没写依据（写实跑命令、报告路径或 文件:行）"
            for item in cost_count(acc_text)[1] if FACT_NUM.search(item) and not FACT_BASIS.search(item)]


def route_fails(path, text, stage):
    fails = []
    lines = text.splitlines()
    section = ""
    routed = {}
    for line in lines:
        if line.startswith("#"):
            section = line
            continue
        if not ROUTE_WORDS.search(line) or "路线" not in line + section:
            continue
        for n in range(FIRST_ROUTE_STAGE, stage + 1):
            if re.search(STAGE_NAMES[n], line) or (re.search(STAGE_NAMES[n], section) and "路线" in line):
                routed.setdefault(n, line)
    for n in range(FIRST_ROUTE_STAGE, stage + 1):
        if n not in routed:
            fails.append(f"{path}: 子代理路线缺{'实现' if n == FIRST_ROUTE_STAGE else '审核'}（「## 子代理路线」下写「- 第 2 阶段（实现与审核）：开发团队 <家族>、综合审团队 <家族>、专项审团队 <家族>，用户原话」）")
        elif DSH_WORDS.search(routed[n]) and "本端" not in routed[n] and "档" not in routed[n]:
            fails.append(f"{path}: 第 {n} 阶段走 DSH 却没写实际模型档位（派前核对后写进这一行）")
    return fails


def cross_route_fails(path, text, has_report):
    if has_report and not CROSS_ROUTE.search(text):
        return [f"{path}: 有综合审却没写综合审路线、模型与主线家族（综合审处置节写「综合审路线：DSH（模型 档位）或本端子代理，主线模型家族 <家族>」）"]
    return []


def record_fails(path, acc_path, stage, has_cross):
    text = read(path)
    acc_text = read(acc_path) if acc_path else None
    entries = parse_entries(text)
    fails = entry_fails(path, entries, acc_text) + cross_entry_fails(path, entries) + doc_line_fails(path, text, record=True)
    if acc_text is not None:
        fails += doc_line_fails(acc_path, acc_text, record=False) + cost_basis_fails(acc_path, acc_text)
    fails += route_fails(path, text, stage)
    fails += cross_route_fails(path, text, has_cross if has_cross is not None else "crossmodel" in text)
    return entries, fails


def heading_level(line):
    return len(line) - len(line.lstrip("#")) if line.startswith("#") else 0


def headed_region(text, needle):
    lines = text.splitlines()
    hits = [i for i, line in enumerate(lines) if heading_level(line) and needle in line]
    hits = hits or [i for i, line in enumerate(lines) if needle in line]
    if not hits:
        return None
    start = hits[0]
    level = heading_level(lines[start]) or MAX_HEADING
    end = next((j for j in range(start + 1, len(lines)) if 0 < heading_level(lines[j]) <= level), len(lines))
    return "\n".join(lines[start:end])


KIND_NAMES = {"combined": "综合审", "special": "专项审"}


def round_region(text, n, kind):
    return headed_region(text, f"第 {n} 轮{KIND_NAMES[kind]}") or text


def receipt_items(path):
    body, inside = [], False
    for line in read(path).splitlines():
        if line.startswith("## "):
            inside = line.startswith("## 需要主线判的")
            continue
        if inside:
            body.append(line)
    text = "\n".join(body).strip()
    numbered = [line for line in body if RECEIPT_ITEM.match(line)]
    if numbered:
        return len(numbered)
    return 0 if not text or text.startswith("无") else 1


def covered_keys(region):
    keys = set()
    for m in RECEIPT_KEY.finditer(region):
        if m.group(1):
            keys.add(int(m.group(1)))
            keys.update(int(k) for k in re.findall(r"\d+", m.group(2) or ""))
        else:
            keys.add(int(m.group(3)))
    return keys


def receipt_fails(wt, dec_path, dec_text):
    fails = []
    for receipt in sorted((wt / ".dispatch" / "receipts").glob("*.md")):
        n = 0 if receipt.stem.endswith("-draft") else receipt_items(receipt)
        if n == 0:
            continue
        region = headed_region(dec_text, receipt.stem)
        if region is None:
            fails.append(f"{dec_path}: 回执 {receipt.stem} 的「需要主线判的」有 {n} 条，决策记录没有处置这份回执的节"
                         f"（另起「## 第 N 阶段第 M 轮回执处置（回执 `{receipt.stem}`）」逐条写「- <处置> 回执-#k ...」）")
            continue
        missing = sorted(set(range(1, n + 1)) - covered_keys(region))
        if missing:
            fails.append(f"{dec_path}: 回执 {receipt.stem} 的「需要主线判的」有 {n} 条，"
                         f"第 {'、'.join(map(str, missing))} 条没有处置（逐条写「- <处置> 回执-#k ...」）")
    return fails


def verifies_crossmodel(vdir):
    task = vdir.parent / "tasks" / f"{vdir.name}.md"
    source = task if task.is_file() else vdir / "finding-verifier-packet.md"
    return bool(CROSS_SOURCE_ROW.search(read(source))) if source.is_file() else False


def verifier_reports(wt):
    dirs = sorted(d for d in (wt / ".dispatch").glob("*finding-verifier") if (d / "finding-verifier-report.md").is_file())
    inner = [d for d in dirs if not verifies_crossmodel(d)]
    cross = [d for d in dirs if verifies_crossmodel(d)]
    return inner, cross


def flagged_findings(report_text):
    flagged = []
    for m in VERIFIER_ROW.finditer(report_text):
        key, severity, row = m.groups()
        block = re.search(r"^###\s*" + re.escape(key) + r"\s*\n(.*?)(?=^##|\Z)", report_text, re.MULTILINE | re.DOTALL)
        if severity in SEVERE and UNVERIFIED.search(row + (block.group(1) if block else "")):
            flagged.append(key)
    return flagged


def proof_fails(wt, dec_path, dec_text):
    fails = []
    inner, cross = verifier_reports(wt)
    rounds = [(d, round_region(dec_text, i, "special")) for i, d in enumerate(inner, 1)]
    rounds += [(d, round_region(dec_text, i, "combined")) for i, d in enumerate(cross, 1)]
    for vdir, region in rounds:
        for key in flagged_findings(read(vdir / "finding-verifier-report.md")):
            mentions = [e.text for e in parse_entries(region) if key in e.text] or \
                       [line for line in region.splitlines() if key in line]
            if not any(PROOF.search(t) for t in mentions):
                fails.append(f"{dec_path}: {vdir.name} 核实表里 {key}（critical / important）注入式验证未做或跑不通，"
                             "决策记录没有补证记录（写进下一张 fix 工单让 coder 照 finding 原步骤补证，回来后在这条里写补证结果再判）")
    return fails


def git(wt, *args):
    return subprocess.run([GIT, "-C", str(wt), *args], capture_output=True, text=True, check=False).stdout


def show(wt, rev, rel):
    out = subprocess.run([GIT, "-C", str(wt), "show", f"{rev}:{rel}"], capture_output=True, text=True, check=False)
    return out.stdout if out.returncode == 0 else None


def logic_changed(wt, base, rel):
    old = show(wt, base, rel)
    if old is None or not (wt / rel).is_file():
        return True
    return change_tier.logic_line_count(old, read(wt / rel)) > 0


def logic_files(wt, base):
    changed = git(wt, "diff", "--name-only", base).split()
    return [rel for rel in changed if fnmatch(rel, "app/*.py") and logic_changed(wt, base, rel)]


def pending_registrations(acc):
    out = []
    for item in known_cost_items(read(acc)) if acc else []:
        body = "\n".join(item)
        if PENDING.search(body) and not APPROVED.search(body):
            out += [(item[0].strip()[:20], m.group(1)) for line in item if (m := DECL.match(line.strip()))]
    return out


def wt_paths(wt):
    rec, acc, dec = record_paths(wt)
    if not acc.is_file():
        acc = find_acceptance(wt)
    return rec, acc, dec


def run_wt(wt, stage):
    _, acc, dec = wt_paths(wt)
    if dec is None:
        print("ERROR: delivery-records/decisions/ 下没有唯一一份决策记录: " + str(wt), file=sys.stderr)
        return None
    has_cross = any((wt / "delivery-records" / "reviews").glob("*-crossmodel-review*.md"))
    _, fails = record_fails(dec, acc, stage, has_cross)
    dec_text = read(dec)
    fails += receipt_fails(wt, dec, dec_text) + proof_fails(wt, dec, dec_text)
    for head, path in pending_registrations(acc):
        print(f"[check-decisions] 待决策复核的门禁放行: 已知代价 {head} {path}（摆给用户：改了会怎样、不改会怎样）")
        if path not in dec_text:
            fails.append(f"{dec}: 门禁放行 {path} 是主线先行决定、待决策复核的登记，决策记录里没写"
                         "（decision-auditor 读决策记录，按需核验验收清单：补一条接受，写清改了会怎样、不改会怎样）")
    return fails


def round_base(wt, vdir):
    packet = next(vdir.glob("*-packet.md"), None)
    m = GEN_TIME.search(read(packet)) if packet else None
    stamp = STAMP.match(vdir.name).group(1)
    when = m.group(1) if m else f"{stamp[:10]} {stamp[11:13]}:{stamp[13:15]}"
    at = subprocess.run([GIT, "-C", str(wt), "rev-parse", "--verify", "-q", f"HEAD@{{{when}}}"],
                        capture_output=True, text=True, check=False)
    if at.returncode == 0 and at.stdout.strip() and "only goes back" not in at.stderr:
        return rebased(wt, at.stdout.strip())
    return rebased(wt, git(wt, "rev-list", "-1", f"--before={when}", "HEAD").strip())


def _ensure_temp_obj_dir(wt):
    common = subprocess.run([GIT, "-C", str(wt), "rev-parse", "--path-format=absolute", "--git-common-dir"],
                            capture_output=True, text=True, check=False)
    if common.returncode != 0 or not common.stdout.strip():
        return None, None
    tmp_dir = tempfile.mkdtemp(prefix="__check_decisions_objs_")
    atexit.register(shutil.rmtree, tmp_dir, True)
    alt = os.environ.get("GIT_ALTERNATE_OBJECT_DIRECTORIES", "")
    parts = [p for p in alt.split(os.pathsep) if p]
    if tmp_dir not in parts:
        parts.append(tmp_dir)
    os.environ["GIT_ALTERNATE_OBJECT_DIRECTORIES"] = os.pathsep.join(parts)
    base_objs = str(Path(common.stdout.strip()) / "objects")
    return tmp_dir, os.pathsep.join([base_objs, *parts])


def rebased(wt, rev):
    def run(*args, env=None):
        return subprocess.run([GIT, "-C", str(wt), *args], capture_output=True, text=True, check=False, env=env)
    if not rev or run("merge-base", "--is-ancestor", rev, "HEAD").returncode == 0:
        return rev
    old, new = run("merge-base", rev, "main"), run("merge-base", "HEAD", "main")
    if old.returncode or new.returncode:
        return rev
    merge_args = ("merge-tree", "--write-tree", f"--merge-base={old.stdout.strip()}", new.stdout.strip(), rev)
    tree = run(*merge_args)
    if tree.returncode == 0 and tree.stdout.strip():
        return tree.stdout.splitlines()[0].strip()
    tmp_dir, alt_dirs = _ensure_temp_obj_dir(wt)
    if tmp_dir:
        env = dict(os.environ, GIT_OBJECT_DIRECTORY=tmp_dir, GIT_ALTERNATE_OBJECT_DIRECTORIES=alt_dirs)
        tree = run(*merge_args, env=env)
        if tree.returncode == 0 and tree.stdout.strip():
            return tree.stdout.splitlines()[0].strip()
    print(f"ERROR: rebased 映射变基前提交 {rev} 失败（沙箱不可写对象库或合并冲突），请出沙箱重跑: {tree.stderr.strip()}",
          file=sys.stderr)
    sys.exit(2)


NOT_CODE = (":(exclude)delivery-records", ":(exclude)lessons", ":(exclude)backlog.md",
            ":(exclude)business-knowledge", ":(exclude)mutations")


def diff_size(wt, *revs):
    files = adds = dels = 0
    for line in git(wt, "diff", "--numstat", *revs, "--", ".", *NOT_CODE).splitlines():
        add, rem, _ = line.split("\t", 2)
        files += 1
        adds += int(add) if add.isdigit() else 0
        dels += int(rem) if rem.isdigit() else 0
    return files, adds, dels


def row_verify(n, report):
    m = re.search(r"覆盖校验:\s*exit\s*(\d+)", report)
    code = m.group(1) if m else "?"
    return "核实表覆盖完整", f"第 {n} 轮 --verify exit {code}", code == "0"


def row_kinds(wt, rec_text):
    sent = {r for d in (wt / ".dispatch").glob("*-reviewer") for r in REVIEW_ROLES if d.name.endswith(r)}
    missing = [r for r in REVIEW_ROLES if r not in sent]
    if not missing:
        return "四类各给结论", "四类都给过结论", True
    reasons = {r: next((line.strip("- ").strip() for line in rec_text.splitlines()
                        if r in line and ("未派" in line or "不派" in line)), "") for r in missing}
    basis = "；".join(f"未派 {r}：{reasons[r] or '（交付记录第 5 段没写理由）'}" for r in missing)
    return "四类各给结论", basis, all(reasons.values())


def no_production_fix(text):
    return bool(TEXT_FIX.search(text)) or (bool(TOOLS_FIX.search(text)) and "tools/" in text and "app/" not in text)


def round_missing(dec_text, n, kind):
    if headed_region(dec_text, f"第 {n} 轮{KIND_NAMES[kind]}"):
        return ""
    return f"决策记录找不到第 {n} 轮{KIND_NAMES[kind]}的节（标题写「第 {n} 轮{KIND_NAMES[kind]}处置」）"


def row_decided(n, report, dec_text, kind):
    if round_missing(dec_text, n, kind):
        return "本轮 finding 逐条做过决策", round_missing(dec_text, n, kind), False
    region = round_region(dec_text, n, kind)
    entries = parse_entries(region)
    rows = VERIFIER_ROW.findall(report)
    undecided = [key for key, _, _ in rows if not re.search(re.escape(key) + r"(?!\d)", region)]
    if undecided:
        return "本轮 finding 逐条做过决策", f"第 {n} 轮决策节没写到：{', '.join(undecided)}", False
    pending = Counter(sev for key, sev, _ in rows if sev in SEVERE
                      and any(e.kind == "修复" and key in e.text and not no_production_fix(e.text) for e in entries))
    basis = f"第 {n} 轮决策后待改生产代码：critical {pending['critical']}、important {pending['important']}"
    return "本轮 finding 逐条做过决策", basis, not pending


def row_production(wt, n, base, dec_text, kind):
    prod = logic_files(wt, base) if base else []
    basis = f"第 {n} 轮处置：生产文件 {len(prod)} 个" + (f"（{', '.join(prod)}）" if prod else "")
    if prod and round_missing(dec_text, n, kind):
        return "最后一轮审的处置没动生产代码", basis + "；" + round_missing(dec_text, n, kind), False
    fixes = [e for e in parse_entries(round_region(dec_text, n, kind))
             if e.kind == "修复" and not no_production_fix(e.text)]
    if prod and fixes and all(PURE_DELETE.search(e.text) for e in fixes):
        return "最后一轮审的处置没动生产代码", basis + "，全是纯删减简化（决策记录标「纯删减」，由决策复核兜底）", True
    return "最后一轮审的处置没动生产代码", basis, not prod


def row_converge(wt, inner, base):
    n = len(inner)
    prev = round_base(wt, inner[-2]) if n > 1 else git(wt, "merge-base", "main", "HEAD").strip()
    now, before = diff_size(wt, base), diff_size(wt, prev, base)
    ok = now[0] <= before[0] and sum(now[1:]) <= sum(before[1:])
    basis = (f"第 {n} 轮 {now[0]} 个文件 +{now[1]}/-{now[2]}，比上一轮 {before[0]} 个 +{before[1]}/-{before[2]}"
             + ("，收敛" if ok else "，未收敛"))
    return "改动面收敛", basis, ok


def row_dispatched(wt, n, vdir, kind):
    if kind == "combined":
        count = len(list((wt / "delivery-records" / "reviews").glob("*-crossmodel-review*.md")))
        return "最后一轮真派过审", f"第 {n} 轮：已出综合审报告 {count} 份", count >= n
    stamp = STAMP.match(vdir.name).group(1)
    count = len(list((wt / ".dispatch").glob(f"{stamp}-*-reviewer")))
    return "最后一轮真派过审", f"第 {n} 轮：派出审查角色 {count} 个", count > 0


def review_rounds(wt, kind):
    inner, cross = verifier_reports(wt)
    return cross if kind == "combined" else inner


def closing_rows(wt, dec_text, rec_text, kind):
    dirs = review_rounds(wt, kind)
    n, vdir = len(dirs), dirs[-1]
    report = read(vdir / "finding-verifier-report.md")
    base = round_base(wt, vdir)
    kinds = [row_kinds(wt, rec_text)] if kind == "special" else []
    return [row_verify(n, report), *kinds, row_decided(n, report, dec_text, kind),
            row_production(wt, n, base, dec_text, kind), row_converge(wt, dirs, base),
            row_dispatched(wt, n, vdir, kind)]


def run_closing(wt, kind):
    rec, _, dec = wt_paths(wt)
    if dec is None or not review_rounds(wt, kind):
        print(f"ERROR: 找不到决策记录或{KIND_NAMES[kind]}的 finding-verifier 核实报告: " + str(wt), file=sys.stderr)
        return 2
    rows = closing_rows(wt, read(dec), read(rec) if rec.is_file() else "", kind)
    print("| 判据 | 依据 | 结果 |")
    print("|---|---|---|")
    for name, basis, ok in rows:
        print(f"| {name} | {basis} | {'过' if ok else '不过'} |")
    return 0 if all(ok for _, _, ok in rows) else 3


def run_prev_critical(wt, kind):
    _, _, dec = wt_paths(wt)
    dirs = review_rounds(wt, kind)
    if dec is None or not dirs:
        print(f"[check-decisions] 还没有{KIND_NAMES[kind]}核实表或决策记录")
        print(f"ROUNDS_DONE={len(dirs)}")
        print("PREV_CRITICAL=none")
        return 0
    n = len(dirs)
    entries = parse_entries(round_region(read(dec), n, kind))
    keys = [key for key, sev, _ in VERIFIER_ROW.findall(read(dirs[-1] / "finding-verifier-report.md"))
            if sev == "critical" and not any(e.kind == "驳回" and key in e.text for e in entries)]
    print(f"[check-decisions] 第 {n} 轮核实表 critical（判驳回的不算）{len(keys)} 条" + (f"：{'、'.join(keys)}" if keys else ""))
    print(f"ROUNDS_DONE={n}")
    print(f"PREV_CRITICAL={len(keys)}")
    return 0


def parse_args(args):
    opts = {"stage": DEFAULT_STAGE, "acceptance": None}
    rest = []
    it = iter(args)
    for arg in it:
        if arg in ("--stage", "--acceptance", "--wt", "--closing-table", "--prev-critical", "--kind"):
            opts[arg[2:]] = next(it, None)
        else:
            rest.append(arg)
    return opts, rest


def main():
    opts, rest = parse_args(sys.argv[1:])
    modes = {"closing-table": run_closing, "prev-critical": run_prev_critical}
    mode = next((key for key in modes if opts.get(key)), None)
    if mode:
        if opts.get("kind") not in KIND_NAMES:
            print(f"usage: check_decisions.py --{mode} <FEAT_WT> --kind combined|special", file=sys.stderr)
            return 2
        return modes[mode](Path(opts[mode]).resolve(), opts["kind"])
    if str(opts["stage"]) not in ("1", "2", "3") or (not opts.get("wt") and len(rest) != 1):
        print("usage: check_decisions.py <决策记录.md> [--acceptance <清单.md>] | --wt <FEAT_WT> [--stage 1|2|3]"
              " | --closing-table <FEAT_WT> --kind combined|special | --prev-critical <FEAT_WT> --kind combined|special",
              file=sys.stderr)
        return 2
    stage = int(opts["stage"])
    if opts.get("wt"):
        fails = run_wt(Path(opts["wt"]).resolve(), stage)
        if fails is None:
            return 2
    else:
        if not Path(rest[0]).is_file():
            print("ERROR: 决策记录不存在: " + rest[0], file=sys.stderr)
            return 2
        acc = Path(opts["acceptance"]) if opts["acceptance"] else None
        fails = record_fails(Path(rest[0]), acc, stage, None)[1]
    for fail in fails:
        print("FAIL: " + fail)
    print("[check-decisions] " + (f"不合规 {len(fails)} 项" if fails else "格式要件全过（判得对不对仍归主线与 decision-auditor）"))
    return 3 if fails else 0


if __name__ == "__main__":
    follow_worktree.follow(__file__)
    sys.exit(main())
