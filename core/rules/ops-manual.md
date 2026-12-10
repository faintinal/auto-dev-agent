# 项目操作手册（SSH / 长任务 / Git / 工作区 / 门禁 / 拦截路径 / 验收技术）

[方法] 涉及对应操作前先读对应段。

### SSH / 网络

- [方法] SSH 隧道用 `ControlMaster=no`，由 autossh 守护
- [方法] sshd 改配置只用 `systemctl reload sshd`，不用 restart（会断掉 cron 脚本与 autossh 隧道的连接）
- [方法] 云服务器网络环境与内网不可达鉴别见 `infra/AGENTS.md`

### 长任务监控 / 输出缓冲

- [方法] ssh + bash + 后台链下 stdout 默认块缓冲，跑长任务前强制无缓冲：Python 用 `python -u`；shell 包 `stdbuf -oL <cmd>` 或 `script -q /dev/null <cmd>`；管道每段都要
- [方法] 工具调用里的命令不从标准输入读，输入写进参数或 heredoc，由拦截规则 `E-stdin-wait` 兜底
- [方法] 看不到 stdout 进度先核是否真卡再 kill：`cat /proc/<pid>/status` + `ls /proc/<pid>/fd/` + `ss -tn`；State: S 且没有新 fd 才是真卡，等 IB API socket 但任务有进度的是假卡

### SQLite / Cron / 部署

- [方法] 部署有意不带 `--delete`；排查服务器游离文件只在项目根做只读双边清单比对 `LC_ALL=C comm -23 <(ssh prod-server "cd /srv/my-app && find app -type f" | LC_ALL=C sort) <(find app -type f | LC_ALL=C sort)`，取「服务器有、本地无」的差集，只出清单、不删文件，清理由用户执行
- [方法] 线上操作被自动权限拦住时，给出可点击运行的受控命令（先预演再执行），不让用户去面板手点

- [事实] **所有 cron 脚本的工作目录是 `/srv/my-app/app`**

[方法] 管定时任务读 `agent-framework/skills/cron/SKILL.md`。

### Git / Worktree / 模块导入

- [方法] 设计开工与切批次前先看其他进行中的功能工作区改了哪些文件与拍板（跑 `wt-prepare.sh --list-others` 并读对方已知代价与决策记录），有重叠的沿用拍板并定好合并顺序再定本批范围
- [方法] 清理遗留工作区前对 `git worktree list` 里每个跑 `git -C <wt> status --short`，有输出先确认去向（`git rev-list --count main..<branch>` 报 0 不代表没有未提交改动或未跟踪文件）
- [方法] 报「分支混入无关提交」时先 `git merge-base HEAD main` 核合并基点，基点之前的提交本属主分支，不剔除
- [方法] 本项目 `.gitignore` 是白名单模式（`*` 先忽略一切再逐项 unignore）：
  - [方法] 判「是否已改净」用子 shell `(cd <目标目录> && grep -rn "<模式>" .)` 改前后比对命中数；查根 `research/` 复刻判据（不在版本管理）另加 `rg --no-ignore "<模式>" research/`
  - [方法] 加新目录两步：① main 的 `.gitignore` 加 `!新目录/` + `!新目录/**` ② feat 工作区跑 `git sparse-checkout add 新目录`（feat 内改 `.gitignore` 只影响未跟踪文件）；`git add` 报 "paths are ignored" 时查 `.gitignore` 确认后 `git add -f <file>`
