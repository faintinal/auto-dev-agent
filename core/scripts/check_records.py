"""check_records.py <FEAT_WT> <1|2|3|4>
       check_records.py --design <设计文档.md>

交付文档的格式要件（设计文档、交付记录、验收清单网页版、工单与回执）；内容对不对仍归人。
接法：handoff.sh 每段交接前调用，阶段号 = 刚走完的那一段，检查项按阶段累加；失败时 handoff.sh 不出交接词。
阶段 4 收尾不给交接词，收尾出口与部署前跑 handoff.sh <FEAT_WT> 4，只做检查。

--design（方案设计收尾，handoff.sh 0 调）：
  D1 设计文档不预写实现代码：不出现 ```python 代码块、不出现以 def / class 开头的行；写行为、边界、验证命令与预期输出
  D2 设计五样各有一节且不空：数据怎么存 / 状态怎么流转 / 异常怎么处置 / 存量数据怎么迁 / 这次设计消掉了什么
     （节名照 agent-framework/templates/design.md；写成「- 数据怎么存：…」这样带内容的列表项也算）；不涉及写「无」，不留「（主线填」
  D3 「业界做法」一节有来源链接（http 开头）；搜过没有可借鉴的写「搜过：<关键词>；没有可借鉴的」
  D4 设计文档网页版与设计文档一致：同目录同名 .html 的正文要等于 doc_html.py 对当前设计文档的输出，改了设计就重跑它，不手改网页
  D5 「页面原型：」一行（或同名一节）：不改页面写「无」；否则写同目录的 <name>-mockup.html 文件名且文件在盘上（用真实样本画的可打开页面，直接发给用户，不截图）
阶段 >= 1：
  R1 交付记录第 2 段（外部行为查证）不空、不留「（主线填」、不写「确认无误」；不碰外部系统写一句「本次不涉及」，
     否则每条（- 开头；没有列表就整段）写出证据在哪：日期时间、报告或日志路径、文件:行、库 / 日志 / 实测 之一
  R2 交付记录第 3 段写本阶段子代理路线（本端模型或 DSH，带用户原话）
  R3 验收清单网页版与清单一致：网页正文要等于 doc_html.py 对当前清单的输出，清单改了就重跑它，不手改网页
  R4 每段自足：交付记录、验收清单、决策记录、.dispatch 下工单（orders、tasks）与回执（receipts）在引文与反引号之外
     不出现「之前说的」「如前所述」「上面说的」「前面说的」「刚才」，改成直接写出所指的事实、文件或条目号
  提示（不影响退出码）：交付记录与验收清单有 30 字以上的句子逐字相同——清单自包含，交付记录第 1 段只写用户原话与范围由来
阶段 >= 2：R5 交付记录第 6 段（实现摘要）不空、不留「（主线填」
  R10 交付记录第 7 段（撤回）不空、不留「（主线填」；本批相对分叉点改了 app/db_init.py 或 app/ 下 .py 新增行里有建表改表语句时，
      这一段要写「补救」（哪些表与数据回滚代码后回不去、怎么补）
阶段 >= 3：
  R6 交付记录第 5 段（审查结论）不空、不留「（主线填」
  R7 第 5 段写「分界判定」一句；change_tier.py 批次级判完整时另要四类专项审各一句：静默失败 / 代码质量 / 测试判别力 /
     多写了清单没要求的东西（或写对应角色名），派了写派了谁，不派写理由
  R8 两套后段都做综合审：delivery-records/reviews/ 下要有 *-crossmodel-review*.md（额度不可用时交付记录写「未送审」与原因）
阶段 4：R9 第 5 段写教训沉淀去了哪：含「教训」的一项，冒号后写落进哪几个 lessons/ 文件或「本次无新坑」

文件定位：分支名去掉 feat- / fix- / chore- 即 RECORD_PREFIX；交付记录 delivery-records/specs/<RECORD_PREFIX>.md，
验收清单同目录 <RECORD_PREFIX>-acceptance.md 与 .html，决策记录 delivery-records/decisions/ 下唯一一份 .md。

exit 0 = 全过；2 = 参数错 / 文件找不到；3 = 有不合规项
"""
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import change_tier
import follow_worktree
from doc_html import render

