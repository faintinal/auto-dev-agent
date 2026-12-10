"""check_dispatch_batch.py refs <验收清单> <任务文件>...
       check_dispatch_batch.py review <FEAT_WT> <本轮比对基准提交> <本批角色逗号分隔>

batch-dispatch.sh 调用的整批校验, 打印以 MISS 开头的行即不通过, 其余行是说明。

refs: 任务文件里「清单第 N 条」的条目号在验收清单里都有 (先 grep 清单原文核对编号再写)。

review: 第 3 阶段必派表按本轮 diff 机械判 (本轮 = <比对基准>..工作区, 含未提交改动与未跟踪文件;
mutations/、delivery-records/、.dispatch/ 不计), 命中就必派, 本批缺了打印 MISS 与命中的 文件:行:
  silent-failure-reviewer  非测试 .py 改动行里有 try / except、告警调用 (名字含 alert 或 notify(…))、
                           warning 及以上日志调用或日志级别设置
  test-power-reviewer      tests/ 下新增了 def test_, 或删改了既有断言行 (assert / .assert_*( / pytest.raises()
  correctness-reviewer     改动行有建表改表语句或改了 app/db_init.py、改了 *state_machine* 文件、
                           改动行有事务边界 (BEGIN / .commit( / .rollback( / with …conn…:)、或改了 3 个以上 app/ 下非测试 .py
  complexity-reviewer      新增文件, 或净删除超过 50 行
  四个全派                 本轮改动 (<比对基准>..工作区) 按 change_tier.py 判完整
表是下限: 表外裁量项照常判, 不确定就派。

exit 0 = 全过; 1 = 有 MISS; 2 = 参数错
"""
import os
import re
import shutil
import subprocess
import sys

import change_tier
import follow_worktree

GIT = shutil.which("git") or "git"
ITEM_RE = re.compile(r"\*\*(\d+)\.\*\*")
CLAUSE_REF_RE = re.compile(r"清单第\s*([0-9０-９\s、,，\-–~至和及]+?)\s*条")
RANGE_RE = re.compile(r"(\d+)\s*[-–~至]\s*(\d+)")
EXCLUDED = ("mutations/", "delivery-records/", ".dispatch/")
TRY_RE = re.compile(r"^\s*(?:try\s*:|except\b)")
ALERT_RE = re.compile(r"\b\w*alert\w*\s*\(|\bnotify\s*\(", re.IGNORECASE)
LOG_RE = re.compile(r"\b(?:logger|logging|log|LOGGER)\.(?:warning|warn|error|exception|critical)\s*\(|\.setLevel\s*\(|"
                    r"logging\.(?:DEBUG|INFO|WARNING|ERROR|CRITICAL)\b")
TEST_DEF_RE = re.compile(r"^\s*(?:async\s+)?def\s+test_")
ASSERT_RE = re.compile(r"^\s*assert\b|\.assert_\w+\(|pytest\.raises\(")
SCHEMA_RE = re.compile(r"\b(?:CREATE\s+(?:UNIQUE\s+)?(?:TABLE|INDEX)|ALTER\s+TABLE|ADD\s+COLUMN|DROP\s+(?:TABLE|COLUMN))\b", re.IGNORECASE)
TXN_RE = re.compile(r"\bBEGIN(?:\s+IMMEDIATE|\s+EXCLUSIVE)?\b|\.commit\s*\(|\.rollback\s*\(|^\s*with\s+[\w.]*conn[\w.]*\s*:")
MAX_NET_DELETED = 50
MIN_MODULES = 3
REVIEW_ARGS = 3
EVIDENCE_SHOWN = 3
ROLES = ("silent-failure-reviewer", "test-power-reviewer", "correctness-reviewer", "complexity-reviewer")


def git(wt, *args):
    return subprocess.run([GIT, "-C", wt, *args], capture_output=True, text=True, check=False).stdout


def expand_numbers(text):
    text = text.translate(str.maketrans("０１２３４５６７８９", "0123456789"))
    nums = set()
    for a, b in RANGE_RE.findall(text):
        if int(a) <= int(b) <= int(a) + 500:
            nums.update(range(int(a), int(b) + 1))
    nums.update(int(n) for n in re.findall(r"\d+", RANGE_RE.sub(" ", text)))
    return nums


def check_refs(acceptance, tasks):
    with open(acceptance, encoding="utf-8") as f:
        items = {int(n) for n in ITEM_RE.findall(f.read())}
    misses = []
    for task in tasks:
        with open(task, encoding="utf-8") as f:
            for lineno, line in enumerate(f, 1):
                for ref in CLAUSE_REF_RE.findall(line):
                    missing = sorted(expand_numbers(ref) - items)
                    if missing:
                        misses.append(f"MISS {os.path.basename(task)}:{lineno} 引用「清单第 {ref.strip()} 条」, "
                                      f"验收清单没有第 {missing} 条: 先 grep 清单原文核对编号")
    return misses


