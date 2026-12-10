"""check_review_receipt.py <FEAT_WT> <工单.md> <回执或草稿.md> <模板.md>

审核经理回执 (工单类型 review / crossmodel) 的内容校验, 由 dispatch-manager.sh 的 --check / --check-draft 调用:
  1. 模板 review-receipt.md 的 ## 节全在、次序不变; 不留「（待填）」「（脚本填）」
  2. 「## 状态」首行以「完成」或「卡住」开头; 卡住时 3、4 不查
  3. review / crossmodel: 「## 校验」写了一份存在的核实报告 (finding-verifier-report.md) 路径,
     <FEAT_WT>/.dispatch/check-findings-runs.log 里这份报告最后一次 --verify 是 exit=0;
     「## 处置建议」每行以「- 修复 / 接受 / 等待 / 驳回」开头, 没有 finding 时整节写「无」
Exit: 0 = 全过; 2 = 参数错或文件不存在; 6 = 有不合格 (逐条打印在哪、该怎么改)
"""
import os
import re
import sys

import follow_worktree

PLACEHOLDER_RE = re.compile(r"（待填|（脚本填")
HEAD_RE = re.compile(r"^## (.+?)\s*$", re.MULTILINE)
VERIFIER_RE = re.compile(r"(/\S*finding-verifier-report\.md)")
DECISION_LINE_RE = re.compile(r"^- (修复|接受|等待|驳回)\s")
TYPE_RE = re.compile(r"-(review|crossmodel)\.md$")
RUNS_LOG = os.path.join(".dispatch", "check-findings-runs.log")
USAGE_ARGC = 5
RUN_FIELDS = 5


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def sections(text):
    heads = list(HEAD_RE.finditer(text))
    out = {}
    for i, m in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        out[m.group(1)] = text[m.end():end].strip()
    return [m.group(1) for m in heads], out


def last_verify_exit(wt, report):
    path = os.path.join(wt, RUNS_LOG)
    if not os.path.isfile(path):
        return None
    code = None
    for line in read(path).splitlines():
        cells = line.split("\t")
        if len(cells) >= RUN_FIELDS and cells[2] == "verify" and os.path.realpath(cells[3]) == os.path.realpath(report):
            code = cells[4]
    return code


def check(wt, receipt, template):
    errors = []
    tpl_order, _ = sections(read(template))
    names, secs = sections(read(receipt))
    missing = [n for n in tpl_order if n not in secs]
    if missing:
        errors.append(f"缺节: {'、'.join(missing)} (节名照 {template})")
    elif [n for n in names if n in tpl_order] != tpl_order:
        errors.append(f"节的次序与模板不一致 (照 {template})")
    if PLACEHOLDER_RE.search(read(receipt)):
        errors.append("还有「（待填）」或「（脚本填）」占位: 换成实际内容, 不适用的写依据")
    status = next((s.strip() for s in secs.get("状态", "").splitlines() if s.strip()), "")
    if not status.startswith(("完成", "卡住")):
        errors.append("「## 状态」首行要以「完成」或「卡住」开头")
    if errors or status.startswith("卡住"):
        return errors
    found = VERIFIER_RE.findall(secs.get("校验", ""))
    report = next((p for p in found if os.path.isfile(p)), None)
    if report is None:
        errors.append("「## 校验」没写存在的核实报告绝对路径 (…/finding-verifier-report.md)")
    else:
        code = last_verify_exit(wt, report)
        if code != "exit=0":
            errors.append(f"核实报告 {report} 最后一次 check_findings.py --verify 不是 exit=0 (记录: {code or '没跑过'}): "
                          "让核实角色改到 --verify exit 0 再写回执")
    body = [ln.strip() for ln in secs.get("处置建议", "").splitlines() if ln.strip()]
    if body != ["无"]:
        bad = [ln for ln in body if not DECISION_LINE_RE.match(ln)]
        if bad:
            errors.append(f"「## 处置建议」这几行不是「- 修复 / 接受 / 等待 / 驳回 <编号>」开头: {bad[0][:40]} 等 {len(bad)} 行")
    return errors


def main(argv):
    if len(argv) != USAGE_ARGC - 1:
        print(__doc__, file=sys.stderr)
        return 2
    wt, order, receipt, template = argv
    for p in (order, receipt, template):
        if not os.path.isfile(p):
            print(f"ERROR: 文件不存在: {p}", file=sys.stderr)
            return 2
    if not TYPE_RE.search(os.path.basename(order)):
        print(f"ERROR: 不是审核经理的工单 (review / crossmodel): {order}", file=sys.stderr)
        return 2
    errors = check(wt, receipt, template)
    for e in errors:
        print(f"ERROR: {os.path.basename(receipt)} {e}")
    return 6 if errors else 0


if __name__ == "__main__":
    follow_worktree.follow(__file__)
    sys.exit(main(sys.argv[1:]))