REPO = Path(__file__).resolve().parents[2]
GIT = shutil.which("git") or "git"
BASH = shutil.which("bash") or "bash"
MODE_ARGC = 2
STAGES = ("1", "2", "3", "4")
STAGE_IMPL = 2
STAGE_REVIEW = 3
STAGE_WRAPUP = 4
SECTION_EXTERNAL = 2
SECTION_ROUTE = 3
SECTION_REVIEW = 5
SECTION_IMPL = 6
SECTION_ROLLBACK = 7
OVERLAP_MIN = 30
PLACEHOLDER = "（主线填"
NUMBERED_SECTION = re.compile(r"^##\s+(\d+)\.")
HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
EVIDENCE = re.compile(
    r"\d{4}-\d{2}-\d{2}|\d{1,2}:\d{2}|:\d+|[\w./-]+\.(?:md|log|py|sqlite|db|json|txt|csv|sh|html|pine)\b"
    r"|报告|日志|库|实测|实跑|官方")
NOT_INVOLVED = "本次不涉及"
ROUTE_WORDS = re.compile(r"本端|DSH|DeepSeek")
SCHEMA_LINE = re.compile(r"^\+.*\b(?:CREATE\s+(?:UNIQUE\s+)?(?:TABLE|INDEX)|ALTER\s+TABLE|ADD\s+COLUMN|DROP\s+(?:TABLE|COLUMN))\b",
                         re.IGNORECASE | re.MULTILINE)
SELF_CONTAINED = re.compile(r"之前说的|如前所述|上面说的|前面说的|刚才")
QUOTED = re.compile("「[^」\n]*」|\u201c[^\u201d\n]*\u201d|`[^`\n]*`")
SENTENCE_SPLIT = re.compile(r"[。；！？\n]")
DESIGN_CODE = re.compile(r"^```\s*(?:python|py)\b|^(?:async\s+)?def\s+\w+\s*\(|^class\s+\w+[(:]", re.MULTILINE)
DESIGN_FIVE = (
    ("数据怎么存", re.compile(r"数据怎么存"), "数据怎么存"),
    ("状态怎么流转", re.compile(r"状态怎么流转"), "状态怎么流转"),
    ("异常怎么处置", re.compile(r"异常怎么处置"), "异常怎么处置"),
    ("存量数据怎么迁", re.compile(r"存量(?:数据)?怎么迁"), "存量数据"),
    ("这次设计消掉了什么", re.compile(r"消掉了什么"), "消掉了什么"),
)
DESIGN_PRACTICE = re.compile(r"业界做法")
PRACTICE_SOURCE = re.compile(r"https?://|搜过[：:].+没有可借鉴")
DESIGN_MOCKUP = re.compile(r"页面原型")
MOCKUP_LINE = re.compile(r"^\s*(?:[-*]\s*)?(?:\*\*)?页面原型(?:\*\*)?\s*[：:]\s*(.*)$", re.MULTILINE)
MOCKUP_FILE = re.compile(r"[\w.-]+-mockup\.html")
MOCKUP_NONE = re.compile(r"^\s*(?:[-*]\s*)?无\s*[。.]?\s*$", re.MULTILINE)
DESIGN_ITEM = r"^[-*]\s+(?:\[[^\]]*\]\s*)?(?:\*\*)?[^：:\n]{{0,6}}{label}[^：:\n]{{0,6}}(?:\*\*)?[：:]\s*\S"
REVIEW_KINDS = (
    ("静默失败", re.compile(r"静默失败|silent-failure-reviewer")),
    ("代码质量与意图偏离", re.compile(r"代码质量|correctness-reviewer")),
    ("测试判别力", re.compile(r"判别力|test-power-reviewer")),
    ("多写了清单没要求的东西", re.compile(r"多写|complexity-reviewer")),
)
LESSON_ITEM = re.compile(r"教训[^：:\n]*[：:]\s*(\S.*)?$")


