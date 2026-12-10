"""写法检查自检: 逐个样例建临时工作区, 跑完整检查入口, 比对样例登记的每条规则报出位置与预期是否逐条相同。

用法: standards_check_selftest.py
样例: 同目录 standards_check_cases.json, 每个样例写 name、files（相对路径 → 文件全文）、
      rules（本样例考核的规则号）、expect（规则号 → 预期报出位置列表, 合规样例为空）
另核每个规则号至少有一个预期报出位置非空的违规样例; UNCASED_BASELINE 是还没配违规样例的存量, 只减不增,
改到其中哪条规则的判定就给它补违规样例并从名单删掉。
样例带 "strict": true 时是全规则合规样例: 完整检查对它任何规则都不许报出。每个规则号至少有一个 rules 里列了它的
全规则合规样例, 证明这条规则的规定写法与其余规则叠加后仍写得出来; STRICT_BASELINE 是还没配的存量, 只减不增。
另核规则号不撞号: 同一个规则号挂在多个提示常量上时, 那几个常量要登记在 SHARED_CODE_CONSTANTS 里
(同一条规则的几种情形); 新加规则取号撞上已有规则即报出, 换号.
另核 --list-rules 列出的每个检查项标题带（…）写明该怎么做; UNEXPLAINED_TITLE_BASELINE 是还没写的存量, 只减不增.
另核检查器的提示列表只放 X1（「不在考核范围」的说明）: 写法检查只有阻断, 多种写法都能走通时规定只走一种, 不设要人判的提示项.
另核 --list-rules 列出的标题里出现「或」「也可」「都可」「均可」「任选」的, 按标题括号前那段登记进 CHOICE_REGISTRY:
类别四选一（按情形各一种 / 列举的是违规写法 / 列举的是适用范围 / 描述行为）加一句理由, 没登记即报出; 登记了而标题已不含这些词或已删,
报登记过期. CHOICE_PENDING_BASELINE 是还没判定类别的存量, 只减不增, 判定后挪进 CHOICE_REGISTRY 或把标题收成一种写法.
末尾列出主仓库之外进行中的功能工作区: 收紧型新检查在它们合并前落主仓库会卡住它们。
退出码: 0 全部相同; 1 有样例不同或有规则缺违规样例; 2 样例文件或检查器跑不起来
"""
import ast
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
CHECKER = HERE / 'standards_check.py'
CASES = HERE / 'standards_check_cases.json'
RESULT_HEAD = '结果:'
DETAIL_END = '判据正文'
HEADER_INDENT = '  '
LOCATION_INDENT = '      '
CHECKER_OK_CODES = (0, 3)
LISTED_SUFFIXES = ('.py', '.js', '.css', '.html', '.sh', '.md')
GIT = shutil.which('git')
RULE_CODE_RE = re.compile(r"""['"]([A-Z]{1,2}\d{1,3})[ :（]""")
UNCASED_BASELINE = frozenset({
    'C1', 'P6', 'P8', 'P16', 'P21', 'P23', 'P24', 'P28', 'S1', 'S3', 'S4', 'S6', 'S7',
    'S8', 'S9', 'S11', 'S12', 'T1', 'T3', 'T4', 'T5', 'T6', 'T8', 'T9', 'T18', 'T19', 'X1',
})
STRICT_BASELINE = frozenset({
    'C1', 'C2', 'P2', 'P3', 'P4', 'P5', 'P6', 'P7', 'P8', 'P10', 'P11', 'P12', 'P13', 'P16',
    'P18', 'P19', 'P20', 'P21', 'P22', 'P23', 'P24', 'P25', 'P27', 'P28', 'P29', 'P30',
    'P32', 'P33', 'P34', 'P35', 'P36', 'P37', 'P38', 'P39', 'P40', 'P41', 'P42', 'P43', 'P44', 'S1',
    'S2', 'S3', 'S4', 'S5', 'S6', 'S7', 'S8', 'S9', 'S10', 'S11', 'S12', 'T1', 'T2', 'T3', 'T4',
    'T5', 'T6', 'T7', 'T8', 'T9', 'T10', 'T11', 'T14', 'T15', 'T16', 'T17', 'T18', 'T19',
    'T20', 'T21', 'T22', 'T23', 'T24', 'T25', 'T27', 'T28', 'T29', 'T30', 'T31',
    'T33', 'X1',
})
SHARED_CODE_CONSTANTS = {
    'P2': {'LOG_CONFIG_RULE', 'LOG_FORM_RULE'},
    'P3': {'EXC_INFO_RULE', 'HANDLER_LOG_RULE'},
    'P11': {'ALERT_CALL_RULE', 'NOTIFIER_RULE'},
    'P30': {'BARE_RULE', 'MARKER_RULE', 'OUTSIDE_PATH_RULE', 'RELATIVE_RULE', 'SEARCH_TEXT_RULE', 'STAR_SHADOW_RULE',
            'SYS_FORM_RULE'},
    'P34': {'ALIAS_RULE', 'DUNDER_RULE', 'DYNAMIC_RULE', 'LITERAL_JOIN_RULE', 'REAL_CALL_RULE', 'REBIND_RULE', 'SPEC_RULE', 'STDLIB_RULE',
            'SYS_MODULES_RULE'},
    'P36': {'ENTRY_LENIENT_RULE', 'ENTRY_SHAPE_RULE'},
    'P62': {'MODIFY_ORDER_RULE', 'TRADE_ATTR_RULE'},
    'P73': {'PRICES_DELETE_TX_RULE', 'PRICES_INSERT_RULE'},
    'T11': {'DB_PATH_RULE', 'DB_REGISTRY_RULE'},
    'T26': {'INJECTION_HITS_RULE', 'SHARED_FAKE_RULE'},
}
HINT_CODE_RE = re.compile(r'^([A-Z]\d+) ')
ALLOWED_HINT_CODES = frozenset({'X1'})
UNEXPLAINED_TITLE_BASELINE = frozenset({
    'P5 except 绑定的异常不叫 e',
    'P6 生产侧模块名以下划线开头',
    'P22 读写文本文件没写编码',
    'P24 出错处理之外调用 logger.exception',
    'P30 包目录缺包标记文件 __init__.py',
    'P30 相对引用',
    'P32 可选参数没写成 X | None = None',
    'P34 sys.modules 不是 monkeypatch.setitem / monkeypatch.delitem 的第一个实参',
    'S2 样式表不写嵌套规则',
    'S2 样式表只许 @media 与 @keyframes 两种 at 规则',
    'S3 组件层里同一个选择器有多份定义',
    'S4 base.html 三层样式表顺序不对',
    'S4 第三方样式插槽不在三层样式表之前',
    'S5 动画时长没引用设计变量',
    'S5 圆角没引用设计变量',
    'S5 字体栈没引用设计变量',
    'S5 字号没引用设计变量',
    'S5 过渡时长没引用设计变量',
    'S5 颜色没引用设计变量',
    'S6 模板引用了三层之外的样式表',
    'S6 模板还引用页面层样式表',
    'S6 模板里还有页面层样式插槽 extra_css',
    'S6 自有样式目录出现三层之外的样式表',
    'S6 页面层样式表不该存在',
    'S10 自有脚本用 removeAttribute 删 style',
    'S10 自有脚本用 removeProperty 改元素样式',
    'S10 自有脚本用 setAttribute 写 style',
    'S10 自有脚本用 setProperty 改元素样式',
    'S10 自有脚本直接写元素样式 cssText',
    'S10 自有脚本经命名空间属性、反射或新挂样式表链接改样式',
    'S10 自有脚本经样式表接口、下标、动画或新建样式元素改样式',
    'S11 动态生成内容里的违规 style',
    'S12 清单里的公共组件已不在组件层，清单该跟着删',
    'S12 清单里的设计变量已不在变量层，清单该跟着删',
    'T1 文件名声称的模块不存在',
    'T1 模块里没有这个顶层函数或类方法',
    'T5 同一个入口被多个文件测',
    'T6 文件名含需求编号、版本号或相对时间词',
    'T12 测试手改全局状态没用 monkeypatch',
    'T15 测试名没以「test_被测函数名」开头',
    'T23 断言落在样式类名上',
    'T24 测试客户端只调 get、post、put、delete、patch、head',
})
TITLE_HOWTO = re.compile(r'（.+）')
CHOICE_WORDS = re.compile(r'或|也可|都可|均可|任选')
BY_CASE = '按情形各一种'
LISTS_BAD = '列举的是违规写法'
LISTS_SCOPE = '列举的是适用范围'
DESCRIBES_BEHAVIOR = '描述行为'
CHOICE_KINDS = frozenset({BY_CASE, LISTS_BAD, LISTS_SCOPE, DESCRIBES_BEHAVIOR})
CHOICE_REGISTRY = {
    'C2 写了注释': (BY_CASE, '名字能说清的改名, 行为约束写测试守住, 背景写进子系统说明'),
    'P3 记栈的写法不在允许清单': (LISTS_BAD, '「exc_info=True 或别的表达式」列的是不许的写法'),
    'P4 except 接的异常判不出': (BY_CASE, '单个异常按它的引入方式写类名或 模块.类名, 一组异常写本模块顶层元组常量'),
    'P4 全捕获没记完整异常': (BY_CASE, '发告警调 alert(), 不发告警吞掉时 logger.exception, 往上抛时原样 raise, 换类型时 from e'),
    'P5 连库没写成 with db_connect(...) as conn 或 conn = <栈>.enter_context(db_connect(...))': (
        BY_CASE, '单独一个连接写 with, 与别的资源一起交给 ExitStack 管时写 enter_context'),
    'P12 业务侧自建告警节流或去重': (LISTS_BAD, '节流、去重、防抖都是不许自建的'),
    'P16 名字含版本号或新旧临时词': (LISTS_BAD, '版本号与新旧临时词都不许进名字'),
    'P18 用了规定以外的安装或格式化工具': (LISTS_SCOPE, '安装与格式化两类工具都归这条管, 每类各只一种'),
    'P25 依赖加载失败的处理体不是发告警后原样抛出': (LISTS_SCOPE, 'try 里写引入语句与写 import_module 都归这条管'),
    'P27 suppress 的参数含 Exception、BaseException 或判不出': (LISTS_BAD, '列的是 suppress 不许接的参数'),
    'P30 T2 按字符串或路径加载模块的写法不在允许清单': (BY_CASE, '一个模块名写字面量, 多个模块名经参数化取值'),
    'P30 应用目录之外把 app/ 以外的目录加进查找路径': (LISTS_BAD, '加了别的目录与判不出加的目录都要报'),
    'P33 转数组用了 np.asarray 或 np.array(<变量>)': (LISTS_BAD, '两种都是不许的转数组写法'),
    'P34 把字面量拼成一个': (LISTS_BAD, '列表与元组相加都是不许的拼法'),
    'P34 模块身份 __spec__ 的写法不在允许清单': (BY_CASE, '调用方有模块身份按身份名认来源, 没有身份按 __name__ 原样作来源; 测试模拟哪种情形写哪种'),
    'P34 调了反射或动态执行': (LISTS_BAD, '列的是不许拿去反射的对象'),
    'P35 模块的写法不在允许清单': (BY_CASE, '代码里取属性写 <模块>.<属性>, 测试里替换它时作 monkeypatch 的对象'),
    'P36 入口形态不在允许清单': (BY_CASE, '同步 main 写 sys.exit(main(...)), 异步 main 包 asyncio.run; 无命令行参数传名字, 有时传 args.<属性>'),
    'P40 拼路径或取本文件目录的写法不在允许清单': (LISTS_SCOPE, '拼路径与取本文件目录两件事都归这条管'),
    'P41 时区或当前时刻不经时钟模块': (LISTS_SCOPE, '时区与当前时刻两件事都归这条管'),
    'P42 存库时刻的生成或解析不经时钟模块': (LISTS_SCOPE, '生成与解析两个方向都归这条管'),
    'P43 SQL 里的时刻列或日期列取值不经程序传入': (BY_CASE, '传值写 ? 占位, 置空写 \'\', 与别的列比写那一列'),
    'P44 日期从北京或协调世界时的当前时刻取': (BY_CASE, '写库取 today_et(), 只比较与对齐外部数据源时按所属市场取 today_bjt() / today_utc()'),
    'P45 开事务、提交或回滚不经数据层写事务': (LISTS_SCOPE, '开事务、提交、回滚都归这条管'),
    'P46 应用代码在建库入口之外建落盘的表、索引、视图、触发器或改表': (LISTS_BAD, '列的是建库入口之外不许做的建表改表动作'),
    'P50 包路径文字指向不存在的模块': (LISTS_SCOPE, '搬模块与改包路径两种改动之后都要同步'),
    'P53 凭据进了日志、异常或代码文字': (LISTS_SCOPE, '日志、异常与代码文字三处都归这条管'),
    'P56 状态或受控字段写在登记的写入方之外': (LISTS_SCOPE, '状态与受控字段都归这条管'),
    'P62 订单属性没从 .order / .orderStatus 读或撤单没传 Order 对象': (
        BY_CASE, '手里有 Trade 时传 <trade>.order, 只有 Order 对象时传它'),
    'P63 券商事件回调注册在 connectAsync 之后或事件名写错': (LISTS_BAD, '注册晚了与事件名写错都要报'),
    'P64 把券商事件交给延迟调度或直接等待': (LISTS_BAD, '延迟调度与直接等待都是不许的写法'),
    'P66 新建或启动事件循环的写法不在允许清单': (LISTS_SCOPE, '新建与启动事件循环都归这条管'),
    'P81 出错时没记完整异常就返回空值或零': (LISTS_BAD, '空值与零都算出错时的兜底返回'),
    'P85 抽象层不是规定写法': (LISTS_BAD, '列的是算作抽象层的几种写法'),
    'P87 资金路径靠内存或到点放行防重': (LISTS_BAD, '靠内存与到点放行都是不许的防重办法'),
    'P92 会话里的活写死了歇满': (LISTS_SCOPE, '循环条件里有 session_running 与 session_ended 的循环都归这条管'),
    'S10 自有脚本写属性时属性名不是字面量, 或属性名、下标名是拼出来的': (LISTS_BAD, '不是字面量与拼出来的属性名都要报'),
    'S10 自有脚本用类名做显隐': (LISTS_SCOPE, '设 display、visibility 与 opacity: 0 的修饰类名都算显隐类名'),
    'S10 自有脚本经命名空间属性、反射或新挂样式表链接改样式': (LISTS_BAD, '列的是不许的改样式路子'),
    'S10 自有脚本经样式表接口、下标、动画或新建样式元素改样式': (LISTS_BAD, '列的是不许的改样式路子'),
    'S16 表头与数据列的对齐类名不一致': (BY_CASE, '默认对齐两边都不标, 要别的对齐两边标同一个类名'),
    'T1 文件名缺少「模块名__函数名」两段': (LISTS_SCOPE, '被测入口是顶层函数与类方法都按这个命名'),
    'T1 模块里没有这个顶层函数或类方法': (LISTS_SCOPE, '顶层函数与类方法都算被测入口'),
    'T2 文件里没有测试经规定写法调到它声称的入口': (BY_CASE, '类方法与静态方法经类名调, 实例方法经直接构造的实例调'),
    'P76 取请求 JSON 不是 request.get_json(silent=True)': (DESCRIBES_BEHAVIOR, '「类型不对或正文为空时得 None」说的是这种写法的行为'),
    'T6 文件名含需求编号、版本号或相对时间词': (LISTS_BAD, '列的是不许进文件名的词'),
    'T7 fixture 写法不在允许清单': (BY_CASE, '不带参数写 @pytest.fixture, 要 autouse / params / ids 时才带括号'),
    'T12 替换写法不在允许清单': (BY_CASE, '换属性 setattr、删属性 delattr; 一个键写字面量, 多个键经参数化取值'),
    'T15 测试名缺场景或预期结果, 或用编号命名': (LISTS_BAD, '缺场景、缺预期与编号命名都要报'),
    'T21 样例里不同字段写死成同一个值': (LISTS_BAD, '互换与取错都是这种样例抓不到的错'),
    'T22 请求路径取自模块常量或函数内赋值': (LISTS_BAD, '模块常量与函数内赋值都是不许的路径来源'),
    'T23 网页测试里写了页面标签文字': (BY_CASE, '接口测返回字段, 页面测传给模板的参数'),
    'T25 拦告警或用捕获结果的写法不在允许清单': (LISTS_SCOPE, '拦告警与用捕获结果两件事都归这条管'),
    'T27 测试替换了数据层或 SQLite 的函数': (LISTS_BAD, '列的是测试里不许替换的几层'),
    'T28 测试取当天日期或不带时区的当前时刻': (LISTS_BAD, '当天日期与不带时区的当前时刻都不许取'),
    'T29 断言写法不在允许清单': (BY_CASE, '单个异常按引入方式写类名或 模块.类名, 一组异常写元组'),
    'T35 测试手写生产已有表的建表或改表语句': (LISTS_BAD, '建表与改表语句都不许手写'),
    'T37 测试自己开事务、提交或回滚': (LISTS_SCOPE, '开事务、提交、回滚都归这条管'),
    'T41 换函数时换上去的不是公用替身工具': (LISTS_BAD, '列的是不许换上去的替身'),
    'T43 测试替换了日志对象或日志方法': (LISTS_BAD, '日志对象与日志方法都不许替换'),
    'T45 测试借数据层写入函数造数或改行': (BY_CASE, '造数用 seed_<表名>, 改行用 update_<表名>'),
    'T48 券商替身的下单撤单记录进了 len()': (LISTS_BAD, '直接取与经变量取 len() 都要报'),
    'T49 测试写了固定的 /tmp 路径或用了 tmp_path_factory': (LISTS_BAD, '固定 /tmp 路径与 tmp_path_factory 都是不许的临时目录'),
    'T50 测试里写了歇': (LISTS_SCOPE, '等别的线程与等别的任务都归这条管'),
    'T51 测试里的等待没走带上限的等待工具': (BY_CASE, '等可等待对象用 wait_signal, 等线程或事件用 wait_thread'),
}
CHOICE_PENDING_BASELINE = frozenset()
RULE_CONSTANT_RE = re.compile(r"""^([A-Z0-9_]+) = \(?['"]([A-Z]{1,2}\d{1,3})[ :（]""", re.MULTILINE)
FEATURE_PREFIXES = ('feat-', 'fix-', 'chore-')
GIT_STEPS = (
    ('init', '-q'),
    ('add', '-A'),
    ('-c', 'user.email=selftest@local', '-c', 'user.name=selftest', 'commit', '-qm', 'case'),
)


