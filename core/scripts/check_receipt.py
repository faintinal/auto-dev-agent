"""check_receipt.py order <FEAT_WT> <工单绝对路径>
       check_receipt.py receipt <FEAT_WT> <工单绝对路径> <回执或回执草稿> <回执模板> [--dispatch-head <提交号>]
       check_receipt.py facts <FEAT_WT> <工单绝对路径> <回执草稿> <门禁日志目录> [--until <YYYY-MM-DD HH:MM:SS>]

dispatch-manager.sh 调用的工单与回执内容校验, 每条报错写明在哪、该怎么做。

facts: 回执草稿的机械字段由脚本取实际值填 (dispatch-manager.sh --fill-facts、--check-draft 开头与
  publish-artifact.sh 转正回执前调用), 每次整行重写, 开发经理不手抄也不手改。派单时刻与派单 HEAD 取回执旁的
  投递记号 <工单同名>-dispatched.txt (没有记号 exit 1); 「派单以来」= 记号时刻到填写时刻 (--until 给时到那一刻);
  门禁日志目录由调用方传 (门禁脚本都写 /tmp)。
  - 「判据脚本：」: 下面各门禁最后一次日志里的「判据版本」「判据可作出口」与 ruff 版本, 加填写时主仓库 HEAD
    与 agent-framework/scripts 有无未提交改动
  - 「- `dispatch-check.sh` 落地自检：」: <门禁日志目录>/dispatch-check-<wt 目录名>-<时间>.log 里不带 --coords 的那几次
    (GATE_RESULT mode=landing): 最后一次 exit、非 0 几次 (逐次时刻、exit 与日志)、CLAIMED / CHANGED / UNEXPECTED /
    UNTOUCHED / STAGED / EXPECT_MISS / FROZEN_CHANGED / HEAD_MOVED、日志路径
  - 「- `lint-gate.sh`：」「- `standards-gate.sh`：」(比 merge-base 的 mode=diff, coder 的 --files 不算)、
    「- `coverage-gate.sh`：」(mode=full 或 touched, 另带最后一次日志的「测试范围」行)、
    「- `test-overlap-audit.sh` 重复测试体检：」(完整后段认 mode=related; 分界判快速 TIER=FAST 时另认 --merge-only 的 mode=merge):
    <门禁日志目录>/<门禁>-<wt 目录名>-<时间>.log 末行 GATE_RESULT, 写法同上; 派单以来没跑的写「不跑」, 依据按派单以来改动 (git status 加派单 HEAD..HEAD):
    改没改 Python (lint、写法检查) / app/ 下 Python (覆盖率), 改了的写「必须跑」并由 receipt 第 2 条报错
  - 「- `coder` 绕过自检结论（照抄）：」: 「## 分组」里每个 <时间戳>-<组名>-coder.md 任务名对应的
    <wt>/.dispatch/<时间戳>-<组名>-coder/coder-report.md 里唯一那行「绕过自检：」逐组照抄 (认法同 check_report.py);
    报告不在或没有那一行的照写, 由 receipt 第 5 条报错; 「## 分组」还是「（待填）」时留「（脚本填）」等下次填
  - 「清单留痕：」: <wt>/.dispatch/mutations/ 下派单以来的 *-mutations.spec, 每份条数、同名 .results 的汇总行、
    是不是 --rerun-touched 合成的; 其中 exit 2 的各份 (汇总行 SKIP 或 ERROR 非 0、0 条或没有汇总行, 整份不并库) 里
    RESULT=RED、按全部留痕最近一次仍是 RED、不在 <wt>/mutations/ 库也没被 --drop-entry 删、
    当前代码里原文与目标用例 (def <用例名>) 都还在 (--save-history 补得进) 的条目非 0 时,
    末尾写「exit 2 清单变红未入库 <N> 条（未跑 --save-history）」 (工作区没有 mutations/ 目录时不算)
  - 「- `--rerun-touched`：」: 派单以来每份 *-rerun-touched.done 一段: exit、落在改动行上几条、目标用例本轮改过几条 (去重后几条)、本次重跑几条、
    结果汇总、从库删掉几条、DROPPED (旧版记录没有统计行的照写)
  - 「## 提交」整节: 派单 HEAD 之后有提交且工作区干净时写 HEAD 提交号与笔数; 工作区有未提交改动时 (含主线中途提交、变基过) 写 git status --short -uall 全部路径的逗号分隔
    清单 (含 mutations/) 与提交信息文件 <回执同名>-commit-msg.txt 路径
  缺这些行的节尾补上; 缺「## 门禁」「## 变异」「## 提交」节时 exit 1。

order: 投递前 (投递与 --print-prompt) 校验工单
  1. 文件名 <YYYY-MM-DD>-<HHMM>-<build|fix>.md, 放在 <FEAT_WT>/.dispatch/orders/, 首行写同一类型
  2. 「## 材料在哪」有 FEAT_WT、验收清单、交付记录、主仓库四行, 各带绝对路径 (行里写这四个词之一)
  3. fix 工单「## 干什么」只写判定与期望行为, 不写 文件:行 坐标
  4. 写了「提交 / HEAD <提交号>」的提交号在工作区存在; 「清单第 N 条」在验收清单里有第 N 条
  5. 工作区 git status 的每个路径都写进「## 材料在哪」(派发前就改过、确实要留着的文件); 其余先提交再派
  6. 不含 rg 命令、grep -P、.venv/bin/ruff、「全项目」「完整矩阵」: 检索只说按哪个符号名检索,
     确实要给命令只用 POSIX grep -E / awk, ruff 从 PATH 取, 范围写死上限与绝对路径
  7. 不含「干完回传什么」一节: 回执路径由 dispatch-manager.sh 推导
  8. fix 工单: 上一张 build / review / crossmodel 工单之后已有一张 fix 的拒绝 (一次回执处置只发一张 fix: 全部查清、全部拍板再一次发);
     「## 干什么」写了「快速改判完整」(补全批变异) 或「用户 YYYY-MM-DD 同意再发」加用户原话「」的除外
  9. 文件名时刻晚于当前时刻的拒绝: 时刻当场取 date +%Y-%m-%d-%H%M, 不预估
  10. 分支落后 main 且主干新提交改过 app/ tests/ requirements.txt pytest.ini 的拒绝 (覆盖率门禁会 exit 10、
     工作区 .git 是文件时经理变不了基): 主线先提交、git -C <FEAT_WT> rebase main 再派
  11. 「## 材料在哪」里的每个绝对路径在磁盘上存在: 落笔前 ls 现查, 带时间戳的上一轮目录、附表与样本目录不按工单名推

receipt: 回执转正后 (--check 与 DSH 路线收回执) 与转正前自检 (--check-draft) 校验回执
  1. 模板 receipt.md 的 ## 节全在、节名不改、次序不变 (另加「## 倾向」等节可以)
  2. 「## 门禁」里模板列的每道门禁一行 (门禁行由 facts 填); 落地自检必须跑过且带了 --expect
     (「## 状态」写「卡住」且派单以来没有任何改动时不要求);
     改了 Python 时 lint 与写法检查必须跑过, 改了 app/ 下 Python 时覆盖率必须跑过 (build 与 fix 工单都算);
     冒号后以「不跑 / 不适用」开头的算没跑, 否则行里第一个 exit 当最终退出码;
     改了 app/ 或 tests/ 下 Python 时重复测试体检必须跑, 它 exit 4 (本批相关测试文件有待合并组或重复候选) 同样算阻断
  3. 「## 状态」写「完成」时各门禁最终退出码都是 0; 有非 0 写「卡住」与具体障碍
  4. STAGED 非 0 时「## 需要主线判的」写明暂存区是谁动的 (行里带 STAGED 或 暂存区)
  5. 「coder 绕过自检结论」行 (由 facts 照抄) 有「## 分组」里每个 <时间戳>-<组名>-coder.md 的组名, 且没有哪组报告不在或缺那一行
  6. 双向对照表正向、反向两张表都有数据行 (卡住且没有任何改动时正向表可空); 反向表第一列的条目号覆盖验收清单全部条目 (没覆盖的写「未覆盖」行)
  7. 正向表每行写 文件:行 (mutations/ 库文件行除外); 紧跟在 文件:行 后的反引号原文须在那一行
     (给了提交号按那笔提交核, 否则按工作区; 前面带「改前」「删」的不核原文);
     整文件删除写「删 <路径>」可不带行号 (这一格别处也不带 文件:行; 带行号的写「删 <路径>:1 整份」;
     路径后紧跟「里 / 中 / 的 / 改前 / 原第 / 第 / N 条 / N 行」的算只删一部分, 不核), 该路径在提交的 git ls-tree 里、或没给提交号时
     在工作区的 git ls-files (已跟踪与未跟踪的, 工作区里已删待提交的不算) 里还在就报: 按 git ls-files 核实删掉再填, 不按回执文字
  8. 「## 提交」(由 facts 填) 有提交号的: 提交号存在、工作区已干净; 没提交的: 提交信息文件存在且非空
  9. 不留「（待填）」「（脚本填）」; 不写「用户已同意」「用户已确认」; 代码块不超过 10 行 (要主线看的写路径)
 10. 执行代理的改动不碰 delivery-records/ (验收清单、决策记录、交付记录归主线写, 判据不改): 工作区 .git 是文件 (执行代理不提交)
     时只看未提交改动, 已提交的算主线或主干的; .git 是目录时另加派单以来的提交
 11. 页面批次 (改动或工单涉及 app/web/templates、app/web/static、web-preview/) 回执有一句同时写服务与浏览器
     (起没起服务、端口与是否已停、用没用浏览器)
 12. 「## 倾向」每条带依据位置 (文件:行 或 第 N 行), 不写派单、撤单、事务、仓位、状态跳转、风控类倾向 (挪进需要主线判的)
 13. 删改了 tests/ 下既有断言行的测试文件, 回执里点名这个文件并说明原因
 14. 「写进 / 写到 / 写入 / 落在 / 存到」后紧跟的反引号路径 (带 / 的; 相对 FEAT_WT, 或绝对路径; 末尾 :行号 不算) 盘上不存在的报,
     前面 4 个字里有「不 / 没 / 未 / 无 / 要 / 应 / 待 / 需 / 拟 / 可 / 请 / 将 / 会 / 议」的 (没做、打算做、建议做) 不核:
     产物没落盘的补写后重新转正, 补不了的改成如实说明, 不按报告文字当产物存在
 --dispatch-head 给派单时的 HEAD (投递记号里记的) 时, 第 10、13 条按派单以来的全部改动核; 不给时按回执提交号或未提交改动核。
  派单后分支变基过 (派单 HEAD 不再是祖先) 时, 「派单以来」从派单 HEAD 的分支内容换到当前主干上的那一版算起, 主干带进来的改动不算本单的。

exit 0 = 全过 (facts: 已填); 1 = 有不合规 (逐条打印; facts: 填不了); 2 = 参数错
"""
import datetime
import glob
import os
import re
import shutil
import subprocess
import sys
import zoneinfo