def read(path):
    return Path(path).read_text(encoding="utf-8")


def numbered_sections(text):
    sections, current = {}, None
    for line in text.splitlines():
        if m := NUMBERED_SECTION.match(line):
            current = int(m.group(1))
            sections[current] = []
        elif line.startswith(("# ", "## ")):
            current = None
        elif current is not None:
            sections[current].append(line)
    return sections


def heading_blocks(text):
    blocks, current = [], None
    for line in text.splitlines():
        if m := HEADING.match(line):
            current = (len(m.group(1)), m.group(2), [])
            blocks.append(current)
        elif current is not None:
            current[2].append(line)
    return blocks


def block_body(blocks, idx):
    level, _, lines = blocks[idx]
    body = list(lines)
    for nxt_level, title, nxt_lines in blocks[idx + 1:]:
        if nxt_level <= level:
            break
        body += [title, *nxt_lines]
    return "\n".join(body).strip()


def filled(lines):
    body = "\n".join(lines).strip()
    return bool(body) and PLACEHOLDER not in body


def design_fails(path):
    text = read(path)
    fails = [f"{path}:{text[:m.start()].count(chr(10)) + 1}: 设计文档预写了实现代码「{m.group(0).strip()}」"
             "（设计写行为、边界、验证命令与预期输出，代码由实现者按 TDD 写；删掉代码，改成行为描述）"
             for m in DESIGN_CODE.finditer(text)]
    blocks = heading_blocks(text)
    for name, pattern, label in DESIGN_FIVE:
        if re.search(DESIGN_ITEM.format(label=label), text, re.MULTILINE):
            continue
        hits = [i for i, (_, title, _) in enumerate(blocks) if pattern.search(title)]
        if not hits:
            fails.append(f"{path}: 设计文档缺「{name}」一节（照 agent-framework/templates/design.md 的节名补上；不涉及写「无」）")
            continue
        body = block_body(blocks, hits[0])
        if not body or PLACEHOLDER in body:
            fails.append(f"{path}: 「{name}」一节为空或仍是骨架占位（写定稿内容；不涉及写「无」）")
    hits = [i for i, (_, title, _) in enumerate(blocks) if DESIGN_PRACTICE.search(title)]
    if not hits:
        fails.append(f"{path}: 设计文档缺「业界做法」一节（摆方案前上网搜同类问题业界怎么解决，做法与来源链接写进这一节）")
    else:
        body = block_body(blocks, hits[0])
        if PLACEHOLDER in body or not PRACTICE_SOURCE.search(body):
            fails.append(f"{path}: 「业界做法」一节没有来源链接（写查到的做法与链接；搜过没有可借鉴的写「搜过：<关键词>；没有可借鉴的」）")
    return fails + mockup_fails(path, blocks) + html_fails(path, "设计文档")


def mockup_fails(path, blocks):
    line = MOCKUP_LINE.search(read(path))
    hits = [i for i, (_, title, _) in enumerate(blocks) if DESIGN_MOCKUP.search(title)]
    if line:
        body = line.group(1).strip()
    elif hits:
        body = block_body(blocks, hits[0])
    else:
        return [f"{path}: 设计文档缺「页面原型：」一行（改页面外观或交互的写同目录原型文件名 <name>-mockup.html，不改页面写「无」）"]
    if not body or PLACEHOLDER in body:
        return [f"{path}: 「页面原型」为空或仍是骨架占位（写原型文件名与用户确认原话，不改页面写「无」）"]
    names = MOCKUP_FILE.findall(body)
    if not names:
        if MOCKUP_NONE.search(body):
            return []
        return [f"{path}: 「页面原型」没写原型文件名（用真实样本出 <name>-mockup.html 放设计文档同目录、直接发给用户打开，不截图；不改页面写「无」）"]
    folder = Path(path).parent
    return [f"{path}: 「页面原型」写的 {name} 不在 {folder} 下（原型页面跟设计文档放同一目录、一起提交）"
            for name in names if not (folder / name).is_file()]