def build_workspace(root, files):
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
    for step in GIT_STEPS:
        subprocess.run([GIT, '-C', str(root), *step], check=True)


def parse_hits(report):
    hits, rule, active = {}, None, False
    for line in report.splitlines():
        if line.startswith(RESULT_HEAD):
            active = True
        elif line.startswith(DETAIL_END):
            break
        elif active and line.startswith(LOCATION_INDENT) and rule:
            hits.setdefault(rule, set()).add(line.strip().split('（')[0])
        elif active and line.startswith(HEADER_INDENT) and line.strip():
            rule = line.split()[0]
    return hits


def reported(root, files):
    listed = ','.join(sorted(rel for rel in files if rel.endswith(LISTED_SUFFIXES)))
    proc = subprocess.run([sys.executable, str(CHECKER), str(root), '--files', listed],
                          capture_output=True, text=True, check=False)
    if proc.returncode not in CHECKER_OK_CODES:
        raise RuntimeError(f'检查器退出码 {proc.returncode}\n{proc.stdout}{proc.stderr}')
    return parse_hits(proc.stdout)


def case_diffs(case):
    with tempfile.TemporaryDirectory(prefix='standards-selftest-') as tmp:
        root = Path(tmp)
        build_workspace(root, case['files'])
        hits = reported(root, case['files'])
    diffs = []
    if case.get('strict'):
        diffs += [f'  {rule} 全规则合规样例里报出 {loc}' for rule, locs in sorted(hits.items()) for loc in sorted(locs)]
    for rule in case['rules']:
        expected, actual = set(case['expect'].get(rule, [])), hits.get(rule, set())
        diffs += [f'  {rule} 漏报 {loc}' for loc in sorted(expected - actual)]
        diffs += [f'  {rule} 多报 {loc}' for loc in sorted(actual - expected)]
    return diffs


