"""change_tier.py <FEAT_WT>
       change_tier.py --round <FEAT_WT> [--since <提交>]
       change_tier.py --money-files <FEAT_WT>

开发分界点: 实现做完后按实际改动判本批走完整流程还是快速流程 (agent-framework/skills/zda/SKILL.md 的「两套开发模式」)。
判完整的 (任一条):
  调用  改了逻辑的函数 / 方法 / 类体 / 模块级变量与语句被动钱代码用到。动钱代码 = 从入口沿调用与引用找全的那片:
        入口是 ENTRIES 登记为动钱的程序的 __main__ 块, 加网页全部提交类接口 (route 带 POST); 引用含传函数当回调、
        字符串写的模块名 (python -m 起的子程序)、导入时执行的模块顶层; 对象.方法 认不出对象时按方法名连到本模块与它导入的
        模块里的同名方法, 不是内置类型方法名的再连到业务代码全部同名方法
  写表  程序 (__main__ 块或网页提交类接口) 直接或经调用写了动钱代码提到的表: 这个程序调得到的那片也算动钱代码, 反复做到不再变
  测试  测试文件名 test_<模块>__<函数>.py 指的被测代码是动钱代码时, 这份测试改了就算; conftest 与辅助文件按函数:
        同目录及以下守动钱代码的测试用到它 (名字出现在那份测试里) 才算, 模块级语句与变量改了只要同目录有守动钱代码的测试就算
  工具  tools/ 下脚本从 __main__ 块调得到写库 (任意表) 的代码时, 改了的函数在它调得到的那片里就算
  页面  页面脚本按具名函数切块, 发提交类请求 (method POST / .post() 的函数连同它调到的、调到它的 (跨文件经 window.<对象>
        导出的名字连) 算一片, 改了的函数在这片里就算, 函数外的顶层代码改了而本文件有这片也算, 切不开时有提交类请求就整份算;
        模板里有提交类请求时, 含提交类请求的脚本块、含提交类请求的行或行内事件处理属性 (onclick= 这类) 改了才算, 只改样式与标记不算
  配置  infra/、券商网关与实盘账户配置 (app/core_service/*_gateway/、app/accounts/)、requirements.txt、
        拦截规则 agent-framework/guard/
  解析不了的 app/ tools/ tests/ 下 .py
其余快速。新账号例外: 改动只有一个新实盘账号的全套文件时判快速 (账号配置 app/accounts/<代号>.yaml、
网关目录 app/core_service/<小写代号>_gateway/ 下的文件、进程守护配置 infra/supervisor/live-sync-<代号>.ini 都是新增,
日志切分配置 infra/logrotate/my-project.conf 只多出含小写代号的行), 同批其余文件 (交付记录、教训等) 逐文件判都是快速; 文件不全或撞值由全量测试里的账号全套文件一致性检查拦。改了逻辑 = 语法树比对; docstring、日志调用实参、告警正文关键字参数 (body / body_extra)、只供告警抄录的下划线
局部名的赋值, 这四处字符串改了不算。基线与工作区两边各算一次动钱代码, 删掉的代码按基线那边判。
表 = 以 SELECT / INSERT / UPDATE / DELETE / REPLACE / CREATE / ALTER / DROP / WITH 开头的字符串里 FROM / JOIN / INTO /
UPDATE / TABLE 后的名字; 写 = INSERT / REPLACE / UPDATE / DELETE / CREATE / ALTER / DROP 与 .to_sql("<表>")。
ENTRIES 登记 app/ 下每个带 if __name__ == "__main__" 的程序是不是动钱入口; 有没登记的或登记了却找不到的 exit 2,
新增程序由主线在本批工作区里登记 (框架维护, 用户确认)。

范围: 批次级 = 与 main 的分叉点到工作区 (含未提交与未跟踪), 判出完整时写记号 .dispatch/tier-full, 之后批次级一直判完整;
--round = 工作区相对暂存区, 工作区干净时比 HEAD~1..HEAD;
--round --since <提交> = 比 <提交> 到工作区。
--money-files: 打印工作区里含动钱代码的业务文件, 一行一个 (check_decisions.py E5 用)。
输出: SCOPE=、CHANGED_FILES=、TIER=FULL|FAST; 完整时每条依据一行「FULL <文件>:<位置> <依据>」, 最多列 SHOW_REASONS 条。
exit 0 = 判定完成; 2 = 参数错 / 不是工作区 / 入口登记不全
"""
import ast
import difflib
import re
import shutil
import subprocess
import sys
from collections import defaultdict, deque
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "config"))
import follow_worktree
import project_config

GIT = shutil.which("git") or "git"

ENTRIES = {
    "core_service.paper.stock_main": True,
    "core_service.paper.stock_reconcile": True,
    "core_service.live.live_sync_main": True,
    "data_pipeline.run_pipeline": True,
    "data_pipeline.1_fetch_prices": True,
    "data_pipeline.2_convert_prices": True,
    "data_pipeline.all_signals": True,
    "data_pipeline.refresh_earnings_dates": True,
    "data_pipeline.4_send_email": True,
    "data_pipeline.fetch_sector_flows": False,
    "web.web_app": False,
    "db_init": False,
    "notifier": False,
    "trading_calendar": False,
    "core_service.ib_healthcheck": False,
    "core_service.live.live_open_gate": True,
    "core_service.nav_snapshot": False,
    "core_service.close_nav_judge": True,
    "tiingo.fetch_tiingo_prices": False,
}