def git_out(wt, *args):
    return subprocess.run([GIT, "-C", str(wt), *args], capture_output=True, text=True, check=False).stdout


def record_paths(wt):
    branch = git_out(wt, "branch", "--show-current").strip()
    prefix = re.sub(r"^(?:feat|fix|chore)-", "", branch)
    specs = wt / "delivery-records" / "specs"
    decisions = sorted((wt / "delivery-records" / "decisions").glob("*.md"))
    return specs / f"{prefix}.md", specs / f"{prefix}-acceptance.md", decisions[0] if len(decisions) == 1 else None


def external_fails(rec, lines):
    body = "\n".join(lines).strip()
    if not filled(lines):
        return [f"{rec}: 第 2 段（外部行为查证）为空或仍是骨架占位（写查了什么、真实行为、证据在哪；不碰外部系统写「本次不涉及」）"]
    fails = []
    if "确认无误" in body:
        fails.append(f"{rec}: 第 2 段写了「确认无误」（改成逐条写假设、真实行为与证据：日志行、库里的值、实测时间）")
    if NOT_INVOLVED in body:
        return fails
    bullets = [line for line in lines if line.startswith("- ")] or [body]
    fails += [f"{rec}: 第 2 段这条没写证据在哪「{item[:40]}」（补上日志行、报告路径、库里的值或实测时间）"
              for item in bullets if not EVIDENCE.search(item)]
    return fails


def html_fails(doc, label="验收清单"):
    html_path = Path(doc).with_suffix(".html")
    if not html_path.is_file():
        return [f"{html_path}: {label}网页版不存在（跑 agent-framework/scripts/doc_html.py {doc} 生成）"]
    if render(read(doc).splitlines()) not in read(html_path):
        return [f"{html_path}: 网页版与当前{label}不一致（{label}改过就重跑 doc_html.py {doc}，不手改网页）"]
    return []


def self_contained_fails(paths):
    fails = []
    for path in paths:
        for no, line in enumerate(read(path).splitlines(), 1):
            if m := SELF_CONTAINED.search(QUOTED.sub("", line)):
                fails.append(f"{path}:{no}: 出现「{m.group(0)}」这类指代（外部审查方看不到对话，直接写出所指的事实、文件或条目号）")
    return fails


def overlap_hints(rec_text, acc_text):
    acc_flat = re.sub(r"\s+", "", acc_text)
    seen = set()
    for sentence in SENTENCE_SPLIT.split(rec_text):
        flat = re.sub(r"\s+|^[-*>#\d.]+", "", sentence)
        if len(flat) >= OVERLAP_MIN and flat in acc_flat and flat not in seen:
            seen.add(flat)
            yield f"提示: 交付记录与验收清单逐字重合「{flat[:40]}…」（清单自包含，交付记录不复述清单；确属引用就留着）"


def crossmodel_fails(wt, rec_text):
    if not list((wt / "delivery-records" / "reviews").glob("*-crossmodel-review*.md")) and "未送审" not in rec_text:
        return ["delivery-records/reviews/ 下没有综合审报告（两套后段都做 phase-2-build-review.md 第 10 步综合审；"
                "额度不可用时交付记录写「第 N 轮未送审 + 原因」）"]
    return []


def review_fails(wt, rec, lines):
    if not filled(lines):
        return [f"{rec}: 第 5 段（审查结论）为空或仍是骨架占位（照骨架写分界判定、专项审、综合审、决策复核）"]
    tier, _, _, _, errors = change_tier.judge(wt)
    if errors:
        return [f"change_tier.py 入口登记不全: {'; '.join(errors)}"]
    body = "\n".join(lines)
    fails = [] if "分界判定" in body else [f"{rec}: 第 5 段没写「分界判定」一句（写「分界判定：{tier}，依据 …」）"]
    if tier == "FULL":
        fails += [f"{rec}: 第 5 段缺「{name}」那一类的结论（分界判完整，写派了谁，或不派及理由）"
                  for name, pattern in REVIEW_KINDS if not pattern.search(body)]
    return fails