import check_report
import follow_worktree

GIT = shutil.which("git") or "git"
MAX_CODE_BLOCK_LINES = 10
ORDER_ARGS = 2
RECEIPT_ARGS = 4
FACTS_ARGS = 4
ORDER_NAME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}-\d{4}-(build|fix|review|crossmodel)\.md$")
ITEM_RE = re.compile(r"\*\*(\d+)\.\*\*")
EXT = r"(?:py|js|css|html|sql|sh|toml|json|yaml|yml|tsv|md)"
COORD_RE = re.compile(r"[\w./-]+\." + EXT + r"\s*[:：]\s*\d+")
COMMIT_REF_RE = re.compile(r"(?:提交号?|HEAD|commit)[\s:：=]*`?([0-9a-f]{7,40})\b")
CLAUSE_REF_RE = re.compile(r"清单第\s*([0-9０-９\s、,，\-–~至和及]+?)\s*条")
BAD_FORMS = (
    (re.compile(r"(?:^|[^A-Za-z0-9_./-])rg\s"), "rg 命令", "执行侧不一定有 rg: 只说按哪个符号名检索, 确实要给命令只用 POSIX grep -E / awk"),
    (re.compile(r"grep\s+-[A-Za-z]*P"), "grep -P", "BSD grep 不支持 -P: 改用 grep -E 或 awk"),
    (re.compile(r"\.venv/bin/ruff"), ".venv/bin/ruff", "ruff 是全局工具, 从 PATH 取, 删掉那句"),
    (re.compile(r"全项目|完整矩阵"), "全项目 / 完整矩阵", "搜索与验证范围写死上限和绝对路径 (读哪些文件、哪几段), 不写无上限授权"),
)
GATE_EXIT_RE = re.compile(r"exit\s*[=:：]?\s*(\d+)", re.IGNORECASE)
FRONTEND_RE = re.compile(r"app/web/templates/|app/web/static/|web-preview/")
TENDENCY_MONEY_RE = re.compile(r"派单|撤单|事务|仓位|状态跳转|风控")
TENDENCY_BASIS_RE = re.compile(r"[\w./-]+\.\w+\s*[:：]\s*\d+|第\s*\d+\s*行")
ASSERT_LINE_RE = re.compile(r"^\s*assert\b|\.assert_\w+\(|pytest\.raises\(")
HEX_RE = re.compile(r"\b[0-9a-f]{7,40}\b")
RANGE_RE = re.compile(r"(\d+)\s*[-–~至]\s*(\d+)")
COORD_SNIP_RE = re.compile(
    r"(?P<path>[\w./-]+\." + EXT + r")?:(?P<a>\d+)(?:-(?P<b>\d+))?(?:\s*`(?P<snip>[^`]+)`)?")
DELETE_RE = re.compile(r"删(?:除|掉)?\s*`?(?P<path>[A-Za-z0-9_.-]*[/.][A-Za-z0-9_./-]*[A-Za-z0-9_])`?")
LINE_AFTER_RE = re.compile(r"\s*[:：]\s*\d")
PARTIAL_AFTER_RE = re.compile(r"\s*(?:里|中|内|的|改前|原第|第|（最后|[\d一二两三四五六七八九十几]+\s*(?:条|行|处|段))")
WHOLE_AFTER_RE = re.compile(r"\s*[:：]\s*\d+(?:-\d+)?\s*(?:整份|整个文件)")
PRODUCT_RE = re.compile(r"(?:写进|写到|写入|落在|存到)\s*`([^`\n]+)`")
PRODUCT_PATH_RE = re.compile(r"[A-Za-z0-9_.~-]*/[A-Za-z0-9_./~-]*")
PRODUCT_LINE_TAIL_RE = re.compile(r"(?:[:：]\d+(?:-\d+)?)+$")
PRODUCT_SKIP = "不没未无要应待需拟可请将会议"
PRODUCT_SKIP_SPAN = 4
MATERIAL_PATH_RE = re.compile(r"(?<![\w./~>-])(/[^\s`'\"（）()，。；、：:<>「」|]+)")
MUT_MIN_FIELDS = 4
MUT_RESULT_RE = re.compile(r"^MUT=(\d+) FILE=\S+ RESULT=(\w+)", re.MULTILINE)
CODER_TASK_RE = re.compile(r"(\d{4}-\d{2}-\d{2}-\d{4})-([a-z0-9{},-]+?)-coder\.md")
BYPASS_PREFIX = "- `coder` 绕过自检结论（照抄）："
BYPASS_MISSING = ("报告不在", "报告里没有唯一一行")
FILL = "（脚本填）"
EXPECT_MISSING = "EXPECT_MISS=未给 --expect"
TIME_FMT = "%Y-%m-%d %H:%M:%S"
MUT_TZ = "Asia/Shanghai"
GATE_RESULT_RE = re.compile(r"^GATE_RESULT exit=(\d+) mode=(\S+)", re.MULTILINE)
ARCHIVE_TAIL_RE = re.compile(r"^(\d{8}-\d{6})(?:-\d+)?\.log$")
RERUN_STATS_RE = re.compile(r"落在改动行上 (\d+) 条, (?:目标用例[^,]*? (\d+) 条, )?去重后 (\d+) 条.*本次重跑 (\d+) 条")
MUT_NAME_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}-\d{6})-(mutations\.spec|rerun-touched\.done)$")
MUT_SUM_RE = re.compile(r"MUTATIONS=(\d+) RED=(\d+) GREEN=(\d+) SKIP=(\d+) ERROR=(\d+)")
CRITERIA_RE = re.compile(r"^判据版本: (\S+) @ (.+)$", re.MULTILINE)
EXIT_OK_RE = re.compile(r"^判据可作出口: (是|否)", re.MULTILINE)
RUFF_RE = re.compile(r"^ruff 版本: (.+)$", re.MULTILINE)
SCOPE_RE = re.compile(r"^测试范围: .*$", re.MULTILINE)
# (门禁日志名, 回执里那一行的前缀, 算数的 GATE_RESULT mode)
FACT_GATES = (
    ("dispatch-check", "- `dispatch-check.sh` 落地自检：", ("landing",)),
    ("lint-gate", "- `lint-gate.sh`：", ("diff",)),
    ("coverage-gate", "- `coverage-gate.sh`：", ("full", "touched")),
    ("standards-gate", "- `standards-gate.sh`：", ("diff",)),
    ("test-overlap-audit", "- `test-overlap-audit.sh` 重复测试体检：", ("related",)),
)
AUDIT_GATE = "test-overlap-audit.sh"
AUDIT_CANDIDATE_EXIT = 4
BATCH_CANDIDATES_RE = re.compile(r"^BATCH_CANDIDATES=(\d+)$", re.MULTILINE)
MERGE_GROUPS_RE = re.compile(r"^MERGE_GROUPS=(\d+)$", re.MULTILINE)


