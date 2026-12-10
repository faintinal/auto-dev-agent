"""用法: standards_check.py <FEAT_WT> <compare_branch>
      standards_check.py <FEAT_WT> --files <逗号分隔的相对路径>
      standards_check.py --list-rules   列出全部检查项（每条写明该怎么做）
框架目录 agent-framework/ 不在考核范围, 两种模式都跳过并列出跳过数。
Exit: 0 = 无阻断项; 2 = 无法判定; 3 = 有阻断项
"""
import ast
import builtins
import difflib
import functools
import importlib
import importlib.metadata
import io
import os
import re
import shutil
import subprocess
import sys
import textwrap
import tokenize
from collections import defaultdict
from itertools import pairwise

import sys as _sys
from pathlib import Path as _Path
_CORE_SCRIPTS = str(_Path(__file__).resolve().parents[3] / "core" / "scripts")
if _CORE_SCRIPTS not in _sys.path:
    _sys.path.insert(0, _CORE_SCRIPTS)
import follow_worktree
from jinja2 import Environment, TemplateSyntaxError, nodes
from web_field_check import js_code

PROD_ROOTS = ('app',)
FRAMEWORK_ROOTS = ('agent-framework',)
SEARCH_DIRS = ('app', 'app/core_service', 'app/core_service/live', 'app/core_service/paper',
               'app/data_pipeline', 'app/web', 'app/tiingo', 'app/models')
NUMERIC_MODULES = {'signal_indicators.py'}
BROKER_MODULES = {'stock_broker.py', 'live_sync_broker.py'}
NOTIFIER_MODULES = {'notifier.py'}
ALERT_THROTTLE_NAME = re.compile(r'(?i)(throttl|cooldown|alerted|last_alert|alert_(ts|time|sent|fingerprint)'
                                 r'|alert\w*(dedup|debounc|seen|suppress|silenc)|(dedup|debounc|silenc)\w*alert)')
COMMENT_RULE = ('C2 写了注释（代码、测试、样式、模板与脚本里一律不写注释; 只留 # noqa / # type: ignore / # pragma 三种工具指令（加免检标记先取得用户同意）、文件首行与编码声明、shell 脚本首行之后的用法说明; 要说明的改名、写测试守住或写进子系统说明）')
COMMENT_DIRECTIVE = re.compile(r'#\s*(noqa|type:\s*ignore|pragma)')
TOOL_CMD_SPLIT = re.compile(r'\n|&&|\|\||;|\|')
TOOL_CMD_PREFIXES = frozenset({'sudo', 'exec', 'command', 'env', 'time', 'nohup'})
TOOL_INSTALL_HEAD = 'uv'
UV_FORMS = (('pip', 'sync'), ('tool', 'install'))
TOOL_ADD_HEADS = frozenset({'uv', 'git'})
TOOL_ADD_WORDS = frozenset({'add', 'sync'})
FORMATTER_TOOLS = frozenset({'black', 'isort', 'flake8', 'pylint', 'autopep8', 'yapf', 'pycodestyle', 'pyflakes',
                             'autoflake', 'pyupgrade'})
RUFF_SUBCOMMANDS = frozenset({'check', 'format'})
RUFF_RULE_FLAGS = re.compile(r'^--(extend-)?(select|ignore)\b')
PYTHON_HEAD = re.compile(r'^python[\d.]*$')
PACKAGE_TOOLS = frozenset({'pip', 'pip3', 'pipx', 'poetry', 'pdm', 'pipenv', 'conda', 'mamba', 'hatch', 'rye', 'brew',
                           'easy_install', 'uvx'})
TOOL_RULE = ('P18 用了规定以外的安装或格式化工具（装依赖只用 uv pip sync, 先改主仓库根 requirements.txt 再同步; '
             '命令行工具只用 uv tool install; '
             '格式化与检查只用 ruff check / ruff format, 不带 --select / --ignore, 判据以根 ruff.toml 为准）')
SKIP_NAMES = {'skip', 'skipif', 'xfail', 'importorskip', 'skipTest', 'SkipTest', 'skipIf', 'skipUnless'}
FIXTURE_SCOPE_HOME = ('tests/conftest.py', '_alert_log_guard')
FIXTURE_KWARGS = frozenset({'autouse', 'params', 'ids'})
FIXTURE_RULE = ('T7 fixture 写法不在允许清单（只当装饰器写 @pytest.fixture 或 @pytest.fixture(autouse / params / ids); '
                '不写 name=, 夹具名就是函数名; 不写 scope, 不 ** 展开, 不当函数调用, 不 from pytest 引入）')
MARK_ATTRS = frozenset({'parametrize'})
COLLECTION_NAMES = frozenset({'pytestmark', '__test__', 'collect_ignore', 'collect_ignore_glob', 'pytest_plugins'})
MARK_RULE = ('T16 测试标记与收集的写法不在允许清单（标记只许 pytest.mark.parametrize 且取值表不空, 异步测试写 async def test_xxx 不加标记; '
             '不跳过、不标预期失败、不借标记挂夹具; 不写 pytestmark、__test__、collect_ignore、pytest_plugins 与 pytest_ 开头的钩子; '
             '测试函数里不写 return）')
PROJECT_ROOT_DIRS = frozenset({'agent-framework', 'analysis', 'business-knowledge', 'delivery-records', 'infra', 'lessons',
                               'qc_backtest', 'research', 'runtime', 'tools', 'trading_view', 'volume_price_model',
                               'web-preview'})
REQUIREMENTS_FILE = 'requirements.txt'
STATE_MUTATORS = {'update', 'pop', 'clear', 'setdefault', 'popitem'}
GLOBAL_TABLES = ('os.environ', 'sys.modules')
TEST_CLIENT_NAME = 'flask_client'
CLIENT_FIXTURE_HOME = ('tests/conftest.py', TEST_CLIENT_NAME)
CLIENT_WORD = 'client'
CLIENT_FIXTURE_RULE = ('T24 测试客户端不是 flask_client 夹具给的（测试函数收 tests/conftest.py 的 flask_client 夹具, '
                       '请求写 flask_client.<方法>(...); 不写 app.test_client(), 不自写返回测试客户端的夹具）')
RESPONSE_ATTRS = frozenset({'status_code', 'headers', 'get_json'})
JSON_METHODS = frozenset({'get', 'keys', 'values', 'items'})
BODY_ATTRS = frozenset({'get_data', 'data'})
BODY_BYTES_FILES = frozenset({'tests/web/test_web_app___compress_response.py', 'tests/web/test_web_app___serve_static.py',
                              'tests/web/test_signals_page__download.py', 'tests/web/test_web_app___apply_response_policy.py'})
JSON_OK_CALLS = frozenset({'len', 'sorted', 'list', 'set', 'dict', 'tuple', 'any', 'all', 'sum', 'next', 'iter',
                           'enumerate', 'zip', 'isinstance', 'min', 'max', 'float', 'int', 'round', 'abs'})
RESPONSE_READ_RULE = ('T23 网页测试读返回结果的写法不在允许清单（只读 status_code、headers 与 get_json(); get_json() '
                      '取回的整份结果只取下标、调方法、做比较、进 len / sorted 这类内置函数与循环, 不整份交给别的函数拼成文字再查; '
                      '不读 get_data() / data 的正文, 断言失败提示里同样不读; 响应策略、压缩、静态文件、下载四份文件按字节'
                      '整体比对, 正文只进 == / !=; 见 packs/python-web/rules/frontend-standards.md 的 页面测试范围）')
HTML_MARKUP = re.compile(r'<\s*/?\s*[a-zA-Z][\w-]*[\s/>]|\bclass\s*=')
QUALNAME_MARKER = re.compile(r'(?:(?<=\.)|(?<=\] ))<(?:locals|lambda|genexpr|listcomp|dictcomp|setcomp|module)>(?=\.|\s|$)')
NUMERIC_LOADER = ('tests/data_pipeline/conftest.py', '_load_numeric_script')
ENTRY_FORM_RULE = ('T2 文件里没有测试经规定写法调到它声称的入口（被测模块只经 import <包路径> as <末段> 拿到, '
                   '要一份重新加载的模块时在测试函数里直接调 importlib.import_module, 不经返回模块的夹具与函数; '
                   '函数与类另许 from 引入; '
                   '方法经类名或直接构造的实例调; '
                   '见 packs/python-web/rules/testing-standards.md 的 结构）')
SAMPLE_TRIVIAL = (0, 1, -1)
SAMPLE_ID_KEY = re.compile(r'(^|_)id$')
INSERT_SQL = re.compile(r'^\s*INSERT\s+(?:OR\s+\w+\s+)?INTO\s+\w+\s*\(([^)]*)\)\s*VALUES\s*\((.*)\)\s*;?\s*$',
                        re.IGNORECASE | re.DOTALL)
SAMPLE_PAIR_ARGS = 2
LOG_FORMAT_HOME = 'app/constants.py'
LOG_FORMAT_NAME = 'LOG_FORMAT'
LOG_FORMAT_TEXT = '%(asctime)s [%(levelname)s] %(filename)s: %(message)s'
LOG_RECORD_FIELD = re.compile(r'%\((asctime|created|exc_info|exc_text|filename|funcName|levelname|levelno|lineno|message'
                              r'|module|msecs|msg|name|pathname|process|processName|relativeCreated|stack_info|taskName'
                              r'|thread|threadName)\)')
ENTRY_FUNC = '_cli'
MAIN_FUNC = 'main'
LOG_CONFIG_RULE = ('P2 配日志不是启动函数第一句 logging.basicConfig(level=logging.INFO, format=LOG_FORMAT)'
                   '（只写在带主入口块模块的 _cli() 第一句, LOG_FORMAT 经 from constants import LOG_FORMAT 引入, '
                   '不给别的参数; 见 packs/python-web/rules/coding-standards.md 的 日志与格式化）')
LOG_FORMAT_RULE = ('P20 日志格式串不在允许清单（格式串只在 app/constants.py 顶层写一次 '
                   "LOG_FORMAT = '%(asctime)s [%(levelname)s] %(filename)s: %(message)s', 别处取这个常量）")
ENTRY_SHAPE_RULE = ('P36 入口形态不在允许清单（主入口块只写一句 _cli(); _cli() 不收参数, 第一句配日志; 有参数的接着写 '
                    'parser = argparse.ArgumentParser(...)、若干 parser.add_argument(...)、args = parser.parse_args(); '
                    '最后一句 sys.exit(main(...)) 或 sys.exit(asyncio.run(main(...))), main 是本模块顶层函数, '
                    '实参只写名字或 args.<属性>; argparse 只在 _cli() 里用; 模块加载时不做有副作用的初始化; 见 packs/python-web/rules/coding-standards.md 的 入口脚本）')
ENTRY_LENIENT_RULE = ('P36 入口用 parse_known_args 宽松解析参数（改成 parse_args 会让带多余参数的启动报错退出, '
                      '算改变程序接受哪些输入: 交主线逐条决策并记进决策记录, 定了不改就登记验收清单已知代价; '
                      '见 core/rules/ops-manual.md 的 门禁阻断处置）')
COMMAND_RULE = ('P37 调外部命令不是 subprocess.run(<命令列表>)（第一个实参写成列表字面量, 不写 shell= 与 ** 展开; '
                '不用 os.system、os.popen、os.exec*、os.spawn*、os.posix_spawn*、os.fork* 与异步子进程）')
OS_SPAWN_PREFIXES = ('system', 'popen', 'exec', 'spawn', 'posix_spawn', 'fork')
APP_SUBPROCESS_ATTRS = frozenset({'run', 'TimeoutExpired'})
APP_OS_ATTRS = frozenset({'path', 'makedirs', 'replace', 'rename', 'listdir', 'cpu_count'})
CONFIG_HOME = 'app/constants.py'
DATA_LAYER_HOME = 'app/db_manager.py'
ENV_FILE_NAME = '.env'
ENV_GET = 'os.environ.get'
ENV_GET_ARGC = 2
CONFIG_DEFAULTS = frozenset({4004, '4004', 5001, '5001'})
CONFIG_RULE = ('P38 项目配置不在常量模块读（app/ 里只有 app/constants.py 读项目根 .env 与环境变量, 读环境变量只写 '
               "os.environ.get('<名>', <缺省值>); 纸盘网关端口 4004 与网页端口 5001 的缺省值只写在那里, 别处从 constants 取; "
               '见 packs/python-web/rules/coding-standards.md 的 写法约定）')
LOCATION_RULE = ('P39 库与数据文件的位置不在规定的地方定义（不写服务器路径 /root/; 项目根与数据目录只在 app/constants.py 定义, '
                 "别处不起 PROJECT_ROOT / DATA_DIR / *_DATA_DIR 名字、不拿 'data' 拼路径; .sqlite 文件名只写在 "
                 'app/db_manager.py, 别处不 from 引入、不在模块顶层起 *_DB / *_DB_PATH 名字、不拿它作参数缺省值, '
                 '用时写 db_manager.<库位置>, 数据目录下其他文件拿 constants.DATA_DIR 拼; 见 packs/python-web/rules/coding-standards.md 的 写法约定）')
PATH_FORM_RULE = ('P40 拼路径或取本文件目录的写法不在允许清单（拼路径只用 os.path.join, 不拿 / 跟路径名拼字符串; '
                  '__file__ 只写在 os.path.dirname(os.path.abspath(__file__)) 里; pathlib 不用; '
                  '见 packs/python-web/rules/coding-standards.md 的 写法约定）')
ROOT_NAME = re.compile(r'^_*(PROJECT_ROOT|DATA_DIR|[A-Z0-9_]*_DATA_DIR)$')
SQLITE_FILE_NAME = re.compile(r'^[^\s/]+\.sqlite$')
SERVER_PATH_MARK = '/root/'
DATA_DIR_SEGMENT = 'data'
PATH_NAME = re.compile(r'(?i)(^|_)(dir|path|root|file|folder)$')
CLOCK_HOME = 'app/clock.py'
TZ_LIBRARIES = frozenset({'zoneinfo', 'pytz'})
DATETIME_TZ_NAMES = frozenset({'timezone', 'UTC'})
DATETIME_TZ_ATTRS = frozenset({'datetime.timezone', 'datetime.UTC'})
SYSTEM_TIME_CALLS = frozenset({'time.time', 'time.time_ns', 'time.localtime', 'time.gmtime', 'time.ctime',
                               'time.strftime'})
TZ_NAME_TEXT = re.compile(r'(?<![\w-])(?:US|America|Asia|Europe|Etc|Pacific|Australia|Africa)/[A-Z]\w*')
BROKER_TIME_FORMAT = '%Y%m%d %H:%M:%S US/Eastern'
BROKER_TIME_TEXT = re.compile(r'^\d{8} \d{2}:\d{2}:\d{2} US/Eastern$')
CLOCK_FN_NAMES = frozenset({'now_et', 'now_bjt', 'now_utc', 'today_et', 'today_bjt'})
CLOCK_RULE = ('P41 时区或当前时刻不经时钟模块（app/ 里只有 app/clock.py 构造时区、读系统时钟; 别处不调 now / today / utcnow / '
              "utcfromtimestamp 与 time.time 这类, 不写 Timestamp('now'), fromtimestamp 要带时区、astimezone 要给目标时区, "
              '不引用 zoneinfo / pytz, 不从 datetime 取 timezone / UTC, 不写时区名文字（发给券商的订单时间格式 '
              "'%Y%m%d %H:%M:%S US/Eastern' 作 strftime 唯一实参时除外）; 时区与当前时刻向 clock 要; "
              '见 packs/python-web/rules/coding-standards.md 的 写法约定）')
TEST_CLOCK_RULE = ('T33 测试里的时区不经时钟模块（不引用 zoneinfo / pytz, 不从 datetime 取 timezone / UTC, 不写时区名文字'
                   '（券商订单时间文字 YYYYMMDD HH:MM:SS US/Eastern 除外）; 时区从 clock 取; '
                   '见 packs/python-web/rules/testing-standards.md 的 隔离）')
STORE_TIME_RULE = ('P42 存库时刻的生成或解析不经时钟模块（存库时刻只有协调世界时、精确到秒、以 Z 结尾一种; app/ 里时刻文字只由 clock.to_db_time 生成、clock.from_db_time 解析; '
                   "别处不写 '+00:00' 与带 T%H、%SZ、%z 的格式串, 不对协调世界时的时刻调 isoformat, 不调 datetime.fromisoformat, "
                   'strptime 只解析不带钟点的日期, to_datetime 不带 utc, 当前时刻与 fromtimestamp 换出的时刻不按 %Y-%m-%d %H:%M:%S 出文字（日志实参里的除外）; 显示要别的写法时在显示处换算; '
                   '见 packs/python-web/rules/coding-standards.md 的 写法约定）')
SQL_TIME_RULE = ('P43 SQL 里的时刻列或日期列取值不经程序传入（不写 CURRENT_TIMESTAMP 这类与 \'now\', 建表默认值也算; 名字以 _at、_ts、_time、_date '
                 "结尾或叫 time 的列, 赋值与比较的另一侧只写 ? 占位、'' 或另一列, 不写 :<名> 占位; 时刻列不包在库的日期时间函数里; "
                 '时刻列占位符对应的实参不调函数, 要调只调 clock.to_db_time; 订单最早生效时间 good_after_time 存券商原文, 不在此列; '
                 '纸盘 closed_at 与实盘 entry_filled_at、exit_filled_at 存美东日期, 按日期列算; '
                 '见 packs/python-web/rules/coding-standards.md 的 写法约定）')
DB_DATE_RULE = ('P44 日期从北京或协调世界时的当前时刻取（写进库的日期写 YYYY-MM-DD, 按当前时间写库只取 today_et(), '
                'today_bjt() 与 today_utc() 只用于不写库的比较与对齐外部数据源; 今天只向 clock 要 today_et()、today_bjt() 或 today_utc(); 不对 now_utc()、'
                'now_bjt() 与 from_db_time(...) 直接取 .date()、按不带钟点的格式出文字或截前 10 位, 时刻换日期先 astimezone 到所属市场'
                '（换到 clock.UTC、clock.BJT 不算）; '
                '见 packs/python-web/rules/coding-standards.md 的 写法约定）')
TX_HOMES = frozenset({DATA_LAYER_HOME, 'app/db_init.py'})
TX_METHODS = frozenset({'commit', 'rollback', 'executescript'})
TX_ATTRS = frozenset({'isolation_level', 'autocommit', 'in_transaction'})
TX_SQL = re.compile(r'(?i)^\s*(?:BEGIN(?:\s+(?:DEFERRED|IMMEDIATE|EXCLUSIVE))?(?:\s+TRANSACTION)?'
                    r'|(?:COMMIT|END)(?:\s+TRANSACTION)?|ROLLBACK(?:\s+TRANSACTION)?(?:\s+TO(?:\s+SAVEPOINT)?\s+\w+)?'
                    r'|SAVEPOINT\s+\w*|RELEASE(?:\s+SAVEPOINT)?\s+\w*)\s*;?\s*$')
CONN_NAME = re.compile(r'^conn(_[a-z][a-z0-9_]*)?$')
TX_RULE = ('P45 开事务、提交或回滚不经数据层写事务（app/ 里只有 app/db_manager.py 开事务、提交、回滚, 建库入口 app/db_init.py 除外; '
           '别处写库只写 with db_manager.write_transaction(conn):, 不调 commit / rollback / executescript, '
           '不写 BEGIN、COMMIT、ROLLBACK、END、SAVEPOINT、RELEASE 这类事务语句文字, 不碰 isolation_level / autocommit / '
           'in_transaction, 不把连接直接写进 with; 要放弃时在块里抛异常由它回滚, 多批写入每批一个写事务; 见 packs/python-web/rules/coding-standards.md 的 写法约定）')
SCHEMA_HOME = 'app/db_init.py'
SQL_OBJECT_NAME = r'(?:IF\s+NOT\s+EXISTS\s+)?[\w."`\[\]{}]+'
SCHEMA_SQL = re.compile(r'(?is)^\s*(?:CREATE\s+(?:UNIQUE\s+)?(?:TABLE|INDEX|VIEW|TRIGGER)\s+' + SQL_OBJECT_NAME
                        + r'\s*(?:\(|AS\b|ON\b|BEFORE\b|AFTER\b|INSTEAD\b)|ALTER\s+TABLE\s+[\w."`\[\]{}]+\s+(?:ADD|RENAME|DROP)\b)')
SCHEMA_COPY_HOMES = frozenset({('app/models/sample_app.py', 'copy_signals_to_backup')})
SCHEMA_RULE = ('P46 应用代码在建库入口之外建落盘的表、索引、视图、触发器或改表（建表与改表只在 app/db_init.py, 每份库一个建库函数、都接进 init_databases(); '
               '运行时只建 TEMP 临时表; 每日备份经信号模型 app/models/sample_app.py 的 copy_signals_to_backup 整表复制信号表除外; '
               '见 packs/python-web/rules/coding-standards.md 的 写法约定）')
TEST_SCHEMA_HOMES = ('tests/conftest.py',)
FAKE_CONNECT_NAME = 'fake_db_connect'
SQL_EXEC_METHODS = frozenset({'execute', 'executemany', 'executescript'})
TEST_SCHEMA_TEST_PREFIX = 'test_db_init_'
SQLITE_CONNECT_TEXT = re.compile(r'\bsqlite3\s*\.\s*connect\b|\bfrom\s+sqlite3\s+import\b[^\n]*\bconnect\b')
TEST_TX_HOMES = frozenset({'tests/conftest.py', 'tests/test_db_manager__write_transaction.py',
                           'tests/test_db_manager__db_connect.py', 'tests/test_conftest__fake_db_connect.py'})
TABLE_NAME_SQL = re.compile(r'(?is)CREATE\s+(?:TEMP\s+|TEMPORARY\s+)?TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?["`\[]?(\w+)')
TEST_TABLE_SQL = re.compile(r'(?is)\b(?:CREATE\s+(?:TEMP\s+|TEMPORARY\s+)?TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?["`\[]?(\w+)["`\]]?\s*(?:\(|AS\b)'
                            r'|ALTER\s+TABLE\s+["`\[]?(\w+)["`\]]?\s+(?:ADD|RENAME|DROP)\b)')
INSERT_TABLE_SQL = re.compile(r'(?is)\b(?:INSERT|REPLACE)\s+(?:OR\s+\w+\s+)?INTO\s+["`\[]?(\w+)')
UPDATE_TABLE_SQL = re.compile(r'(?is)\bUPDATE\s+(?:OR\s+\w+\s+)?["`\[]?(\w+)["`\]]?\s+SET\b')
TEST_BUILD_RULE = ('T34 测试自己调建库入口建库（建临时库只经 tests/conftest.py 的建库工具 make_dbs; 被测对象是建库入口的 '
                   'tests/test_db_init_*.py 与各子系统入口约束测试 test_<子系统>__entrypoints.py 除外; 见 packs/python-web/rules/testing-standards.md 的 隔离）')
TEST_SCHEMA_RULE = ('T35 测试手写生产已有表的建表或改表语句（生产表结构只由建库入口建; 测旧表结构补列与保留旧数据的 '
                    'tests/test_db_init_*.py 除外, 测试自建的临时表不算; 见 packs/python-web/rules/testing-standards.md 的 隔离）')
TEST_CONNECT_RULE = ('T36 测试直接用 sqlite3.connect 连库（连库只经 db_manager.db_connect, 子进程脚本字符串里同样; '
                     'tests/conftest.py 写保护守卫登记的原函数表除外; 见 packs/python-web/rules/testing-standards.md 的 隔离）')
TEST_TX_RULE = ('T37 测试自己开事务、提交或回滚（写库只写 with db_manager.write_transaction(conn):, 判据同 P45, 事务语句文字只看交给 execute 执行的, 读 in_transaction 断言不算; '
                '数据层连库与写事务的测试、连库替身与它的测试除外; 见 packs/python-web/rules/testing-standards.md 的 隔离）')
SEED_RULE = ('T38 往同一张生产表造数据的写法不止一处（每张生产表只在一个造数辅助函数 seed_<表名>(...) 里写插入语句（连库替身 fake_db_connect 的注入参数不算）, 它是 conftest.py 里的'
             '普通函数、放在用到它的测试文件共同的最近一层; 测试与夹具正文造数调它, 列都带默认值、调用处显式写出与断言有关的值; tests/test_db_init_*.py 除外; '
             '见 packs/python-web/rules/testing-standards.md 的 隔离）')
UPDATE_RULE = ('T39 改同一张生产表已有行的写法不止一处（每张生产表只在一个改行辅助函数 update_<表名>(...) 里写改行语句（连库替身 fake_db_connect 的注入参数不算）, 它是 conftest.py 里的'
               '普通函数、放在用到它的测试文件共同的最近一层; 测试与夹具正文改行调它, 能在建行时给定的字段直接传给 seed_<表名>, 只有建行之后才要变的才调它; tests/test_db_init_*.py 与数据层连库、写事务、连库替身的测试除外; '
               '见 packs/python-web/rules/testing-standards.md 的 隔离）')
UPDATE_EXEMPT = frozenset({'tests/test_db_manager__write_transaction.py', 'tests/test_db_manager__db_connect.py',
                           'tests/test_conftest__fake_db_connect.py'})
WRITE_TX_RULE = ('P47 写事务里有一条正常结束的路径一句写都没执行（没东西写时不进写事务: 先在块外看有没有要写的, 有才进; '
                 '块开头查库、查到不满足就退出的守卫查除外; 循环算可能一次不跑, 除非循环对象此前已判过非空; '
                 '块里调项目自己的函数按那个函数自己的路径判, 建表删表改表也算写, 空列表批量写入算一句写; app/ 与 tests/ 都查, '
                 '数据层连库与写事务的测试、连库替身的测试除外; 见 packs/python-web/rules/coding-standards.md 的 写法约定）')
WRITE_TX_ROOTS = frozenset({'app', 'tests'})
WRITE_SQL = re.compile(r'(?is)^\s*(?:--[^\n]*\n\s*)*(?:INSERT|UPDATE|DELETE|REPLACE|CREATE|DROP|ALTER)\b')
SQL_RUN_METHODS = frozenset({'execute', 'executemany'})
READ_ONLY_CALLS = frozenset({'read_sql', 'read_sql_query'})
EXIT_JUMPS = (ast.Return, ast.Break, ast.Continue)
WROTE = frozenset({True})
UNWRITTEN = frozenset({False})
UTC_OFFSET_TEXT = '+00:00'
STORE_TIME_FORMAT = re.compile(r'T%H|%SZ|%z')
OLD_DB_TIME_FORMAT = re.compile(r'%Y-%m-%d[ T]%H:%M:%S')
CLOCK_TIME_FIELDS = re.compile(r'%[HIMSpfTXc]')
NOW_FN_NAMES = frozenset({'now_et', 'now_bjt', 'now_utc', 'fromtimestamp'})
UTC_ZONE = 'clock.UTC'
UTC_TIME_SOURCES = frozenset({'now_utc', 'from_db_time'})
NON_MARKET_DATE_SOURCES = frozenset({'now_utc', 'now_bjt', 'from_db_time'})
NON_MARKET_ZONES = frozenset({'clock.UTC', 'clock.BJT'})
DB_TIME_WRITER = 'clock.to_db_time'
DATE_SLICE_END = 10
SQL_STATEMENT = re.compile(r'\b(?:INSERT\s+(?:OR\s+[A-Z]+\s+)?INTO|UPDATE\s+\S+\s+SET|SELECT\b[\s\S]*\bFROM|DELETE\s+FROM'
                           r'|CREATE\s+TABLE)\b')
SQL_NOW = re.compile(r"(?i)\bCURRENT_(?:TIMESTAMP|DATE|TIME)\b|'now'|\"now\"")
SQL_SLOT = '￼'
SQL_LITERAL = re.compile(r"'(?:[^']|'')*'")
SQL_OPERAND = (r"'(?:[^']|'')*'|\?|:\w+|" + SQL_SLOT + r"|-?\d+(?:\.\d+)?|(?:\w+\.)?\w+(?:\s*\([^()]*\))?")
SQL_COMPARE = re.compile(rf'(?P<l>{SQL_OPERAND})\s*(?P<op><=|>=|<>|!=|==|=|<|>)\s*(?P<r>{SQL_OPERAND})')
SQL_BETWEEN = re.compile(rf'(?:\w+\.)?(?P<col>\w+)\s+(?:NOT\s+)?BETWEEN\s+(?P<a>{SQL_OPERAND})\s+AND\s+(?P<b>{SQL_OPERAND})',
                         re.IGNORECASE)
SQL_FUNC_WRAP = re.compile(r'(?i)\b(?:date|datetime|julianday|strftime|time|unixepoch)\s*\((?P<args>[^()]*)\)')
SQL_INSERT_COLS = re.compile(r'(?i)\bINTO\s+\S+\s*\((?P<cols>[^()]*)\)\s*VALUES\s*')
SQL_OPERATOR_BEFORE = re.compile(r'(?:\w+\.)?(?P<col>\w+)\s*(?:<=|>=|<>|!=|==|=|<|>)\s*$')
SQL_OPERATOR_AFTER = re.compile(r'^\s*(?:<=|>=|<>|!=|==|=|<|>)\s*(?:\w+\.)?(?P<col>\w+)\b(?!\s*\()')
SQL_PLACEHOLDER = re.compile(r'\?')
SQL_NAMED_SLOT = re.compile(r':\w+')
SQL_COLUMN_REF = re.compile(r'(?:\w+\.)?[A-Za-z_]\w*')
SQL_TIME_COLUMN = re.compile(r'\w+_(?:at|ts|time)|time')
SQL_DATE_COLUMN = re.compile(r'\w+_date')
DATE_COLUMNS_NAMED_AT = frozenset({'closed_at', 'entry_filled_at', 'exit_filled_at'})
BROKER_TEXT_COLUMNS = frozenset({'good_after_time'})
SQL_RUN_CALLS = frozenset({'execute', 'executemany'})
MAX_POSITIONAL_PARAMS = 5
IMPORT_ERRORS = {'ImportError', 'ModuleNotFoundError'}
NOTIFIER_STEM = 'notifier'
LOAD_FAILURE_BODY_LEN = 2
LOAD_FAILURE_RULE = ('P25 依赖加载失败的处理体不是发告警后原样抛出（try 里写引入语句或 import_module 时, 不论接什么异常, '
                     '处理体只写两句: alert() 与最后一句 raise, 工具顺带记完整异常, 不另写 logger.exception; '
                     '告警通道 notifier.py 自己写 logger.exception(...) 与最后一句 raise; 引入告警工具不包 try; '
                     '不退回替代实现, 缺的依赖装上）')
ALWAYS_TEXT_CALLS = {'read_text', 'write_text', 'FileHandler', 'RotatingFileHandler',
                     'TimedRotatingFileHandler', 'WatchedFileHandler'}
OPEN_MODE_ARG = {'open': 1, 'NamedTemporaryFile': 0, 'TemporaryFile': 0, 'SpooledTemporaryFile': 1}
BINARY_DEFAULT_OPENERS = {'NamedTemporaryFile', 'TemporaryFile', 'SpooledTemporaryFile'}
NON_FILE_OPENERS = {'webbrowser'}
FILE_CLASS_HOMES = {'tempfile': frozenset(BINARY_DEFAULT_OPENERS),
                    'logging': frozenset(ALWAYS_TEXT_CALLS - {'read_text', 'write_text'}),
                    'logging.handlers': frozenset(ALWAYS_TEXT_CALLS - {'read_text', 'write_text'})}
IO_ATTRS = frozenset({'StringIO', 'BytesIO'})
PANDAS_IO_OK = frozenset({'read_sql', 'read_sql_query', 'to_datetime', 'to_numeric', 'to_timedelta'})
NUMPY_FILE_CALLS = frozenset({'load', 'loadtxt', 'genfromtxt', 'fromfile', 'memmap', 'fromregex', 'save', 'savez',
                              'savetxt', 'savez_compressed'})
PATH_IO_METHODS = frozenset({'read_text', 'write_text', 'read_bytes', 'write_bytes'})
BANNED_OPENER_RULE = ('P22 打开文件用了白名单以外的写法（正式代码读写文件只用 open, 另许 tempfile 的临时文件; '
                      '测试读写文件只用 Path.read_text / write_text / read_bytes / write_bytes, 不写 open 与 Path.open; '
                      '标准库与第三方模块的 open 与 *File 类都不用（项目自己的模块不按这一项判）, pandas 按路径读写与 numpy 读写文件的函数不用）')
EXC_INFO_RULE = ('P3 记栈的写法不在允许清单（except 里用 logger.exception; 块外只写 logger.error(..., exc_info=<异常变量>), '
                 '一个函数里只有一个异常变量时写 err, 同时有几个时各写 <用途>_err, 不写 err; '
                 '不写 exc_info=True 或别的表达式, 名字不绑真假值, logger 调用不写 ** 展开, 其他级别不带 exc_info）')
EXCEPT_NAME = 'e'
EXC_OBJECT_NAME = re.compile(r'^(err|[a-z][a-z0-9_]*_err)$')
EXC_SINGLE_NAME = 'err'
RESOURCE_KINDS = ('conn', 'cur', 'fh', 'smtp', 'record')
JSON_READERS = frozenset({'json.load', 'json.loads'})
JSON_APP_ATTRS = frozenset({'load', 'loads', 'dump', 'dumps', 'JSONDecodeError'})
CURSOR_CALLS = frozenset({'cursor', 'execute', 'executemany', 'executescript'})
RESOURCE_PARAM_SYNONYMS = frozenset({'connection', 'cursor', 'db_conn', 'sqlite_conn', 'fp', 'fileobj', 'file_obj',
                                     'file_handle', 'smtp_conn'})
NUMERIC_SYMBOLS = frozenset({'h', 'k', 'm'})
ENTER_CONTEXT = 'enter_context'
EXIT_STACKS = frozenset({'contextlib.ExitStack', 'contextlib.AsyncExitStack'})
EXIT_STACK_ATTRS = frozenset({'enter_context', 'callback', 'close', 'enter_async_context', 'aclose'})
EXIT_METHODS = frozenset({'__exit__', '__aexit__'})
DB_CONNECT_RULE = ('P5 连库没写成 with db_connect(...) as conn 或 conn = <栈>.enter_context(db_connect(...))'
                   '（不把 db_connect 的返回值另绑名字再手调 __enter__ / __exit__）')
SMTP_CALLS = {'smtplib.SMTP', 'smtplib.SMTP_SSL'}
ARRAY_MODULES = {'np', 'numpy'}
DOC_ROOTS = ('app/', 'tests/', 'business-knowledge/')
DOC_TITLE_LIMIT = 2
VENDOR_DIR = '/vendor/'
LOGGER_RECEIVER = re.compile(r'(^|\.)_?(logger|log|logging)$', re.IGNORECASE)
SQLITE_APP_ATTRS = frozenset({'Error', 'DatabaseError', 'OperationalError', 'IntegrityError', 'InterfaceError',
                              'ProgrammingError', 'DataError', 'InternalError', 'NotSupportedError', 'Warning',
                              'Row', 'Connection', 'Cursor'})
LOGGING_APP_ATTRS = frozenset({'getLogger', 'basicConfig', 'INFO'})
LOGGER_NAME = 'logger'
TRACEBACK_APP_ATTRS = frozenset({'format_exc'})
LOGGER_METHODS = frozenset({'debug', 'info', 'warning', 'error', 'exception', 'critical'})
HANDLER_HIGH_METHODS = {'error', 'critical'}
TEST_ASYNCIO_ATTRS = frozenset({'sleep', 'Event', 'create_task', 'CancelledError', 'TimeoutError', 'wait_for',
                                'gather', 'Lock', 'get_running_loop', 'Queue'})
LOOP_RUNNER_ATTRS = {'run_until_complete', 'run_forever'}
LOOP_HOME = 'tests/conftest.py'
ORDER_METHODS = frozenset({'placeOrder', 'cancelOrder', 'reqGlobalCancel'})
NOTIFIER_NAMES = {'alert'}
ALERT_CALL = 'alert'
ALERT_CHANNEL = 'append_alert'
NOTIFIER_HOME = 'app/notifier.py'
NOTIFIER_EXTRA_NAMES = {'4_send_email.py': {'send_email', '_table'}}
LOG_FORM_RULE = ('P2 日志与输出的写法不在允许清单（模块顶层 logger = logging.getLogger(__name__), '
                 '只调 logger.<debug/info/warning/error/exception/critical>(...); '
                 '见 packs/python-web/rules/coding-standards.md 的 日志与格式化）')
HANDLER_LOG_RULE = 'P3 except 里记 error / critical 级日志（异常块里只用 logger.exception 保留调用栈）'
ASYNCIO_RULE = ('T8 测试里跑事件循环（run_until_complete / run_forever 只在 tests/conftest.py; '
                '见 packs/python-web/rules/testing-standards.md 的 隔离）')
ORDER_RULE = ('P7 券商下单撤单接口名出现在券商层之外（placeOrder、cancelOrder、reqGlobalCancel 只出现在 stock_broker.py 与 '
              'live_sync_broker.py, 其余模块经这两个模块的公开入口下单撤单; 属性、字符串与拼出来的字符串都算）')
NOTIFIER_RULE = ('P11 通知模块的写法不在允许清单（发告警只写 from notifier import alert, 另许的几处按登记; '
                 '只有通知模块自己引 smtplib; 见 app/AGENTS.md 的 告警）')
BROAD_EXCEPTIONS = {'Exception', 'BaseException'}
SIMPLE_STATEMENTS = (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.Expr, ast.Return, ast.Import, ast.ImportFrom, ast.Delete)
TRY_NODES = tuple(t for t in (ast.Try, getattr(ast, 'TryStar', None)) if t is not None)
HANDLER_EXITS = (ast.Raise, ast.Return, ast.Continue, ast.Break)
ALERT_TITLE_ARG = {'append_alert': 0, '_pending_alert': 2}
ALERT_FORWARDER = ('app/core_service/live/live_sync_strategy.py', '_pending_alert')
ALERT_CALL_RULE = ('P11 告警调用不是不带实参的 alert()（from notifier import alert 后只写 alert(), 位置与关键字实参都不写, '
                   '来源、函数名、当前异常与局部变量由工具自取; append_alert 只在 app/notifier.py 里调; '
                   'live_sync_strategy.py 的 _pending_alert 转发照旧登记, 转给 alert(); 见 app/AGENTS.md 的 告警）')
EXPECTED_CONSTANT_RULE = ('T17 断言的比较取了被测代码的常量（期望写成字面量, 期望侧不出现来自 app/ 的名字: 模块属性、从 app/ 引入的对象、'
                          '夹具返回的模块与对它们的调用、先赋给局部名的都算; 不断言常量本身的值, 断言它参与的行为; '
                          '告警标题常量不进测试的比较与前后缀判断; 带时区的时刻期望写成 isoformat 字面量比较'
                          '（同时比偏移）, 不写 tzinfo=clock.X）')
PREFIX_METHODS = {'startswith', 'endswith'}
ALERT_CAPTURE_HOME = ('tests/conftest.py', 'capture_alerts')
ALERT_EXITS = frozenset({'append_alert', '_pending_alert'})
ALERT_CAPTURE_RULE = ('T25 拦告警或用捕获结果的写法不在允许清单（只在测试函数里写 名字 = capture_alerts(...), '
                      '标题只许与整条字面量列表相等比较; 正文不读, 告警工具自身的契约测试 tests/test_notifier__alert.py 除外; '
                      '见 packs/python-web/rules/testing-standards.md 的 结构）')
BODY_INDEX = 1
ALERT_BODY_HOME = 'tests/test_notifier__alert.py'
ALERT_PAIR = 2
MONKEYPATCH_RECEIVER = 'monkeypatch'
MONKEYPATCH_GUARD_HOME = ('tests/conftest.py', '_alert_log_guard')
DB_PATHS_HOME = ('tests/conftest.py', 'point_dbs')
SHARED_FAKE_HOMES = {
    'datetime': ('tests/conftest.py', 'freeze_now'),
    'db_connect': ('tests/conftest.py', 'fake_db_connect'),
    'LIVE_ACCOUNTS_DIR': ('tests/conftest.py', 'live_accounts'),
    'IB': ('tests/core_service/conftest.py', 'fake_ib'),
    'SMTP': ('tests/conftest.py', 'fake_smtp'),
    'SMTP_SSL': ('tests/conftest.py', 'fake_smtp'),
    'FactsetService': ('tests/conftest.py', 'fake_api'),
}
REQUESTS_MODULE = 'requests'
REQUESTS_CALLS = frozenset({'get', 'post', 'put', 'delete', 'request', 'Session'})
GENERIC_FAKES = frozenset({'MagicMock', 'AsyncMock', 'SimpleNamespace'})
GENERIC_FAKE_TEXT = re.compile(r'\b(?:MagicMock|AsyncMock|SimpleNamespace)\b')
IB_CONFTEST = 'tests/core_service/conftest.py'
FAKE_TOOL_HOMES = {
    'tests/conftest.py': frozenset({'stub', 'async_stub', 'Stub', 'fake_api', 'FakeApi', 'fake_smtp', 'FakeSmtp'}),
    IB_CONFTEST: frozenset({'fake_ib', 'FakeIB'}),
}
SHARED_TOOL_NAMES = frozenset({'capture_alerts', 'point_dbs', 'freeze_now', 'pin_host_timezone', 'fake_db_connect',
                               'live_accounts', 'fake_supervisorctl', 'make_dbs', 'record_thread_pools'})
IB_CLASS_HOMES = frozenset({'FakeIB', 'fake_ib'})
TEST_CLASS_INPUTS = frozenset({
    ('tests/web/test_paper_page__positions.py', 'PositionsPayload'),
})
EXCEPTION_BASE_SUFFIXES = ('Error', 'Exception', 'Exit', 'Interrupt', 'Warning')
TEST_CLASS_PREFIX = 'Test'
PARTIAL_NAMES = frozenset({'partial', 'functools.partial'})
FAKE_TOOL_CALLS = frozenset().union(*FAKE_TOOL_HOMES.values())
FORMAT_FIELD = re.compile(r'\{[^{}\n]*\}|@@\w+@@')
SCRIPT_HINT = re.compile(r'(?m)^\s*class\s|=\s*lambda\b|^\s*(?:async\s+)?def\s')
LOGGER_ATTRS = frozenset({'logger', 'log', '_logger', '_log', 'LOGGER', 'LOG', 'logging'})
LOG_TARGETS = frozenset({'logging', 'Logger'})
LOG_METHODS = frozenset({'debug', 'info', 'warning', 'warn', 'error', 'exception', 'critical', 'log', 'getLogger'})
GENERIC_FAKE_RULE = ('T40 通用替身出现在公用替身工具之外（MagicMock、AsyncMock、SimpleNamespace 只在 tests/conftest.py 的 '
                     'stub / async_stub / Stub / fake_api / FakeApi / fake_smtp / FakeSmtp 与 tests/core_service/conftest.py 的 '
                     'fake_ib / FakeIB 里用, 子进程脚本字符串里同样不写; 券商数据对象用券商库自己的类, 交易上下文用生产代码的上下文类, '
                     '命令行结果用 subprocess.CompletedProcess; 见 packs/python-web/rules/testing-standards.md 的 隔离）')
REPLACE_FN_RULE = ('T41 换函数时换上去的不是公用替身工具（monkeypatch.setattr 的替身不写 lambda、本文件定义的函数或类、'
                   '赋成 lambda 的名字、functools.partial、从测试配置引入的函数或类, 也不把它们包一层再换上去（staticmethod(本文件函数) 这类）; 子进程脚本字符串里不把属性赋成 lambda 或脚本里定义的函数与类, 要替身只用公用替身工具与 tests/conftest.py 的启动检查放行替身; '
                   '有专门工具的用各自的工具, 其余用 '
                   'tests/conftest.py 的 stub / async_stub; 根测试配置与交易测试配置里公用工具自己的正文除外; '
                   '见 packs/python-web/rules/testing-standards.md 的 隔离）')
TEST_CLASS_RULE = ('T42 测试里自定义了类（测试文件与子目录测试配置只用公用替身工具、券商库与标准库自己的类, 子进程脚本字符串里同样; 异常类、'
                   'pytest 测试类（Test 开头、没有基类、不写 __init__）、tests/conftest.py、tests/core_service/conftest.py 的 '
                   'FakeIB / fake_ib、被测函数处理任意对象时登记的输入对象除外; '
                   '见 packs/python-web/rules/testing-standards.md 的 隔离）')
LOG_FAKE_RULE = ('T43 测试替换了日志对象或日志方法（断言打了哪些日志用 pytest 自带的 caplog; 不替换名叫 logger / log / '
                 '_logger / _log / LOGGER / LOG / logging 的属性, 不替换它们与 logging、logging.Logger 的 debug / info / '
                 'warning / warn / error / exception / critical / log / getLogger; '
                 '见 packs/python-web/rules/testing-standards.md 的 隔离）')
ACCOUNT_CONFIG_READERS = frozenset({'load_account_config', 'discover_live_accounts'})
DATA_LAYER_FILES = ('app/db_manager.py', 'app/db_init.py')
SQLITE_CONNECT_HOME = 'tests/conftest.py'
DATA_LAYER_MODULE_NAMES = frozenset({'sqlite3', 'db_manager', 'db_init'})
DB_PATH_NAME = re.compile(r'^[A-Z0-9_]*DB(_PATH)?$')
BUILTIN_NAMES = frozenset(dir(builtins))
REPLACE_FORM_RULE = ("T12 替换写法不在允许清单（属性只写 monkeypatch.setattr(<模块或对象>, '<属性名字面量>', <替身>) "
                     "或 monkeypatch.delattr(<模块或对象>, '<属性名字面量>'); sys.modules 与 <对象>.config 只写 "
                     "monkeypatch.setitem(表, <键>, <值>) / monkeypatch.delitem(表, <键>, raising=False); 环境变量只写 "
                     "monkeypatch.setenv('<名>', <值>) / monkeypatch.delenv('<名>', raising=False); 限段生效用 "
                     "with monkeypatch.context() as 名字; 键写字面量或参数化取值; monkeypatch 不改绑、只按位置传给函数; "
                     "unittest.mock 只许 from unittest.mock import MagicMock, AsyncMock; "
                     "见 packs/python-web/rules/testing-standards.md 的 隔离）")
MONKEYPATCH_METHODS = frozenset({'setattr', 'delattr', 'setitem', 'delitem', 'setenv', 'delenv', 'context'})
MONKEYPATCH_ALL_METHODS = MONKEYPATCH_METHODS | {'undo', 'syspath_prepend'}
MOCK_ALLOWED = frozenset({'MagicMock', 'AsyncMock'})
MAPPING_ATTR = 'config'
MAPPING_TABLE = 'sys.modules'
RAISING_OFF = 'raising'
DB_PATH_RULE = 'T11 测试自己改库路径（只经 tests/conftest.py 的 point_dbs(monkeypatch, **库路径)）'
DB_REGISTRY_NAME = 'DB_MODULE_PATHS'
DB_REGISTRY_PREFIX = 'db_manager.'
DB_REGISTRY_RULE = ('T11 测试改库路径的登记表列了数据层以外的位置（tests/conftest.py 的 DB_MODULE_PATHS '
                    '只列 db_manager.<库位置>）')
SHARED_FAKE_RULE = ('T26 冻结当前时间、连库替身、实盘账号配置、券商连接、邮件发送、外部接口没经公用工具（freeze_now(monkeypatch, at) 且 at 带时区、'
                    'fake_db_connect、live_accounts; 替换 IB 只在 tests/core_service/conftest.py 的 fake_ib 里, 替换 SMTP / '
                    'SMTP_SSL 只在 tests/conftest.py 的 fake_smtp 里, 替换 FactsetService 与 requests 的 get / post / put / '
                    'delete / request / Session 只在 tests/conftest.py 的 fake_api 里; 见 packs/python-web/rules/testing-standards.md 的 隔离）')
DATA_LAYER_RULE = ('T27 测试替换了数据层或 SQLite 的函数（只替换外部边界: 券商接口、HTTP、环境变量、时间; 数据层与 SQLite 用临时库真实调用, 要数据就往临时库里造, '
                   '连库失败经 fake_db_connect; 见 packs/python-web/rules/testing-standards.md 的 结构）')
STATEMENT_INJECTIONS = frozenset({'fail_sql', 'suppress_sql', 'before_sql'})
INJECTION_HITS = 'hits'
INJECTION_HITS_RULE = ('T26 连库替身做语句级注入没断言命中次数（记录 = fake_db_connect(..., fail_sql / suppress_sql / '
                       'before_sql=...) 后在同一个测试里 assert 记录.hits == <整数字面量>; '
                       '证明构造期就报错时调用单独写在 with pytest.raises(...) 里、不绑名字）')
APP_OBJECT_MUTATORS = STATE_MUTATORS | {'append', 'extend', 'insert', 'add', 'discard', 'remove'}
BROAD_BUILTIN_EXCEPTIONS = frozenset({'Exception', 'BaseException', 'ValueError', 'TypeError', 'RuntimeError',
                                      'KeyError', 'LookupError', 'IndexError', 'AttributeError', 'OSError',
                                      'AssertionError'})
ASSERT_FORM_RULE = ('T29 断言写法不在允许清单（一条 assert 只断言一个条件, 断言里任何位置都不用 and 拼, '
                    '比较不嵌进元组、列表、推导式元素、not 与别的比较或函数实参; '
                    '只写 with pytest.raises(<类名、模块.类名或它们的元组>[, match=...]): 异常写在第一个位置实参, '
                    '宽泛的内置类型按类名末段判、带 match=; 块里只放会抛的那一条简单语句; 不 from pytest 引入 raises）')
RAISES_BLOCK_STATEMENTS = (ast.Expr, ast.Assign, ast.AnnAssign, ast.AugAssign, ast.Delete)
NAIVE_NOW_HOME = 'tests/test_conftest__freeze_now.py'
CLOCK_CALLS = frozenset({'now', 'today', 'utcnow', 'utcfromtimestamp'})
NOW_LITERAL_CALLS = frozenset({'Timestamp', 'datetime64', 'to_datetime'})
ROOT_CONFTEST = 'tests/conftest.py'
CONFTEST_STEM = 'conftest'
NAIVE_NOW_RULE = ('T28 测试取当天日期或不带时区的当前时刻（名叫 now / today / utcnow / utcfromtimestamp 的调用只许 '
                  '<...>.now(<不是 None 的时区>), fromtimestamp 要带不是 None 的时区; '
                  '样本日期写死, 要今天就经 freeze_now 冻结时钟）')
SUBPROCESS_WAIT_CALLS = frozenset({'subprocess.run', 'subprocess.check_output', 'subprocess.check_call',
                                   'subprocess.call'})
SUBPROCESS_RUN = 'subprocess.run'
SUBPROCESS_ATTRS = frozenset({'run', 'check_output', 'check_call', 'call', 'PIPE', 'DEVNULL', 'STDOUT',
                              'CalledProcessError', 'TimeoutExpired', 'CompletedProcess'})
TEST_OS_ATTRS = frozenset({'path', 'environ', 'sep', 'fspath', 'stat', 'rename', 'replace', 'remove', 'unlink',
                           'utime', 'chmod', 'urandom'})
TEST_TIME_ATTRS = frozenset({'sleep', 'monotonic', 'perf_counter', 'tzset'})
STARTUP_ENTRIES = frozenset({'main', 'run'})
RUN_MAIN = '__main__'
LOOP_SPAWN_ATTRS = frozenset({'subprocess_exec', 'subprocess_shell', 'create_subprocess_exec',
                              'create_subprocess_shell'})
SUBPROCESS_RULE = ('T31 测试里起子进程不是 subprocess.run 一次跑完加写死小于 30 秒的超时'
                   '（import subprocess 后只写 subprocess.run, 不写 check_output / check_call / call; timeout= 写小于 30 的数字, '
                   '命令写成以 sys.executable 开头的列表, -c 只在启动方式测试文件里写; 另许取 subprocess.PIPE / DEVNULL / STDOUT / CalledProcessError / '
                   'TimeoutExpired / CompletedProcess; 事件循环上不调 subprocess_exec / subprocess_shell）')
LOADER_RULE = ('按字符串或路径加载模块的写法不在允许清单（只写 import importlib 后 importlib.import_module(<字面量或参数化取值>), '
               '恰好一个位置实参; tests/ 里 import_module 只用来重新加载: 同一个函数里有 monkeypatch.delitem(sys.modules, '
               '<同一个实参>, raising=False), 模块名不是合法标识符的（如 4_send_email）与启动方式测试文件除外, '
               '其余拿被测模块写 import <包路径> as <末段>; tests/ 里启动方式测试文件（test_<包>__entrypoints.py 与声称入口为 main / run 的）另许 '
               "import runpy 后 runpy.run_module('<字面量>', run_name='__main__'), 不写 runpy.run_path, "
               "与 import importlib.machinery 后 importlib.machinery.PathFinder.find_spec('<字面量>'); "
               "告警工具契约测试 tests/test_notifier__alert.py 另许 import importlib.machinery 后只在 "
               "monkeypatch.setattr(<模块>, '__spec__', importlib.machinery.ModuleSpec(<模块名>, None)) 里构造模块身份; "
               '不按名字加载标准库模块; 不用 importlib.reload、importlib.util; '
               '要一份新加载的模块由夹具先 monkeypatch.delitem(sys.modules, ..., raising=False) 再 import_module）')
TEST_TIMEOUT_SECONDS = 30
FRACTION_RULE = ('T30 判带不带小数没用规定写法（只写 math.floor(raw) != round(raw); 不用 % 1、fmod、divmod、modf、'
                 'is_integer, 浮点下取余恒真）')
PATH_JOIN_NAMES = frozenset({'join', 'joinpath'})
DB_SUFFIX = '.sqlite'
DB_SUFFIX_CALLS = frozenset({'endswith', 'startswith', 'glob', 'rglob', 'match', 'fnmatch'})
TEST_NAME_MIN_PARTS = 3
COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
EXCEPT_TYPE_RULE = ('P4 except 接的异常判不出（只写异常类名、模块.异常类，或本模块顶层的异常元组常量; '
                    '见 packs/python-web/rules/coding-standards.md 的 错误处理）')
DIRMAP = {'core_service': 'tests/core_service', 'data_pipeline': 'tests/data_pipeline',
          'web': 'tests/web', 'tiingo': 'tests/tiingo', 'models': 'tests/models'}
BADWORD = re.compile(r'(?i:_(x\d+|v\d+|t\d+|new|old|fix|tmp|temp|legacy|bak|deprecated|batch\d+)(_|$))'
                     r'|[a-z0-9](V\d+|New|Old|Tmp|Temp|Legacy|Deprecated)([A-Z_]|$)')
HTTP_VERBS = {'get', 'post', 'put', 'delete', 'patch'}
CLIENT_VERBS = frozenset(HTTP_VERBS | {'head'})
PAYLOAD_CONTAINERS = (ast.Tuple, ast.List, ast.Set, ast.Starred)
PAYLOAD_OK_PARENTS = (ast.Compare, ast.Assert, ast.If, ast.While, ast.IfExp, ast.BoolOp, ast.UnaryOp, ast.Return,
                      ast.Subscript, ast.Await)
REQUEST_HOOKS = {'after_request', 'before_request', 'teardown_request', 'errorhandler',
                 'context_processor', 'after_this_request'}
PARAMETRIZE_ARGS = 2
BLURRED_ENTRY = ('T22 判不出这个文件测什么入口（请求路径只写字面量, 多个路径用 pytest.mark.parametrize 在装饰器里列出取值; '
                 '不写模块常量与函数内赋值; 见 packs/python-web/rules/testing-standards.md 的 结构）')
GIT = shutil.which('git')
MULTI_ENTRY = 2
INTEG_CROSS_MIN = 0.3
ENTRY_CONTRACT_SUFFIX = 'entrypoints'
SUBSYSTEM_DEPTH = 2
PREVIEW_NOTE = 5
PREVIEW_BLOCK = 10
HEADER_LINES = 2
IMPLICIT_CONCAT_RUN = 2
TOOL_CMD_HEAD_ELTS = 2


class Unjudgeable(Exception):
    pass


def git(wt, *args):
    try:
        return subprocess.check_output([GIT, '-C', wt, *args], text=True)
    except (subprocess.CalledProcessError, OSError) as e:
        raise Unjudgeable(f'git {" ".join(args)} 失败: {e}') from e


def changed_files(wt, base):
    out = set()
    for f in git(wt, 'diff', '--name-only', '--diff-filter=d', base).split():
        if f.endswith(('.py', TEMPLATE_SUFFIX)):
            out.add(f)
    for f in git(wt, 'ls-files', '--others', '--exclude-standard', '--', '*.py', f'*{TEMPLATE_SUFFIX}').split():
        if f.endswith(('.py', TEMPLATE_SUFFIX)) and os.path.isfile(os.path.join(wt, f)):
            out.add(f)
    return out


def changed_shell_files(wt, base):
    out = set()
    for f in git(wt, 'diff', '--name-only', '--diff-filter=d', base).split():
        if f.endswith('.sh') and os.path.isfile(os.path.join(wt, f)):
            out.add(f)
    for f in git(wt, 'ls-files', '--others', '--exclude-standard', '--', '*.sh').split():
        if os.path.isfile(os.path.join(wt, f)):
            out.add(f)
    return out


def parse(path):
    try:
        with open(path, encoding='utf-8') as fh:
            return ast.parse(fh.read()), fh
    except (OSError, SyntaxError, UnicodeDecodeError):
        return None, None


def _route_of_decorator(dec, str_consts):
    if not (isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute)
            and dec.func.attr == 'route' and dec.args):
        return None
    a = dec.args[0]
    if isinstance(a, ast.Name) and a.id in str_consts:
        path = str_consts[a.id]
    elif isinstance(a, ast.Constant) and isinstance(a.value, str):
        path = a.value
    else:
        return None
    rx = re.compile('^' + re.sub(r'<[^>]+>', '[^/]+', re.sub(r'<path:[^>]+>', '.+', path)) + '$')
    methods = {'GET'}
    for kw in dec.keywords or []:
        if kw.arg == 'methods' and isinstance(kw.value, (ast.List, ast.Tuple)):
            methods = {e.value.upper() for e in kw.value.elts
                       if isinstance(e, ast.Constant) and isinstance(e.value, str)}
    return rx, methods


def _hook_target(n):
    if (isinstance(n, ast.Expr) and isinstance(n.value, ast.Call) and isinstance(n.value.func, ast.Attribute)
            and n.value.func.attr in REQUEST_HOOKS and n.value.args and isinstance(n.value.args[0], ast.Name)):
        return n.value.args[0].id
    if (isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Subscript)
            and isinstance(n.targets[0].value, ast.Attribute) and n.targets[0].value.attr == 'view_functions'
            and isinstance(n.value, ast.Name)):
        return n.value.id
    return None


def _index_module_body(tree, stem, funcs, classes, routes):
    str_consts = _module_str_constants(tree)
    for n in tree.body:
        hook = _hook_target(n)
        if hook is not None:
            routes.append((None, hook, None))
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            funcs[stem].add(n.name)
            for dec in n.decorator_list:
                route = _route_of_decorator(dec, str_consts)
                if route is not None:
                    routes.append((route[0], n.name, route[1]))
                elif _decorator_name(dec) in REQUEST_HOOKS:
                    routes.append((None, n.name, None))
        elif isinstance(n, ast.ClassDef):
            classes[stem].add(n.name)
            funcs[stem].update(
                m.name for m in n.body
                if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef))
                and not (m.name.startswith('__') and m.name.endswith('__')))
        elif (isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name)
              and isinstance(n.value, ast.Name) and n.value.id in funcs[stem]):
            funcs[stem].add(n.targets[0].id)


def build_prod_index(wt):
    funcs, classes, mod_dir, routes = defaultdict(set), defaultdict(set), {}, []
    for base in SEARCH_DIRS:
        d = os.path.join(wt, base)
        if not os.path.isdir(d):
            continue
        for fn in sorted(os.listdir(d)):
            if not fn.endswith('.py') or (fn == '__init__.py' and base == APP_DIR_NAME):
                continue
            stem = os.path.basename(base) if fn == '__init__.py' else fn[:-3]
            mod_dir[stem] = base
            tree, _ = parse(os.path.join(d, fn))
            if tree is None:
                continue
            _index_module_body(tree, stem, funcs, classes, routes)
    for rel in (ROOT_CONFTEST, IB_CONFTEST):
        conftest = os.path.join(wt, rel)
        tree = parse(conftest)[0] if os.path.isfile(conftest) else None
        if tree is not None:
            mod_dir.setdefault(CONFTEST_STEM, TESTS_ROOT)
            _index_module_body(tree, CONFTEST_STEM, funcs, classes, routes)
            mod_dir.update({f'{CONFTEST_STEM}.{n.name}': os.path.dirname(rel) for n in tree.body
                            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))})
    return funcs, classes, mod_dir, routes


def collect_imports(node):
    from_names, mod_aliases = {}, {}
    for n in ast.walk(node):
        if isinstance(n, ast.ImportFrom) and n.module:
            base = n.module.split('.')[-1]
            for a in n.names:
                from_names[a.asname or a.name] = (base, a.name)
        elif isinstance(n, ast.Import):
            for a in n.names:
                mod_aliases[a.asname or a.name] = a.name.split('.')[-1]
    return from_names, mod_aliases


def _request_path(arg, known=None):
    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
        return [re.escape(arg.value.split('?')[0])], True
    if isinstance(arg, ast.JoinedStr):
        parts = []
        for v in arg.values:
            if isinstance(v, ast.Constant) and isinstance(v.value, str):
                parts.append(re.escape(v.value.split('?')[0]))
                if '?' in v.value:
                    break
            else:
                parts.append('[^?]+')
        return [''.join(parts)], True
    if isinstance(arg, ast.Name) and known and arg.id in known:
        pats = []
        for value in known[arg.id]:
            got, ok = _request_path(value)
            if not ok:
                return None, False
            pats.extend(got)
        return pats, True
    return None, False


def _str_values(node):
    if isinstance(node, (ast.Constant, ast.JoinedStr)):
        return [node]
    if isinstance(node, (ast.List, ast.Tuple)) and all(isinstance(e, (ast.Constant, ast.JoinedStr)) for e in node.elts):
        return list(node.elts)
    return None


def _test_path_values(fnode):
    known = {}
    for dec in fnode.decorator_list:
        if (isinstance(dec, ast.Call) and _decorator_name(dec) == 'parametrize' and len(dec.args) >= PARAMETRIZE_ARGS
                and isinstance(dec.args[0], ast.Constant) and isinstance(dec.args[0].value, str)
                and ',' not in dec.args[0].value):
            vals = _str_values(dec.args[1])
            if vals is not None:
                known[dec.args[0].value.strip()] = vals
    return known


def _request_path_name_lines(tree):
    module_names = {t.id for n in tree.body for t in _binding_targets(n) if isinstance(t, ast.Name)}
    lines = set()
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        args = fn.args
        params = {a.arg for a in args.posonlyargs + args.args + args.kwonlyargs}
        assigned = {m.id for n in _walk_no_defs(fn) for t in _binding_targets(n) for m in ast.walk(t)
                    if isinstance(m, ast.Name) and isinstance(m.ctx, ast.Store)}
        for c in _walk_no_defs(fn):
            if not (isinstance(c, ast.Call) and _is_client_request(c.func) and c.args
                    and isinstance(c.args[0], ast.Name)):
                continue
            name = c.args[0].id
            if name in assigned or (name in module_names and name not in params):
                lines.add(c.lineno)
    return sorted(lines)


def _is_client_request(f):
    return (isinstance(f, ast.Attribute) and f.attr in HTTP_VERBS
            and 'client' in ast.unparse(f.value).lower())


def entries_of(fnode, from_names, mod_aliases, prod_funcs, routes, known=None):
    hit, blurred = set(), False
    for n in ast.walk(fnode):
        if not isinstance(n, ast.Call):
            continue
        f = n.func
        if isinstance(f, ast.Attribute) and f.attr in ('run_path', 'run_module'):
            blurred = True
        entry = _direct_entry(n, from_names, mod_aliases, prod_funcs)
        if entry is not None:
            hit.add(entry)
        blurred = _add_route_hits(n, routes, hit, known) or blurred
    return hit, blurred


def _direct_entry(call, from_names, mod_aliases, prod_funcs):
    f = call.func
    if isinstance(f, ast.Name):
        if f.id in from_names:
            mod, real = from_names[f.id]
            return real if real in prod_funcs.get(mod, ()) else None
        if f.id == 'url_for' and call.args:
            a = call.args[0]
            if isinstance(a, ast.Constant) and isinstance(a.value, str):
                return a.value.split('.')[-1]
        return None
    if isinstance(f, ast.Attribute):
        owner = f.value.func if isinstance(f.value, ast.Call) else f.value
        mod = mod_aliases.get(_dotted_name(owner))
        if mod is not None and f.attr in prod_funcs.get(mod, ()):
            return f.attr
    return None


def _request_verb(f):
    if isinstance(f, ast.Attribute) and f.attr in HTTP_VERBS:
        return f.attr.upper()
    if isinstance(f, ast.Name):
        for v in HTTP_VERBS:
            if v in f.id.lower():
                return v.upper()
    return None


def _add_route_hits(call, routes, hit, known=None):
    f = call.func
    verb = _request_verb(f)
    blurred = False
    for arg in call.args:
        pats, ok = _request_path(arg, known)
        if not ok:
            blurred = blurred or _is_client_request(f)
            continue
        for pat in pats:
            if not pat.startswith(('/', re.escape('/'))):
                continue
            for rx, view, methods in routes:
                if rx is not None and rx.match(pat.replace('\\', '')) and (verb is None or verb in methods):
                    hit.add(view)
                    break
    return blurred


def _is_entry_contract(rel):
    sub = os.path.basename(os.path.dirname(rel))
    return sub in DIRMAP and os.path.basename(rel) == f'test_{sub}__{ENTRY_CONTRACT_SUFFIX}.py'


def check_test_file(rel, path, prod, block, entry_owner):
    funcs, _c, _m, routes = prod
    fn = os.path.basename(path)
    stem = fn[5:-3]
    is_integ = fn.endswith('__integration.py')
    is_contract = _is_entry_contract(rel)
    tree, _ = parse(path)
    if tree is None:
        raise Unjudgeable(f'{rel} 解析失败，无法判定')
    from_names, mod_aliases = collect_imports(tree)
    mod_aliases = _module_aliases_of(tree, from_names, mod_aliases, prod)
    tests = [n for n in ast.walk(tree)
             if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith('test_')]

    called, blurred_any, per_test = _entries_per_test(tests, from_names, mod_aliases, funcs, routes)
    single, cross = _single_and_cross_entries(per_test)
    resolved_any, _ = entries_of(tree, from_names, mod_aliases, funcs, routes)
    block.extend(('T22 请求路径取自模块常量或函数内赋值（请求路径只写字面量, 多个路径用 pytest.mark.parametrize 在装饰器里'
                  '列出取值; 见 packs/python-web/rules/testing-standards.md 的 结构）', f'{rel}:{line}')
                 for line in _request_path_name_lines(tree))

    called_any = called | resolved_any | _requested_hooks(tree, routes)
    if not (is_integ or is_contract):
        _check_declared_entry(rel, stem, prod, called_any, blurred_any, block, entry_owner)

    declared_hit = (not (is_integ or is_contract) and '__' in stem
                    and stem.split('__', 1)[1] in called_any)
    n_entry = len(single) + (1 if cross else 0)
    if not (is_integ or is_contract) and not declared_hit and n_entry >= MULTI_ENTRY:
        block.append((BLURRED_ENTRY if blurred_any else 'T3 一个文件测了多个入口（一个被测入口一个测试文件, 按入口不按 .py 文件对应）',
                      rel if blurred_any else f'{rel}（{n_entry} 个）'))
    if is_integ and tests and cross / len(tests) < INTEG_CROSS_MIN:
        block.append(('T18 集成文件里跨入口用例占比过低（只数测试函数体里直接调到的被测入口, '
                      '夹具与辅助函数里的调用不算, 入口调用写回用例体）', f'{rel}（{cross}/{len(tests)}）'))

    if BADWORD.search(stem):
        block.append(('T6 文件名含需求编号、版本号或相对时间词', rel))


def _import_module_target(node, local, loaders=None):
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and loaders and node.func.id in loaders:
        return loaders[node.func.id]
    if isinstance(node, ast.Call) and node.args and _call_name(node) in ('import_module', NUMERIC_LOADER[1]):
        literal = node.args[-1 if _call_name(node) == NUMERIC_LOADER[1] else 0]
        if isinstance(literal, ast.Constant) and isinstance(literal.value, str):
            return literal.value.removesuffix('.py').split('.')[-1]
    if isinstance(node, ast.Name):
        return local.get(node.id)
    return None


def _module_returning_functions(tree, loaders=None):
    out = {}
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        local = {}
        for n in ast.walk(fn):
            if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
                target = _import_module_target(n.value, local, loaders)
                if target:
                    local[n.targets[0].id] = target
        rets = {_import_module_target(r.value, local, loaders)
                for r in ast.walk(fn) if isinstance(r, ast.Return) and r.value}
        if len(rets) == 1 and None not in rets:
            out[fn.name] = rets.pop()
    return out


@functools.cache
def _conftest_module_loaders(wt):
    out = {}
    for dp, _, files in os.walk(os.path.join(wt, 'tests')):
        if 'conftest.py' in files and '__pycache__' not in dp:
            tree, _ = parse(os.path.join(dp, 'conftest.py'))
            if tree is not None:
                out.update(_module_returning_functions(tree))
    return out


def _module_aliases_of(tree, from_names, mod_aliases, prod):
    funcs, classes = prod[0], prod[1]
    aliases = dict(mod_aliases)
    aliases.update({local: real for local, (_base, real) in from_names.items() if real in funcs})
    for n in ast.walk(tree):
        if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
            target = _import_module_target(n.value, {})
            if target:
                aliases[n.targets[0].id] = target
    class_refs = {local: base for local, (base, real) in from_names.items() if real in classes.get(base, ())}
    class_refs.update({f'{ref}.{cls}': mod for ref, mod in aliases.items() for cls in classes.get(mod, ())})
    for n in ast.walk(tree):
        if (isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name)
                and isinstance(n.value, ast.Call) and _dotted_name(n.value.func) in class_refs):
            aliases[n.targets[0].id] = class_refs[_dotted_name(n.value.func)]
    return {**aliases, **class_refs}


def _requested_hooks(tree, routes):
    if not any(isinstance(n, ast.Call) and _is_client_request(n.func) for n in ast.walk(tree)):
        return set()
    return {view for rx, view, _m in routes if rx is None}


def _entries_per_test(tests, from_names, mod_aliases, funcs, routes):
    called, blurred_any = set(), False
    per_test = {}
    for t in tests:
        lf, lm = collect_imports(t)
        e, blurred = entries_of(t, {**from_names, **lf}, {**mod_aliases, **lm}, funcs, routes,
                                _test_path_values(t))
        blurred_any = blurred_any or blurred
        called |= e
        per_test[t.name] = e
    return called, blurred_any, per_test


def _single_and_cross_entries(per_test):
    solo = defaultdict(list)
    for tname, es in per_test.items():
        if len(es) == 1:
            solo[next(iter(es))].append(tname)
    passing = {e for e, tns in solo.items()
               if len(tns) == 1 and e.lstrip('_').lower() not in tns[0].lower()}
    single, cross = set(), 0
    for es in per_test.values():
        real = es - passing
        if len(real) == 1:
            single.add(next(iter(real)))
        elif len(real) > 1:
            cross += 1
    return single, cross


def _check_declared_entry(rel, stem, prod, called_any, blurred_any, block, entry_owner):
    funcs, _c, mod_dir, _r = prod
    if '__' not in stem:
        block.append(('T1 文件名缺少「模块名__函数名」两段（test_<被测模块名>__<入口函数或方法名>.py, 两段逐字对应）', rel))
        return
    mod, func = stem.split('__', 1)
    if mod not in funcs:
        block.append(('T1 文件名声称的模块不存在', f'{rel}（{mod}）'))
        return
    if func not in funcs[mod]:
        block.append(('T1 模块里没有这个顶层函数或类方法', f'{rel}（{mod}.{func}）'))
        return
    entry_owner[f'{mod}.{func}'].append(rel)
    if func not in called_any:
        block.append((BLURRED_ENTRY, rel) if blurred_any else (ENTRY_FORM_RULE, f'{rel}（{mod}.{func}）'))
    sub = (mod_dir.get(mod, '').split('/')[1:] or [''])[0]
    want = mod_dir.get(f'{mod}.{func}') or DIRMAP.get(sub, 'tests')
    got = os.path.dirname(rel)
    if got != want:
        block.append(('T9 测试目录跟生产目录对不上（app/<子目录>/ 的测试进 tests/<子目录>/, app/ 根级模块的测试放 tests/ 根）', f'{rel} → 应在 {want}/'))


def _fixture_decorator_ok(dec, is_home):
    if _dotted_name(dec) == 'pytest.fixture':
        return True
    allowed = FIXTURE_KWARGS | ({'scope'} if is_home else set())
    return (isinstance(dec, ast.Call) and _dotted_name(dec.func) == 'pytest.fixture' and not dec.args
            and all(kw.arg in allowed for kw in dec.keywords))


def _check_fixture_scopes(rel, tree, block):
    decorators = set()
    for n in ast.walk(tree):
        if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        is_home = (rel, n.name) == FIXTURE_SCOPE_HOME
        for dec in n.decorator_list:
            decorators.update(id(m) for m in ast.walk(dec))
            if 'fixture' in (_dotted_name(dec.func if isinstance(dec, ast.Call) else dec) or '').split('.') and not (
                    _fixture_decorator_ok(dec, is_home)):
                block.append((FIXTURE_RULE, f'{rel}:{dec.lineno}（{n.name}）'))
    for n in ast.walk(tree):
        if isinstance(n, ast.Attribute) and _dotted_name(n) == 'pytest.fixture' and id(n) not in decorators:
            block.append((FIXTURE_RULE, f'{rel}:{n.lineno}'))
        if isinstance(n, ast.ImportFrom) and n.module == 'pytest' and any(a.name == 'fixture' for a in n.names):
            block.append((FIXTURE_RULE, f'{rel}:{n.lineno}'))


def _check_mark_forms(rel, tree, block):
    parents = _parent_map(tree)
    for n in ast.walk(tree):
        bad = False
        if isinstance(n, ast.Attribute) and n.attr == 'mark' and _dotted_name(n.value) == 'pytest':
            parent = parents.get(id(n))
            bad = not (isinstance(parent, ast.Attribute) and parent.attr in MARK_ATTRS)
        elif isinstance(n, ast.ImportFrom) and n.module == 'pytest':
            bad = any(a.name == 'mark' for a in n.names)
        elif isinstance(n, ast.Name):
            bad = n.id in COLLECTION_NAMES
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            bad = n.name.startswith('pytest_') or (n.name.startswith('test_') and any(
                isinstance(m, (ast.Return, ast.Yield, ast.YieldFrom)) for m in _own_nodes(n)))
        elif isinstance(n, ast.Call) and _dotted_name(n.func) == 'pytest.mark.parametrize':
            bad = len(n.args) > 1 and isinstance(n.args[1], (ast.List, ast.Tuple)) and not n.args[1].elts
        if bad:
            block.append((MARK_RULE, f'{rel}:{n.lineno}'))


def _module_str_constants(tree):
    consts = {}
    for n in tree.body:
        if (isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant)
                and isinstance(n.value.value, str)):
            for t in n.targets:
                if isinstance(t, ast.Name):
                    consts[t.id] = n.value.value
    return consts


def _static_text(node, consts):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name):
        return consts.get(node.id, '')
    if isinstance(node, ast.JoinedStr):
        return ''.join(_static_text(v, consts) for v in node.values)
    if isinstance(node, ast.FormattedValue):
        return _static_text(node.value, consts)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _static_text(node.left, consts) + _static_text(node.right, consts)
    return ''


def _call_name(call):
    f = call.func
    if isinstance(f, ast.Attribute):
        return f.attr
    if isinstance(f, ast.Name):
        return f.id
    return ''


def _is_logger_call(call, methods):
    f = call.func
    return (isinstance(f, ast.Attribute) and f.attr in methods
            and isinstance(f.value, ast.Name) and f.value.id == 'logger')


def _statement_calls(body):
    return [st.value for st in body if isinstance(st, ast.Expr) and isinstance(st.value, ast.Call)]


def _reraises(handler):
    last = handler.body[-1] if handler.body else None
    if not isinstance(last, ast.Raise):
        return False
    return last.exc is None or (isinstance(last.cause, ast.Name) and last.cause.id == handler.name)


def _bare_raise_last(body):
    return bool(body) and isinstance(body[-1], ast.Raise) and body[-1].exc is None


def _logs_exception(body):
    return any(_is_logger_call(c, {'exception'}) for c in _statement_calls(body))


def _is_alert_call(call):
    return isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == ALERT_CALL


def _alerts_in(body):
    return any(_is_alert_call(c) for c in _statement_calls(body))


def build_app_index(wt):
    alerts, title_names = defaultdict(list), set()
    for dp, _, names in os.walk(os.path.join(wt, 'app')):
        if '__pycache__' in dp:
            continue
        for name in names:
            if not name.endswith('.py'):
                continue
            path = os.path.join(dp, name)
            rel = os.path.relpath(path, wt)
            tree, _ = parse(path)
            if tree is None:
                raise Unjudgeable(f'{rel} 解析失败，无法判定')
            consts = _title_constants(tree)
            for n in ast.walk(tree):
                title = _alert_title_arg(n) if isinstance(n, ast.Call) else None
                text = _title_template(title, consts) if title is not None else None
                if not text:
                    continue
                alerts[text].append(f'{rel}:{n.lineno}')
                title_names.add(title.id if isinstance(title, ast.Name) else title.func.value.id)
    return alerts, title_names


def _alert_title_arg(call):
    idx = ALERT_TITLE_ARG.get(_call_name(call))
    if idx is None:
        return None
    if len(call.args) > idx:
        return call.args[idx]
    return next((kw.value for kw in call.keywords if kw.arg == 'subject'), None)


def _title_constants(tree):
    return {k: v for k, v in _module_str_constants(tree).items() if k.isupper()}


def _title_template(node, consts):
    if isinstance(node, ast.Name):
        return consts.get(node.id)
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'format'
            and isinstance(node.func.value, ast.Name)):
        return consts.get(node.func.value.id)
    return None


def _is_app_module(wt, dotted):
    parts = dotted.split('.')
    for d in SEARCH_DIRS:
        path = os.path.join(wt, d, *parts)
        if os.path.isfile(f'{path}.py') or os.path.isdir(path):
            return True
    return False


def _imported_from_names(n, wt, mods, app_mods, const_names):
    if not _is_app_module(wt, n.module):
        return
    for a in n.names:
        name = a.asname or a.name
        if _is_app_module(wt, f'{n.module}.{a.name}'):
            mods.add(name)
            app_mods.add(name)
        elif a.name.isupper():
            const_names.add(name)
        else:
            mods.add(name)


def _imported_app_modules(tree, wt):
    mods, app_mods, const_names = set(), set(), set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                name = a.asname or a.name.split('.')[0]
                mods.add(name)
                if _is_app_module(wt, a.name if a.asname else name):
                    app_mods.add(name)
        elif isinstance(n, ast.ImportFrom) and n.module:
            _imported_from_names(n, wt, mods, app_mods, const_names)
        elif (isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name)
              and _import_module_target(n.value, {})):
            mods.add(n.targets[0].id)
            app_mods.add(n.targets[0].id)
    return mods, app_mods, const_names


def _declared_test_entry(rel):
    stem = os.path.basename(rel)[5:-3]
    if (os.path.basename(rel).startswith('test_') and '__' in stem
            and not stem.endswith('__integration') and not _is_entry_contract(rel)):
        return stem.split('__', 1)[1]
    return None


@functools.cache
def _project_root_dirs(wt):
    listed = {d for d in os.listdir(wt) if os.path.isdir(os.path.join(wt, d)) and not d.startswith(('.', '_'))}
    if listed:
        proc = subprocess.run([GIT, '-C', wt, 'check-ignore', *sorted(listed)], capture_output=True, text=True, check=False)
        if proc.returncode not in (0, 1):
            raise Unjudgeable(f'git check-ignore 失败: {proc.stderr.strip()}')
        listed -= set(proc.stdout.split())
    return frozenset((listed | PROJECT_ROOT_DIRS) - {'app', 'tests', 'data'})


def _under_tmp_path(node):
    while isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        node = node.left
    return isinstance(node, ast.Name) and node.id == 'tmp_path'


def _canonical_dist(name):
    return re.sub(r'[-_.]+', '-', name).lower()


@functools.cache
def _requirement_import_roots(wt):
    path = os.path.join(wt, REQUIREMENTS_FILE)
    if not os.path.isfile(path):
        return frozenset(importlib.metadata.packages_distributions().keys())
    with open(path, encoding='utf-8') as fh:
        wanted = {_canonical_dist(re.split(r'[<>=!~\[;\s]', line.strip(), maxsplit=1)[0])
                  for line in fh if line.strip() and not line.lstrip().startswith(('#', '-'))}
    return frozenset(top for top, dists in importlib.metadata.packages_distributions().items()
                     if any(_canonical_dist(d) in wanted for d in dists))


def _import_root_allowed(wt, rel, dotted):
    root = dotted.split('.')[0]
    if root in sys.stdlib_module_names or root in (TESTS_ROOT, CONFTEST_STEM) or _is_app_module(wt, root):
        return True
    if any(os.path.isfile(os.path.join(wt, d, f'{root}.py')) for d in (os.path.dirname(rel), TESTS_ROOT)):
        return True
    return root in _requirement_import_roots(wt)


def _check_outside_app_refs(rel, n, roots, block, wt):
    if isinstance(n, (ast.Import, ast.ImportFrom)) and not getattr(n, 'level', 0):
        names = [a.name for a in n.names] if isinstance(n, ast.Import) else [n.module or '']
        bad = [x for x in names if not _import_root_allowed(wt, rel, x)]
        if bad:
            block.append(('T14 测试引用了应用目录以外的代码（只引用标准库、requirements.txt 里的包、app/ 与 tests/ 里的代码）', f'{rel}:{n.lineno}（{", ".join(bad)}）'))
    if (isinstance(n, ast.Constant) and isinstance(n.value, str)
            and any(re.search(rf'(^|/){re.escape(r)}/', n.value) for r in roots)):
        block.append(('T14 测试引用了应用目录以外的代码（只引用标准库、requirements.txt 里的包、app/ 与 tests/ 里的代码）', f'{rel}:{n.lineno}'))
    if isinstance(n, ast.Call) and _call_name(n) in DYNAMIC_IMPORT_CALLS:
        target = _string_arg(n)
        if target and not _import_root_allowed(wt, rel, target):
            block.append(('T14 测试引用了应用目录以外的代码（只引用标准库、requirements.txt 里的包、app/ 与 tests/ 里的代码）', f'{rel}:{n.lineno}（{target}）'))
    if isinstance(n, (ast.BinOp, ast.Call)):
        parts = [n.right] if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Div) else (
            n.args if isinstance(n, ast.Call) and _call_name(n) in PATH_JOIN_NAMES else [])
        base = n.left if isinstance(n, ast.BinOp) else (parts[0] if parts else None)
        if base is not None and _under_tmp_path(base):
            parts = []
        if any(isinstance(p, ast.Constant) and p.value in roots for p in parts):
            block.append(('T14 测试引用了应用目录以外的代码（只引用标准库、requirements.txt 里的包、app/ 与 tests/ 里的代码）', f'{rel}:{n.lineno}'))


def _global_write_targets(n):
    if isinstance(n, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
        return n.targets if isinstance(n, ast.Assign) else [n.target]
    if isinstance(n, ast.Delete):
        return n.targets
    return []


def _check_global_state_writes(rel, n, mods, block, objects=frozenset()):
    hit = None
    if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in APP_OBJECT_MUTATORS
            and ((isinstance(n.func.value, ast.Name) and n.func.value.id in objects)
                 or (isinstance(n.func.value, (ast.Attribute, ast.Subscript)) and _root_name(n.func.value) in mods
                     and n.func.attr not in STATE_MUTATORS))):
        hit = ast.unparse(n.func.value)
    for tg in _global_write_targets(n):
        if isinstance(tg, (ast.Attribute, ast.Subscript)) and _root_name(tg) in mods | objects:
            hit = ast.unparse(tg)
        if isinstance(tg, ast.Subscript) and ast.unparse(tg.value) in GLOBAL_TABLES:
            hit = ast.unparse(tg.value)
    if (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in ('setattr', 'delattr') and n.args
            and _root_name(n.args[0]) in mods | objects):
        hit = ast.unparse(n.args[0])
    if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in STATE_MUTATORS
            and (ast.unparse(n.func.value) in GLOBAL_TABLES
                 or (isinstance(n.func.value, (ast.Attribute, ast.Subscript)) and _root_name(n.func.value) in mods))):
        hit = ast.unparse(n.func.value)
    if hit:
        block.append(('T12 测试手改全局状态没用 monkeypatch', f'{rel}:{n.lineno}（{hit}）'))


def _check_skip_marks(rel, n, block):
    name = n.attr if isinstance(n, ast.Attribute) else n.id if isinstance(n, ast.Name) else None
    if name in SKIP_NAMES:
        block.append(('T16 测试整条跳过（标记只写 pytest.mark.parametrize, 前提不满足就在测试里自己造）', f'{rel}:{n.lineno}'))


def _mentions_app_constant(node, app_mods, names):
    return any(
        (isinstance(x, ast.Attribute) and x.attr.isupper() and isinstance(x.value, ast.Name) and x.value.id in app_mods
         and (x.value.id, x.attr) not in NEUTRAL_APP_ATTRS)
        or (isinstance(x, ast.Name) and x.id in names)
        for x in ast.walk(node))


def _is_constant_ref(node, app_mods, const_names):
    if isinstance(node, (ast.Tuple, ast.List)):
        return bool(node.elts) and all(_is_constant_ref(e, app_mods, const_names) for e in node.elts)
    return ((isinstance(node, ast.Attribute) and node.attr.isupper() and isinstance(node.value, ast.Name)
             and node.value.id in app_mods) or (isinstance(node, ast.Name) and node.id in const_names))


CONSTANT_WRAPPERS = frozenset({'str', 'repr', 'len', 'int', 'float', 'tuple', 'list', 'set', 'frozenset', 'sorted'})


def _is_constant_expr(node, app_mods, const_names):
    """被测常量本身或取它的下标、属性、方法结果与 str / len 这类包装: 断言它等于写死值就是在断言常量本身的值。"""
    while True:
        if _is_constant_ref(node, app_mods, const_names):
            return True
        if isinstance(node, (ast.Subscript, ast.Attribute)):
            node = node.value
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            node = node.func.value
        elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in CONSTANT_WRAPPERS
              and len(node.args) == 1):
            node = node.args[0]
        else:
            return False


def _constant_locals(tree, owner, app_mods, const_names):
    """直接由被测常量表达式赋值的局部名 (first = MOD.STATES[0]), 按作用域分; 由行为结果过滤、计算出来的不算。"""
    local = defaultdict(set)
    for n in sorted((m for m in ast.walk(tree) if isinstance(m, ast.Assign)), key=lambda m: m.lineno):
        scope = owner.get(id(n))
        if _is_constant_expr(n.value, app_mods, const_names | local[None] | local[scope]):
            local[scope] |= {t.id for t in n.targets if isinstance(t, ast.Name)}
    return local


def _compared_operands(n):
    if isinstance(n, ast.Compare):
        return [n.left, *n.comparators]
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in PREFIX_METHODS:
        return [n.func.value, *n.args]
    return []


def _is_literal_collection(node):
    return (isinstance(node, (ast.Tuple, ast.List, ast.Set)) and bool(node.elts)
            and all(isinstance(e, ast.Constant) for e in node.elts))


def _is_app_call(node, app_mods, objects):
    if not isinstance(node, ast.Call):
        return False
    f = node.func
    return ((isinstance(f, ast.Name) and f.id in objects and not f.id.isupper())
            or (isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id in app_mods
                and not f.attr.isupper()))


def _expected_sides(test):
    if all(isinstance(op, (ast.In, ast.NotIn)) for op in test.ops):
        if all(_is_literal_collection(c) for c in test.comparators):
            return []
        return [test.left]
    if len(test.ops) > 1:
        return [test.left, test.comparators[-1]]
    return [c for op, c in zip(test.ops, test.comparators, strict=True) if not isinstance(op, (ast.Is, ast.IsNot))]


NEUTRAL_APP_ATTRS = frozenset({('db_manager', 'db_connect'), ('db_manager', 'write_transaction'),
                               ('clock', 'UTC'), ('clock', 'ET'), ('clock', 'BJT')})


def _mentions_app_name(node, app_mods, objects):
    neutral = {id(x.value) for x in ast.walk(node) if isinstance(x, ast.Attribute) and isinstance(x.value, ast.Name)
               and (x.value.id, x.attr) in NEUTRAL_APP_ATTRS}
    return any(isinstance(x, ast.Name) and id(x) not in neutral and (x.id in objects or x.id in app_mods)
               for x in ast.walk(node))


_TAINT_NODES = (ast.Assign, ast.AnnAssign, ast.NamedExpr, ast.For, ast.AsyncFor, ast.With, ast.AsyncWith)


def _taint_source(n):
    if isinstance(n, (ast.With, ast.AsyncWith)):
        items = [i for i in n.items if i.optional_vars is not None]
        if not items:
            return None, set()
        return (ast.Tuple(elts=[i.context_expr for i in items], ctx=ast.Load()),
                {m.id for i in items for m in ast.walk(i.optional_vars) if isinstance(m, ast.Name)})
    value = n.iter if isinstance(n, (ast.For, ast.AsyncFor)) else n.value
    targets = n.targets if isinstance(n, ast.Assign) else [n.target]
    if value is None:
        return None, set()
    return value, {m.id for t in targets for m in ast.walk(t) if isinstance(m, ast.Name)}


def _expected_taints(tree, owner, app_mods, consts, objects):
    const_names, title_names = consts
    app_tainted, title_tainted, name_tainted = defaultdict(set), defaultdict(set), defaultdict(set)
    app_tainted[None], title_tainted[None] = set(const_names), title_names & const_names
    for n in sorted((m for m in ast.walk(tree) if isinstance(m, _TAINT_NODES)), key=lambda m: m.lineno):
        scope = owner.get(id(n))
        value, targets = _taint_source(n)
        if value is None:
            continue
        if _mentions_app_name(value, app_mods, objects | name_tainted[None] | name_tainted[scope]):
            name_tainted[scope] |= targets
        if not isinstance(n, ast.Assign):
            continue
        if _mentions_app_constant(n.value, app_mods, app_tainted[None] | app_tainted[scope]):
            app_tainted[scope] |= targets
        if (not isinstance(n.value, COMPREHENSIONS)
                and _refers_to(n.value, title_names, title_tainted[None] | title_tainted[scope])):
            title_tainted[scope] |= targets
    return app_tainted, title_tainted, name_tainted


def _check_expected_from_constants(rel, tree, app_mods, const_names, title_names, block, objects=frozenset()):
    owner = _function_owner(tree)
    app_tainted, title_tainted, name_tainted = _expected_taints(tree, owner, app_mods, (const_names, title_names),
                                                                objects)
    const_local = _constant_locals(tree, owner, app_mods, const_names)
    lines = set()
    for n in ast.walk(tree):
        scope = owner.get(id(n))
        app_names, title_local = app_tainted[None] | app_tainted[scope], title_tainted[None] | title_tainted[scope]
        const_exprs = const_names | const_local[None] | const_local[scope]
        derived = objects | name_tainted[None] | name_tainted[scope]
        if (isinstance(n, ast.Assert) and isinstance(n.test, ast.Compare)
                and (any(_mentions_app_constant(c, app_mods, app_tainted[None] if isinstance(op, (ast.In, ast.NotIn))
                                                else app_names)
                         for op, c in zip(n.test.ops, n.test.comparators, strict=True))
                     or _is_constant_expr(n.test.left, app_mods, const_exprs)
                     or any(_mentions_app_name(side, app_mods, derived) for side in _expected_sides(n.test)))):
            lines.add(n.test.lineno)
        if (isinstance(n, ast.Assert) and isinstance(n.test, ast.Call) and _call_name(n.test) == 'isclose'
                and any(_mentions_app_name(side, app_mods, derived) for side in n.test.args[1:2])):
            lines.add(n.test.lineno)
        if any(_refers_to(op, title_names, title_local) for op in _compared_operands(n)):
            lines.add(n.lineno)
    block.extend((EXPECTED_CONSTANT_RULE, f'{rel}:{line}') for line in sorted(lines))


def _probe_literal(node, assigned):
    if isinstance(node, ast.Constant) and isinstance(node.value, (str, int, float, bool)):
        return node.value
    if isinstance(node, ast.Name):
        return assigned.get(node.id)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _probe_literal(node.left, assigned), _probe_literal(node.right, assigned)
        return left + right if isinstance(left, str) and isinstance(right, str) else None
    if isinstance(node, ast.JoinedStr):
        pieces = [_probe_literal(part, assigned) for part in node.values]
        return ''.join(pieces) if all(isinstance(part, str) for part in pieces) else None
    if isinstance(node, ast.FormattedValue):
        value = _probe_field(node, assigned)
    elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'format':
        value = _probe_format(node, assigned)
    else:
        value = None
    return value


def _probe_field(node, assigned):
    value = _probe_literal(node.value, assigned)
    if value is None:
        return None
    if node.conversion in (114, 97, 115):
        value = {114: repr, 97: ascii, 115: str}[node.conversion](value)
    spec = _probe_literal(node.format_spec, assigned) if node.format_spec else ''
    if spec is None:
        return None
    try:
        return format(value, spec)
    except ValueError:
        return None


def _probe_format(node, assigned):
    template = _probe_literal(node.func.value, assigned)
    args = [_probe_literal(arg, assigned) for arg in node.args]
    kwargs = {kw.arg: _probe_literal(kw.value, assigned) for kw in node.keywords}
    if not isinstance(template, str) or None in args or None in kwargs or None in kwargs.values():
        return None
    try:
        return template.format(*args, **kwargs)
    except (AttributeError, IndexError, KeyError, ValueError):
        return None


def _constant_print_script(source, wt):
    if not isinstance(source, str):
        return False
    try:
        script = ast.parse(textwrap.dedent(source))
    except SyntaxError:
        return False
    _, modules, constants = _imported_app_modules(script, wt)
    printed = False
    for stmt in script.body:
        if isinstance(stmt, (ast.Import, ast.ImportFrom)):
            continue
        if not (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call)
                and isinstance(stmt.value.func, ast.Name) and stmt.value.func.id == 'print'):
            return False
        if any(isinstance(call, ast.Call) and _mentions_app_name(call.func, modules, constants)
               for call in ast.walk(stmt.value)):
            return False
        printed = printed or _mentions_app_name(stmt.value, modules, constants)
    return printed


def _constant_probe_kind(call, assigned, context, active):
    wt, functions, _ = context
    if _dotted_name(call.func) in SUBPROCESS_WAIT_CALLS:
        if not call.args or not isinstance(call.args[0], (ast.List, ast.Tuple)):
            return ''
        command = call.args[0].elts
        if any(_literal_str(flag) and flag.value == '-c' and _constant_print_script(
                _probe_literal(source, assigned), wt) for flag, source in pairwise(command)):
            return 'output' if _dotted_name(call.func) == 'subprocess.check_output' else 'result'
        return ''
    if isinstance(call.func, ast.Name) and call.func.id in functions and call.func.id not in active:
        return _probe_helper_kind(call, assigned, context, active)
    return ''


def _probe_helper_kind(call, assigned, context, active):
    _, functions, globals_ = context
    fn = functions[call.func.id]
    if any(not isinstance(stmt, (ast.Assign, ast.AnnAssign, ast.Return, ast.Expr)) for stmt in fn.body):
        return ''
    params = fn.args.posonlyargs + fn.args.args
    if len(call.args) > len(params) or any(kw.arg is None for kw in call.keywords):
        return ''
    local = {**globals_, **{arg.arg: None for arg in (*params, *fn.args.kwonlyargs)}}
    local.update({arg.arg: _probe_literal(value, globals_)
                  for arg, value in zip(params[-len(fn.args.defaults):], fn.args.defaults, strict=False)})
    local.update({arg.arg: _probe_literal(value, assigned)
                  for arg, value in zip(params, call.args, strict=False)})
    local.update({kw.arg: _probe_literal(kw.value, assigned) for kw in call.keywords})
    _, returned, _ = _probe_scope(fn, local, context, active | {fn.name})
    return returned


def _probe_value_kind(value, calls, results, outputs):
    if isinstance(value, ast.Name) and value.id in results:
        return 'result'
    if isinstance(value, ast.Call) and calls.get(id(value)) == 'result':
        return 'result'
    return 'output' if _probe_stdout_used(value, calls, results, outputs) else ''


def _probe_stdout_used(node, calls, results, outputs):
    return any((isinstance(part, ast.Name) and part.id in outputs)
               or (isinstance(part, ast.Call) and calls.get(id(part)) == 'output')
               or (isinstance(part, ast.Attribute) and part.attr == 'stdout'
                   and ((isinstance(part.value, ast.Name) and part.value.id in results)
                        or calls.get(id(part.value)) == 'result')) for part in ast.walk(node))


def _probe_assignment_pairs(target, value):
    if isinstance(target, (ast.Tuple, ast.List)) and isinstance(value, (ast.Tuple, ast.List)) and (
            len(target.elts) == len(value.elts)):
        return [pair for child, source in zip(target.elts, value.elts, strict=True)
                for pair in _probe_assignment_pairs(child, source)]
    return [(target, value)]


def _probe_bind(stmt, assigned, calls, results, outputs):
    bindings = [(target.id, _probe_literal(value, assigned),
                 _probe_value_kind(value, calls, results, outputs))
                for target, value in _rebind_pairs(stmt)
                for target, value in _probe_assignment_pairs(target, value) if isinstance(target, ast.Name)]
    for name, text, kind in bindings:
        assigned[name] = text
        results.discard(name)
        outputs.discard(name)
        if kind == 'result':
            results.add(name)
        if kind == 'output':
            outputs.add(name)


def _probe_scope(scope, assigned, context, active=frozenset()):
    results, outputs, lines = set(), set(), set()
    statements = sorted((node for node in _own_nodes(scope)
                         if isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr, ast.Assert, ast.Return))),
                        key=lambda node: (node.lineno, node.col_offset))
    for stmt in statements:
        calls = {id(call): _constant_probe_kind(call, assigned, context, active)
                 for call in _walk_no_defs(stmt) if isinstance(call, ast.Call)}
        if isinstance(stmt, ast.Return) and stmt.value is not None:
            return lines, _probe_value_kind(stmt.value, calls, results, outputs), assigned
        if (isinstance(stmt, ast.Assert) and isinstance(stmt.test, ast.Compare)
                and _probe_stdout_used(stmt.test, calls, results, outputs)):
            lines.add(stmt.lineno)
        _probe_bind(stmt, assigned, calls, results, outputs)
    return lines, '', assigned


def _check_constant_print_probes(rel, tree, wt, block):
    functions = {fn.name: fn for fn in tree.body if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef))}
    context = wt, functions, {}
    lines, _, globals_ = _probe_scope(tree, {}, context)
    context = wt, functions, globals_
    for fn in (node for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))):
        args = fn.args
        params = args.posonlyargs + args.args + args.kwonlyargs + [args.vararg, args.kwarg]
        assigned = {**globals_, **{arg.arg: None for arg in params if arg is not None}}
        own_lines, _, _ = _probe_scope(fn, assigned, context, frozenset({fn.name}))
        lines |= own_lines
    block.extend((EXPECTED_CONSTANT_RULE, f'{rel}:{line}') for line in sorted(lines))


def _check_alert_capture(rel, tree, block):
    parents, owner = _parent_map(tree), _function_owner(tree)
    captured, must_read = set(), {}
    for n in ast.walk(tree):
        if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == ALERT_CAPTURE_HOME[1]):
            continue
        bind = parents.get(id(n))
        fn = owner.get(id(n), '')
        if (isinstance(bind, ast.Assign) and len(bind.targets) == 1 and isinstance(bind.targets[0], ast.Name)
                and fn.startswith('test_')):
            captured.add((fn, bind.targets[0].id))
            if not any(kw.arg == 'raises' for kw in n.keywords):
                must_read[(fn, bind.targets[0].id)] = n.lineno
        else:
            block.append((ALERT_CAPTURE_RULE, f'{rel}:{n.lineno}（capture_alerts 不在测试函数里绑到一个名字）'))
    read = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and (owner.get(id(n)), n.id) in captured:
            read.add((owner.get(id(n)), n.id))
            if not _capture_use_ok(n, parents, rel == ALERT_BODY_HOME):
                block.append((ALERT_CAPTURE_RULE, f'{rel}:{n.lineno}（{n.id}）'))
    block.extend((ALERT_CAPTURE_RULE, f'{rel}:{line}（{key[1]} 绑了不读; 不断言告警就不拦）')
                 for key, line in sorted(must_read.items(), key=lambda kv: kv[1]) if key not in read)


@functools.cache
def _data_layer_functions(wt):
    names = set()
    for rel in DATA_LAYER_FILES:
        path = os.path.join(wt, rel)
        tree = parse(path)[0] if os.path.isfile(path) else None
        if tree is not None:
            names |= {n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    return frozenset(names)


def _monkeypatch_receivers(tree):
    names = {MONKEYPATCH_RECEIVER}
    for n in ast.walk(tree):
        for item in n.items if isinstance(n, (ast.With, ast.AsyncWith)) else []:
            ctx = item.context_expr
            if (isinstance(item.optional_vars, ast.Name) and isinstance(ctx, ast.Call)
                    and isinstance(ctx.func, ast.Attribute) and ctx.func.attr == 'context'
                    and isinstance(ctx.func.value, ast.Name) and ctx.func.value.id == MONKEYPATCH_RECEIVER):
                names.add(item.optional_vars.id)
    return names


def _literal_str(node):
    return isinstance(node, ast.Constant) and isinstance(node.value, str)


def _replace_call_ok(call):
    want = 3 if call.func.attr == 'setattr' else 2
    return (len(call.args) == want and not call.keywords and _literal_str(call.args[1])
            and not isinstance(call.args[0], (ast.Constant, ast.JoinedStr)))


def _parametrize_names(tree):
    literal_lists = {t.id for n in tree.body if isinstance(n, ast.Assign) for t in n.targets
                     if isinstance(t, ast.Name) and _all_literal(n.value)}
    out = {}
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        names = set()
        for dec in fn.decorator_list:
            if not (isinstance(dec, ast.Call) and _dotted_name(dec.func) == 'pytest.mark.parametrize'
                    and len(dec.args) >= PARAMETRIZE_ARGS and _literal_str(dec.args[0])):
                continue
            values = dec.args[1]
            if _all_literal(values) or (isinstance(values, ast.Name) and values.id in literal_lists):
                names |= {x.strip() for x in dec.args[0].value.split(',')}
        out[id(fn)] = names
    return out


def _all_literal(node):
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return all(_all_literal(e) for e in node.elts)
    return isinstance(node, ast.Constant)


def _static_name_arg(node, params):
    if _literal_str(node) or (isinstance(node, ast.Name) and node.id in params):
        return True
    return isinstance(node, ast.JoinedStr) and all(
        _literal_str(v) or (isinstance(v, ast.FormattedValue) and isinstance(v.value, ast.Name)
                            and v.value.id in params and v.format_spec is None) for v in node.values)


def _raising_off_only(call):
    return (len(call.keywords) == 1 and call.keywords[0].arg == RAISING_OFF
            and isinstance(call.keywords[0].value, ast.Constant) and call.keywords[0].value.value is False)


def _mapping_target_ok(node):
    return _dotted_name(node) == MAPPING_TABLE or (isinstance(node, ast.Attribute) and node.attr == MAPPING_ATTR)


def _monkeypatch_call_ok(call, parents, params, free_keys):
    method, args = call.func.attr, call.args
    if method in ('setattr', 'delattr'):
        return _replace_call_ok(call)
    if method in ('setitem', 'delitem'):
        want, kw_ok = (3, not call.keywords) if method == 'setitem' else (2, _raising_off_only(call))
        return (len(args) == want and kw_ok and _mapping_target_ok(args[0])
                and (free_keys or _static_name_arg(args[1], params)))
    if method in ('setenv', 'delenv'):
        want, kw_ok = (2, not call.keywords) if method == 'setenv' else (1, _raising_off_only(call))
        return len(args) == want and kw_ok and _literal_str(args[0])
    item = parents.get(id(call))
    return (method == 'context' and not args and not call.keywords and isinstance(item, ast.withitem)
            and isinstance(item.optional_vars, ast.Name))


def _mock_import_bad(n):
    if isinstance(n, ast.Import):
        return any(a.name.split('.')[0] in ('mock', '_pytest') or a.name.startswith('unittest') for a in n.names)
    if not (isinstance(n, ast.ImportFrom) and n.module):
        return False
    if n.module == 'unittest.mock':
        return any(a.name not in MOCK_ALLOWED or a.asname for a in n.names)
    return (n.module.split('.')[0] in ('mock', '_pytest') or n.module == 'unittest'
            or (n.module == 'pytest' and any(a.name == 'MonkeyPatch' for a in n.names)))


def _monkeypatch_name_ok(n, parents):
    parent = parents.get(id(n))
    if isinstance(parent, ast.Attribute) and parent.value is n:
        call = parents.get(id(parent))
        return parent.attr in MONKEYPATCH_METHODS and isinstance(call, ast.Call) and call.func is parent
    return (isinstance(parent, ast.Call) and n in parent.args and isinstance(parent.func, (ast.Name, ast.Attribute))
            and not (isinstance(parent.func, ast.Name) and parent.func.id in BUILTIN_NAMES))


def _replaces_data_layer(name, target, data_fns):
    if name in (MAIN_FUNC, ENTRY_FUNC):
        return isinstance(target, ast.Name) and target.id in DATA_LAYER_MODULE_NAMES
    return name in data_fns | DATA_LAYER_MODULE_NAMES


def _shared_fake_home(name, target):
    if name in SHARED_FAKE_HOMES:
        return SHARED_FAKE_HOMES[name]
    if name in REQUESTS_CALLS and (_dotted_name(target) or '').split('.')[-1] == REQUESTS_MODULE:
        return SHARED_FAKE_HOMES['FactsetService']
    return None


def _check_replaced_name(rel, call, home, data_fns, block):
    name, target = call.args[1].value, call.args[0]
    loc = f'{rel}:{call.lineno}（{name}）'
    if name in ALERT_EXITS:
        if home != ALERT_CAPTURE_HOME:
            block.append((ALERT_CAPTURE_RULE, loc))
    elif DB_PATH_NAME.match(name):
        block.append((DB_PATH_RULE, loc))
    elif (fake_home := _shared_fake_home(name, target)) is not None:
        if home != fake_home:
            block.append((SHARED_FAKE_RULE, loc))
    elif name in ACCOUNT_CONFIG_READERS or name in CLOCK_FN_NAMES:
        block.append((SHARED_FAKE_RULE, loc))
    elif name == 'connect' and isinstance(target, ast.Name) and target.id == 'sqlite3':
        if rel != SQLITE_CONNECT_HOME:
            block.append((DATA_LAYER_RULE, loc))
    elif _replaces_data_layer(name, target, data_fns):
        block.append((DATA_LAYER_RULE, loc))


def _top_owners(tree):
    return {id(c): stmt.name for stmt in tree.body
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) for c in ast.walk(stmt)}


def _conftest_defined_names(wt, module):
    parts = module.split('.')
    if parts[0] != TESTS_ROOT or parts[-1] != 'conftest':
        return frozenset()
    path = os.path.join(wt, *parts) + '.py'
    tree = parse(path)[0] if os.path.isfile(path) else None
    if tree is None:
        return frozenset()
    return frozenset(s.name for s in tree.body if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)))


def _callable_bindings(tree, wt):
    names = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(n.name)
        elif isinstance(n, (ast.Assign, ast.AnnAssign)) and isinstance(n.value, ast.Lambda):
            targets = n.targets if isinstance(n, ast.Assign) else [n.target]
            names |= {t.id for t in targets if isinstance(t, ast.Name)}
        elif isinstance(n, ast.ImportFrom) and n.module and not n.level:
            defined = _conftest_defined_names(wt, n.module)
            names |= {a.asname or a.name for a in n.names if a.name in defined}
    return names


def _replacement_bad(value, bound):
    if isinstance(value, ast.Lambda) or (isinstance(value, ast.Name) and value.id in bound):
        return True
    if not isinstance(value, ast.Call):
        return False
    if _dotted_name(value.func) in PARTIAL_NAMES:
        return True
    if _call_name(value) in FAKE_TOOL_CALLS:
        return False
    return any(_replacement_bad(a, bound) for a in [*value.args, *(kw.value for kw in value.keywords)]
               if isinstance(a, (ast.Lambda, ast.Name)))


def _replace_tool_home(rel, top):
    if rel == ROOT_CONFTEST:
        return top in SHARED_TOOL_NAMES | FAKE_TOOL_HOMES[ROOT_CONFTEST]
    return rel == IB_CONFTEST and top in FAKE_TOOL_HOMES[IB_CONFTEST]


def _log_replacement(call):
    name = call.args[1].value
    last = (_dotted_name(call.args[0]) or '').split('.')[-1]
    return name in LOGGER_ATTRS or (name in LOG_METHODS and (last in LOGGER_ATTRS or last in LOG_TARGETS))


def _local_exception_classes(tree):
    classes = [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]
    found, grew = set(), True
    while grew:
        grew = False
        for node in classes:
            if node.name not in found and any(_exception_base(b, found) for b in node.bases):
                found.add(node.name)
                grew = True
    return found


def _exception_base(base, local):
    last = (_dotted_name(base) or '').split('.')[-1]
    return last.endswith(EXCEPTION_BASE_SUFFIXES) or last == 'BaseException' or last in local


def _pytest_test_class(node):
    return (node.name.startswith(TEST_CLASS_PREFIX) and not node.bases
            and not any(isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef)) and s.name == '__init__' for s in node.body))


def _class_allowed(rel, node, top, exceptions):
    if rel == ROOT_CONFTEST or node.name in exceptions or (rel, node.name) in TEST_CLASS_INPUTS:
        return True
    if rel == IB_CONFTEST and top in IB_CLASS_HOMES:
        return True
    return top == node.name and _pytest_test_class(node)


def _text_hit_lines(node, pattern):
    return {node.lineno + node.value[:m.start()].count('\n') for m in pattern.finditer(node.value)}


def _parse_script(text):
    for candidate in (text, FORMAT_FIELD.sub('_', text)):
        try:
            return ast.parse(candidate)
        except SyntaxError:
            continue
    return None


def _script_source_hits(rel, node):
    if rel == ROOT_CONFTEST or not SCRIPT_HINT.search(node.value):
        return set()
    sub = _parse_script(textwrap.dedent(node.value))
    if sub is None:
        return set()
    exceptions, found = _local_exception_classes(sub), set()
    defined = {n.name for n in ast.walk(sub) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}
    for n in ast.walk(sub):
        line = node.lineno + getattr(n, 'lineno', 1) - 1
        if isinstance(n, ast.ClassDef) and n.name not in exceptions:
            found.add((TEST_CLASS_RULE, line))
        elif isinstance(n, ast.Assign) and any(isinstance(t, ast.Attribute) for t in n.targets) and (
                isinstance(n.value, ast.Lambda) or (isinstance(n.value, ast.Name) and n.value.id in defined)):
            found.add((REPLACE_FN_RULE, line))
    return found


def _check_fake_forms(rel, tree, wt, block):
    top, receivers = _top_owners(tree), _monkeypatch_receivers(tree)
    homes = FAKE_TOOL_HOMES.get(rel, frozenset())
    bound, exceptions = _callable_bindings(tree, wt), _local_exception_classes(tree)
    found = set()
    for n in ast.walk(tree):
        in_home = top.get(id(n)) in homes
        if (isinstance(n, ast.ImportFrom) and any(a.name in GENERIC_FAKES for a in n.names) and not homes) or (
                isinstance(n, (ast.Name, ast.Attribute)) and _identifier_of(n) in GENERIC_FAKES and not in_home):
            found.add((GENERIC_FAKE_RULE, n.lineno))
        elif _literal_str(n) and not in_home:
            found |= {(GENERIC_FAKE_RULE, line) for line in _text_hit_lines(n, GENERIC_FAKE_TEXT)}
            found |= _script_source_hits(rel, n)
        elif isinstance(n, ast.ClassDef) and not _class_allowed(rel, n, top.get(id(n)), exceptions):
            found.add((TEST_CLASS_RULE, n.lineno))
        if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == 'setattr'
                and isinstance(n.func.value, ast.Name) and n.func.value.id in receivers and _replace_call_ok(n)):
            continue
        if _log_replacement(n):
            found.add((LOG_FAKE_RULE, n.lineno))
        if _replacement_bad(n.args[2], bound) and not _replace_tool_home(rel, top.get(id(n))):
            found.add((REPLACE_FN_RULE, n.lineno))
    block.extend((rule, f'{rel}:{line}') for rule, line in sorted(found, key=lambda x: (x[1], x[0])))


def _check_db_registry(rel, tree, block):
    if rel != ROOT_CONFTEST:
        return
    for stmt in tree.body:
        if not (isinstance(stmt, ast.Assign) and DB_REGISTRY_NAME in _top_assigned_names(stmt)
                and isinstance(stmt.value, ast.Dict)):
            continue
        block.extend((DB_REGISTRY_RULE, f'{rel}:{c.lineno}（{c.value}）') for v in stmt.value.values for c in ast.walk(v)
                     if _literal_str(c) and not c.value.startswith(DB_REGISTRY_PREFIX))


def _check_replace_forms(rel, tree, wt, block):
    owner, receivers, parents = _function_owner(tree), _monkeypatch_receivers(tree), _parent_map(tree)
    fn_of = {id(c): fn for fn in ast.walk(tree) if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef))
             for c in ast.walk(fn)}
    params_of = _parametrize_names(tree)
    data_fns = _data_layer_functions(wt)
    banned = {a.asname or a.name.split('.')[0] for n in ast.walk(tree) if _mock_import_bad(n) for a in n.names}
    lines = set()
    for n in ast.walk(tree):
        home = (rel, owner.get(id(n)))
        if _replace_node_bad(n, home, receivers, parents) or (
                isinstance(n, ast.Name) and n.id in banned and isinstance(n.ctx, ast.Load)):
            lines.add(n.lineno)
        if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in MONKEYPATCH_ALL_METHODS
                and isinstance(n.func.value, ast.Name)) or home in (MONKEYPATCH_GUARD_HOME, DB_PATHS_HOME):
            continue
        fn = fn_of.get(id(n))
        params = params_of.get(id(fn), set()) if fn is not None else set()
        if n.func.value.id not in receivers or not _monkeypatch_call_ok(n, parents, params, home == NUMERIC_LOADER):
            lines.add(n.lineno)
        elif n.func.attr in ('setattr', 'delattr'):
            _check_replaced_name(rel, n, home, data_fns, block)
        elif n.func.attr in ('setitem', 'delitem') and _literal_str(n.args[1]) and DB_PATH_NAME.match(n.args[1].value):
            block.append((DB_PATH_RULE, f'{rel}:{n.lineno}（{n.args[1].value}）'))
    block.extend((REPLACE_FORM_RULE, f'{rel}:{line}') for line in sorted(lines))


def _replace_node_bad(n, home, receivers, parents):
    if _mock_import_bad(n):
        return True
    if (isinstance(n, (ast.Name, ast.Attribute)) and (n.id if isinstance(n, ast.Name) else n.attr) == 'MonkeyPatch'
            and home != MONKEYPATCH_GUARD_HOME):
        return True
    return (isinstance(n, ast.Name) and n.id in receivers and isinstance(n.ctx, ast.Load)
            and home not in (MONKEYPATCH_GUARD_HOME, DB_PATHS_HOME) and not _monkeypatch_name_ok(n, parents))


def _check_injection_hits(rel, tree, block):
    parents, owner = _parent_map(tree), _function_owner(tree)
    hits_read = {(owner.get(id(n)), name) for n in ast.walk(tree)
                 if isinstance(n, ast.Assert) and (name := _hits_equals_literal(n.test))}
    for n in ast.walk(tree):
        if not (isinstance(n, ast.Call) and _call_name(n) == SHARED_FAKE_HOMES['db_connect'][1]
                and any(kw.arg in STATEMENT_INJECTIONS for kw in n.keywords)):
            continue
        bind = parents.get(id(n))
        if _raised_at_construction(bind, parents):
            continue
        name = bind.targets[0].id if (isinstance(bind, ast.Assign) and len(bind.targets) == 1
                                      and isinstance(bind.targets[0], ast.Name)) else None
        if name is None or (owner.get(id(n)), name) not in hits_read:
            block.append((INJECTION_HITS_RULE, f'{rel}:{n.lineno}'))


def _raised_at_construction(stmt, parents):
    block = parents.get(id(stmt))
    return (isinstance(stmt, ast.Expr) and isinstance(block, ast.With)
            and any(_raises_call(item.context_expr) for item in block.items))


def _hits_equals_literal(test):
    if not (isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], ast.Eq)):
        return None
    left, right = test.left, test.comparators[0]
    if not (isinstance(left, ast.Attribute) and left.attr == INJECTION_HITS and isinstance(left.value, ast.Name)):
        return None
    if not (isinstance(right, ast.Constant) and type(right.value) is int):
        return None
    return left.value.id


def _raises_call(node):
    return isinstance(node, ast.Call) and _dotted_name(node.func) == 'pytest.raises'


def _exception_class_ref(node):
    if isinstance(node, ast.Name):
        return _is_class_name(node.id.lstrip('_')) or node.id in BROAD_BUILTIN_EXCEPTIONS
    return (isinstance(node, ast.Attribute) and _is_class_name(node.attr.lstrip('_'))
            and _dotted_name(node) is not None)


def _raises_form_ok(call, parents):
    item = parents.get(id(call))
    if not (isinstance(item, ast.withitem) and item.context_expr is call and len(call.args) == 1):
        return False
    if any(kw.arg != 'match' for kw in call.keywords):
        return False
    first = call.args[0]
    parts = first.elts if isinstance(first, ast.Tuple) else [first]
    if not parts or not all(_exception_class_ref(e) for e in parts):
        return False
    broad = {(e.attr if isinstance(e, ast.Attribute) else e.id) for e in parts} & BROAD_BUILTIN_EXCEPTIONS
    return not broad or bool(call.keywords)


def _joins_conditions(node):
    if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.And):
        return True
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitAnd):
        return isinstance(node.left, ast.Compare) or isinstance(node.right, ast.Compare)
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ('all', 'any')
            and len(node.args) == 1 and isinstance(node.args[0], (ast.List, ast.Tuple)) and len(node.args[0].elts) > 1)


def _compare_place_ok(m, test, parents):
    p = parents.get(id(m))
    call = parents.get(id(p))
    checks = (
        (ast.IfExp, lambda: p.test is m),
        (ast.BoolOp, lambda: isinstance(p.op, ast.Or) and p is test),
        (ast.Subscript, lambda: p.slice is m),
        (ast.Attribute, lambda: p.attr in ('all', 'any', 'sum') and isinstance(call, ast.Call) and call.func is p),
        (ast.GeneratorExp, lambda: p.elt is m and isinstance(call, ast.Call) and _call_name(call) in ('all', 'any')
         and call.args == [p] and (call is test or (isinstance(test, ast.UnaryOp) and test.operand is call))),
    )
    if m is test or isinstance(p, (ast.comprehension, ast.Lambda)):
        return True
    return any(isinstance(p, kind) and ok() for kind, ok in checks)


def _raises_block_ok(body):
    if not (len(body) == 1 and isinstance(body[0], RAISES_BLOCK_STATEMENTS)):
        return False
    value = getattr(body[0], 'value', None)
    return not isinstance(value, (ast.Tuple, ast.List, ast.Set, ast.Dict, *COMPREHENSIONS))


def _check_assert_forms(rel, tree, block):
    parents = _parent_map(tree)
    lines = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Assert) and any(_joins_conditions(m) for m in ast.walk(n.test)):
            lines.add(n.lineno)
        if isinstance(n, ast.Assert) and any(isinstance(m, ast.Compare) and not _compare_place_ok(m, n.test, parents)
                                             for m in ast.walk(n.test)):
            lines.add(n.lineno)
        if _raises_call(n) and not _raises_form_ok(n, parents):
            lines.add(n.lineno)
        if (isinstance(n, ast.Attribute) and _dotted_name(n) == 'pytest.raises'
                and not (isinstance(parents.get(id(n)), ast.Call) and parents[id(n)].func is n)):
            lines.add(n.lineno)
        if isinstance(n, ast.ImportFrom) and n.module == 'pytest' and any(a.name == 'raises' for a in n.names):
            lines.add(n.lineno)
        if (isinstance(n, (ast.With, ast.AsyncWith)) and any(_raises_call(i.context_expr) for i in n.items)
                and not _raises_block_ok(n.body)):
            lines.add(n.lineno)
    block.extend((ASSERT_FORM_RULE, f'{rel}:{line}') for line in sorted(lines))


def _tz_missing(tz, none_names):
    return tz is None or (isinstance(tz, ast.Constant) and tz.value is None) or (
        isinstance(tz, ast.Name) and tz.id in none_names)


def _naive_now(call, none_names=frozenset()):
    f = call.func
    name = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else None
    if name == 'fromtimestamp':
        tz = call.args[1] if len(call.args) > 1 else next((kw.value for kw in call.keywords if kw.arg == 'tz'), None)
        return _tz_missing(tz, none_names)
    if name not in CLOCK_CALLS:
        return False
    if name != 'now' or not isinstance(f, ast.Attribute) or len(call.args) + len(call.keywords) != 1:
        return True
    tz = call.args[0] if call.args else call.keywords[0].value
    if call.keywords and call.keywords[0].arg != 'tz':
        return True
    return _tz_missing(tz, none_names)


def _now_literal(call):
    return (_call_name(call) in NOW_LITERAL_CALLS and bool(call.args) and _literal_str(call.args[0])
            and call.args[0].value.strip().lower() in ('now', 'today'))


def _is_fixture(fn):
    return any((_dotted_name(d.func if isinstance(d, ast.Call) else d) or '').endswith('fixture')
               for d in fn.decorator_list)


def _misc_node_rules(n):
    rules = []
    if _fraction_probe(n):
        rules.append(FRACTION_RULE)
    return rules


def _fraction_probe(n):
    if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Mod):
        return isinstance(n.right, ast.Constant) and n.right.value == 1
    if not isinstance(n, ast.Call):
        return False
    name = _call_name(n)
    if name in ('fmod', 'divmod'):
        return len(n.args) > 1 and isinstance(n.args[1], ast.Constant) and n.args[1].value == 1
    return name in ('modf', 'is_integer')


def _long_timeout(call):
    name = _dotted_name(call.func) or ''
    if name not in SUBPROCESS_WAIT_CALLS:
        return False
    if name != SUBPROCESS_RUN:
        return True
    first = call.args[0] if call.args else None
    if not (isinstance(first, ast.List) and first.elts and _dotted_name(first.elts[0]) == 'sys.executable'):
        return True
    timeout = next((kw.value for kw in call.keywords if kw.arg == 'timeout'), None)
    return not (isinstance(timeout, ast.Constant) and type(timeout.value) in (int, float)
                and timeout.value < TEST_TIMEOUT_SECONDS)


def _client_wrapper_lines(rel, tree):
    lines = []
    for fn in ast.walk(tree):
        if not (isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) and _is_fixture(fn)) or (
                (rel, fn.name) == CLIENT_FIXTURE_HOME):
            continue
        outs = [n.value for n in _own_nodes(fn) if isinstance(n, (ast.Return, ast.Yield, ast.YieldFrom))]
        if any(isinstance(v, ast.Name) and v.id == TEST_CLIENT_NAME for v in outs):
            lines.append(fn.lineno)
    return lines


def _misc_call_rules(call, home_nodes, in_freeze_home, none_names=frozenset()):
    rules = []
    if (_naive_now(call, none_names) or _now_literal(call)) and not in_freeze_home:
        rules.append(NAIVE_NOW_RULE)
    if _long_timeout(call):
        rules.append(SUBPROCESS_RULE)
    if _call_name(call) == 'test_client' and id(call) not in home_nodes:
        rules.append(CLIENT_FIXTURE_RULE)
    if isinstance(call.func, ast.Attribute) and call.func.attr in LOOP_SPAWN_ATTRS:
        rules.append(SUBPROCESS_RULE)
    return rules


def _check_test_misc_forms(rel, tree, block):
    home_nodes = {id(c) for fn in ast.walk(tree) if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef))
                  and (rel, fn.name) == CLIENT_FIXTURE_HOME for c in ast.walk(fn)}
    block.extend((CLIENT_FIXTURE_RULE, f'{rel}:{line}') for line in _client_wrapper_lines(rel, tree))
    none_names = frozenset(t.id for n in ast.walk(tree) if isinstance(n, ast.Assign)
                           and isinstance(n.value, ast.Constant) and n.value.value is None
                           for t in n.targets if isinstance(t, ast.Name))
    for n in ast.walk(tree):
        rules = _misc_node_rules(n)
        if isinstance(n, ast.Call):
            rules += _misc_call_rules(n, home_nodes, rel == NAIVE_NOW_HOME, none_names)
        block.extend((rule, f'{rel}:{n.lineno}') for rule in rules)


CHILD_MODULE_INDEX = 2


def _parametrize_values(tree):
    out = defaultdict(list)
    for n in ast.walk(tree):
        if not (isinstance(n, ast.Call) and _dotted_name(n.func) == 'pytest.mark.parametrize' and len(n.args) > 1
                and _literal_str(n.args[0]) and isinstance(n.args[1], (ast.List, ast.Tuple))):
            continue
        names = [x.strip() for x in n.args[0].value.split(',')]
        for row in n.args[1].elts:
            cells = row.elts if isinstance(row, (ast.Tuple, ast.List)) and len(names) > 1 else [row]
            for name, cell in zip(names, cells, strict=False):
                if _literal_str(cell):
                    out[name].append(cell.value)
    return out


def _check_indirect_refs(rel, tree, wt, block):
    values = _parametrize_values(tree)
    for n in ast.walk(tree):
        if not isinstance(n, ast.Call):
            continue
        first = n.args[0] if n.args else None
        if ((_dotted_name(n.func) or '') in SUBPROCESS_WAIT_CALLS and isinstance(first, ast.List)
                and len(first.elts) > 1 and _dotted_name(first.elts[0]) == 'sys.executable'
                and _literal_str(first.elts[1])):
            flag = first.elts[1].value
            if flag == '-c' and not _startup_test_file(rel):
                block.append((SUBPROCESS_RULE, f'{rel}:{n.lineno}'))
            target = first.elts[CHILD_MODULE_INDEX] if len(first.elts) > CHILD_MODULE_INDEX else None
            if flag == '-m' and _literal_str(target) and not _import_root_allowed(wt, rel, target.value):
                block.append(('T14 测试引用了应用目录以外的代码（只引用标准库、requirements.txt 里的包、app/ 与 tests/ 里的代码）', f'{rel}:{n.lineno}（{target.value}）'))
        if _call_name(n) in DYNAMIC_IMPORT_CALLS and isinstance(first, ast.Name):
            bad = [v for v in values.get(first.id, []) if not _import_root_allowed(wt, rel, v)]
            if bad:
                block.append(('T14 测试引用了应用目录以外的代码（只引用标准库、requirements.txt 里的包、app/ 与 tests/ 里的代码）', f'{rel}:{n.lineno}（{", ".join(bad)}）'))


def _check_db_path_literals(rel, tree, block):
    parents = _parent_map(tree)
    for n in ast.walk(tree):
        if not (_literal_str(n) and n.value.endswith(DB_SUFFIX)):
            continue
        parent = parents.get(id(n))
        if isinstance(parent, ast.BinOp) and isinstance(parent.op, ast.Div) and parent.right is n:
            ok = isinstance(parent.left, ast.Name) and parent.left.id == 'tmp_path' and '/' not in n.value
        else:
            ok = isinstance(parent, ast.Compare) or (
                isinstance(parent, ast.Call) and _call_name(parent) in DB_SUFFIX_CALLS and n in parent.args)
        if not ok:
            block.append(('T10 库文件路径不是 tmp_path / \'<库名>.sqlite\'（不写带目录的路径、不另起目录）',
                          f'{rel}:{n.lineno}'))


def _int_index(node):
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        node = node.operand
    return isinstance(node, ast.Constant) and type(node.value) is int


def _title_literal_list(node):
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == 'sorted' and len(node.args) == 1:
        node = node.args[0]
    return isinstance(node, ast.List) and all(
        isinstance(e, ast.JoinedStr) or (isinstance(e, ast.Constant) and isinstance(e.value, str)) for e in node.elts)


def _titles_compared(comp, parents):
    side = comp
    wrap = parents.get(id(comp))
    if isinstance(wrap, ast.Call) and isinstance(wrap.func, ast.Name) and wrap.func.id == 'sorted':
        side = wrap
    cmp = parents.get(id(side))
    if not (isinstance(cmp, ast.Compare) and len(cmp.ops) == 1 and isinstance(cmp.ops[0], ast.Eq)):
        return False
    other = cmp.comparators[0] if cmp.left is side else cmp.left
    return _title_literal_list(other)


def _capture_use_ok(n, parents, body_ok):
    if _in_assert_message(n, parents):
        return True
    parent = parents.get(id(n))
    if isinstance(parent, (ast.comprehension, ast.For)) and parent.iter is n:
        return _capture_iteration_ok(parent, parents, body_ok)
    if isinstance(parent, ast.Subscript) and parent.value is n and _int_index(parent.slice):
        outer = parents.get(id(parent))
        return (body_ok and isinstance(outer, ast.Subscript) and outer.value is parent
                and isinstance(outer.slice, ast.Constant) and outer.slice.value == BODY_INDEX)
    if isinstance(parent, ast.Compare):
        return (parent.left is n and len(parent.ops) == 1 and isinstance(parent.ops[0], ast.Eq)
                and isinstance(parent.comparators[0], ast.List) and not parent.comparators[0].elts)
    return ((isinstance(parent, ast.Call) and isinstance(parent.func, ast.Name) and parent.func.id == 'len')
            or (isinstance(parent, ast.UnaryOp) and isinstance(parent.op, ast.Not)))


def _in_assert_message(n, parents):
    node = n
    while id(node) in parents:
        parent = parents[id(node)]
        if isinstance(parent, ast.Assert):
            return parent.msg is node
        node = parent
    return False


def _capture_iteration_ok(loop, parents, body_ok):
    target = loop.target
    if not (isinstance(target, ast.Tuple) and len(target.elts) == ALERT_PAIR and isinstance(target.elts[0], ast.Name)):
        return False
    comp = parents.get(id(loop))
    if target.elts[0].id == '_':
        if not body_ok:
            return False
        scope = loop.body if isinstance(loop, ast.For) else [
            *loop.ifs, *(c for c in ast.iter_child_nodes(comp) if not isinstance(c, ast.comprehension))]
        return not any(isinstance(x, ast.Name) and x.id == '_' and isinstance(x.ctx, ast.Load)
                       for node in scope for x in ast.walk(node))
    return (isinstance(loop, ast.comprehension) and isinstance(comp, ast.ListComp) and not loop.ifs
            and len(comp.generators) == 1 and isinstance(comp.elt, ast.Name) and comp.elt.id == target.elts[0].id
            and _titles_compared(comp, parents))


def _refers_to(node, attrs, names):
    return any((isinstance(x, ast.Attribute) and x.attr in attrs) or (isinstance(x, ast.Name) and x.id in names)
               for x in ast.walk(node))


def _test_name_rest(name, entry):
    body = name[len('test_'):]
    if entry is None:
        return body
    for prefix in (entry, entry.lstrip('_')):
        if body == prefix:
            return ''
        if body.startswith(f'{prefix}_'):
            return body[len(prefix) + 1:]
    return None


def _check_test_name_prefix(rel, n, entry, block):
    if not (isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith('test_')):
        return
    rest = _test_name_rest(n.name, entry)
    if rest is None:
        block.append(('T15 测试名没以「test_被测函数名」开头', f'{rel}:{n.lineno}（{n.name}）'))
        return
    parts = [p for p in rest.split('_') if p]
    need = TEST_NAME_MIN_PARTS - 1 if entry else TEST_NAME_MIN_PARTS
    if len(parts) < need or n.name.split('_')[1].isdigit():
        block.append(('T15 测试名缺场景或预期结果, 或用编号命名（test_<被测函数>_<场景>_<预期结果>）',
                      f'{rel}:{n.lineno}（{n.name}）'))


def _check_request_client(rel, n, block):
    if (rel.startswith('tests/web/') and isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)
            and n.value.id == TEST_CLIENT_NAME and n.attr not in CLIENT_VERBS):
        block.append(('T24 测试客户端只调 get、post、put、delete、patch、head', f'{rel}:{n.lineno}'))
    if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in HTTP_VERBS):
        return
    first = n.args[0] if n.args else None
    literal = first.value if _literal_str(first) else (
        first.values[0].value if isinstance(first, ast.JoinedStr) and first.values and _literal_str(first.values[0])
        else '')
    receiver = n.func.value
    name = receiver.id if isinstance(receiver, ast.Name) else ''
    if name != TEST_CLIENT_NAME and (literal.startswith('/') or CLIENT_WORD in name):
        block.append(('T24 请求不是经 flask_client 夹具发的（测试函数收 tests/conftest.py 的 flask_client 夹具, '
                      '请求写 flask_client.<方法>(...)）',
                      f'{rel}:{n.lineno}'))


def _is_request(node, helpers=frozenset()):
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in helpers:
        return True
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in CLIENT_VERBS
            and isinstance(node.func.value, ast.Name) and node.func.value.id == TEST_CLIENT_NAME)


def _request_helpers(tree):
    helpers = set()
    for _ in range(PATH_TAIL_DEPTH):
        before = len(helpers)
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            bound = {t.id for n in _own_nodes(fn) if isinstance(n, ast.Assign) and _is_request(n.value, helpers)
                     for t in n.targets if isinstance(t, ast.Name)}
            rets = [r.value for r in _own_nodes(fn) if isinstance(r, ast.Return) and r.value is not None]
            if rets and all(_is_request(v, helpers) or (isinstance(v, ast.Name) and v.id in bound) for v in rets):
                helpers.add(fn.name)
        if len(helpers) == before:
            break
    return frozenset(helpers)


def _whole_compare_operand(node, parents):
    cur = node
    while True:
        parent = parents.get(id(cur))
        call = parents.get(id(parent))
        if (isinstance(parent, ast.Call) and cur in parent.args) or isinstance(parent, ast.BinOp):
            cur = parent
        elif isinstance(parent, ast.Attribute) and isinstance(call, ast.Call) and call.func is parent:
            cur = call
        else:
            return isinstance(parent, ast.Compare) and all(isinstance(op, (ast.Eq, ast.NotEq)) for op in parent.ops)


def _response_use_ok(n, parents, byte_file):
    attr = parents.get(id(n))
    if not (isinstance(attr, ast.Attribute) and attr.value is n):
        return isinstance(attr, ast.Return) or (isinstance(n, ast.Call) and isinstance(attr, (ast.Expr, ast.Assign)))
    if attr.attr in BODY_ATTRS:
        target = parents.get(id(attr)) if attr.attr == 'get_data' else attr
        return byte_file and _whole_compare_operand(target, parents)
    return attr.attr in RESPONSE_ATTRS


def _payload_climb(node, parents):
    while True:
        parent = parents.get(id(node))
        call = parents.get(id(parent))
        if isinstance(parent, ast.Subscript) and parent.value is node:
            node = parent
        elif (isinstance(parent, ast.Attribute) and parent.value is node and parent.attr in JSON_METHODS
              and isinstance(call, ast.Call) and call.func is parent):
            node = call
        else:
            return node


class _PayloadTrace:

    def __init__(self, tree, parents, shared):
        self.parents = parents
        self.shared_names, self.shared_modules = shared
        self.funcs = {}
        self.classes = {}
        for n in ast.walk(tree):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.funcs.setdefault(n.name, n)
            elif isinstance(n, ast.ClassDef):
                init = next((b for b in n.body if isinstance(b, ast.FunctionDef) and b.name == '__init__'), None)
                if init is not None:
                    self.classes[n.name] = init
        self.params, self.field_params = defaultdict(set), defaultdict(set)
        self.lines = set()

    def _callee(self, call):
        f = call.func
        if isinstance(f, ast.Name) and f.id in self.classes:
            return self.classes[f.id], 1
        if isinstance(f, ast.Name) and f.id in self.funcs:
            return self.funcs[f.id], 0
        if isinstance(f, ast.Attribute) and f.attr in self.funcs:
            return self.funcs[f.attr], 1
        return None, 0

    def _passed(self, node, call, keyword, *, field=False):
        f = call.func
        if isinstance(f, ast.Name) and (f.id in JSON_OK_CALLS or f.id in self.shared_names):
            return True
        if isinstance(f, ast.Attribute) and _root_name(f) in self.shared_modules:
            return True
        fn, offset = self._callee(call)
        if fn is None:
            return False
        args = [a.arg for a in fn.args.posonlyargs + fn.args.args + fn.args.kwonlyargs]
        name = keyword.arg if keyword is not None else (
            args[call.args.index(node) + offset] if call.args.index(node) + offset < len(args) else None)
        if name is not None:
            (self.field_params if field else self.params)[id(fn)].add(name)
        return True

    def _as_argument(self, node):
        parent = self.parents.get(id(node))
        return isinstance(parent, (ast.Call, ast.keyword)) and getattr(parent, 'func', None) is not node

    def _field_ok(self, node, parent, fields):
        if isinstance(parent, (ast.keyword, ast.Call)):
            call = self.parents.get(id(parent)) if isinstance(parent, ast.keyword) else parent
            return not (isinstance(call, ast.Call) and (isinstance(parent, ast.keyword) or node in call.args)) or (
                self._passed(node, call, parent if isinstance(parent, ast.keyword) else None, field=True))
        if isinstance(parent, ast.FormattedValue):
            return self._as_argument(self.parents.get(id(parent)))
        if isinstance(parent, ast.BinOp) and isinstance(parent.op, ast.Mod):
            return self._as_argument(parent)
        targets = parent.targets if isinstance(parent, ast.Assign) else [parent.target] if isinstance(
            parent, (ast.AnnAssign, ast.For, ast.AsyncFor, ast.comprehension)) else []
        fields.update(m.id for t in targets for m in ast.walk(t) if isinstance(m, ast.Name))
        return True

    def _parent_ok(self, node, parent, derived, fields):
        if isinstance(parent, (ast.keyword, ast.Call)):
            call = self.parents.get(id(parent)) if isinstance(parent, ast.keyword) else parent
            return isinstance(call, ast.Call) and (isinstance(parent, ast.keyword) or node in call.args) and (
                self._passed(node, call, parent if isinstance(parent, ast.keyword) else None))
        if isinstance(parent, (ast.Assign, ast.AnnAssign)) and parent.value is node:
            targets = parent.targets if isinstance(parent, ast.Assign) else [parent.target]
            derived.update(m.id for t in targets for m in ast.walk(t) if isinstance(m, ast.Name))
            return True
        if isinstance(parent, (ast.For, ast.AsyncFor, ast.comprehension)) and parent.iter is node:
            fields.update(m.id for m in ast.walk(parent.target) if isinstance(m, ast.Name))
            return True
        if isinstance(parent, ast.Attribute):
            return parent.value is node and not parent.attr.startswith('__')
        if isinstance(parent, ast.BinOp):
            other = parent.right if parent.left is node else parent.left
            return not (isinstance(parent.op, ast.Mod) or isinstance(other, ast.JoinedStr) or _literal_str(other))
        return isinstance(parent, PAYLOAD_OK_PARENTS)

    def use(self, node, derived, fields):
        top = _payload_climb(node, self.parents)
        if top is not node or (isinstance(node, ast.Name) and node.id in fields):
            if not self._field_ok(top, self.parents.get(id(top)), fields):
                self.lines.add(top.lineno)
            return
        parent = self.parents.get(id(node))
        while isinstance(parent, PAYLOAD_CONTAINERS) or (isinstance(parent, ast.Dict) and node in parent.values):
            node, parent = parent, self.parents.get(id(parent))
        if not self._parent_ok(node, parent, derived, fields):
            self.lines.add(node.lineno)

    def run(self, seeds):
        for _ in range(PATH_TAIL_DEPTH):
            before = sum(len(v) for v in self.params.values()) + sum(len(v) for v in self.field_params.values())
            for fn in self.funcs.values():
                calls, names = seeds.get(id(fn), ([], set()))
                derived, fields = set(names) | self.params[id(fn)], set(self.field_params[id(fn)])
                for call in calls:
                    self.use(call, derived, fields)
                for _ in range(PATH_TAIL_DEPTH):
                    size = len(derived) + len(fields)
                    for n in _own_nodes(fn):
                        if isinstance(n, ast.Name) and n.id in derived | fields and isinstance(n.ctx, ast.Load):
                            self.use(n, derived, fields)
                    if len(derived) + len(fields) == size:
                        break
            if sum(len(v) for v in self.params.values()) + sum(len(v) for v in self.field_params.values()) == before:
                break


def _shared_callables(tree, wt):
    names, modules = set(), set()
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and n.module and (
                n.module.split('.')[0] in (CONFTEST_STEM, TESTS_ROOT) or _is_app_module(wt, n.module)):
            names |= {a.asname or a.name for a in n.names}
        elif isinstance(n, ast.Import):
            modules |= {a.asname or a.name.split('.')[0] for a in n.names
                        if a.name.split('.')[0] in (CONFTEST_STEM, TESTS_ROOT) or _is_app_module(wt, a.name)}
    return frozenset(names), frozenset(modules)


def _check_response_reads(rel, tree, block, wt):
    parents = _parent_map(tree)
    byte_file = rel in BODY_BYTES_FILES
    helpers = _request_helpers(tree)
    lines, seeds = set(), {}
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        responses = {t.id for n in _own_nodes(fn) if isinstance(n, ast.Assign) and _is_request(n.value, helpers)
                     for t in n.targets if isinstance(t, ast.Name)}
        uses = [n for n in _own_nodes(fn)
                if (isinstance(n, ast.Name) and n.id in responses and isinstance(n.ctx, ast.Load))
                or _is_request(n, helpers)]
        json_calls = [parents[id(parents[id(n)])] for n in uses
                      if isinstance(parents.get(id(n)), ast.Attribute) and parents[id(n)].attr == 'get_json'
                      and isinstance(parents.get(id(parents[id(n)])), ast.Call)]
        seeds[id(fn)] = (json_calls, set())
        lines |= {n.lineno for n in uses if not (_response_use_ok(n, parents, byte_file) or (
            isinstance(parents.get(id(n)), ast.Attribute) and parents[id(n)].attr == 'get_json'))}
    trace = _PayloadTrace(tree, parents, _shared_callables(tree, wt))
    trace.run(seeds)
    lines |= trace.lines
    block.extend((RESPONSE_READ_RULE, f'{rel}:{line}') for line in sorted(lines))


def _check_page_markup(rel, tree, block):
    for n in ast.walk(tree):
        if (isinstance(n, ast.Constant) and isinstance(n.value, str)
                and HTML_MARKUP.search(QUALNAME_MARKER.sub('', n.value))):
            block.append(('T23 网页测试里写了页面标签文字（改断言返回字段或传给模板的参数, 业务数值只比对数值本身; '
                          '告警标题里调用位置的 Python 限定名标记 <locals>、<module>、<lambda> 等不算; '
                          '纯呈现归主线页面验收; 见 packs/python-web/rules/frontend-standards.md 的 页面测试范围）',
                          f'{rel}:{n.lineno}'))
        if isinstance(n, ast.Assert):
            for c in ast.walk(n):
                tokens = c.value.split() if isinstance(c, ast.Constant) and isinstance(c.value, str) else []
                if tokens and all(t in COMPONENT_CLASSES for t in tokens) and any('-' in t for t in tokens):
                    block.append(('T23 断言落在样式类名上', f'{rel}:{c.lineno}'))


def _imported_app_objects(tree, wt):
    names = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and n.module and _is_app_module(wt, n.module):
            names |= {a.asname or a.name for a in n.names if not _is_app_module(wt, f'{n.module}.{a.name}')}
    return names


def check_test_rules(rel, tree, wt, title_names, block):
    mods, app_mods, const_names = _imported_app_modules(tree, wt)
    fixture_modules = set(_conftest_module_loaders(wt)) & {a.arg for a in ast.walk(tree) if isinstance(a, ast.arg)}
    mods |= fixture_modules
    objects = _imported_app_objects(tree, wt)
    entry = _declared_test_entry(rel)
    roots = _project_root_dirs(wt)
    _check_fixture_scopes(rel, tree, block)
    _check_mark_forms(rel, tree, block)
    _check_expected_from_constants(rel, tree, app_mods | fixture_modules, const_names, title_names, block, objects)
    _check_constant_print_probes(rel, tree, wt, block)
    _check_alert_capture(rel, tree, block)
    _check_replace_forms(rel, tree, wt, block)
    _check_injection_hits(rel, tree, block)
    _check_fake_forms(rel, tree, wt, block)
    _check_assert_forms(rel, tree, block)
    _check_test_misc_forms(rel, tree, block)
    _check_indirect_refs(rel, tree, wt, block)
    _check_db_path_literals(rel, tree, block)
    _check_db_registry(rel, tree, block)
    _check_test_clock_forms(rel, tree, block)
    _check_test_db_forms(rel, tree, wt, block)
    if rel.startswith('tests/web/') and os.path.basename(rel).startswith('test_'):
        _check_page_markup(rel, tree, block)
        _check_response_reads(rel, tree, block, wt)
    check_alias_state_writes(rel, tree, mods, block)
    for n in ast.walk(tree):
        _check_outside_app_refs(rel, n, roots, block, wt)
        _check_global_state_writes(rel, n, mods, block, objects)
        _check_skip_marks(rel, n, block)
        _check_test_name_prefix(rel, n, entry, block)
        _check_request_client(rel, n, block)


def _exception_constants(tree):
    out = {}
    for n in tree.body:
        if (isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name)
                and n.targets[0].id.isupper()):
            out[n.targets[0].id] = list(n.value.elts) if isinstance(n.value, ast.Tuple) else [n.value]
    return out


def _is_class_name(name):
    return name[:1].isupper() and not name.isupper()


def _exception_names(node, consts, seen=frozenset()):
    names = set()
    for raw in node.elts if isinstance(node, ast.Tuple) else [node]:
        part = raw.value if isinstance(raw, ast.Starred) else raw
        if isinstance(part, ast.Attribute) and _is_class_name(part.attr):
            names.add(part.attr)
        elif isinstance(part, ast.Name) and part.id in consts and part.id not in seen:
            sub = _exception_names(ast.Tuple(elts=consts[part.id], ctx=ast.Load()), consts, seen | {part.id})
            if sub is None:
                return None
            names |= sub
        elif isinstance(part, ast.Name) and _is_class_name(part.id):
            names.add(part.id)
        else:
            return None
    return names


def _is_basic_config(node):
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'basicConfig'
            and isinstance(node.func.value, ast.Name) and node.func.value.id == 'logging')


def _top_function(tree, name):
    return next((n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name),
                None)


def _imports_log_format(tree):
    return any(isinstance(n, ast.ImportFrom) and n.module == 'constants' and n.level == 0
               and any(a.name == LOG_FORMAT_NAME and a.asname is None for a in n.names) for n in tree.body)


def _log_config_ok(call, tree):
    kws = {kw.arg: kw.value for kw in call.keywords}
    fmt = kws.get('format')
    return (not call.args and len(call.keywords) == len(kws) and kws.keys() == {'level', 'format'}
            and _dotted_name(kws['level']) == 'logging.INFO' and isinstance(fmt, ast.Name)
            and fmt.id == LOG_FORMAT_NAME and _imports_log_format(tree))


def _check_log_config(rel, tree, block):
    cli = _top_function(tree, ENTRY_FUNC) if _main_block(tree) is not None else None
    first = cli.body[0] if cli is not None and cli.body else None
    home = first.value if isinstance(first, ast.Expr) and _is_basic_config(first.value) else None
    for n in ast.walk(tree):
        if _is_basic_config(n) and not (n is home and _log_config_ok(n, tree)):
            block.append((LOG_CONFIG_RULE, f'{rel}:{n.lineno}'))


def _check_log_format(rel, tree, block):
    home = None
    if rel == LOG_FORMAT_HOME:
        home = next((n.value for n in tree.body if isinstance(n, ast.Assign) and len(n.targets) == 1
                     and isinstance(n.targets[0], ast.Name) and n.targets[0].id == LOG_FORMAT_NAME), None)
        if not (isinstance(home, ast.Constant) and home.value == LOG_FORMAT_TEXT):
            block.append((LOG_FORMAT_RULE, f'{rel}:{getattr(home, "lineno", 1)}（{LOG_FORMAT_NAME}）'))
    for n in ast.walk(tree):
        if (isinstance(n, ast.Constant) and isinstance(n.value, str) and n is not home
                and LOG_RECORD_FIELD.search(n.value)):
            block.append((LOG_FORMAT_RULE, f'{rel}:{n.lineno}'))


def _is_call_to(node, name):
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == name


def _assigns_call(stmt, target, func):
    return (isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name)
            and stmt.targets[0].id == target and isinstance(stmt.value, ast.Call)
            and _dotted_name(stmt.value.func) == func)


def _parser_block_ok(stmts):
    if not stmts:
        return True
    last = stmts[-1]
    return (len(stmts) >= SAMPLE_PAIR_ARGS and _assigns_call(stmts[0], 'parser', 'argparse.ArgumentParser')
            and _assigns_call(last, 'args', 'parser.parse_args') and not last.value.args and not last.value.keywords
            and all(isinstance(s, ast.Expr) and isinstance(s.value, ast.Call)
                    and _dotted_name(s.value.func) == 'parser.add_argument' for s in stmts[1:-1]))


def _entry_arg_ok(node):
    return isinstance(node, ast.Name) or (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                                          and node.value.id == 'args')


def _entry_run_ok(stmt, tree):
    call = stmt.value if isinstance(stmt, ast.Expr) else None
    if not (isinstance(call, ast.Call) and _dotted_name(call.func) == 'sys.exit' and len(call.args) == 1
            and not call.keywords):
        return False
    run = call.args[0]
    is_async = isinstance(run, ast.Call) and _dotted_name(run.func) == 'asyncio.run'
    if is_async:
        if len(run.args) != 1 or run.keywords:
            return False
        run = run.args[0]
    main = _top_function(tree, MAIN_FUNC)
    return (_is_call_to(run, MAIN_FUNC) and main is not None and isinstance(main, ast.AsyncFunctionDef) == is_async
            and all(kw.arg is not None for kw in run.keywords)
            and all(_entry_arg_ok(a) for a in [*run.args, *(kw.value for kw in run.keywords)]))


def _no_params(args):
    return not (args.posonlyargs or args.args or args.vararg or args.kwonlyargs or args.kwarg)


def _check_entry_form(rel, tree, block):
    main_block = _main_block(tree)
    cli = _top_function(tree, ENTRY_FUNC) if main_block is not None else None
    inside = {id(c) for c in ast.walk(cli)} if cli is not None else set()
    lenient = any(isinstance(n, ast.Call) and _dotted_name(n.func) == 'parser.parse_known_args' for n in ast.walk(tree))
    rule = ENTRY_LENIENT_RULE if lenient else ENTRY_SHAPE_RULE
    block.extend((rule, f'{rel}:{n.lineno}') for n in ast.walk(tree)
                 if isinstance(n, ast.Name) and n.id == 'argparse' and id(n) not in inside)
    if main_block is None:
        return
    body = main_block.body
    if not (len(body) == 1 and isinstance(body[0], ast.Expr) and _is_call_to(body[0].value, ENTRY_FUNC)
            and not body[0].value.args and not body[0].value.keywords and not main_block.orelse):
        block.append((ENTRY_SHAPE_RULE, f'{rel}:{main_block.lineno}'))
    if not (isinstance(cli, ast.FunctionDef) and not cli.decorator_list and _no_params(cli.args)
            and len(cli.body) >= SAMPLE_PAIR_ARGS and isinstance(cli.body[0], ast.Expr)
            and _is_basic_config(cli.body[0].value) and _parser_block_ok(cli.body[1:-1])
            and _entry_run_ok(cli.body[-1], tree)):
        block.append((rule, f'{rel}:{getattr(cli, "lineno", main_block.lineno)}（{ENTRY_FUNC}）'))


def _external_command_bad(n):
    if isinstance(n, ast.ImportFrom):
        return n.module == 'os' and any(a.name.startswith(OS_SPAWN_PREFIXES) for a in n.names)
    if not isinstance(n, ast.Call):
        return False
    name = _dotted_name(n.func) or ''
    if name == 'subprocess.run':
        return (not n.args or not isinstance(n.args[0], ast.List)
                or any(kw.arg in (None, 'shell', 'args') for kw in n.keywords))
    return ((name.startswith('os.') and name[len('os.'):].startswith(OS_SPAWN_PREFIXES))
            or (isinstance(n.func, ast.Attribute) and n.func.attr in LOOP_SPAWN_ATTRS))


def _check_external_commands(rel, tree, block):
    block.extend((COMMAND_RULE, f'{rel}:{n.lineno}') for n in ast.walk(tree) if _external_command_bad(n))


def _env_get_ok(node, parents):
    method, call = parents.get(id(node)), parents.get(id(parents.get(id(node))))
    return (isinstance(call, ast.Call) and call.func is method and _dotted_name(method) == ENV_GET
            and len(call.args) == ENV_GET_ARGC and not call.keywords and _literal_str(call.args[0]))


def _check_config_reads(rel, tree, block):
    home, parents = rel == CONFIG_HOME, _parent_map(tree)
    lines = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and type(n.value) in (int, str):
            if not home and (n.value == ENV_FILE_NAME or n.value in CONFIG_DEFAULTS):
                lines.add(n.lineno)
        elif home and isinstance(n, ast.Attribute) and _dotted_name(n) == 'os.environ' and not _env_get_ok(n, parents):
            lines.add(n.lineno)
    block.extend((CONFIG_RULE, f'{rel}:{line}') for line in sorted(lines))


def _names_db_path(node):
    name = node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else None
    return name is not None and DB_PATH_NAME.match(name) is not None


def _top_assigned_names(stmt):
    targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target] if isinstance(stmt, ast.AnnAssign) else []
    return [n.id for t in targets for n in ast.walk(t) if isinstance(n, ast.Name)]


def _location_node_bad(n, db_home, config_home):
    if isinstance(n, ast.Constant) and isinstance(n.value, str):
        return SERVER_PATH_MARK in n.value or (not db_home and SQLITE_FILE_NAME.match(n.value) is not None)
    if isinstance(n, ast.Call) and _dotted_name(n.func) == 'os.path.join':
        return not config_home and any(_literal_str(a) and a.value == DATA_DIR_SEGMENT for a in n.args)
    if isinstance(n, ast.ImportFrom):
        return not db_home and any(DB_PATH_NAME.match(a.name) for a in n.names)
    if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
        return any(d is not None and _names_db_path(d) for d in [*n.args.defaults, *n.args.kw_defaults])
    return False


def _check_data_locations(rel, tree, block):
    db_home, config_home = rel == DATA_LAYER_HOME, rel == CONFIG_HOME
    lines = {n.lineno for n in ast.walk(tree) if _location_node_bad(n, db_home, config_home)}
    for stmt in tree.body:
        names = _top_assigned_names(stmt)
        if ((not config_home and any(ROOT_NAME.match(name) for name in names))
                or (not db_home and any(DB_PATH_NAME.match(name) for name in names))):
            lines.add(stmt.lineno)
    block.extend((LOCATION_RULE, f'{rel}:{line}') for line in sorted(lines))


def _path_operand(node):
    node = node.value if isinstance(node, ast.FormattedValue) else node
    name = node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else None
    return name is not None and PATH_NAME.search(name) is not None


def _slash_join(parts):
    return (any(isinstance(p, ast.Constant) and isinstance(p.value, str) and '/' in p.value for p in parts)
            and any(_path_operand(p) for p in parts))


def _single_arg_call(call, func, arg):
    return (isinstance(call, ast.Call) and _dotted_name(call.func) == func and len(call.args) == 1
            and call.args[0] is arg and not call.keywords)


def _check_path_forms(rel, tree, block):
    parents = _parent_map(tree)
    lines = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Name) and n.id == MODULE_FILE_ATTR:
            inner = parents.get(id(n))
            if not (_single_arg_call(inner, 'os.path.abspath', n)
                    and _single_arg_call(parents.get(id(inner)), 'os.path.dirname', inner)):
                lines.add(n.lineno)
        elif ((isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add) and _slash_join([n.left, n.right]))
              or (isinstance(n, ast.JoinedStr) and _slash_join(n.values))):
            lines.add(n.lineno)
    block.extend((PATH_FORM_RULE, f'{rel}:{line}') for line in sorted(lines))


def _tz_import_lines(tree):
    lines = set()
    for n in ast.walk(tree):
        if ((isinstance(n, ast.Import) and any(a.name.split('.')[0] in TZ_LIBRARIES for a in n.names))
                or (isinstance(n, ast.ImportFrom) and n.module and not n.level and (
                    n.module.split('.')[0] in TZ_LIBRARIES
                    or (n.module == 'datetime' and any(a.name in DATETIME_TZ_NAMES for a in n.names))))
                or (isinstance(n, ast.Attribute) and _dotted_name(n) in DATETIME_TZ_ATTRS)):
            lines.add(n.lineno)
    return lines


def _tz_text_bad(node, parents, broker_text_ok):
    if not (isinstance(node, ast.Constant) and isinstance(node.value, str) and TZ_NAME_TEXT.search(node.value)):
        return False
    if node.value == BROKER_TIME_FORMAT:
        call = parents.get(id(node))
        return not (isinstance(call, ast.Call) and _call_name(call) == 'strftime' and len(call.args) == 1
                    and call.args[0] is node and not call.keywords)
    return not (broker_text_ok and BROKER_TIME_TEXT.match(node.value))


def _system_clock_call(call):
    name = _call_name(call)
    if name == 'fromtimestamp':
        tz = call.args[1] if len(call.args) > 1 else next((kw.value for kw in call.keywords if kw.arg == 'tz'), None)
        return _tz_missing(tz, frozenset())
    if name == 'astimezone':
        return not call.args and not call.keywords
    return name in CLOCK_CALLS or _dotted_name(call.func) in SYSTEM_TIME_CALLS or _now_literal(call)


def _check_clock_forms(rel, tree, block):
    if rel == CLOCK_HOME:
        return
    parents = _parent_map(tree)
    lines = _tz_import_lines(tree)
    lines |= {n.lineno for n in ast.walk(tree)
              if (isinstance(n, ast.Call) and _system_clock_call(n)) or _tz_text_bad(n, parents, False)}
    block.extend((CLOCK_RULE, f'{rel}:{line}') for line in sorted(lines))


def _tx_node_bad(n):
    if isinstance(n, ast.Call):
        return (isinstance(n.func, ast.Attribute) and n.func.attr in TX_METHODS) or any(
            kw.arg in TX_ATTRS for kw in n.keywords)
    if isinstance(n, ast.Attribute):
        return n.attr in TX_ATTRS
    if isinstance(n, ast.Constant) and isinstance(n.value, str):
        return TX_SQL.match(n.value) is not None
    if isinstance(n, ast.withitem):
        target = n.context_expr
        name = target.id if isinstance(target, ast.Name) else target.attr if isinstance(target, ast.Attribute) else ''
        return CONN_NAME.match(name) is not None
    return False


def _check_tx_forms(rel, tree, block):
    if rel.split('/')[0] != 'app' or rel in TX_HOMES:
        return
    lines = {getattr(n, 'lineno', None) or n.context_expr.lineno for n in ast.walk(tree) if _tx_node_bad(n)}
    block.extend((TX_RULE, f'{rel}:{line}') for line in sorted(lines))


@functools.cache
def _write_module_file(wt, dotted):
    parts = dotted.split('.')
    for base in (os.path.join(wt, 'app'), wt):
        for cand in (os.path.join(base, *parts) + '.py', os.path.join(base, *parts, '__init__.py')):
            if os.path.isfile(cand):
                return cand
    return None


@functools.cache
def _write_scope(path):
    tree, _ = parse(path)
    if tree is None:
        return {}, {}, {}
    funcs = {n.name: n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    consts = {}
    for n in tree.body:
        if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
            text = _static_text(n.value, consts)
            if text:
                consts[n.targets[0].id] = text
    return funcs, consts, _module_bindings(tree)


def _walk_no_defs(node):
    stack = [node]
    while stack:
        n = stack.pop()
        yield n
        stack.extend(c for c in ast.iter_child_nodes(n)
                     if not isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)))


def _is_write_tx_with(node):
    return isinstance(node, (ast.With, ast.AsyncWith)) and any(
        isinstance(i.context_expr, ast.Call) and _call_name(i.context_expr) == 'write_transaction' for i in node.items)


def _conn_like(node):
    return isinstance(node, ast.Name) and CONN_NAME.match(node.id) is not None


def _touches_conn(call):
    receiver = call.func.value if isinstance(call.func, ast.Attribute) else None
    return _conn_like(receiver) or any(_conn_like(a) for a in call.args) or any(
        _conn_like(kw.value) for kw in call.keywords)


class _WritePaths:

    def __init__(self, path, wt, memo):
        self.path, self.wt, self.memo = path, wt, memo
        self.funcs, self.consts, self.modules = _write_scope(path)

    def _resolve(self, call):
        f = call.func
        if isinstance(f, ast.Name) and f.id in self.funcs:
            return self.path, self.funcs[f.id]
        dotted = _dotted_name(f)
        if not dotted:
            return None
        head, _, rest = dotted.partition('.')
        if head not in self.modules:
            return None
        module, _, name = '.'.join(x for x in (self.modules[head], rest) if x).rpartition('.')
        target = _write_module_file(self.wt, module) if module else None
        fn = _write_scope(target)[0].get(name) if target else None
        return (target, fn) if fn is not None else None

    def call_writes(self, call, nonempty=frozenset()):
        if isinstance(call.func, ast.Attribute) and call.func.attr in SQL_RUN_METHODS and call.args:
            text = _static_text(call.args[0], self.consts)
            return not text or WRITE_SQL.match(text) is not None
        target = self._resolve(call)
        if target is not None:
            callee_nonempty = _callee_nonempty(call, target[1], nonempty)
            return _function_always_writes(target[0], target[1], self.wt, self.memo, callee_nonempty)
        return _call_name(call) not in READ_ONLY_CALLS and _touches_conn(call)

    def writes(self, node, nonempty=frozenset()):
        return any(isinstance(n, ast.Call) and self.call_writes(n, nonempty) for n in _walk_no_defs(node))

    def seq(self, stmts, states, nonempty, loop):
        bad = False
        for st in stmts:
            if not states:
                break
            states, b = self.stmt(st, states, nonempty, loop)
            bad = bad or b
            nonempty = _nonempty_after(st, nonempty)
        return states, bad

    def _loop(self, st, states, nonempty, loop):
        head_node = st.iter if isinstance(st, (ast.For, ast.AsyncFor)) else st.test
        head = WROTE if self.writes(head_node, nonempty) else states
        exits = []
        body, _ = self.seq(st.body, head, nonempty, exits)
        exits_first = frozenset().union(*exits) if exits else frozenset()
        exits.clear()
        body, bad = self.seq(st.body, head | body | exits_first, nonempty, exits)
        jumped = frozenset().union(*exits) if exits else frozenset()
        forever = isinstance(st, ast.While) and isinstance(st.test, ast.Constant) and st.test.value is True
        skipped = isinstance(st, (ast.For, ast.AsyncFor)) and isinstance(st.iter, ast.Name) and st.iter.id in nonempty
        out = jumped | (frozenset() if forever else body | (frozenset() if skipped else head))
        if st.orelse:
            out, b = self.seq(st.orelse, out, nonempty, loop)
            bad = bad or b
        return out, bad

    def _jump(self, st, states, nonempty, loop):
        if isinstance(st, ast.Raise):
            return frozenset(), False
        if isinstance(st, ast.Return):
            return frozenset(), False in states and not self.writes(st, nonempty)
        if loop is not None:
            loop.append(states)
            return frozenset(), False
        return frozenset(), False in states

    def _branches(self, bodies, head, nonempty, loop):
        out, bad = frozenset(), False
        for body in bodies:
            x, b = self.seq(body, head, nonempty, loop)
            out, bad = out | x, bad or b
        return out, bad

    def _try(self, st, states, nonempty, loop):
        body, bad = self.seq(st.body, states, nonempty, loop)
        out, b = self.seq(st.orelse, body, nonempty, loop)
        x, b2 = self._branches([h.body for h in st.handlers], states | body, nonempty, loop)
        out, bad = out | x, bad or b or b2
        if st.finalbody:
            out, b = self.seq(st.finalbody, out, nonempty, loop)
            bad = bad or b
        return out, bad

    def _if(self, st, states, nonempty, loop):
        head = WROTE if self.writes(st.test, nonempty) else states
        body_out, body_bad = self.seq(st.body, head, nonempty | _truthy_names(st.test), loop)
        else_out, else_bad = self.seq(st.orelse, head, nonempty, loop)
        return body_out | else_out, body_bad or else_bad

    def _with(self, st, states, nonempty, loop):
        head = WROTE if any(self.writes(i.context_expr, nonempty) for i in st.items) else states
        return self.seq(st.body, head, nonempty, loop)

    def _match(self, st, states, nonempty, loop):
        out, bad = self._branches([c.body for c in st.cases], states, nonempty, loop)
        return out | states, bad

    def stmt(self, st, states, nonempty, loop):
        if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            return states, False
        if isinstance(st, (ast.Raise, *EXIT_JUMPS)):
            return self._jump(st, states, nonempty, loop)
        handlers = ((ast.If, self._if), ((ast.For, ast.AsyncFor, ast.While), self._loop),
                    ((ast.With, ast.AsyncWith), self._with), (TRY_NODES, self._try), (ast.Match, self._match))
        handler = next((h for kinds, h in handlers if isinstance(st, kinds)), None)
        if handler is not None:
            return handler(st, states, nonempty, loop)
        return (WROTE if self.writes(st, nonempty) else states), False

    def _reads(self, node, derived):
        return any((isinstance(n, ast.Call) and _touches_conn(n)) or (isinstance(n, ast.Name) and n.id in derived)
                   for n in _walk_no_defs(node))

    def _guard_ok(self, stmts, derived, guarded):
        for st in stmts:
            if isinstance(st, EXIT_JUMPS):
                if not guarded:
                    return False
            elif isinstance(st, ast.If):
                g = guarded or self._reads(st.test, derived)
                if not (self._guard_ok(st.body, derived, g) and self._guard_ok(st.orelse, derived, g)):
                    return False
            elif isinstance(st, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                if st.value is not None and self._reads(st.value, derived):
                    targets = st.targets if isinstance(st, ast.Assign) else [st.target]
                    derived.update(n.id for t in targets for n in ast.walk(t) if isinstance(n, ast.Name))
            elif not isinstance(st, (ast.Expr, ast.Import, ast.ImportFrom, ast.Pass, ast.Raise)):
                inner = [c for c in ast.iter_child_nodes(st) if isinstance(c, ast.stmt)]
                if any(isinstance(n, EXIT_JUMPS) for c in inner for n in _walk_no_defs(c)) and not guarded:
                    return False
        return True

    def block_bad(self, body, nonempty):
        cur_nonempty = nonempty
        start = len(body)
        for i, st in enumerate(body):
            if self.writes(st, cur_nonempty):
                start = i
                break
            cur_nonempty = _nonempty_after(st, cur_nonempty)
        if not self._guard_ok(body[:start], set(), False):
            return True
        out, bad = self.seq(body[start:], UNWRITTEN, cur_nonempty, None)
        return bad or False in out


def _callee_nonempty(call, fn, nonempty):
    if not nonempty:
        return frozenset()
    passed = set()
    positional = list(fn.args.posonlyargs) + list(fn.args.args)
    for param, arg in zip(positional, call.args, strict=False):
        if isinstance(arg, ast.Name) and arg.id in nonempty:
            passed.add(param.arg)
    for kw in call.keywords:
        if kw.arg is not None and isinstance(kw.value, ast.Name) and kw.value.id in nonempty:
            passed.add(kw.arg)
    return frozenset(passed)


def _function_always_writes(path, fn, wt, memo, nonempty=frozenset()):
    key = (path, fn.name, fn.lineno, nonempty)
    if key in memo:
        return memo[key] is True
    memo[key] = None
    paths = _WritePaths(path, wt, memo)
    out, bad = paths.seq(fn.body, UNWRITTEN, nonempty, None)
    memo[key] = not bad and False not in out
    return memo[key]


def _nonempty_after(st, names):
    if (isinstance(st, ast.If) and not st.orelse and st.body and isinstance(st.body[-1], (*EXIT_JUMPS, ast.Raise))
            and isinstance(st.test, ast.UnaryOp) and isinstance(st.test.op, ast.Not)
            and isinstance(st.test.operand, ast.Name)):
        return names | {st.test.operand.id}
    assigned = {n.id for n in ast.walk(st) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
    return names - assigned


def _truthy_names(test):
    if isinstance(test, ast.Name):
        return {test.id}
    if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.And):
        return {v.id for v in test.values if isinstance(v, ast.Name)}
    return set()


def _write_tx_visit(stmts, names, paths, found):
    for st in stmts:
        if _is_write_tx_with(st) and paths.block_bad(st.body, names):
            found.add(st.lineno)
        if isinstance(st, ast.If):
            _write_tx_visit(st.body, names | _truthy_names(st.test), paths, found)
            _write_tx_visit(st.orelse, names, paths, found)
        else:
            for field in ('body', 'orelse', 'finalbody', 'handlers', 'cases'):
                children = getattr(st, field, None) or []
                inner = [c for c in children if isinstance(c, ast.stmt)]
                for c in children:
                    if isinstance(c, (ast.ExceptHandler, ast.match_case)):
                        _write_tx_visit(c.body, names, paths, found)
                fresh = frozenset() if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) else names
                _write_tx_visit(inner, fresh, paths, found)
        names = _nonempty_after(st, names)


def _check_write_tx_paths(rel, path, tree, wt, block):
    if rel.split('/')[0] not in WRITE_TX_ROOTS or rel in UPDATE_EXEMPT:
        return
    found = set()
    _write_tx_visit(tree.body, frozenset(), _WritePaths(path, wt, {}), found)
    block.extend((WRITE_TX_RULE, f'{rel}:{line}') for line in sorted(found))


def _sql_texts(tree):
    out = []
    for n in ast.walk(tree):
        if isinstance(n, ast.JoinedStr):
            text = ''.join(v.value if _literal_str(v) else '{}' for v in n.values)
            out.append((n.lineno, text, n))
        elif _literal_str(n):
            out.append((n.lineno, n.value, n))
    return out


def _check_schema_forms(rel, tree, block):
    if rel.split('/')[0] != 'app' or rel == SCHEMA_HOME:
        return
    owner = _function_owner(tree)
    lines = {line for line, text, n in _sql_texts(tree)
             if SCHEMA_SQL.match(text) and (rel, owner.get(id(n))) not in SCHEMA_COPY_HOMES}
    block.extend((SCHEMA_RULE, f'{rel}:{line}') for line in sorted(lines))


def _prod_table_names(wt):
    tree = parse(os.path.join(wt, SCHEMA_HOME))[0]
    if tree is None:
        return frozenset()
    literal = {m.lower() for _, text, _n in _sql_texts(tree) for m in TABLE_NAME_SQL.findall(text)}
    templated = {kw.value.value.lower() for n in ast.walk(tree)
                 if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == 'format'
                 for kw in n.keywords if kw.arg == 'table' and _literal_str(kw.value)}
    return frozenset(literal | templated)


def _is_db_init_test(rel):
    return rel.startswith('tests/') and os.path.basename(rel).startswith(TEST_SCHEMA_TEST_PREFIX)


def _fake_db_connect_args(tree):
    return {id(x) for n in ast.walk(tree) if isinstance(n, ast.Call) and _call_name(n) == FAKE_CONNECT_NAME
            for kw in n.keywords for x in ast.walk(kw.value)}


def _test_tx_node_bad(n, executed):
    if isinstance(n, ast.Attribute) and n.attr in TX_ATTRS:
        return not isinstance(n.ctx, ast.Load)
    if isinstance(n, ast.Constant) and isinstance(n.value, str):
        return id(n) in executed and TX_SQL.match(n.value) is not None
    return _tx_node_bad(n)


def _executed_sql_nodes(tree):
    return {id(a) for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and n.func.attr in SQL_EXEC_METHODS and n.args for a in ast.walk(n.args[0])}


def _check_test_db_forms(rel, tree, wt, block):
    db_init_test = _is_db_init_test(rel)
    if rel not in TEST_SCHEMA_HOMES and not db_init_test and not _is_entry_contract(rel):
        for n in ast.walk(tree):
            imported = (isinstance(n, ast.Import) and any(a.name == 'db_init' for a in n.names)) or (
                isinstance(n, ast.ImportFrom) and n.module == 'db_init')
            loaded = (isinstance(n, ast.Call) and (_dotted_name(n.func) or '').endswith('import_module')
                      and n.args and _literal_str(n.args[0]) and n.args[0].value == 'db_init')
            if imported or loaded:
                block.append((TEST_BUILD_RULE, f'{rel}:{n.lineno}'))
    if not db_init_test:
        tables = _prod_table_names(wt)
        lines = {line for line, text, _n in _sql_texts(tree)
                 if any(t.lower() in tables for pair in TEST_TABLE_SQL.findall(text) for t in pair if t)}
        block.extend((TEST_SCHEMA_RULE, f'{rel}:{line}') for line in sorted(lines))
    guard = _guard_original_nodes(rel, tree)
    lines = set()
    for n in ast.walk(tree):
        if id(n) in guard:
            continue
        if (isinstance(n, ast.Attribute) and n.attr == 'connect' and _dotted_name(n.value) == 'sqlite3') or (
                isinstance(n, ast.ImportFrom) and n.module == 'sqlite3' and any(a.name == 'connect' for a in n.names)):
            lines.add(n.lineno)
        elif _literal_str(n):
            lines |= _text_hit_lines(n, SQLITE_CONNECT_TEXT)
    block.extend((TEST_CONNECT_RULE, f'{rel}:{line}') for line in sorted(lines))
    if rel not in TEST_TX_HOMES:
        executed = _executed_sql_nodes(tree)
        lines = {getattr(n, 'lineno', None) or n.context_expr.lineno for n in ast.walk(tree)
                 if _test_tx_node_bad(n, executed)}
        block.extend((TEST_TX_RULE, f'{rel}:{line}') for line in sorted(lines))


def _conftest_import_users(wt):
    users = defaultdict(set)
    for dp, _, names in os.walk(os.path.join(wt, 'tests')):
        if '__pycache__' in dp:
            continue
        for fn in names:
            if not fn.endswith('.py'):
                continue
            path = os.path.join(dp, fn)
            tree = parse(path)[0]
            if tree is None:
                continue
            rel = os.path.relpath(path, wt)
            for n in ast.walk(tree):
                if isinstance(n, ast.ImportFrom) and n.module and n.module.split('.')[-1] == 'conftest' \
                        and n.module.split('.')[0] == 'tests':
                    home = n.module.replace('.', '/') + '.py'
                    for a in n.names:
                        users[(home, a.name)].add(rel)
    return users


def _check_seed_helpers(wt, changed, block):
    _check_single_writer(wt, changed, block, INSERT_TABLE_SQL, SEED_RULE, frozenset())
    _check_single_writer(wt, changed, block, UPDATE_TABLE_SQL, UPDATE_RULE, UPDATE_EXEMPT)


def _writer_sites(wt, pattern, exempt):
    tables = _prod_table_names(wt)
    writers = defaultdict(list)
    for dp, _, names in os.walk(os.path.join(wt, 'tests')):
        if '__pycache__' in dp:
            continue
        for fn in sorted(names):
            if not fn.endswith('.py'):
                continue
            path = os.path.join(dp, fn)
            rel = os.path.relpath(path, wt)
            tree = parse(path)[0]
            if tree is None or _is_db_init_test(rel) or rel in exempt:
                continue
            owner = _function_owner(tree)
            funcs = {n.name: n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
            injected = _fake_db_connect_args(tree)
            for line, text, n in _sql_texts(tree):
                if id(n) in injected:
                    continue
                for table in pattern.findall(text):
                    if table.lower() in tables:
                        name = owner.get(id(n))
                        writers[table.lower()].append((rel, line, name, funcs.get(name)))
    return writers


def _check_single_writer(wt, changed, block, pattern, rule, exempt):
    writers = _writer_sites(wt, pattern, exempt)
    users = _conftest_import_users(wt)
    for table, sites in sorted(writers.items()):
        homes = {(rel, name) for rel, _, name, _fn in sites}
        bad = []
        for rel, line, name, fn in sites:
            if (os.path.basename(rel) != 'conftest.py' or fn is None or _is_fixture(fn) or name.startswith('test_')
                    or len(homes) > 1):
                bad.append(f'{rel}:{line}')
        if len(homes) == 1 and not bad:
            rel, name = next(iter(homes))
            used = users.get((rel, name), set())
            common = os.path.commonpath([os.path.dirname(u) for u in used]) if used else os.path.dirname(rel)
            if os.path.join(common, 'conftest.py') != rel:
                bad.append(f'{rel}:{sites[0][1]}（{name} 应放 {os.path.join(common, "conftest.py")}）')
        involved = {rel for rel, *_ in sites}
        if bad and involved & set(changed):
            block.extend((rule, f'{table} ← {loc}') for loc in bad)


def _check_test_clock_forms(rel, tree, block):
    parents = _parent_map(tree)
    lines = _tz_import_lines(tree)
    lines |= {n.lineno for n in ast.walk(tree) if _tz_text_bad(n, parents, True)}
    block.extend((TEST_CLOCK_RULE, f'{rel}:{line}') for line in sorted(lines))


def _calls_named(node, names):
    return any(isinstance(m, ast.Call) and _call_name(m) in names for m in ast.walk(node))


def _method_receiver(call):
    return call.func.value if isinstance(call.func, ast.Attribute) else None


def _format_text(node, consts):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name) and node.id in consts:
        return consts[node.id]
    return None


def _inside_logger_args(node, parents):
    cur = parents.get(id(node))
    while cur is not None and not isinstance(cur, ast.stmt):
        if isinstance(cur, ast.Call) and _is_logger_call(cur, LOGGER_METHODS):
            return True
        cur = parents.get(id(cur))
    return False


def _utc_time_source(node):
    return _calls_named(node, UTC_TIME_SOURCES) or any(
        isinstance(m, ast.Call) and _call_name(m) == 'astimezone' and m.args and _dotted_name(m.args[0]) == UTC_ZONE
        for m in ast.walk(node))


def _store_time_call_bad(call, consts, parents):
    name, recv = _call_name(call), _method_receiver(call)
    if name == 'isoformat' and recv is not None:
        return _utc_time_source(recv) and not _calls_named(recv, {'date'})
    if name == 'fromisoformat' and recv is not None:
        return (_dotted_name(recv) or '').split('.')[-1] in ('datetime', 'Timestamp')
    if name == 'strptime':
        fmt = _format_text(call.args[1], consts) if len(call.args) > 1 else None
        return fmt is None or CLOCK_TIME_FIELDS.search(fmt) is not None
    if name in ('to_datetime', 'Timestamp'):
        return any(kw.arg == 'utc' for kw in call.keywords)
    if name == 'strftime' and recv is not None and call.args:
        fmt = _format_text(call.args[0], consts)
        return (fmt is not None and OLD_DB_TIME_FORMAT.search(fmt) is not None and _calls_named(recv, NOW_FN_NAMES)
                and not _inside_logger_args(call, parents))
    return False


def _check_store_time_forms(rel, tree, block):
    if rel == CLOCK_HOME:
        return
    consts, parents = _module_str_constants(tree), _parent_map(tree)
    lines = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and not isinstance(parents.get(id(n)), ast.Expr):
            if UTC_OFFSET_TEXT in n.value or ('%' in n.value and STORE_TIME_FORMAT.search(n.value)):
                lines.add(n.lineno)
        elif isinstance(n, ast.Call) and _store_time_call_bad(n, consts, parents):
            lines.add(n.lineno)
    block.extend((STORE_TIME_RULE, f'{rel}:{line}') for line in sorted(lines))


def _non_market_date_source(node):
    return _calls_named(node, NON_MARKET_DATE_SOURCES) and not any(
        isinstance(m, ast.Call) and _call_name(m) == 'astimezone' and m.args
        and _dotted_name(m.args[0]) not in NON_MARKET_ZONES for m in ast.walk(node))


def _check_db_date_forms(rel, tree, block):
    if rel == CLOCK_HOME:
        return
    consts = _module_str_constants(tree)
    lines = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and (recv := _method_receiver(n)) is not None and _non_market_date_source(recv):
            name = _call_name(n)
            fmt = _format_text(n.args[0], consts) if name == 'strftime' and n.args else None
            if (name == 'date' and not n.args) or (fmt is not None and not CLOCK_TIME_FIELDS.search(fmt)):
                lines.add(n.lineno)
        elif (isinstance(n, ast.Subscript) and isinstance(n.slice, ast.Slice) and n.slice.lower is None
              and isinstance(n.slice.upper, ast.Constant) and n.slice.upper.value == DATE_SLICE_END
              and _non_market_date_source(n.value)):
            lines.add(n.lineno)
    block.extend((DB_DATE_RULE, f'{rel}:{line}') for line in sorted(lines))


def _sql_text(node, consts):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return ''.join(v.value if isinstance(v, ast.Constant) else SQL_SLOT for v in node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _sql_text(node.left, consts) + _sql_text(node.right, consts)
    if isinstance(node, ast.Name) and node.id in consts:
        return consts[node.id]
    return SQL_SLOT


def _stringish(n):
    if isinstance(n, ast.Constant):
        return isinstance(n.value, str)
    if isinstance(n, ast.BinOp):
        return isinstance(n.op, ast.Add) and (_stringish(n.left) or _stringish(n.right))
    return isinstance(n, ast.JoinedStr)


def _is_string_root(n, parents):
    parent = parents.get(id(n))
    return _stringish(n) and not (isinstance(parent, (ast.JoinedStr, ast.FormattedValue, ast.Expr))
                                  or (isinstance(parent, ast.BinOp) and _stringish(parent)))


def _column_kind(token):
    col = token.split('.')[-1]
    if col in BROKER_TEXT_COLUMNS:
        return None
    if col in DATE_COLUMNS_NAMED_AT or SQL_DATE_COLUMN.fullmatch(col):
        return 'date'
    return 'time' if SQL_TIME_COLUMN.fullmatch(col) else None


def _sql_operand_ok(operand):
    operand = operand.strip()
    return (SQL_PLACEHOLDER.fullmatch(operand) is not None or operand == "''"
            or (SQL_COLUMN_REF.fullmatch(operand) is not None and not operand.replace('.', '').isdigit()))


def _named_insert_slot(masked):
    insert = SQL_INSERT_COLS.search(masked)
    if not insert:
        return False
    cols = [c.strip() for c in insert.group('cols').split(',')]
    return any(_column_kind(col) and SQL_NAMED_SLOT.fullmatch(item.strip())
               for base, group in _values_groups(masked, insert.end())
               for (_pos, item), col in zip(_split_top(group, base), cols, strict=False))


def _sql_text_bad(sql):
    masked = SQL_LITERAL.sub(lambda m: m.group() if m.group() == "''" else "'x'", sql)
    if SQL_NOW.search(sql) or _named_insert_slot(masked):
        return True
    for m in SQL_COMPARE.finditer(masked):
        for side, other in (('l', 'r'), ('r', 'l')):
            token = m.group(side).strip()
            if SQL_COLUMN_REF.fullmatch(token) and _column_kind(token) and not _sql_operand_ok(m.group(other)):
                return True
    for m in SQL_BETWEEN.finditer(masked):
        if _column_kind(m.group('col')) and not (_sql_operand_ok(m.group('a')) and _sql_operand_ok(m.group('b'))):
            return True
    return any(_column_kind(arg.strip()) == 'time' for m in SQL_FUNC_WRAP.finditer(masked)
               for arg in m.group('args').split(','))


def _values_groups(masked, start):
    groups, i = [], start
    while i < len(masked) and masked[i] == '(':
        depth, j = 0, i
        while j < len(masked):
            depth += {'(': 1, ')': -1}.get(masked[j], 0)
            if depth == 0:
                break
            j += 1
        groups.append((i + 1, masked[i + 1:j]))
        i = j + 1
        while i < len(masked) and masked[i] in ' ,\n\t':
            i += 1
    return groups


def _split_top(text, base):
    items, depth, start = [], 0, 0
    for k, ch in enumerate(text):
        depth += {'(': 1, ')': -1}.get(ch, 0)
        if ch == ',' and depth == 0:
            items.append((base + start, text[start:k]))
            start = k + 1
    items.append((base + start, text[start:]))
    return items


def _placeholder_columns(sql):
    masked = SQL_LITERAL.sub(lambda m: "'" + 'x' * (len(m.group()) - 2) + "'", sql)
    by_pos = {}
    insert = SQL_INSERT_COLS.search(masked)
    if insert:
        cols = [c.strip() for c in insert.group('cols').split(',')]
        for base, group in _values_groups(masked, insert.end()):
            for (pos, item), col in zip(_split_top(group, base), cols, strict=False):
                if item.strip() == '?':
                    by_pos[pos + item.index('?')] = col
    result = []
    for k, ch in enumerate(masked):
        if ch != '?':
            continue
        col = by_pos.get(k)
        if col is None:
            before, after = SQL_OPERATOR_BEFORE.search(masked[:k]), SQL_OPERATOR_AFTER.search(masked[k + 1:])
            col = before.group('col') if before else after.group('col') if after else None
        result.append(col)
    return result


def _time_param_bad(expr):
    if isinstance(expr, ast.IfExp):
        return _time_param_bad(expr.body) or _time_param_bad(expr.orelse)
    if isinstance(expr, ast.BoolOp):
        return any(_time_param_bad(v) for v in expr.values)
    if isinstance(expr, ast.Call):
        return _dotted_name(expr.func) != DB_TIME_WRITER
    if isinstance(expr, ast.Constant):
        return expr.value not in ('', None)
    return isinstance(expr, (ast.JoinedStr, ast.BinOp))


def _param_rows(call):
    params = call.args[1] if len(call.args) > 1 else None
    if _call_name(call) == 'executemany' and isinstance(params, (ast.ListComp, ast.GeneratorExp)):
        params = params.elt
    if isinstance(params, (ast.Tuple, ast.List)) and not any(isinstance(e, ast.Starred) for e in params.elts):
        return params.elts
    return None


def _check_sql_time_forms(rel, tree, block):
    consts, parents = _module_str_constants(tree), _parent_map(tree)
    lines = set()
    for n in ast.walk(tree):
        if _is_string_root(n, parents):
            sql = _sql_text(n, consts)
            if SQL_STATEMENT.search(sql) and _sql_text_bad(sql):
                lines.add(n.lineno)
        if isinstance(n, ast.Call) and _call_name(n) in SQL_RUN_CALLS and n.args:
            sql = _sql_text(n.args[0], consts)
            rows = _param_rows(n)
            cols = _placeholder_columns(sql) if SQL_STATEMENT.search(sql) else []
            if rows is not None and len(rows) == len(cols):
                lines.update(expr.lineno for col, expr in zip(cols, rows, strict=True)
                             if col and _column_kind(col) == 'time' and _time_param_bad(expr))
    block.extend((SQL_TIME_RULE, f'{rel}:{line}') for line in sorted(lines))


def _check_broad_suppress(rel, tree, block):
    exc_consts = _exception_constants(tree)
    parents = _parent_map(tree)
    lines = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.Name, ast.Attribute)) and (n.id if isinstance(n, ast.Name) else n.attr) == 'suppress':
            call = parents.get(id(n))
            if not (isinstance(n, ast.Attribute) and _dotted_name(n) == 'contextlib.suppress'
                    and isinstance(call, ast.Call) and call.func is n):
                lines.add(n.lineno)
        if not (isinstance(n, ast.Call) and _dotted_name(n.func) == 'contextlib.suppress'):
            continue
        names = _exception_names(ast.Tuple(elts=list(n.args), ctx=ast.Load()), exc_consts) if n.args else None
        if names is None or names & BROAD_EXCEPTIONS or n.keywords:
            block.append(('P27 suppress 的参数含 Exception、BaseException 或判不出（suppress 吞掉全部错误, 出错时无人知道; '
                          '按已知错误逐类接, 其余进未知错误分支; 见 packs/python-web/rules/coding-standards.md 的 错误处理）',
                          f'{rel}:{n.lineno}'))
    block.extend(('P27 suppress 只写 contextlib.suppress(...)（import contextlib 后直接调, 不起别名、不 from 引入、不另绑名字）',
                  f'{rel}:{line}') for line in sorted(lines))
    stacks = {t.id for n in ast.walk(tree) for t, v in _with_or_assign_pairs(n)
              if isinstance(t, ast.Name) and isinstance(v, ast.Call) and _dotted_name(v.func) in EXIT_STACKS}
    block.extend(('P27 ExitStack 只调 enter_context、callback、close（不 push 自写的退出函数吞错）', f'{rel}:{n.lineno}')
                 for n in ast.walk(tree) if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)
                 and n.value.id in stacks and n.attr not in EXIT_STACK_ATTRS)


def _with_or_assign_pairs(n):
    if isinstance(n, (ast.With, ast.AsyncWith)):
        return [(i.optional_vars, i.context_expr) for i in n.items if i.optional_vars is not None]
    return _rebind_pairs(n)


def _exit_returns_value(fn):
    for r in _own_nodes(fn):
        if not isinstance(r, ast.Return):
            continue
        v = r.value
        if isinstance(v, ast.Call) and isinstance(v.func, ast.Attribute) and v.func.attr == fn.name:
            continue
        return True
    return False


def _check_positional_params(rel, n, block):
    if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return
    args = n.args
    positional = args.posonlyargs + args.args
    if positional and positional[0].arg in ('self', 'cls'):
        positional = positional[1:]
    if len(positional) > MAX_POSITIONAL_PARAMS:
        block.append(('P21 函数按顺序收的参数超过 5 个（不算 self、cls; 多出的与开关类参数放在 * 之后, 参数总数不超过 8 个）',
                      f'{rel}:{n.lineno}（{n.name}，{len(positional)} 个）'))


def _optional_annotation(ann):
    return (isinstance(ann, ast.BinOp) and isinstance(ann.op, ast.BitOr)
            and isinstance(ann.right, ast.Constant) and ann.right.value is None
            and not (isinstance(ann.left, ast.Constant) and ann.left.value is None))


def _check_optional_params(rel, n, block):
    if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return
    args = n.args
    positional = args.posonlyargs + args.args
    pairs = list(zip(positional[len(positional) - len(args.defaults):], args.defaults, strict=True))
    pairs += [(a, d) for a, d in zip(args.kwonlyargs, args.kw_defaults, strict=True) if d is not None]
    bad = [a.arg for a, d in pairs
           if isinstance(d, ast.Constant) and d.value is None and not _optional_annotation(a.annotation)]
    if bad:
        block.append(('P32 可选参数没写成 X | None = None', f'{rel}:{n.lineno}（{", ".join(bad)}）'))


def _resource_kind(value, in_with):
    if not isinstance(value, ast.Call):
        return None
    name, dotted = _call_name(value), _dotted_name(value.func) or ''
    entered = name == ENTER_CONTEXT and bool(value.args) and _call_name(value.args[0]) == 'db_connect'
    kinds = (('conn', entered or (name == 'db_connect' and in_with) or dotted == 'sqlite3.connect'),
             ('record', dotted in JSON_READERS), ('cur', name in CURSOR_CALLS), ('smtp', dotted in SMTP_CALLS),
             ('fh', (name == 'open' and dotted.split('.')[0] not in NON_FILE_OPENERS) or name in BINARY_DEFAULT_OPENERS))
    return next((kind for kind, hit in kinds if hit), None)


def _resource_pairs(n, in_with):
    if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
        return [(n.targets[0].id, n.value)]
    if isinstance(n, (ast.AnnAssign, ast.NamedExpr)) and isinstance(n.target, ast.Name) and n.value is not None:
        return [(n.target.id, n.value)]
    if in_with:
        return [(i.optional_vars.id, i.context_expr) for i in n.items if isinstance(i.optional_vars, ast.Name)]
    return []


def _resource_bindings(tree):
    owner, out = _function_owner(tree), defaultdict(list)
    for fn in ast.walk(tree):
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = fn.args
            for a in args.posonlyargs + args.args + args.kwonlyargs:
                kind = next((k for k in RESOURCE_KINDS if a.arg == k or a.arg.startswith(f'{k}_')), None)
                if kind:
                    out[(fn.name, kind)].append((fn.lineno, a.arg))
    for n in ast.walk(tree):
        in_with = isinstance(n, (ast.With, ast.AsyncWith))
        for name, value in _resource_pairs(n, in_with):
            kind = _resource_kind(value, in_with)
            if kind:
                out[(owner.get(id(n)), kind)].append((n.lineno, name))
    return out


def _check_db_connect_forms(rel, tree, block):
    parents = _parent_map(tree)
    for n in ast.walk(tree):
        if not (isinstance(n, ast.Call) and _call_name(n) == 'db_connect'):
            continue
        parent = parents.get(id(n))
        in_with = isinstance(parent, ast.withitem) and parent.context_expr is n
        entered = isinstance(parent, ast.Call) and _call_name(parent) == ENTER_CONTEXT and parent.args == [n]
        if not (in_with or entered):
            block.append((DB_CONNECT_RULE, f'{rel}:{n.lineno}'))


def _check_resource_params(rel, tree, block):
    for fn in ast.walk(tree):
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            bad = [a.arg for a in fn.args.posonlyargs + fn.args.args + fn.args.kwonlyargs
                   if a.arg in RESOURCE_PARAM_SYNONYMS]
            if bad:
                block.append(('P5 资源参数用了同义名（连接写 conn、游标写 cur、文件写 fh、邮件连接写 smtp）',
                              f'{rel}:{fn.lineno}（{", ".join(bad)}）'))


def _check_resource_names(rel, tree, block):
    for (_fn, kind), binds in _resource_bindings(tree).items():
        several = len({name for _, name in binds}) > 1
        pattern = re.compile(rf'^{kind}_[a-z][a-z0-9_]*$')
        for line, name in binds:
            if not pattern.match(name) if several else name != kind:
                block.append((f'P5 {kind} 类绑定的名字不是规定写法（连接 conn、游标 cur、文件 fh、邮件连接 smtp、JSON 记录 record; '
                              f'一个函数里只有一个时写 {kind}, '
                              f'同时有几个时各写 {kind}_<用途>, 不写 {kind}）', f'{rel}:{line}（{name}）'))


def _check_array_forms(rel, tree, block):
    parents = _parent_map(tree)
    for n in ast.walk(tree):
        parent = parents.get(id(n))
        called = isinstance(parent, ast.Call) and parent.func is n
        if isinstance(n, ast.Attribute) and n.attr == 'values' and not called:
            block.append(('P33 取底层数组用了 .values（写 .to_numpy()）', f'{rel}:{n.lineno}'))
        if (isinstance(n, ast.Attribute) and n.attr == 'stack' and called
                and not (isinstance(n.value, ast.Name) and n.value.id in ARRAY_MODULES)):
            block.append(('P33 宽表转长表用了 stack（写 melt）', f'{rel}:{n.lineno}'))
        if (isinstance(n, ast.Attribute) and n.attr == 'array' and not called
                and not (isinstance(n.value, ast.Name) and n.value.id in ARRAY_MODULES)):
            block.append(('P33 取底层数组用了 .array（写 .to_numpy()）', f'{rel}:{n.lineno}'))
        numpy_attr = isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id in ARRAY_MODULES
        if numpy_attr and (n.attr == 'asarray' or (n.attr == 'array' and called and not (
                parent.args and isinstance(parent.args[0], (ast.List, ast.Tuple))))):
            block.append(('P33 转数组用了 np.asarray 或 np.array(<变量>)（表与序列写 .to_numpy(dtype=...), '
                          '数组换类型写 .astype(...), 字面数组写 np.array([...])）', f'{rel}:{n.lineno}'))


def _check_alert_call_shape(rel, n, block):
    if not isinstance(n, ast.Call):
        return
    if (_is_alert_call(n) and (n.args or n.keywords)) or (_call_name(n) == ALERT_CHANNEL and rel != NOTIFIER_HOME):
        block.append((ALERT_CALL_RULE, f'{rel}:{n.lineno}'))


def _check_alert_forwarder(rel, tree, block):
    if rel != ALERT_FORWARDER[0]:
        return
    for fn in ast.walk(tree):
        if (isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) and fn.name == ALERT_FORWARDER[1]
                and not any(_is_alert_call(c) for c in _walk_no_defs(fn))):
            block.append((ALERT_CALL_RULE, f'{rel}:{fn.lineno}'))


def _check_prod_node_forms(rel, n, block):
    _check_positional_params(rel, n, block)
    _check_optional_params(rel, n, block)
    _check_alert_call_shape(rel, n, block)
    if isinstance(n, ast.ExceptHandler) and n.name and len(n.name) > 1 and n.name != EXCEPT_NAME:
        block.append(('P5 except 绑定的异常不叫 e', f'{rel}:{n.lineno}（{n.name}）'))


def _handles_import(handler, parents, exc_consts):
    try_node = parents.get(id(handler))
    if isinstance(try_node, TRY_NODES) and any(
            isinstance(m, (ast.Import, ast.ImportFrom)) or (isinstance(m, ast.Call) and _call_name(m) == 'import_module')
            for stmt in try_node.body for m in ast.walk(stmt)):
        return True
    names = _exception_names(handler.type, exc_consts) if handler.type is not None else None
    return bool(names and names & IMPORT_ERRORS)


def check_prod_rules(rel, tree, block):
    stem = os.path.basename(rel)[:-3]
    if BADWORD.search(stem):
        block.append(('P16 名字含版本号或新旧临时词（函数、类、模块名不含需求编号、版本号与新旧临时词）', rel))
    _check_broad_suppress(rel, tree, block)
    _check_resource_names(rel, tree, block)
    _check_resource_params(rel, tree, block)
    if rel not in DATA_LAYER_FILES:
        _check_db_connect_forms(rel, tree, block)
    _check_array_forms(rel, tree, block)
    _check_log_config(rel, tree, block)
    _check_log_format(rel, tree, block)
    _check_entry_form(rel, tree, block)
    _check_external_commands(rel, tree, block)
    _check_config_reads(rel, tree, block)
    _check_data_locations(rel, tree, block)
    _check_path_forms(rel, tree, block)
    _check_clock_forms(rel, tree, block)
    _check_tx_forms(rel, tree, block)
    _check_schema_forms(rel, tree, block)
    _check_store_time_forms(rel, tree, block)
    _check_db_date_forms(rel, tree, block)
    _check_sql_time_forms(rel, tree, block)
    _check_alert_forwarder(rel, tree, block)
    exc_consts = _exception_constants(tree)
    parents = _parent_map(tree)
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and BADWORD.search(n.name):
            block.append(('P16 名字含版本号或新旧临时词（函数、类、模块名不含需求编号、版本号与新旧临时词）', f'{rel}:{n.lineno}（{n.name}）'))
        if isinstance(n, TRY_NODES) and not (len(n.body) == 1 and isinstance(n.body[0], SIMPLE_STATEMENTS)):
            block.append(('P19 try 块不是只包一条简单语句（不包 with、if、for 这类复合语句; 不会抛的挪到 try 之后, '
                          '只有 except 不以 raise / return / continue / break 结尾、而这些代码只该在成功时跑时才写进 else）',
                          f'{rel}:{n.lineno}'))
        if isinstance(n, TRY_NODES) and n.orelse and all(h.body and isinstance(h.body[-1], HANDLER_EXITS)
                                                         for h in n.handlers):
            block.append(('P19 except 都以 raise / return / continue / break 结尾还写了 else（else 里的代码挪到 try 之后; '
                          '只有 except 不退出、而后续代码只该在成功时跑时才写 else）', f'{rel}:{n.orelse[0].lineno}'))
        _check_prod_node_forms(rel, n, block)
        if isinstance(n, ast.ExceptHandler) and _handles_import(n, parents, exc_consts) and not _load_failure_ok(
                n, parents, os.path.basename(rel)):
            block.append((LOAD_FAILURE_RULE, f'{rel}:{n.lineno}'))


def _imports_notifier(try_node):
    return any((isinstance(m, ast.ImportFrom) and m.module == NOTIFIER_STEM)
               or (isinstance(m, ast.Import) and any(a.name == NOTIFIER_STEM for a in m.names))
               for stmt in try_node.body for m in ast.walk(stmt))


def _load_failure_ok(handler, parents, fn):
    body = handler.body
    if not (len(body) == LOAD_FAILURE_BODY_LEN and _bare_raise_last(body) and isinstance(body[0], ast.Expr)):
        return False
    if fn in NOTIFIER_MODULES:
        return _is_logger_call(body[0].value, {'exception'})
    try_node = parents.get(id(handler))
    return _is_alert_call(body[0].value) and not (isinstance(try_node, TRY_NODES) and _imports_notifier(try_node))


def _open_mode(call, name):
    mode = next((kw.value for kw in call.keywords if kw.arg == 'mode'), None)
    idx = 0 if name == 'open' and isinstance(call.func, ast.Attribute) else OPEN_MODE_ARG[name]
    if mode is None and len(call.args) > idx:
        mode = call.args[idx]
    return mode


def _opens_text_without_encoding(call):
    f, name = call.func, _call_name(call)
    receiver = f.value.id if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) else None
    if receiver in NON_FILE_OPENERS or any(kw.arg == 'encoding' for kw in call.keywords):
        return False
    if name in ALWAYS_TEXT_CALLS:
        return True
    if name == 'basicConfig':
        return any(kw.arg == 'filename' for kw in call.keywords)
    if name not in OPEN_MODE_ARG:
        return False
    mode = _open_mode(call, name)
    if mode is None:
        return name not in BINARY_DEFAULT_OPENERS
    return not (isinstance(mode, ast.Constant) and isinstance(mode.value, str) and 'b' in mode.value)


def _concat_run_starts(seg, first_line, base):
    skip = {tokenize.NL, tokenize.NEWLINE, tokenize.COMMENT, tokenize.INDENT, tokenize.DEDENT}
    depth, run_start, run_len = 0, None, 0
    for tok in tokenize.generate_tokens(io.StringIO(seg).readline):
        if tok.type in skip:
            continue
        if tok.type == tokenize.STRING and depth == base:
            if run_len == 0:
                run_start = first_line + tok.start[0] - 1
            run_len += 1
            if run_len == IMPLICIT_CONCAT_RUN:
                yield run_start
            continue
        run_len = 0
        if tok.type == tokenize.OP and tok.string in '([{':
            depth += 1
        elif tok.type == tokenize.OP and tok.string in ')]}':
            depth -= 1


def _implicit_concat_segments(src, tree):
    for n in ast.walk(tree):
        if not isinstance(n, (ast.List, ast.Tuple, ast.Set)):
            continue
        seg = ast.get_source_segment(src, n)
        if not seg:
            continue
        base = 0 if isinstance(n, ast.Tuple) and not seg.startswith('(') else 1
        yield from _concat_run_starts(seg, n.lineno, base)


def _imported_module_names(tree):
    out = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                out[a.asname or a.name.split('.')[0]] = a.name if a.asname else a.name.split('.')[0]
    return out


def _file_class_ok(module, name):
    return name in FILE_CLASS_HOMES.get(module, frozenset())


def _side_opener_bad(n, modules, is_test):
    if not isinstance(n, ast.Call):
        return False
    if isinstance(n.func, ast.Name):
        return is_test and n.func.id == 'open'
    if not isinstance(n.func, ast.Attribute):
        return False
    if isinstance(n.func.value, ast.Name) and n.func.value.id in modules:
        return False
    return n.func.attr == 'open' or (not is_test and n.func.attr in PATH_IO_METHODS)


def _opener_lines(tree, is_test, wt):
    modules = _imported_module_names(tree)
    lines = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and n.module and any(
                (a.name == 'open' or a.name.endswith('File')) and not _file_class_ok(n.module, a.name) for a in n.names):
            lines.add(n.lineno)
        if _side_opener_bad(n, modules, is_test):
            lines.add(n.lineno)
        if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name)):
            continue
        module, attr = modules.get(n.func.value.id), n.func.attr
        if module is None or module in NON_FILE_OPENERS or _is_app_module(wt, module):
            continue
        if attr.endswith('open') or (attr.endswith('File') and not _file_class_ok(module, attr)):
            lines.add(n.lineno)
        if (module == 'pandas' and attr.startswith(('read_', 'to_')) and attr not in PANDAS_IO_OK) or (
                module == 'numpy' and attr in NUMPY_FILE_CALLS):
            lines.add(n.lineno)
    return lines


def check_code_hygiene(rel, path, tree, wt, block):
    with open(path, encoding='utf-8') as fh:
        src = fh.read()
    is_test = rel.split('/')[0] == TESTS_ROOT
    block.extend((BANNED_OPENER_RULE, f'{rel}:{line}') for line in sorted(_opener_lines(tree, is_test, wt)))
    in_handler = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.ExceptHandler):
            in_handler.update(id(m) for m in ast.walk(n))
    for n in ast.walk(tree):
        if not isinstance(n, ast.Call):
            continue
        if _opens_text_without_encoding(n):
            block.append(('P22 读写文本文件没写编码', f'{rel}:{n.lineno}'))
        if (isinstance(n.func, ast.Attribute) and n.func.attr == 'exception'
                and LOGGER_RECEIVER.search(ast.unparse(n.func.value))
                and id(n) not in in_handler):
            block.append(('P24 出错处理之外调用 logger.exception', f'{rel}:{n.lineno}'))
    for lineno in _implicit_concat_segments(src, tree):
        block.append(('P23 列表元组集合里相邻文字自动拼接（要拼就用括号包成一项）', f'{rel}:{lineno}'))


TOOL_CMD_GROUPS = frozenset({'{', '(', '!'})
OPEN_QUOTE_ASSIGN = re.compile(r"^\s*(?:export\s+|local\s+)?[A-Za-z_][A-Za-z0-9_]*='[^']*$")
TOOL_TEXT_HEADS = frozenset({'echo', 'printf'})


def _tool_segment_bad(words):
    words = list(words)
    while words:
        assigned = re.match(r'^[A-Z_][A-Z0-9_]*=(.*)$', words[0])
        if assigned and assigned.group(1)[:1] in ('"', "'") and not assigned.group(1)[1:].endswith(assigned.group(1)[0]):
            return False
        if assigned and assigned.group(1).startswith(('$(', '`')):
            words[0] = assigned.group(1).lstrip('$(`')
        elif words[0] in TOOL_CMD_PREFIXES or words[0] in TOOL_CMD_GROUPS or assigned:
            words = words[1:]
        elif words[0].startswith(('$(', '(', '`')):
            words[0] = words[0].lstrip('$(`')
        else:
            break
    if not words or words[0] in TOOL_TEXT_HEADS:
        return False
    head = os.path.basename(words[0])
    if PYTHON_HEAD.match(head) and len(words) > TOOL_CMD_HEAD_ELTS and words[1] == '-m':
        head, words = words[2], words[2:]
    rest = words[1:]
    if head == TOOL_INSTALL_HEAD:
        return not any(tuple(rest[:len(form)]) == form for form in UV_FORMS)
    if head == 'ruff':
        return not rest or rest[0] not in RUFF_SUBCOMMANDS or any(
            RUFF_RULE_FLAGS.match(w) or w.startswith('--config') for w in rest)
    return head in PACKAGE_TOOLS or head in FORMATTER_TOOLS or 'install' in rest


def _tool_text_bad(text):
    return any(_tool_segment_bad(seg.split()) for seg in TOOL_CMD_SPLIT.split(text))


def _check_shell_tools(rel, text, block):
    lines, i, in_quote = text.splitlines(), 0, False
    while i < len(lines):
        start, joined = i, lines[i]
        if in_quote:
            in_quote = "'" not in joined
            if in_quote:
                i += 1
                continue
            joined = joined.split("'", 1)[1]
        elif OPEN_QUOTE_ASSIGN.match(joined):
            in_quote = True
        while joined.endswith('\\') and i + 1 < len(lines):
            i += 1
            joined = joined[:-1] + ' ' + lines[i]
        if not joined.lstrip().startswith('#') and _tool_text_bad(joined.split(' #')[0]):
            block.append((TOOL_RULE, f'{rel}:{start + 1}'))
        i += 1


def check_banned_tools(rel, path, block):
    with open(path, encoding='utf-8') as fh:
        text = fh.read()
    if rel.endswith('.sh'):
        _check_shell_tools(rel, text, block)
        return
    tree = ast.parse(text)
    in_command = set()
    for n in ast.walk(tree):
        words = [e.value for e in n.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)] if isinstance(
            n, (ast.List, ast.Tuple)) else []
        if len(words) >= TOOL_CMD_HEAD_ELTS:
            in_command.update(id(e) for e in n.elts)
        if (len(words) >= TOOL_CMD_HEAD_ELTS and _tool_segment_bad(words)) or (
                isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in in_command
                and _tool_text_bad(n.value)):
            block.append((TOOL_RULE, f'{rel}:{n.lineno}'))


def _check_docstrings(rel, tree, is_test, block):
    has_main_guard = any(
        isinstance(n, ast.If) and isinstance(n.test, ast.Compare)
        and isinstance(n.test.left, ast.Name) and n.test.left.id == '__name__'
        for n in tree.body)
    if ast.get_docstring(tree) is not None and (is_test or not has_main_guard):
        block.append(('C1 写了 docstring（一律不写, 要说明的去处同 C2）', f'{rel}:1'))
    for n in ast.walk(tree):
        if (isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                and ast.get_docstring(n) is not None):
            block.append(('C1 写了 docstring（一律不写, 要说明的去处同 C2）', f'{rel}:{n.body[0].lineno}（{n.name}）'))


def check_comments(rel, tree, lines, is_test, block):
    _check_docstrings(rel, tree, is_test, block)
    src = '\n'.join(lines) + '\n'
    try:
        toks = list(tokenize.generate_tokens(io.StringIO(src).readline))
    except (tokenize.TokenError, SyntaxError) as e:
        raise Unjudgeable(f'{rel} 注释切分失败: {e}') from e
    for t in toks:
        row, text = t.start[0], t.string
        if (t.type != tokenize.COMMENT or COMMENT_DIRECTIVE.match(text)
                or (row <= HEADER_LINES and (text.startswith('#!') or 'coding' in text))):
            continue
        block.append((COMMENT_RULE, f'{rel}:{row}'))


def _main_block(tree):
    for n in tree.body:
        test = n.test if isinstance(n, ast.If) else None
        if (isinstance(test, ast.Compare) and isinstance(test.left, ast.Name) and test.left.id == '__name__'
                and any(isinstance(c, ast.Constant) and c.value == '__main__' for c in test.comparators)):
            return n
    return None


def _event_loop_coroutines(node):
    return {a.func.id for c in ast.walk(node)
            if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute) and c.func.attr == 'run'
            for a in c.args if isinstance(a, ast.Call) and isinstance(a.func, ast.Name)}


def _entry_function_names(tree):
    defs = {n.name: n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    entry = {name for name, fn in defs.items()
             if any(_decorator_name(d) in {'route'} | REQUEST_HOOKS for d in fn.decorator_list)}
    main = _main_block(tree)
    if main is None:
        return entry
    direct = ({c.func.id for c in ast.walk(main) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)}
              | _event_loop_coroutines(main)) & defs.keys()
    if ENTRY_FUNC in direct:
        direct |= {c.func.id for c in ast.walk(defs[ENTRY_FUNC])
                   if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)} & defs.keys()
    handed = {name for fn in direct for name in _event_loop_coroutines(defs[fn])} & defs.keys()
    return entry | direct | handed


def _function_owner(tree):
    owner = {}
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for c in ast.walk(n):
                owner[id(c)] = n.name
    return owner


def _identifier_of(n):
    if isinstance(n, ast.Name):
        return n.id
    if isinstance(n, ast.arg):
        return n.arg
    if isinstance(n, ast.Attribute):
        return n.attr
    if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return n.name
    return None


def _collect_throttle_name(n, fn, is_test, throttle_names):
    name = _identifier_of(n)
    if not is_test and fn not in NOTIFIER_MODULES and name and ALERT_THROTTLE_NAME.search(name):
        throttle_names.setdefault(name, n.lineno)


def _bad_module_import(n, module, allowed_from):
    if isinstance(n, ast.Import):
        return any(a.name == module and a.asname for a in n.names)
    return (isinstance(n, ast.ImportFrom) and bool(n.module) and n.module.split('.')[0] == module
            and n.module not in allowed_from)


def _module_form_lines(tree, parents, module, allowed_attrs, allowed_from=()):
    lines, imported = [], False
    for n in ast.walk(tree):
        if _bad_module_import(n, module, allowed_from):
            lines.append(n.lineno)
        imported = imported or (isinstance(n, ast.Import) and any(a.name.split('.')[0] == module for a in n.names))
    if not imported:
        return lines
    lines.extend(n.lineno for n in ast.walk(tree) if isinstance(n, ast.Name) and n.id == module
                 and not _module_use_ok(n, parents.get(id(n)), allowed_attrs))
    return lines


def _module_use_ok(n, parent, allowed_attrs):
    def attr_ok(attr):
        return allowed_attrs is None or attr in allowed_attrs
    if not isinstance(n.ctx, ast.Load):
        return False
    if isinstance(parent, ast.Attribute) and parent.value is n:
        return attr_ok(parent.attr)
    return (isinstance(parent, ast.Call) and isinstance(parent.func, ast.Attribute)
            and parent.func.attr in ('setattr', 'delattr') and len(parent.args) > 1 and parent.args[0] is n
            and _literal_str(parent.args[1]) and attr_ok(parent.args[1].value))


def _logger_use_ok(n, parent, parents, top):
    if isinstance(n, ast.Call):
        return (isinstance(parent, ast.Assign) and id(parent) in top and len(n.args) == 1 and not n.keywords
                and isinstance(n.args[0], ast.Name) and n.args[0].id == '__name__' and len(parent.targets) == 1
                and isinstance(parent.targets[0], ast.Name) and parent.targets[0].id == LOGGER_NAME)
    if isinstance(n.ctx, ast.Store):
        return (isinstance(parent, ast.Assign) and id(parent) in top and len(parent.targets) == 1
                and isinstance(parent.value, ast.Call) and _call_name(parent.value) == 'getLogger')
    call = parents.get(id(parent))
    return (isinstance(parent, ast.Attribute) and parent.value is n and parent.attr in LOGGER_METHODS
            and isinstance(call, ast.Call) and call.func is parent)


def _logger_form_bad(n, parents, top):
    if isinstance(n, ast.arg) and n.arg == LOGGER_NAME:
        return True
    if (isinstance(n, ast.Call) and _call_name(n) == 'getLogger') or (isinstance(n, ast.Name) and n.id == LOGGER_NAME):
        return not _logger_use_ok(n, parents.get(id(n)), parents, top)
    return False


def _logger_form_lines(tree, parents):
    top = {id(n) for n in tree.body}
    return [n.lineno for n in ast.walk(tree) if _logger_form_bad(n, parents, top)]


def _bad_notifier_import(n, allowed):
    if isinstance(n, ast.Import):
        return any(a.name.split('.')[0] in ('notifier', 'smtplib') for a in n.names)
    if not isinstance(n, ast.ImportFrom):
        return False
    return n.module == 'smtplib' or (n.module == 'notifier' and any(
        a.name not in allowed or a.asname for a in n.names))


def _notifier_form_lines(tree, fn):
    allowed = NOTIFIER_NAMES | NOTIFIER_EXTRA_NAMES.get(fn, set())
    return [n.lineno for n in ast.walk(tree) if _bad_notifier_import(n, allowed)]


def _flag_bound_names(tree):
    flags = (ast.Constant, ast.Compare, ast.BoolOp, ast.UnaryOp)
    return frozenset(t.id for n in ast.walk(tree) for t, v in _rebind_pairs(n) if isinstance(t, ast.Name)
                     and (isinstance(v, flags) or (isinstance(v, ast.Call) and _call_name(v) == 'bool')))


def _exc_info_lines(tree):
    flag_names, owner = _flag_bound_names(tree), _function_owner(tree)
    bad, uses = [], defaultdict(list)
    for c in ast.walk(tree):
        for kw in c.keywords if isinstance(c, ast.Call) else ():
            if kw.arg != 'exc_info':
                continue
            if (_is_logger_call(c, {'error'}) and isinstance(kw.value, ast.Name)
                    and EXC_OBJECT_NAME.match(kw.value.id) and kw.value.id not in flag_names):
                uses[owner.get(id(c))].append((c.lineno, kw.value.id))
            else:
                bad.append(c.lineno)
    for binds in uses.values():
        several = len({name for _, name in binds}) > 1
        bad += [line for line, name in binds if (name == EXC_SINGLE_NAME) == several]
    return bad


def check_module_forms(rel, tree, fn, is_test, block):
    parents = _parent_map(tree)
    found = []
    if is_test:
        if rel != LOOP_HOME:
            found += [(ASYNCIO_RULE, n.lineno) for n in ast.walk(tree)
                      if isinstance(n, ast.Attribute) and n.attr in LOOP_RUNNER_ATTRS]
    else:
        found += [(LOG_FORM_RULE, ln) for ln in _logger_form_lines(tree, parents)]
        found += [(HANDLER_LOG_RULE, c.lineno) for h in ast.walk(tree) if isinstance(h, ast.ExceptHandler)
                  for c in ast.walk(h) if isinstance(c, ast.Call) and _is_logger_call(c, HANDLER_HIGH_METHODS)]
        found += [(EXC_INFO_RULE, ln) for ln in _exc_info_lines(tree)]
        found += [(EXC_INFO_RULE, c.lineno) for c in ast.walk(tree) if isinstance(c, ast.Call)
                  and _is_logger_call(c, LOGGER_METHODS) and any(kw.arg is None for kw in c.keywords)]
        if fn not in NOTIFIER_MODULES:
            found += [(NOTIFIER_RULE, ln) for ln in _notifier_form_lines(tree, fn)]
        if fn not in BROKER_MODULES:
            consts = _module_str_constants(tree)
            found += [(ORDER_RULE, n.lineno) for n in ast.walk(tree)
                      if (isinstance(n, ast.Attribute) and n.attr in ORDER_METHODS)
                      or (isinstance(n, (ast.Constant, ast.BinOp, ast.JoinedStr))
                          and _static_text(n, consts) in ORDER_METHODS)]
    for rule, line in sorted(set(found), key=lambda x: (x[1], x[0])):
        block.append((rule, f'{rel}:{line}'))


def _check_broad_handler(rel, n, handler_scope, block):
    if not isinstance(n, ast.ExceptHandler):
        return
    fn, entry_fns, owner, exc_consts = handler_scope
    names = set() if n.type is None else _exception_names(n.type, exc_consts)
    if names is None:
        block.append((EXCEPT_TYPE_RULE, f'{rel}:{n.lineno}'))
        return
    if n.type is not None and not names & BROAD_EXCEPTIONS:
        return
    if _reraises(n):
        return
    alerted = _alerts_in(n.body)
    if not (alerted or _logs_exception(n.body)):
        block.append(('P4 全捕获没记完整异常（发告警的分支调 alert(), 工具顺带记完整异常; 不发告警的处理体里写一条 '
                      'logger.exception(...), 或最后一句原样 raise, 或 raise <异常>(...) from e 带上原异常）',
                      f'{rel}:{n.lineno}'))
    if (owner.get(id(n), '<模块级>') not in entry_fns and fn not in NOTIFIER_MODULES
            and (not alerted or _logs_exception(n.body))):
        block.append(('P10 内部业务函数 catch-all 缺未知错误兜底（隔离边界: Flask 路由与请求钩子、_cli() 与它直接调到的函数、'
                      '交给事件循环跑的协程之外, 已知错误逐类接, 其余进一个未知错误分支: 分支里调 alert(), 工具顺带记完整异常日志、'
                      '标题带错误类型, 后面可接 return / raise, 不再另写 logger.exception; '
                      '告警通道 notifier.py 自己只记 logger.exception）', f'{rel}:{n.lineno}'))


def _binding_targets(n):
    if isinstance(n, (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.NamedExpr)):
        return n.targets if isinstance(n, ast.Assign) else [n.target]
    if isinstance(n, ast.With | ast.AsyncWith):
        return [i.optional_vars for i in n.items if i.optional_vars is not None]
    return []


def _single_letter_bindings(n):
    if isinstance(n, ast.ExceptHandler):
        names = [n.name] if n.name and n.name != 'e' else []
    elif isinstance(n, (ast.Import, ast.ImportFrom)):
        names = [a.asname for a in n.names if a.asname]
    elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
        args = n.args
        names = [a.arg for a in args.posonlyargs + args.args + args.kwonlyargs + [args.vararg, args.kwarg] if a]
    else:
        names = [m.id for t in _binding_targets(n) for m in ast.walk(t)
                 if isinstance(m, ast.Name) and isinstance(m.ctx, ast.Store)]
    return [(n.lineno, x) for x in names if len(x) == 1 and x != '_']


def _check_single_letter_names(rel, n, fn, block):
    for line, name in _single_letter_bindings(n):
        if fn in NUMERIC_MODULES and name in NUMERIC_SYMBOLS:
            continue
        block.append(('P5 业务变量用单字母（except 绑定的异常写 e; 推导式、循环变量与 lambda 参数除外）',
                      f'{rel}:{line}（{name}）'))


DYNAMIC_CALLS = frozenset({'exec', 'eval', 'compile', 'vars', 'globals', 'locals', '__import__', 'breakpoint'})
REFLECT_CALLS = frozenset({'getattr', 'hasattr', 'setattr', 'delattr'})
DYNAMIC_ATTR_CALLS = frozenset({'getfixturevalue'})
DUNDERS_OK = frozenset({'__name__', '__qualname__', '__module__', '__cause__'})
DUNDER_NAMES_OK = frozenset({'__name__', '__file__'})
SPEC_KEY = '__spec__'
SPEC_HOME = 'app/notifier.py'
SPEC_CONTRACT_TEST = 'tests/test_notifier__alert.py'
SPEC_FACTORY = 'importlib.machinery.ModuleSpec'
SPEC_SETATTR_ARGS = 3
SPEC_RULE = ("P34 模块身份 __spec__ 的写法不在允许清单（只有 app/notifier.py 写 spec = <帧>.f_globals['__spec__'] "
             "取调用方模块身份, 紧接着只写 module = spec.name if spec is not None else <帧>.f_globals['__name__'], "
             "spec 不另作他用: 普通引入与按包启动按身份名认来源, python -c 与直接跑脚本没有身份时按 __name__ 原样作来源, "
             "不映射成业务来源; 告警工具契约测试 tests/test_notifier__alert.py "
             "模拟调用方只写 monkeypatch.setattr(<模块>, '__spec__', importlib.machinery.ModuleSpec(<模块名>, None)) "
             "或 monkeypatch.setattr(<模块>, '__spec__', None), 按包启动与无身份另写 monkeypatch.setattr(<模块>, '__name__', '__main__'); "
             '其余地方不出现 __spec__）')
MODULE_FILE_ATTR = '__file__'
IMPORT_ALIASES_OK = frozenset({('pandas', 'pd'), ('numpy', 'np'), ('pandas_market_calendars', 'mcal')})
CONSTANT_ATTRS = frozenset({'nan', 'NA', 'NaT', 'inf', 'utc', 'max', 'min'})
REAL_PREFIX = 'real_'
GUARD_ORIGINALS = ('tests/conftest.py', frozenset({'_ALERT_LOG_GUARD_ORIGINALS', '_REPO_GUARD_ORIGINALS'}))
NOT_CALLABLE_BUILTINS = frozenset({'True', 'False', 'None', 'Ellipsis', 'NotImplemented', '__debug__'})
APP_STDLIB = frozenset({
    '__future__', 'argparse', 'asyncio', 'collections', 'concurrent.futures', 'contextlib', 'dataclasses',
    'datetime', 'email.mime.multipart', 'email.mime.text', 'gzip', 'hashlib', 'importlib', 'io', 'itertools', 'json',
    'logging',
    'math', 'os', 're', 'shutil', 'smtplib', 'sqlite3', 'statistics', 'subprocess', 'sys', 'threading', 'time',
    'traceback', 'types', 'typing', 'warnings', 'zoneinfo'})
TEST_STDLIB = frozenset({
    'ast', 'asyncio', 'atexit', 'builtins', 'collections', 'contextlib', 'datetime', 'glob', 'gzip', 'hashlib',
    'importlib', 'inspect', 'io', 'json', 'logging', 'math', 'os', 'pathlib', 're', 'runpy', 'shutil', 'smtplib',
    'sqlite3', 'subprocess', 'sys', 'tempfile', 'threading', 'time', 'types', 'unittest.mock', 'zoneinfo'})
DYNAMIC_RULE = ('P34 调了反射或动态执行（exec、eval、compile、vars、globals、locals、__import__、breakpoint、'
                'getfixturevalue 一律不用; getattr / hasattr / setattr / delattr 不对引入的模块与类、加载调用的结果或下标取值用, '
                '属性名不写双下划线名）')
DUNDER_RULE = ('P34 双下划线属性不在允许清单（只读 __name__、__qualname__、__module__、__cause__; 同名方法里转调同名的那一个; '
               '启动方式测试另许 <模块>.__file__; 单独的名字只许 __name__、__file__; 用字符串下标取与 monkeypatch.setattr / delattr '
               '的属性名写双下划线名的同样算, 下标只许读上面四个, 告警工具契约测试另许 monkeypatch.setattr 改 __name__, __spec__ 另按它那条）')
SYS_MODULES_RULE = 'P34 sys.modules 不是 monkeypatch.setitem / monkeypatch.delitem 的第一个实参'
LITERAL_JOIN_RULE = ("P34 把字面量拼成一个（'a' + 'b'、只含字面量的 f 串、两个字面列表或元组相加、字面量 % 字面量、"
                     "字面分隔符 join 字面列表; 要什么值直接写成一个字面量）")
ALIAS_RULE = ('P34 引入写法不在允许清单（项目子模块只写 import <包路径> as <末段>, 不写 from <包> import <模块> 与不起别名的 '
              'import <包>.<模块>; 别的别名只许 pandas as pd、numpy as np、pandas_market_calendars as mcal; '
              'from 引入函数、类与常量不起别名）')
REBIND_RULE = ('P34 把内置函数与类、模块、库里的函数与类另绑名字（下标、属性、解包与装进列表字典元组同样算; '
               '加载调用的结果装进容器同样算; 直接写原名; 替身要转调原函数只写 '
               'real_<原名> = <原对象>）')
REAL_CALL_RULE = ('P34 转调原函数的写法不对（real_<原名> 只在替身函数里调, 实参只原样转交替身自己收到的参数'
                  '（默认值不是字面量的参数不算）, 不写字面量实参; 时间替身让出一次只写 real_sleep(0)）')
YIELD_ONCE_CALL = 'real_sleep'
STDLIB_RULE = ('P34 引入了允许清单以外的标准库模块（app/ 只引 APP_STDLIB、tests/ 只引 TEST_STDLIB 里的模块与其子模块, '
               '清单在本脚本里; 要用别的先改清单）')


def _stdlib_import_ok(dotted, allowed):
    parts = dotted.split('.')
    return any('.'.join(parts[:i]) in allowed for i in range(1, len(parts) + 1))


def _stdlib_lines(tree, is_test):
    allowed = TEST_STDLIB if is_test else APP_STDLIB
    lines = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            names = [a.name for a in n.names]
        elif isinstance(n, ast.ImportFrom) and not n.level and n.module:
            names = [n.module] if _stdlib_import_ok(n.module, allowed) else [
                f'{n.module}.{a.name}' for a in n.names]
        else:
            continue
        if any(x.split('.')[0] in sys.stdlib_module_names and not _stdlib_import_ok(x, allowed) for x in names):
            lines.append(n.lineno)
    return lines


def _project_module(wt, dotted):
    return dotted.split('.')[0] not in sys.stdlib_module_names and _is_app_module(wt, dotted)


def _alias_lines(tree, wt):
    lines = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            bad = [a for a in n.names if a.asname and (a.name, a.asname) not in IMPORT_ALIASES_OK
                   and not ('.' in a.name and a.asname == a.name.split('.')[-1])]
            bad += [a for a in n.names if not a.asname and '.' in a.name and _project_module(wt, a.name)]
        elif isinstance(n, ast.ImportFrom):
            bad = [a for a in n.names if a.asname or (
                n.module and not n.level and _project_module(wt, f'{n.module}.{a.name}'))]
        else:
            continue
        if bad:
            lines.append(n.lineno)
    return lines


def _import_kinds(tree, wt):
    kinds = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                bound = a.asname or a.name.split('.')[0]
                kinds[bound] = (
                    'appmodule' if _is_app_module(wt, a.name if a.asname else a.name.split('.')[0]) else 'module')
                kinds['module', bound] = a.name if a.asname else bound
        elif isinstance(n, ast.ImportFrom) and n.module and not n.level:
            app = _is_app_module(wt, n.module)
            for a in n.names:
                name = a.asname or a.name
                if _is_app_module(wt, f'{n.module}.{a.name}'):
                    kinds[name] = 'appmodule'
                elif not app and a.name in sys.stdlib_module_names:
                    kinds[name] = 'module'
                else:
                    kinds[name] = 'app' if app else 'lib'
    return kinds


def _loaded_module_bindings(node, loaded):
    bindings = [(target.id, (isinstance(value, ast.Call) and _call_name(value) in (
        'import_module', NUMERIC_LOADER[1])) or (isinstance(value, ast.Name) and value.id in loaded))
                for target, value in _rebind_pairs(node)
                for target, value in _probe_assignment_pairs(target, value) if isinstance(target, ast.Name)]
    for name, is_module in bindings:
        if is_module:
            loaded.add(name)
        else:
            loaded.discard(name)


def _loaded_scope_kinds(scope, loaded):
    nodes = list(_own_nodes(scope))
    events = [(node.lineno, node.col_offset, 0, index, node) for index, node in enumerate(nodes)
              if hasattr(node, 'lineno')]
    events += [(node.end_lineno, node.end_col_offset, 1, index, node) for index, node in enumerate(nodes)
               if _rebind_pairs(node)]
    mapping = {}
    for _, _, binding, _, node in sorted(events):
        if binding:
            _loaded_module_bindings(node, loaded)
        else:
            mapping[id(node)] = frozenset(loaded)
    return mapping, loaded


def _loaded_module_kinds(tree):
    mapping, globals_ = _loaded_scope_kinds(tree, set())
    for scope in (node for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))):
        locals_ = {node.id for node in _own_nodes(scope) if isinstance(node, ast.Name)
                   and isinstance(node.ctx, (ast.Store, ast.Del))}
        args = scope.args
        params = args.posonlyargs + args.args + args.kwonlyargs + [args.vararg, args.kwarg]
        locals_.update(arg.arg for arg in params if arg is not None)
        own, _ = _loaded_scope_kinds(scope, globals_ - locals_)
        mapping.update(own)
    return mapping


def _chain_root(node):
    while isinstance(node, ast.Attribute):
        node = node.value
    return node


def _reflect_bad(call, kinds):
    if not (isinstance(call.func, ast.Name) and call.func.id in REFLECT_CALLS and call.args):
        return False
    target, root = call.args[0], _chain_root(call.args[0])
    if isinstance(root, (ast.Call, ast.Subscript)) or (isinstance(root, ast.Name) and root.id in kinds):
        return True
    return len(call.args) > 1 and _literal_str(call.args[1]) and call.args[1].value.startswith('__') and (
        target is not None)


def _static_str(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return True
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _static_str(node.left) and _static_str(node.right)
    return isinstance(node, ast.JoinedStr) and all(
        isinstance(v, ast.Constant) or (isinstance(v, ast.FormattedValue) and _literal_str(v.value)
                                        and v.format_spec is None)
        for v in node.values)


def _literal_display(node):
    return isinstance(node, (ast.List, ast.Tuple)) and all(isinstance(e, ast.Constant) for e in node.elts)


def _literal_join(n, parents):
    parent = parents.get(id(n))
    if isinstance(parent, ast.BinOp) and _literal_join(parent, parents):
        return False
    if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
        return (_static_str(n.left) and _static_str(n.right)) or (
            _literal_display(n.left) and _literal_display(n.right))
    if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Mod):
        return _static_str(n.left) and (isinstance(n.right, ast.Constant) or _literal_display(n.right))
    if isinstance(n, ast.JoinedStr):
        return bool(n.values) and any(isinstance(v, ast.FormattedValue) for v in n.values) and _static_str(n)
    return (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == 'join'
            and _literal_str(n.func.value) and len(n.args) == 1 and _literal_display(n.args[0]))


def _innermost_function(n, parents):
    node = parents.get(id(n))
    while node is not None and not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
        node = parents.get(id(node))
    return node


DUNDER_DELIMITER_WIDTH = 4


def _is_dunder_str(node):
    return (_literal_str(node) and len(node.value) > DUNDER_DELIMITER_WIDTH
            and node.value.startswith('__') and node.value.endswith('__'))


def _string_dunder_bad(n, receivers, contract):
    if isinstance(n, ast.Subscript) and _is_dunder_str(n.slice) and n.slice.value != SPEC_KEY:
        return not (isinstance(n.ctx, ast.Load) and n.slice.value in DUNDERS_OK)
    return (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ('setattr', 'delattr')
            and isinstance(n.func.value, ast.Name) and n.func.value.id in receivers and len(n.args) > 1
            and _is_dunder_str(n.args[1]) and n.args[1].value != SPEC_KEY
            and not (contract and n.func.attr == 'setattr' and n.args[1].value == '__name__'))


def _dunder_ok(n, parents, startup):
    if n.attr in DUNDERS_OK:
        return True
    fn = _innermost_function(n, parents)
    if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) and fn.name == n.attr:
        return True
    return startup and n.attr == MODULE_FILE_ATTR


def _sys_modules_ok(n, parents, receivers, startup):
    parent = parents.get(id(n))
    if (isinstance(parent, ast.Call) and isinstance(parent.func, ast.Attribute)
            and parent.func.attr in ('setitem', 'delitem') and isinstance(parent.func.value, ast.Name)
            and parent.func.value.id in receivers and bool(parent.args) and parent.args[0] is n):
        return True
    if not startup:
        return False
    if isinstance(parent, ast.Attribute) and parent.attr == 'get':
        call = parents.get(id(parent))
        return isinstance(call, ast.Call) and call.func is parent
    return (isinstance(parent, ast.Compare) and parent.left is not n and len(parent.ops) == 1
            and isinstance(parent.ops[0], (ast.In, ast.NotIn)))


def _rebind_bad(value, target, kinds):
    if isinstance(value, ast.Call):
        return not isinstance(target, ast.Name) and _call_name(value) in ('import_module', NUMERIC_LOADER[1])
    if isinstance(value, ast.Name):
        name, bad = value.id, (value.id in BUILTIN_NAMES and value.id not in NOT_CALLABLE_BUILTINS
                               and value.id not in kinds) or kinds.get(value.id) in ('module', 'appmodule')
        bad = bad or (kinds.get(value.id) == 'lib' and not value.id.isupper())
    elif isinstance(value, ast.Attribute):
        root = _chain_root(value)
        name = value.attr
        bad = (isinstance(root, ast.Name) and kinds.get(root.id) in ('module', 'lib')
               and not (value.attr.isupper() or value.attr in CONSTANT_ATTRS))
    else:
        return False
    if not bad:
        return False
    if not isinstance(target, ast.Name):
        return ((isinstance(value, ast.Name) and kinds.get(value.id) in ('module', 'appmodule'))
                or (isinstance(value, ast.Attribute) and _stored_function(value, kinds)))
    return target.id != f'{REAL_PREFIX}{name}'


@functools.cache
def _module_attr_is_function(module, attrs):
    try:
        obj = importlib.import_module(module)
        for attr in attrs:
            obj = getattr(obj, attr)
    except (ImportError, AttributeError):
        return False
    return callable(obj) and not isinstance(obj, type)


def _stored_function(value, kinds):
    chain = []
    node = value
    while isinstance(node, ast.Attribute):
        chain.insert(0, node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return False
    kind = kinds.get(node.id)
    if kind == 'module':
        return _module_attr_is_function(kinds.get(('module', node.id), node.id), tuple(chain))
    return kind == 'lib' and chain[-1][:1].islower()


def _rebind_pairs(n):
    if isinstance(n, ast.Assign):
        return [(t, n.value) for t in n.targets]
    if isinstance(n, (ast.AnnAssign, ast.NamedExpr)) and n.value is not None:
        return [(n.target, n.value)]
    return []


def _unpack_pairs(target, value):
    if isinstance(target, (ast.Tuple, ast.List)) and isinstance(value, (ast.Tuple, ast.List)) and (
            len(target.elts) == len(value.elts)):
        return [p for t, v in zip(target.elts, value.elts, strict=True) for p in _unpack_pairs(t, v)]
    if isinstance(value, ast.Dict):
        return [p for v in value.values for p in _unpack_pairs(value, v)]
    if isinstance(value, (ast.Tuple, ast.List, ast.Set)):
        return [p for v in value.elts for p in _unpack_pairs(value, v)]
    return [(target, value)]


def _real_call_ok(call, parents):
    fn = _innermost_function(call, parents)
    if fn is None:
        return False
    if (call.func.id == YIELD_ONCE_CALL and not call.keywords and len(call.args) == 1
            and isinstance(call.args[0], ast.Constant) and type(call.args[0].value) is int and call.args[0].value == 0):
        return True
    args = fn.args
    positional = args.posonlyargs + args.args
    defaults = [None] * (len(positional) - len(args.defaults)) + list(args.defaults)
    pairs = list(zip(positional, defaults, strict=True)) + list(zip(args.kwonlyargs, args.kw_defaults, strict=True))
    params = {a.arg for a, d in pairs if d is None or isinstance(d, ast.Constant) or (
        isinstance(d, ast.UnaryOp) and isinstance(d.op, (ast.USub, ast.UAdd)) and isinstance(d.operand, ast.Constant))}
    params |= {a.arg for a in (args.vararg, args.kwarg) if a is not None}

    def ok(v):
        if isinstance(v, ast.Starred):
            v = v.value
        return isinstance(v, ast.Name) and v.id in params
    return all(ok(a) for a in call.args) and all(ok(kw.value) for kw in call.keywords)


def _class_dunder_def(n, parents):
    stmt = parents.get(id(n))
    return (isinstance(n.ctx, ast.Store) and isinstance(stmt, (ast.Assign, ast.AnnAssign))
            and isinstance(parents.get(id(stmt)), ast.ClassDef))


def _dynamic_node_rules(n, parents, kinds, startup, receivers):
    rules = []
    if isinstance(n, ast.Call):
        f = n.func
        if (isinstance(f, ast.Name) and f.id in DYNAMIC_CALLS and f.id not in kinds) or (
                isinstance(f, ast.Attribute) and (f.attr in DYNAMIC_ATTR_CALLS
                                                  or (f.attr in DYNAMIC_CALLS and _dotted_name(f.value) == 'builtins'))):
            rules.append(DYNAMIC_RULE)
        if _reflect_bad(n, kinds):
            rules.append(DYNAMIC_RULE)
        if isinstance(f, ast.Name) and f.id.startswith(REAL_PREFIX) and not _real_call_ok(n, parents):
            rules.append(REAL_CALL_RULE)
    if isinstance(n, ast.Attribute) and n.attr.startswith('__') and n.attr.endswith('__') and not (
            _dunder_ok(n, parents, startup)):
        rules.append(DUNDER_RULE)
    if (isinstance(n, ast.Name) and n.id.startswith('__') and n.id.endswith('__') and n.id not in DUNDER_NAMES_OK
            and not _class_dunder_def(n, parents)):
        rules.append(DUNDER_RULE)
    if isinstance(n, ast.Attribute) and _dotted_name(n) == 'sys.modules' and not _sys_modules_ok(
            n, parents, receivers, startup):
        rules.append(SYS_MODULES_RULE)
    if _literal_join(n, parents):
        rules.append(LITERAL_JOIN_RULE)
    if any(_rebind_bad(value, target, kinds) for t, v in _rebind_pairs(n) for target, value in _unpack_pairs(t, v)):
        rules.append(REBIND_RULE)
    return rules


def _guard_original_nodes(rel, tree):
    return {id(v) for n in tree.body if rel == GUARD_ORIGINALS[0] and isinstance(n, ast.Assign)
            and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name)
            and n.targets[0].id in GUARD_ORIGINALS[1] for v in ast.walk(n)}


def check_dynamic_forms(rel, tree, wt, is_test, block):
    parents = _parent_map(tree)
    kinds = _import_kinds(tree, wt)
    loaded = _loaded_module_kinds(tree)
    startup = _startup_test_file(rel)
    receivers = _monkeypatch_receivers(tree)
    found = {(ALIAS_RULE, ln) for ln in _alias_lines(tree, wt)}
    found |= {(STDLIB_RULE, ln) for ln in _stdlib_lines(tree, is_test)}
    guard_originals = _guard_original_nodes(rel, tree)
    for n in ast.walk(tree):
        if id(n) in guard_originals:
            continue
        node_kinds = {**kinds, **dict.fromkeys(loaded.get(id(n), ()), 'module')}
        found |= {(rule, n.lineno) for rule in _dynamic_node_rules(n, parents, node_kinds, startup, receivers)}
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name in EXIT_METHODS and _exit_returns_value(n):
            found.add(('P27 自写的 __exit__ 写了 return（只许不返回: 裸 return、return None、return False 与真值同样算; '
                       '包装别的对象时另许原样返回被包装对象同名方法的结果）', n.lineno))
    found |= {(DUNDER_RULE, n.lineno) for n in ast.walk(tree) if id(n) not in guard_originals
              and _string_dunder_bad(n, receivers, rel == SPEC_CONTRACT_TEST)}
    found |= {(SPEC_RULE, n.lineno) for n in ast.walk(tree)
              if isinstance(n, ast.Constant) and n.value == SPEC_KEY and not _spec_key_ok(rel, n, parents)}
    block.extend((rule, f'{rel}:{line}') for rule, line in sorted(found, key=lambda x: (x[1], x[0])))


def _module_spec_call(node):
    return (isinstance(node, ast.Call) and _dotted_name(node.func) == SPEC_FACTORY and not node.keywords
            and len(node.args) == SAMPLE_PAIR_ARGS and (_literal_str(node.args[0]) or isinstance(node.args[0], ast.Name))
            and isinstance(node.args[1], ast.Constant) and node.args[1].value is None)


def _spec_setattr(call, key):
    return (isinstance(call, ast.Call) and _dotted_name(call.func) == 'monkeypatch.setattr' and not call.keywords
            and len(call.args) == SPEC_SETATTR_ARGS and call.args[1] is key
            and (_module_spec_call(call.args[2])
                 or (isinstance(call.args[2], ast.Constant) and call.args[2].value is None)))


def _globals_key(node, frame, key):
    return (isinstance(node, ast.Subscript) and isinstance(node.value, ast.Attribute) and node.value.attr == 'f_globals'
            and ast.unparse(node.value.value) == frame and _literal_str(node.slice) and node.slice.value == key)


def _spec_pick(node, spec, frame):
    return (isinstance(node, ast.IfExp) and isinstance(node.body, ast.Attribute) and node.body.attr == 'name'
            and isinstance(node.body.value, ast.Name) and node.body.value.id == spec
            and isinstance(node.test, ast.Compare) and isinstance(node.test.left, ast.Name) and node.test.left.id == spec
            and len(node.test.ops) == 1 and isinstance(node.test.ops[0], ast.IsNot)
            and isinstance(node.test.comparators[0], ast.Constant) and node.test.comparators[0].value is None
            and _globals_key(node.orelse, frame, '__name__'))


def _spec_read_ok(sub, parents):
    bind = parents.get(id(sub))
    fn = _innermost_function(sub, parents)
    if not (_globals_key(sub, ast.unparse(sub.value.value), SPEC_KEY) and isinstance(bind, ast.Assign)
            and bind.value is sub and len(bind.targets) == 1 and isinstance(bind.targets[0], ast.Name) and fn is not None):
        return False
    spec, frame = bind.targets[0].id, ast.unparse(sub.value.value)
    picks = [n for n in ast.walk(fn) if isinstance(n, ast.Assign) and len(n.targets) == 1
             and isinstance(n.targets[0], ast.Name) and _spec_pick(n.value, spec, frame)]
    uses = [n for n in ast.walk(fn) if isinstance(n, ast.Name) and n.id == spec and isinstance(n.ctx, ast.Load)]
    return len(picks) == 1 and len(uses) == SAMPLE_PAIR_ARGS


def _spec_key_ok(rel, key, parents):
    sub = parents.get(id(key))
    if rel == SPEC_HOME:
        return isinstance(sub, ast.Subscript) and sub.slice is key and _spec_read_ok(sub, parents)
    return rel == SPEC_CONTRACT_TEST and _spec_setattr(sub, key)


def check_any_py(rel, path, block, wt, app_index, refs=None):
    tree, _ = parse(path)
    if tree is None:
        raise Unjudgeable(f'{rel} 解析失败，无法判定')
    if rel.split('/')[0] == 'tests':
        check_test_rules(rel, tree, wt, app_index[1], block)
    else:
        check_prod_rules(rel, tree, block)
    _check_write_tx_paths(rel, path, tree, wt, block)
    check_banned_tools(rel, path, block)
    check_code_hygiene(rel, path, tree, wt, block)
    check_import_paths(rel, tree, wt, block)
    check_loader_forms(rel, tree, block)
    fn = os.path.basename(path)
    is_test = rel.split('/')[0] == 'tests'
    check_dynamic_forms(rel, tree, wt, is_test, block)
    check_module_table(rel, tree, block)
    with open(path, encoding='utf-8') as fh:
        lines = fh.read().splitlines()

    handler_scope = (fn, _entry_function_names(tree), _function_owner(tree), _exception_constants(tree))
    throttle_names = {}
    check_module_forms(rel, tree, fn, is_test, block)
    for n in ast.walk(tree):
        _collect_throttle_name(n, fn, is_test, throttle_names)
        if not is_test:
            _check_broad_handler(rel, n, handler_scope, block)
            _check_single_letter_names(rel, n, fn, block)

    for name, lineno in throttle_names.items():
        block.append(('P12 业务侧自建告警节流或去重（不自建节流、去重或防抖, 重复告警交给每小时汇总按标题合并计数）', f'{rel}:{lineno}（{name}）'))

    check_comments(rel, tree, lines, is_test, block)
    check_cross_file_rules(rel, tree, is_test, refs, block, wt)

APP_PACKAGES = ('core_service', 'data_pipeline', 'web', 'tiingo')
NO_PATH_EDIT_ROOTS = ('app', 'tests')
SYS_ALLOWED_ATTRS = frozenset({'argv', 'executable', 'exit', 'float_info', 'modules', 'settrace', 'stderr', 'stdout'})
SYS_APP_ATTRS = SYS_ALLOWED_ATTRS - {'stderr', 'stdout'}
TESTS_ROOT = 'tests'
FINDER_HOME = 'web-preview/web_preview/clock.py'
PATH_PREPEND_CALLS = {'addsitedir', 'syspath_prepend'}
PATH_UNWRAP_CALLS = {'str', 'fspath', 'abspath', 'normpath', 'realpath', 'resolve', 'expanduser', 'Path'}
PATH_JOIN_CALLS = {'join', 'joinpath'}
DYNAMIC_IMPORT_CALLS = {'import_module', '__import__', 'run_module', 'spec_from_file_location'}
PATCH_MODULE_CALL = 'multiple'
PATCH_TARGET_CALLS = {'patch', PATCH_MODULE_CALL}
PATCH_TARGET_ATTRS = {'setattr', 'delattr'}
PYTHONPATH_KEY = 'PYTHONPATH'
SEARCH_PATH_TEXTS = ('sys.path', 'sys.meta_path')
SEARCH_PATH_TEXT_HOME = 'tests/conftest.py'
INSERT_ARGC = 2
APP_DIR_NAME = 'app'
PATH_TAIL_DEPTH = 10
TEMPLATE_SUFFIX = '.py.template'
SYS_FORM_RULE = ('P30 sys 的写法不在允许清单（app/ 与 tests/ 里的取用按当前脚本 MODULE_FORMS / MODULE_FORM_HOMES; 其余位置只许 import sys 后直接写 '
                 'sys.<MODULE_FORMS 里测试侧允许的属性> 与 sys.path.insert(0, 应用目录）; 不调 addsitedir / syspath_prepend）')
SEARCH_TEXT_RULE = ('P30 PYTHONPATH 字样只许出现在 tests/conftest.py'
                    '（app/ 与 tests/ 里 sys.path、sys.meta_path 字样同样只许出现在那里）')
OUTSIDE_PATH_RULE = 'P30 应用目录之外把 app/ 以外的目录加进查找路径（或判不出加的是哪个目录）'
BARE_RULE = 'P30 引用四个包内的模块没写包路径（包内的模块写完整包路径, 如 web.<模块>, 包内部互相引用也一样）'
RELATIVE_RULE = 'P30 相对引用'
STAR_SHADOW_RULE = ('P30 星号导入平台工具库之前用 from 引入的名字会被同名 .NET 系统类型盖掉'
                    '（标准库按模块全名引用, 如 import decimal 后写 decimal.Decimal）')
DOTNET_SYSTEM_NAMES = frozenset({
    'Action', 'Activator', 'Array', 'Attribute', 'Boolean', 'Buffer', 'Byte', 'Char', 'Console', 'Convert',
    'DateTime', 'Decimal', 'Delegate', 'Double', 'Enum', 'Environment', 'Exception', 'Func', 'Guid', 'Half',
    'Index', 'Int16', 'Int32', 'Int64', 'Lazy', 'Math', 'Nullable', 'Object', 'Random', 'Range', 'Single',
    'String', 'TimeSpan', 'Tuple', 'Type', 'Uri', 'Version'})
MARKER_RULE = 'P30 包目录缺包标记文件 __init__.py'


def _py_dirs(root):
    for dp, dns, names in os.walk(root):
        dns[:] = [d for d in dns if d != '__pycache__']
        if any(n.endswith('.py') for n in names):
            yield dp, names


@functools.cache
def package_layout(wt):
    app = os.path.join(wt, APP_DIR_NAME)
    top = set(APP_PACKAGES)
    if os.path.isdir(app):
        top |= {n[:-3] for n in os.listdir(app) if n.endswith('.py')}
    inner, missing = set(), []
    for pkg in APP_PACKAGES:
        for dp, names in _py_dirs(os.path.join(app, pkg)):
            inner.update(n[:-3] for n in names if n.endswith('.py') and n != '__init__.py')
            if dp != os.path.join(app, pkg):
                inner.add(os.path.basename(dp))
            if '__init__.py' not in names:
                missing.append(os.path.relpath(dp, wt))
    return frozenset(inner - top), tuple(sorted(missing))


def _string_arg(call):
    if call.args and isinstance(call.args[0], ast.Constant) and isinstance(call.args[0].value, str):
        return call.args[0].value
    return None


def _string_import_target(call):
    name = _call_name(call)
    target = _string_arg(call)
    if target is None:
        return None
    if name in DYNAMIC_IMPORT_CALLS:
        return target
    is_patch = name in PATCH_TARGET_CALLS or (name in PATCH_TARGET_ATTRS and isinstance(call.func, ast.Attribute))
    return target if is_patch and ('.' in target or name == PATCH_MODULE_CALL) else None


def _check_import_names(rel, n, inner, block):
    if isinstance(n, ast.ImportFrom) and n.level:
        if rel.split('/')[0] == APP_DIR_NAME:
            block.append((RELATIVE_RULE, f'{rel}:{n.lineno}'))
        return
    if isinstance(n, ast.Import):
        names = [a.name for a in n.names]
    elif isinstance(n, ast.ImportFrom):
        names = [n.module]
    elif isinstance(n, ast.Call):
        target = _string_import_target(n)
        names = [target] if target else []
    else:
        names = []
    for name in names:
        if name.split('.')[0] in inner:
            block.append((BARE_RULE, f'{rel}:{n.lineno}（{name}）'))
        if name.split('.')[0] == APP_DIR_NAME:
            block.append(('P8 引用带了 app. 前缀（查找路径起点就是 app/）', f'{rel}:{n.lineno}（{name}）'))


def _parent_map(tree):
    return {id(c): p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}


def _outside_insert(attr, parents, rel):
    method, call = parents.get(id(attr)), parents.get(id(parents.get(id(attr))))
    if not (isinstance(method, ast.Attribute) and method.attr == 'insert' and isinstance(call, ast.Call)
            and call.func is method and len(call.args) == INSERT_ARGC and not call.keywords
            and isinstance(call.args[0], ast.Constant) and call.args[0].value == 0
            and isinstance(parents.get(id(call)), ast.Expr)):
        return None
    if attr.attr == 'path':
        return [call.args[1]]
    return [] if attr.attr == 'meta_path' and rel == FINDER_HOME else None


def _sys_use(node, parents, rel):
    parent = parents.get(id(node))
    root = rel.split('/')[0]
    if not isinstance(node.ctx, ast.Load):
        return None
    if root in NO_PATH_EDIT_ROOTS:
        return []
    if isinstance(parent, ast.Attribute) and parent.value is node:
        if parent.attr in SYS_ALLOWED_ATTRS:
            return []
        return _outside_insert(parent, parents, rel)
    if (root == TESTS_ROOT and isinstance(parent, ast.Call) and isinstance(parent.func, ast.Attribute)
            and parent.func.attr == 'setattr' and len(parent.args) > 1 and parent.args[0] is node
            and isinstance(parent.args[1], ast.Constant) and parent.args[1].value in SYS_ALLOWED_ATTRS):
        return []
    return None


def _sys_form(n, parents, rel, is_self):
    outside = rel.split('/')[0] not in NO_PATH_EDIT_ROOTS
    if isinstance(n, ast.Import):
        return outside and any(a.name == 'sys' and a.asname for a in n.names), []
    if isinstance(n, ast.ImportFrom):
        return outside and n.module == 'sys', []
    if isinstance(n, ast.Name) and n.id == 'sys':
        added = _sys_use(n, parents, rel)
        return added is None, added or []
    if isinstance(n, ast.Attribute):
        return n.attr == 'sys', []
    if isinstance(n, ast.Call):
        return _call_name(n) in PATH_PREPEND_CALLS, []
    return isinstance(n, ast.Constant) and n.value == 'sys' and not is_self, []


def _rebound_names(n):
    if isinstance(n, ast.arg):
        return {n.arg}
    if isinstance(n, ast.withitem):
        target = n.optional_vars
    elif isinstance(n, (ast.AugAssign, ast.For, ast.AsyncFor, ast.comprehension, ast.NamedExpr)):
        target = n.target
    else:
        return set()
    return {m.id for m in ast.walk(target) if isinstance(m, ast.Name)} if target is not None else set()


def _single_assignments(tree):
    seen, dropped = defaultdict(list), set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Assign):
            for t in n.targets:
                if isinstance(t, ast.Name):
                    seen[t.id].append(n.value)
        elif isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name) and n.value is not None:
            seen[n.target.id].append(n.value)
        dropped |= _rebound_names(n)
    return {k: v[0] for k, v in seen.items() if len(v) == 1 and k not in dropped}


def _path_step(node, assigns):
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        return node.right
    if isinstance(node, ast.Name):
        return assigns.get(node.id)
    if isinstance(node, ast.Call):
        name = _call_name(node)
        if name in PATH_JOIN_CALLS | PATH_UNWRAP_CALLS and node.args:
            return node.args[-1]
        if name in PATH_UNWRAP_CALLS and isinstance(node.func, ast.Attribute):
            return node.func.value
    return None


def _path_tail(node, assigns):
    for _ in range(PATH_TAIL_DEPTH):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            tails = {p.rstrip('/').rsplit('/', 1)[-1] for p in node.value.split(os.pathsep)}
            return tails.pop() if len(tails) == 1 else None
        node = _path_step(node, assigns)
        if node is None:
            return None
    return None


def _raises_import_error(expr):
    if not (isinstance(expr, ast.Call) and _call_name(expr) == 'raises' and expr.args):
        return False
    names = {m.id if isinstance(m, ast.Name) else m.attr
             for m in ast.walk(expr.args[0]) if isinstance(m, (ast.Name, ast.Attribute))}
    return bool(names & IMPORT_ERRORS)


def _expected_import_failures(tree):
    nodes = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.With, ast.AsyncWith)) and any(_raises_import_error(i.context_expr) for i in n.items):
            nodes.update(id(m) for stmt in n.body for m in ast.walk(stmt))
    return nodes


def check_import_paths(rel, tree, wt, block):
    inner = package_layout(wt)[0]
    outside = rel.split('/')[0] not in NO_PATH_EDIT_ROOTS
    is_self = os.path.realpath(os.path.join(wt, rel)) == os.path.realpath(__file__)
    texts = () if is_self or rel == SEARCH_PATH_TEXT_HOME else (PYTHONPATH_KEY,) + (() if outside else SEARCH_PATH_TEXTS)
    assigns = _single_assignments(tree) if outside else None
    parents = _parent_map(tree)
    expected_failures = _expected_import_failures(tree)
    for n in ast.walk(tree):
        if id(n) not in expected_failures:
            _check_import_names(rel, n, inner, block)
        bad, added = _sys_form(n, parents, rel, is_self)
        if bad:
            block.append((SYS_FORM_RULE, f'{rel}:{n.lineno}'))
        text = n.value if isinstance(n, ast.Constant) and isinstance(n.value, str) else getattr(n, 'arg', None)
        if isinstance(n, (ast.Constant, ast.keyword)) and text and any(t in text for t in texts):
            block.append((SEARCH_TEXT_RULE, f'{rel}:{n.lineno}'))
        if any(_path_tail(a, assigns) != APP_DIR_NAME for a in added):
            block.append((OUTSIDE_PATH_RULE, f'{rel}:{n.lineno}'))


def _startup_test_file(rel):
    return rel.split('/')[0] == TESTS_ROOT and (_is_entry_contract(rel) or _declared_test_entry(rel) in STARTUP_ENTRIES)


def _loader_call_ok(attr, call, startup, static):
    if not (isinstance(call, ast.Call) and call.func is attr):
        return False
    owner = attr.value.id
    if owner == 'importlib' and attr.attr == 'import_module':
        target = call.args[0].value.split('.')[0] if call.args and _literal_str(call.args[0]) else None
        return (len(call.args) == 1 and not call.keywords and static(call.args[0])
                and target not in sys.stdlib_module_names)
    if owner != 'runpy' or not startup or attr.attr != 'run_module' or len(call.args) != 1:
        return False
    main_only = (len(call.keywords) == 1 and call.keywords[0].arg == 'run_name'
                 and isinstance(call.keywords[0].value, ast.Constant) and call.keywords[0].value.value == RUN_MAIN)
    return main_only and _literal_str(call.args[0])


def _find_spec_ok(attr, parents):
    finder = parents.get(id(attr))
    method = parents.get(id(finder))
    call = parents.get(id(method))
    return (attr.attr == 'machinery' and isinstance(finder, ast.Attribute) and finder.attr == 'PathFinder'
            and isinstance(method, ast.Attribute) and method.attr == 'find_spec' and isinstance(call, ast.Call)
            and call.func is method and len(call.args) == 1 and not call.keywords and _literal_str(call.args[0]))


def _module_spec_ok(attr, parents):
    factory = parents.get(id(attr))
    call = parents.get(id(factory))
    setter = parents.get(id(call))
    return (attr.attr == 'machinery' and isinstance(factory, ast.Attribute) and isinstance(call, ast.Call)
            and call.func is factory and _module_spec_call(call) and isinstance(setter, ast.Call)
            and len(setter.args) == SPEC_SETATTR_ARGS and setter.args[2] is call
            and _literal_str(setter.args[1]) and setter.args[1].value == SPEC_KEY and _spec_setattr(setter, setter.args[1]))


DISTRIBUTION_VERSION_HOMES = frozenset({'app/trading_calendar.py'})


def _distribution_version_import_ok(n, rel):
    return (rel in DISTRIBUTION_VERSION_HOMES
            and isinstance(n, ast.ImportFrom) and n.module == 'importlib.metadata'
            and [a.name for a in n.names] == ['version'] and not any(a.asname for a in n.names))


def _loader_import_bad(n, startup, spec_test, rel):
    if isinstance(n, ast.Import):
        ok_names = ({'importlib'} | ({'importlib.machinery', 'runpy'} if startup else set())
                    | ({'importlib.machinery'} if spec_test else set()))
        return any(a.name.split('.')[0] in ('importlib', 'runpy') and (a.asname or a.name not in ok_names)
                   for a in n.names)
    return (isinstance(n, ast.ImportFrom) and bool(n.module) and n.module.split('.')[0] in ('importlib', 'runpy')
            and not _distribution_version_import_ok(n, rel))


def _loader_form_lines(rel, tree):
    parents, owner = _parent_map(tree), _function_owner(tree)
    startup = _startup_test_file(rel)
    test_side = rel.split('/')[0] == TESTS_ROOT
    params_of = _parametrize_names(tree)
    fn_of = {id(c): fn for fn in ast.walk(tree) if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef))
             for c in ast.walk(fn)}
    spec_test = rel == SPEC_CONTRACT_TEST
    lines = []
    for n in ast.walk(tree):
        if _loader_import_bad(n, startup, spec_test, rel) or (isinstance(n, ast.Name) and n.id == '__import__'):
            lines.append(n.lineno)
        elif isinstance(n, ast.Name) and n.id in ('importlib', 'runpy') and isinstance(n.ctx, ast.Load):
            attr = parents.get(id(n))
            if not isinstance(attr, ast.Attribute):
                lines.append(n.lineno)
                continue
            free = (rel, owner.get(id(n))) in (NUMERIC_LOADER, DB_PATHS_HOME)
            fn = fn_of.get(id(n))
            params = params_of.get(id(fn), set()) if fn is not None else set()
            ok = (_loader_call_ok(attr, parents.get(id(attr)), startup,
                                  lambda arg, params=params, free=free: free or _static_name_arg(arg, params))
                  or (startup and n.id == 'importlib' and _find_spec_ok(attr, parents))
                  or (spec_test and n.id == 'importlib' and _module_spec_ok(attr, parents)))
            if ok and test_side and not (startup or free) and attr.attr == 'import_module':
                ok = _test_import_module_ok(parents.get(id(attr)), fn)
            if not ok:
                lines.append(n.lineno)
    return lines


def _test_import_module_ok(call, fn):
    arg = call.args[0]
    if _literal_str(arg) and not all(part.isidentifier() for part in arg.value.split('.')):
        return True
    return fn is not None and any(_sys_modules_delitem(c) and ast.unparse(c.args[1]) == ast.unparse(arg)
                                  for c in _walk_no_defs(fn))


def check_loader_forms(rel, tree, block):
    root = rel.split('/')[0]
    if root not in NO_PATH_EDIT_ROOTS:
        return
    prefix = 'T2' if root == TESTS_ROOT else 'P30'
    block.extend((f'{prefix} {LOADER_RULE}', f'{rel}:{line}') for line in sorted(set(_loader_form_lines(rel, tree))))


def check_package_markers(wt, block):
    for d in package_layout(wt)[1]:
        block.append((MARKER_RULE, d))


REF_TEXT_ROOTS = ('app', 'infra', 'tools')
REF_TEXT_SUFFIXES = ('.html', '.js', '.sh', '.yml', '.yaml', '.txt', '.json', '.cron', '.conf', '.ini')
REF_PY_ROOTS = ('app', 'tools', 'tests')
TRANSPARENT_DECORATORS = {'staticmethod', 'classmethod', 'property', 'cached_property', 'lru_cache',
                          'cache', 'contextmanager', 'asynccontextmanager', 'wraps', 'setter'}
UNUSED_EXEMPT = {'main'}
IDENT = re.compile(r'[A-Za-z_]\w*')
DOTTED_IDENT = re.compile(r'[A-Za-z_]\w*(\.[A-Za-z_0-9]\w*)*')
TMP_ROOTS = frozenset({'tmp_path', 'tmp_path_factory'})
PATH_DERIVE_METHODS = frozenset({'glob', 'rglob', 'iterdir', 'joinpath', 'with_suffix', 'with_name', 'with_stem',
                                 'resolve', 'absolute', 'mktemp', 'getbasetemp', 'expanduser'})
PATH_WRAP_CALLS = frozenset({'str', 'Path', 'fspath', 'join', 'sorted', 'list', 'next', 'iter', 'tuple', 'abspath',
                             'realpath', 'normpath', 'glob'})
FILE_READ_METHODS = frozenset({'open', 'read_text', 'read_bytes', 'open_resource', 'open_instance_resource'})
DATA_READ_MODULES = frozenset({'pd', 'pandas', 'np', 'numpy'})
DATA_LOAD_CALLS = frozenset({'load', 'loadtxt', 'genfromtxt', 'fromfile'})
IN_MEMORY_BUFFERS = frozenset({'io.StringIO', 'io.BytesIO'})
CONFTEST_FILE = 'conftest.py'
SETATTR_ARGC = 3
INSPECT_ATTRS = frozenset({'signature', 'isfunction'})
SOURCE_READ_RULE = ('T20 测试读文件的写法不在允许清单（只用 Path.read_text / read_bytes, 路径要能追到 tmp_path: '
                    '同一函数里的局部名、夹具返回值与辅助函数实参都算; '
                    '读应用源码与模板改成断言行为; '
                    '见 packs/python-web/rules/testing-standards.md '
                    '的 测什么不测什么）')
SAMPLE_UNSET_MIN = 1e300
SOURCE_COPY_CALLS = frozenset({'copytree', 'copy_app_tree', 'copyfile', 'copy', 'copy2'})
WEB_COMMENT_PATTERNS = (
    re.compile(r'<!--(.*?)-->', re.DOTALL),
    re.compile(r'\{#(.*?)#\}', re.DOTALL),
    re.compile(r'/\*(.*?)\*/', re.DOTALL),
)
JS_LINE_COMMENT = re.compile(r'^\s*//(.*)$', re.MULTILINE)
WEB_SUFFIXES = ('.html', '.css', '.js')
def _py_files(wt, roots):
    for root in roots:
        for dp, _, names in os.walk(os.path.join(wt, root)):
            if '__pycache__' in dp:
                continue
            for name in names:
                if name.endswith('.py'):
                    yield os.path.join(dp, name)


def _dotted_name(node):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    return '.'.join([node.id, *reversed(parts)]) if isinstance(node, ast.Name) else None


def _module_bindings(tree):
    modules = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                local = a.asname or a.name.split('.')[0]
                modules[local] = a.name if a.asname else local
        elif isinstance(n, ast.ImportFrom) and n.module:
            modules.update({a.asname or a.name: f'{n.module}.{a.name}' for a in n.names})
        elif (isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name)
              and isinstance(n.value, ast.Call) and _call_name(n.value) == 'import_module' and n.value.args
              and isinstance(n.value.args[0], ast.Constant) and isinstance(n.value.args[0].value, str)):
            modules[n.targets[0].id] = n.value.args[0].value
    return modules


def _names_referenced(tree):
    modules = _module_bindings(tree)
    pairs, attrs, strings = set(), set(), set()
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and n.module:
            pairs.update((n.module, a.name) for a in n.names)
        elif isinstance(n, ast.Attribute):
            attrs.add(n.attr)
            owner = _dotted_name(n.value)
            head = owner.split('.')[0] if owner else None
            if head in modules:
                pairs.add(('.'.join([modules[head], *owner.split('.')[1:]]), n.attr))
        elif isinstance(n, ast.Constant) and isinstance(n.value, str) and DOTTED_IDENT.fullmatch(n.value):
            strings.add(n.value.rsplit('.', 1)[-1])
    return pairs, attrs, strings


def build_reference_index(wt):
    pairs, attrs, texts, tests = set(), set(), set(), set()
    for path in _py_files(wt, REF_PY_ROOTS):
        tree, _ = parse(path)
        if tree is None:
            raise Unjudgeable(f'{os.path.relpath(path, wt)} 解析失败，无法判定')
        got_pairs, got_attrs, got_strings = _names_referenced(tree)
        if os.path.relpath(path, wt).split(os.sep)[0] == 'tests':
            tests |= {name for _, name in got_pairs} | got_attrs | got_strings
            tests |= {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        else:
            pairs |= got_pairs
            attrs |= got_attrs
            texts |= got_strings
    text_paths = [os.path.join(wt, f) for f in os.listdir(wt) if f.endswith(REF_TEXT_SUFFIXES)]
    for root in REF_TEXT_ROOTS:
        for dp, _, names in os.walk(os.path.join(wt, root)):
            text_paths.extend(os.path.join(dp, n) for n in names if n.endswith(REF_TEXT_SUFFIXES))
    for path in text_paths:
        try:
            with open(path, encoding='utf-8', errors='replace') as fh:
                texts |= set(IDENT.findall(fh.read()))
        except OSError as e:
            raise Unjudgeable(f'{os.path.relpath(path, wt)} 读不到: {e}') from e
    return pairs, attrs, texts, tests


def _decorator_name(dec):
    target = dec.func if isinstance(dec, ast.Call) else dec
    if isinstance(target, ast.Attribute):
        return target.attr
    return target.id if isinstance(target, ast.Name) else ''


def _defined_functions(tree):
    for n in tree.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield n, False
        elif isinstance(n, ast.ClassDef) and all(
                isinstance(b, ast.Name) and b.id == 'object' for b in n.bases):
            yield from ((m, True) for m in n.body if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)))


def _module_dotted(rel):
    parts = rel[:-3].split('/')
    parts = parts[:-1] if parts[-1] == '__init__' else parts
    return '.'.join(parts[1:] if parts[0] == APP_DIR_NAME else parts)


def check_unused_functions(rel, tree, refs, block):
    pairs, attrs, texts, test_refs = refs
    dotted = _module_dotted(rel)
    own = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}
    for fn, is_method in _defined_functions(tree):
        name = fn.name
        if (name in UNUSED_EXEMPT or (name.startswith('__') and name.endswith('__'))
                or any(_decorator_name(d) not in TRANSPARENT_DECORATORS for d in fn.decorator_list)):
            continue
        used = name in texts or (name in attrs if is_method else (dotted, name) in pairs or name in own)
        if used:
            continue
        kind = '只有测试在调' if name in test_refs else '全项目没人调用'
        block.append((f'P28 生产函数{kind}（删掉它, 连同只为它写的测试; 见 packs/python-web/rules/coding-standards.md 的 删和加的对称检查）',
                      f'{rel}:{fn.lineno}（{name}）'))


def _own_nodes(fn):
    stack = list(ast.iter_child_nodes(fn))
    while stack:
        n = stack.pop()
        yield n
        if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            stack.extend(ast.iter_child_nodes(n))


def _function_bindings(fn):
    assigned, key_writes, loops, tuples = defaultdict(list), [], [], []
    for n in ast.walk(fn):
        if isinstance(n, (ast.Assign, ast.AnnAssign)) and n.value is not None:
            for tg in n.targets if isinstance(n, ast.Assign) else [n.target]:
                if isinstance(tg, ast.Name):
                    assigned[tg.id].append(n.value)
                elif isinstance(tg, ast.Subscript) and isinstance(tg.value, ast.Name) and isinstance(
                        tg.slice, ast.Constant):
                    key_writes.append((tg.value.id, tg.slice.value, n.value))
                elif isinstance(tg, ast.Tuple):
                    tuples.append((tg, n.value))
        elif isinstance(n, (ast.For, ast.AsyncFor, ast.comprehension)):
            loops.append(n)
    return assigned, key_writes, loops, tuples


class _TmpTrace:

    def __init__(self, tree, shared):
        self.tree = tree
        self.fixtures = dict(shared[0])
        self.funcs = [fn for fn in ast.walk(tree) if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef))]
        self.returns = dict(shared[1])
        self.params = defaultdict(set)
        self.attrs = set()
        self.names = {}
        self._solve()

    def traced(self, node, names, keyed):
        if isinstance(node, ast.Name):
            return node.id in TMP_ROOTS or node.id in names
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Div, ast.Add)):
            return self.traced(node.left, names, keyed)
        if isinstance(node, ast.JoinedStr):
            first = node.values[0] if node.values else None
            return isinstance(first, ast.FormattedValue) and self.traced(first.value, names, keyed)
        if isinstance(node, ast.Attribute):
            return _dotted_name(node) in self.attrs
        if isinstance(node, (ast.Subscript, ast.Call)):
            return self._traced_compound(node, names, keyed)
        return False

    def _traced_compound(self, node, names, keyed):
        if isinstance(node, ast.Call):
            return self._traced_call(node, names, keyed)
        base = node.value
        key = node.slice.value if isinstance(node.slice, ast.Constant) else None
        if isinstance(base, ast.Name) and base.id in keyed:
            return key in keyed[base.id]
        return self.traced(base, names, keyed)

    def _traced_call(self, node, names, keyed):
        f = node.func
        if isinstance(f, ast.Attribute) and f.attr in PATH_DERIVE_METHODS and self.traced(f.value, names, keyed):
            return True
        name = _call_name(node)
        if name in PATH_WRAP_CALLS and node.args:
            return self.traced(node.args[0], names, keyed)
        return isinstance(f, ast.Name) and self.returns.get(f.id) is True

    def _scope(self, fn):
        names, keyed = self._param_seed(fn)
        assigned, key_writes, loops, tuples = _function_bindings(fn)
        copied = {c.args[1].id for c in ast.walk(fn) if isinstance(c, ast.Call) and _call_name(c) in SOURCE_COPY_CALLS
                  and len(c.args) > 1 and isinstance(c.args[1], ast.Name)}
        for name in copied:
            assigned.pop(name, None)
        for _ in range(PATH_TAIL_DEPTH):
            before = (set(names), dict(keyed))
            self._bind_names(assigned, key_writes, names, keyed)
            for tg, value in tuples:
                self._bind_tuple(tg, value, names, keyed)
            for n in loops:
                if self.traced(n.iter, names, keyed):
                    names |= {m.id for m in ast.walk(n.target) if isinstance(m, ast.Name)}
            if (names, keyed) == before:
                break
        return names, keyed

    def _param_seed(self, fn):
        names, keyed = set(), {}
        args = fn.args.posonlyargs + fn.args.args + fn.args.kwonlyargs
        for index, a in enumerate(args):
            shape = self.fixtures.get(a.arg)
            if shape is True or index in self.params[fn.name]:
                names.add(a.arg)
            elif isinstance(shape, frozenset):
                keyed[a.arg] = shape
        return names, keyed

    def _bind_names(self, assigned, key_writes, names, keyed):
        for name, values in assigned.items():
            if any(isinstance(v, ast.Call) and _call_name(v) in SOURCE_COPY_CALLS for v in values):
                continue
            if all(self.traced(v, names, keyed) for v in values):
                names.add(name)
            elif len(values) == 1:
                shape = self._keyed_shape(values[0], names, keyed)
                if shape is not None:
                    keyed[name] = shape
        for name, key, value in key_writes:
            if name in keyed and self.traced(value, names, keyed):
                keyed[name] = keyed[name] | {key}

    def _keyed_shape(self, value, names, keyed):
        if isinstance(value, ast.Dict):
            return frozenset(k.value for k, v in zip(value.keys, value.values, strict=True)
                             if isinstance(k, ast.Constant) and self.traced(v, names, keyed))
        if isinstance(value, ast.Name) and value.id in keyed:
            return keyed[value.id]
        if isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and isinstance(
                self.returns.get(value.func.id), frozenset):
            return self.returns[value.func.id]
        return None

    def _bind_tuple(self, tg, value, names, keyed):
        for index, elt in enumerate(tg.elts):
            if not isinstance(elt, ast.Name):
                continue
            if isinstance(value, ast.Tuple) and index < len(value.elts):
                if self.traced(value.elts[index], names, keyed):
                    names.add(elt.id)
            elif isinstance(value, ast.Name) and value.id in keyed and index in keyed[value.id]:
                names.add(elt.id)

    def _return_shape(self, fn, names, keyed):
        values = [r.value for r in _own_nodes(fn) if isinstance(r, (ast.Return, ast.Yield)) and r.value is not None]
        if not values:
            return None
        if all(self.traced(v, names, keyed) for v in values):
            return True
        if len(values) != 1:
            return None
        if isinstance(values[0], ast.Tuple):
            keys = frozenset(i for i, e in enumerate(values[0].elts) if self.traced(e, names, keyed))
            return keys or None
        return self._keyed_shape(values[0], names, keyed) or None

    def _solve(self):
        for _ in range(PATH_TAIL_DEPTH):
            before = (dict(self.returns), {k: set(v) for k, v in self.params.items()}, set(self.attrs))
            for fn in self.funcs:
                names, keyed = self._scope(fn)
                self.names[id(fn)] = (names, keyed)
                shape = self._return_shape(fn, names, keyed)
                if shape is not None:
                    self.returns[fn.name] = shape
                    if _is_fixture(fn):
                        self.fixtures[fn.name] = shape
                self._collect_calls(fn, names, keyed)
            if before == (self.returns, dict(self.params), self.attrs):
                break

    def _collect_calls(self, fn, names, keyed):
        local = {f.name: f for f in self.funcs}
        for c in ast.walk(fn):
            if not isinstance(c, ast.Call):
                continue
            f = c.func
            if (isinstance(f, ast.Attribute) and f.attr == 'setattr' and len(c.args) == SETATTR_ARGC
                    and _literal_str(c.args[1])
                    and self.traced(c.args[2], names, keyed) and _dotted_name(c.args[0])):
                self.attrs.add(f'{_dotted_name(c.args[0])}.{c.args[1].value}')
            if isinstance(f, ast.Name) and f.id in local:
                for index, arg in enumerate(c.args):
                    if self.traced(arg, names, keyed):
                        self.params[f.id].add(index)

    def scope_of(self, fn):
        return self.names.get(id(fn), (set(), {}))


def _file_read_path(call, modules):
    f = call.func
    if isinstance(f, ast.Name) and f.id == 'open':
        return call.args[0] if call.args else call
    if not isinstance(f, ast.Attribute):
        return None
    receiver = f.value.id if isinstance(f.value, ast.Name) else None
    if receiver in DATA_READ_MODULES and (f.attr.startswith('read_') or f.attr in DATA_LOAD_CALLS) and not (
            f.attr.startswith('read_sql')):
        first = call.args[0] if call.args else call
        in_memory = isinstance(first, ast.Call) and _dotted_name(first.func) in IN_MEMORY_BUFFERS
        return None if in_memory else first
    if f.attr in FILE_READ_METHODS and receiver not in modules:
        return f.value
    return None


@functools.cache
def _conftest_fixture_shapes(wt):
    paths = sorted((os.path.join(dp, CONFTEST_FILE) for dp, _, files in os.walk(os.path.join(wt, TESTS_ROOT))
                    if CONFTEST_FILE in files and '__pycache__' not in dp), key=lambda x: x.count(os.sep))
    fixtures, returns = {}, {}
    for path in paths:
        tree, _ = parse(path)
        if tree is None:
            continue
        trace = _TmpTrace(tree, (fixtures, returns))
        for into, found in ((fixtures, trace.fixtures), (returns, trace.returns)):
            for name, shape in found.items():
                into[name] = shape if into.get(name, shape) == shape else None
    return ({k: v for k, v in fixtures.items() if v is not None}, {k: v for k, v in returns.items() if v is not None})


def check_source_reads(rel, tree, block, wt):
    trace = _TmpTrace(tree, _conftest_fixture_shapes(wt))
    modules = {a.asname or a.name.split('.')[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    fn_of = {}
    for fn in trace.funcs:
        fn_of.update({id(c): fn for c in ast.walk(fn)})
    for n in ast.walk(tree):
        if not isinstance(n, ast.Call):
            continue
        path = _file_read_path(n, modules)
        if path is None:
            continue
        fn = fn_of.get(id(n))
        names, keyed = trace.scope_of(fn) if fn is not None else (set(), {})
        if path is n or not trace.traced(path, names, keyed):
            block.append((SOURCE_READ_RULE, f'{rel}:{n.lineno}'))


def _sample_pairs(n):
    if isinstance(n, ast.Dict):
        return [(k.value, v) for k, v in zip(n.keys, n.values, strict=True)
                if isinstance(k, ast.Constant) and isinstance(k.value, str)]
    if isinstance(n, ast.Call):
        return [(kw.arg, kw.value) for kw in n.keywords if kw.arg]
    return []


def _insert_rows(call):
    if _call_name(call) not in ('execute', 'executemany') or len(call.args) < SAMPLE_PAIR_ARGS:
        return []
    match = INSERT_SQL.match(_static_text(call.args[0], {}))
    if match is None:
        return []
    cols = [c.strip() for c in match.group(1).split(',')]
    vals = [v.strip() for v in match.group(2).split(',')]
    if len(cols) != len(vals):
        return []
    slots = [c for c, v in zip(cols, vals, strict=True) if v == '?']
    rows = call.args[1].elts if _call_name(call) == 'executemany' and isinstance(call.args[1], ast.List) else [
        call.args[1]]
    return [list(zip(slots, row.elts, strict=True)) for row in rows
            if isinstance(row, ast.Tuple) and len(row.elts) == len(slots)]


def _sample_groups(n):
    groups = [_sample_pairs(n)]
    if isinstance(n, ast.Call):
        groups += _insert_rows(n)
    return groups


def _sample_number(val):
    if isinstance(val, ast.UnaryOp) and isinstance(val.op, (ast.USub, ast.UAdd)):
        inner = _sample_number(val.operand)
        return None if inner is None else (-inner if isinstance(val.op, ast.USub) else inner)
    if isinstance(val, ast.Constant) and type(val.value) in (int, float):
        return val.value
    return None


def _sample_value_counts(key, val):
    num = _sample_number(val)
    return (num is not None and abs(num) < SAMPLE_UNSET_MIN
            and (num not in SAMPLE_TRIVIAL or (num == 1 and bool(SAMPLE_ID_KEY.search(key)))))


def check_sample_collisions(rel, tree, block):
    for n in ast.walk(tree):
        for group in _sample_groups(n):
            _report_sample_clash(rel, n, group, block)


def _report_sample_clash(rel, n, group, block):
    seen = defaultdict(list)
    for key, val in group:
        if _sample_value_counts(key, val):
            seen[_sample_number(val)].append(key)
    clash = [f'{"/".join(keys)}={v}' for v, keys in seen.items() if len(keys) > 1]
    if clash:
            block.append(('T21 样例里不同字段写死成同一个值（两个字段互换或取错测试照绿; 各取不同值, '
                          '本意就相等的引用同一个变量; 见 packs/python-web/rules/testing-standards.md 的 判别力：测试看着有但抓不到）',
                          f'{rel}:{n.lineno}（{", ".join(clash)}）'))


def _root_name(node):
    while isinstance(node, (ast.Attribute, ast.Subscript)):
        node = node.value
    return node.id if isinstance(node, ast.Name) else None


def _assigned_counts(fn):
    counts = defaultdict(int)
    for n in ast.walk(fn):
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
            counts[n.id] += 1
    return counts


def _assert_compares(assert_node):
    test = assert_node.test
    parts = test.values if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.And) else [test]
    return [p for p in parts if isinstance(p, ast.Compare) and len(p.ops) == 1]


def _assert_facts(fn):
    stores = _assigned_counts(fn)
    contains, equals = defaultdict(list), defaultdict(list)
    for a in (n for n in ast.walk(fn) if isinstance(n, ast.Assert)):
        for cmp in _assert_compares(a):
            op, right = cmp.ops[0], cmp.comparators[0]
            if (isinstance(op, ast.In) and isinstance(cmp.left, ast.Constant)
                    and isinstance(cmp.left.value, str) and cmp.left.value):
                subject, lit, bucket = right, cmp.left.value, contains
            elif isinstance(op, (ast.Eq, ast.NotEq)) and isinstance(right, ast.Constant):
                subject, lit, bucket = cmp.left, (type(op).__name__, right.value), equals
            else:
                continue
            root = _root_name(subject)
            if root is not None and stores.get(root, 0) <= 1:
                bucket[ast.dump(subject)].append((lit, a.lineno))
    return contains, equals


def check_tautologies(rel, tree, block):
    for fn in ast.walk(tree):
        if not (isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) and fn.name.startswith('test_')):
            continue
        contains, equals = _assert_facts(fn)
        for items in contains.values():
            for lit, line in items:
                wider = next((o for o, _ in items if o != lit and lit in o), None)
                if wider is not None:
                    block.append(('T19 恒真断言（同一对象上已断言含更长的一段, 这一段必然成立）',
                                  f'{rel}:{line}（{lit!r} ⊂ {wider!r}）'))
        for items in equals.values():
            eq_vals = {v for (op, v), _ in items if op == 'Eq'}
            for (op, v), line in items:
                if op == 'NotEq' and eq_vals and v not in eq_vals:
                    block.append(('T19 恒真断言（已断言等于另一个值, 这条不等必然成立）',
                                  f'{rel}:{line}（!= {v!r}）'))


def check_cross_file_rules(rel, tree, is_test, refs, block, wt):
    if is_test:
        check_source_reads(rel, tree, block, wt)
        check_sample_collisions(rel, tree, block)
        check_tautologies(rel, tree, block)
    elif refs is not None:
        check_unused_functions(rel, tree, refs, block)


def check_web_comment_files(wt, web_files, block):
    for rel in sorted(web_files):
        check_web_comments(rel, os.path.join(wt, rel), block)


def reference_index_for(wt, changed):
    return build_reference_index(wt) if any(r.split('/')[0] in PROD_ROOTS for r in changed) else None


def changed_web_files(wt, base):
    out = set()
    for f in git(wt, 'diff', '--name-only', '--diff-filter=d', base).split():
        if f.startswith('app/') and f.endswith(WEB_SUFFIXES):
            out.add(f)
    for f in git(wt, 'ls-files', '--others', '--exclude-standard', '--', 'app').split():
        if f.endswith(WEB_SUFFIXES) and os.path.isfile(os.path.join(wt, f)):
            out.add(f)
    return out


SHELL_QUOTED = re.compile(r"'[^']*'|\"(?:\\.|[^\"\\])*\"")
SHELL_TRAILING_COMMENT = re.compile(r'\s#')
JS_STRING = re.compile(r'\'(?:\\.|[^\'\\\n])*\'|"(?:\\.|[^"\\\n])*"|`(?:\\.|[^`\\])*`')


def _web_comment_spans(rel, src):
    patterns = list(WEB_COMMENT_PATTERNS)
    spans = []
    for rx in patterns:
        for m in rx.finditer(src):
            start = src.count('\n', 0, m.start()) + 1
            before = src[src.rfind('\n', 0, m.start()) + 1:m.start()]
            spans.append((start, start + m.group(0).count('\n'), m.group(1), bool(before.strip())))
    if rel.endswith('.js'):
        for i, line in enumerate(src.splitlines(), 1):
            code = JS_STRING.sub('""', line)
            at = code.find('//')
            if at >= 0 and not code[:at].rstrip().endswith(':'):
                spans.append((i, i, code[at + 2:], bool(code[:at].strip())))
    elif rel.endswith('.html'):
        spans += [(src.count('\n', 0, m.start()) + 1,) * 2 + (m.group(1), False) for m in JS_LINE_COMMENT.finditer(src)]
    return spans


def check_web_comments(rel, path, block):
    if VENDOR_DIR in rel:
        return
    with open(path, encoding='utf-8') as fh:
        src = fh.read()
    block.extend((COMMENT_RULE, f'{rel}:{start}') for start in sorted({span[0] for span in _web_comment_spans(rel, src)}))


def check_shell_comments(rel, path, block):
    with open(path, encoding='utf-8') as fh:
        lines = fh.read().splitlines()
    usage = bool(lines) and lines[0].startswith('#!')
    for i, line in enumerate(lines, 1):
        text = line.strip()
        usage = usage and (i == 1 or text.startswith('#'))
        if usage:
            continue
        if text.startswith('#') or SHELL_TRAILING_COMMENT.search(SHELL_QUOTED.sub('""', line)):
            block.append((COMMENT_RULE, f'{rel}:{i}'))


def changed_doc_files(wt, compare, listed):
    if listed is not None:
        names = [os.path.normpath(f) for f in listed]
    else:
        base = git(wt, 'merge-base', compare, 'HEAD').strip()
        names = git(wt, 'diff', '--name-only', '--diff-filter=d', base).split()
        names += git(wt, 'ls-files', '--others', '--exclude-standard', '--', '*.md').split()
    return {f for f in names if f.endswith('.md') and f.startswith(DOC_ROOTS) and os.path.isfile(os.path.join(wt, f))}


def check_doc_alert_titles(wt, docs, alert_index, block):
    titles = [t for t in alert_index if t]
    for rel in sorted(docs):
        with open(os.path.join(wt, rel), encoding='utf-8') as fh:
            doc = fh.read()
        hits = [t for t in titles if t in doc]
        if len(hits) > DOC_TITLE_LIMIT:
            block.append(('P13 说明文件逐条抄了告警标题（标题只在代码里登记一份, 说明写业务处置; 拿邮件里的标题搜代码定位发告警的那一处）',
                          f'{rel}（{len(hits)} 条）'))


CSS_DIR = 'app/web/static/css'
TPL_DIR = 'app/web/templates'
BASE_LAYERS = ('variables.css', 'elements.css', 'components.css')
PAGE_LAYER_CSS = {'sample_app.css', 'positions.css', 'live.css'}
PAGE_TEMPLATES = ('base.html', 'positions.html', 'sample_app.html', 'live_positions.html',
                  'sectors.html')
COMPONENT_CLASSES = frozenset({
    'active', 'amount-input', 'amount-label', 'auto-table', 'bar-cell', 'bar-tip', 'brand', 'brand-logo', 'btn',
    'btn-close', 'btn-danger', 'btn-primary', 'c', 'chart-note', 'chart-with-score',
    'collapse-toggle', 'container', 'daily-bar-band', 'daily-bar-bound', 'daily-bar-fill', 'daily-bar-gap',
    'daily-bar-zero',
    'date-badge', 'date-group', 'date-header', 'date-label',
    'delta-table', 'disabled', 'dl-btn', 'done', 'exit-badge', 'exit-btn', 'exit-status',
    'exposure-bar-fill', 'exposure-bar-name', 'exposure-bar-track',
    'exposure-bar-value', 'exposure-bar-zero', 'exposure-bars',
    'gap', 'green', 'hr-pagination',
    'ib-arrow', 'ib-orders-body', 'info',
    'l', 'modal', 'modal-backdrop', 'modal-body', 'modal-content',
    'modal-dialog', 'modal-dialog-centered', 'modal-error', 'modal-footer', 'modal-header',
    'modal-note', 'modal-open', 'modal-status', 'modal-tip', 'modal-title',
    'monthly-returns', 'monthly-returns-annual', 'monthly-returns-bench', 'monthly-returns-fill',
    'monthly-returns-bt', 'monthly-returns-bt-head',
    'monthly-returns-label', 'monthly-returns-on-fill', 'monthly-returns-title', 'monthly-returns-year',
    'muted', 'nav-chart-canvas', 'nav-chart-card', 'nav-chart-controls',
    'nav-top',
    'negative', 'no-data', 'overview-group', 'overview-group-title',
    'page-info', 'page-item', 'page-link', 'page-nav-tabs', 'page-tab-actions', 'page-tab-row',
    'page-tabs', 'plain-badge', 'pos-link', 'positive',
    'positions-bt-flag', 'positions-bt-legend', 'positions-bt-swatch', 'positions-bt-tag',
    'positions-sector-industry',
    'r', 'rebalance-plan', 'rebalance-plan-actions', 'rebalance-plan-note', 'red',
    'row-positive', 'section-badge', 'section-badges', 'section-header', 'section-title',
    'sig-badge', 'stat-card', 'stat-label',
    'stat-value', 'state-line', 'stats-row', 'status-badge', 'stock-open-toggle',
    'tab-bar', 'tab-bar-tight',
    'tab-btn', 'table-wrap', 'tap-highlight-off', 'theme-toggle',
    'ticker',
    'ticker-call', 'ticker-put', 'total', 'waiting', 'white', 'yellow',
})
DESIGN_TOKENS = frozenset({
    '--amber', '--amber-bg', '--amber-rgb', '--bg-card', '--bg-card-hover', '--bg-primary',
    '--bg-surface', '--black', '--blue', '--blue-bg', '--blue-rgb', '--border', '--border-active',
    '--divider', '--font-body', '--fs-body', '--fs-display', '--fs-heading',
    '--fw-bold', '--fw-medium', '--fw-normal', '--green', '--green-bg', '--green-bg-row',
    '--green-rgb', '--radius', '--red', '--red-bg',
    '--red-rgb', '--text-muted', '--text-on-accent', '--text-primary', '--text-secondary',
    '--transition-fast', '--z-backdrop', '--z-content', '--z-modal',
    '--z-sticky',
})
RADIUS_OK, FONT_OK, TRANSITION_OK = {'50%', '1px'}, {'inherit'}, {'none'}
CSS_COMMENT = re.compile(r'/\*.*?\*/', re.DOTALL)
TAG_STYLE = re.compile(r'style="([^"]*)"')
CLASS_TOKEN = re.compile(r'\.([a-zA-Z][\w-]*)')
ID_TOKEN = re.compile(r'#([a-zA-Z][\w-]*)')
KEYFRAME_AT_RULE = re.compile(r'@(-\w+-)?keyframes\b')
CSS_HREF = re.compile(r'css/([\w.-]+\.css)')
FUNCTIONAL_PSEUDO = re.compile(r':(?:-[\w-]+-)?(?:is|where|has|matches|any)\(')
NEGATION_PSEUDO = re.compile(r':not\(')
CSS_REF = re.compile(r'''(?:filename|href)\s*=\s*["']([^"']+\.css)["']''')
RADIUS_DECL = re.compile(r'([-\w]*radius[-\w]*)\s*:\s*([^;}\n]+)')
FONT_DECL = re.compile(r'font-family\s*:\s*([^;}\n]+)')
TRANSITION_DECL = re.compile(r'transition(?:-duration)?\s*:\s*([^;}\n]+)')
TIME_LITERAL = re.compile(r'\d*\.?\d+(?:ms|s)\b')
CSS_DECL = re.compile(r'(?:^|[;{\s])(-{0,2}[a-zA-Z][-\w]*)\s*:\s*([^;{}\n]+)')
COLOR_PROPS = frozenset({
    'color', 'background', 'background-color', 'background-image', 'border', 'border-top', 'border-right',
    'border-bottom', 'border-left', 'border-color', 'border-top-color', 'border-right-color', 'border-bottom-color',
    'border-left-color', 'outline', 'outline-color', 'box-shadow', 'text-shadow', 'fill', 'stroke', 'caret-color',
    'accent-color', 'text-decoration', 'text-decoration-color', 'column-rule', 'column-rule-color'})
COLOR_FUNCTION = re.compile(r'\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\([^()]*(?:\([^()]*\)[^()]*)*\)')
COLOR_FUNCTION_NAME = re.compile(r'\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color|linear-gradient|radial-gradient)'
                                 r'(?=\()')
CSS_NUMBER = re.compile(r'-?\d*\.?\d+(?:px|em|rem|%|deg|vh|vw)?')
CSS_COLOR_KEYWORDS = frozenset({'none', 'inherit', 'currentcolor', 'transparent', 'solid', 'dashed', 'dotted',
                                'double', 'inset', '!important', 'to', 'top', 'bottom', 'left', 'right', 'center'})
CSS_AT_RULES = frozenset({'media', 'keyframes'})
CSS_HEX_COLOR = re.compile(r'#[0-9a-fA-F]{3,8}\b')
CSS_WORD = re.compile(r'(?<![-\w.#])([a-zA-Z]+)(?![-\w(])')
CSS_NAMED_COLORS = frozenset({
    'aliceblue', 'antiquewhite', 'aqua', 'aquamarine', 'azure', 'beige', 'bisque', 'black', 'blanchedalmond', 'blue',
    'blueviolet', 'brown', 'burlywood', 'cadetblue', 'chartreuse', 'chocolate', 'coral', 'cornflowerblue',
    'cornsilk', 'crimson', 'cyan', 'darkblue', 'darkcyan', 'darkgoldenrod', 'darkgray', 'darkgreen', 'darkgrey',
    'darkkhaki', 'darkmagenta', 'darkolivegreen', 'darkorange', 'darkorchid', 'darkred', 'darksalmon',
    'darkseagreen', 'darkslateblue', 'darkslategray', 'darkslategrey', 'darkturquoise', 'darkviolet', 'deeppink',
    'deepskyblue', 'dimgray', 'dimgrey', 'dodgerblue', 'firebrick', 'floralwhite', 'forestgreen', 'fuchsia',
    'gainsboro', 'ghostwhite', 'gold', 'goldenrod', 'gray', 'green', 'greenyellow', 'grey', 'honeydew', 'hotpink',
    'indianred', 'indigo', 'ivory', 'khaki', 'lavender', 'lavenderblush', 'lawngreen', 'lemonchiffon', 'lightblue',
    'lightcoral', 'lightcyan', 'lightgoldenrodyellow', 'lightgray', 'lightgreen', 'lightgrey', 'lightpink',
    'lightsalmon', 'lightseagreen', 'lightskyblue', 'lightslategray', 'lightslategrey', 'lightsteelblue',
    'lightyellow', 'lime', 'limegreen', 'linen', 'magenta', 'maroon', 'mediumaquamarine', 'mediumblue',
    'mediumorchid', 'mediumpurple', 'mediumseagreen', 'mediumslateblue', 'mediumspringgreen', 'mediumturquoise',
    'mediumvioletred', 'midnightblue', 'mintcream', 'mistyrose', 'moccasin', 'navajowhite', 'navy', 'oldlace',
    'olive', 'olivedrab', 'orange', 'orangered', 'orchid', 'palegoldenrod', 'palegreen', 'paleturquoise',
    'palevioletred', 'papayawhip', 'peachpuff', 'peru', 'pink', 'plum', 'powderblue', 'purple', 'rebeccapurple',
    'red', 'rosybrown', 'royalblue', 'saddlebrown', 'salmon', 'sandybrown', 'seagreen', 'seashell', 'sienna',
    'silver', 'skyblue', 'slateblue', 'slategray', 'slategrey', 'snow', 'springgreen', 'steelblue', 'tan', 'teal',
    'thistle', 'tomato', 'turquoise', 'violet', 'wheat', 'white', 'whitesmoke', 'yellow', 'yellowgreen', 'canvas',
    'canvastext', 'linktext', 'visitedtext', 'activetext', 'buttonface', 'buttontext', 'buttonborder', 'field',
    'fieldtext', 'highlight', 'highlighttext', 'selecteditem', 'selecteditemtext', 'mark', 'marktext', 'graytext',
    'accentcolor', 'accentcolortext',
})
ELEMENT_ATTR_SELECTOR = re.compile(r'\[\s*([-\w]+)[^\]]*\]')
ELEMENT_SELECTOR = re.compile(r'(?:[a-zA-Z][\w-]*|\*)?(?:::?[-\w]+(?:\([^()]*\))?)*'
                              r'(?:\s*[>+~]?\s*(?:[a-zA-Z][\w-]*|\*)?(?:::?[-\w]+(?:\([^()]*\))?)*)*')


def _read_dir(path, suffix):
    out = {}
    for fn in sorted(os.listdir(path)):
        if fn.endswith(suffix):
            with open(os.path.join(path, fn), encoding='utf-8') as fh:
                out[fn] = fh.read()
    return out


def _css_rules(src):
    src = CSS_COMMENT.sub('', src)
    out, ctx, buf, pos = [], '', [], 0
    while pos < len(src):
        ch = src[pos]
        if ch == '{':
            head = ''.join(buf).strip()
            buf = []
            if head.startswith('@'):
                ctx = head
                pos += 1
                continue
            end = src.find('}', pos)
            if end < 0:
                break
            out.append((ctx, head, src[pos + 1:end]))
            pos = end + 1
            continue
        if ch == '}':
            ctx, buf = '', []
        else:
            buf.append(ch)
        pos += 1
    return out


def _selector_parts(sel):
    parts, depth, buf = [], 0, []
    for ch in sel:
        if ch == '(':
            depth += 1
        elif ch == ')':
            depth = max(depth - 1, 0)
        if ch == ',' and depth == 0:
            parts.append(''.join(buf))
            buf = []
            continue
        buf.append(ch)
    parts.append(''.join(buf))
    return parts


def _closing_paren(sel, open_idx):
    depth = 0
    for pos in range(open_idx, len(sel)):
        if sel[pos] == '(':
            depth += 1
        elif sel[pos] == ')':
            depth -= 1
            if depth == 0:
                return pos
    return None


def _expand_functional(sel):
    match = FUNCTIONAL_PSEUDO.search(sel)
    if not match:
        return [sel]
    close = _closing_paren(sel, match.end() - 1)
    if close is None:
        return [sel]
    head, inner, tail = sel[:match.start()], sel[match.end():close], sel[close + 1:]
    branches = []
    for arg in _selector_parts(inner):
        branches.extend(_expand_functional(head + arg + tail))
    return branches


def _strip_non_class(sel):
    out, pos = [], 0
    while pos < len(sel):
        ch = sel[pos]
        if ch == '[':
            end = sel.find(']', pos)
            pos = len(sel) if end < 0 else end + 1
            continue
        if ch in '"\'':
            end = sel.find(ch, pos + 1)
            pos = len(sel) if end < 0 else end + 1
            continue
        match = NEGATION_PSEUDO.match(sel, pos)
        if match:
            end = _closing_paren(sel, match.end() - 1)
            pos = len(sel) if end is None else end + 1
            continue
        out.append(ch)
        pos += 1
    return ''.join(out)


def _element_only_parts(sel):
    parts = []
    for one in _selector_parts(sel):
        for branch in _expand_functional(one):
            if CLASS_TOKEN.search(_strip_non_class(branch)):
                continue
            shown, origin = ' '.join(branch.split()), ' '.join(one.split())
            parts.append(origin if shown == origin else f'{origin} → {shown}')
    return parts


def _all_var_refs(value):
    return not re.sub(r'[\s,]', '', re.sub(r'var\([^)]*\)', '', value))


JS_DIR = 'app/web/static/js'
TOKEN_COLOR = re.compile(r'var\((--[\w-]+)\)$')
COLOR_DECL = re.compile(r'color\s*:\s*(.*)', re.IGNORECASE)
DYNAMIC_EXPR = re.compile(r'\{\{.*?\}\}|\{%.*?%\}|\$\{[^{}]*\}')
_TEMPLATE_ENV = Environment(autoescape=True)
SCRIPT_BLOCK = re.compile(r'<script\b.*?</script\s*>', re.DOTALL | re.IGNORECASE)
TAG_OPEN = re.compile(r'<[a-zA-Z][^>]*?(?:"[^"]*"|\'[^\']*\'|\{\{.*?\}\}|\{%.*?%\}|[^>])*?>', re.DOTALL)
TAG_ATTR = re.compile(r'([-\w]+)(?:\s*=\s*(?:"([^"]*)"|\'([^\']*)\'|([^\s"\'=<>`]+)))?')
EVENT_ATTR = re.compile(r'on[a-z]+\Z')
STYLE_KEY = '[\'"]?([A-Za-z][\\w-]*)[\'"]?'
VISIBILITY_DECL = re.compile(r'(?:^|[;\s])(?:display|visibility)\s*:|(?:^|[;\s])opacity\s*:\s*0(?:\.0*)?\s*(?:;|!|$)')
CSS_COMBINATOR = re.compile(r'[\s>+~,]+')
CSS_CLASS_TOKEN = re.compile(r'\.(-?[A-Za-z_][\w-]*)')
JS_QUOTED = re.compile(r'[\'"`]([^\'"`]*)[\'"`]')
CLASS_WRITE = re.compile(r'classList\s*\.\s*(?:add|remove|toggle|replace)\s*\((?P<args>[^()]*)\)'
                         r'|\bclassName\s*=(?!=)\s*(?P<val>[^;\n]*)'
                         r'|setAttribute\s*\(\s*[\'"]class[\'"]\s*,(?P<attr>[^()]*)\)')
CLASS_VISIBILITY_RULE = ('S10 自有脚本用类名做显隐（显隐只用原生 hidden 属性: HTML 用 .hidden, SVG 无 .hidden 接口须用 '
                         'toggleAttribute(\'hidden\', ...), 状态类名只管状态外观; 显隐类名指样式表里'
                         '在复合选择器中设 display、visibility 或 opacity: 0 的修饰类名, 弹窗的 show 也算）')
QUOTED_KEY = '\\s*' + STYLE_KEY + '\\s*,'
STYLE_WRITE = (
    ('S10 自有脚本直接写元素样式 .style（显隐只用原生 hidden 属性: HTML 用 .hidden, SVG 用 toggleAttribute(\'hidden\', ...), 状态外观用状态类名）', re.compile(r'\.style\b')),
    ('S10 自有脚本直接写元素样式 cssText', re.compile(r'\bcssText\b')),
    ('S10 自有脚本用 setAttribute 写 style',
     re.compile('setAttribute\\s*\\(\\s*[\'"]style[\'"]')),
    ('S10 自有脚本用 setProperty 改元素样式',
     re.compile('\\bsetProperty\\s*\\(\\s*' + QUOTED_KEY)),
    ('S10 自有脚本用 removeProperty 改元素样式',
     re.compile('\\bremoveProperty\\s*\\(\\s*' + QUOTED_KEY)),
    ('S10 自有脚本用 removeAttribute 删 style',
     re.compile('removeAttribute\\s*\\(\\s*[\'"]style[\'"]')),
    ('S10 自有脚本经样式表接口、下标、动画或新建样式元素改样式',
     re.compile('\\b(attributeStyleMap|insertRule|deleteRule|styleSheets|adoptedStyleSheets|CSSStyleSheet)\\b'
                '|\\[\\s*[\'"]style[\'"]\\s*\\]|\\.animate\\s*\\(|createElement\\s*\\(\\s*[\'"]style[\'"]'
                '|toggleAttribute\\s*\\(\\s*[\'"]style[\'"]')),
    ('S10 自有脚本写属性时属性名不是字面量, 或属性名、下标名是拼出来的（属性名直接写成一个字面量）',
     re.compile('\\b(?:setAttribute|removeAttribute|toggleAttribute)\\s*\\(\\s*(?![\'"\\s])'
                '|setAttributeNS\\s*\\([^,]*,\\s*(?![\'"\\s])'
                '|\\[\\s*[\'"][^\'"\\n\\]]*[\'"]\\s*\\+'
                '|\\b(?:setAttribute|removeAttribute|toggleAttribute|setProperty|removeProperty)'
                '\\s*\\(\\s*[\'"][^\'"\\n]*[\'"]\\s*\\+'
                '|setAttributeNS\\s*\\([^,]*,\\s*[\'"][^\'"\\n]*[\'"]\\s*\\+')),
    ('S10 自有脚本经命名空间属性、反射或新挂样式表链接改样式',
     re.compile('setAttributeNS\\s*\\([^,]*,\\s*[\'"]style[\'"]|Reflect\\.set\\s*\\([^,]*,\\s*[\'"]style[\'"]'
                '|createElement\\s*\\(\\s*[\'"]link[\'"]')),
)


def _inline_styles(src):
    out = []
    for match in re.finditer('\\bstyle\\s*=\\s*([\'"])', src):
        quote = match.group(1)
        i = match.end()
        size = len(src)
        while i < size:
            if src[i] == '{':
                close = src.find('}', i)
                if close == -1:
                    break
                i = close + 1
                continue
            if src[i] == quote:
                break
            i += 1
        else:
            continue
        out.append(((match.start(), i + 1), src[match.end():i]))
    return out


def _line_at(src, pos):
    return src.count('\n', 0, pos) + 1


def _event_handlers(tpl_fn, src):
    found = []
    for tag in TAG_OPEN.finditer(src):
        for attr in TAG_ATTR.finditer(tag.group(0)):
            if not EVENT_ATTR.fullmatch(attr.group(1)):
                continue
            code = next((v for v in attr.groups()[1:] if v is not None), '')
            start = tag.start() + attr.start(0)
            prefix = tag.group(0)[attr.start(0):attr.end(0) - len(code)]
            found.append((f'{TPL_DIR}/{tpl_fn}', _line_at(src, start),
                          ' ' * len(prefix) + code))
    return found


def _branch_output_value(expr):
    if isinstance(expr, nodes.TemplateData):
        return expr.data
    if isinstance(expr, nodes.Const) and isinstance(expr.value, str):
        return expr.value
    return ''


def _returned_branches(expr):
    if isinstance(expr, nodes.CondExpr):
        return _returned_branches(expr.expr1) + _returned_branches(expr.expr2)
    return [_branch_output_value(expr)]


def _expression_branch_values(expr):
    try:
        body = _TEMPLATE_ENV.parse(expr.strip()).body
    except (TemplateSyntaxError, TypeError, RecursionError):
        return ['']
    output = body[0]
    if not isinstance(output, nodes.Output) or len(output.nodes) != 1:
        return ['']
    return _returned_branches(output.nodes[0])


def _dynamic_branch_values(raw):
    branches = DYNAMIC_EXPR.findall(raw)
    if not branches:
        return None
    values = []
    for branch in branches:
        if branch.startswith('{{'):
            values.extend(_expression_branch_values(branch))
            continue
        literals = re.findall(r"'([^']*)'|\"([^\"]*)\"", branch)
        if literals:
            values.extend(one or two for one, two in literals)
            continue
        values.extend(f'color:var({token})' for token in re.findall(r'var\((--[\w-]+)\)', branch))
    return values


def _dynamic_value_allowed(value):
    parts = [one.strip() for one in value.split(';') if one.strip()]
    if len(parts) != 1:
        return False
    match = COLOR_DECL.fullmatch(parts[0])
    raw = match.group(1).strip() if match else parts[0]
    token = TOKEN_COLOR.fullmatch(raw)
    return bool(token) and token.group(1) in DESIGN_TOKENS


def _color_value_allowed(raw):
    branches = _dynamic_branch_values(raw)
    if branches is None and '{%' in raw:
        branches = [f'color:var({token})' for token in
                    dict.fromkeys(re.findall(r'var\((--[\w-]+)\)', raw))]
    value = DYNAMIC_EXPR.sub(' ', raw)
    parts = [one.strip() for one in value.split(';') if one.strip()]
    if branches is None:
        if len(parts) != 1:
            return False
        match = COLOR_DECL.fullmatch(parts[0])
        if not match:
            return False
        token = TOKEN_COLOR.fullmatch(match.group(1).strip())
        return bool(token) and token.group(1) in DESIGN_TOKENS
    if not branches or len(parts) > 1:
        return False
    if parts:
        match = COLOR_DECL.fullmatch(parts[0])
        if not match or match.group(1).strip():
            return False
    return all(_dynamic_value_allowed(one) for one in branches)


def _scan_inline_styles(scan, block, rule):
    for name, src in sorted(scan.items()):
        for (start, _end), raw in _inline_styles(src):
            if not _color_value_allowed(raw):
                block.append((rule, f'{name}:{_line_at(src, start)} {raw.strip()}'))


def check_template_inline_styles(tpl, block):
    for fn, src in sorted(tpl.items()):
        markup = SCRIPT_BLOCK.sub(' ', src)
        _scan_inline_styles({f'{TPL_DIR}/{fn}': markup}, block, 'S9 模板行内样式不是单一颜色变量（外观走类名; 行内 style 只留数据驱动的文字色, 取已登记的设计颜色变量）')


def _visibility_classes(css):
    out = set()
    for src in css.values():
        for _ctx, head, body in _css_rules(src):
            if not VISIBILITY_DECL.search(body):
                continue
            for compound in CSS_COMBINATOR.split(head):
                classes = CSS_CLASS_TOKEN.findall(compound)
                out.update(classes[1:] if compound.startswith('.') else classes)
    return out


def _class_write_tokens(match):
    text = match.group('args') or match.group('val') or match.group('attr') or ''
    return {token for literal in JS_QUOTED.findall(text) for token in literal.split()}


def check_script_style_writes(block, scan, tpl, css):
    surfaces = [(name, 1, src) for name, src in scan.items()]
    for fn, src in sorted(tpl.items()):
        surfaces.extend(_event_handlers(fn, src))
    shown = _visibility_classes(css)
    for name, first_line, src in surfaces:
        for rule, pattern in STYLE_WRITE:
            for match in pattern.finditer(src):
                line = first_line + src.count('\n', 0, match.start())
                block.append((rule, f'{name}:{line}'))
        for match in CLASS_WRITE.finditer(src):
            hit = sorted(_class_write_tokens(match) & shown)
            if hit:
                line = first_line + src.count('\n', 0, match.start())
                block.append((CLASS_VISIBILITY_RULE, f'{name}:{line}（{" ".join(hit)}）'))


def check_dynamic_style_attrs(scan, block):
    _scan_inline_styles(scan, block, 'S11 动态生成内容里的违规 style')


def style_files_changed(wt, base):
    names = (git(wt, 'diff', '--name-only', base).split()
             + git(wt, 'ls-files', '--others', '--exclude-standard').split())
    return any(f.startswith((CSS_DIR, TPL_DIR, JS_DIR)) for f in names)


def _self_css_refs(src):
    refs = set()
    for url in CSS_REF.findall(src):
        if '/vendor/' in f'/{url}':
            continue
        head, _, name = url.rpartition('/')
        if 'css' in head.split('/'):
            refs.add(name)
    return refs


def _check_template_css_refs(tpl, block):
    for fn, src in sorted(tpl.items()):
        refs = _self_css_refs(src) - set(BASE_LAYERS)
        page, other = refs & PAGE_LAYER_CSS, refs - PAGE_LAYER_CSS
        if page:
            block.append(('S6 模板还引用页面层样式表',
                          f'{TPL_DIR}/{fn} → {"、".join(sorted(page))}'))
        if other:
            block.append(('S6 模板引用了三层之外的样式表',
                          f'{TPL_DIR}/{fn} → {"、".join(sorted(other))}'))


def _check_layer_wiring(tpl, css, block):
    for fn, src in tpl.items():
        if '<style' in src.lower():
            block.append(('S1 模板里有样式块（样式只进样式表）', f'{TPL_DIR}/{fn}'))
    base = tpl['base.html']
    linked = [fn for fn in CSS_HREF.findall(base) if fn in BASE_LAYERS]
    if linked != list(BASE_LAYERS):
        block.append(('S4 base.html 三层样式表顺序不对', ' → '.join(linked) or '一张都没引'))
    slots = [base.find('vendor_css'), base.find(BASE_LAYERS[0])]
    if -1 in slots or slots != sorted(slots):
        block.append(('S4 第三方样式插槽不在三层样式表之前', f'{TPL_DIR}/base.html'))
    for fn in sorted(PAGE_LAYER_CSS & set(css)):
        block.append(('S6 页面层样式表不该存在', f'{CSS_DIR}/{fn}'))
    for fn in sorted(set(css) - set(BASE_LAYERS) - PAGE_LAYER_CSS):
        block.append(('S6 自有样式目录出现三层之外的样式表', f'{CSS_DIR}/{fn}'))
    for fn in PAGE_TEMPLATES:
        if 'extra_css' in tpl.get(fn, ''):
            block.append(('S6 模板里还有页面层样式插槽 extra_css', f'{TPL_DIR}/{fn}'))
    _check_template_css_refs(tpl, block)


def _element_selector_ok(sel):
    if CLASS_TOKEN.search(sel) or ID_TOKEN.search(sel):
        return False
    if any(m.group(1).lower() in ('class', 'id') for m in ELEMENT_ATTR_SELECTOR.finditer(sel)):
        return False
    return all(ELEMENT_SELECTOR.fullmatch(ELEMENT_ATTR_SELECTOR.sub('', one).strip()) for one in sel.split(','))


def _check_css_structure(css, block):
    for fn, src in sorted(css.items()):
        text = CSS_COMMENT.sub('', src)
        for m in re.finditer(r'@([-\w]+)', text):
            if m.group(1) not in CSS_AT_RULES:
                block.append(('S2 样式表只许 @media 与 @keyframes 两种 at 规则', f'{CSS_DIR}/{fn} → @{m.group(1)}'))
        for _ctx, sel, body in _css_rules(text):
            if '{' in body or '&' in sel:
                block.append(('S2 样式表不写嵌套规则', f'{CSS_DIR}/{fn} → {sel}'))


def _check_element_layer(css, block):
    for _ctx, sel, _body in _css_rules(css.get('elements.css', '')):
        if not _element_selector_ok(sel):
            block.append(('S2 元素基础层的选择器不在允许清单（只写元素名、*、伪类与伪元素、不针对 class / id 的属性选择器; '
                          '类选择器归组件层）',
                          f'{CSS_DIR}/elements.css → {sel}'))


def _check_component_layer(css, block):
    rules = _css_rules(css.get('components.css', ''))
    for ctx, sel, _body in rules:
        if KEYFRAME_AT_RULE.match(ctx):
            continue
        for part in _element_only_parts(sel):
            block.append(('S2 组件层出现只指向元素的选择器（公共组件按类名组织，元素基础样式归 elements.css）',
                          f'{CSS_DIR}/components.css → {part}'))
    seen = defaultdict(int)
    for ctx, sel, _body in rules:
        for one in sel.split(','):
            seen[(ctx, ' '.join(one.split()))] += 1
    for (ctx, sel), n in sorted(seen.items()):
        if n > 1:
            block.append(('S3 组件层里同一个选择器有多份定义',
                          f'{sel}（{n} 处{"，" + ctx if ctx else ""}）'))


def _check_system_lists(css, block):
    found = set(CLASS_TOKEN.findall(CSS_COMMENT.sub('', css.get('components.css', ''))))
    tokens = set(re.findall(r'(--[\w-]+)\s*:', css.get('variables.css', '')))
    for name in sorted(found - COMPONENT_CLASSES):
        block.append(('S7 组件层出现清单外的公共组件（先在 variables.css、elements.css、components.css 找同款复用; 要新增先取得用户同意，再加进 COMPONENT_CLASSES）',
                      f'.{name}'))
    for name in sorted(tokens - DESIGN_TOKENS):
        block.append(('S8 出现清单外的设计变量（新的颜色与字重口径先取得用户同意，再加进 DESIGN_TOKENS）', name))
    for name in sorted(COMPONENT_CLASSES - found):
        block.append(('S12 清单里的公共组件已不在组件层，清单该跟着删', f'.{name}'))
    for name in sorted(DESIGN_TOKENS - tokens):
        block.append(('S12 清单里的设计变量已不在变量层，清单该跟着删', name))


def _color_value_ok(value):
    for fn in COLOR_FUNCTION.finditer(value):
        if 'var(' not in fn.group(0):
            return False
    rest = re.sub(r'var\([^)]*\)', ' ', value)
    rest = re.sub(r'[(),/]', ' ', COLOR_FUNCTION_NAME.sub(' ', rest))
    return all(CSS_NUMBER.fullmatch(w) or w.lower() in CSS_COLOR_KEYWORDS for w in rest.split())


def _has_color_literal(value):
    text = re.sub(r'url\([^)]*\)|"[^"]*"|\'[^\']*\'', ' ', value)
    if CSS_HEX_COLOR.search(text) or any('var(' not in m.group(0) for m in COLOR_FUNCTION.finditer(text)):
        return True
    return any(w.lower() in CSS_NAMED_COLORS for w in CSS_WORD.findall(re.sub(r'var\([^)]*\)', ' ', text)))


def _check_declaration_values(name, src, block):
    for raw_prop, raw in CSS_DECL.findall(CSS_COMMENT.sub('', src)):
        value, prop = raw.strip(), raw_prop.lower()
        where = f'{name} → {prop}: {value}'
        if prop.startswith('--'):
            continue
        if (prop in COLOR_PROPS and not _color_value_ok(value)) or (
                prop not in COLOR_PROPS and _has_color_literal(value)):
            block.append(('S5 颜色没引用设计变量', where))
        if prop == 'font-size' and not (_all_var_refs(value) or value in FONT_OK):
            block.append(('S5 字号没引用设计变量', where))
        if prop == 'font' and value not in FONT_OK:
            block.append(('S5 字体简写没引用设计变量（font 只许 inherit, 其余分开写 font-family / font-size）', where))
        if prop.startswith('animation') and TIME_LITERAL.search(re.sub(r'var\([^)]*\)', '', value)):
            block.append(('S5 动画时长没引用设计变量', where))


def _check_literal_values(scan, block):
    for name, src in sorted(scan.items()):
        if not name.endswith(BASE_LAYERS[0]):
            _check_declaration_values(name, src, block)
        for prop, raw in RADIUS_DECL.findall(src):
            value = raw.strip()
            if not (prop.startswith('--') or _all_var_refs(value) or value in RADIUS_OK):
                block.append(('S5 圆角没引用设计变量', f'{name} → {prop}: {value}'))
        for raw in FONT_DECL.findall(src):
            value = raw.strip()
            if not (_all_var_refs(value) or value in FONT_OK):
                block.append(('S5 字体栈没引用设计变量', f'{name} → font-family: {value}'))
        for raw in TRANSITION_DECL.findall(src):
            value = raw.strip()
            if TIME_LITERAL.search(re.sub(r'var\([^)]*\)', '', value)) or (
                    'var(' not in value and value not in TRANSITION_OK):
                block.append(('S5 过渡时长没引用设计变量', f'{name} → transition: {value}'))


def check_web_styles(wt, block):
    css_dir, tpl_dir = os.path.join(wt, CSS_DIR), os.path.join(wt, TPL_DIR)
    if not (os.path.isdir(css_dir) and os.path.isdir(tpl_dir)):
        raise Unjudgeable('web 样式或模板目录不存在，无法判定')
    css, tpl = _read_dir(css_dir, '.css'), _read_dir(tpl_dir, '.html')
    if not css or 'base.html' not in tpl:
        raise Unjudgeable('样式表或 base.html 读不到，无法判定')
    scan = dict(css)
    for fn, src in tpl.items():
        scan[f'{TPL_DIR}/{fn}'] = '\n'.join(TAG_STYLE.findall(src))
    _check_layer_wiring(tpl, css, block)
    _check_css_structure(css, block)
    _check_element_layer(css, block)
    _check_component_layer(css, block)
    _check_system_lists(css, block)
    _check_literal_values(scan, block)
    scan_js = {f'{JS_DIR}/{fn}': src
               for fn, src in _read_dir(os.path.join(wt, JS_DIR), '.js').items()}
    if not scan_js:
        raise Unjudgeable(f'{JS_DIR} 下读不到自有脚本，无法判定')
    for fn, src in sorted(tpl.items()):
        for index, raw in enumerate(SCRIPT_BLOCK.findall(src)):
            scan_js[f'{TPL_DIR}/{fn}:内嵌脚本{index + 1}'] = raw
    check_template_inline_styles(tpl, block)
    check_script_style_writes(block, scan_js, tpl, css)
    check_dynamic_style_attrs(scan_js, block)


MODULE_FORMS = (
    ('sqlite3', APP_DIR_NAME, SQLITE_APP_ATTRS, ()),
    ('logging', APP_DIR_NAME, LOGGING_APP_ATTRS, ()),
    ('traceback', APP_DIR_NAME, TRACEBACK_APP_ATTRS, ()),
    ('json', APP_DIR_NAME, JSON_APP_ATTRS, ()),
    ('contextlib', APP_DIR_NAME, None, ()),
    ('io', APP_DIR_NAME, IO_ATTRS, ()),
    ('io', TESTS_ROOT, IO_ATTRS, ()),
    ('sys', APP_DIR_NAME, SYS_APP_ATTRS, ()),
    ('subprocess', APP_DIR_NAME, APP_SUBPROCESS_ATTRS, ()),
    ('shutil', APP_DIR_NAME, {'move'}, ()),
    ('os', APP_DIR_NAME, APP_OS_ATTRS, ()),
    ('sys', TESTS_ROOT, SYS_ALLOWED_ATTRS, ()),
    ('asyncio', TESTS_ROOT, TEST_ASYNCIO_ATTRS, ()),
    ('time', TESTS_ROOT, TEST_TIME_ATTRS, ()),
    ('subprocess', TESTS_ROOT, SUBPROCESS_ATTRS, ()),
    ('os', TESTS_ROOT, TEST_OS_ATTRS, ()),
    ('inspect', TESTS_ROOT, INSPECT_ATTRS, ()),
)
MODULE_FORM_HOMES = {
    ('sys', 'app/notifier.py'): SYS_APP_ATTRS | {'_getframe', 'exception'},
    ('sqlite3', 'app/db_manager.py'): None,
    ('sqlite3', 'app/db_init.py'): None,
    ('os', CONFIG_HOME): APP_OS_ATTRS | {'environ'},
    ('io', ROOT_CONFTEST): IO_ATTRS | {'open'},
    ('os', ROOT_CONFTEST): TEST_OS_ATTRS | {'mkdir', 'makedirs'},
    ('asyncio', LOOP_HOME): None,
    ('time', NAIVE_NOW_HOME): None,
}
MODULE_FORM_RULE = ('P35 模块的写法不在允许清单（import <模块> 不起别名、不 from 引入（表里另列的子模块除外）, '
                    '只写 <模块>.<表里允许的属性>, 或作 monkeypatch.setattr / delattr(<模块>, \'<允许的属性>\', ...) 的对象; '
                    '各模块允许取什么以当前脚本 MODULE_FORMS / MODULE_FORM_HOMES 为准, 要用清单外的属性先改该清单）')


def check_module_table(rel, tree, block):
    root = rel.split('/')[0]
    parents = _parent_map(tree)
    found = set()
    for module, where, attrs, from_ok in MODULE_FORMS:
        if where != root:
            continue
        allowed = MODULE_FORM_HOMES.get((module, rel), attrs)
        found |= {(ln, module) for ln in _module_form_lines(tree, parents, module, allowed, from_ok)}
    block.extend((MODULE_FORM_RULE, f'{rel}:{ln}（{module}）') for ln, module in sorted(found))


USAGE = ('usage: standards_check.py <FEAT_WT> <compare_branch>\n'
         '       standards_check.py <FEAT_WT> --files <comma-separated relative paths>\n'
         '       standards_check.py --list-rules')
RULE_TITLE_RE = re.compile(r'^([A-Z])(\d{1,2}) ')
FULL_MARK = '===== 全量明细 ====='
DOC_POINTER = '截断, 日志与 --files 口径见 core/rules/ops-manual.md 的 门禁执行与诊断'
ARGC_FILES_MODE = 3
ARGC_DIFF_MODE = 2


def parse_argv(argv):
    if len(argv) == ARGC_FILES_MODE and argv[1] == '--files':
        listed = [f.strip() for f in argv[2].split(',') if f.strip()]
        return (argv[0], None, listed) if listed else None
    if len(argv) == ARGC_DIFF_MODE and not argv[1].startswith('--'):
        return argv[0], argv[1], None
    return None


def scope_files(wt, compare, listed):
    if listed is None:
        base = git(wt, 'merge-base', compare, 'HEAD').strip()
        changed, shell_files, style_touched, web_files = (changed_files(wt, base), changed_shell_files(wt, base),
                                                          style_files_changed(wt, base), changed_web_files(wt, base))
    else:
        rels = [os.path.normpath(f) for f in listed]
        bad = [f for f in rels
               if os.path.isabs(f) or f == '..' or f.startswith('../') or not os.path.isfile(os.path.join(wt, f))]
        if bad:
            raise Unjudgeable(f'--files 里这些不是工作区内已存在文件的相对路径: {", ".join(bad)}')
        changed, shell_files = ({f for f in rels if f.endswith(('.py', TEMPLATE_SUFFIX))},
                                {f for f in rels if f.endswith('.sh')})
        style_touched = any(f.startswith((CSS_DIR, TPL_DIR, JS_DIR)) for f in rels)
        web_files = {f for f in rels if f.startswith('app/') and f.endswith(WEB_SUFFIXES)}
    skipped = sorted(f for f in changed | shell_files if f.split('/')[0] in FRAMEWORK_ROOTS)
    return changed - set(skipped), shell_files - set(skipped), style_touched, web_files, skipped


def print_groups(pairs, limit):
    grouped = defaultdict(list)
    for k, v in pairs:
        grouped[k].append(v)
    cut = False
    for k in sorted(grouped):
        items = grouped[k]
        if limit is not None and len(items) > limit:
            cut = True
            print(f'  {k}: 共 {len(items)} 条, 以下只列前 {limit} 条, 全量见日志')
            items = items[:limit]
        else:
            print(f'  {k}: {len(items)}')
        for s in items:
            print(f'      {s}')
    return cut


def print_totals(title, pairs):
    counts = defaultdict(int)
    for k, _ in pairs:
        counts[k] += 1
    print(f'{title}: {len(pairs)} 条')
    for k in sorted(counts):
        print(f'  {k}: {counts[k]}')


def report(changed, block, note, full, skipped, style_touched):
    print(f'受检文件 {len(changed)} 个 (只数 Python 与模板)' + (' (--files 盘点: 整份考核, 全量列出)' if full else ''))
    print('页面样式与脚本层检查: ' + ('已跑 (样式表、模板或页面脚本在范围内)' if style_touched else '不涉及'))
    if skipped:
        print(f'\n框架目录不在考核范围（agent-framework/ 整目录不判）, 跳过 {len(skipped)} 个:')
        for rel in skipped:
            print(f'      {rel}')
    cut = False
    if note:
        print(f'\n提示（不阻断，需人工判断）: {len(note)} 条')
        cut = print_groups(note, None if full else PREVIEW_NOTE)
    if block:
        print(f'\n结果: 不通过 — {len(block)} 条阻断项')
        cut = print_groups(block, None if full else PREVIEW_BLOCK) or cut
        print('\n判据正文见 packs/python-web/rules/testing-standards.md 与 coding-standards.md。')
    else:
        print(f'\n结果: 通过（{"受检" if full else "改动"}文件无阻断项）')
    if full:
        print('\n按类总数:')
        print_totals('提示', note)
        print_totals('阻断', block)
        print(DOC_POINTER)
    elif cut:
        print(DOC_POINTER)
        print(FULL_MARK)
        for title, pairs in (('提示', note), ('阻断', block)):
            if pairs:
                print(f'{title}: {len(pairs)} 条')
                print_groups(pairs, None)
    return 3 if block else 0


def _title_text(node):
    if isinstance(node, ast.Constant):
        return node.value
    parts = []
    for value in node.values:
        if isinstance(value, ast.Constant):
            parts.append(value.value)
        elif isinstance(value.value, ast.Name) and isinstance(globals().get(value.value.id), str):
            parts.append(globals()[value.value.id])
        else:
            parts.append('{' + ast.unparse(value.value) + '}')
    return ''.join(parts)


def list_rules():
    with open(__file__, encoding='utf-8') as f:
        tree = ast.parse(f.read())
    titles = defaultdict(set)
    parts = {id(v) for n in ast.walk(tree) if isinstance(n, ast.JoinedStr) for v in n.values}
    for node in ast.walk(tree):
        if id(node) in parts:
            continue
        head = node.values[0] if isinstance(node, ast.JoinedStr) and node.values else node
        if isinstance(head, ast.Constant) and isinstance(head.value, str) and (m := RULE_TITLE_RE.match(head.value)):
            text = _title_text(node)
            if text[m.end():].strip():
                titles[(m.group(1), int(m.group(2)))].add(text.strip())
    titles[('P', 30)].add(f'P30 T2 {LOADER_RULE}')
    for key in sorted(titles):
        for text in sorted(titles[key]):
            print(text)
    return 0


def main():
    if sys.argv[1:] == ['--list-rules']:
        return list_rules()
    args = parse_argv(sys.argv[1:])
    if args is None:
        print(USAGE, file=sys.stderr)
        return 2
    wt, compare, listed = args
    if GIT is None:
        print('ERROR: PATH 里没有 git', file=sys.stderr)
        return 2
    try:
        changed, block, note, skipped, style_touched = run_checks(wt, compare, listed)
    except Unjudgeable as e:
        print(f'ERROR: {e}', file=sys.stderr)
        return 2

    return report(changed, block, note, listed is not None, skipped, style_touched)


def run_checks(wt, compare, listed):
    changed, shell_files, style_touched, web_files, skipped = scope_files(wt, compare, listed)
    prod = build_prod_index(wt)

    block, note = [], []
    check_package_markers(wt, block)
    app_index = build_app_index(wt)
    for rel in sorted(shell_files):
        check_banned_tools(rel, os.path.join(wt, rel), block)
        if rel.startswith('app/'):
            check_shell_comments(rel, os.path.join(wt, rel), block)
    check_doc_alert_titles(wt, changed_doc_files(wt, compare, listed), app_index[0], block)
    if style_touched:
        check_web_styles(wt, block)
    check_web_comment_files(wt, web_files, block)
    refs = reference_index_for(wt, changed)
    entry_owner = defaultdict(list)
    for rel in sorted(changed):
        path = os.path.join(wt, rel)
        if not os.path.isfile(path):
            continue
        top = rel.split('/')[0]
        if top == 'tests' and os.path.basename(rel).startswith('test_'):
            check_test_file(rel, path, prod, block, entry_owner)
        if top in PROD_ROOTS or top == 'tests':
            check_any_py(rel, path, block, wt, app_index, refs)
            check_framework_rules(rel, path, wt, block)
        else:
            check_outside_py(rel, path, wt, block)

    if listed is not None:
        note.extend(('X1 不在写法检查考核范围（只考核 app/ 与 tests/; 其余位置只查 P30）, 报 0 不代表合规', rel)
                    for rel in sorted(changed) if rel.split('/')[0] not in (*PROD_ROOTS, 'tests'))
    if entry_owner:
        _check_shared_entry_owners(wt, entry_owner, block)
    _check_integration_files(wt, changed, block)
    _check_seed_helpers(wt, changed, block)
    _check_prod_module_names(changed, block)
    _check_entry_scripts_launched(wt, changed, block)
    check_stale_package_paths(wt, block)
    check_web_assets(wt, web_files, block)
    return changed, block, note, skipped, style_touched


def check_outside_py(rel, path, wt, block):
    tree, _ = parse(path)
    if tree is None:
        raise Unjudgeable(f'{rel} 解析失败，无法判定')
    check_import_paths(rel, tree, wt, block)
    check_star_shadow(rel, tree, block)
    if rel.endswith('.py'):
        check_banned_tools(rel, path, block)


def check_star_shadow(rel, tree, block):
    star = next((n.lineno for n in tree.body if isinstance(n, ast.ImportFrom) and n.module == 'AlgorithmImports'
                 and any(a.name == '*' for a in n.names)), None)
    if star is None:
        return
    for n in tree.body:
        if isinstance(n, ast.ImportFrom) and n.lineno < star and any(
                (a.asname or a.name) in DOTNET_SYSTEM_NAMES for a in n.names):
            block.append((STAR_SHADOW_RULE, f'{rel}:{n.lineno}'))


def _has_main_block(tree):
    for n in tree.body:
        test = n.test if isinstance(n, ast.If) else None
        if (isinstance(test, ast.Compare) and isinstance(test.left, ast.Name) and test.left.id == '__name__'
                and any(isinstance(c, ast.Constant) and c.value == '__main__' for c in test.comparators)):
            return True
    return False


def _check_entry_scripts_launched(wt, changed, block):
    for rel in sorted(changed):
        parts = rel.split('/')
        if parts[0] not in PROD_ROOTS or not rel.endswith('.py'):
            continue
        path = os.path.join(wt, rel)
        tree = parse(path)[0] if os.path.isfile(path) else None
        if tree is None or not _has_main_block(tree):
            continue
        subs = [parts[1]] if len(parts) > SUBSYSTEM_DEPTH and parts[1] in DIRMAP else list(DIRMAP)
        dotted = _module_dotted(rel)
        found = False
        for sub in subs:
            contract = os.path.join(wt, 'tests', sub, f'test_{sub}__{ENTRY_CONTRACT_SUFFIX}.py')
            contract_tree = parse(contract)[0] if os.path.isfile(contract) else None
            launch = re.compile(r'run_module\(\s*[\'"]' + re.escape(dotted) + r'[\'"]')
            found = found or (contract_tree is not None and any(
                _literal_str(c) and (c.value == dotted or launch.search(c.value)) for c in ast.walk(contract_tree)))
        if not found:
            block.append(('P29 带主入口块的生产脚本没在所属子系统入口测试里按生产启动方式加载'
                          '（工作目录 app/、python -m <包>.<模块>, 在子进程里加载一次; 见 packs/python-web/rules/coding-standards.md 的 入口脚本）', rel))


def _check_shared_entry_owners(wt, entry_owner, block):
    for dp, _, names in os.walk(os.path.join(wt, 'tests')):
        if '__pycache__' in dp:
            continue
        for fn in names:
            if not (fn.startswith('test_') and fn.endswith('.py')) or fn.endswith('__integration.py'):
                continue
            stem = fn[5:-3]
            if '__' not in stem:
                continue
            mod, func = stem.split('__', 1)
            key = f'{mod}.{func}'
            r = os.path.relpath(os.path.join(dp, fn), wt)
            if key in entry_owner and r not in entry_owner[key]:
                entry_owner[key].append(r)
    for key, owners in entry_owner.items():
        if len(owners) > 1:
            block.append(('T5 同一个入口被多个文件测', f'{key} ← {", ".join(sorted(owners))}'))


def _check_integration_files(wt, changed, block):
    integ = defaultdict(list)
    for rel in changed:
        fn = os.path.basename(rel)
        if fn.endswith('__integration.py'):
            integ[fn[5:-len('__integration.py')]].append(rel)
    for mod in integ:
        allf = []
        for dp, _, names in os.walk(os.path.join(wt, 'tests')):
            if '__pycache__' in dp:
                continue
            allf.extend(os.path.relpath(os.path.join(dp, n), wt)
                        for n in names if n == f'test_{mod}__integration.py')
        if len(allf) > 1:
            block.append(('T4 一个模块有多个集成文件（跨入口用例只进一个 test_<被测模块名>__integration.py, 跨的入口在测试函数体里直接调）', f'{mod}: {", ".join(sorted(allf))}'))


def _check_prod_module_names(changed, block):
    for rel in changed:
        if rel.split('/')[0] not in PROD_ROOTS or not rel.endswith('.py'):
            continue
        mod = os.path.basename(rel)[:-3]
        if mod == '__init__':
            continue
        if mod.startswith('_'):
            block.append(('P6 生产侧模块名以下划线开头', f'{rel}'))


KV_RULE = ('P48 键值对的循环变量不是 key, value（对 <字典>.items() 解包的 for 与推导式写 key, value; 只要键就遍历字典本身, '
           '只要值写 .values(); 套在已绑定 key、value 的循环里的内层写 <前缀>_key, <前缀>_value; '
           '见 packs/python-web/rules/coding-standards.md 的 写法约定）')
KV_NAMES = ('key', 'value')
KV_SUFFIXES = ('_key', '_value')
COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
SCOPE_NODES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.Module, ast.ClassDef)
ENTRY_CYCLE_RULE = ('P49 入口模块被它引用链上的模块反向引用（带主入口块的模块按 __main__ 启动时, 引用链上的模块再引用它会再加载一份、'
                    '模块级代码跑两遍; 双方都要用的放进被引用的那一侧; 见 packs/python-web/rules/coding-standards.md 的 入口脚本）')
STALE_PATH_RULE = ('P50 包路径文字指向不存在的模块（搬模块或改包路径后, 打桩目标、按名字加载的模块名、日志记录器名与启动命令 -m 后的模块名'
                   '一起改成新的完整包路径; 查 app/、tests/、infra/ 与 agent-framework/skills/; '
                   '见 packs/python-web/rules/coding-standards.md 的 全仓同步）')
PACKAGE_PATH_TEXT = re.compile(r'''(['"])((?:core_service|data_pipeline|web|tiingo)(?:\.\w+)+)\1''')
COMMAND_MODULE_TEXT = re.compile(r'-m\s+((?:core_service|data_pipeline|web|tiingo)(?:\.\w+)+)')
PATH_SCAN_DIRS = ('app', 'tests', 'infra', 'agent-framework/skills')
PATH_SCAN_SUFFIXES = ('.py', '.sh', '.ini', '.conf', '.json', '.yaml', '.yml', '.toml', '.txt')
TEST_BRANCH_RULE = ('P51 生产代码里有只给测试用的分支（不判 TEST_MODE、TESTING、PYTEST_CURRENT_TEST 与 pytest 是否已加载; '
                    '测试要的差别由测试经 monkeypatch 换外部边界得到; 见 agent-framework/agents/coder.md 的 GREEN）')
TEST_ONLY_NAMES = frozenset({'TEST_MODE', 'TESTING', 'PYTEST_CURRENT_TEST', 'UNIT_TEST', 'IS_TEST', 'testing',
                             'pytest'})
PENDING_STATE_RULE = ('P52 逐个写了券商在途状态名（判券商单还挂没挂着, 用 ib_async.order.OrderStatus.DoneStates 排除已结束的; '
                      'PendingSubmit、PreSubmitted、Submitted、ApiPending、ApiUpdate、PendingCancel 只写在本脚本 PENDING_STATE_HOMES '
                      '登记的常量里; 见 app/core_service/AGENTS.md 的 请求、回调与超时）')
PENDING_STATES = frozenset({'PendingSubmit', 'PreSubmitted', 'Submitted', 'ApiPending', 'ApiUpdate', 'PendingCancel'})
PENDING_STATE_TEXT = re.compile(r"'(?:PendingSubmit|PreSubmitted|Submitted|ApiPending|ApiUpdate|PendingCancel)'")
PENDING_STATE_HOMES = frozenset({('app/core_service/paper/stock_orders.py', 'BROKER_STATUSES_NOT_ACKNOWLEDGED')})
CREDENTIAL_RULE = ('P53 凭据进了日志、异常或代码文字（密钥、token、密码只从 constants 读出后交给要它的接口; '
                   '日志与异常里不带凭据常量, 代码里不写形似密钥的长文字; 见 agent-framework/agents/correctness-reviewer.md 的 凭据泄露）')
CREDENTIAL_NAME = re.compile(r'(?i)(token|passw|secret|api_?key|credential)')
CREDENTIAL_LOCALS = frozenset({'token', 'password', 'passwd', 'secret', 'api_key', 'apikey', 'credentials'})
SECRET_LITERAL = re.compile(r'^(?=[^\s]*\d)(?=[^\s]*[A-Za-z])[A-Za-z0-9+/\-]{32,}={0,2}$')
FAKE_NAME_RULE = ('P54 生产代码里有 mock、fake、dummy、stub 命名的对象（生产代码不兜底到假数据, 拿不到真数据就按错误处理报出; '
                  '替身只在 tests/ 里; 见 agent-framework/agents/silent-failure-reviewer.md 的 Fallback）')
FAKE_NAME = re.compile(r'(?i)(^|_)(mock|fake|dummy|stub)s?(_|$)')
DELETE_RULE = ('P55 代码里有删除语句（不写 DELETE、DROP (含删列 ALTER TABLE ... DROP COLUMN)、TRUNCATE; 业务取消写 is_deleted=1 软删除, '
               '备份只 CREATE / INSERT; 只有本脚本 DELETE_HOMES 登记的几处: 价格模型 app/models/prices.py 里按标的删行情的 '
               'delete_ticker_prices 与整表清空行情的 delete_all_prices, 建库函数里一处改表约束时删已整表复制并核过行数的旧表、'
               '六处删设计阶段用户同意退役的列、表与旧索引 (纸盘库、实盘库、信号库、标的库、价格库、Tiingo 库各一处); '
               '确需删除先取得用户同意再登记; 见 app/AGENTS.md 的 数据安全）')
DELETE_SQL = re.compile(r'(?i)\b(?:DELETE\s+FROM|DROP\s+(?:TABLE|INDEX|VIEW|TRIGGER)|TRUNCATE\s+TABLE'
                        r'|ALTER\s+TABLE\s+\S+\s+DROP)\b')
PRICES_MODEL = 'app/models/prices.py'
PRICES_DELETE_FUNCS = frozenset({'delete_ticker_prices', 'delete_all_prices'})
PRICES_DELETE_HOME_SQL = re.compile(r'(?is)^\s*DELETE\s+FROM\s+prices\b')
RETIRED_COLUMN_SQL = re.compile(r'(?is)^\s*(?:DROP\s+TABLE|ALTER\s+TABLE\s+\S+\s+DROP\s+COLUMN)\b')
DELETE_HOMES = {**{(PRICES_MODEL, fn): PRICES_DELETE_HOME_SQL for fn in PRICES_DELETE_FUNCS},
                ('app/db_init.py', '_rebuild_blank_text_table'): re.compile(r'(?is)^\s*DROP\s+TABLE\b'),
                ('app/db_init.py', '_drop_retired_stock_objects'):
                    re.compile(r'(?is)^\s*(?:DROP\s+TABLE|ALTER\s+TABLE\s+\S+\s+DROP\s+COLUMN)\b'),
                ('app/db_init.py', '_drop_retired_live_objects'):
                    re.compile(r'(?is)^\s*(?:DROP\s+TABLE|DROP\s+INDEX|ALTER\s+TABLE\s+\S+\s+DROP\s+COLUMN)\b'),
                ('app/db_init.py', '_drop_retired_signals_objects'): RETIRED_COLUMN_SQL,
                ('app/db_init.py', '_drop_retired_instruments_objects'): RETIRED_COLUMN_SQL,
                ('app/db_init.py', '_drop_retired_prices_objects'): RETIRED_COLUMN_SQL,
                ('app/db_init.py', '_drop_retired_tiingo_objects'): RETIRED_COLUMN_SQL}
WRITER_RULE = ('P56 状态或受控字段写在登记的写入方之外（谁推进状态只有谁写: 纸盘持仓表 positions 只经 app/models/positions.py 写, '
               '它的阶段、成交完成标志与实际数字只由投影线 app/core_service/paper/stock_projection.py 调 '
               'insert_paper_position / update_paper_position_fields 写; 纸盘意图表 paper_intents 只经 app/models/paper_intents.py 写; '
               '实盘订单 status 只在 app/models/live_orders.py 的 insert_pending_live_order、update_live_order_status、'
               'mark_live_order_dispatched 里写, 三者依次只由 create_pending_dispatch_order、advance_live_order_status 与派单层 '
               'mark_order_dispatched 调; 实盘持仓的股数、均价与阶段只在 app/models/live_positions.py 的 update_live_position_fill 里写, '
               '只由 recompute_positions 调; 调仓「已确认」只在 app/models/rebalance_plans.py 的 confirm_rebalance_plan 里写, '
               '只由确认端点 _confirm_rebalance_plan 调; 写入语句写在这些函数体内, 不放模块级常量; '
               '登记表是本脚本 WRITER_HOMES 与 MODEL_WRITER_CALLERS; '
               '见 app/AGENTS.md 的 业务操作的组织方式）')
WRITER_HOMES = (
    ('paper_intents', None, frozenset({('app/models/paper_intents.py', None)})),
    ('positions', None, frozenset({('app/models/positions.py', None)})),
    ('live_orders', frozenset({'status'}),
     frozenset({('app/models/live_orders.py', 'insert_pending_live_order'),
                ('app/models/live_orders.py', 'update_live_order_status'),
                ('app/models/live_orders.py', 'mark_live_order_dispatched')})),
    ('live_positions', frozenset({'quantity', 'fill_price', 'status'}),
     frozenset({('app/models/live_positions.py', 'update_live_position_fill')})),
)
PROJECTION_FILE = 'app/core_service/paper/stock_projection.py'
PAPER_POSITION_WRITERS = frozenset({'insert_paper_position', 'update_paper_position_fields'})
PAPER_POSITION_CALLERS = frozenset({(PROJECTION_FILE, None), ('app/models/positions.py', None)})
LIVE_ORDERS_FILE = 'app/core_service/live/live_sync_orders.py'
MODEL_WRITER_CALLERS = {
    **dict.fromkeys(PAPER_POSITION_WRITERS, PAPER_POSITION_CALLERS),
    'insert_pending_live_order': frozenset({(LIVE_ORDERS_FILE, 'create_pending_dispatch_order')}),
    'update_live_order_status': frozenset({(LIVE_ORDERS_FILE, 'advance_live_order_status')}),
    'mark_live_order_dispatched': frozenset({('app/core_service/live/live_sync_dispatch.py', 'mark_order_dispatched')}),
    'update_live_position_fill': frozenset({('app/core_service/live/live_sync_projection.py', 'recompute_positions')}),
    'confirm_rebalance_plan': frozenset({('app/web/live_actions.py', '_confirm_rebalance_plan')}),
}
CONFIRM_TABLE = 'rebalance_plans'
CONFIRM_STATUS_TEXT = '已确认'
CONFIRM_STATUS_NAME = 'PLAN_STATUS_CONFIRMED'
CONFIRM_HOME = ('app/models/rebalance_plans.py', 'confirm_rebalance_plan')
UPDATE_SET_SQL = re.compile(r'(?is)\bUPDATE\s+(?:OR\s+\w+\s+)?(?:\w+\.)?["`\[]?(\w+)["`\]]?\s+SET\s+(.*?)'
                            r'(?=\bWHERE\b|\bFROM\b|\bRETURNING\b|$)')
INSERT_COLS_SQL = re.compile(r'(?is)\b(?:INSERT|REPLACE)\s+(?:OR\s+\w+\s+)?INTO\s+(?:\w+\.)?["`\[]?(\w+)["`\]]?'
                             r'\s*(\(([^)]*)\))?')
SET_COLUMN = re.compile(r'(\w+)\s*=\s*(\?|[^,]*)')
CHECK_RULE = ('P57 建表语句新加了 CHECK 约束（新字段与枚举不加 CHECK, 枚举取值在写库前由数据层校验; 现有的只有单行表 CHECK (id = 1); '
              '确需新加先取得用户同意再登记进本脚本 ALLOWED_CHECKS; 见 app/AGENTS.md 的 schema 变更）')
ALLOWED_CHECKS = frozenset({'id = 1'})
CHECK_HEAD = re.compile(r'(?i)\bCHECK\s*\(')
TICKER_JOIN_RULE = ('P58 IB 与 ExternalFeed 两边按标的代码文字关联（IB 体系与 ExternalFeed 的映射一律按 ib_con_id 对 '
                    '(如 paper_intents.ib_con_id = instruments.ib_con_id); ticker_ib 与 IB 事实表的 symbol 不跟别的列比等; '
                    '见 app/AGENTS.md 的 跨库关联）')
TICKER_JOIN_SQL = re.compile(r'(?i)(?:\b\w+\.)?\bticker_ib\s*=\s*(?:\w+\.)?[A-Za-z_]\w*'
                             r'|(?:\b\w+\.)?\b[A-Za-z_]\w*\s*=\s*(?:\w+\.)?ticker_ib\b'
                             r'|(?:\b\w+\.)?\bsymbol\s*=\s*(?:\w+\.)?ticker\b|(?:\b\w+\.)?\bticker\s*=\s*(?:\w+\.)?symbol\b')
WEEKLY_RULE = ("P59 周频边界不是 'W-SUN'（resample、asfreq、to_period、Grouper 与 date_range 的周频参数只写字面量 'W-SUN', "
               '周一开始、周日结束; 改周频边界要跟信号流水线与回测口径一起核）')
WEEKLY_HOME = 'W-SUN'
FREQ_CALLS = {'resample': 'rule', 'asfreq': 'freq', 'to_period': 'freq', 'Grouper': 'freq', 'date_range': 'freq',
              'bdate_range': 'freq', 'period_range': 'freq'}
FREQ_POSITIONAL = frozenset({'resample', 'asfreq', 'to_period'})
LOCK_WAIT_RULE = ('P60 写事务块里等券商（with db_manager.write_transaction(conn): 块里不写 await、不调 ib.* 与券商层模块; '
                  '先在短事务里把订单推进到已派出并提交, 出了块再派单; 见 app/core_service/AGENTS.md 的 资金路径总原则）')
BROKER_MODULE_NAMES = frozenset({'stock_broker', 'live_sync_broker'})
ACCUMULATE_RULE = ('P61 交易代码按旧值累加写字段（SET 列 = 列 ± ... 不写; 持仓股数、均价、阶段由投影按成交重算后整值写入; '
                   '见 app/core_service/AGENTS.md 的 调和循环）')
ACCUMULATE_SQL = re.compile(r'(?is)\bSET\b.*?\b(\w+)\s*=\s*(?:COALESCE\s*\(\s*)?(?:\w+\.)?\1\b\s*(?:,[^)]*\)\s*)?[-+]')
TRADE_ATTR_RULE = ('P62 订单属性没从 .order / .orderStatus 读或撤单没传 Order 对象（Trade 上的状态、成交数、价格与单号从 '
                   'trade.orderStatus.<属性> 与 trade.order.<属性> 读; cancelOrder 只传 <trade>.order 或名叫 order / *_order 的 Order 对象; '
                   '见 app/core_service/AGENTS.md 的 下单与撤单铁律）')
MODIFY_ORDER_RULE = ('P62 调了不存在的 modifyOrder（改单用 placeOrder(contract, order) 复用原 orderId; '
                     '见 app/core_service/AGENTS.md 的 下单与撤单铁律）')
TRADE_NAME = re.compile(r'(^|_)trade$')
ORDER_NAME = re.compile(r'(^|_)order$')
TRADE_DIRECT_ATTRS = frozenset({'status', 'filled', 'remaining', 'avgFillPrice', 'lastFillPrice', 'permId', 'orderId',
                                'lmtPrice', 'auxPrice', 'totalQuantity', 'action', 'orderRef', 'clientId'})
EVENT_ORDER_RULE = ('P63 券商事件回调注册在 connectAsync 之后或事件名写错（同一函数里 <ib>.<事件> += 回调写在 connectAsync 之前; '
                    '事件名按 ib_async.IB.events, 断连是 disconnectedEvent; 见 app/core_service/AGENTS.md 的 请求、回调与超时）')
IB_EVENTS = frozenset({
    'connectedEvent', 'disconnectedEvent', 'updateEvent', 'pendingTickersEvent', 'barUpdateEvent', 'newOrderEvent',
    'orderModifyEvent', 'cancelOrderEvent', 'openOrderEvent', 'orderStatusEvent', 'execDetailsEvent',
    'commissionReportEvent', 'updatePortfolioEvent', 'positionEvent', 'accountValueEvent', 'accountSummaryEvent',
    'pnlEvent', 'pnlSingleEvent', 'scannerDataEvent', 'tickNewsEvent', 'newsBulletinEvent', 'wshMetaEvent', 'wshEvent',
    'errorEvent', 'timeoutEvent'})
EVENT_SUFFIX = 'Event'
EVENT_DEFER_RULE = ('P64 把券商事件交给延迟调度或直接等待（不写 ensure_future / create_task / wait_for / gather / shield(<事件>) '
                    '与 await <事件>; 等事件用 loop.create_future() 拿 future, <事件> += 回调同步注册, 用完 -= 解绑; '
                    '见 app/core_service/AGENTS.md 的 请求、回调与超时）')
EVENT_DEFER_CALLS = frozenset({'ensure_future', 'create_task', 'wait_for', 'gather', 'shield', 'wait'})
WAIT_FOR_RULE = ('P65 券商异步请求没包 asyncio.wait_for（每个 <ib>.<名>Async(...) 直接写成 asyncio.wait_for(<调用>, timeout=...) '
                 '的第一个实参, 不交给包装函数; connectAsync 用自带的 timeout, 不传 timeout=None; '
                 '见 app/core_service/AGENTS.md 的 请求、回调与超时）')
ASYNC_SUFFIX = 'Async'
CONNECT_ASYNC = 'connectAsync'
NEW_LOOP_RULE = ('P66 新建或启动事件循环的写法不在允许清单（只在 _cli() 与它调的 main() 里写 asyncio.run, '
                 '不写 new_event_loop / set_event_loop / run_until_complete / run_forever; 工作线程调券商异步方法用 asyncio.run_coroutine_threadsafe(..., 主循环); '
                 '见 app/core_service/AGENTS.md 的 错误边界与日志）')
NEW_LOOP_CALLS = frozenset({'run', 'new_event_loop', 'set_event_loop', 'run_until_complete', 'run_forever'})
NEW_LOOP_HOMES = frozenset({ENTRY_FUNC, MAIN_FUNC})
LOOP_RUN_CALL = 'run'
BOUNDARY_RULE = ('P67 越过模块边界引用（stock_broker 只由 stock_dispatch 引用, live_sync_broker 只由 live_sync_dispatch 引用; '
                 'stock_feed 与 stock_strategy 不引用派单层与券商层; app/web/ 下 web_app.py 以外的文件连函数体内也不引用 web.web_app; '
                 'ib_healthcheck.py 顶层不引用纸盘与实盘模块（函数里读实盘账号配置、模块顶层 if TYPE_CHECKING: 块里只供类型标注的导入除外, TYPE_CHECKING 写 from typing import TYPE_CHECKING）; '
                 '边界表是本脚本 IMPORT_BOUNDARIES; '
                 '见 app/core_service/paper/AGENTS.md 与 app/web/AGENTS.md 的 模块引用）')
IMPORT_BOUNDARIES = (
    ('core_service.paper.stock_broker', frozenset({'core_service.paper.stock_dispatch'})),
    ('core_service.live.live_sync_broker', frozenset({'core_service.live.live_sync_dispatch'})),
)
FORBIDDEN_IMPORTS = {
    'core_service.paper.stock_feed': ('core_service.paper.stock_dispatch', 'core_service.paper.stock_broker'),
    'core_service.paper.stock_strategy': ('core_service.paper.stock_dispatch', 'core_service.paper.stock_broker'),
}
WEB_MAIN = 'web.web_app'
TOP_LEVEL_FORBIDDEN = {'core_service.ib_healthcheck': ('core_service.paper', 'core_service.live')}
HISTORY_RULE = ('P68 推进仓位状态的写事务里没追加状态历史（同一个 with db_manager.write_transaction(conn): 块里调 '
                'insert_paper_position / update_paper_position_fields 写持仓表的、UPDATE 意图表与持仓表 SET status 的, '
                '同一块里调 insert_paper_position_history(...), 经本模块里调它的函数转调也算; '
                '见 app/core_service/paper/AGENTS.md 的 状态与模块边界）')
STATUS_UPDATE_SQL = re.compile(r'(?is)\bUPDATE\s+(?:paper_intents|positions)\s+SET\b(?:(?!\bWHERE\b).)*?\bstatus\s*=')
HISTORY_SQL = re.compile(r'(?is)\bINSERT\s+INTO\s+paper_position_history\b')
HISTORY_FUNCS = frozenset({'insert_paper_position_history'})
STOP_LOSS_RULE = ('P69 交易代码改写了止损价 stop_loss（stop_loss 由信号层定义, 仓位层只读; 实际止损写 actual_stop; '
                  '见 app/core_service/paper/AGENTS.md 的 仓位与风控）')
STOP_LOSS = 'stop_loss'
POSITION_FIELD_WRITER = 'update_position_fields'
PROTECT_FILTER_RULE = ('P72 保护单已挂过滤没走 protect_order_attached_sql（四个出场入口的「保护性止损单已挂上」判据只写在 '
                       'app/models/paper_orders.py 一处, 别处调它; 板块净暴露聚合 sector_exposure_aggregate 不带这道过滤; '
                       '见 app/core_service/paper/AGENTS.md 的 反向仓冲突）')
PROTECT_FILTER_HOME = 'app/models/paper_orders.py'
PROTECT_FILTER_NAME = 'protect_order_attached_sql'
PROTECT_FILTER_SQL = re.compile(r'(?is)EXISTS\s*\(\s*SELECT\b(?:[^()]|\([^()]*\))*?\bFROM\s+paper_orders\b'
                                r'(?:[^()]|\([^()]*\))*?\bperm_id\s*(?:!=|<>|>)\s*0')
AGGREGATE_HOME = ('app/models/positions.py', 'sector_exposure_aggregate')
PRICES_INSERT_RULE = ('P73 行情表写入不是 INSERT OR REPLACE INTO prices（写行情只用这一种; '
                      '见 app/data_pipeline/AGENTS.md 的 行情表写入约定）')
PRICES_DELETE_TX_RULE = ('P73 删旧行情与写新行情不在同一个写事务（调价格模型的 delete_ticker_prices / delete_all_prices 写在 '
                         'with db_manager.write_transaction(conn): 块里, 同一块里随后调价格模型 app/models/prices.py 里写行情的函数 '
                         '(函数里有 INSERT OR REPLACE INTO prices); 见 app/data_pipeline/AGENTS.md 的 行情表写入约定）')
PRICES_INSERT_SQL = re.compile(r'(?is)\b(?:INSERT|REPLACE)\s+(OR\s+(\w+)\s+)?INTO\s+(?:\w+\.)?prices\b')
BAD_DAY_RULE = ('P74 按标的写 bad_day 的语句不在登记的那一处（bad_day 保持市场级均匀; 按标的粒度写它只在价格模型 '
                'app/models/prices.py 的 mark_ticker_bad_days 一处, 供漂移换库回填调; 见 app/data_pipeline/AGENTS.md 的 价格基准漂移）')
BAD_DAY_TICKER_SQL = re.compile(r'(?is)\bUPDATE\s+(?:\w+\.)?prices\s+SET\b(?:(?!\bWHERE\b).)*\bbad_day\s*=.*?\bWHERE\b.*?'
                                r'\bticker\s*(?:=|IN\b)')
BAD_DAY_HOME = (PRICES_MODEL, 'mark_ticker_bad_days')
CONST_REWRITE_RULE = ('P75 运行时改写模块常量（不写 global <大写名>, 不给 <模块>.<大写名> 赋值; 命令行参数只作用于本次运行, '
                      '当参数一路传下去; 见 app/data_pipeline/AGENTS.md 的 编码约定）')
GET_JSON_RULE = ('P76 取请求 JSON 不是 request.get_json(silent=True)（只写这一种, 类型不对或正文为空时得 None 而不是 415; '
                 '见 app/web/AGENTS.md 的 Flask 端点开发约定）')
HTTP_CLIENT_RULE = ('P78 新建了 HTTP 客户端（请求 ExternalFeed 复用 app/data_pipeline/factset_api.py, Tiingo 走 '
                    'app/tiingo/fetch_tiingo_prices.py, 查 PyPI 上的最新版本走 app/trading_calendar.py, 下载发行方官网文件走 '
                    'app/data_pipeline/issuer_files.py; '
                    '别处只引 requests.exceptions 接错误）')
HTTP_CLIENT_HOMES = frozenset({'app/data_pipeline/factset_api.py', 'app/tiingo/fetch_tiingo_prices.py',
                                   'app/trading_calendar.py', 'app/data_pipeline/issuer_files.py'})
HTTP_LIBRARIES = frozenset({'requests', 'httpx', 'aiohttp', 'urllib3', 'http.client', 'urllib.request'})
HTTP_ERRORS_ATTR = 'exceptions'
ROW_LOOP_RULE = ('P79 逐行处理表格（表格按列整体运算: 列运算、groupby、merge、np.where; 不写 iterrows、itertuples、'
                 'apply(axis=1), 不对 to_dict(\'records\') 写循环, for 循环体里不拿循环变量当行标签取 .loc / .at / .iloc / .iat; '
                 '见 packs/python-web/rules/coding-standards.md 的 写法约定）')
ROW_LOOP_CALLS = frozenset({'iterrows', 'itertuples'})
ROW_INDEXERS = frozenset({'loc', 'at', 'iloc', 'iat'})
ROW_AXIS_VALUES = (1, 'columns')
RECORDS_ORIENT = 'records'
RETRY_RULE = ('P80 重试循环不是规定写法（重试只写 for attempt in range(<次数>), 不写计数的 while; 循环里的 try 只包只读查询, '
              'except 只接模块顶部的 TRANSIENT_<用途>_ERRORS 元组, 元组里只放网络断开、超时、限流、对方服务器临时出错这类暂时性错误; '
              '下单、撤单与资金操作不放进重试循环; 见 packs/python-web/rules/coding-standards.md 的 错误处理）')
RETRY_COUNTER = re.compile(r'(?i)attempt|retr|tries')
RETRY_ANON = '_'
TRANSIENT_TUPLE = re.compile(r'^TRANSIENT_\w*ERRORS$')
BROKER_ORDER_CALLS = frozenset({'placeOrder', 'cancelOrder', 'reqGlobalCancel'})
EMPTY_DEFAULT_RULE = ('P81 出错时没记完整异常就返回空值或零（except 里 return None、裸 return、[]、{}、()、0、\'\'、list()、dict()、set() '
                      '之前, 同一个 except 里先记完整异常: 这个分支发告警就调 alert(), 工具顺带记完整异常; 不发告警就调 '
                      'logger.exception(...); 见 packs/python-web/rules/coding-standards.md 的 错误处理）')
EMPTY_CALLS = frozenset({'list', 'dict', 'set'})
ALERT_ADVICE_RULE = ('P82 自建了告警标题常量（告警标题与正文由 alert() 自动生成, app/notifier.py 之外不定义 ALERT_* / *_TITLE '
                     '文字常量; 处置判断写进所在子系统说明; 见 packs/python-web/rules/coding-standards.md 的 错误处理）')
ALERT_NAME = re.compile(r'^ALERT_|_TITLE$')
UNREACHABLE_RULE = ('P83 有走不到的代码（return、raise、continue、break 之后同一层不再写语句; 条件不写成常量; '
                    '见 agent-framework/agents/complexity-reviewer.md 的 Step 2）')
TERMINAL_STATEMENTS = (ast.Return, ast.Raise, ast.Continue, ast.Break)
PASSTHROUGH_RULE = ('P84 函数只是原样转调另一个函数（函数体只有一句 return <另一函数>(<本函数形参原样按序>) 的不写, '
                    '调用方直接调内层; 转调 self 上的方法、经 *args / **kwargs 原样转调同样不写; '
                    '见 agent-framework/agents/complexity-reviewer.md 的 Step 4）')
SELF_NAMES = frozenset({'self', 'cls'})
SINGLE_IMPL_RULE = ('P85 抽象层不是规定写法（不写 *Factory、*Registry、*Plugin 类; 继承 Protocol / ABC、元类是 ABCMeta 或名叫 *Base、'
                    '*Interface、Abstract* 的抽象类在同一文件里至少有两个子类, 不到两个直接写那个实现; '
                    '见 agent-framework/agents/complexity-reviewer.md 的 Step 5）')
ABSTRACT_BASES = frozenset({'Protocol', 'ABC', 'ABCMeta'})
ABSTRACT_NAME = re.compile(r'(Base|Interface)$|^Abstract')
INDIRECTION_NAME = re.compile(r'(Factory|Registry|Plugin)$')
MIN_IMPLS = 2
LOOP_QUERY_RULE = ('P86 循环里逐行查库（for 循环体与推导式里不执行 SELECT / WITH 查询, execute 与 pandas read_sql / read_sql_query 同样; '
                   '先收齐要查的键, 循环外一次 WHERE <键> IN (...) 查询; 键多于 SQLite 参数上限时只写 '
                   'for i in range(0, len(<键>), <模块级批量常量>) 切块, 每块一次 WHERE ... IN (...) 查询）')
RANGE_STEP_ARGS = 3
IN_LIST_SQL = re.compile(r'(?is)\bIN\s*\(')
SELECT_SQL = re.compile(r'(?is)^\s*(?:SELECT|WITH)\b')
QUERY_CALLS = SQL_EXEC_METHODS | {'read_sql', 'read_sql_query'}
MONEY_STATE_RULE = ('P87 资金路径靠内存或到点放行防重（app/core_service/ 的模块顶层与类体不建空的可变容器: []、{}、set()、list()、dict()、'
                    'defaultdict(...)、deque(...)、OrderedDict(...)、Counter(...); 函数里不写 global; 防重派信号记在库里已有的记录上; '
                    '建表语句不建名含 expire、ttl、retry_after、release_at、hold_until、cooldown 的列; '
                    '见 app/core_service/AGENTS.md 的 资金路径总原则）')
MUTABLE_FACTORIES = frozenset({'defaultdict', 'deque', 'OrderedDict', 'Counter'})
EXPIRY_COLUMN = re.compile(r'(?i)\b\w*(expire|ttl\b|retry_after|release_at|hold_until|cooldown)\w*\b')
PRICE_ROUND_RULE = ('P88 券商层给订单价格没写成 round(<价格>, 2)（stock_broker.py 与 live_sync_broker.py 里 lmtPrice、auxPrice、'
                    'trailStopPrice、triggerPrice、adjustedStopPrice、adjustedStopLimitPrice、adjustedTrailingAmount 的赋值与关键字实参, '
                    'stopPrice 与 price 关键字实参, LimitOrder / StopOrder / StopLimitOrder 的价格位置实参, 一律写 round(<价格>, 2); '
                    '见 app/core_service/AGENTS.md 的 下单与撤单铁律）')
ORDER_PRICE_ATTRS = frozenset({'lmtPrice', 'auxPrice', 'trailStopPrice', 'triggerPrice', 'adjustedStopPrice',
                               'adjustedStopLimitPrice', 'adjustedTrailingAmount'})
ORDER_PRICE_KEYWORDS = ORDER_PRICE_ATTRS | {'stopPrice', 'price'}
ORDER_PRICE_POSITIONS = {'LimitOrder': (2,), 'StopOrder': (2,), 'StopLimitOrder': (2, 3)}
ROUND_DIGITS = 2
SESSION_ID_RULE = ('P89 写库参数取了会话订单号 .orderId（execute / executemany 的参数与拼参数的本函数局部变量里不取 .orderId; '
                   '券商单号列（如 perm_id）存券商的 permId, 认领、去重与回报对单用自家编号 orderRef; '
                   '见 app/core_service/AGENTS.md 的 下单与撤单铁律）')
SESSION_ORDER_ID = 'orderId'
PUSH_ADVANCE_RULE = ('P90 券商推送回调里推进了业务状态（<ib>.<事件> += 注册的回调, 不论是函数、self 上的方法还是 lambda, '
                     '只落事实表并叫醒主循环: 不调 transition_* 与投影线模块 stock_projection, 不写 UPDATE ... SET status; '
                     '阶段推进由主循环里的投影线做; '
                     '见 app/core_service/paper/AGENTS.md 的 状态与模块边界）')
STATUS_WRITE_SQL = re.compile(r'(?is)\bUPDATE\s+(?:paper_intents|positions|paper_orders|live_orders|live_positions|live_intents)\s+SET\b'
                              r'(?:(?!\bWHERE\b).)*?\bstatus\s*=')
STATE_ADVANCE_MODULES = frozenset({'stock_projection'})
TRANSITION_PREFIX = 'transition_'
SENTINEL_RULE = ('P91 拿券商价格字段做真假判断（lmtPrice、auxPrice、avgFillPrice、lastFillPrice、trailStopPrice 未设置时是极大哨兵值, '
                 '先按哨兵清洗成 None, 再写 is None 判断; 见 app/core_service/AGENTS.md 的 请求、回调与超时）')
SENTINEL_ATTRS = frozenset({'lmtPrice', 'auxPrice', 'avgFillPrice', 'lastFillPrice', 'trailStopPrice'})
SESSION_SLEEP_RULE = ('P92 会话里的活写死了歇满（app/core_service/ 里会话进行中跑的循环: 循环条件里有 session_running 或 '
                      'session_ended 的循环, 含这种循环的函数与它们调用的本模块函数里的循环; 歇只写 '
                      'await sleep_unless_session_ended(ctx, <秒数>), 不写 asyncio.sleep、time.sleep 与别的 sleep; '
                      '会话之间的重连外层循环不在会话里, 不管; 见 app/core_service/paper/AGENTS.md 的 订单表）')
SESSION_MARKERS = frozenset({'session_running', 'session_ended'})
WORKER_IB_RULE = ('P93 交给工作线程的函数直接调了券商连接（asyncio.to_thread / run_in_executor 跑的函数不碰 ib.*; '
                  '查连接、发单、撤单交回主事件循环用 asyncio.run_coroutine_threadsafe; 见 app/core_service/paper/AGENTS.md 的 订单表）')
WORKER_CALLS = {'to_thread': 0, 'run_in_executor': 1}
CANCEL_REASON_RULE = ('P94 写要撤原因没限定原值为空（UPDATE ... SET cancel_reason=? 的 WHERE 带 cancel_reason=\'\', 只从空写一次; '
                      '见 app/core_service/paper/AGENTS.md 的 订单表）')
CANCEL_REASON_SET = re.compile(r'(?is)\bUPDATE\b(?:(?!\bWHERE\b).)*\bSET\b(?:(?!\bWHERE\b).)*\bcancel_reason\s*=')
CANCEL_REASON_GUARD = re.compile(r"(?is)\bWHERE\b.*\bcancel_reason\s*(?:=\s*''|IS\s+NULL)")
MODEL_HOME = 'app/models/'
MODEL_SQL_RULE = ('P95 模型层外有落到各库表的读写语句（读写库语句只放模型层 app/models/ 包, 按表各一个文件、各一组读写入口, '
                  '其余代码调模型层; 按表名判, 表名清单 MODEL_TABLES 是纸盘库、实盘库、信号库、标的库、三份价格库与 Tiingo 库的全部表'
                  '与价格转换临时表 out; 读写语句含 CREATE [TEMP] TABLE 建表; 建库入口 app/db_init.py 不判）')
MODEL_TABLES = frozenset({
    'paper_intents', 'positions', 'paper_orders', 'paper_position_history', 'trading_pause', 'settings',
    'positions',
    'account_values', 'orders', 'executions', 'errors', 'heartbeat', 'nav_history', 'stock_positions_backup_fdx',
    'live_positions', 'live_intents', 'live_orders', 'capital_flow_plans', 'rebalance_plans', 'rebalance_targets',
    'close_nav', 'close_holdings', 'regime_log',
    'sample_app', 'instruments', 'sector_ratings', 'industries', 'prices', 'raw_prices', 'events',
    'adjusted_prices', 'etf_flows', 'ref_winrates', 'etf_score_vols', 'out',
})
MODEL_SQL = re.compile(r'(?is)^\s*(?:SELECT|INSERT|UPDATE|DELETE|REPLACE|WITH|CREATE\s+(?:TEMP\s+|TEMPORARY\s+)?TABLE)\b')
MODEL_TABLE_REF = re.compile(r'(?i)\b(?:FROM|JOIN|INTO|UPDATE|TABLE(?:\s+IF\s+NOT\s+EXISTS)?)\s+["`\[]?([A-Za-z_]\w*)')
VIEW_READBACK_RULE = ('P96 网页后端回读自己拼出的视图（交给页面的视图在最后一步一次拼好直接交出: 持仓汇总、净值状态这类先算成独立的变量, '
                      '再拼进视图; 判法是 app/web/ 下函数里绑定到字典字面量、本模块返回字典字面量的函数结果的名字, 又按写死的键取值）')
ASDICT_RULE = ('P97 读出的记录转成了字典（<记录>._asdict() 只写两种: 直接作 json.dumps 的第一个实参, 存库前转 JSON; '
               'app/web/ 下直接作 <视图>.update(...) 的实参, 拼交给页面的视图; '
               '别处要用字段就按字段取, 加工结果另建）')
ASDICT_METHOD = '_asdict'
KEY_READ_RULE = ('P99 应用代码里按写死的键取值不在白名单（app/ 下 <对象>[<键>] 与 '
                 '<对象>.get(<键>) 只用在: 网页请求 request 与从中取出的值, json / yaml 解析结果与从中取出的值, os.environ, '
                 '请求与响应的 headers, 模型层里库查询 fetchone / fetchall / execute 与 fetch_values / fetch_by_keys 取出的行, '
                 '每条非空返回都是上述值的本模块函数结果, 全大写常量表, '
                 '类型标注为 pandas 表格与序列 (pd.DataFrame、pd.Series) 与列名对数组表 (dict[str, np.ndarray]、dict[str, npt.NDArray[...]]、'
                 'dict[str, pd.Series]) 的名字及其经 .iloc / .loc / [...] 取出的结果, 标注写在函数参数与带标注的赋值上; '
                 '<键> 指字符串字面量, 也指绑定到字符串字面量的名字与遍历字符串元组的循环变量; '
                 'getattr / hasattr / setattr(<对象>, <名字>) 与等同 hasattr 的 <名字> in / not in dir(<对象>) 按名取属性一律不用 (名字写死还是变量都算), 直接写 <对象>.<字段>, 判类型用 isinstance, 只有告警工具 app/notifier.py 的 _field_name_items 用 getattr(<对象>, <字段名>) 展开字段; '
                 'app/notifier.py 里 P34 规定的模块身份两句 (取 f_globals 的 __spec__ 与 __name__) 不算; 函数的 **kwargs 不按键取, 要用的参数写成具名参数; '
                 '读出的记录用模型按字段取, 往字典里写值拼视图不受限）')
KEY_READ_SCOPE = 'app/'
KEY_READ_FRAME_MODULE = 'pandas'
KEY_READ_FRAME_TYPES = frozenset({'DataFrame', 'Series'})
KEY_READ_ARRAY_TYPES = frozenset({('numpy', 'ndarray'), ('numpy', 'NDArray'), ('pandas', 'Series')})
KEY_READ_FRAME_ACCESSORS = frozenset({'iloc', 'loc'})
KEY_READ_DICT_ARGC = 2
KEY_READ_ATTR_HOME = ('app/notifier.py', '_field_name_items')
KEY_READ_PARSE_CALLS = frozenset({'get_json', 'loads', 'load', 'safe_load'})
KEY_READ_ROW_CALLS = frozenset({'fetchone', 'fetchall', 'fetchmany', 'execute', 'fetch_values', 'fetch_by_keys'})
KEY_READ_MODEL_SCOPE = 'app/models/'
KEY_READ_ATTR_CALLS = frozenset({'getattr', 'hasattr', 'setattr'})
KEY_READ_DIR_CALL = 'dir'
KEY_READ_PASS_METHODS = frozenset({'get', 'items', 'values', 'copy'})
KEY_READ_CONST = re.compile(r'[A-Z][A-Z0-9_]*')
ALERT_COPY_RULE = ('P98 告警前把对象的字段抄成了下划线局部变量（调 alert() 的函数里不写只为告警抄录、之后没人读的 '
                   '_<名> = <局部变量>.<字段>; 告警工具自动展开记录与本项目自定义对象的简单字段, 抄录只留给它展不开的值, '
                   '如列表拼成的字符串; 参数标注为第三方库、标准库与内置类型的对象告警工具不展开, 其上的抄录不报）')
ALERT_COPY_EXEMPT_BASES = frozenset({'self', 'cls'})
LOGGER_NAME_RULE = ('T44 按名字过滤日志的名字不是现存模块的完整包路径（caplog.at_level / set_level 的 logger=、logging.getLogger(...) '
                    '与 caplog.records 里记录 .name 的比较写被测模块完整包路径, 如 core_service.paper.stock_main; '
                    '见 packs/python-web/rules/coding-standards.md 的 全仓同步）')
CAPLOG_LEVEL_CALLS = frozenset({'at_level', 'set_level'})
DATA_WRITE_RULE = ('T45 测试借数据层写入函数造数或改行（数据层 db_manager 与模型层 app/models/ 的写入入口不拿来造数改行: '
                   '造数用 tests/conftest.py 的 seed_<表名>, 改行用 update_<表名>; '
                   '只有被测入口就是它的 tests/test_db_manager__<函数名>.py、tests/models/test_<模型文件名>__<函数名>.py '
                   '与两处的 __integration.py 调它; '
                   '见 packs/python-web/rules/testing-standards.md 的 隔离）')
DATA_WRITE_PREFIXES = ('insert_', 'update_', 'upsert_', 'set_')
DATA_LAYER_MODULE = 'db_manager'
RELOAD_PARENT_RULE = ('T46 重新加载子包里的模块前没登记父包上的同名属性（同一个函数里先 monkeypatch.setattr(<父包>, \'<末段>\', '
                      '<父包上现有的模块>), 再 monkeypatch.delitem(sys.modules, \'<完整包路径>\', raising=False) 与 import_module; '
                      '见 packs/python-web/rules/testing-standards.md 的 结构）')
CALL_COUNT_RULE = ('T48 券商替身的下单撤单记录进了 len()（calls_of(\'placeOrder\' / \'cancelOrder\' / \'reqGlobalCancel\') '
                   '的结果不取 len(), 直接取或经变量取都算; 断言没调用写 == [], 调了的逐条断言记录的 .args / .kwargs; '
                   '见 packs/python-web/rules/testing-standards.md 的 判别力）')
RECORDED_ORDER_CALLS = frozenset({'placeOrder', 'cancelOrder', 'reqGlobalCancel'})
FIXED_TMP_RULE = ('T49 测试写了固定的 /tmp 路径或用了 tmp_path_factory（临时文件与库只用 tmp_path, 要多个目录就在它下面建子目录, '
                  '并行跑互不干扰; '
                  '见 packs/python-web/rules/testing-standards.md 的 隔离）')
FIXED_TMP = re.compile(r'^/tmp(/|$)')
TMP_FACTORY = 'tmp_path_factory'
REAL_SLEEP_RULE = ('T50 测试里写了歇（test_ 开头的测试函数里不写 time.sleep / asyncio.sleep; 替身与辅助函数里只许 '
                   'await asyncio.sleep(0), 模拟这里会停一下; 等别的线程或任务做到某一步, 让它置一个事件, 用 tests/conftest.py 的 '
                   'wait_signal / wait_thread 等那个事件; 改被测代码看到的时刻用假时钟; 模拟一直不结束的任务写 '
                   'await asyncio.Event().wait(); 见 packs/python-web/rules/testing-standards.md 的 结构）')
WAIT_HELPER_RULE = ('T51 测试里的等待没走带上限的等待工具（等别的任务、线程或事件只写 tests/conftest.py 的 '
                    "await wait_signal(<可等待对象>, '<在等什么>') 与 wait_thread(<线程或事件>, '<在等什么>'), "
                    '上限默认 WAIT_LIMIT_S 秒、超时报出在等什么; 不直接写 asyncio.wait_for、asyncio.wait、<对象>.wait() '
                    '与不带参数的 <对象>.join(); 模拟一直不结束的任务写的 await asyncio.Event().wait() 与 tests/conftest.py 里这两个工具自身的实现不管; '
                    '见 packs/python-web/rules/testing-standards.md 的 结构）')
ASSERT_MESSAGE_RULE = ('T52 测试的 assert 写了说明文字（只写 assert <条件>, 逗号后的说明一律不写; 意图由测试名表达, '
                       '失败时由 pytest 打出实际值与期望值; tests/conftest.py 同样; '
                       '见 packs/python-web/rules/testing-standards.md 的 结构）')
SAME_ORACLE_RULE = ('T53 测试的期望与用例表跟被测代码出自同一个外部库调用（测试里不调被测模块也调的同一个第三方库函数 (参数也相同) '
                    '去算期望值、生成用例, 库错了两边一起错、等于没验; 期望写成手写的字面量例子, 挑正常、边界这类有代表性的取值; '
                    '见 packs/python-web/rules/testing-standards.md 的 判别力）')
SIMILAR_HELPER_RULE = ('T54 测试辅助代码跟别的测试文件里的一份高度相似（同一段准备、替身、核对代码全项目只留一份: 放进用到它的测试文件共同的'
                       '最近一层 conftest.py, 各处改调它, 只在取值上不同的做成参数; 判法是语句不少于 4 条的顶层辅助函数, 忽略名字与取值后'
                       '结构相似度不低于 0.9; 见 packs/python-web/rules/testing-standards.md 的 结构）')
SIMILAR_HELPER_MIN_STMTS = 4
SIMILAR_HELPER_RATIO = 0.9
SHAPE_SKIP_TOKENS = frozenset({tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.ENDMARKER,
                               tokenize.COMMENT})
TEST_TOOL_MODULES = frozenset({'pytest'})
WAIT_HELPERS = frozenset({'wait_signal', 'wait_thread'})
ASYNCIO_WAITS = frozenset({'wait_for', 'wait'})
WAIT_HELPER_HOME = 'tests/conftest.py'
SLEEP_MODULES = frozenset({'time', 'asyncio'})
SLEEP_NAME = 'sleep'
STATIC_REF_RULE = ("S13 模板引静态资源不是 url_for('static', filename=...)（script src、link href、img src 只写 "
                   "{{ url_for('static', filename='<目录>/<文件>') }}, 不写外链与 /static/ 路径; 第三方库放 static/vendor/<包名>/; "
                   '见 app/web/AGENTS.md 的 模板约定）')
RESOURCE_ATTR = re.compile(r'''<(script|link|img)\b[^>]*?\b(src|href)\s*=\s*(["'])(.*?)\3''', re.IGNORECASE | re.DOTALL)
STATIC_URL_FOR = re.compile(r'''^\{\{\s*url_for\(\s*'static'\s*,\s*filename\s*=\s*'[^'{}]+'\s*\)\s*\}\}$''')
JS_FIELD_FORM_RULE = ('S18 页面脚本读字段不是点号加写死的字段名（读后端视图的字段只写 obj.field: 方括号只用于数字下标与名字以 index 结尾的下标变量 (含 i、j), '
                      '全大写的前端常量表按键取不在此列; 不写 ?. 与 ??, 不写 obj.field || 字面量、obj ? obj.field : 兜底值 (按单行判, 条件与取值是同一个点号前缀) 这类读不到时的兜底; '
                      '读到的字段由 web-field-check.sh 对数据接口真实返回比对）')
JS_OPTIONAL = re.compile(r'\?\.(?!\d)|\?\?')
JS_LITERAL_FALLBACK = re.compile(r"\.\s*[A-Za-z_$][\w$]*\s*\|\|\s*(?:''|\"\"|``|-?\d|\[|\{|(?:null|undefined|true|false)\b)")
JS_TERNARY_FALLBACK = re.compile(r'(?<![\w$.])([A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)*)\s*\?\s*\1\.[A-Za-z_$][\w$]*\s*:')
JS_BRACKET = re.compile(r'(?<![\w$.])([A-Za-z_$][\w$.]*|\)|\])\s*\[((?:[^\[\]\n]|\[[^\[\]\n]*\])*)\]')
JS_INDEX_KEY = re.compile(r'\s*(?:\d+|i|j|k|[\w$.]*[iI]ndex|[\w$.]+\.length\s*-\s*\d+)\s*')
JS_CONST_TABLE = re.compile(r'[A-Z][A-Z0-9_]*')
JS_KEYWORDS = frozenset({'return', 'typeof', 'in', 'of', 'case', 'else', 'delete', 'void', 'new', 'const', 'let', 'var',
                         'await', 'yield', 'throw'})
VENDOR_DIR_RULE = ('S14 第三方库目录名带版本号（static/vendor/<包名>/<文件>, 目录只写包名, 版本号记在交付记录; '
                   '见 app/web/AGENTS.md 的 静态资源本地化）')
VENDOR_DIR = 'app/web/static/vendor'
VERSIONED_DIR = re.compile(r'\d+[._-]\d+|[-_]v?\d+$|@')
CHART_COLOR_RULE = ('S15 自有脚本里写了颜色字面量（要用颜色时只在运行时读设计变量: getComputedStyle 取 variables.css 里的变量, '
                    '不把取值抄成字面量; 见 app/web/AGENTS.md 的 样式分层与设计系统）')
JS_HEX_COLOR = re.compile(r'''(["'])\s*(#[0-9a-fA-F]{3,8})\s*\1''')
JS_RGB_COLOR = re.compile(r'''(["'])\s*(rgba?\(\s*\d[\d\s.,%]*\))\s*\1''')
ALIGN_RULE = ('S16 表头与数据列的对齐类名不一致（同一张表里 <th> 与对应 <td> 标同一种: 数字列两边都标 class="r", '
              '其余两边都不标或同标; 见 app/web/AGENTS.md 的 样式分层与设计系统）')
ALIGN_CLASSES = frozenset({'l', 'c', 'r'})
TABLE_ROW = re.compile(r'<tr\b[^>]*>(.*?)</tr>', re.IGNORECASE | re.DOTALL)
TABLE_CELL = re.compile(r'''<(th|td)\b((?:\{\{.*?\}\}|\{%.*?%\}|\$\{[^}]*\}|[^>{$])*)>''', re.IGNORECASE | re.DOTALL)
CLASS_ATTR = re.compile(r'''\bclass\s*=\s*(["'])(.*?)\1''', re.DOTALL)
TEMPLATE_EXPR = re.compile(r'\{\{.*?\}\}|\{%.*?%\}|\$\{[^}]*\}', re.DOTALL)
CELL_COLOR_RULE = ('S17 颜色类名打在 div / span 上而组件层没为那个位置写规则（td.<颜色类> 这类颜色类名打在 <td> 上; '
                   '内层元素要上色先在 components.css 写出带它所在位置的规则, 如 .stat-value.green; '
                   '见 app/web/AGENTS.md 的 templates 颜色 class 必须打在 <td> 上）')
INNER_TAG_CLASS = re.compile(r'''<(div|span)\b[^>]*?\bclass\s*=\s*(["'])(.*?)\2''', re.IGNORECASE | re.DOTALL)
CSS_RULE_BLOCK = re.compile(r'([^{}]+)\{([^{}]*)\}')
CSS_COLOR_DECL = re.compile(r'(?<![-\w])color\s*:')



def _items_call(node):
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'items'
            and not node.args and not node.keywords)


def _kv_names(target):
    if (isinstance(target, ast.Tuple) and len(target.elts) == len(KV_NAMES)
            and all(isinstance(e, ast.Name) for e in target.elts)):
        return tuple(e.id for e in target.elts)
    return None


def _binds_kv(target):
    return isinstance(target, ast.Tuple) and any(isinstance(e, ast.Name) and e.id in KV_NAMES for e in target.elts)


def _outer_kv_bound(node, parents):
    child, cur = node, parents.get(id(node))
    while cur is not None and not isinstance(cur, SCOPE_NODES):
        if isinstance(cur, (ast.For, ast.AsyncFor)) and child is not cur.iter and _binds_kv(cur.target):
            return True
        if isinstance(cur, COMPREHENSIONS):
            earlier = cur.generators[:next((i for i, g in enumerate(cur.generators) if g is child), len(cur.generators))]
            if any(_binds_kv(g.target) for g in earlier):
                return True
        child, cur = cur, parents.get(id(cur))
    return False


def _kv_ok(names, node, parents):
    if names == KV_NAMES:
        return True
    if not names or not names[0].endswith(KV_SUFFIXES[0]):
        return False
    prefix = names[0][:-len(KV_SUFFIXES[0])]
    return bool(prefix) and names[1] == prefix + KV_SUFFIXES[1] and _outer_kv_bound(node, parents)


def _check_kv_loops(rel, tree, parents, block):
    hits = {f'{rel}:{n.target.lineno}（{ast.unparse(n.target)}）' for n in ast.walk(tree)
            if isinstance(n, (ast.For, ast.AsyncFor, ast.comprehension)) and _items_call(n.iter)
            and not _kv_ok(_kv_names(n.target), n, parents)}
    block.extend((KV_RULE, hit) for hit in sorted(hits))


@functools.cache
def _app_modules(wt):
    out = {}
    for path in _py_files(wt, (APP_DIR_NAME,)):
        rel = os.path.relpath(path, wt)
        out[_module_dotted(rel)] = rel
    return out


def _import_candidates(n, package=None):
    if isinstance(n, ast.Import):
        return [a.name for a in n.names]
    if isinstance(n, ast.ImportFrom) and n.module and not n.level:
        return [n.module, *(f'{n.module}.{a.name}' for a in n.names)]
    if isinstance(n, ast.ImportFrom) and n.level and package is not None:
        parts = package.split('.')[:len(package.split('.')) - n.level + 1]
        base = '.'.join([*parts, n.module] if n.module else parts)
        return [base, *(f'{base}.{a.name}' for a in n.names)] if parts else []
    if isinstance(n, ast.Call) and _call_name(n) == 'import_module' and n.args and _literal_str(n.args[0]):
        return [n.args[0].value]
    return []


def _resolved_imports(tree, modules):
    out = []
    for n in ast.walk(tree):
        cands = _import_candidates(n)
        if isinstance(n, ast.ImportFrom):
            subs = [c for c in cands[1:] if c in modules]
            cands = subs or cands[:1]
        out.extend((n.lineno, c) for c in cands if c in modules)
    return out


@functools.cache
def _app_import_graph(wt):
    modules = _app_modules(wt)
    graph, entries = {}, set()
    for dotted, rel in modules.items():
        tree = parse(os.path.join(wt, rel))[0]
        if tree is None:
            continue
        graph[dotted] = _resolved_imports(tree, modules)
        if _has_main_block(tree):
            entries.add(dotted)
    return graph, entries


def _import_closure(graph, start):
    seen, stack = set(), [start]
    while stack:
        for _, target in graph.get(stack.pop(), []):
            if target not in seen:
                seen.add(target)
                stack.append(target)
    return seen


def _check_entry_cycles(rel, wt, block):
    graph, entries = _app_import_graph(wt)
    modules = _app_modules(wt)
    me = _module_dotted(rel)
    pairs = {(me, entry) for _, entry in graph.get(me, []) if entry in entries and entry != me}
    if me in entries:
        pairs |= {(importer, me) for importer in _import_closure(graph, me) - {me}
                  if any(target == me for _, target in graph.get(importer, []))}
    for importer, entry in sorted(pairs):
        if importer in _import_closure(graph, entry):
            lines = sorted(line for line, target in graph.get(importer, []) if target == entry)
            block.append((ENTRY_CYCLE_RULE, f'{modules[importer]}:{lines[0]}（{entry}）'))


def _package_names(init_path):
    tree = parse(init_path)[0] if os.path.isfile(init_path) else None
    if tree is None:
        return set()
    names = {a.asname or a.name.split('.')[0] for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))
             for a in n.names}
    return names | {t.id for n in tree.body if isinstance(n, ast.Assign) for t in n.targets if isinstance(t, ast.Name)} | {
        n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}


def _package_path_exists(wt, dotted):
    parts = dotted.split('.')
    path = os.path.join(wt, APP_DIR_NAME, parts[0])
    if not os.path.isdir(path):
        return False
    for part in parts[1:]:
        if os.path.isfile(os.path.join(path, f'{part}.py')):
            return True
        if not os.path.isdir(os.path.join(path, part)):
            return part in _package_names(os.path.join(path, '__init__.py'))
        path = os.path.join(path, part)
    return True


def _path_scan_files(wt):
    for top in PATH_SCAN_DIRS:
        for dp, dirs, names in os.walk(os.path.join(wt, top)):
            dirs[:] = sorted(d for d in dirs if d != '__pycache__')
            for fn in sorted(names):
                if fn.endswith(PATH_SCAN_SUFFIXES):
                    yield os.path.relpath(os.path.join(dp, fn), wt)


def check_stale_package_paths(wt, block):
    for rel in _path_scan_files(wt):
        try:
            with open(os.path.join(wt, rel), encoding='utf-8') as fh:
                text = fh.read()
        except (OSError, UnicodeDecodeError):
            continue
        hits = [(m.start(2), m.group(2)) for m in PACKAGE_PATH_TEXT.finditer(text)]
        hits += [(m.start(1), m.group(1)) for m in COMMAND_MODULE_TEXT.finditer(text)]
        for pos, dotted in sorted(set(hits)):
            if not _package_path_exists(wt, dotted):
                block.append((STALE_PATH_RULE, f'{rel}:{text.count(chr(10), 0, pos) + 1}（{dotted}）'))


def _check_test_only_branches(rel, tree, block):
    for n in ast.walk(tree):
        name = _identifier_of(n) if isinstance(n, (ast.Name, ast.Attribute)) else None
        if name in TEST_ONLY_NAMES or (_literal_str(n) and n.value in TEST_ONLY_NAMES):
            block.append((TEST_BRANCH_RULE, f'{rel}:{n.lineno}（{name or n.value}）'))


def _top_assign_owner(tree):
    owner = {}
    for stmt in tree.body:
        if isinstance(stmt, ast.Assign):
            for t in stmt.targets:
                if isinstance(t, ast.Name):
                    owner.update((id(c), t.id) for c in ast.walk(stmt.value))
    return owner


def _check_pending_states(rel, tree, block):
    owner = _top_assign_owner(tree)
    for n in ast.walk(tree):
        if not _literal_str(n):
            continue
        if n.value in PENDING_STATES and (rel, owner.get(id(n))) not in PENDING_STATE_HOMES:
            block.append((PENDING_STATE_RULE, f'{rel}:{n.lineno}（{n.value}）'))
        elif n.value not in PENDING_STATES and PENDING_STATE_TEXT.search(n.value):
            block.append((PENDING_STATE_RULE, f'{rel}:{n.lineno}（{PENDING_STATE_TEXT.search(n.value).group()}）'))


def _credential_ref(node):
    name = _identifier_of(node) if isinstance(node, (ast.Name, ast.Attribute)) else None
    return bool(name and ((name.isupper() and CREDENTIAL_NAME.search(name)) or name in CREDENTIAL_LOCALS))


def _sink_call(call):
    return _is_logger_call(call, LOGGER_METHODS) or (isinstance(call.func, ast.Name) and call.func.id == 'print')


def _check_credentials(rel, tree, block):
    sinks = [c for c in ast.walk(tree) if isinstance(c, ast.Call) and _sink_call(c)]
    sinks += [r.exc for r in ast.walk(tree) if isinstance(r, ast.Raise) and isinstance(r.exc, ast.Call)]
    for call in sinks:
        for arg in [*call.args, *(kw.value for kw in call.keywords)]:
            for m in ast.walk(arg):
                if _credential_ref(m):
                    block.append((CREDENTIAL_RULE, f'{rel}:{m.lineno}（{ast.unparse(m)}）'))
    for n in ast.walk(tree):
        if _literal_str(n) and SECRET_LITERAL.match(n.value):
            block.append((CREDENTIAL_RULE, f'{rel}:{n.lineno}（长文字 {n.value[:6]}…）'))


def _bound_identifiers(n):
    if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [n.name]
    if isinstance(n, ast.arg):
        return [n.arg]
    if isinstance(n, (ast.Name, ast.Attribute)):
        return [_identifier_of(n)]
    if isinstance(n, ast.alias):
        return [n.asname or n.name.split('.')[-1]]
    return []


def _check_fake_names(rel, tree, block):
    seen = set()
    for n in ast.walk(tree):
        for name in _bound_identifiers(n):
            line = getattr(n, 'lineno', None)
            if name and FAKE_NAME.search(name) and (line, name) not in seen:
                seen.add((line, name))
                block.append((FAKE_NAME_RULE, f'{rel}:{line}（{name}）'))


def _sql_roots(tree):
    consts = _module_str_constants(tree)
    parents = _parent_map(tree)
    owner = _function_owner(tree)
    return [(n, _sql_text(n, consts), owner.get(id(n))) for n in ast.walk(tree) if _is_string_root(n, parents)]


def _check_delete_sql(rel, roots, block):
    for n, text, fn in roots:
        home_sql = DELETE_HOMES.get((rel, fn))
        if DELETE_SQL.search(text) and not (home_sql and home_sql.match(text)):
            block.append((DELETE_RULE, f'{rel}:{n.lineno}'))


def _sql_writes(text):
    out = [(m.group(1), frozenset(col for col, _ in SET_COLUMN.findall(m.group(2))))
           for m in UPDATE_SET_SQL.finditer(text)]
    for m in INSERT_COLS_SQL.finditer(text):
        cols = m.group(3)
        out.append((m.group(1), None if cols is None else frozenset(c.strip().strip('"`[]') for c in cols.split(','))))
    return out


def _writer_allowed(rel, fn, homes):
    return (rel, None) in homes or (rel, fn) in homes


def _check_writer_homes(rel, roots, block):
    for n, text, fn in roots:
        for table, cols in _sql_writes(text):
            for home_table, home_cols, homes in WRITER_HOMES:
                touched = cols is None or home_cols is None or cols & home_cols
                if table == home_table and touched and not _writer_allowed(rel, fn, homes):
                    shown = ','.join(sorted((cols & home_cols) if cols and home_cols else cols or ['*']))
                    block.append((WRITER_RULE, f'{rel}:{n.lineno}（{table}.{shown}）'))


def _check_model_writer_callers(rel, tree, block):
    owner = _function_owner(tree)
    for call in ast.walk(tree):
        callers = MODEL_WRITER_CALLERS.get(_call_name(call)) if isinstance(call, ast.Call) else None
        if callers is not None and not _writer_allowed(rel, owner.get(id(call)), callers):
            block.append((WRITER_RULE, f'{rel}:{call.lineno}（{_call_name(call)} 只由登记的调用方调）'))


def _set_placeholder_index(sql, column):
    m = UPDATE_SET_SQL.search(sql)
    if not m:
        return None
    for col in re.finditer(r'(\w+)\s*=\s*\?', m.group(2)):
        if col.group(1) == column:
            return sql[:m.start(2) + col.end() - 1].count('?')
    return None


def _confirm_write(call, consts):
    if _call_name(call) not in SQL_EXEC_METHODS or not call.args:
        return False
    sql = _sql_text(call.args[0], consts)
    m = UPDATE_SET_SQL.search(sql)
    if not m or m.group(1) != CONFIRM_TABLE:
        return False
    if re.search(r"\bstatus\s*=\s*'" + CONFIRM_STATUS_TEXT + "'", m.group(2)):
        return True
    index = _set_placeholder_index(sql, 'status')
    params = call.args[1] if len(call.args) > 1 else None
    if index is None or not isinstance(params, (ast.Tuple, ast.List)) or index >= len(params.elts):
        return False
    value = params.elts[index]
    return (isinstance(value, ast.Name) and value.id == CONFIRM_STATUS_NAME) or (
        _literal_str(value) and value.value == CONFIRM_STATUS_TEXT)


def _check_confirm_writer(rel, tree, block):
    consts = _module_str_constants(tree)
    owner = _function_owner(tree)
    for call in ast.walk(tree):
        if isinstance(call, ast.Call) and _confirm_write(call, consts) and (rel, owner.get(id(call))) != CONFIRM_HOME:
            block.append((WRITER_RULE, f'{rel}:{call.lineno}（{CONFIRM_TABLE}.status={CONFIRM_STATUS_TEXT}）'))


def _check_constraints(rel, roots, block):
    for n, text, _ in roots:
        for m in CHECK_HEAD.finditer(text):
            depth, i = 1, m.end()
            while i < len(text) and depth:
                depth += {'(': 1, ')': -1}.get(text[i], 0)
                i += 1
            expr = ' '.join(text[m.end():i - 1].split())
            if expr not in ALLOWED_CHECKS:
                block.append((CHECK_RULE, f'{rel}:{n.lineno}（CHECK ({expr})）'))


def _check_ticker_joins(rel, roots, block):
    for n, text, _ in roots:
        masked = SQL_LITERAL.sub("''", text)
        if TICKER_JOIN_SQL.search(masked):
            block.append((TICKER_JOIN_RULE, f'{rel}:{n.lineno}（{TICKER_JOIN_SQL.search(masked).group().strip()}）'))


def _freq_arg(call):
    name = _call_name(call)
    kw = next((k.value for k in call.keywords if k.arg == FREQ_CALLS[name]), None)
    if kw is None and name in FREQ_POSITIONAL and call.args:
        return call.args[0]
    return kw


def _check_weekly_freq(rel, tree, block):
    consts = _module_str_constants(tree)
    for call in ast.walk(tree):
        if not (isinstance(call, ast.Call) and _call_name(call) in FREQ_CALLS):
            continue
        arg = _freq_arg(call)
        text = _static_text(arg, consts) if arg is not None else ''
        if (text.upper().startswith('W') and text != WEEKLY_HOME) or (
                arg is not None and not text and _call_name(call) == 'resample'):
            block.append((WEEKLY_RULE, f'{rel}:{call.lineno}（{ast.unparse(arg)}）'))


def _chain_names(node):
    names = []
    while isinstance(node, (ast.Attribute, ast.Call, ast.Subscript)):
        if isinstance(node, ast.Attribute):
            names.append(node.attr)
        node = node.func if isinstance(node, ast.Call) else node.value
    if isinstance(node, ast.Name):
        names.append(node.id)
    return names


def _broker_touch(n):
    if isinstance(n, ast.Await):
        return 'await'
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute):
        receiver = _chain_names(n.func.value)
        if 'ib' in receiver or (receiver and receiver[-1] in BROKER_MODULE_NAMES):
            return ast.unparse(n.func)
    return None


def _check_lock_waits(rel, tree, block):
    for w in ast.walk(tree):
        if not _is_write_tx_with(w):
            continue
        for stmt in w.body:
            for n in _walk_no_defs(stmt):
                hit = _broker_touch(n)
                if hit:
                    block.append((LOCK_WAIT_RULE, f'{rel}:{n.lineno}（{hit}）'))


def _check_accumulations(rel, roots, block):
    for n, text, _ in roots:
        m = ACCUMULATE_SQL.search(text)
        if m and re.search(r'(?i)\bUPDATE\b', text):
            block.append((ACCUMULATE_RULE, f'{rel}:{n.lineno}（{m.group(1)}）'))


def _trade_receiver(node):
    name = _identifier_of(node) if isinstance(node, (ast.Name, ast.Attribute)) else None
    return bool(name and TRADE_NAME.search(name))


def _cancel_arg_ok(arg):
    if isinstance(arg, ast.Attribute) and arg.attr == 'order':
        return True
    return isinstance(arg, ast.Name) and ORDER_NAME.search(arg.id) is not None


def _check_trade_forms(rel, tree, block):
    for n in ast.walk(tree):
        if isinstance(n, ast.Attribute) and n.attr in TRADE_DIRECT_ATTRS and _trade_receiver(n.value):
            block.append((TRADE_ATTR_RULE, f'{rel}:{n.lineno}（{ast.unparse(n)}）'))
        if isinstance(n, ast.Call) and _call_name(n) == 'cancelOrder' and not (
                len(n.args) == 1 and not n.keywords and _cancel_arg_ok(n.args[0])):
            block.append((TRADE_ATTR_RULE, f'{rel}:{n.lineno}（{ast.unparse(n)}）'))
        if _identifier_of(n) == 'modifyOrder' and isinstance(n, (ast.Name, ast.Attribute)):
            block.append((MODIFY_ORDER_RULE, f'{rel}:{n.lineno}'))


def _ib_event_attr(node):
    return (isinstance(node, ast.Attribute) and node.attr.endswith(EVENT_SUFFIX)
            and _chain_names(node.value)[:1] == ['ib'])


def _check_event_forms(rel, tree, block):
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        connects = [c.lineno for c in _walk_no_defs(fn) if isinstance(c, ast.Call) and _call_name(c) == CONNECT_ASYNC]
        for n in _walk_no_defs(fn):
            if (connects and isinstance(n, ast.AugAssign) and isinstance(n.op, ast.Add)
                    and isinstance(n.target, ast.Attribute) and n.target.attr.endswith(EVENT_SUFFIX)
                    and n.lineno > min(connects)):
                block.append((EVENT_ORDER_RULE, f'{rel}:{n.lineno}（{ast.unparse(n.target)}）'))
    for n in ast.walk(tree):
        if _ib_event_attr(n) and n.attr not in IB_EVENTS:
            block.append((EVENT_ORDER_RULE, f'{rel}:{n.lineno}（{n.attr}）'))
        deferred = (isinstance(n, ast.Call) and _call_name(n) in EVENT_DEFER_CALLS
                    and any(_event_like(a) for a in n.args))
        if deferred or (isinstance(n, ast.Await) and _event_like(n.value)):
            block.append((EVENT_DEFER_RULE, f'{rel}:{n.lineno}'))


def _event_like(node):
    name = _identifier_of(node) if isinstance(node, (ast.Name, ast.Attribute)) else None
    return bool(name and name.endswith(EVENT_SUFFIX))


def _async_request_ok(call, parents):
    if _call_name(call) == CONNECT_ASYNC:
        return not any(k.arg == 'timeout' and isinstance(k.value, ast.Constant) and k.value.value is None
                       for k in call.keywords)
    parent = parents.get(id(call))
    if not isinstance(parent, ast.Call) or call not in parent.args:
        return False
    return _call_name(parent) == 'wait_for' and parent.args[0] is call


def _check_async_requests(rel, tree, parents, block):
    for n in ast.walk(tree):
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr.endswith(ASYNC_SUFFIX)
                and n.func.attr != ASYNC_SUFFIX and not _async_request_ok(n, parents)):
            block.append((WAIT_FOR_RULE, f'{rel}:{n.lineno}（{ast.unparse(n.func)}）'))


def _check_new_loops(rel, tree, block):
    owner = _function_owner(tree)
    for n in ast.walk(tree):
        if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in NEW_LOOP_CALLS):
            continue
        receiver = _chain_names(n.func.value)
        on_asyncio = receiver == ['asyncio']
        if (on_asyncio or n.func.attr in LOOP_RUNNER_ATTRS) and (
                n.func.attr != LOOP_RUN_CALL or owner.get(id(n)) not in NEW_LOOP_HOMES):
            block.append((NEW_LOOP_RULE, f'{rel}:{n.lineno}（{ast.unparse(n.func)}）'))


def _dotted_match(target, prefix):
    return target == prefix or target.startswith(prefix + '.')


def _is_type_checking_test(tree, test):
    imported = any(isinstance(n, ast.ImportFrom) and n.module == 'typing' and n.level == 0
                   and any(a.name == 'TYPE_CHECKING' and a.asname is None for a in n.names) for n in tree.body)
    return imported and isinstance(test, ast.Name) and test.id == 'TYPE_CHECKING'


def _check_import_boundaries(rel, tree, block):
    me = _module_dotted(rel)
    package = me if rel.endswith('__init__.py') else me.rpartition('.')[0]
    type_only = {id(n) for stmt in tree.body if isinstance(stmt, ast.If) and _is_type_checking_test(tree, stmt.test)
                 for body_stmt in stmt.body for n in ast.walk(body_stmt)}
    top = {id(n) for n in _walk_no_defs(tree)} - type_only
    for n in ast.walk(tree):
        cands = _import_candidates(n, package)
        bad = [c for c in cands for mod, allowed in IMPORT_BOUNDARIES if c == mod and me not in allowed and me != mod]
        forbidden = FORBIDDEN_IMPORTS.get(me, ()) + ((WEB_MAIN,) if me.startswith('web.') and me != WEB_MAIN else ())
        bad += [c for c in cands for prefix in forbidden if _dotted_match(c, prefix)]
        if id(n) in top:
            bad += [c for c in cands for prefix in TOP_LEVEL_FORBIDDEN.get(me, ()) if _dotted_match(c, prefix)]
        if bad:
            block.append((BOUNDARY_RULE, f'{rel}:{n.lineno}（{sorted(set(bad))[0]}）'))


def _block_sql(node, consts):
    return [_sql_text(c, consts) for c in ast.walk(node) if isinstance(c, (ast.Constant, ast.JoinedStr))
            or (isinstance(c, ast.Name) and c.id in consts)]


def _history_writers(tree, consts):
    funcs = [f for f in tree.body if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))]
    names = set(HISTORY_FUNCS)
    while True:
        more = {f.name for f in funcs if f.name not in names and (
            any(HISTORY_SQL.search(t) for t in _block_sql(f, consts))
            or any(isinstance(c, ast.Call) and _call_name(c) in names for c in ast.walk(f)))}
        if not more:
            return names
        names |= more


def _check_history_writes(rel, tree, block):
    consts = _module_str_constants(tree)
    history = _history_writers(tree, consts)
    for w in ast.walk(tree):
        if not _is_write_tx_with(w):
            continue
        texts = [t for stmt in w.body for t in _block_sql(stmt, consts)]
        writes = any(isinstance(c, ast.Call) and _call_name(c) in PAPER_POSITION_WRITERS for s in w.body for c in ast.walk(s))
        if (writes or any(STATUS_UPDATE_SQL.search(t) for t in texts)) and not (
                any(HISTORY_SQL.search(t) for t in texts)
                or any(isinstance(c, ast.Call) and _call_name(c) in history for s in w.body for c in ast.walk(s))):
            block.append((HISTORY_RULE, f'{rel}:{w.lineno}'))


def _check_stop_loss_writes(rel, tree, roots, block):
    for n, text, _ in roots:
        if any(cols and STOP_LOSS in cols for _, cols in _sql_writes(text)):
            block.append((STOP_LOSS_RULE, f'{rel}:{n.lineno}'))
    for n in ast.walk(tree):
        stored = (isinstance(n, ast.Subscript) and isinstance(n.ctx, ast.Store) and _literal_str(n.slice)
                  and n.slice.value == STOP_LOSS) or (
                isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Store) and n.attr == STOP_LOSS)
        passed = isinstance(n, ast.Call) and _call_name(n) == POSITION_FIELD_WRITER and any(
            k.arg == STOP_LOSS for k in n.keywords)
        if stored or passed:
            block.append((STOP_LOSS_RULE, f'{rel}:{n.lineno}'))


def _check_protect_filter(rel, tree, roots, block):
    if rel != PROTECT_FILTER_HOME:
        block.extend((PROTECT_FILTER_RULE, f'{rel}:{n.lineno}') for n, text, _ in roots if PROTECT_FILTER_SQL.search(text))
    if rel != AGGREGATE_HOME[0]:
        return
    fn = _top_function(tree, AGGREGATE_HOME[1])
    if fn is None:
        block.append((PROTECT_FILTER_RULE, f'{rel}（登记的函数 {AGGREGATE_HOME[1]} 不存在, 改登记表）'))
        return
    consts = _module_str_constants(tree)
    if any(_identifier_of(n) == PROTECT_FILTER_NAME for n in ast.walk(fn) if isinstance(n, (ast.Name, ast.Attribute))) or any(
            PROTECT_FILTER_SQL.search(t) for t in _block_sql(fn, consts)):
        block.append((PROTECT_FILTER_RULE, f'{rel}:{fn.lineno}（{AGGREGATE_HOME[1]}）'))


def _local_writer_functions(tree, pattern):
    consts = _module_str_constants(tree)
    return {fn.name for fn in tree.body if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef))
            and any(pattern.search(t) for t in _block_sql(fn, consts))}


def _model_writer_names(wt, rel, pattern):
    path = os.path.join(wt, rel)
    tree = parse(path)[0] if os.path.isfile(path) else None
    return _local_writer_functions(tree, pattern) if tree is not None else set()


def _enclosing_write_tx(node, parents):
    tx = parents.get(id(node))
    while tx is not None and not _is_write_tx_with(tx) and not isinstance(tx, SCOPE_NODES):
        tx = parents.get(id(tx))
    return tx if _is_write_tx_with(tx) else None


def _tx_calls(tx, names, after):
    return any(isinstance(n, ast.Call) and _call_name(n) in names and n is not after
               and (n.lineno, n.col_offset) > (after.lineno, after.col_offset)
               for stmt in tx.body for n in ast.walk(stmt))


def _check_prices_writes(rel, tree, roots, parents, wt, block):
    for n, text, _ in roots:
        m = PRICES_INSERT_SQL.search(text)
        if m and (m.group(2) or '').upper() != 'REPLACE':
            block.append((PRICES_INSERT_RULE, f'{rel}:{n.lineno}'))
    writers = None
    for call in ast.walk(tree):
        if not (isinstance(call, ast.Call) and _call_name(call) in PRICES_DELETE_FUNCS):
            continue
        writers = _model_writer_names(wt, PRICES_MODEL, PRICES_INSERT_SQL) if writers is None else writers
        tx = _enclosing_write_tx(call, parents)
        if tx is None or not _tx_calls(tx, writers, call):
            block.append((PRICES_DELETE_TX_RULE, f'{rel}:{call.lineno}（{_call_name(call)}）'))


def _check_bad_day_writes(rel, roots, block):
    for n, text, fn in roots:
        if BAD_DAY_TICKER_SQL.search(text) and (rel, fn) != BAD_DAY_HOME:
            block.append((BAD_DAY_RULE, f'{rel}:{n.lineno}'))


def _check_constant_rewrites(rel, tree, wt, block):
    mods = _imported_app_modules(tree, wt)[0]
    for n in ast.walk(tree):
        if isinstance(n, ast.Global):
            block.extend((CONST_REWRITE_RULE, f'{rel}:{n.lineno}（global {name}）') for name in n.names if name.isupper())
        for t in _global_write_targets(n):
            if isinstance(t, ast.Attribute) and t.attr.isupper() and isinstance(t.value, ast.Name) and t.value.id in mods:
                block.append((CONST_REWRITE_RULE, f'{rel}:{n.lineno}（{ast.unparse(t)}）'))


def _check_get_json(rel, tree, block):
    for n in ast.walk(tree):
        if (isinstance(n, ast.Call) and _call_name(n) == 'get_json' and isinstance(n.func, ast.Attribute)
                and isinstance(n.func.value, ast.Name) and n.func.value.id == 'request'
                and not (not n.args and len(n.keywords) == 1 and n.keywords[0].arg == 'silent'
                         and isinstance(n.keywords[0].value, ast.Constant) and n.keywords[0].value.value is True)):
            block.append((GET_JSON_RULE, f'{rel}:{n.lineno}'))


def _http_import_hit(n):
    if isinstance(n, ast.Import):
        return next((a.name for a in n.names if a.name != 'requests'
                     and any(_dotted_match(a.name, lib) for lib in HTTP_LIBRARIES)), None)
    if not (isinstance(n, ast.ImportFrom) and n.module):
        return None
    if n.module == 'requests':
        names = [a.name for a in n.names if a.name != HTTP_ERRORS_ATTR]
        return f'requests.{names[0]}' if names else None
    if n.module.split('.')[-1] == HTTP_ERRORS_ATTR:
        return None
    targets = [n.module, *(f'{n.module}.{a.name}' for a in n.names)]
    return next((t for t in targets for lib in HTTP_LIBRARIES if _dotted_match(t, lib)), None)


def _check_http_clients(rel, tree, block):
    if rel in HTTP_CLIENT_HOMES:
        return
    for n in ast.walk(tree):
        hit = _http_import_hit(n)
        if (isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == 'requests'
                and n.attr != HTTP_ERRORS_ATTR):
            hit = ast.unparse(n)
        if hit:
            block.append((HTTP_CLIENT_RULE, f'{rel}:{n.lineno}（{hit}）'))


def check_framework_prod_rules(rel, tree, wt, block):
    parents = _parent_map(tree)
    roots = _sql_roots(tree)
    sub = rel.split('/')[1] if rel.count('/') > 1 else ''
    _check_entry_cycles(rel, wt, block)
    _check_test_only_branches(rel, tree, block)
    _check_pending_states(rel, tree, block)
    _check_credentials(rel, tree, block)
    _check_fake_names(rel, tree, block)
    _check_delete_sql(rel, roots, block)
    _check_model_sql(rel, roots, block)
    _check_asdict(rel, tree, parents, block)
    _check_key_reads(rel, tree, block)
    _check_alert_copies(rel, tree, wt, block)
    _check_writer_homes(rel, roots, block)
    _check_confirm_writer(rel, tree, block)
    _check_model_writer_callers(rel, tree, block)
    _check_constraints(rel, roots, block)
    _check_ticker_joins(rel, roots, block)
    _check_weekly_freq(rel, tree, block)
    _check_lock_waits(rel, tree, block)
    _check_import_boundaries(rel, tree, block)
    _check_history_writes(rel, tree, block)
    _check_new_loops(rel, tree, block)
    _check_constant_rewrites(rel, tree, wt, block)
    _check_http_clients(rel, tree, block)
    _check_bad_day_writes(rel, roots, block)
    _check_prices_writes(rel, tree, roots, parents, wt, block)
    _check_unreachable(rel, tree, block)
    if sub == 'core_service':
        _check_core_service_rules(rel, tree, roots, parents, block)
    if rel.startswith(MODEL_HOME):
        _check_protect_filter(rel, tree, roots, block)
    if sub == 'web':
        _check_get_json(rel, tree, block)
        _check_view_readback(rel, tree, block)
    _check_prod_forms(rel, tree, roots, block)


def _check_core_service_rules(rel, tree, roots, parents, block):
    _check_accumulations(rel, roots, block)
    _check_trade_forms(rel, tree, block)
    _check_event_forms(rel, tree, block)
    _check_async_requests(rel, tree, parents, block)
    _check_stop_loss_writes(rel, tree, roots, block)
    _check_protect_filter(rel, tree, roots, block)
    _check_sentinel_truthiness(rel, tree, parents, block)
    _check_worker_ib_calls(rel, tree, block)
    _check_cancel_reason(rel, roots, block)
    _check_money_state(rel, tree, block)
    _check_price_rounding(rel, tree, block)
    _check_session_order_ids(rel, tree, block)
    _check_push_advances(rel, tree, block)
    _check_session_sleeps(rel, tree, block)


def _check_unreachable(rel, tree, block):
    for n in ast.walk(tree):
        for field in ('body', 'orelse', 'finalbody'):
            stmts = getattr(n, field, None)
            if not isinstance(stmts, list):
                continue
            for prev, stmt in pairwise(stmts):
                if isinstance(prev, TERMINAL_STATEMENTS) and isinstance(stmt, ast.stmt):
                    block.append((UNREACHABLE_RULE, f'{rel}:{stmt.lineno}'))
        if isinstance(n, (ast.If, ast.While, ast.IfExp)) and isinstance(n.test, ast.Constant) and not (
                isinstance(n, ast.While) and n.test.value is True):
            block.append((UNREACHABLE_RULE, f'{rel}:{n.lineno}（条件恒为 {n.test.value!r}）'))


def _check_sentinel_truthiness(rel, tree, parents, block):
    for n in ast.walk(tree):
        if not (isinstance(n, ast.Attribute) and n.attr in SENTINEL_ATTRS and isinstance(n.ctx, ast.Load)):
            continue
        parent = parents.get(id(n))
        tested = (isinstance(parent, (ast.If, ast.While, ast.IfExp, ast.Assert)) and parent.test is n) or isinstance(
            parent, ast.BoolOp) or (isinstance(parent, ast.UnaryOp) and isinstance(parent.op, ast.Not)) or (
            isinstance(parent, ast.comprehension) and n in parent.ifs)
        if tested:
            block.append((SENTINEL_RULE, f'{rel}:{n.lineno}（{ast.unparse(n)}）'))


def _worker_functions(tree):
    names = set()
    for c in ast.walk(tree):
        if isinstance(c, ast.Call) and _call_name(c) in WORKER_CALLS and len(c.args) > WORKER_CALLS[_call_name(c)]:
            target = c.args[WORKER_CALLS[_call_name(c)]]
            if isinstance(target, ast.Name):
                names.add(target.id)
    return names


def _check_worker_ib_calls(rel, tree, block):
    workers = _worker_functions(tree)
    for fn in ast.walk(tree):
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) and fn.name in workers:
            for n in _walk_no_defs(fn):
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and 'ib' in _chain_names(n.func.value):
                    block.append((WORKER_IB_RULE, f'{rel}:{n.lineno}（{fn.name} → {ast.unparse(n.func)}）'))


def _check_cancel_reason(rel, roots, block):
    for n, text, _ in roots:
        if CANCEL_REASON_SET.search(text) and not CANCEL_REASON_GUARD.search(text):
            block.append((CANCEL_REASON_RULE, f'{rel}:{n.lineno}'))


def _empty_mutable(node):
    if isinstance(node, ast.List):
        return not node.elts
    if isinstance(node, ast.Dict):
        return not node.keys
    if not isinstance(node, ast.Call):
        return False
    return _call_name(node) in MUTABLE_FACTORIES or (_call_name(node) in EMPTY_CALLS and not node.args and not node.keywords)


def _check_money_state(rel, tree, block):
    for owner in [tree, *(n for n in ast.walk(tree) if isinstance(n, ast.ClassDef))]:
        for stmt in owner.body:
            value = stmt.value if isinstance(stmt, (ast.Assign, ast.AnnAssign)) else None
            if value is not None and _empty_mutable(value):
                block.append((MONEY_STATE_RULE, f'{rel}:{stmt.lineno}'))
    block.extend((MONEY_STATE_RULE, f'{rel}:{n.lineno}（global {", ".join(n.names)}）')
                 for n in ast.walk(tree) if isinstance(n, ast.Global))


def _rounded_price(value):
    return (isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id == 'round'
            and len(value.args) == ROUND_DIGITS and not value.keywords and isinstance(value.args[1], ast.Constant)
            and value.args[1].value == ROUND_DIGITS)


def _check_price_rounding(rel, tree, block):
    if os.path.basename(rel) not in BROKER_MODULES:
        return
    for n in ast.walk(tree):
        values = []
        if isinstance(n, ast.Assign):
            values = [n.value for t in n.targets if isinstance(t, ast.Attribute) and t.attr in ORDER_PRICE_ATTRS]
        elif isinstance(n, ast.Call):
            values = [k.value for k in n.keywords if k.arg in ORDER_PRICE_KEYWORDS]
            values += [n.args[i] for i in ORDER_PRICE_POSITIONS.get(_call_name(n), ()) if i < len(n.args)]
        block.extend((PRICE_ROUND_RULE, f'{rel}:{n.lineno}') for value in values if not _rounded_price(value))


def _scopes(tree):
    return [tree, *(n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)))]


def _local_flow(tree, scope, exprs):
    assigns = defaultdict(list)
    for owner in {id(tree): tree, id(scope): scope}.values():
        for n in _walk_no_defs(owner):
            if isinstance(n, ast.Assign):
                for m in (m for t in n.targets for m in ast.walk(t) if isinstance(m, ast.Name)):
                    assigns[m.id].append(n.value)
            elif isinstance(n, (ast.AnnAssign, ast.AugAssign)) and isinstance(n.target, ast.Name) and n.value is not None:
                assigns[n.target.id].append(n.value)
    seen, todo, out = set(), list(exprs), []
    while todo:
        expr = todo.pop()
        out.append(expr)
        for m in ast.walk(expr):
            if isinstance(m, ast.Name) and m.id in assigns and m.id not in seen:
                seen.add(m.id)
                todo.extend(assigns[m.id])
    return out


def _check_session_order_ids(rel, tree, block):
    found = set()
    for scope in _scopes(tree):
        for c in _walk_no_defs(scope):
            if not (isinstance(c, ast.Call) and _call_name(c) in SQL_EXEC_METHODS):
                continue
            params = [*c.args[1:], *(k.value for k in c.keywords)]
            if any(isinstance(m, ast.Attribute) and m.attr == SESSION_ORDER_ID
                   for expr in _local_flow(tree, scope, params) for m in ast.walk(expr)):
                found.add(c.lineno)
    block.extend((SESSION_ID_RULE, f'{rel}:{line}') for line in sorted(found))


def _push_handlers(tree):
    names, lambdas = set(), []
    for n in ast.walk(tree):
        if not (isinstance(n, ast.AugAssign) and isinstance(n.op, ast.Add) and isinstance(n.target, ast.Attribute)
                and n.target.attr.endswith(EVENT_SUFFIX)):
            continue
        if isinstance(n.value, (ast.Name, ast.Attribute)):
            names.add(_identifier_of(n.value))
        elif isinstance(n.value, ast.Lambda):
            lambdas.append(n.value)
    return names, lambdas


def _advances_state(node, consts):
    calls = [c for c in ast.walk(node) if isinstance(c, ast.Call)]
    return any(_call_name(c).startswith(TRANSITION_PREFIX) or set(_chain_names(c.func)) & STATE_ADVANCE_MODULES
               for c in calls) or any(STATUS_WRITE_SQL.search(t) for t in _block_sql(node, consts))


def _check_push_advances(rel, tree, block):
    names, lambdas = _push_handlers(tree)
    consts = _module_str_constants(tree)
    for fn in ast.walk(tree):
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) and fn.name in names and _advances_state(fn, consts):
            block.append((PUSH_ADVANCE_RULE, f'{rel}:{fn.lineno}（{fn.name}）'))
    block.extend((PUSH_ADVANCE_RULE, f'{rel}:{lam.lineno}（lambda）') for lam in lambdas if _advances_state(lam, consts))


def _session_loop(loop):
    return isinstance(loop, ast.While) and any(
        _identifier_of(m) in SESSION_MARKERS for m in ast.walk(loop.test) if isinstance(m, (ast.Name, ast.Attribute)))


def _session_functions(tree):
    defs = {n.name: n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    todo = [name for name, fn in defs.items() if any(_session_loop(m) for m in _walk_no_defs(fn))]
    seen = set()
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        todo.extend(_call_name(c) for c in _walk_no_defs(defs[name]) if isinstance(c, ast.Call) and _call_name(c) in defs)
    return [defs[name] for name in seen]


def _check_session_sleeps(rel, tree, block):
    loops = [m for fn in _session_functions(tree) for m in _walk_no_defs(fn) if isinstance(m, (ast.While, ast.For, ast.AsyncFor))]
    loops += [m for m in _walk_no_defs(tree) if _session_loop(m)]
    found = {n.lineno for loop in loops for stmt in loop.body for n in _walk_no_defs(stmt)
             if isinstance(n, ast.Call) and _call_name(n) == 'sleep'}
    block.extend((SESSION_SLEEP_RULE, f'{rel}:{line}') for line in sorted(found))


def _check_prod_forms(rel, tree, roots, block):
    _check_row_loops(rel, tree, block)
    _check_retry_loops(rel, tree, block)
    _check_empty_defaults(rel, tree, block)
    _check_alert_advice(rel, tree, block)
    _check_passthroughs(rel, tree, block)
    _check_single_impls(rel, tree, block)
    _check_loop_queries(rel, tree, block)
    if rel == SCHEMA_HOME:
        block.extend((MONEY_STATE_RULE, f'{rel}:{n.lineno}（{EXPIRY_COLUMN.search(text).group()}）')
                     for n, text, _ in roots if TEST_TABLE_SQL.search(text) and EXPIRY_COLUMN.search(text))


def _row_apply(call):
    if _call_name(call) != 'apply':
        return False
    axis = [*call.args[1:2], *(k.value for k in call.keywords if k.arg == 'axis')]
    return any(isinstance(a, ast.Constant) and not isinstance(a.value, bool) and a.value in ROW_AXIS_VALUES for a in axis)


def _records_iter(node):
    if not (isinstance(node, ast.Call) and _call_name(node) == 'to_dict'):
        return False
    orient = [*node.args[:1], *(k.value for k in node.keywords if k.arg == 'orient')]
    return any(isinstance(a, ast.Constant) and a.value == RECORDS_ORIENT for a in orient)


def _row_indexed(node, targets):
    if not (isinstance(node, ast.Subscript) and isinstance(node.value, ast.Attribute) and node.value.attr in ROW_INDEXERS):
        return False
    row = node.slice.elts[0] if isinstance(node.slice, ast.Tuple) and node.slice.elts else node.slice
    return any(isinstance(m, ast.Name) and m.id in targets for m in ast.walk(row))


def _check_row_loops(rel, tree, block):
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and (_call_name(n) in ROW_LOOP_CALLS or _row_apply(n)):
            block.append((ROW_LOOP_RULE, f'{rel}:{n.lineno}（{_call_name(n)}）'))
        if isinstance(n, (ast.For, ast.AsyncFor, ast.comprehension)) and _records_iter(n.iter):
            block.append((ROW_LOOP_RULE, f'{rel}:{n.iter.lineno}（to_dict）'))
        if isinstance(n, (ast.For, ast.AsyncFor)):
            targets = {m.id for m in ast.walk(n.target) if isinstance(m, ast.Name)}
            block.extend((ROW_LOOP_RULE, f'{rel}:{m.lineno}（.{m.value.attr}）') for stmt in n.body
                         for m in _walk_no_defs(stmt) if _row_indexed(m, targets))


def _retry_loop_kind(loop):
    if isinstance(loop, ast.While):
        return ast.While if any(isinstance(m, ast.Name) and RETRY_COUNTER.search(m.id) for m in ast.walk(loop.test)) else None
    if (isinstance(loop, (ast.For, ast.AsyncFor)) and isinstance(loop.iter, ast.Call) and _call_name(loop.iter) == 'range'
            and isinstance(loop.target, ast.Name) and (loop.target.id == RETRY_ANON or RETRY_COUNTER.search(loop.target.id))):
        return ast.For
    return None


def _transient_handler(handler):
    return isinstance(handler.type, ast.Name) and bool(TRANSIENT_TUPLE.match(handler.type.id))


def _check_retry_loops(rel, tree, block):
    for loop in ast.walk(tree):
        kind = _retry_loop_kind(loop)
        if kind is ast.While:
            block.append((RETRY_RULE, f'{rel}:{loop.lineno}（计数的 while）'))
        if kind is None:
            continue
        for t in (m for stmt in loop.body for m in _walk_no_defs(stmt) if isinstance(m, TRY_NODES)):
            broker = any(isinstance(c, ast.Call) and (_call_name(c) in BROKER_ORDER_CALLS
                                                       or set(_chain_names(c.func)) & BROKER_MODULE_NAMES)
                         for stmt in t.body for c in ast.walk(stmt))
            if broker or not all(_transient_handler(h) for h in t.handlers):
                block.append((RETRY_RULE, f'{rel}:{t.lineno}'))


def _empty_return(node):
    if node is None or isinstance(node, ast.Constant):
        return node is None or node.value in (None, 0, '')
    if isinstance(node, (ast.List, ast.Tuple)):
        return not node.elts
    if isinstance(node, ast.Dict):
        return not node.keys
    return isinstance(node, ast.Call) and _call_name(node) in EMPTY_CALLS and not node.args and not node.keywords


def _check_empty_defaults(rel, tree, block):
    found = set()
    for h in ast.walk(tree):
        if not isinstance(h, ast.ExceptHandler):
            continue
        nodes = [n for stmt in h.body for n in _walk_no_defs(stmt)]
        logged = [c.lineno for c in nodes if isinstance(c, ast.Call) and (
            _is_logger_call(c, {'exception'}) or _is_alert_call(c))]
        found |= {r.lineno for r in nodes if isinstance(r, ast.Return) and _empty_return(r.value)
                  and not any(line < r.lineno for line in logged)}
    block.extend((EMPTY_DEFAULT_RULE, f'{rel}:{line}') for line in sorted(found))


def _check_alert_advice(rel, tree, block):
    if rel == NOTIFIER_HOME:
        return
    lines = sorted({stmt.lineno for stmt in tree.body for t in _binding_targets(stmt)
                    if isinstance(t, ast.Name) and ALERT_NAME.search(t.id) and _stringish(stmt.value)})
    block.extend((ALERT_ADVICE_RULE, f'{rel}:{line}') for line in lines)


def _arg_names(nodes):
    return [n.id if isinstance(n, ast.Name) else None for n in nodes]


def _forwards_all(fn, call):
    args = fn.args
    params = [a.arg for a in args.posonlyargs + args.args + args.kwonlyargs]
    owner = call.func.value if isinstance(call.func, ast.Attribute) else None
    if params and params[0] in SELF_NAMES and isinstance(owner, ast.Name) and owner.id == params[0]:
        params = params[1:]
    plain = [a for a in call.args if not isinstance(a, ast.Starred)] + [k.value for k in call.keywords if k.arg]
    star = [a.value for a in call.args if isinstance(a, ast.Starred)]
    double_star = [k.value for k in call.keywords if k.arg is None]
    return (_arg_names(plain) == params and _arg_names(star) == [a.arg for a in (args.vararg,) if a]
            and _arg_names(double_star) == [a.arg for a in (args.kwarg,) if a] and bool(params or star or double_star))


def _check_passthroughs(rel, tree, block):
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) or fn.decorator_list or len(fn.body) != 1:
            continue
        value = fn.body[0].value if isinstance(fn.body[0], ast.Return) else None
        value = value.value if isinstance(value, ast.Await) else value
        if isinstance(value, ast.Call) and _forwards_all(fn, value):
            block.append((PASSTHROUGH_RULE, f'{rel}:{fn.lineno}（{fn.name}）'))


def _abstract_class(c):
    named = [_identifier_of(b) for b in c.bases if isinstance(b, (ast.Name, ast.Attribute))]
    meta = [_identifier_of(k.value) for k in c.keywords
            if k.arg == 'metaclass' and isinstance(k.value, (ast.Name, ast.Attribute))]
    return bool(ABSTRACT_NAME.search(c.name)) or bool(set(named + meta) & ABSTRACT_BASES)


def _check_single_impls(rel, tree, block):
    classes = [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]
    bases = [_identifier_of(b) for c in classes for b in c.bases if isinstance(b, (ast.Name, ast.Attribute))]
    for c in classes:
        if INDIRECTION_NAME.search(c.name) or (_abstract_class(c) and bases.count(c.name) < MIN_IMPLS):
            block.append((SINGLE_IMPL_RULE, f'{rel}:{c.lineno}（{c.name}）'))


def _loop_parts(node):
    if isinstance(node, (ast.For, ast.AsyncFor)):
        return node.body
    if isinstance(node, ast.DictComp):
        heads = [node.key, node.value]
    elif isinstance(node, COMPREHENSIONS):
        heads = [node.elt]
    else:
        return []
    return heads + [cond for g in node.generators for cond in g.ifs] + [g.iter for g in node.generators[1:]]


def _chunk_loop(loop, module_names):
    it = loop.iter if isinstance(loop, (ast.For, ast.AsyncFor)) else None
    if not (isinstance(it, ast.Call) and isinstance(it.func, ast.Name) and it.func.id == 'range' and len(it.args) == RANGE_STEP_ARGS
            and not it.keywords and isinstance(loop.target, ast.Name)):
        return False
    start, stop, step = it.args
    return (isinstance(start, ast.Constant) and start.value == 0 and isinstance(stop, ast.Call)
            and isinstance(stop.func, ast.Name) and stop.func.id == 'len' and len(stop.args) == 1
            and isinstance(stop.args[0], ast.Name) and isinstance(step, ast.Name) and step.id.isupper()
            and step.id in module_names)


def _check_loop_queries(rel, tree, block):
    consts = _module_str_constants(tree)
    module_names = {t.id for n in tree.body if isinstance(n, ast.Assign) for t in n.targets if isinstance(t, ast.Name)}
    found = set()
    for loop in ast.walk(tree):
        chunked = _chunk_loop(loop, module_names)
        for part in _loop_parts(loop):
            found |= {c.lineno for c in _walk_no_defs(part) if isinstance(c, ast.Call) and _call_name(c) in QUERY_CALLS
                      and c.args and SELECT_SQL.match(_sql_text(c.args[0], consts))
                      and not (chunked and IN_LIST_SQL.search(_sql_text(c.args[0], consts)))}
    block.extend((LOOP_QUERY_RULE, f'{rel}:{line}') for line in sorted(found))


def _caplog_record_names(fn):
    out = set()
    for n in ast.walk(fn):
        if isinstance(n, (ast.For, ast.comprehension)) and isinstance(n.target, ast.Name) and (
                isinstance(n.iter, ast.Attribute) and n.iter.attr == 'records'
                and isinstance(n.iter.value, ast.Name) and n.iter.value.id == 'caplog'):
            out.add(n.target.id)
    return out


def _logger_name_literals(tree):
    out = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and _call_name(n) in CAPLOG_LEVEL_CALLS:
            out += [k.value for k in n.keywords if k.arg == 'logger']
        if isinstance(n, ast.Call) and _call_name(n) == 'getLogger' and n.args:
            out.append(n.args[0])
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        records = _caplog_record_names(fn)
        for cmp in ast.walk(fn):
            if isinstance(cmp, ast.Compare):
                sides = [cmp.left, *cmp.comparators]
                if any(isinstance(s, ast.Attribute) and s.attr == 'name' and isinstance(s.value, ast.Name)
                       and s.value.id in records for s in sides):
                    out += [m for s in sides for m in ast.walk(s) if _literal_str(m)]
    return [n for n in out if _literal_str(n)]


def _check_logger_names(rel, tree, wt, block):
    modules = _app_modules(wt)
    roots = {dotted.split('.')[0] for dotted in modules}
    stems = {dotted.split('.')[-1] for dotted in modules}
    for n in _logger_name_literals(tree):
        parts = n.value.split('.')
        if n.value not in modules and (parts[0] in roots or parts[-1] in stems):
            block.append((LOGGER_NAME_RULE, f'{rel}:{n.lineno}（{n.value}）'))


@functools.cache
def _data_layer_writers(wt):
    tree = parse(os.path.join(wt, DATA_LAYER_HOME))[0] if os.path.isfile(os.path.join(wt, DATA_LAYER_HOME)) else None
    if tree is None:
        return frozenset()
    return frozenset(n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                     and n.name.startswith(DATA_WRITE_PREFIXES))


@functools.cache
def _model_writers(wt):
    home = os.path.join(wt, MODEL_HOME)
    out = {}
    for name in sorted(os.listdir(home)) if os.path.isdir(home) else []:
        tree = parse(os.path.join(home, name))[0] if name.endswith('.py') and name != '__init__.py' else None
        if tree is not None:
            out[f'models.{name[:-3]}'] = frozenset(n.name for n in tree.body
                                                   if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                                                   and n.name.startswith(DATA_WRITE_PREFIXES))
    return out


def _model_writer_uses(tree, wt):
    models = _model_writers(wt)
    modules, names = {}, {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            modules.update({a.asname or a.name: a.name for a in n.names if a.name in models})
        elif isinstance(n, ast.ImportFrom) and n.module:
            for a in n.names:
                if f'{n.module}.{a.name}' in models:
                    modules[a.asname or a.name] = f'{n.module}.{a.name}'
                elif a.name in models.get(n.module, ()):
                    names[a.asname or a.name] = (n.module, a.name)
    for n in ast.walk(tree):
        if isinstance(n, ast.Attribute) and ast.unparse(n.value) in modules and n.attr in models[modules[ast.unparse(n.value)]]:
            yield n, modules[ast.unparse(n.value)], n.attr
        elif isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id in names:
            yield n, *names[n.id]


def _check_data_layer_writes(rel, tree, wt, block):
    for n, module, name in _model_writer_uses(tree, wt):
        stem = module.split('.')[-1]
        if rel not in (f'tests/models/test_{stem}__{name}.py', f'tests/models/test_{stem}__integration.py'):
            block.append((DATA_WRITE_RULE, f'{rel}:{n.lineno}（{module}.{name}）'))
    writers = _data_layer_writers(wt)
    imported = {a.asname or a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)
                and n.module == DATA_LAYER_MODULE for a in n.names if a.name in writers}
    for n in ast.walk(tree):
        name = None
        if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == DATA_LAYER_MODULE and n.attr in writers:
            name = n.attr
        elif isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id in imported:
            name = n.id
        if name and rel not in (f'tests/test_{DATA_LAYER_MODULE}__{name}.py', f'tests/test_{DATA_LAYER_MODULE}__integration.py'):
            block.append((DATA_WRITE_RULE, f'{rel}:{n.lineno}（{name}）'))


def _sys_modules_delitem(call):
    return (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr == 'delitem'
            and len(call.args) >= ROUND_DIGITS and ast.unparse(call.args[0]) == 'sys.modules')


def _expected_failure_nodes(fn):
    return {id(m) for w in _walk_no_defs(fn) if isinstance(w, (ast.With, ast.AsyncWith)) and any(
        isinstance(i.context_expr, ast.Call) and _call_name(i.context_expr) == 'raises' for i in w.items)
        for stmt in w.body for m in ast.walk(stmt)}


def _reload_targets(fn):
    out = []
    failing = _expected_failure_nodes(fn)
    for n in _walk_no_defs(fn):
        if id(n) in failing:
            continue
        if isinstance(n, ast.Call) and _call_name(n) == 'import_module' and n.args:
            out.append((n.lineno, ast.unparse(n.args[0])))
        elif isinstance(n, ast.Import):
            out += [(n.lineno, repr(a.name)) for a in n.names]
        elif isinstance(n, ast.ImportFrom) and n.module:
            out += [(n.lineno, repr(n.module)), *((n.lineno, repr(f'{n.module}.{a.name}')) for a in n.names)]
    return out


def _parent_registered(fn, key, line):
    for c in _walk_no_defs(fn):
        if (isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute) and c.func.attr == 'setattr'
                and c.lineno < line and len(c.args) >= ROUND_DIGITS):
            name = c.args[1]
            if (_literal_str(key) and _literal_str(name) and name.value == key.value.rsplit('.', 1)[-1]) or (
                    not _literal_str(key) and not _literal_str(name)):
                return True
    return False


def _check_reload_parents(rel, tree, block):
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        reloads = _reload_targets(fn)
        for c in _walk_no_defs(fn):
            if not _sys_modules_delitem(c):
                continue
            key = c.args[1]
            text = ast.unparse(key)
            nested = not _literal_str(key) or '.' in key.value
            reloaded = any(line > c.lineno and (target == text or (_literal_str(key) and target == repr(key.value)))
                           for line, target in reloads)
            if nested and reloaded and not _parent_registered(fn, key, c.lineno):
                block.append((RELOAD_PARENT_RULE, f'{rel}:{c.lineno}（{text}）'))


def _recorded_order_call(node):
    return (isinstance(node, ast.Call) and _call_name(node) == 'calls_of' and node.args and _literal_str(node.args[0])
            and node.args[0].value in RECORDED_ORDER_CALLS)


def _check_call_counts(rel, tree, block):
    found = set()
    for scope in _scopes(tree):
        nodes = list(_walk_no_defs(scope))
        held = {t.id for n in nodes if isinstance(n, ast.Assign) and _recorded_order_call(n.value)
                for t in n.targets if isinstance(t, ast.Name)}
        found |= {c.lineno for c in nodes if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)
                  and c.func.id == 'len' and len(c.args) == 1 and (
                      _recorded_order_call(c.args[0]) or (isinstance(c.args[0], ast.Name) and c.args[0].id in held))}
    block.extend((CALL_COUNT_RULE, f'{rel}:{line}') for line in sorted(found))


def _check_fixed_tmp(rel, tree, block):
    parents = _parent_map(tree)
    for n in ast.walk(tree):
        text = n.value if _literal_str(n) else None
        if isinstance(n, ast.JoinedStr) and n.values and _literal_str(n.values[0]):
            text = n.values[0].value
        if text and FIXED_TMP.match(text) and not isinstance(parents.get(id(n)), ast.JoinedStr):
            block.append((FIXED_TMP_RULE, f'{rel}:{n.lineno}（{text}）'))
        if isinstance(n, ast.arg) and n.arg == TMP_FACTORY:
            block.append((FIXED_TMP_RULE, f'{rel}:{n.lineno}（{TMP_FACTORY}）'))


def _sleep_names(tree):
    return {a.asname or a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module in SLEEP_MODULES
            for a in n.names if a.name == SLEEP_NAME}


def _is_sleep_call(node, names):
    func = node.func
    if isinstance(func, ast.Attribute):
        return func.attr == SLEEP_NAME and isinstance(func.value, ast.Name) and func.value.id in SLEEP_MODULES
    return isinstance(func, ast.Name) and func.id in names


def _in_test_function(node, parents):
    cur = parents.get(id(node))
    while cur is not None and not isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef)):
        cur = parents.get(id(cur))
    return cur is not None and cur.name.startswith('test_')


def _check_real_sleep(rel, tree, block):
    names = _sleep_names(tree)
    parents = _parent_map(tree)
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and _is_sleep_call(n, names):
            arg = n.args[0] if n.args else next((k.value for k in n.keywords), None)
            yields_once = isinstance(arg, ast.Constant) and type(arg.value) in (int, float) and arg.value == 0
            if not yields_once or _in_test_function(n, parents):
                block.append((REAL_SLEEP_RULE, f'{rel}:{n.lineno}（{ast.unparse(n)}）'))


def _raw_wait(node):
    func = node.func
    if not isinstance(func, ast.Attribute):
        return False
    if isinstance(func.value, ast.Name) and func.value.id == 'asyncio':
        return func.attr in ASYNCIO_WAITS
    never_set = (isinstance(func.value, ast.Call) and _call_name(func.value) == 'Event' and not func.value.args
                 and isinstance(func.value.func, ast.Attribute) and isinstance(func.value.func.value, ast.Name)
                 and func.value.func.value.id == 'asyncio')
    return (func.attr == 'wait' and not never_set) or (func.attr == 'join' and not node.args)


def _check_wait_helpers(rel, tree, block):
    if rel == WAIT_HELPER_HOME:
        return
    parents = _parent_map(tree)
    for n in ast.walk(tree):
        if not (isinstance(n, ast.Call) and _raw_wait(n)):
            continue
        parent = parents.get(id(n))
        if isinstance(parent, ast.Call) and _call_name(parent) in WAIT_HELPERS and n in parent.args:
            continue
        block.append((WAIT_HELPER_RULE, f'{rel}:{n.lineno}（{ast.unparse(n.func)}）'))


class _ShapeOnly(ast.NodeTransformer):
    def visit_Name(self, node):
        return ast.copy_location(ast.Name(id='N', ctx=node.ctx), node)

    def visit_Constant(self, node):
        return ast.copy_location(ast.Constant(value='S' if isinstance(node.value, str) else 0), node)

    def visit_arg(self, node):
        node.arg, node.annotation = 'a', None
        return node


def _helper_shape(fn):
    body = [b for b in ast.parse(ast.unparse(fn)).body[0].body
            if not (isinstance(b, ast.Expr) and isinstance(b.value, ast.Constant))]
    if sum(isinstance(x, ast.stmt) for b in body for x in ast.walk(b)) < SIMILAR_HELPER_MIN_STMTS:
        return None
    src = ast.unparse(_ShapeOnly().visit(ast.Module(body=body, type_ignores=[])))
    return tuple(tok.string for tok in tokenize.generate_tokens(io.StringIO(src).readline)
                 if tok.type not in SHAPE_SKIP_TOKENS)


@functools.cache
def _test_helper_shapes(wt):
    out = []
    for dp, _, names in os.walk(os.path.join(wt, 'tests')):
        if '__pycache__' in dp:
            continue
        for name in sorted(names):
            if not name.endswith('.py'):
                continue
            path = os.path.join(dp, name)
            tree = parse(path)[0]
            if tree is None:
                continue
            rel = os.path.relpath(path, wt)
            for n in tree.body:
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and not n.name.startswith('test_'):
                    shape = _helper_shape(n)
                    if shape:
                        out.append((rel, n.lineno, n.name, shape))
    return tuple(out)


def _shapes_similar(matcher, own, other):
    total = len(own) + len(other)
    if 2 * min(len(own), len(other)) / total < SIMILAR_HELPER_RATIO:
        return False
    matcher.set_seq1(other)
    return (matcher.real_quick_ratio() >= SIMILAR_HELPER_RATIO and matcher.quick_ratio() >= SIMILAR_HELPER_RATIO
            and matcher.ratio() >= SIMILAR_HELPER_RATIO)


def _similar_closure(index, start):
    seen, queue = {start}, [start]
    while queue:
        cur = index[queue.pop()][3]
        matcher = difflib.SequenceMatcher(None, autojunk=False)
        matcher.set_seq2(cur)
        hits = [i for i, o in enumerate(index) if i not in seen and _shapes_similar(matcher, cur, o[3])]
        seen.update(hits)
        queue.extend(hits)
    return sorted(seen - {start})


def _check_similar_helpers(rel, wt, block):
    index = _test_helper_shapes(wt)
    for i, (own_rel, line, name, _) in enumerate(index):
        if own_rel != rel:
            continue
        twins = [index[j] for j in _similar_closure(index, i) if index[j][0] != rel]
        if twins:
            where = '、'.join(f'{o[0]}:{o[1]} {o[2]}' for o in twins)
            block.append((SIMILAR_HELPER_RULE, f'{rel}:{line}（{name} 与 {len(twins)} 处相似，含连带相似: {where}）'))


@functools.cache
def _app_top_names(wt):
    app = os.path.join(wt, APP_DIR_NAME)
    names = set()
    for _, dirs, files in os.walk(app):
        names |= {d for d in dirs if d != '__pycache__'} | {f[:-3] for f in files if f.endswith('.py')}
    return frozenset(names)


def _external_calls(tree, wt):
    aliases = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                top = a.name.split('.')[0]
                aliases[a.asname or top] = a.name if a.asname else top
        elif isinstance(n, ast.ImportFrom) and n.module and n.level == 0:
            aliases.update({a.asname or a.name: f'{n.module}.{a.name}' for a in n.names})
    skip = set(sys.stdlib_module_names) | _app_top_names(wt) | TEST_TOOL_MODULES
    aliases = {k: v for k, v in aliases.items() if v.split('.')[0] not in skip}
    out = {}
    for n in ast.walk(tree):
        if not (isinstance(n, ast.Call) and (n.args or n.keywords)):
            continue
        dotted = _dotted_name(n.func) or ''
        head = dotted.split('.')[0]
        if head in aliases:
            args = [ast.unparse(a) for a in n.args] + [ast.unparse(k) for k in n.keywords]
            out.setdefault(f'{aliases[head]}{dotted[len(head):]}({", ".join(args)})', n.lineno)
    return out


def _check_same_oracle(rel, tree, wt, block):
    m = re.match(r'test_(.+?)__', os.path.basename(rel))
    if not m:
        return
    subject = set()
    for dp, _, files in os.walk(os.path.join(wt, APP_DIR_NAME)):
        if m.group(1) + '.py' in files:
            sub_tree = parse(os.path.join(dp, m.group(1) + '.py'))[0]
            if sub_tree is not None:
                subject |= set(_external_calls(sub_tree, wt))
    for text, line in sorted(_external_calls(tree, wt).items(), key=lambda kv: kv[1]):
        if text in subject:
            block.append((SAME_ORACLE_RULE, f'{rel}:{line}（{text}）'))


def _check_assert_messages(rel, tree, block):
    block.extend((ASSERT_MESSAGE_RULE, f'{rel}:{n.lineno}') for n in ast.walk(tree)
                 if isinstance(n, ast.Assert) and n.msg is not None)


def _module_attr_aliases(fn, mods):
    out = set()
    for n in _walk_no_defs(fn):
        if isinstance(n, ast.Assign) and isinstance(n.value, ast.Attribute):
            root = n.value
            while isinstance(root, ast.Attribute):
                root = root.value
            if isinstance(root, ast.Name) and root.id in mods:
                out |= {t.id for t in n.targets if isinstance(t, ast.Name)}
    return out


def check_alias_state_writes(rel, tree, mods, block):
    for fn in ast.walk(tree):
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            aliases = _module_attr_aliases(fn, mods)
            if aliases:
                for n in _walk_no_defs(fn):
                    _check_global_state_writes(rel, n, set(), block, aliases)


def check_framework_test_rules(rel, tree, wt, block):
    _check_kv_loops(rel, tree, _parent_map(tree), block)
    _check_logger_names(rel, tree, wt, block)
    _check_data_layer_writes(rel, tree, wt, block)
    _check_reload_parents(rel, tree, block)
    _check_fixed_tmp(rel, tree, block)
    _check_real_sleep(rel, tree, block)
    _check_wait_helpers(rel, tree, block)
    _check_assert_messages(rel, tree, block)
    _check_same_oracle(rel, tree, wt, block)
    _check_similar_helpers(rel, wt, block)
    _check_call_counts(rel, tree, block)


def check_framework_rules(rel, path, wt, block):
    tree = parse(path)[0]
    if tree is None or not rel.endswith('.py'):
        return
    if rel.split('/')[0] == 'tests':
        check_framework_test_rules(rel, tree, wt, block)
        return
    _check_kv_loops(rel, tree, _parent_map(tree), block)
    check_framework_prod_rules(rel, tree, wt, block)


def _class_tokens(attrs):
    m = CLASS_ATTR.search(attrs)
    return set(TEMPLATE_EXPR.sub(' ', m.group(2)).split()) if m else set()


def _table_rows(src):
    for m in TABLE_ROW.finditer(src):
        cells = [(c.group(1).lower(), _class_tokens(c.group(2))) for c in TABLE_CELL.finditer(m.group(1))]
        kinds = {kind for kind, _ in cells}
        if len(kinds) == 1:
            yield _line_at(src, m.start()), kinds.pop(), [classes & ALIGN_CLASSES for _, classes in cells]


def _check_cell_alignment(rel, src, block):
    rows = list(_table_rows(src))
    heads = [cols for _, kind, cols in rows if kind == 'th']
    for line, kind, cols in rows:
        same = [head for head in heads if len(head) == len(cols)]
        if kind == 'td' and len(same) == 1 and same[0] != cols:
            bad = [str(i + 1) for i, (head, cell) in enumerate(zip(same[0], cols, strict=True)) if head != cell]
            block.append((ALIGN_RULE, f'{rel}:{line}（第 {", ".join(bad)} 列）'))


def _component_color_selectors(css):
    td_colors, placed = set(), []
    for selectors, body in CSS_RULE_BLOCK.findall(CSS_COMMENT.sub('', css)):
        for sel in selectors.split(','):
            last = sel.strip().split()[-1] if sel.strip() else ''
            classes = set(re.findall(r'\.([\w-]+)', last))
            if last.startswith('td.') and CSS_COLOR_DECL.search(body):
                td_colors |= classes
            elif classes and not last.startswith('td'):
                placed.append(classes)
    return td_colors, placed


def _check_inner_colors(rel, src, css, block):
    td_colors, placed = _component_color_selectors(css)
    for m in INNER_TAG_CLASS.finditer(src):
        classes = set(TEMPLATE_EXPR.sub(' ', m.group(3)).split())
        for name in sorted(classes & td_colors):
            if not any(name in sel and sel - {name} <= classes for sel in placed):
                block.append((CELL_COLOR_RULE, f'{rel}:{_line_at(src, m.start())}（<{m.group(1)}> .{name}）'))


def _read_optional(path):
    if not os.path.isfile(path):
        return ''
    with open(path, encoding='utf-8') as fh:
        return fh.read()


def _check_resource_refs(rel, src, block):
    for m in RESOURCE_ATTR.finditer(src):
        is_link = m.group(1).lower() == 'link' and m.group(2).lower() == 'href'
        is_src = m.group(1).lower() in {'script', 'img'} and m.group(2).lower() == 'src'
        if (is_link or is_src) and not STATIC_URL_FOR.match(m.group(4).strip()):
            block.append((STATIC_REF_RULE, f'{rel}:{_line_at(src, m.start())}（{m.group(4)[:60]}）'))


def _asdict_allowed(rel, node, parents):
    parent = parents.get(id(node))
    if isinstance(parent, ast.Call) and parent.args and parent.args[0] is node:
        func = parent.func
        if (isinstance(func, ast.Attribute) and func.attr == 'dumps' and isinstance(func.value, ast.Name)
                and func.value.id == 'json'):
            return True
        if rel.startswith('app/web/') and isinstance(func, ast.Attribute) and func.attr == 'update' \
                and len(parent.args) == 1:
            return True
    return False


def _module_names(tree):
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out |= {(a.asname or a.name).split('.')[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            out |= {a.asname or a.name for a in node.names}
    return out


def _external_value(node, external, wrappers=frozenset(), calls=KEY_READ_PARSE_CALLS):
    while True:
        if isinstance(node, ast.Call):
            if _call_name(node) in calls or _call_name(node) in wrappers:
                return True
            if not (isinstance(node.func, ast.Attribute) and node.func.attr in KEY_READ_PASS_METHODS):
                return False
            node = node.func.value
        elif isinstance(node, ast.BoolOp):
            return any(_external_value(v, external, wrappers, calls) for v in node.values)
        elif isinstance(node, ast.IfExp):
            return _external_value(node.body, external, wrappers, calls) or _external_value(node.orelse, external, wrappers, calls)
        elif isinstance(node, ast.Attribute):
            if node.attr == 'headers' or (node.attr == 'environ' and isinstance(node.value, ast.Name)
                                          and node.value.id == 'os'):
                return True
            node = node.value
        elif isinstance(node, ast.Subscript):
            node = node.value
        else:
            return isinstance(node, ast.Name) and (node.id in external or node.id == 'request'
                                                   or bool(KEY_READ_CONST.fullmatch(node.id)))


def _target_names(target):
    if isinstance(target, ast.Name):
        return {target.id}
    if isinstance(target, (ast.Tuple, ast.List)):
        return {n for e in target.elts for n in _target_names(e)}
    return set()


def _external_names(fn, wrappers=frozenset(), calls=KEY_READ_PARSE_CALLS):
    external = set()
    while True:
        found = set(external)
        for node in ast.walk(fn):
            if isinstance(node, ast.Assign) and _external_value(node.value, found, wrappers, calls):
                for t in node.targets:
                    found |= _target_names(t)
            elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)) \
                    and _external_value(node.iter, found, wrappers, calls):
                found |= _target_names(node.target)
            elif isinstance(node, (ast.With, ast.AsyncWith)):
                for item in node.items:
                    if item.optional_vars is not None and _external_value(item.context_expr, found, wrappers, calls):
                        found |= _target_names(item.optional_vars)
        if found == external:
            return external
        external = found


def _neutral_return(value):
    if value is None or (isinstance(value, ast.Constant) and value.value is None):
        return True
    if isinstance(value, ast.Dict):
        return not value.keys
    return isinstance(value, (ast.List, ast.Tuple)) and not value.elts


def _parse_wrappers(tree, calls):
    funcs = [fn for fn in ast.walk(tree) if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef))]
    out = set()
    while True:
        found = set()
        for fn in funcs:
            external = _external_names(fn, frozenset(out), calls)
            returns = [r.value for r in ast.walk(fn) if isinstance(r, ast.Return) and not _neutral_return(r.value)]
            if returns and all(_external_value(v, external, frozenset(out), calls) for v in returns):
                found.add(fn.name)
        if found <= out:
            return frozenset(out)
        out |= found


def _str_tuple(node):
    return isinstance(node, (ast.Tuple, ast.List, ast.Set)) and bool(node.elts) and all(_literal_str(e) for e in node.elts)


def _key_names(scope, module_keys, module_tuples):
    keys, tuples = set(module_keys), set(module_tuples)
    for node in ast.walk(scope):
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            if _literal_str(node.value):
                keys.add(node.targets[0].id)
            elif _str_tuple(node.value):
                tuples.add(node.targets[0].id)
    for node in ast.walk(scope):
        if isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)) and isinstance(node.target, ast.Name) and (
                _str_tuple(node.iter) or (isinstance(node.iter, ast.Name) and node.iter.id in tuples)):
            keys.add(node.target.id)
    return keys, tuples


def _literal_key(node, keys):
    if _literal_str(node):
        return node.value
    if isinstance(node, ast.Name) and node.id in keys:
        return node.id
    return None


def _type_ref(node, sources):
    if isinstance(node, ast.Subscript):
        node = node.value
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in sources:
        return sources[node.value.id].split('.')[0], node.attr
    if isinstance(node, ast.Name) and node.id in sources:
        return sources[node.id].split('.')[0], node.id
    return None


def _frame_annotation(node, sources):
    ref = _type_ref(node, sources)
    if ref is not None:
        return ref[0] == KEY_READ_FRAME_MODULE and ref[1] in KEY_READ_FRAME_TYPES
    if not (isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name) and node.value.id == 'dict'
            and isinstance(node.slice, ast.Tuple) and len(node.slice.elts) == KEY_READ_DICT_ARGC):
        return False
    key, value = node.slice.elts
    return isinstance(key, ast.Name) and key.id == 'str' and _type_ref(value, sources) in KEY_READ_ARRAY_TYPES


def _frame_names(scope, sources):
    out = set()
    for node in ast.walk(scope):
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) \
                and _frame_annotation(node.annotation, sources):
            out.add(node.target.id)
        elif isinstance(node, ast.arg) and node.annotation is not None and _frame_annotation(node.annotation, sources):
            out.add(node.arg)
    return out


def _frame_value(node, frames):
    while isinstance(node, ast.Subscript) or (isinstance(node, ast.Attribute)
                                              and node.attr in KEY_READ_FRAME_ACCESSORS):
        node = node.value
    return isinstance(node, ast.Name) and node.id in frames


def _spec_reads(rel, tree):
    if rel != SPEC_HOME:
        return set()
    parents, out = _parent_map(tree), set()
    for sub in ast.walk(tree):
        if not (isinstance(sub, ast.Subscript) and isinstance(sub.value, ast.Attribute) and _literal_str(sub.slice)
                and sub.slice.value == SPEC_KEY and _spec_read_ok(sub, parents)):
            continue
        spec, frame = parents[id(sub)].targets[0].id, ast.unparse(sub.value.value)
        out |= {id(sub)} | {id(n.value.orelse) for n in ast.walk(_innermost_function(sub, parents))
                            if isinstance(n, ast.Assign) and _spec_pick(n.value, spec, frame)}
    return out


def _dir_membership(node):
    return (isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.ops[0], (ast.In, ast.NotIn))
            and isinstance(node.comparators[0], ast.Call) and isinstance(node.comparators[0].func, ast.Name)
            and node.comparators[0].func.id == KEY_READ_DIR_CALL and len(node.comparators[0].args) == 1)


def _check_key_reads(rel, tree, block):
    if not rel.startswith(KEY_READ_SCOPE):
        return
    spec_reads = _spec_reads(rel, tree)
    sources = _import_sources(tree)
    module_frames = _frame_names(ast.Module(body=[n for n in tree.body if isinstance(n, ast.AnnAssign)],
                                            type_ignores=[]), sources)
    calls = KEY_READ_PARSE_CALLS | KEY_READ_ROW_CALLS if rel.startswith(KEY_READ_MODEL_SCOPE) else KEY_READ_PARSE_CALLS
    wrappers = _parse_wrappers(tree, calls)
    module_keys, module_tuples = _key_names(ast.Module(body=[n for n in tree.body if isinstance(n, ast.Assign)],
                                                       type_ignores=[]), (), ())
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        external = _external_names(fn, wrappers, calls)
        keys, _ = _key_names(fn, module_keys, module_tuples)
        frames = module_frames | _frame_names(fn, sources)
        for node in ast.walk(fn):
            if isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load) \
                    and _literal_key(node.slice, keys) is not None and id(node) not in spec_reads:
                receiver, key = node.value, _literal_key(node.slice, keys)
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'get' \
                    and node.args and _literal_key(node.args[0], keys) is not None \
                    and not (isinstance(node.func.value, ast.Name) and node.func.value.id in sources):
                receiver, key = node.func.value, _literal_key(node.args[0], keys)
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                    and node.func.id in KEY_READ_ATTR_CALLS and len(node.args) > 1 \
                    and not (node.func.id == 'getattr' and (rel, fn.name) == KEY_READ_ATTR_HOME):
                block.append((KEY_READ_RULE, f"{rel}:{node.lineno}（{node.func.id}({ast.unparse(node.args[0])[:40]}, "
                                             f"{ast.unparse(node.args[1])[:40]})）"))
                continue
            elif _dir_membership(node):
                block.append((KEY_READ_RULE, f'{rel}:{node.lineno}（{ast.unparse(node)[:60]}）'))
                continue
            else:
                continue
            if not _external_value(receiver, external, wrappers, calls) and not _frame_value(receiver, frames):
                block.append((KEY_READ_RULE, f"{rel}:{node.lineno}（{ast.unparse(receiver)[:40]}['{key}']）"))


def _import_sources(tree):
    out = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out.update({(a.asname or a.name).split('.')[0]: a.name.split('.')[0] for a in node.names})
        elif isinstance(node, ast.ImportFrom) and node.module:
            out.update({a.asname or a.name: node.module for a in node.names})
    return out


def _annotation_root(node):
    while isinstance(node, (ast.Subscript, ast.Attribute)):
        node = node.value
    return node.id if isinstance(node, ast.Name) else None


def _foreign_params(fn, tree, wt, sources):
    local_classes = {n.name for n in tree.body if isinstance(n, ast.ClassDef)}
    out = set()
    for arg in fn.args.posonlyargs + fn.args.args + fn.args.kwonlyargs:
        root = _annotation_root(arg.annotation) if arg.annotation is not None else None
        if root is None or root in local_classes:
            continue
        if root in sources:
            if not _project_module(wt, sources[root]):
                out.add(arg.arg)
        elif hasattr(builtins, root):
            out.add(arg.arg)
    return out


def _check_alert_copies(rel, tree, wt, block):
    if rel.split('/')[0] != 'app':
        return
    imported = _module_names(tree)
    sources = _import_sources(tree)
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if not any(isinstance(c, ast.Call) and isinstance(c.func, ast.Name) and c.func.id == ALERT_CALL
                   and not c.args and not c.keywords for c in ast.walk(fn)):
            continue
        loads = {n.id for n in ast.walk(fn) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}
        foreign = _foreign_params(fn, tree, wt, sources)
        for node in ast.walk(fn):
            if not (isinstance(node, ast.Assign) and len(node.targets) == 1):
                continue
            target, value = node.targets[0], node.value
            pairs = [(target, value)]
            if isinstance(target, ast.Tuple) and isinstance(value, ast.Tuple) and len(target.elts) == len(value.elts):
                pairs = list(zip(target.elts, value.elts, strict=True))
            for t, v in pairs:
                if (isinstance(t, ast.Name) and t.id.startswith('_') and not t.id.startswith('__') and t.id not in loads
                        and isinstance(v, ast.Attribute) and isinstance(v.value, ast.Name)
                        and v.value.id not in ALERT_COPY_EXEMPT_BASES and v.value.id not in imported
                        and v.value.id not in foreign):
                    block.append((ALERT_COPY_RULE, f'{rel}:{node.lineno}（{t.id} = {ast.unparse(v)}）'))


def _check_asdict(rel, tree, parents, block):
    if rel.split('/')[0] != 'app':
        return
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == ASDICT_METHOD
                and not node.args and not node.keywords and not _asdict_allowed(rel, node, parents)):
            block.append((ASDICT_RULE, f'{rel}:{node.lineno}（{ast.unparse(node)[:60]}）'))


def _check_model_sql(rel, roots, block):
    if rel.split('/')[0] != 'app' or rel == SCHEMA_HOME or rel.startswith(MODEL_HOME):
        return
    for n, text, _ in roots:
        if not MODEL_SQL.match(text):
            continue
        hit = sorted({t for t in MODEL_TABLE_REF.findall(text) if t in MODEL_TABLES})
        if hit:
            block.append((MODEL_SQL_RULE, f'{rel}:{n.lineno}（{",".join(hit)}）'))


def _dict_names(fn):
    return {t.id for node in ast.walk(fn) if isinstance(node, ast.Assign) and isinstance(node.value, ast.Dict)
            for t in node.targets if isinstance(t, ast.Name)}


def _view_builders(tree):
    out = set()
    for fn in ast.walk(tree):
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            local = _dict_names(fn)
            if any(isinstance(r, ast.Return) and (isinstance(r.value, ast.Dict)
                   or (isinstance(r.value, ast.Name) and r.value.id in local)) for r in ast.walk(fn)):
                out.add(fn.name)
    return out


def _check_view_readback(rel, tree, block):
    builders = _view_builders(tree)
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        views = _dict_names(fn) | {t.id for node in ast.walk(fn) if isinstance(node, ast.Assign)
                                   and isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Name)
                                   and node.value.func.id in builders
                                   for t in node.targets if isinstance(t, ast.Name)}
        for node in ast.walk(fn):
            key = None
            if isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load) and isinstance(node.value, ast.Name) \
                    and node.value.id in views and _literal_str(node.slice):
                key = (node.value.id, node.slice.value)
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'get' \
                    and isinstance(node.func.value, ast.Name) and node.func.value.id in views \
                    and node.args and _literal_str(node.args[0]):
                key = (node.func.value.id, node.args[0].value)
            if key:
                block.append((VIEW_READBACK_RULE, f"{rel}:{node.lineno}（{key[0]}['{key[1]}']）"))


def _check_js_field_forms(rel, src, block):
    for lineno, line in enumerate(js_code(src).splitlines(), 1):
        bad = [m.group(0) for m in (*JS_OPTIONAL.finditer(line), *JS_LITERAL_FALLBACK.finditer(line),
                                    *JS_TERNARY_FALLBACK.finditer(line))]
        for m in JS_BRACKET.finditer(line):
            receiver = m.group(1).split('.')[-1]
            if receiver in JS_KEYWORDS or JS_CONST_TABLE.fullmatch(receiver) or JS_INDEX_KEY.fullmatch(m.group(2)):
                continue
            bad.append(m.group(0))
        block.extend((JS_FIELD_FORM_RULE, f'{rel}:{lineno}（{b.strip()[:40]}）') for b in bad)


def _check_js_colors(rel, src, block):
    for m in [*JS_HEX_COLOR.finditer(src), *JS_RGB_COLOR.finditer(src)]:
        block.append((CHART_COLOR_RULE, f'{rel}:{_line_at(src, m.start())}（{m.group(2)}）'))


def check_web_assets(wt, web_files, block):
    css = _read_optional(os.path.join(wt, CSS_DIR, BASE_LAYERS[2]))
    for rel in sorted(web_files):
        src = _read_optional(os.path.join(wt, rel))
        if rel.endswith('.html'):
            _check_resource_refs(rel, src, block)
        if rel.endswith(('.html', '.js')):
            _check_cell_alignment(rel, src, block)
            _check_inner_colors(rel, src, css, block)
        if rel.endswith('.js') and rel.startswith(JS_DIR):
            _check_js_colors(rel, src, block)
            _check_js_field_forms(rel, src, block)
    vendor = os.path.join(wt, VENDOR_DIR)
    names = sorted(os.listdir(vendor)) if os.path.isdir(vendor) else []
    block.extend((VENDOR_DIR_RULE, f'{VENDOR_DIR}/{name}') for name in names
                 if os.path.isdir(os.path.join(vendor, name)) and VERSIONED_DIR.search(name))


if __name__ == '__main__':
    follow_worktree.follow(__file__)
    sys.exit(main())