- [方法] 提交用 `safe-commit.sh`；暂存区有声明外改动按根 `AGENTS.md` 提交规则处理，提交后核实剩余未提交路径；手工提交后用 `git show --stat <sha>` 核文件范围；提交说明文件每次用带任务名的新路径、写成功后再提交；`git rm` 后不再 `git add` 该路径
- [事实] 功能工作区是稀疏检出（白名单见 `wt-prepare.sh` 头部），`delivery-records/archive` 和 `business-knowledge` 不在里面；归档靠 `git mv --sparse` 只更新索引
- [方法] 无关批次的框架改动走独立 `chore` 工作区（`wt-prepare.sh chore <日期-短名>`，完整检出），本批相关框架按 `agent-framework/skills/zda/SKILL.md` 的「框架维护」改。有在跑功能工作区时，改检查/门禁/派发/拦截规则先在 `chore` 工作区验完合 main，合入后立即通知各在跑批次主线列出新增检查与待补项；收紧型新检查原则上等在跑批次合并后再落（用户定了先落照做并通知），由 `standards_check_selftest.py` 末尾列出在跑工作区兜底
- [方法] 有脚本正在跑时不原地改它：派发脚本启动时自拍快照不受影响，其余脚本改前确认无进程在跑
- [方法] 工作区改文件写工作区路径 `.worktrees/xxx/app/...`（写 `app/...` 会改主目录）；git 合并与提交写 `git -C /path/to/your-project <cmd>`
- [方法] 解完合并冲突后，只剩一个调用方且与主干已有函数重复的辅助函数合并掉；`git diff main..HEAD` 出现未碰文件先查 main 是否前进；收口成单提交用 `feat-squash.sh`，成功后不用重跑测试
- [事实] worktree 的 `.venv` 是指向主仓库 venv 的符号链接，里面没有 ruff；静态检查用 PATH 里的全局 ruff，或直接跑 `lint-gate.sh`

### 两端 Skill 的链接方式

[方法] 三端（Claude Code、DSH、Antigravity）链接形态与自检方式见 `agent-framework/README.md` 的「放置边界」。

### 门禁与 lint 配置

#### 门禁阻断处置

[红线] 适用的 lint、coverage、standards 门禁报出的阻断问题全部修复, 包括存量问题、原样搬移的问题、基线已有失败及全量测试发现的原需求范围外失败; 不得以来源、年代或原工单未列出为由接受、跳过、留待以后或宣称本轮完成。

[方法] 修复范围自动包含阻断项所需的最小生产代码与测试闭包, 在本批功能工作区处理; 开发经理先更新派发文件集合与双向对照表, 再派 coder。新触及的文件同样按适用门禁检查, 不扩展成无关的全项目清理。只涉及写法、测试保护或恢复已确认行为的修复无需再请用户批准。

[红线] 保持已确认的业务口径、断言效力和门禁判据。只有改变业务行为、降低覆盖要求或放宽检查才能继续时, 主线逐条决策并记进决策记录, 用业务语言写清改与不改各会怎样; 决定不修的在验收清单「已知代价」节按 `check-list.sh accepted_debt.py` 登记放行并交决策复核确认。不经用户同意不得以新增免检取得通过, 也不以跳过测试、削弱断言或隐藏失败取得通过; 确属检查器误报的, 核实并修正检查器后重验。

[方法] 「改变业务行为」指说得出改的是哪条已确认的业务口径(信号、下单、持仓、风控判据或页面展示的数值); 改变程序接受哪些输入同样算(如入口解析参数从宽改严或反过来); 把告警往 `app/AGENTS.md` 告警节规范的方向改不算, 反方向才算。以「会引发某种后果」为由保留阻断前, 先读代码核实因果链, 回执写出依据所在的文件与行, 核不出依据的不算理由。

[方法] 无法执行门禁、环境不一致或检查器异常都算未通过, 由有权限的一方修复执行条件后重跑。修复后重新执行适用门禁, 覆盖率须按所在阶段规定的测试范围跑完并完成全部适用覆盖检查; 全部实际 exit 0 才能关闭门禁步骤。

[方法] 回执逐项记录阻断问题、修复落点、原始日志与复跑退出码。存量分类只供追溯, 不改变修复义务; 尚有阻断时说明具体障碍, 不把是否修存量交回主线再决定。

#### 门禁执行与诊断