def is_fast_tier(wt):
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "change_tier.py")
    if not os.path.isfile(script):
        return False
    proc = subprocess.run([sys.executable, script, wt], capture_output=True, text=True, check=False)
    return proc.returncode == 0 and "TIER=FAST" in proc.stdout.splitlines()


def git(wt, *args):
    proc = subprocess.run([GIT, "-C", wt, *args], capture_output=True, text=True, check=False)
    return proc.returncode, proc.stdout


def is_commit(wt, sha):
    return git(wt, "cat-file", "-e", sha + "^{commit}")[0] == 0


def dispatch_base(wt, head):
    if not head or git(wt, "merge-base", "--is-ancestor", head, "HEAD")[0] == 0:
        return head
    rc, old_base = git(wt, "merge-base", head, "main")
    rc2, new_base = git(wt, "merge-base", "HEAD", "main")
    if rc or rc2:
        return head
    rc, tree = git(wt, "merge-tree", "--write-tree", f"--merge-base={old_base.strip()}", new_base.strip(), head)
    return tree.splitlines()[0].strip() if rc == 0 and tree.strip() else head


def status_paths(wt):
    _, out = git(wt, "status", "--porcelain", "-uall")
    paths = []
    for line in out.splitlines():
        paths.extend(part.strip().strip('"') for part in line[3:].split(" -> "))
    return [p for p in paths if p]


def sections(text):
    order, body, current = [], {}, None
    for line in text.splitlines():
        m = re.match(r"^##\s+(.+?)\s*$", line)
        if m:
            current = m.group(1)
            order.append(current)
            body.setdefault(current, [])
        elif current is not None:
            body[current].append(line)
    return order, {key: "\n".join(value) for key, value in body.items()}


def expand_numbers(text):
    text = text.translate(str.maketrans("０１２３４５６７８９", "0123456789"))
    nums = set()
    for a, b in RANGE_RE.findall(text):
        if int(a) <= int(b) <= int(a) + 500:
            nums.update(range(int(a), int(b) + 1))
    nums.update(int(n) for n in re.findall(r"\d+", RANGE_RE.sub(" ", text)))
    return nums


def main_repo(wt):
    _, common = git(wt, "rev-parse", "--path-format=absolute", "--git-common-dir")
    return os.path.dirname(common.strip()) if common.strip() else ""


def labeled_path(material, label):
    for line in material.splitlines():
        if label in line:
            m = re.search(r"(/[^\s`'\"（）()，。；、]+)", line)
            if m:
                return m.group(1)
    return ""


def acceptance_items(path):
    if not path or not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as f:
        return {int(n) for n in ITEM_RE.findall(f.read())}


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def bad_form_errors(text, where):
    return [f"{where}:{lineno} 含 {name}: {hint}"
            for lineno, line in enumerate(text.splitlines(), 1)
            for pattern, name, hint in BAD_FORMS if pattern.search(line)]


def order_name_errors(wt, order, text):
    errors = []
    m = ORDER_NAME_RE.match(os.path.basename(order))
    if not m:
        errors.append(f"{order} 文件名要 <YYYY-MM-DD>-<HHMM>-<build|fix|review|crossmodel>.md (例 2026-10-15-1630-build.md)")
    if os.path.realpath(os.path.dirname(order)) != os.path.realpath(os.path.join(wt, ".dispatch", "orders")):
        errors.append(f"{order} 工单要放在 {wt}/.dispatch/orders/ 下")
    first = text.splitlines()[0] if text else ""
    if m and not re.search(r"\b" + m.group(1) + r"\b", first):
        errors.append(f"{order}:1 首行要写工单类型 {m.group(1)} (与文件名一致), 现为「{first}」")
    return errors


def material_errors(wt, order, material):
    errors = []
    for label, expect in (("FEAT_WT", wt), ("验收清单", ""), ("交付记录", ""), ("主仓库", main_repo(wt))):
        path = labeled_path(material, label)
        if not path:
            errors.append(f"{order}「## 材料在哪」缺「{label}：<绝对路径>」一行")
        elif expect and os.path.realpath(path.rstrip("/")) != os.path.realpath(expect):
            errors.append(f"{order}「## 材料在哪」的 {label} 写成 {path}, 应为 {expect}")
    paths = sorted({m.group(1).rstrip("/") for m in MATERIAL_PATH_RE.finditer(material) if not m.group(1).startswith("//")})
    errors.extend(f"{order}「## 材料在哪」写的 {path} 不存在: 落笔前 ls 现查, 带时间戳的上一轮目录、附表与样本目录不按工单名推"
                  for path in paths if path and not (glob.glob(path) if glob.has_magic(path) else os.path.exists(path)))
    dirty = [p for p in status_paths(wt) if p not in material]
    if dirty:
        errors.append(f"工作区有未提交改动没写进「## 材料在哪」: {', '.join(dirty)}; "
                      "该提交的先提交, 确实要留着的在「材料在哪」逐个写明是派发前就改过的")
    return errors


def fact_errors(wt, order, text, material):
    errors = [f"{order} 引用的提交号 {sha} 在工作区不存在: 用 git -C {wt} rev-parse HEAD 当场取"
              for sha in sorted(set(COMMIT_REF_RE.findall(text))) if not is_commit(wt, sha)]
    acc_path = labeled_path(material, "验收清单")
    items = acceptance_items(acc_path)
    if items is None:
        return errors
    for ref in CLAUSE_REF_RE.findall(text):
        missing = sorted(expand_numbers(ref) - items)
        if missing:
            errors.append(f"{order} 引用「清单第 {ref.strip()} 条」, 验收清单 {acc_path} 没有第 {missing} 条: 先 grep 清单原文核对编号")
    return errors


SECOND_FIX_OK = re.compile(r"快速改判完整|用户\s*\d{4}-\d{2}-\d{2}\s*同意再发[^「\n]{0,12}「[^」]+」")