class Diff:
    def __init__(self, wt, base):
        self.added, self.removed, self.new_files, self.old_files = {}, {}, set(), set()
        self.parse(git(wt, "diff", "-U0", "--no-color", "--no-ext-diff", base))
        for rel in git(wt, "ls-files", "--others", "--exclude-standard").split():
            if rel.startswith(EXCLUDED):
                continue
            self.new_files.add(rel)
            path = os.path.join(wt, rel)
            with open(path, encoding="utf-8", errors="replace") as f:
                self.added[rel] = list(enumerate(f.read().splitlines(), 1))

    def parse(self, out):
        old = new = None
        old_no = new_no = 0
        for line in out.splitlines():
            if line.startswith("--- "):
                old = line[6:] if line.startswith("--- a/") else None
            elif line.startswith("+++ "):
                new = line[6:] if line.startswith("+++ b/") else None
                if new is None and old:
                    self.old_files.add(old)
                elif old is None and new:
                    self.new_files.add(new)
            elif line.startswith("@@"):
                m = re.match(r"^@@ -(\d+)(?:,\d+)? \+(\d+)", line)
                old_no, new_no = int(m.group(1)), int(m.group(2))
            elif line.startswith("-") and old:
                self.keep(self.removed, old, old_no, line[1:])
                old_no += 1
            elif line.startswith("+") and new:
                self.keep(self.added, new, new_no, line[1:])
                new_no += 1

    @staticmethod
    def keep(store, rel, lineno, text):
        if not rel.startswith(EXCLUDED):
            store.setdefault(rel, []).append((lineno, text))

    def files(self):
        return set(self.added) | set(self.removed) | {f for f in self.new_files if not f.startswith(EXCLUDED)}

    def hits(self, pattern, select):
        found = []
        for store in (self.added, self.removed):
            for rel, rows in store.items():
                if select(rel):
                    found.extend(f"{rel}:{n} {t.strip()[:60]}" for n, t in rows if pattern.search(t))
        return found


def is_code(rel):
    return rel.endswith(".py") and not rel.startswith("tests/")


def is_test(rel):
    return rel.startswith("tests/") and rel.endswith(".py")


def silent_failure(d):
    return [("异常捕获 / 告警 / 日志级别", d.hits(TRY_RE, is_code) + d.hits(ALERT_RE, is_code) + d.hits(LOG_RE, is_code))]


def test_power(d):
    def count(store):
        return sum(1 for rel, rows in store.items() if is_test(rel) for _, t in rows if TEST_DEF_RE.search(t))
    added = count(d.added)
    removed_asserts = [f"{rel}:{n} {t.strip()[:60]}" for rel, rows in d.removed.items() if is_test(rel)
                       for n, t in rows if ASSERT_RE.search(t)]
    new = [f"tests/ 新增 {added} 个测试"] if added else []
    return [("新增了测试", new), ("改了既有测试断言", removed_asserts)]


def correctness(d):
    files = d.files()
    schema = d.hits(SCHEMA_RE, is_code) + sorted(f for f in files if f == "app/db_init.py")
    state = sorted(f for f in files if is_code(f) and "state_machine" in f)
    modules = sorted(f for f in files if f.startswith("app/") and is_code(f))
    many = [f"改了 {len(modules)} 个模块: {', '.join(modules[:5])}"] if len(modules) >= MIN_MODULES else []
    return [("schema", schema), ("状态机", state), ("事务边界", d.hits(TXN_RE, is_code)), ("跨 3 个以上模块", many)]


def complexity(d):
    new = sorted(f for f in d.new_files if not f.startswith(EXCLUDED))
    net = sum(len(v) for v in d.removed.values()) - sum(len(v) for v in d.added.values())
    deleted = [f"净删除 {net} 行"] if net > MAX_NET_DELETED else []
    return [("新增文件", new), (f"净删除超过 {MAX_NET_DELETED} 行", deleted)]


def tier_hit(wt, base):
    tier, reasons, _, _, errors = change_tier.judge(wt, round_mode=True, since=base)
    if errors:
        print("ERROR: " + "; ".join(errors), file=sys.stderr)
        raise SystemExit(2)
    return [r.split(" ", 2)[1] for r in reasons] if tier == "FULL" else []


def check_review(wt, base, roles):
    d = Diff(wt, base)
    present = set(roles.split(","))
    lines = []
    money_files = tier_hit(wt, base)
    rules = {"silent-failure-reviewer": silent_failure(d), "test-power-reviewer": test_power(d),
             "correctness-reviewer": correctness(d), "complexity-reviewer": complexity(d)}
    for role in ROLES:
        reasons = [(name, ev) for name, ev in rules[role] if ev]
        if money_files:
            reasons.append(("本轮改动判完整四个全派", money_files))
        if not reasons:
            lines.append(f"必派表 {role}: 本轮没命中, 按裁量判")
            continue
        detail = "; ".join(f"{name}({len(ev)} 处, 例 {' | '.join(ev[:EVIDENCE_SHOWN])})" for name, ev in reasons)
        if role in present:
            lines.append(f"必派表 {role}: 命中 {detail}")
        else:
            lines.append(f"MISS 必派表命中 {role} 但本批没有: {detail}; 用 dispatch-task-skeleton.sh 补出 {role} 任务文件一起派")
    return lines


def main(argv):
    if argv[:1] == ["refs"] and argv[1:]:
        lines = check_refs(argv[1], argv[2:])
    elif len(argv) == REVIEW_ARGS + 1 and argv[0] == "review":
        lines = check_review(*argv[1:])
    else:
        print(__doc__, file=sys.stderr)
        return 2
    for line in lines:
        print(line)
    return 1 if any(line.startswith("MISS") for line in lines) else 0


if __name__ == "__main__":
    follow_worktree.follow(__file__)
    sys.exit(main(sys.argv[1:]))
