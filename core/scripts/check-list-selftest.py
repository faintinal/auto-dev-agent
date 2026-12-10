"""隔离验证规则族清单与角色材料。"""
import itertools
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CHECK = unittest.TestCase()
RULE = re.compile(r"^(?:[PTSC]\d+\s+)+")


def run(args, expected=0, **kwargs):
    result = subprocess.run(args, capture_output=True, text=True, check=False, **kwargs)
    CHECK.assertEqual(result.returncode, expected, (args, result.stdout, result.stderr))
    return result.stdout


def rules(text):
    return [line for line in text.splitlines() if RULE.match(line)]


def check_list():
    command = ["bash", str(HERE / "check-list.sh")]
    default = run([*command, "standards-gate.sh"])
    CHECK.assertEqual(default, run([*command, "--families", "all", "standards-gate.sh"]))
    all_rules = rules(default)
    CHECK.assertTrue(all_rules)
    CHECK.assertTrue(any(line.startswith("P30 T2 ") for line in all_rules))
    for size in range(1, 5):
        for selected in itertools.combinations("PTSC", size):
            family = "".join(selected)
            actual = rules(run([*command, "--families", family, "standards-gate.sh"]))
            expected = [line for line in all_rules
                        if set(selected) & set(re.findall(r"[PTSC](?=\d)", RULE.match(line)[0]))]
            CHECK.assertEqual(actual, expected, family)
            print(f"通过 规则族 {family}: {len(actual)} 行")
    none = run([*command, "--families", "none", "standards-gate.sh"])
    CHECK.assertFalse(rules(none))
    CHECK.assertIn("遇违规", none)
    CHECK.assertEqual(none.split("遇违规")[0], default.split("----- 全部检查项 -----")[0])
    for args in ([], ["--families"], ["--families", ""], ["--families", "PX"],
                 ["--families", "p"], ["--bad"], ["missing.sh"],
                 ["--families", "none", "missing.sh"], ["standards-gate.sh", "--bad"]):
        run(command + args, expected=2)
    print("通过 默认/all兼容、none无规则、坏参数与缺脚本退出2")


def check_failures(temp):
    scripts = temp / "agent-framework/scripts"
    scripts.mkdir(parents=True)
    shutil.copyfile(HERE / "check-list.sh", scripts / "check-list.sh")
    (scripts / "controlled-common.sh").write_text(
        f'project_python() {{ printf "%s\\n" "{sys.executable}"; }}\n', encoding="utf-8")
    (scripts / "standards-gate.sh").write_text("#!/bin/bash\n# 隔离样例\n", encoding="utf-8")
    (scripts / "standards_check.py").write_text(
        '"""隔离样例"""\nimport sys\nprint("P1 先输出后失败")\nsys.exit(7)\n', encoding="utf-8")
    command = ["bash", str(scripts / "check-list.sh")]
    for family in ("all", "P", "T"):
        out = run([*command, "--families", family, "standards-gate.sh"], expected=7)
        CHECK.assertNotIn("P1 先输出后失败", out)
    (scripts / "invalid.py").write_text("def broken(\n", encoding="utf-8")
    run([*command, "invalid.py"], expected=1)
    print("通过 底层失败原退出码传播、失败输出不冒充清单、说明解析失败不假绿")


def check_packets(temp):
    temp.mkdir(parents=True)
    text = (HERE / "batch-dispatch.sh").read_text(encoding="utf-8")
    start = text.index("write_packet() {")
    end = text.index('\necho "=== 派发包', start)
    function = text[start:end]
    cases = [("coder", "A 从零实现", "PTC"), ("coder", "只改测试", "TC"),
             ("coder", "研究工具", "PC"), ("correctness-reviewer", "", "PC"),
             ("silent-failure-reviewer", "", "PC"), ("test-power-reviewer", "", "TC"),
             ("complexity-reviewer", "", "PTC"), ("external-checker", "", "none")]
    for page, (role, kind, family) in itertools.product((0, 1), cases):
        task = temp / f"{role}-{kind}-{page}.md"
        task.write_text(f"任务类型: {kind}\n隔离任务\n", encoding="utf-8")
        packet = temp / f"{role}-{kind}-{page}-packet.md"
        selected = family + "S" if page and family != "none" else family
        shell = function + '\nwrite_packet "${1}" "${2}" "${3}" "${4}" ""\n'
        env = dict(os.environ, REPO=str(ROOT), SCRIPTS=str(HERE),
                   FEAT_WT=str(temp), WT_NAME="隔离", SUBDIR_RULES="", ACCEPTANCE=str(temp / "missing"),
                   FRONTEND_BATCH=str(page), FRONTEND_RULES=str(ROOT / "agent-framework/rules/frontend-standards.md"),
                   GATE_REPAIR_RULES="隔离样例", HANDOFF_RULES="隔离样例")
        out = run(["bash", "-c", shell, "selftest", role, str(task), str(packet), str(temp / "report.md")], env=env)
        CHECK.assertIn(f"--families {selected} ", out)
        CHECK.assertIn("--families all standards-gate.sh", out)
        actual = rules(packet.with_name(packet.name.replace("-packet.md", "-checks.md")).read_text(encoding="utf-8"))
        expected = rules(run(["bash", str(HERE / "check-list.sh"), "--families", selected, "standards-gate.sh"]))
        CHECK.assertEqual(actual, expected, (role, kind, page))
    print("通过 16组角色/任务类型/页面材料组合")
    detection = text[text.index("FRONTEND_BATCH=0"):text.index("\nif [[ $DRY_RUN", text.index("FRONTEND_BATCH=0"))]
    for label, first, second, changed, expected in (
        ("无页面", "普通任务", "另一任务", "app/clock.py", "0"),
        ("别组页面", "普通任务", "中文前端页面", "app/clock.py", "1"),
        ("已知改动", "普通任务", "另一任务", "app/web/static/example.css", "1"),
        ("任务路径", "普通任务", "web-preview/example.html", "", "1"),
    ):
        a, b = temp / "first.md", temp / "second.md"
        a.write_text(first, encoding="utf-8")
        b.write_text(second, encoding="utf-8")
        env = dict(os.environ, ALL_TASKS=f"{a}\n{b}", FEAT_WT=str(temp), BASE_SHA="HEAD", TASK_PATHS="", CHANGED=changed)
        shell = 'git() { printf "%s\\n" "${CHANGED}"; }\n' + detection + '\nprintf "%s" "${FRONTEND_BATCH}"'
        CHECK.assertEqual(run(["bash", "-c", shell], env=env), expected, label)
    print("通过 全批任务与已知路径取并集")


def main():
    temp = Path(tempfile.mkdtemp(prefix="__test_check_list_"))
    print(f"隔离目录: {temp}")
    check_list()
    check_failures(temp / "failure")
    check_packets(temp / "packets")
    print("全部通过")


if __name__ == "__main__":
    main()