GRAPH_ROOTS = ("app/", "tools/", "tests/")
CONFIG_PATHS = ("infra/", "app/accounts/", "agent-framework/guard/")
CONFIG_FILES = ("requirements.txt",)
GATEWAY_RE = re.compile(r"^app/core_service/[^/]+_gateway/")
LOGROTATE_CONF = "infra/logrotate/my-project.conf"
PAGE_RE = re.compile(r"^app/web/(?:static/js/(?!vendor/).*\.js|templates/.*\.html)$")
PAGE_POST_RE = re.compile(r"""method\s*[:=]\s*["']post["']|\.post\s*\(""", re.IGNORECASE)
SCRIPT_BLOCK_RE = re.compile(r"<script\b[^>]*>(.*?)</script>", re.IGNORECASE | re.DOTALL)
INLINE_HANDLER_RE = re.compile(r"""\bon[a-z]+\s*=\s*(?:"[^"]*"|'[^']*')""", re.IGNORECASE)


def template_money_parts(text):
    """模板里跟提交类请求有关的部分: 含提交类请求的脚本块、含提交类请求的行、行内事件处理属性, 空白归一后按出现顺序。"""
    text = text or ""
    blocks = [b for b in SCRIPT_BLOCK_RE.findall(text) if PAGE_POST_RE.search(b)]
    lines = [ln for ln in text.splitlines() if PAGE_POST_RE.search(ln)]
    return [re.sub(r"\s+", " ", t).strip() for t in blocks + lines + INLINE_HANDLER_RE.findall(text)]
CONFIG_WHY = "服务器配置、券商网关与实盘账户配置、依赖清单或拦截规则"
PAGE_WHY = "页面脚本里发提交类请求的那片（网页提交类接口都是动钱入口）"

LOG_METHODS = {"debug", "info", "warning", "warn", "error", "exception", "critical", "log"}
BODY_KWARGS = {"body_extra", "body"}
SQL_START = re.compile(r"^\s*(?:SELECT|INSERT|UPDATE|DELETE|REPLACE|CREATE|ALTER|DROP|WITH)\b", re.IGNORECASE)
TABLE_REF = re.compile(r"\b(?:FROM|JOIN|INTO|UPDATE|TABLE(?:\s+IF\s+(?:NOT\s+)?EXISTS)?)\s+[\"`\[]?(\w+)", re.IGNORECASE)
TABLE_WRITE = re.compile(
    r"\b(?:INSERT(?:\s+OR\s+\w+)?\s+INTO|REPLACE\s+INTO|UPDATE(?:\s+OR\s+\w+)?|DELETE\s+FROM|ALTER\s+TABLE"
    r"|DROP\s+TABLE(?:\s+IF\s+EXISTS)?|CREATE\s+(?:TEMP(?:ORARY)?\s+)?TABLE(?:\s+IF\s+NOT\s+EXISTS)?"
    r"|CREATE\s+(?:UNIQUE\s+)?INDEX(?:\s+IF\s+NOT\s+EXISTS)?\s+\w+\s+ON)\s+[\"`\[]?(\w+)", re.IGNORECASE)
NOT_TABLES = {"sqlite_master", "sqlite_schema", "sqlite_sequence", "pragma_table_info", "json_each", "select", "values",
              "if", "set"}
CAT_HEAD_FIELDS = 3
MAX_REEXPORT_DEPTH = 8
MARKER_LINES = 20
SHOW_REASONS = 30


def _common_method_names():
    import datetime
    import logging
    import pathlib
    import sqlite3
    names = set()
    for t in (dict, list, set, frozenset, str, bytes, tuple, int, float, object, datetime.datetime, datetime.date,
              datetime.timedelta, pathlib.Path, logging.Logger, sqlite3.Connection, sqlite3.Cursor, sqlite3.Row):
        names.update(dir(t))
    try:
        import pandas
    except ImportError:
        return names
    names.update(dir(pandas.DataFrame), dir(pandas.Series))
    return names


COMMON_METHODS = _common_method_names()


def git(wt, *args, check=True):
    out = subprocess.run([GIT, "-C", str(wt), *args], capture_output=True, text=True, check=False)
    if check and out.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {out.stderr.strip()[:200]}")
    return out.stdout


def zlist(text):
    return [p for p in text.split("\0") if p]


class Tree:
    """一份代码快照: rev = 提交号 / "INDEX" (暂存区) / None (工作区, 稀疏检出外的文件取暂存区)。"""

    def __init__(self, wt, rev):
        self.wt, self.rev = Path(wt), rev
        self._cache = {}
        if rev is None:
            tracked = {line[2:]: line[0] for line in zlist(git(wt, "ls-files", "-v", "-z"))}
            self._skip = {p for p, tag in tracked.items() if tag in "Ss" and not (self.wt / p).is_file()}
            on_disk = {p for p in tracked if p in self._skip or (self.wt / p).is_file()}
            self.paths = sorted(on_disk | set(zlist(git(wt, "ls-files", "--others", "--exclude-standard", "-z"))))
        elif rev == "INDEX":
            self.paths = sorted(zlist(git(wt, "ls-files", "-z")))
            self._skip = set(self.paths)
        else:
            self.paths = sorted(zlist(git(wt, "ls-tree", "-r", "--name-only", "-z", rev)))
            self._skip = set()
        self._known = set(self.paths)

    def _read_disk(self, path):
        try:
            return (self.wt / path).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return None

    def _read_blobs(self, paths):
        spec = "" if self.rev in (None, "INDEX") else self.rev
        req = "".join(f"{spec}:{p}\n" for p in paths).encode()
        out = subprocess.run([GIT, "-C", str(self.wt), "cat-file", "--batch"], input=req, capture_output=True,
                             check=False).stdout
        pos = 0
        for p in paths:
            end = out.index(b"\n", pos)
            head = out[pos:end].split()
            pos = end + 1
            if len(head) < CAT_HEAD_FIELDS or head[1] == b"missing":
                self._cache[p] = None
                continue
            size = int(head[2])
            try:
                self._cache[p] = out[pos:pos + size].decode("utf-8")
            except UnicodeDecodeError:
                self._cache[p] = None
            pos += size + 1

    def read_many(self, paths):
        need = [p for p in paths if p not in self._cache]
        blobs = [p for p in need if self.rev is not None or p in self._skip]
        for p in need:
            if p not in blobs:
                self._cache[p] = self._read_disk(p)
        if blobs:
            self._read_blobs(blobs)
        return {p: self._cache.get(p) for p in paths}

    def read(self, path):
        return self.read_many([path])[path] if path in self._known else None