def second_fix_errors(order, todo):
    names = sorted(n for n in os.listdir(os.path.dirname(order)) if ORDER_NAME_RE.match(n))
    me = os.path.basename(order)
    earlier = [n for n in names if n < me]
    since = []
    for name in reversed(earlier):
        if ORDER_NAME_RE.match(name).group(1) != "fix":
            break
        since.append(name)
    if not since or SECOND_FIX_OK.search(todo):
        return []
    return [f"{order}: 上一张 build / review / crossmodel 之后已经发过 fix ({', '.join(reversed(since))}): 一次回执处置只发一张 fix, "
            "全部查清、全部拍板 (要问用户的等答完) 再一次发; 修复中新冒出的问题由开发经理在同一张单里问, 主线续发答复叫它接着修。"
            "快速改判完整补变异的在「## 干什么」写「快速改判完整」; 用户同意再发的写「用户 YYYY-MM-DD 同意再发：「原话」」"]


BEHIND_PATHS = ("app", "tests", "requirements.txt", "pytest.ini", ":(exclude,glob)**/*.md")


def timing_errors(wt, order):
    errors = []
    m = re.match(r"^(\d{4}-\d{2}-\d{2}-\d{4})-", os.path.basename(order))
    tz = zoneinfo.ZoneInfo(MUT_TZ)
    if m and datetime.datetime.strptime(m.group(1), "%Y-%m-%d-%H%M").replace(tzinfo=tz) > datetime.datetime.now(tz):
        errors.append(f"{order} 文件名时刻晚于当前时刻: 用 date +%Y-%m-%d-%H%M 当场取, 不预估")
    rc, base = git(wt, "merge-base", "main", "HEAD")
    if rc == 0:
        rc, changed = git(wt, "diff", "--name-only", base.strip(), "main", "--", *BEHIND_PATHS)
        if rc == 0 and changed.strip():
            errors.append(f"分支落后 main 且主干新提交改过代码 ({', '.join(changed.split()[:5])}): 覆盖率门禁会 exit 10, "
                          f"先提交未提交改动、git -C {wt} rebase main, 再派")
    return errors


def check_order(wt, order):
    text = read(order)
    _, secs = sections(text)
    material = secs.get("材料在哪", "")
    errors = order_name_errors(wt, order, text) + material_errors(wt, order, material) + timing_errors(wt, order)
    if "干完回传什么" in secs:
        errors.append(f"{order} 还留着「干完回传什么」一节: 删掉, 回执路径由 dispatch-manager.sh 推导")
    m = ORDER_NAME_RE.match(os.path.basename(order))
    if m and m.group(1) == "fix":
        errors += second_fix_errors(order, secs.get("干什么", ""))
        for lineno, line in enumerate(secs.get("干什么", "").splitlines(), 1):
            hit = COORD_RE.search(line)
            if hit:
                errors.append(f"{order}「## 干什么」第 {lineno} 行写了坐标 {hit.group(0)}: fix 工单只写判定与期望行为, 坐标由开发经理自定")
    return errors + fact_errors(wt, order, text, material) + bad_form_errors(text, order)


class Receipt:
    def __init__(self, wt, order, receipt, template, dispatch_head):
        self.wt = wt
        self.text = read(receipt)
        self.order_text = read(order)
        self.where = os.path.basename(receipt)
        self.template = template
        self.tpl_order, self.tpl_secs = sections(read(template))
        self.order_names, self.secs = sections(self.text)
        self.dispatch_head = dispatch_head if dispatch_head and is_commit(wt, dispatch_head) else ""
        self.dispatch_base = dispatch_base(wt, self.dispatch_head)
        self.errors = []
        self.commit = self.find_commit()
        self.changed = self.changed_set()
        self.code_changed = [c for c in self.changed if not c.startswith(("mutations/", "delivery-records/"))]
        self.executor_changed = self.changed if os.path.isdir(os.path.join(wt, ".git")) else set(status_paths(wt))

    def err(self, msg):
        self.errors.append(f"{self.where} {msg}")

    def find_commit(self):
        commit = ""
        for sha in HEX_RE.findall(self.secs.get("提交", "")):
            if not (re.search(r"\d", sha) and re.search(r"[a-f]", sha)):
                continue
            if is_commit(self.wt, sha):
                commit = sha
            else:
                self.err(f"「## 提交」写的提交号 {sha} 不存在: 用 git -C {self.wt} rev-parse HEAD 当场取")
        return commit

    def changed_set(self):
        files = set(status_paths(self.wt))
        if self.dispatch_head:
            files |= set(git(self.wt, "diff", "--name-only", self.dispatch_base, "HEAD")[1].split())
        elif self.commit:
            files |= set(git(self.wt, "show", "--name-only", "--format=", self.commit)[1].split())
        return files

    def acceptance_path(self):
        _, order_secs = sections(self.order_text)
        path = labeled_path(order_secs.get("材料在哪", ""), "验收清单")
        if path:
            return path
        short = re.sub(r"^(feat|fix|chore)-", "", os.path.basename(self.wt.rstrip("/")))
        return os.path.join(self.wt, "delivery-records", "specs", short + "-acceptance.md")


def check_sections(r):
    pos = -1
    for name in r.tpl_order:
        if name not in r.order_names:
            r.err(f"缺「## {name}」节: 节名照模板 {r.template} 不改不删, 不适用的写「不适用」与依据")
            continue
        at = r.order_names.index(name)
        if at < pos:
            r.err(f"「## {name}」节次序与模板不一致: 照模板次序排")
        pos = max(pos, at)


def gate_lines(r):
    names = [m.group(1) for m in (re.match(r"^\s*-\s*`([^`]+)`", line)
                                  for line in r.tpl_secs.get("门禁", "").splitlines()) if m]
    found = {}
    for line in r.secs.get("门禁", "").splitlines():
        stripped = line.strip()
        if not stripped.startswith("-"):
            continue
        head = stripped[1:].lstrip().lstrip("`")
        for name in names:
            if name not in found and head.startswith(name):
                found[name] = stripped
    for name in names:
        if name not in found:
            r.err(f"「## 门禁」缺「- `{name}`」一行: 照模板逐道写")
    return found


def stuck_without_changes(r):
    status_head = next((s.strip() for s in r.secs.get("状态", "").splitlines() if s.strip()), "")
    return status_head.startswith("卡住") and not r.code_changed


def check_dispatch_check_line(r, line, has_exit):
    if not has_exit and stuck_without_changes(r):
        return
    if not has_exit:
        r.err("派单以来没有落地自检记录: 跑 dispatch-check.sh (--files 给提交清单、每条改后原文给 --expect / --expect-in, "
              "不带 --coords), 再跑 dispatch-manager.sh --fill-facts")
    elif EXPECT_MISSING in line:
        r.err("最后一次落地自检没给 --expect / --expect-in: 每条改后原文给 --expect 重跑 dispatch-check.sh, 再填事实")
    staged = re.search(r"STAGED=(\d+)", line)
    if staged and int(staged.group(1)) > 0 and not re.search(r"STAGED|暂存区", r.secs.get("需要主线判的", "")):
        r.err(f"dispatch-check 报 STAGED={staged.group(1)}, 「## 需要主线判的」没写: 查是谁动了暂存区写进去")


def check_script_gate_line(r, name, has_exit):
    if has_exit:
        return
    if name in ("lint-gate.sh", "standards-gate.sh") and any(c.endswith(".py") for c in r.code_changed):
        r.err(f"派单以来改了 Python, {name} 必须跑: 跑完再跑 dispatch-manager.sh --fill-facts")
    if name == AUDIT_GATE and any(c.startswith(("app/", "tests/")) and c.endswith(".py") for c in r.code_changed):
        r.err(f"派单以来改了 app/ 或 tests/ 下 Python, {name} --since <分叉点> 必须跑: 跑完再跑 dispatch-manager.sh --fill-facts")
    app_py = any(c.startswith("app/") and c.endswith(".py") for c in r.code_changed)
    if name == "coverage-gate.sh" and app_py:
        r.err("派单以来改了 app/ 下 Python, coverage-gate.sh 必须跑 (fix 工单带 --touched): 跑完再跑 dispatch-manager.sh --fill-facts")