def rollback_fails(wt, rec, lines):
    if not filled(lines):
        return [f"{rec}: 第 7 段（撤回）为空或仍是骨架占位（写回滚代码后数据能不能恢复原样；不改表、不迁数据写「回滚代码即可恢复」）"]
    base = git_out(wt, "merge-base", "main", "HEAD").strip()
    names = git_out(wt, "diff", "--name-only", base).split() if base else []
    schema = "app/db_init.py" in names or bool(SCHEMA_LINE.search(git_out(wt, "diff", base, "--", "app/*.py") if base else ""))
    if schema and "补救" not in "\n".join(lines):
        return [f"{rec}: 本批改了表结构，第 7 段要写「补救」：哪些表与数据回滚代码后回不去、怎么补"]
    return []


def lesson_fails(rec, lines):
    items = [m for line in lines if (m := LESSON_ITEM.search(line))]
    if not items or not items[-1].group(1):
        return [f"{rec}: 第 5 段没写教训沉淀去了哪（加一项「教训沉淀：落进 lessons/ 哪几个文件各几条」或「本次无新坑」）"]
    return []


def stage_fails(wt, stage):
    rec, acc, dec = record_paths(wt)
    missing = [str(p) for p in (rec, acc) if not p.is_file()]
    if missing:
        return None, ["找不到 " + " / ".join(missing) + "（文件名以 RECORD_PREFIX 开头，照 wt-prepare.sh 建的骨架）"]
    rec_text = read(rec)
    sections = numbered_sections(rec_text)
    fails = external_fails(rec, sections.get(SECTION_EXTERNAL, []))
    if not ROUTE_WORDS.search("\n".join(sections.get(SECTION_ROUTE, []))):
        fails.append(f"{rec}: 第 3 段没写验收清单阶段子代理走本端模型还是 DSH（写结论与用户原话）")
    fails += html_fails(acc)
    dispatch = wt / ".dispatch"
    docs = [rec, acc, *([dec] if dec else []),
            *(p for sub in ("orders", "tasks", "receipts") for p in sorted((dispatch / sub).glob("*.md")))]
    fails += self_contained_fails(docs)
    if stage >= STAGE_IMPL and not filled(sections.get(SECTION_IMPL, [])):
        fails.append(f"{rec}: 第 6 段（实现摘要）为空或仍是骨架占位（照骨架填本批实现了什么、对应清单第几条）")
    if stage >= STAGE_IMPL:
        fails += rollback_fails(wt, rec, sections.get(SECTION_ROLLBACK, []))
    if stage >= STAGE_REVIEW:
        fails += review_fails(wt, rec, sections.get(SECTION_REVIEW, []))
        fails += crossmodel_fails(wt, rec_text)
    if stage == STAGE_WRAPUP:
        fails += lesson_fails(rec, sections.get(SECTION_REVIEW, []))
    return list(overlap_hints(rec_text, read(acc))), fails


def main():
    args = sys.argv[1:]
    if len(args) == MODE_ARGC and args[0] == "--design":
        if not Path(args[1]).is_file():
            print("ERROR: 设计文档不存在: " + args[1], file=sys.stderr)
            return 2
        hints, fails = [], design_fails(args[1])
    elif len(args) == MODE_ARGC and args[1] in STAGES:
        wt = Path(args[0]).resolve()
        if not (wt / ".git").exists():
            print("ERROR: 不是工作区: " + str(wt), file=sys.stderr)
            return 2
        hints, fails = stage_fails(wt, int(args[1]))
        if hints is None:
            print("ERROR: " + fails[0], file=sys.stderr)
            return 2
    else:
        print("usage: check_records.py <FEAT_WT> <1|2|3|4> | check_records.py --design <设计文档.md>", file=sys.stderr)
        return 2
    for hint in hints:
        print(hint)
    for fail in fails:
        print("FAIL: " + fail)
    print("[check-records] " + ("不合规 " + str(len(fails)) + " 项" if fails else "格式要件全过（内容判断仍归人）"))
    return 3 if fails else 0


if __name__ == "__main__":
    follow_worktree.follow(__file__)
    sys.exit(main())