def _all_strings(node):
    return [sub for sub in ast.walk(node) if isinstance(sub, ast.Constant) and isinstance(sub.value, str)]


def _docstring(node):
    body = getattr(node, "body", None)
    if body and isinstance(body[0], ast.Expr):
        first = body[0].value
        if isinstance(first, ast.Constant) and isinstance(first.value, str):
            return [first]
    return []


def _text_strings(node):
    """一个节点自己带来的文案字符串: docstring、日志调用实参、告警正文关键字参数、下划线局部名的赋值。"""
    if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
        return _docstring(node)
    if isinstance(node, ast.Assign) and all(isinstance(t, ast.Name) and t.id.startswith("_") for t in node.targets):
        return _all_strings(node.value)
    if not isinstance(node, ast.Call):
        return []
    found = _all_strings(node) if isinstance(node.func, ast.Attribute) and node.func.attr in LOG_METHODS else []
    for kw in node.keywords:
        if kw.arg in BODY_KWARGS:
            found += _all_strings(kw.value)
    return found


def blank_text(tree):
    marked = {id(s) for node in ast.walk(tree) for s in _text_strings(node)}
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) in marked:
            node.value = ""
    return tree


def logic_line_count(base_text, new_text):
    """两版去掉文案后的语法树逐行比, 增加加删除的行数; 任一版解析不了按两版行数之和计。"""
    try:
        a = ast.unparse(blank_text(ast.parse(base_text or ""))).splitlines()
        b = ast.unparse(blank_text(ast.parse(new_text or ""))).splitlines()
    except SyntaxError:
        return len((new_text or "").splitlines()) + len((base_text or "").splitlines())
    return sum(1 for line in difflib.ndiff(a, b) if line[:1] in "+-")


def module_name(path):
    p = path[:-3]
    if path.startswith("app/"):
        p = p[4:]
    parts = p.split("/")
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def is_main_block(stmt):
    if not isinstance(stmt, ast.If) or not isinstance(stmt.test, ast.Compare):
        return False
    sides = [stmt.test.left, *stmt.test.comparators]
    return (any(isinstance(s, ast.Name) and s.id == "__name__" for s in sides)
            and any(isinstance(s, ast.Constant) and s.value == "__main__" for s in sides))


def assigned_names(stmt):
    targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
    names = []
    for t in targets:
        if isinstance(t, ast.Name):
            names.append(t.id)
        elif isinstance(t, (ast.Tuple, ast.List)) and all(isinstance(e, ast.Name) for e in t.elts):
            names.extend(e.id for e in t.elts)
        else:
            return []
    return names


def _posts_method(kw):
    return kw.arg == "methods" and any(isinstance(c, ast.Constant) and str(c.value).upper() == "POST"
                                       for c in ast.walk(kw.value))


def is_post_route(func):
    return any(isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute)
               and (dec.func.attr == "post" or (dec.func.attr == "route" and any(map(_posts_method, dec.keywords))))
               for dec in func.decorator_list)


class Mod:
    """一个模块切成节点: 函数、类体、方法、模块级变量、其余模块顶层、__main__ 块。"""

    def __init__(self, name, path, tree):
        self.name, self.path = name, path
        self.funcs, self.classes, self.methods, self.vars = {}, {}, defaultdict(dict), {}
        self.nodes = defaultdict(list)
        self.owner = {}
        self.post_routes = []
        self.modkey = f"{name}:<module>"
        self.nodes[self.modkey] = []
        for stmt in tree.body:
            self._add(stmt)
        self.imports = self.imports_in(self.nodes[self.modkey])

    def _add(self, stmt):
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            key = f"{self.name}:{stmt.name}"
            self.nodes[key] = [stmt]
            self.funcs[stmt.name] = key
            if is_post_route(stmt):
                self.post_routes.append(key)
        elif isinstance(stmt, ast.ClassDef):
            self._add_class(stmt)
        elif is_main_block(stmt):
            self.nodes[f"{self.name}:__main__"] = list(stmt.body)
            self.nodes[self.modkey].extend(stmt.orelse)
        elif isinstance(stmt, (ast.Assign, ast.AnnAssign, ast.AugAssign)) and assigned_names(stmt):
            for var in assigned_names(stmt):
                self.nodes[f"{self.name}:={var}"].append(stmt)
                self.vars[var] = f"{self.name}:={var}"
        else:
            self.nodes[self.modkey].append(stmt)

    def _add_class(self, stmt):
        ckey = f"{self.name}:{stmt.name}"
        self.classes[stmt.name] = ckey
        self.owner[ckey] = stmt.name
        self.nodes[ckey] = [*stmt.decorator_list, *stmt.bases, *stmt.keywords]
        for sub in stmt.body:
            if not isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.nodes[ckey].append(sub)
                continue
            mkey = f"{self.name}:{stmt.name}.{sub.name}"
            self.nodes[mkey] = [sub]
            self.methods[stmt.name][sub.name] = mkey
            self.owner[mkey] = stmt.name
            if is_post_route(sub):
                self.post_routes.append(mkey)

    def imports_in(self, stmts):
        found = {}
        for node in (n for stmt in stmts for n in ast.walk(stmt)):
            if isinstance(node, ast.Import):
                for a in node.names:
                    found[a.asname or a.name.split(".")[0]] = ("mod", a.name if a.asname else a.name.split(".")[0])
                    if not a.asname and "." in a.name:
                        found.setdefault("\0" + a.name, ("mod", a.name))
            elif isinstance(node, ast.ImportFrom):
                base = self._from_base(node)
                found.update({a.asname or a.name: ("from", base, a.name) for a in node.names if a.name != "*"})
        return found

    def _from_base(self, stmt):
        if not stmt.level:
            return stmt.module or ""
        pkg = self.name.split(".")
        if not self.path.endswith("__init__.py"):
            pkg = pkg[:-1]
        pkg = pkg[:len(pkg) - (stmt.level - 1)] if stmt.level > 1 else pkg
        return ".".join([*pkg, *([stmt.module] if stmt.module else [])])


