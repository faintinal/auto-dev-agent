# auto-dev 阶段3：收尾

[方法] 教训沉淀与部署授权。走完整批结束。

[方法] 开工必读：交接词给的决策记录 · `lessons/` 队列本次攒的条目 · `core/rules/rules-layout.md` · 跑 `bash agent-framework/scripts/check-list.sh lessons-check.sh safe-commit.sh handoff.sh` 看本阶段脚本用法。

[方法] **开工先核实现与审核阶段的复核收尾已完成**：决策记录里用户认可项已是 `[已复核]`，验收清单不再有「待决策复核」放行登记；未改完当场改好再做第 12 步。

[方法] 本阶段 2 道出口判据，一条不能少：

| 步 | 做什么 | 出口判据 |
|---|---|---|
| 12 | 教训沉淀 | 落进 `lessons/` 哪几个文件、各几条 / 本次无新坑 |
| 13 | 部署授权 | 用户手动执行 |

## 12 教训沉淀

[方法] 这一步只往 `lessons/` 待提炼队列落，直接写、不摆给用户过目（落点见 `rules-layout.md`）；规则、流程与角色文件不动，提炼留给 `/internalize-lessons`。

[方法] 对着决策记录与各轮回执补漏（回执「踩到的坑」、推翻过的判断、流程不好用处），由主线自己汇总、不派 agent。每条按 `lessons/README.md` 格式写「该拦的一道：」（设计/清单/测试/审查/门禁/拦截哪一道漏了，非漏网写「无」，`lessons-check.sh` 兜底）。

[方法] 跑 `bash agent-framework/scripts/lessons-check.sh` 把待提炼条数告知用户（是否跑 `/internalize-lessons` 由用户定），教训通过 `safe-commit.sh` 提交到 main。教训提交放分支 squash 之后，已在之前提交则先 `git -C <工作区> rebase main` 再跑 `feat-squash.sh`。

[方法] 出口判据：写明本批往哪几个 `lessons/` 文件落了几条，或写「本次无新坑」。

## 13 部署授权

[方法] 提示用户手动敲 `/deploy`，**永不自动部署**。

## 本阶段的工具

[方法] 脚本

| 脚本 | 用途 |
|---|---|
| `lessons-check.sh` | 报待提炼教训条数 |
| `safe-commit.sh` | 提交教训沉淀到 main |
| `handoff.sh` | 收尾出口检查（`handoff.sh <FEAT_WT> 4`） |

## 阶段收尾

[方法] 收尾出口跑 `bash agent-framework/scripts/handoff.sh <FEAT_WT> 4` 确认检查通过（只检查不出交接词）。整批结束提醒用户开新会话，下一批从零开始、不给交接词；一件事结束下一件无关时也提醒一次。
