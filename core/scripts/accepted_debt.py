"""accepted_debt.py <FEAT_WT> <lint|standards> <gate log>

门禁报出阻断项后调用：剩余阻断项全部落在验收清单「已知代价」节登记的文件上、
逐文件逐类条数与登记完全相等时判放行。

登记写在「已知代价」节某条编号判据内，该条同时写明「用户 YYYY-MM-DD 批准」，一行一个文件
（主线先行决定时写「主线 YYYY-MM-DD 决定，待决策复核」，照常放行并逐条打印待复核，决策复核时交用户改成批准）：
  门禁放行: app/x.py | lint: BLE001=2, I001=1 | 写法: C1=6, P29=1
某道门禁对该文件没有登记的类别，期望条数为 0；缺哪一段就当那道门禁期望为 0。

验收清单按 review-packet.sh 同一规则找：delivery-records/specs/ 下文件名含工作区短名的
*acceptance*.md 取最新，找不到再取任意 *acceptance*.md 最新。

exit 0 = 剩余阻断项与登记逐文件逐类相等；2 = 参数错 / 日志读不了；3 = 没登记或对不上
"""
import re
import sys
from collections import Counter
from pathlib import Path

ARGC = 4
FULL_MARK = "===== 全量明细 ====="
LINT_MARK = "===== 改动文件的问题 ====="
LINT_HIT = re.compile(r"^(\S+?\.py):\d+:\d+: ([A-Z]+[0-9]+)\b")
STD_GROUP = re.compile(r"^ {2}(\S+) .*: (?:共 )?\d+")
STD_ITEM = re.compile(r"^ {6}(\S.*)$")
ITEM_RE = re.compile(r"^\*\*(\d+)\.\*\*")
APPROVED = re.compile(r"用户\s*\d{4}-\d{2}-\d{2}\s*批准")
PENDING = re.compile(r"主线\s*\d{4}-\d{2}-\d{2}\s*决定[，,]?\s*待决策复核")
DECL = re.compile(r"^门禁放行:\s*(\S+)\s*(.*)$")
PART = re.compile(r"\|\s*(lint|写法):\s*([^|]*)")
PAIR = re.compile(r"^([A-Z]+[0-9]+)=(\d+)$")
GATE_PART = {"lint": "lint", "standards": "写法"}


def find_acceptance(wt):
    key = wt.name
    for prefix in ("feat-", "fix-", "chore-"):
        key = key.removeprefix(prefix)
    specs = wt / "delivery-records" / "specs"
    for pattern in (f"*{key}*acceptance*.md", "*acceptance*.md"):
        found = sorted(specs.glob(pattern), key=lambda p: p.stat().st_mtime, reverse=True)
        if found:
            return found[0]
    return None


def known_cost_items(text):
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines) if re.match(r"^#+\s*已知代价", line)), None)
    if start is None:
        return []
    section = []
    for line in lines[start + 1:]:
        if re.match(r"^#{1,2}\s", line):
            break
        section.append(line)
    items, current = [], None
    for line in section:
        if ITEM_RE.match(line.strip()):
            current = [line]
            items.append(current)
        elif current is not None:
            current.append(line)
    return items


def parse_declarations(text, gate):
    expected, errors, pending = {}, [], []
    for item in known_cost_items(text):
        decls = [(m.group(1), m.group(2)) for line in item if (m := DECL.match(line.strip()))]
        if not decls:
            continue
        head = ITEM_RE.match(item[0].strip()).group(1)
        body = "\n".join(item)
        if not APPROVED.search(body):
            if not PENDING.search(body):
                errors.append(f"已知代价第 {head} 条登记了门禁放行, 但没写「用户 YYYY-MM-DD 批准」或「主线 YYYY-MM-DD 决定，待决策复核」")
                continue
            pending.append(head)
        for path, rest in decls:
            counts = Counter()
            for name, body in PART.findall(rest):
                if name != GATE_PART[gate]:
                    continue
                for raw in filter(None, (s.strip() for s in body.split(","))):
                    m = PAIR.match(raw)
                    if not m:
                        errors.append(f"已知代价第 {head} 条 {path} 的登记写法认不出: {raw}")
                        continue
                    counts[m.group(1)] += int(m.group(2))
            expected[path] = expected.get(path, Counter()) + counts
    return expected, errors, pending


def lint_hits(log):
    text = log.split(LINT_MARK, 1)[1] if LINT_MARK in log else ""
    return Counter((m.group(1), m.group(2)) for line in text.splitlines() if (m := LINT_HIT.match(line)))


def standards_block_lines(log):
    if FULL_MARK in log:
        lines = log.split(FULL_MARK, 1)[1].splitlines()
        start = next((i for i, line in enumerate(lines) if line.startswith("阻断:")), None)
    else:
        lines = log.splitlines()
        start = next((i for i, line in enumerate(lines) if line.startswith("结果: 不通过")), None)
    if start is None:
        return []
    block = []
    for line in lines[start + 1:]:
        if not line.startswith("  "):
            break
        block.append(line)
    return block


def standards_hits(log):
    hits, key = Counter(), None
    for line in standards_block_lines(log):
        if m := STD_ITEM.match(line):
            if key is not None:
                hits[(re.split(r"[:（]", m.group(1), maxsplit=1)[0], key)] += 1
        elif m := STD_GROUP.match(line):
            key = m.group(1)
    return hits


def compare(hits, expected):
    actual = {}
    for (path, code), n in hits.items():
        actual.setdefault(path, Counter())[code] += n
    fails = [f"{path} 有 {sum(c.values())} 条阻断项, 验收清单已知代价没有登记这个文件"
             for path, c in sorted(actual.items()) if path not in expected]
    for path, want in sorted(expected.items()):
        got = actual.get(path, Counter())
        if path in actual or want:
            fails += [f"{path} {code}: 登记 {want[code]} 条, 实报 {got[code]} 条"
                      for code in sorted(set(want) | set(got)) if want[code] != got[code]]
    return fails


def main():
    if len(sys.argv) != ARGC or sys.argv[2] not in GATE_PART:
        print("usage: accepted_debt.py <FEAT_WT> <lint|standards> <gate log>", file=sys.stderr)
        return 2
    wt, gate, log_path = Path(sys.argv[1]).resolve(), sys.argv[2], Path(sys.argv[3])
    try:
        log = log_path.read_text(encoding="utf-8")
    except OSError as e:
        print(f"ERROR: 门禁日志读不了: {e}", file=sys.stderr)
        return 2
    hits = lint_hits(log) if gate == "lint" else standards_hits(log)
    if not hits:
        print("[accepted-debt] 日志里没解析出阻断项, 无法核对登记")
        return 3
    acc = find_acceptance(wt)
    if acc is None:
        print("[accepted-debt] 工作区没有验收清单, 没有可放行的登记")
        return 3
    expected, errors, pending = parse_declarations(acc.read_text(encoding="utf-8"), gate)
    fails = errors + compare(hits, expected)
    print(f"[accepted-debt] 验收清单: {acc}")
    for head in pending:
        print(f"[accepted-debt] 待决策复核: 已知代价第 {head} 条是主线先行决定的放行, 决策复核时交用户确认后改成「用户 YYYY-MM-DD 批准」")
    if fails:
        for fail in fails:
            print(f"[accepted-debt] 对不上: {fail}")
        return 3
    print(f"[accepted-debt] 剩余 {sum(hits.values())} 条阻断项全部是已知代价登记的旧账, 逐文件逐类条数相等")
    return 0


if __name__ == "__main__":
    sys.exit(main())