class Graph:
    """app/ tools/ tests/ 下全部 .py 的引用关系: edges[节点] = 它用到的节点。"""

    def __init__(self, tree):
        self.mods, self.by_path, self.broken = {}, {}, []
        self._load(tree)
        self.method_index = defaultdict(list)
        for mod in self.mods.values():
            if mod.path.startswith("app/"):
                for meths in mod.methods.values():
                    for meth, key in meths.items():
                        self.method_index[meth].append((mod.name, key))
        self.node_mod = {key: mod for mod in self.mods.values() for key in mod.nodes}
        self.edges = {key: self._refs(mod, key, stmts) for mod in self.mods.values() for key, stmts in mod.nodes.items()}
        self.rev = defaultdict(set)
        for src, dsts in self.edges.items():
            for d in dsts:
                self.rev[d].add(src)
        self._tables = {}

    def _load(self, tree):
        py = [p for p in tree.paths if p.endswith(".py") and p.startswith(GRAPH_ROOTS)]
        for path, text in tree.read_many(py).items():
            if text is None:
                continue
            try:
                parsed = blank_text(ast.parse(text))
            except SyntaxError:
                self.broken.append(path)
                continue
            mod = Mod(module_name(path), path, parsed)
            self.mods[mod.name] = mod
            self.by_path[path] = mod

    def _module_keys(self, name):
        parts = name.split(".")
        names = [".".join(parts[:i]) for i in range(1, len(parts) + 1)]
        return {f"{n}:<module>" for n in names if n in self.mods}

    def class_keys(self, mod, cls):
        return {mod.classes[cls]} | {k for m, k in mod.methods[cls].items() if m.startswith("__") and m.endswith("__")}

    def symbol(self, modname, sym, depth=0):
        mod = self.mods.get(modname)
        if mod is None or depth > MAX_REEXPORT_DEPTH:
            return set()
        if sym in mod.classes:
            return self.class_keys(mod, sym)
        direct = mod.funcs.get(sym) or mod.vars.get(sym)
        if direct:
            return {direct}
        if f"{modname}.{sym}" in self.mods:
            return self._module_keys(f"{modname}.{sym}")
        if sym in mod.imports:
            return self._import_target(mod.imports[sym], depth + 1)
        return {mod.modkey}

    def _import_target(self, imp, depth=0):
        if imp[0] == "mod":
            return self._module_keys(imp[1])
        _, base, sym = imp
        if f"{base}.{sym}" in self.mods:
            return self._module_keys(f"{base}.{sym}")
        return self.symbol(base, sym, depth)

    def _as_module(self, imports, expr):
        if isinstance(expr, ast.Attribute):
            base = self._as_module(imports, expr.value)
            joined = f"{base}.{expr.attr}" if base else None
            return joined if joined in self.mods else None
        imp = imports.get(expr.id) if isinstance(expr, ast.Name) else None
        if not imp:
            return None
        name = imp[1] if imp[0] == "mod" else f"{imp[1]}.{imp[2]}"
        return name if name in self.mods else None

    def _as_class(self, mod, imports, expr):
        if not isinstance(expr, ast.Name):
            return None
        if expr.id in mod.classes:
            return mod, expr.id
        imp = imports.get(expr.id)
        src = self.mods.get(imp[1]) if imp and imp[0] == "from" else None
        return (src, imp[2]) if src and imp[2] in src.classes else None

    def _fallback(self, mod, imports, attr):
        near = {mod.name} | {imp[1] for imp in imports.values()}
        cands = {key for m, key in self.method_index.get(attr, ()) if m in near}
        if not cands and attr not in COMMON_METHODS:
            cands = {key for _, key in self.method_index.get(attr, ())}
        return cands

    def _name_refs(self, mod, imports, name):
        if name in mod.classes:
            return self.class_keys(mod, name)
        direct = mod.funcs.get(name) or mod.vars.get(name)
        if direct:
            return {direct}
        return self._import_target(imports[name]) if name in imports else set()

    def _attr_refs(self, mod, imports, cls, node):
        target = self._as_module(imports, node.value)
        if target:
            return self.symbol(target, node.attr)
        owner = self._as_class(mod, imports, node.value)
        if owner and node.attr in owner[0].methods[owner[1]]:
            return {owner[0].methods[owner[1]][node.attr]}
        if isinstance(node.value, ast.Name) and node.value.id in ("self", "cls") and cls and node.attr in mod.methods[cls]:
            return {mod.methods[cls][node.attr]}
        return self._fallback(mod, imports, node.attr)

    def _str_refs(self, value):
        if value not in self.mods:
            return set()
        main = f"{value}:__main__"
        return self._module_keys(value) | ({main} if main in self.mods[value].nodes else set())

    def _refs(self, mod, key, stmts):
        out = {mod.modkey}
        cls = mod.owner.get(key)
        if cls and key != mod.classes.get(cls):
            out.add(mod.classes[cls])
        local = mod.imports_in(stmts)
        for imp in local.values():
            out |= self._module_keys(imp[1])
        imports = {**mod.imports, **local}
        for node in (n for stmt in stmts for n in ast.walk(stmt)):
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                out |= self._name_refs(mod, imports, node.id)
            elif isinstance(node, ast.Attribute):
                out |= self._attr_refs(mod, imports, cls, node)
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                out |= self._str_refs(node.value)
        out.discard(key)
        return out

    def closure(self, starts):
        seen = set(starts)
        queue = deque(starts)
        while queue:
            for nxt in self.edges.get(queue.popleft(), ()):
                if nxt not in seen:
                    seen.add(nxt)
                    queue.append(nxt)
        return seen

    def upstream(self, starts, allowed):
        seen = {s for s in starts if allowed(s)}
        queue = deque(seen)
        while queue:
            for prev in self.rev.get(queue.popleft(), ()):
                if prev not in seen and allowed(prev):
                    seen.add(prev)
                    queue.append(prev)
        return seen

    def _strings(self, key):
        for node in (n for stmt in self.node_mod[key].nodes[key] for n in ast.walk(stmt)):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value:
                yield node.value
            elif isinstance(node, ast.JoinedStr):
                yield "".join(v.value if isinstance(v, ast.Constant) else "{}" for v in ast.iter_child_nodes(node))

    def tables(self, key):
        """(提到的表, 写的表)。"""
        if key in self._tables:
            return self._tables[key]
        refs, writes = set(), set()
        for part in (p for s in self._strings(key) for p in s.split(";") if SQL_START.match(p)):
            refs.update(t.lower() for t in TABLE_REF.findall(part))
            writes.update(t.lower() for t in TABLE_WRITE.findall(part))
        for node in (n for stmt in self.node_mod[key].nodes[key] for n in ast.walk(stmt)):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "to_sql":
                args = [*node.args[:1], *(k.value for k in node.keywords if k.arg == "name")]
                writes.update(a.value.lower() for a in args if isinstance(a, ast.Constant) and isinstance(a.value, str))
        self._tables[key] = (refs - NOT_TABLES, writes - NOT_TABLES)
        return self._tables[key]