def coder_tasks(text):
    tasks = []
    for stamp, g in CODER_TASK_RE.findall(text):
        brace = re.match(r"^(.*)\{([^}]*)\}(.*)$", g)
        for group in [brace.group(1) + v + brace.group(3) for v in brace.group(2).split(",")] if brace else [g]:
            if (stamp, group) not in tasks:
                tasks.append((stamp, group))
    return tasks


def coder_groups(r):
    return {g for _, g in coder_tasks(r.secs.get("分组", ""))}


def check_bypass_line(r, line):
    for group in sorted(g for g in coder_groups(r) if g not in line):
        r.err(f"「## 门禁」绕过自检结论缺 {group} 组: 跑 dispatch-manager.sh --fill-facts 按「## 分组」逐组照抄")
    for item in line.split("：", 1)[-1].split("；"):
        if any(word in item for word in BYPASS_MISSING):
            r.err(f"「## 门禁」{item.strip()}: 把那组 coder 发回去按 coder.md 补「绕过自检：」一行并转正, 再填事实")


def check_gates(r):
    finals = {}
    for name, line in gate_lines(r).items():
        body = line.split("：", 1)[-1].lstrip() if "：" in line else ""
        m = None if body.startswith(("不跑", "不适用")) else GATE_EXIT_RE.search(line)
        if m:
            finals[name] = int(m.group(1))
        if name.startswith("dispatch-check"):
            check_dispatch_check_line(r, line, bool(m))
        elif name.endswith((".sh", ".py")):
            check_script_gate_line(r, name, bool(m))
        else:
            check_bypass_line(r, line)
    status_head = next((s.strip() for s in r.secs.get("状态", "").splitlines() if s.strip()), "")
    if finals.get(AUDIT_GATE) == AUDIT_CANDIDATE_EXIT:
        r.err(f"{AUDIT_GATE} 报出本批相关测试文件里有待合并组或重复候选, 或变异条目指向的用例已不在: "
              "待合并组写成一个测试 (输入不同的参数化, 输入相同的并成几条断言), 候选删掉或补一条让它变红的变异条目, "
              "指向已不在的用 mutation-check.sh --retarget 改指或删, 改完重跑")
    bad = {k: v for k, v in finals.items() if v != 0}
    if status_head.startswith("完成") and bad:
        r.err(f"「## 状态」写完成, 但门禁最终退出码非 0: {bad}; 尚有阻断时状态写「卡住」并写具体障碍")


def table_rows(block):
    rows = []
    for line in block:
        cells = [c.strip() for c in re.split(r"(?<!\\)\|", line.strip().strip("|"))]
        if not all(re.fullmatch(r":?-{3,}:?", c) for c in cells if c):
            rows.append(cells)
    return [row for row in rows[1:] if row and row[0] and "（待填）" not in row[0]]


def split_tables(text):
    blocks = {"正向": [], "反向": []}
    current = None
    for line in text.splitlines():
        s = line.strip()
        if s[:2] in blocks:
            current = s[:2]
        elif s.startswith("|") and current:
            blocks[current].append(s)
        elif s and current == "反向" and blocks["反向"]:
            current = None
    return table_rows(blocks["正向"]), table_rows(blocks["反向"])


def file_lines(r, rel):
    if r.commit:
        rc, out = git(r.wt, "show", f"{r.commit}:{rel}")
        return out.splitlines() if rc == 0 else None
    path = os.path.join(r.wt, rel)
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read().splitlines()


def resolve(r, rel):
    if os.path.isfile(os.path.join(r.wt, rel)):
        return rel
    hits = [c for c in r.changed if c.endswith("/" + rel)]
    return hits[0] if len(hits) == 1 else rel


def norm(s):
    return " ".join(s.replace("\\|", "|").split())


def snippet_mismatch(r, rel, m):
    lines = file_lines(r, rel)
    if lines is None:
        return False
    a = int(m.group("a"))
    window = lines[a - 1:int(m.group("b") or a)] if a >= 1 else []
    joined = norm(" ".join(window))
    pieces = [p for p in re.split(r"…|\.\.\.", m.group("snip")) if norm(p)]
    return not all(norm(p) in joined for p in pieces)


def whole_file_deletes(cell):
    out = []
    for m in DELETE_RE.finditer(cell):
        rest = cell[m.end():]
        partial = LINE_AFTER_RE.match(rest) or PARTIAL_AFTER_RE.match(rest) or re.search(r":\d+", cell)
        if WHOLE_AFTER_RE.match(rest) or not partial:
            out.append(m.group("path"))
    return out


def still_tracked(r, path):
    rel = os.path.relpath(os.path.realpath(path), os.path.realpath(r.wt)) if os.path.isabs(path) else os.path.normpath(path)
    if rel.startswith(".."):
        return []
    if r.commit:
        return git(r.wt, "ls-tree", "-r", "--name-only", r.commit, rel)[1].splitlines()
    listed = git(r.wt, "ls-files", "--cached", "--others", "--exclude-standard", "--", rel)[1].splitlines()
    gone = set(git(r.wt, "ls-files", "--deleted", "--", rel)[1].splitlines())
    return [p for p in listed if p not in gone]


def check_forward_row(r, idx, cell):
    deletes = whole_file_deletes(cell)
    for path in deletes:
        left = still_tracked(r, path)
        if left:
            ref = "提交 " + r.commit + " 的 git ls-tree" if r.commit else "工作区 git ls-files"
            r.err(f"正向表第 {idx} 行写删了 {path}, {ref} 里还在 ({', '.join(left[:3])}): 按 git ls-files 核实删掉再填, 不按回执文字")
    if not re.search(r":\d+", cell):
        if "mutations/" not in cell and not deletes:
            r.err(f"正向表第 {idx} 行没写 文件:行: 「{cell[:60]}」; 每条已改附改后那一行的行号与原文, 删掉的附被删行原文")
        return
    current = ""
    for m in COORD_SNIP_RE.finditer(cell):
        current = m.group("path") or current
        before = cell[max(0, m.start() - 6):m.start()]
        if not current or not m.group("snip") or "改前" in before or "删" in before:
            continue
        rel = resolve(r, current)
        if snippet_mismatch(r, rel, m):
            ref = "提交 " + r.commit if r.commit else "工作区"
            r.err(f"正向表第 {idx} 行 {rel}:{m.group('a')} 写的原文「{m.group('snip')[:60]}」不在{ref}这一行: 按改后实际行号与原文重填")


def check_tables(r):
    forward, reverse = split_tables(r.secs.get("双向对照表", ""))
    if not forward and not stuck_without_changes(r):
        r.err("双向对照表缺正向表数据行: 改动每一处 → 清单第几条, 对不上的写「清单外」")
    if not reverse:
        r.err("双向对照表缺反向表数据行: 清单每一条 → 被哪几处覆盖, 没有的写「未覆盖」")
    items = acceptance_items(r.acceptance_path())
    if items and reverse:
        covered = set().union(*(expand_numbers(row[0]) for row in reverse))
        missing = sorted(items - covered)
        if missing:
            r.err(f"反向表没列验收清单第 {missing} 条: 清单每一条一行, 本轮没改的写「未覆盖」或指向上一轮回执")
    for idx, row in enumerate(forward, 1):
        check_forward_row(r, idx, row[0])


def check_commit(r):
    sec = r.secs.get("提交", "")
    if r.commit:
        status = status_paths(r.wt)
        if status:
            r.err(f"「## 提交」给了提交号 {r.commit}, 但工作区还有未提交改动: {', '.join(sorted(status))}")
        return
    msg = re.search(r"(/\S+-commit-msg\.txt)", sec)
    if msg and not (os.path.isfile(msg.group(1)) and os.path.getsize(msg.group(1)) > 0):
        r.err(f"「## 提交」写的提交信息文件 {msg.group(1)} 不存在或为空")