def uncased_rules(cases):
    codes = set(RULE_CODE_RE.findall(CHECKER.read_text(encoding='utf-8')))
    violated = {rule for case in cases for rule, locs in case['expect'].items() if locs}
    missing = sorted(codes - violated - UNCASED_BASELINE)
    stale = sorted(UNCASED_BASELINE & violated)
    strict = {rule for case in cases if case.get('strict') for rule in case['rules']}
    missing += [f'{rule} (全规则合规)' for rule in sorted(codes - strict - STRICT_BASELINE)]
    stale += [f'{rule} (全规则合规)' for rule in sorted(STRICT_BASELINE & strict)]
    return missing, stale


def code_collisions():
    owners = {}
    for name, code in RULE_CONSTANT_RE.findall(CHECKER.read_text(encoding='utf-8')):
        owners.setdefault(code, set()).add(name)
    return [(code, sorted(names)) for code, names in sorted(owners.items())
            if len(names) > 1 and not names <= SHARED_CODE_CONSTANTS.get(code, set())]


def listed_titles():
    proc = subprocess.run([sys.executable, str(CHECKER), '--list-rules'], capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f'--list-rules 退出码 {proc.returncode}\n{proc.stderr}')
    return [line for line in proc.stdout.splitlines() if line.strip()]