JS_HEADER = re.compile(r"\bfunction\s+(\w+)\s*\(|\b(\w+)\s*[:=]\s*(?:async\s+)?function\s*\("
                       r"|\b(\w+)\s*=\s*(?:async\s+)?(?:\([^()]*\)|\w+)\s*=>\s*\{")
JS_IDENT = re.compile(r"[A-Za-z_$][\w$]*")
JS_REGEX_BEFORE = set("(,=:[!&|?{};+-*%<>~^")
JS_EXPORT = re.compile(r"window\.([\w$]+)\s*=\s*\{([^{}]*)\}")
JS_QUOTES = "'\"`"


def _js_string_end(text, i):
    j = i + 1
    while j < len(text) and text[j] != text[i]:
        j += 2 if text[j] == "\\" else 1
    return j if j < len(text) else None


def _js_regex_end(text, i):
    j, in_class = i + 1, False
    while j < len(text) and (in_class or text[j] != "/"):
        if text[j] == "\n":
            return None
        if text[j] == "\\":
            j += 1
        elif text[j] in "[]":
            in_class = text[j] == "["
        j += 1
    return j if j < len(text) else None


def _js_skip(text, i, last):
    """i 处若是字符串、注释或正则字面量, 返回它最后一个字符的下标; 不是返回 -1; 括不回来返回 None。"""
    if text[i] in JS_QUOTES:
        return _js_string_end(text, i)
    if text.startswith("//", i):
        j = text.find("\n", i)
        return (len(text) if j < 0 else j) - 1
    if text.startswith("/*", i):
        j = text.find("*/", i + 2)
        return None if j < 0 else j + 1
    if text[i] == "/" and (last in JS_REGEX_BEFORE or not last):
        return _js_regex_end(text, i)
    return -1


def js_code_only(text):
    """字符串、模板字符串、注释、正则字面量换成等长空格 (换行保留), 下标与原文对齐; 括不回来返回 None。"""
    out, i, last = list(text), 0, ""
    while i < len(text):
        end = _js_skip(text, i, last)
        if end is None:
            return None
        if end < 0:
            last = text[i] if not text[i].isspace() else last
            i += 1
            continue
        for k in range(i, end + 1):
            out[k] = out[k] if out[k] == "\n" else " "
        last, i = "s", end + 1
    return "".join(out)


def _js_close(code, start, pair):
    depth = 0
    for j in range(start, len(code)):
        depth += {pair[0]: 1, pair[1]: -1}.get(code[j], 0)
        if depth == 0:
            return j
    return None


def _js_spans(code):
    spans = []
    for m in JS_HEADER.finditer(code):
        if m.group(3):
            start = m.end() - 1
        else:
            close = _js_close(code, m.end() - 1, "()")
            start = code.find("{", close) if close is not None else -1
        end = _js_close(code, start, "{}") if start >= 0 else None
        if end is None:
            return None
        spans.append((m.start(), end + 1, m.group(1) or m.group(2) or m.group(3)))
    return sorted(spans)


def js_functions(text):
    """页面脚本按具名函数切块: {名字: (原文, 代码)}, 不在任何函数里的归「<top>」, 嵌套的归最里层; 切不开返回 None。"""
    code = js_code_only(text)
    spans = _js_spans(code) if code is not None else None
    if spans is None:
        return None
    owner = ["<top>"] * len(text)
    used = defaultdict(int)
    names = []
    for a, b, name in spans:
        used[name] += 1
        key = name if used[name] == 1 else f"{name}#{used[name]}"
        names.append(key)
        owner[a:b] = [key] * (b - a)
    raw, cod = defaultdict(list), defaultdict(list)
    for k, ch in enumerate(text):
        raw[owner[k]].append(ch)
        cod[owner[k]].append(code[k])
    return {k: ("".join(raw[k]), "".join(cod[k])) for k in ["<top>", *names]}