def check_text_rules(r):
    if "（待填）" in r.text:
        r.err(f"还有 {r.text.count('（待填）')} 处「（待填）」: 逐处换成实际内容, 不适用的写「不适用」与依据")
    if FILL in r.text:
        r.err(f"还有 {r.text.count(FILL)} 处「{FILL}」: 跑 dispatch-manager.sh <FEAT_WT> <工单> --fill-facts 由脚本填, 不手抄")
    for word in ("用户已同意", "用户已确认"):
        if word in r.text:
            r.err(f"写了「{word}」: 开发经理与执行者都不跟用户对话, 删掉这类说法")
    start = None
    for lineno, line in enumerate(r.text.splitlines(), 1):
        if not line.strip().startswith("```"):
            continue
        if start is None:
            start = lineno
            continue
        if lineno - start - 1 > MAX_CODE_BLOCK_LINES:
            r.err(f"第 {start} 行起的代码块 {lineno - start - 1} 行, 超过 {MAX_CODE_BLOCK_LINES} 行: 要主线看的写路径")
        start = None


def check_scope(r):
    touched = sorted(c for c in r.executor_changed if c.startswith("delivery-records/"))
    if touched:
        r.err(f"delivery-records/ 下有未提交改动 {touched}: 主线自己写的先用 safe-commit.sh 提交这几份再跑检查; "
              "执行代理写的改回原样, 要补的写进「需要主线判的」")
    page = FRONTEND_RE.search(r.order_text) or any(FRONTEND_RE.match(c) for c in r.changed)
    if page and not any("服务" in line and "浏览器" in line for line in r.text.splitlines()):
        r.err("页面批次没写服务与浏览器: 写一句本轮是否起了服务 (服务、端口、是否已停) 与是否用了浏览器, 没用写未启动")


def check_tendency(r):
    for name, body in r.secs.items():
        if not name.startswith("倾向"):
            continue
        for line in body.splitlines():
            s = line.strip()
            if not re.match(r"^(-|\d+[.、])", s):
                continue
            if TENDENCY_MONEY_RE.search(s):
                r.err(f"「## 倾向」这条涉及资金路径判定, 不给倾向, 挪进「需要主线判的」只写事实: 「{s[:50]}」")
            elif not TENDENCY_BASIS_RE.search(s):
                r.err(f"「## 倾向」这条没带依据位置 (文件:行 或 第 N 行): 「{s[:50]}」")


def removed_asserts(r):
    if r.dispatch_head:
        args = ["diff", "-U0", r.dispatch_base, "--", "tests"]
    elif r.commit:
        args = ["diff", "-U0", r.commit + "^", r.commit, "--", "tests"]
    else:
        args = ["diff", "-U0", "HEAD", "--", "tests"]
    hits, current, old_line = {}, None, 0
    for line in git(r.wt, *args)[1].splitlines():
        if line.startswith(("--- ", "+++ ")):
            current = line[6:] if line.startswith("--- a/") else current if line.startswith("+++") else None
            continue
        m = re.match(r"^@@ -(\d+)", line)
        if m:
            old_line = int(m.group(1))
        elif line.startswith("-") and current:
            if current.endswith(".py") and ASSERT_LINE_RE.search(line[1:]):
                hits.setdefault(current, []).append((old_line, line[1:].strip()))
            old_line += 1
    return hits


def check_removed_asserts(r):
    for test_file, rows in sorted(removed_asserts(r).items()):
        if os.path.basename(test_file) not in r.text:
            line, src = rows[0]
            r.err(f"删改了 {test_file} 既有断言 {len(rows)} 行 (例 :{line} {src[:50]}), 回执没提这个文件: "
                  "在「需要主线判的」写明删改了哪些断言、守的行为本批是否明令改变")


def check_products(r):
    for m in PRODUCT_RE.finditer(r.text):
        if set(r.text[max(0, m.start() - PRODUCT_SKIP_SPAN):m.start()]) & set(PRODUCT_SKIP):
            continue
        path = PRODUCT_LINE_TAIL_RE.sub("", m.group(1).strip())
        if not PRODUCT_PATH_RE.fullmatch(path):
            continue
        full = os.path.expanduser(path)
        if not os.path.exists(full if os.path.isabs(full) else os.path.join(r.wt, full)):
            lineno = r.text.count("\n", 0, m.start()) + 1
            r.err(f"第 {lineno} 行{m.group(0)[:2]}的 {path} 盘上没有: 产物没落盘的补写后重新转正, 补不了的改成如实说明")


def check_receipt(wt, order, receipt, template, dispatch_head):
    r = Receipt(wt, order, receipt, template, dispatch_head)
    for check in (check_sections, check_gates, check_tables, check_commit, check_text_rules,
                  check_scope, check_tendency, check_removed_asserts, check_products):
        check(r)
    return r.errors