def unexplained_titles(titles):
    bad = {line for line in titles if not TITLE_HOWTO.search(line)}
    return sorted(bad - UNEXPLAINED_TITLE_BASELINE), sorted(UNEXPLAINED_TITLE_BASELINE - bad)


def choice_titles(titles):
    found = {line.split('（')[0]: line for line in titles if CHOICE_WORDS.search(line)}
    known = set(CHOICE_REGISTRY) | CHOICE_PENDING_BASELINE
    unregistered = [found[head] for head in sorted(set(found) - known)]
    stale = sorted(known - set(found))
    bad_kind = sorted(head for head, (kind, _) in CHOICE_REGISTRY.items() if kind not in CHOICE_KINDS)
    return unregistered, stale, bad_kind


def hint_codes():
    codes = set()
    for node in ast.walk(ast.parse(CHECKER.read_text(encoding='utf-8'))):
        func = getattr(node, 'func', None)
        if not (isinstance(node, ast.Call) and isinstance(func, ast.Attribute) and func.attr in ('append', 'extend')
                and isinstance(func.value, ast.Name) and func.value.id == 'note'):
            continue
        for sub in ast.walk(node):
            if isinstance(sub, ast.Constant) and isinstance(sub.value, str) and (m := HINT_CODE_RE.match(sub.value)):
                codes.add(m.group(1))
    return sorted(codes - ALLOWED_HINT_CODES)