def _js_exports(files):
    exports = defaultdict(dict)
    for p, fs in files.items():
        local = {k.split("#")[0]: k for k in fs if k != "<top>"}
        for m in JS_EXPORT.finditer(fs["<top>"][1]):
            for left, _, right in (item.partition(":") for item in m.group(2).split(",")):
                name = (right or left).strip()
                if name in local:
                    exports[m.group(1)][left.strip()] = (p, local[name])
    return exports


def _js_edges(files, exports):
    edges = {}
    for p, fs in files.items():
        local = {k.split("#")[0]: k for k in fs if k != "<top>"}
        for k, (_, code) in fs.items():
            out = {(p, local[t]) for t in JS_IDENT.findall(code) if t in local}
            for obj, names in exports.items():
                out.update(names[m.group(1)] for m in re.finditer(r"\b" + re.escape(obj) + r"\.([\w$]+)", code)
                           if m.group(1) in names)
            out.discard((p, k))
            edges[(p, k)] = out
    return edges


def _spread(starts, edges):
    out, queue = set(starts), deque(starts)
    while queue:
        for d in edges.get(queue.popleft(), ()):
            if d not in out and d[1] != "<top>":
                out.add(d)
                queue.append(d)
    return out


def js_money(files):
    """{文件: js_functions 结果} 里发提交类请求的函数, 连同它调到的与调到它的函数 (跨文件经 window.<对象> 导出的名字连)。"""
    edges = _js_edges(files, _js_exports(files))
    rev = defaultdict(set)
    for k, ds in edges.items():
        for d in ds:
            rev[d].add(k)
    posts = {(p, k) for p, fs in files.items() for k, (r, _) in fs.items() if k != "<top>" and PAGE_POST_RE.search(r)}
    return _spread(posts, edges) | _spread(posts, rev)


class Pages:
    """一份快照上的全部页面脚本: 按函数切块, 算出发提交类请求的那片; 切不开的文件记进 broken。"""

    def __init__(self, tree):
        paths = [p for p in tree.paths if PAGE_RE.match(p) and p.endswith(".js")]
        self.files, self.broken, self.texts = {}, set(), tree.read_many(paths)
        for p, t in self.texts.items():
            fs = js_functions(t or "")
            if fs is None:
                self.broken.add(p)
            else:
                self.files[p] = fs
        self.money = js_money(self.files)

    def norm(self, path):
        return {k: re.sub(r"\s+", " ", v[0]).strip() for k, v in self.files.get(path, {}).items()}


def js_changed_money(path, base_pages, new_pages):
    """页面脚本改动落在发提交类请求那片里的函数名; 切不开时有提交类请求就整份算 (返回 ["<整份>"])。"""
    if path in base_pages.broken or path in new_pages.broken:
        texts = (base_pages.texts.get(path), new_pages.texts.get(path))
        return ["<整份>"] if any(PAGE_POST_RE.search(t or "") for t in texts) else []
    a, b = base_pages.norm(path), new_pages.norm(path)
    changed = {k for k in set(a) | set(b) if a.get(k) != b.get(k)}
    hits = set()
    for pages in (base_pages, new_pages):
        in_file = {k for q, k in pages.money if q == path}
        hits |= changed & in_file
        if "<top>" in changed and in_file:
            hits.add("<top>")
    return sorted(hits)


def test_subject(graph, path):
    """测试文件名 test_<模块>__<函数>.py 指的被测代码; 不是这种名字 (conftest、辅助文件) 返回 None。"""
    stem = Path(path).stem
    if not stem.startswith("test_") or "__" not in stem[5:]:
        return None
    part, func = stem[5:].split("__", 1)
    app_mods = [m for m in graph.mods.values() if m.path.startswith("app/")]
    mods = [m for m in app_mods if m.name.split(".")[-1] == part]
    mods = mods or [m for m in app_mods if m.name == part or m.name.startswith(part + ".")]
    keys = {k for m in mods for k in m.nodes if k.split(":", 1)[1] == func or k.split(":", 1)[1].endswith("." + func)}
    return keys or {k for m in mods for k in m.nodes}


def _names_in(mod):
    names = set()
    for n in (n for stmts in mod.nodes.values() for stmt in stmts for n in ast.walk(stmt)):
        if isinstance(n, ast.Name):
            names.add(n.id)
        elif isinstance(n, ast.arg):
            names.add(n.arg)
        elif isinstance(n, ast.Attribute):
            names.add(n.attr)
    return names


