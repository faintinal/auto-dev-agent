"""web_field_check.py <工作区> <收集目录>: 前后端字段名比对, 由 web-field-check.sh 在跑完网页测试后调用.

后端一侧: 收集目录里 web_field_capture.py 记下的、网页测试里各数据接口真实返回的字段 (各层字典的键, 按请求路径合并;
PAGES 的路径里 <名字> 匹配一段不含 / 的路径, 如 /live/<account_id>/data 匹配各账号的数据接口);
页面脚本一侧: 已纳入的页面 (PAGES) 的脚本里「点号加写死的字段名」读到的字段 (去掉字符串与注释; 方法调用、
JS_DOM_PROPS 里的浏览器与图表库自带属性、.dataset. 后的页面元素数据属性、同一份脚本里对象字面量自己定义的键不算). 脚本读了该页数据接口没返回的字段即报; 该页数据接口在测试里一次都没被请求过也报.
js_code(src) 同时供 standards_check.py 的页面脚本写法检查用.

exit 0 = 已纳入的页面都对得上; 3 = 有对不上的字段或数据接口没被测试请求过; 2 = 参数错 / 收集目录为空
"""

import json
import re
import sys
from pathlib import Path

PAGES = {
    "纸盘页": {
        "paths": ("/positions/data", "/positions/exit", "/trading/pause", "/trading/resume"),
        "js": ("app/web/static/js/positions_data.js",),
    },
    "实盘页": {
        "paths": (
            "/live/<account_id>/data", "/live/<account_id>/status",
            "/live/<account_id>/inflow/create", "/live/<account_id>/inflow/<flow_id>/mark_arrived",
            "/live/<account_id>/inflow/<flow_id>/cancel", "/live/<account_id>/inflow/<flow_id>/start_sync",
            "/live/<account_id>/outflow/create", "/live/<account_id>/outflow/<flow_id>/start_sync",
            "/live/<account_id>/outflow/<flow_id>/cancel", "/live/<account_id>/outflow/<flow_id>/mark_withdrawn",
            "/live/<account_id>/plan/<plan_id>/confirm", "/live/<account_id>/plan/<plan_id>/void",
            "/live/<account_id>/manual_sync/execute", "/live/<account_id>/ib_status", "/live/<account_id>/ib_reauth",
        ),
        "js": ("app/web/static/js/live_data.js", "app/web/static/js/live_modal.js"),
    },
    "信号页": {
        "paths": ("/my-project/data", "/review/approve", "/review/cancel"),
        "js": ("app/web/static/js/signals_data.js",),
    },
    "板块页": {"paths": ("/sectors/data",), "js": ("app/web/static/js/sectors_data.js",)},
}
PATH_PARAM = re.compile(r"<[^<>/]+>")

ARGC = 3
JS_DOM_PROPS = frozenset({
    "body", "bottom", "checked", "children", "content", "ctx", "dataset", "defaults", "detail", "disabled", "family",
    "hidden", "href", "left", "length", "location", "message", "ok", "parsed", "prototype", "raw", "right", "size", "status",
    "style", "target", "title", "tooltip", "top", "type", "value",
})

FIELD_READ = re.compile(r"(?<![\w$])([A-Za-z_$][\w$]*|\)|\])\s*\.\s*([a-z][a-z0-9_]*)\b(?!\s*\()")
OWN_KEY = re.compile(r"(?<![\w$.])([a-z][a-z0-9_]*)\s*:(?!:)")


def _comment(src, i):
    if src.startswith("//", i):
        j = src.find("\n", i)
        return "", len(src) if j < 0 else j
    j = src.find("*/", i + 2)
    j = len(src) if j < 0 else j + 2
    return "\n" * src.count("\n", i, j), j


def _quoted(src, i):
    quote, j = src[i], i + 1
    while j < len(src) and src[j] not in (quote, "\n"):
        j += 2 if src[j] == "\\" else 1
    return quote * 2, j + 1


def _template(src, i):
    out, i = ["``"], i + 1
    while i < len(src) and src[i] != "`":
        if src[i] == "\\":
            i += 2
        elif src.startswith("${", i):
            depth, j = 1, i + 2
            while j < len(src) and depth:
                depth += {"{": 1, "}": -1}.get(src[j], 0)
                j += 1
            out.append(" " + js_code(src[i + 2:j - 1]) + " ")
            i = j
        else:
            out.append("\n" if src[i] == "\n" else "")
            i += 1
    return "".join(out), i + 1


def js_code(src):
    """去掉注释, 字符串内容换成空串, 模板字符串只保留 ${...} 里的表达式; 换行原样保留, 行号不变."""
    out, i = [], 0
    while i < len(src):
        if src.startswith(("//", "/*"), i):
            text, i = _comment(src, i)
        elif src[i] in "'\"":
            text, i = _quoted(src, i)
        elif src[i] == "`":
            text, i = _template(src, i)
        else:
            text, i = src[i], i + 1
        out.append(text)
    return "".join(out)


def js_field_reads(src):
    code = js_code(src)
    own = set(OWN_KEY.findall(code))
    reads = {}
    for lineno, line in enumerate(code.splitlines(), 1):
        for m in FIELD_READ.finditer(line):
            name = m.group(2)
            if name not in JS_DOM_PROPS and name not in own and m.group(1) != "dataset":
                reads.setdefault(name, lineno)
    return reads


def captured_fields(capture_dir):
    fields = {}
    for path in Path(capture_dir).glob("*.jsonl"):
        for line in path.read_text(encoding="utf-8").splitlines():
            rec = json.loads(line)
            fields.setdefault(rec["path"], set()).update(rec["keys"])
    return fields


def _path_pattern(path):
    return re.compile("".join(
        "[^/]+" if PATH_PARAM.fullmatch(part) else re.escape(part) for part in re.split(r"(<[^<>/]+>)", path)) + "$")


def _matched(path, fields):
    pattern = _path_pattern(path)
    return [seen for seen in fields if pattern.match(seen)]


def main():
    if len(sys.argv) != ARGC:
        print("usage: web_field_check.py <工作区> <收集目录>", file=sys.stderr)
        return 2
    wt, capture_dir = sys.argv[1], sys.argv[2]
    fields = captured_fields(capture_dir)
    if not fields:
        print(f"ERROR: 收集目录 {capture_dir} 里没有任何接口返回记录, 判不了", file=sys.stderr)
        return 2
    bad = 0
    for page, spec in PAGES.items():
        matched = {p: _matched(p, fields) for p in spec["paths"]}
        for p in (p for p, seen in matched.items() if not seen):
            print(f"FIELD_ENDPOINT_UNSEEN {page} {p}: 网页测试里一次都没请求过这个数据接口, 补一条经它取数据的测试")
            bad += 1
        given = set().union(*(fields[seen] for seen_list in matched.values() for seen in seen_list))
        for js in spec["js"]:
            src = Path(wt, js).read_text(encoding="utf-8")
            for name, lineno in sorted(js_field_reads(src).items(), key=lambda kv: kv[1]):
                if name not in given:
                    print(f"FIELD_MISSING {js}:{lineno} {name}: {page}数据接口 {'、'.join(spec['paths'])} 在测试里的返回没有这个字段")
                    bad += 1
    print(f"FIELD_PAGES={len(PAGES)} FIELD_BAD={bad}")
    return 3 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