def read_loose(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()


def dispatch_mark(wt, order):
    mark = os.path.join(wt, ".dispatch", "receipts", os.path.basename(order)[:-len(".md")] + "-dispatched.txt")
    if not os.path.isfile(mark):
        return mark, "", None
    text = read_loose(mark)
    head = re.search(r"^head=(\S+)", text, re.MULTILINE)
    when = re.search(r"^time=(.+)$", text, re.MULTILINE)
    try:
        since = datetime.datetime.strptime(when.group(1).strip(), TIME_FMT).astimezone() if when else None
    except ValueError:
        since = None
    return mark, head.group(1) if head else "", since


def in_window(when, since, until):
    return when >= since and (until is None or when <= until)


def gate_runs(gate, wt, log_dir, since, until):
    prefix = f"{gate}-{os.path.basename(wt.rstrip('/'))}-"
    runs = []
    for path in glob.glob(os.path.join(log_dir, glob.escape(prefix) + "*.log")):
        m = ARCHIVE_TAIL_RE.match(os.path.basename(path)[len(prefix):])
        if not m:
            continue
        when = datetime.datetime.strptime(m.group(1), "%Y%m%d-%H%M%S").astimezone()
        if not in_window(when, since, until):
            continue
        text = read_loose(path)
        results = GATE_RESULT_RE.findall(text)
        if results:
            runs.append((when, path, int(results[-1][0]), results[-1][1], text))
    return sorted(runs)


def run_summary(runs):
    last = runs[-1]
    fails = [r for r in runs if r[2] != 0]
    text = f"exit {last[2]}，失败 {len(fails)} 次"
    if fails:
        text += "（" + "、".join(f"{r[0]:%m-%d %H:%M:%S} exit {r[2]} {r[1]}" for r in fails) + "）"
    return text


def landing_counts(text):
    parts = []
    m = re.search(r"^CLAIMED=\d+ CHANGED=\d+ UNEXPECTED=\d+ UNTOUCHED=\d+$", text, re.MULTILINE)
    parts.append(m.group(0) if m else "CLAIMED=日志里没有")
    m = re.search(r"^STAGED=\d+$", text, re.MULTILINE)
    parts.append(m.group(0) if m else "STAGED=日志里没有")
    m = re.search(r"^EXPECT_TOTAL=\d+ EXPECT_MISS=\d+$", text, re.MULTILINE)
    parts.append(m.group(0) if m else EXPECT_MISSING)
    frozen = re.findall(r"^FROZEN_CHANGED=(.+)$", text, re.MULTILINE)
    if not frozen:
        parts.append("FROZEN_CHANGED=未给 --frozen")
    elif frozen == ["0"]:
        parts.append("FROZEN_CHANGED=0")
    else:
        parts.append(f"FROZEN_CHANGED={len(frozen)}（{', '.join(frozen)}）")
    m = re.search(r"^HEAD_MOVED=\S+$", text, re.MULTILINE)
    parts.append(m.group(0) if m else "HEAD_MOVED=未给 --head")
    return " ".join(parts)


def changed_since(wt, head):
    files = set(status_paths(wt))
    if head and is_commit(wt, head):
        files |= set(git(wt, "diff", "--name-only", dispatch_base(wt, head), "HEAD")[1].split())
    return sorted(c for c in files if not c.startswith(("mutations/", "delivery-records/")))


def skip_text(gate, code_changed):
    if gate == "coverage-gate":
        label, hits = "app/ 下 Python 文件", [c for c in code_changed if c.startswith("app/") and c.endswith(".py")]
    elif gate == "test-overlap-audit":
        label, hits = "app/ 或 tests/ 下 Python 文件", [c for c in code_changed if c.startswith(("app/", "tests/")) and c.endswith(".py")]
    elif gate == "dispatch-check":
        return "不跑：派单以来没有落地自检记录（不带 --coords 的 dispatch-check.sh 运行）"
    else:
        label, hits = "Python 文件", [c for c in code_changed if c.endswith(".py")]
    if hits:
        return f"不跑：派单以来没有运行记录；派单以来改了 {label}（例 {hits[0]}），必须跑"
    return f"不跑：派单以来没有运行记录；派单以来没改 {label}"


def gate_fact(gate, runs, code_changed):
    if not runs:
        return skip_text(gate, code_changed)
    last = runs[-1]
    text = run_summary(runs)
    if gate == "dispatch-check":
        text += "；" + landing_counts(last[4])
    elif gate == "coverage-gate":
        scope = SCOPE_RE.findall(last[4])
        text += "；" + (scope[-1] if scope else "测试范围: 日志里没有")
    elif gate == "test-overlap-audit":
        groups = MERGE_GROUPS_RE.findall(last[4])
        if last[3] == "merge":
            text += "；本批相关测试文件里待合并 " + (groups[-1] if groups else "日志里没有") + " 组（快速后段，仅跑 --merge-only）"
        else:
            found = BATCH_CANDIDATES_RE.findall(last[4])
            text += ("；本批相关测试文件里待合并 " + (groups[-1] if groups else "日志里没有") + " 组、重复候选 "
                     + (found[-1] if found else "日志里没有") + " 条")
    return text + f"；日志 {last[1]}"


def bypass_fact(wt, lines):
    span = section_span(lines, "分组")
    text = "\n".join(lines[span[0] + 1:span[1]]) if span else ""
    tasks = coder_tasks(text)
    if not tasks:
        if "（待填）" in text:
            return FILL + "「## 分组」填好后由脚本按各组 coder 报告的「绕过自检：」行照抄"
        return "不适用：「## 分组」里没有 <时间戳>-<组名>-coder.md 任务文件名"
    items = []
    for stamp, group in tasks:
        report = os.path.join(wt, ".dispatch", f"{stamp}-{group}-coder", "coder-report.md")
        if not os.path.isfile(report):
            items.append(f"{group}：{BYPASS_MISSING[0]} {report}")
            continue
        got = check_report.bypass_lines(read_loose(report))
        items.append(f"{group}：{got[0]}" if len(got) == 1 else f"{group}：{BYPASS_MISSING[1]}「绕过自检：」（{report}）")
    return "；".join(items)


def criteria_fact(wt, last_texts):
    versions, refused, ruff = [], [], ""
    for name, text in last_texts:
        for path, ver in CRITERIA_RE.findall(text):
            item = f"{os.path.basename(path)} @ {ver.strip()}"
            if item not in versions:
                versions.append(item)
        ok = EXIT_OK_RE.findall(text)
        if ok and ok[-1] == "否":
            refused.append(name)
        ruff = ruff or next(iter(RUFF_RE.findall(text)), "")
    main = main_repo(wt)
    head = git(main, "rev-parse", "--short=12", "HEAD")[1].strip() if main else ""
    dirty = git(main, "status", "--porcelain", "--", "agent-framework/scripts")[1].strip() if main else ""
    parts = ["各门禁最后一次日志的判据版本 " + ("、".join(versions) if versions else "（没有带判据版本的日志）"),
             "判据可作出口：" + ("否（" + "、".join(refused) + "）" if refused else "是" if last_texts else "没有门禁日志可判")]
    if ruff:
        parts.append("ruff " + ruff.replace("ruff ", "", 1))
    parts.append(f"填写时主仓库 HEAD {head or '取不到'}，agent-framework/scripts {'有' if dirty else '无'}未提交改动")
    return "；".join(parts)


def mut_local_time(stamp):
    return datetime.datetime.strptime(stamp, "%Y-%m-%d-%H%M%S").replace(tzinfo=zoneinfo.ZoneInfo(MUT_TZ))


def mut_records(wt, since, until):
    d = os.path.join(wt, ".dispatch", "mutations")
    specs, dones = [], []
    names = sorted(os.listdir(d)) if os.path.isdir(d) else []
    for name in names:
        m = MUT_NAME_RE.match(name)
        if m and in_window(mut_local_time(m.group(1)), since, until):
            (specs if m.group(2).endswith(".spec") else dones).append(m.group(1))
    return d, specs, dones


def mut_summary(d, stamp):
    path = os.path.join(d, stamp + "-mutations.results")
    hits = MUT_SUM_RE.findall(read_loose(path)) if os.path.isfile(path) else []
    return hits[-1] if hits else None


def mut_sum_text(s):
    return f"MUTATIONS={s[0]} RED={s[1]} GREEN={s[2]} SKIP={s[3]} ERROR={s[4]}"


def mut_entries(path):
    if not os.path.isfile(path):
        return []
    return [tuple(ln.split("\t")) for ln in read_loose(path).split("\n") if ln and not ln.startswith("#")]


def mut_key(fields):
    return (fields[0], fields[1].strip(), fields[2].strip(), fields[3], (fields[MUT_MIN_FIELDS:] or ("",))[0])


def mut_run(d, spec_name):
    entries = mut_entries(os.path.join(d, spec_name))
    results = os.path.join(d, spec_name[:-len(".spec")] + ".results")
    text = read_loose(results) if os.path.isfile(results) else ""
    return [(entries[int(n) - 1], status) for n, status in MUT_RESULT_RE.findall(text)
            if 0 < int(n) <= len(entries) and len(entries[int(n) - 1]) >= MUT_MIN_FIELDS]


def registry_keys(reg_dir, target, cache):
    test = target.split("::", 1)[0]
    path = os.path.join(reg_dir, os.path.splitext(test.removeprefix("tests/"))[0] + ".tsv")
    if path not in cache:
        cache[path] = {mut_key(f) for f in mut_entries(path) if len(f) >= MUT_MIN_FIELDS}
    return cache[path]


def mut_alive(wt, fields):
    code, test = os.path.join(wt, fields[0]), os.path.join(wt, fields[3].split("::", 1)[0])
    if not (os.path.isfile(code) and os.path.isfile(test)):
        return False
    name = fields[3].rsplit("::", 1)[-1]
    return (fields[1].replace("⏎", "\n") in read_loose(code)
            and re.search(r"\bdef " + re.escape(name) + r"\b", read_loose(test)) is not None)


def unrecorded_reds(d, specs):
    wt = os.path.dirname(os.path.dirname(d))
    reg_dir = os.path.join(wt, "mutations")
    if not os.path.isdir(reg_dir):
        return 0
    latest = {}
    for name in sorted(n for n in os.listdir(d) if n.endswith("-mutations.spec")):
        for fields, status in mut_run(d, name):
            latest[mut_key(fields)] = status
    dropped = {mut_key(f) for f in mut_entries(os.path.join(d, "dropped-entries.tsv")) if len(f) >= MUT_MIN_FIELDS}
    cache, lost = {}, set()
    for stamp in specs:
        s = mut_summary(d, stamp)
        if s is not None and int(s[0]) and not int(s[3]) and not int(s[4]):
            continue
        for fields, status in mut_run(d, stamp + "-mutations.spec"):
            key = mut_key(fields)
            if (status == "RED" and latest.get(key) == "RED" and key not in dropped
                    and key not in registry_keys(reg_dir, fields[3], cache) and mut_alive(wt, fields)):
                lost.add(key)
    return len(lost)


def trace_fact(d, specs, dones):
    if not specs:
        return "不跑：派单以来 .dispatch/mutations/ 下没有新清单"
    items = []
    for stamp in specs:
        lines = read_loose(os.path.join(d, stamp + "-mutations.spec")).splitlines()
        n = sum(1 for ln in lines if ln.strip() and not ln.startswith("#"))
        s = mut_summary(d, stamp)
        note = mut_sum_text(s) if s else "没有结果汇总行"
        if stamp in dones:
            note += "，--rerun-touched 合成"
        items.append(f"{stamp}-mutations.spec {n} 条（{note}）")
    lost = unrecorded_reds(d, specs)
    tail = f"；exit 2 清单变红未入库 {lost} 条（未跑 --save-history）" if lost else ""
    return f"目录 {d}/：" + "；".join(items) + tail


def rerun_exit(text, s):
    m = re.search(r"^exit=(\d+)$", text, re.MULTILINE)
    if m:
        return m.group(1)
    if s is None:
        return "0"
    total, _red, green, skip, error = (int(x) for x in s)
    if error or skip or not total:
        return "2"
    return "3" if green else "0"


def rerun_fact(d, dones, code_changed):
    if not dones:
        text = "不跑：派单以来没有 --rerun-touched 记录"
        if os.path.isdir(os.path.join(os.path.dirname(os.path.dirname(d)), "mutations")) and any(
                c.startswith("app/") and c.endswith(".py") for c in code_changed):
            text += "；派单以来改了 app/ 下 Python，分界判完整时 safe-commit.sh 提交前要求有晚于改动的记录"
        return text
    items = []
    for stamp in dones:
        text = read_loose(os.path.join(d, stamp + "-rerun-touched.done"))
        s = mut_summary(d, stamp)
        parts = [f"{stamp}：exit {rerun_exit(text, s)}"]
        hit = RERUN_STATS_RE.search(text)
        if hit:
            by_test = f"、目标用例本轮改过 {hit.group(2)} 条" if hit.group(2) else ""
            parts.append(f"落在改动行上 {hit.group(1)} 条{by_test}（去重后 {hit.group(3)} 条），本次重跑 {hit.group(4)} 条")
        else:
            parts.append("记录是旧版、没有统计行")
        parts.append("结果 " + mut_sum_text(s) if s else "没有执行变异")
        drop = re.search(r"从变异清单库删掉 (\d+) 条", text)
        if drop:
            parts.append(f"从库删掉 {drop.group(1)} 条")
        dropped = re.search(r"^DROPPED=(\d+)", text, re.MULTILINE)
        if dropped:
            parts.append(f"DROPPED={dropped.group(1)}")
        items.append("，".join(parts))
    return "；".join(items)


def commit_fact(wt, order, head):
    now = git(wt, "rev-parse", "HEAD")[1].strip()
    status = sorted(status_paths(wt))
    if head and now and now != head and is_commit(wt, head) and not status:
        n = git(wt, "rev-list", "--count", f"{head}..HEAD")[1].strip()
        return [f"提交号 {now[:12]}（派单以来 {n} 笔）"]
    if not status:
        return ["派单以来没有提交，工作区也没有未提交改动"]
    msg = os.path.join(wt, ".dispatch", "receipts", os.path.basename(order)[:-len(".md")] + "-commit-msg.txt")
    why = ("工作区 .git 是文件，暂存与提交归主线" if os.path.isfile(os.path.join(wt, ".git"))
           else "工作区 .git 是目录，开发经理自己跑 safe-commit.sh 提交后再填事实")
    return [f"未提交（{why}）。`--files` 清单：", "", ",".join(status), "", f"提交信息文件 {msg}"]


def section_span(lines, title):
    start = next((i for i, ln in enumerate(lines) if re.match(r"^##\s+" + re.escape(title) + r"\s*$", ln)), None)
    if start is None:
        return None
    end = next((j for j in range(start + 1, len(lines)) if lines[j].startswith("## ")), len(lines))
    return start, end


def put_line(lines, title, prefix, value):
    start, end = section_span(lines, title)
    for i in range(start + 1, end):
        if lines[i].startswith(prefix):
            lines[i] = prefix + value
            return
    at = end
    while at > start + 1 and not lines[at - 1].strip():
        at -= 1
    lines.insert(at, prefix + value)


def put_section(lines, title, body):
    start, end = section_span(lines, title)
    tail = [""] if end < len(lines) else []
    lines[start + 1:end] = ["", *body, *tail]


def fill_facts(wt, order, draft, log_dir, until):
    mark, head, since = dispatch_mark(wt, order)
    if since is None:
        return [f"投递记号 {mark} 不在或没有 time= 行: 派单时刻取不到, 机械字段填不了; 照 dispatch-manager.sh 派单才有记号"]
    lines = read(draft).splitlines()
    missing = [t for t in ("门禁", "变异", "提交") if section_span(lines, t) is None]
    if missing:
        return [f"{draft} 缺「## {'」「## '.join(missing)}」节: 照模板补回节名与占位再填"]
    code_changed = changed_since(wt, head)
    fast_tier = is_fast_tier(wt)
    last_texts = []
    for gate, prefix, modes in FACT_GATES:
        use_modes = ("related", "merge") if gate == "test-overlap-audit" and fast_tier else modes
        runs = [r for r in gate_runs(gate, wt, log_dir, since, until) if r[3] in use_modes]
        if runs:
            last_texts.append((gate + ".sh", runs[-1][4]))
        put_line(lines, "门禁", prefix, gate_fact(gate, runs, code_changed))
    d, specs, dones = mut_records(wt, since, until)
    if dones:
        last_texts.append(("mutation-check.sh", read_loose(os.path.join(d, dones[-1] + "-rerun-touched.done"))))
    put_line(lines, "门禁", "判据脚本：", criteria_fact(wt, last_texts))
    put_line(lines, "门禁", BYPASS_PREFIX, bypass_fact(wt, lines))
    put_line(lines, "变异", "清单留痕：", trace_fact(d, specs, dones))
    put_line(lines, "变异", "- `--rerun-touched`：", rerun_fact(d, dones, code_changed))
    put_section(lines, "提交", commit_fact(wt, order, head))
    with open(draft, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    for line in lines:
        if line.startswith(("判据脚本：", "清单留痕：")) or any(
                line.startswith(p) for p in [g[1] for g in FACT_GATES] + [BYPASS_PREFIX, "- `--rerun-touched`："]):
            print(line)
    print(f"已按派单以来 ({since:%Y-%m-%d %H:%M:%S} 起) 的日志与记录填好 {draft} 的机械字段与「## 提交」节")
    return []


def parse_args(argv):
    mode, rest = (argv[0], argv[1:]) if argv else ("", [])
    if mode == "order" and len(rest) == ORDER_ARGS:
        return mode, rest, ""
    if mode == "receipt" and len(rest) == RECEIPT_ARGS:
        return mode, rest, ""
    if mode == "receipt" and rest[RECEIPT_ARGS:RECEIPT_ARGS + 1] == ["--dispatch-head"] and len(rest) == RECEIPT_ARGS + 2:
        return mode, rest[:RECEIPT_ARGS], rest[-1]
    if mode == "facts" and len(rest) == FACTS_ARGS:
        return mode, rest, ""
    if mode == "facts" and rest[FACTS_ARGS:FACTS_ARGS + 1] == ["--until"] and len(rest) == FACTS_ARGS + 2:
        return mode, rest[:FACTS_ARGS], rest[-1]
    return "", [], ""


def main(argv):
    mode, args, head = parse_args(argv)
    if mode == "order":
        errors = check_order(os.path.abspath(args[0]), args[1])
    elif mode == "receipt":
        errors = check_receipt(os.path.abspath(args[0]), args[1], args[2], args[3], head)
    elif mode == "facts":
        try:
            until = datetime.datetime.strptime(head, TIME_FMT).astimezone() if head else None
        except ValueError:
            print(f"ERROR: --until 要写成 YYYY-MM-DD HH:MM:SS, 现为 {head}", file=sys.stderr)
            return 2
        errors = fill_facts(os.path.abspath(args[0]), args[1], args[2], args[3], until)
    else:
        print(__doc__, file=sys.stderr)
        return 2
    for err in errors:
        print("ERROR: " + err)
    return 1 if errors else 0


if __name__ == "__main__":
    follow_worktree.follow(__file__)
    sys.exit(main(sys.argv[1:]))