class Money:
    """一份快照上的动钱代码: entry 入口那片, data 写动钱表的程序那片 (附写的表), tool_full 一次性脚本里写库的那片。"""

    def __init__(self, graph):
        self.g = graph
        runnable = {m.name for m in graph.mods.values() if m.path.startswith("app/") and f"{m.name}:__main__" in m.nodes}
        self.errors = [f"app/ 下的程序 {n} 没登记: 在 change_tier.py 的 ENTRIES 写明是不是动钱入口"
                       for n in sorted(runnable - set(ENTRIES))]
        self.errors += [f"ENTRIES 登记的程序 {n} 找不到带 __main__ 块的模块: 删掉或改成现在的模块名"
                        for n in sorted(set(ENTRIES) - runnable)]
        self.app = {k for k, m in graph.node_mod.items() if m.path.startswith("app/")}
        entries = {f"{n}:__main__" for n, money in ENTRIES.items() if money and n in runnable}
        entries.update(k for m in graph.mods.values() if m.path.startswith("app/") for k in m.post_routes)
        self.entry = graph.closure(entries) & self.app
        self.data = {}
        self.all = self._data_fixpoint()
        self.functional = {k for k in self.all if not k.endswith(":<module>") and ":=" not in k}
        self.tool_full = self._tool_full()
        self._money_tests = None

    def _is_top(self, key):
        return key.endswith(":__main__") or key in self.g.node_mod[key].post_routes

    def _data_fixpoint(self):
        money = set(self.entry)
        while True:
            tables = set().union(*(self.g.tables(k)[0] for k in money))
            writers = {k for k in self.app if self.g.tables(k)[1] & tables}
            tops = {k for k in self.g.upstream(writers, self.app.__contains__) if self._is_top(k)}
            new = set(self.entry)
            for top in sorted(tops - self.entry):
                reach = self.g.closure({top}) & self.app
                wrote = sorted(set().union(*(self.g.tables(k)[1] for k in reach)) & tables)
                for k in reach - self.entry:
                    self.data.setdefault(k, (top, wrote))
                new |= reach
            if new == money:
                return money
            money = new

    def _tool_full(self):
        writers = {k for k in self.g.edges if self.g.tables(k)[1]}
        out = set()
        for mod in self.g.mods.values():
            if mod.path.startswith("tools/"):
                main = f"{mod.name}:__main__"
                reach = self.g.closure({main} if main in mod.nodes else set(mod.nodes))
                if reach & writers:
                    out |= reach & set(mod.nodes)
        return out

    def why(self, key):
        if key in self.entry:
            return "动钱入口调得到"
        top, wrote = self.data[key]
        return f"所在程序 {top.split(':')[0]} 写动钱代码读写的表 {', '.join(wrote[:3])}"

    def money_tests(self):
        if self._money_tests is None:
            self._money_tests = {}
            for path, mod in self.g.by_path.items():
                sub = test_subject(self.g, path) if path.startswith("tests/") else None
                if sub and sub & self.functional:
                    self._money_tests[path] = _names_in(mod)
        return self._money_tests

    def test_hit(self, path, key):
        """被测代码是动钱代码的测试文件整份算; conftest 与辅助文件按函数: 同目录及以下守动钱代码的测试用到它才算。"""
        subject = test_subject(self.g, path)
        if subject is not None:
            hit = sorted(subject & self.functional)
            return f"测试的是动钱代码 {hit[0]}" if hit else None
        folder = str(Path(path).parent) + "/"
        users = sorted(p for p in self.money_tests() if p.startswith(folder))
        name = key.split(":", 1)[1]
        if name.startswith(("<", "=")):
            return f"守动钱代码的测试 {users[0]} 等共用" if users else None
        user = next((p for p in users if name.split(".")[-1] in self.money_tests()[p]), None)
        return f"守动钱代码的测试 {user} 用到它" if user else None


def node_dumps(text, path):
    try:
        tree = blank_text(ast.parse(text))
    except SyntaxError:
        return None
    mod = Mod(module_name(path), path, tree)
    return {k: "\n".join(ast.dump(s) for s in v) for k, v in mod.nodes.items()}


def changed_nodes(base_text, new_text, path):
    a = node_dumps(base_text, path) if base_text is not None else {}
    b = node_dumps(new_text, path) if new_text is not None else {}
    if a is None or b is None:
        return None
    return sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))


def _diff_files(wt, base, untracked):
    files = zlist(git(wt, "diff", "--name-only", "--no-renames", "-z", *([base] if base else [])))
    return sorted(set(files) | set(untracked))


def scope_of(wt, *, round_mode, since):
    """返回 (基线快照标识, 改动文件, SCOPE 说明)。"""
    untracked = zlist(git(wt, "ls-files", "--others", "--exclude-standard", "-z"))
    if not round_mode:
        base = git(wt, "merge-base", "main", "HEAD").strip()
        return base, _diff_files(wt, base, untracked), "batch"
    if since:
        return since, _diff_files(wt, since, untracked), f"round（比 {since[:8]} 到工作区）"
    files = _diff_files(wt, None, untracked)
    prev = git(wt, "rev-parse", "--verify", "--quiet", "HEAD~1", check=False).strip()
    if files or not prev:
        return "INDEX", files, "round"
    return prev, _diff_files(wt, prev, untracked), f"round（比 {prev[:8]} 到工作区）"


def judge(wt, *, round_mode=False, since=None, record=False):
    """返回 (tier, 依据行, 改动文件, SCOPE 说明, 入口登记错误); 批次级判过完整就一直完整 (记号 .dispatch/tier-full)。"""
    base_rev, files, scope = scope_of(wt, round_mode=round_mode, since=since)
    tier, reasons, errors = judge_trees(Tree(wt, None), Tree(wt, base_rev), files)
    if not round_mode and not errors:
        marker = Path(wt) / ".dispatch" / "tier-full"
        if tier == "FULL" and record:
            marker.parent.mkdir(exist_ok=True)
            marker.write_text("\n".join(reasons[:MARKER_LINES]) + "\n", encoding="utf-8")
        elif tier == "FAST" and marker.is_file():
            tier, reasons = "FULL", [f"FULL {marker} 本批此前判过完整, 之后一直按完整走"]
    return tier, reasons, files, scope, errors


