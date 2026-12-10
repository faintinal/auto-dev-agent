# Review 决策跟踪约定

## 用途

[事实] 跟踪每个 spec 流程的全部 review 决策，让主线和 reviewer 都能看到历轮处置，避免重复决策、重复挖同样问题。处置选项与判据见 `core/rules/decision-rules.md`。

## 约定与文件位置

[事实] 本文件与 `_template.md` 是 AI 协作框架定义，固定放在 `core/decision-tracking/`；实际业务决策记录仍放 `delivery-records/decisions/`。

[事实] **开发进行中**：文件住在 feature 分支的 worktree 里（`<FEAT_WT>/delivery-records/decisions/`），跟 spec / plan / 代码一起 commit、rebase、merge。主 repo 的 `delivery-records/decisions/` 在开发期间保持干净。

[事实] **开发完成后**：`/deploy` 在 wt 里把文件 `git mv` 到 `delivery-records/archive/decisions/`，随 merge 进 main。

## 文件命名

[事实] `<date>-<name>-decisions.md`，对应同批的验收清单 `<date>-<name>-acceptance.md` 与设计记录 `<date>-<name>.md`（都在 `delivery-records/specs/`）。

## 文件结构

[方法] 按阶段与轮次分节，节名与顺序见 `_template.md`。每条 finding 一行，格式见 `core/rules/decision-rules.md` 的「写进决策记录的格式」。

## 工作流

[方法] 决策记录骨架由 `wt-prepare.sh` 建工作区时按 `_template.md` 建好（旧工作区没有就照它建）。主线每拿到一批 review 意见，按 `core/rules/decision-rules.md` 处置，带 `[未复核]` 标记写进对应来源段。

[方法] **完整后段全部审查源结束之后，一次性**派 `decision-auditor` 复核（快速后段不派，见 `phase-2-build-review.md` 第 11 步）：专项审已闭环、综合审的意见也处置完，有任何一个审查源没结束就不派。它挑出的项摆给用户，回填后把 `[未复核]` 改 `[已复核]`。