- [事实] 覆盖率门禁用的 `pytest-cov`、`diff-cover` 与其他测试工具都在根目录 `requirements.txt` 里，本地与服务器同装；`pytest.ini` 不开默认覆盖率
- [方法] 门禁适用条件与覆盖率策略：改 Python 跑 `lint-gate.sh` 与 `standards-gate.sh`，改 `app/` 下 Python 跑 `coverage-gate.sh`（后台跑），改 `app/` 或 `tests/` 下 Python 跑两次 `test-overlap-audit.sh --since <分叉点>`（出变异清单前带 `--merge-only`、变异入库后不带）；不适用项在回执注明范围依据。第 2 阶段与第 3 阶段修复由开发经理带 `--touched` 跑覆盖率（改到测试配置、依赖清单或顶层非 Python 文件时自动转全量，不算违反工单「不跑全量」），全量覆盖率只在审核收尾由主线跑一次；前台被工具超时掐断退出码非 0 不算门禁结论
- [方法] `coverage-gate.sh` exit 8 时对齐要写主仓库 `.venv`，沙箱里的开发经理做不了，回执报主线
- [方法] 门禁结论只认进程退出码，条数与分布只认汇总行：
  - [方法] 摘要不打印退出码，后台跑从 job 元数据取；「0 failed + 覆盖率 100%」不等于 exit 0
  - [方法] 摘要每类只列前 10 条、全量在日志「===== 全量明细 =====」后；取阻断段按段标题定位，并发时按带时间戳的独立日志取（`test-runner.sh` 看「完整输出」行）
  - [方法] 挑测执行段条数与收集条数不是同一口径：整目录全绿看日志正文的 `testmon: selection deactivated` 与收集条数，挑测摘要不作证据
- [方法] 门禁结论只在同一份已提交判据下可比：回执保存实际执行的绝对命令、判据脚本提交号或文件哈希、原始日志与退出码
- [方法] `lint-gate.sh` 与 `dispatch-check.sh` 改动文件计数对不上时先查纯删除文件（只删行的文件不进 lint 计数）
- [事实] DSH 沙箱里用户级缓存目录不可写：编译检查写字节码被拒、报错像语法错，改用进程内编译；跑覆盖率门禁前设 `UV_CACHE_DIR=<工作区内或 /tmp 下目录>`
- [方法] 在脚本外手工改文件跑测试时设 `PYTHONPYCACHEPREFIX` 与 `NUMBA_CACHE_DIR` 指向新建临时目录（防止同秒等长改动命中旧 `.pyc`）
- [方法] `ruff.toml` 是 lint 配置唯一真相源（分档看 per-file-ignores）；`agent-framework/scripts/lint-mypy.ini` 是类型检查配置唯一真相源；`ruff`、`mypy`、`shellcheck`（`shellcheck-py`）用 `uv tool install`、`eslint` 用 `npm install -g` 装为全局工具不进 `requirements.txt`，换版本同步改 `lint-gate.sh` 与 `scaffold-check.sh` 安装提示
- [方法] 写验收清单与派单前对范围内文件实跑一次全量盘点（`lint-gate.sh` 与 `standards-gate.sh` 加 `--files`），已知代价、工作量与现状数字按实跑清单写，不按读代码估或抄旧文档
- [事实] 写法门禁不判框架目录 `agent-framework/`（两种模式都跳过并列出跳过数）；`app/` 与 `tests/` 查全部项，其余目录只查 P30；修改 `agent-framework/scripts/*.py` 后除跑自测与 `scaffold-check.sh` 外，必跑 `lint-gate.sh`（ruff 校验框架目录）
- [事实] Antigravity 默认终端沙箱拦截子进程读 `/private`（致 `tests/test_conftest__pin_host_timezone.py` 在 `coverage-gate.sh` 与 `test-overlap-audit.sh` 下报 `PermissionError` 误红）与 `pgrep -fl`（报 `sysmond service not found`），遇此报错单步出沙箱重跑

### 验收技术