class Judge:
    """基线与工作区两份快照上逐个改动文件给依据。"""

    def __init__(self, new_tree, base_tree):
        self.trees = (base_tree, new_tree)
        self.graphs = (Graph(base_tree), Graph(new_tree))
        self.money = tuple(Money(g) for g in self.graphs)
        self._pages = None

    def pages(self):
        if self._pages is None:
            self._pages = tuple(Pages(t) for t in self.trees)
        return self._pages

    def page(self, path):
        if path.endswith(".js"):
            return [f"FULL {path}:{name} {PAGE_WHY}" for name in js_changed_money(path, *self.pages())]
        texts = [t.read(path) or "" for t in self.trees]
        if any(PAGE_POST_RE.search(t) for t in texts) and len({tuple(template_money_parts(t)) for t in texts}) > 1:
            return [f"FULL {path} 模板里发提交类请求的脚本块、提交行或行内事件处理改了（网页提交类接口都是动钱入口）"]
        return []

    def python(self, path):
        nodes = changed_nodes(*(t.read(path) for t in self.trees), path)
        if nodes is None:
            return [f"FULL {path} 解析不了"]
        out = []
        for key in nodes:
            label = f"FULL {path}:{key.split(':', 1)[1]}"
            if path.startswith("tests/"):
                hit = next((h for h in (m.test_hit(path, key) for m in self.money) if h), None)
                out += [f"{label} {hit}"] if hit else []
            elif path.startswith("tools/"):
                out += [f"{label} 一次性脚本里写库的那片"] if any(key in m.tool_full for m in self.money) else []
            else:
                out += [f"{label} {m.why(key)}" for m in self.money if key in m.all][:1]
        return out

    def file(self, path):
        if path.startswith(CONFIG_PATHS) or path in CONFIG_FILES or GATEWAY_RE.match(path):
            return [f"FULL {path} {CONFIG_WHY}"]
        if PAGE_RE.match(path):
            return self.page(path)
        if path.endswith(".py") and path.startswith(GRAPH_ROOTS):
            return self.python(path)
        return []


def new_account_only(new_tree, base_tree, files):
    """改动只有一个新实盘账号的全套文件 (新账号例外, 见头部说明)。"""
    accounts = {Path(f).stem for f in files if f.startswith("app/accounts/") and f.endswith(".yaml")}
    if len(accounts) != 1:
        return False
    code = accounts.pop()
    added = {f"app/accounts/{code}.yaml", f"infra/supervisor/live-sync-{code}.ini"}
    gateway = f"app/core_service/{code.lower()}_gateway/"
    for path in files:
        if path == LOGROTATE_CONF:
            old, new = (t.read(path) or "" for t in (base_tree, new_tree))
            diff = list(difflib.ndiff(old.splitlines(), new.splitlines()))
            if any(d.startswith("- ") for d in diff) or not all(
                    code.lower() in d for d in diff if d.startswith("+ ")):
                return False
        elif not ((path in added or path.startswith(gateway)) and path not in base_tree._known):
            return False
    return True


def judge_trees(new_tree, base_tree, files):
    j = Judge(new_tree, base_tree)
    by_path = {path: j.file(path) for path in files}
    cfg = project_config.load_config(getattr(new_tree, "wt", None))
    extra_full = tuple(cfg.get("risk", {}).get("full_tier_paths") or ())
    risk_label = cfg.get("risk", {}).get("label") or "关键业务风险"
    for path in files:
        if any(path == p or path.startswith(p.rstrip("/") + "/") for p in extra_full):
            by_path.setdefault(path, []).append(f"{path}: 命中项目配置的「{risk_label}」高风险路径")
    if new_account_only(new_tree, base_tree, [path for path in files if by_path[path]]):
        return "FAST", [], sorted(set(j.money[1].errors))
    reasons = [r for path in files for r in by_path[path]]
    return ("FULL" if reasons else "FAST"), reasons, sorted(set(j.money[1].errors))


def money_files(wt):
    g = Graph(Tree(wt, None))
    m = Money(g)
    return sorted({g.node_mod[k].path for k in m.functional}), m.errors


def parse_args(argv):
    """返回 (选项, 报错); 选项 = {wt, round, money, since}。"""
    opts = {"round": "--round" in argv, "money": "--money-files" in argv, "since": None}
    args = [a for a in argv if a not in ("--round", "--money-files")]
    if "--since" in args:
        i = args.index("--since")
        if not opts["round"] or i + 1 >= len(args):
            return None, "--since 只跟 --round 一起用, 后面写提交号"
        opts["since"] = args.pop(i + 1)
        args.pop(i)
    if len(args) != 1 or (opts["round"] and opts["money"]):
        return None, __doc__
    opts["wt"] = Path(args[0])
    return opts, check_args(opts)


def check_args(opts):
    wt = opts["wt"]
    if not wt.is_dir() or git(wt, "rev-parse", "--is-inside-work-tree", check=False).strip() != "true":
        return f"不是 Git 工作区: {wt}"
    if opts["since"] and not git(wt, "rev-parse", "--verify", "--quiet", f"{opts['since']}^{{commit}}", check=False).strip():
        return f"--since 不是可用的提交: {opts['since']}"
    if not opts["round"] and not git(wt, "rev-parse", "--verify", "--quiet", "main", check=False).strip():
        return f"工作区找不到 main: {wt}"
    return None


def main(argv):
    opts, err = parse_args(argv)
    if err:
        print(f"ERROR: {err}", file=sys.stderr)
        return 2
    if opts["money"]:
        files, errors = money_files(opts["wt"])
        lines = files
    else:
        tier, reasons, files, scope, errors = judge(opts["wt"], round_mode=opts["round"], since=opts["since"],
                                                    record=not opts["round"])
        more = [f"（另 {len(reasons) - SHOW_REASONS} 条依据未列）"] if len(reasons) > SHOW_REASONS else []
        lines = [f"SCOPE={scope}", f"CHANGED_FILES={len(files)}", f"TIER={tier}", *reasons[:SHOW_REASONS], *more]
    for e in errors:
        print(f"ERROR: {e}", file=sys.stderr)
    if errors:
        return 2
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    follow_worktree.follow(__file__)
    sys.exit(main(sys.argv[1:]))