def active_feature_worktrees():
    proc = subprocess.run([GIT, '-C', str(HERE), 'worktree', 'list', '--porcelain'],
                          capture_output=True, text=True, check=True)
    paths = [line.split(' ', 1)[1] for line in proc.stdout.splitlines() if line.startswith('worktree ')]
    return [path for path in paths if Path(path).name.startswith(FEATURE_PREFIXES)]


def run_cases(cases):
    failed = 0
    for case in cases:
        diffs = case_diffs(case)
        print(f'{"不同" if diffs else "相同"} {case["name"]}')
        for diff in diffs:
            print(diff)
        failed += bool(diffs)
    print(f'样例 {len(cases)} 个, 不同 {failed} 个')
    missing, stale = uncased_rules(cases)
    for rule in missing:
        print(f'缺样例 {rule}: 每条规则至少配一个违规样例与一个 strict 全规则合规样例')
    for rule in stale:
        print(f'存量名单过期 {rule}: 已有对应样例, 从 UNCASED_BASELINE 或 STRICT_BASELINE 删掉')
    return bool(failed or missing or stale)


def main():
    if GIT is None:
        raise RuntimeError('PATH 里没有 git')
    cases_bad = run_cases(json.loads(CASES.read_text(encoding='utf-8')))
    collisions = code_collisions()
    for code, names in collisions:
        print(f'规则号撞号 {code}: {", ".join(names)} 共用; 同一条规则的几种情形就登记进 SHARED_CODE_CONSTANTS, 否则新规则换号')
    titles = listed_titles()
    unexplained, fixed = unexplained_titles(titles)
    for title in unexplained:
        print(f'标题没写做法 {title}: 新加或改的检查项标题括号里写明该怎么做')
    for title in fixed:
        print(f'标题存量名单过期 {title}: 已写明做法或已删, 从 UNEXPLAINED_TITLE_BASELINE 删掉')
    unregistered, stale_choices, bad_kinds = choice_titles(titles)
    for title in unregistered:
        print(f'选择词未登记 {title.split()[0]}: {title}; 收成一种写法, 或按真实类别登记进 CHOICE_REGISTRY')
    for head in stale_choices:
        print(f'选择词登记过期 {head}: 标题已不含选择词或已删, 从 CHOICE_REGISTRY 或 CHOICE_PENDING_BASELINE 删掉')
    for head in bad_kinds:
        print(f'选择词类别不对 {head}: 类别只写 {"、".join(sorted(CHOICE_KINDS))} 之一')
    choices_bad = unregistered or stale_choices or bad_kinds
    hints = hint_codes()
    for code in hints:
        print(f'提示项 {code}: 写法检查只有阻断, 规定唯一写法后改进阻断列表 block, 不放进提示列表 note')
    for path in active_feature_worktrees():
        print(f'进行中的功能工作区 {path}: 本次若是收紧型新检查, 等引入它的那批合并后再落主仓库')
    return 1 if cases_bad or collisions or unexplained or fixed or choices_bad or hints else 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as e:
        print(f'ERROR: {e}', file=sys.stderr)
        sys.exit(2)