- [方法] 隔离试跑前解析路径符号链接，确认配置和数据写入只落在本次独立副本内
- [方法] 改前基线这类不可再生证据第一次落盘就同时写进工作区固定目录，不只放 `/tmp`
- [方法] `/tmp` 下临时脚本与文件名带本批前缀与用途（如 `/tmp/__test_b1p3_seed.py`）；写入失败那回合不跑它，同名旧文件不是你的
- [方法] 迁移、回填类脚本校验通过后，逐行核它往库里写了什么；拿线上历史做对照前先查目标在线上出现过几次，0 次就换对照物
- [方法] 文本搬运与文档重排先落目标、写入成功再删来源；按全局文本搬运验证要求检查，不跑业务测试
- [方法] 本地 db 镜像新鲜度看内容不看文件时间：存量形态验证开跑前先 `/data-sync`，再用能分辨新旧的计数跟交付记录对上
- [方法] 「改造前后输出逐行一致」类验收用两个工作区各自独立数据做双向差集比对：`git worktree add --detach <baseline_path> HEAD` 建改造前基线，两边复制同一份输入数据、同起始日期全量跑，业务列（排除自增主键）双向差集全为 0；不动主仓库 `data/`，用完 `git worktree remove`
- [方法] 补测试先做双路径推演：正确实现与目标缺陷实现各自算到最终断言值，两值相同就是假保护，换构造让它们分离；只断调用次数的判据见 `packs/python-web/rules/testing-standards.md`
- [方法] 盯源码写法的守卫，判别力实测注入验证，推演不作数：按被防的失败形态真改坏源码再跑（常见形态：两个数据源实参互换、可调参数换成写死值、来源列对调、去掉方向因子、算完后追加一行覆盖赋值），两个方向都跑：原实现下不假红、注入版下必红
- [方法] 看到反常现象测到机制确定为止：能用一条命令让预测现象重现才算查清；实测跑完先断言环境真复现了目标场景再采信，同源副本一次改净
- [方法] 删数据重跑类验收逐样例删库重跑（样本日期不同时一次删掉「最晚样本之后」的数据会让早期样本假绿）
- [方法] 等价改动验收硬门是核心指标完全一致，确定性环境下任何漂移按「重跑排非确定性 → 对照改动清单 → 回退基线重跑 → 确认平台特性才启动假设失效处置」查根因
- [方法] 文本匹配核对「有没有、有几个」前先确认目标是不是字面量：拼接出的告警名、配置键、路由用稳定片段搜再数可变取值；外部工具配置键按前缀认
- [方法] 成批报不一致先怀疑匹配式截断：扫 Jinja 模板把 `{{ }}` 与 `{% %}` 当原子跳过；多字节字符不进 `sed` 方括号表达式（用 `-E` 加分组）；拿中文标点当分隔符的脚本验收时用 `hexdump -C` 看字节

## 日志与进程守护

- [事实] 服务器上全部定时任务与常驻进程的日志都在 `/srv/my-app/logs/`，一个启动任务一个文件，文件名 `<哪块>-<做什么>.log`，全小写、词间用横线，实盘账号名与容器名照原样；各启动任务对应哪个文件：常驻进程看 `infra/supervisor/` 的程序配置，定时任务看 `infra/logrotate/` 的配置
- [事实] 常驻进程的输出由进程守护写进它的日志文件，定时任务的命令把标准输出与标准错误一起追加到它的日志文件（`>> /srv/my-app/logs/<文件> 2>&1`），运维面板任务日志里只有运维面板自己的开始与结束行
- [事实] 纸盘主进程、各实盘同步与网页由运维面板「进程守护管理器」插件（supervisor）启动与守护，挂了立即拉起，同一程序只能起一份；程序配置在 `infra/supervisor/`，是唯一真相源，由部署同步到 `/www/server/panel/plugin/supervisor/profile/`；控制命令写全路径 `/www/server/panel/pyenv/bin/supervisorctl`，`status` 有程序不在运行时退出码是 3、找不到程序或组是 4，判状态按输出逐行看、不按退出码非 0 当没登记；面板只用来看状态、启动、停止与看日志，面板的配置编辑器保存后不生效
- [事实] 常驻进程的日志由进程守护切分，其余定时任务的日志由 logrotate 按 `infra/logrotate/` 的配置切分（部署同步到 `/etc/logrotate.d/`，系统每天调起一次）；两边都是单个文件超过 50MB 改名切出一份，切出的文件叫 `<原名>.1` 到 `<原名>.5`，保留 5 份，不压缩
- [方法] 常驻进程运行时不用面板「服务管理」重启或停止进程守护本身（会强杀守护导致旧进程残留、日志写丢、新进程被单实例锁挡住），先逐个停常驻进程再重启；已发生时健康检查每 10 分钟发告警（`[健康检查] _supervisor_program_down`），盘外结束旧进程即可恢复
- [方法] 新增启动任务：常驻进程在 `infra/supervisor/` 加同形态程序配置；定时任务命令追加到对应日志文件并加入 `infra/logrotate/` 配置
