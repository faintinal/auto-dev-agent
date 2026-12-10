#!/usr/bin/env bash
# local-finish.sh <inspect|archive|rebase|conflicts|merge|framework|summary> [worktree]
# framework <worktree>: 框架维护与文档的自动合并, 在 chore 工作区提交后直接跑, 不走 /deploy。只收 chore-* 分支、
#   相对分叉点只改了框架路径 (agent-framework/ lessons/ backlog.md business-knowledge/ delivery-records/ mutations/ .claude/
#   .agents/ .dsh/ .gitattributes .gitignore 与各处 AGENTS.md、CLAUDE.md), 在工作区里跑 scaffold-check.sh 全过后,
#   依次做 archive、rebase、merge; 改到其他文件 (要部署的) exit 4 交用户敲 /deploy, 变基冲突 exit 5 交用户定。
# deploy 的本地 Git 收尾入口；部署仍由 deploy.sh 单独执行。
# archive 另把工作区 .dispatch/ 下的工单、回执与提交说明、任务说明、各角色派发包与报告 (orders/*.md、receipts/*.md|*.txt、
# tasks/*.md、<任务名>/*-packet.md 与 *-report.md, 临时稿 *-draft.md 不要) 按原相对路径复制进
# delivery-records/archive/dispatch/<分支短名>/, 与交付记录同一笔归档提交; 日志、证据、材料包、变异记录与重复测试体检 (test-audit/) 不留。
#
# Exit codes:
#   0 = 成功
#   2 = 参数或工作区无效
#   3 = 根仓库不是可安全收尾的 main
#   4 = feature 工作区不干净或交付记录命名不合规 / framework 改到了框架路径以外的文件或框架自检没过
#   5 = rebase 冲突（保留冲突现场，不自动选边或回退）

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../../.." && pwd -P)"

usage() {
    echo "usage: local-finish.sh <inspect|archive|rebase|conflicts|merge|framework|summary> [worktree]" >&2
    exit 2
}

require_root_main_ready() {
    local branch tracked_dirty
    branch=$(git -C "$REPO_ROOT" branch --show-current)
    if [ "$branch" != "main" ]; then
        echo "ERROR: 根仓库必须停在 main，当前是: ${branch:-DETACHED}" >&2
        exit 3
    fi

    tracked_dirty=$(git -C "$REPO_ROOT" status --short --untracked-files=no)
    if [ -n "$tracked_dirty" ]; then
        echo "ERROR: 根仓库存在已跟踪的未提交改动，停止本地收尾:" >&2
        echo "$tracked_dirty" >&2
        exit 3
    fi
}

require_untracked_merge_safe() {
    local untracked_path changed_path
    local -a untracked_paths changed_paths conflicts

    untracked_paths=()
    changed_paths=()
    conflicts=()

    while IFS= read -r -d '' untracked_path; do
        untracked_paths+=("$untracked_path")
    done < <(git -C "$REPO_ROOT" ls-files --others --exclude-standard -z)

    while IFS= read -r -d '' changed_path; do
        changed_paths+=("$changed_path")
    done < <(git -C "$REPO_ROOT" diff --name-only -z main.."$BRANCH")

    if [ "${#untracked_paths[@]}" -gt 0 ] && [ "${#changed_paths[@]}" -gt 0 ]; then
        for untracked_path in "${untracked_paths[@]}"; do
            for changed_path in "${changed_paths[@]}"; do
                if [ "$untracked_path" = "$changed_path" ] ||
                    [[ "$untracked_path" == "$changed_path/"* ]] ||
                    [[ "$changed_path" == "$untracked_path/"* ]]; then
                    conflicts+=("$untracked_path")
                    break
                fi
            done
        done
    fi

    if [ "${#conflicts[@]}" -gt 0 ]; then
        echo "ERROR: 以下未跟踪文件会与本次合并路径冲突，未执行合并:" >&2
        printf '%s\n' "${conflicts[@]}" >&2
        exit 3
    fi
}

resolve_worktree() {
    if [ "$#" -ne 1 ]; then
        usage
    fi

    case "$1" in
        /*) ;;
        *)
            echo "ERROR: worktree 必须传绝对路径: $1" >&2
            exit 2
            ;;
    esac

    if [ ! -d "$1" ]; then
        echo "ERROR: worktree 不存在: $1" >&2
        exit 2
    fi

    WT_PATH="$(cd "$1" && pwd -P)"
    if ! git -C "$WT_PATH" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
        echo "ERROR: 不是 Git 工作区: $WT_PATH" >&2
        exit 2
    fi

    if ! git -C "$REPO_ROOT" worktree list --porcelain | grep -Fqx "worktree $WT_PATH"; then
        echo "ERROR: 不是当前仓库登记的 worktree: $WT_PATH" >&2
        exit 2
    fi

    BRANCH=$(git -C "$WT_PATH" branch --show-current)
    case "$BRANCH" in
        feat-* | fix-* | chore-*) ;;
        *)
            echo "ERROR: 只接受 feat-/fix-/chore- 分支，当前是: ${BRANCH:-DETACHED}" >&2
            exit 2
            ;;
    esac
}

require_worktree_clean() {
    local dirty
    dirty=$(git -C "$WT_PATH" status --short)
    if [ -n "$dirty" ]; then
        echo "ERROR: feature 工作区不干净，停止本地收尾:" >&2
        echo "$dirty" >&2
        exit 4
    fi
}

inspect() {
    local root_branch root_tracked_dirty root_untracked current_path line count

    root_branch=$(git -C "$REPO_ROOT" branch --show-current)
    root_tracked_dirty=$(git -C "$REPO_ROOT" status --short --untracked-files=no)
    root_untracked=$(git -C "$REPO_ROOT" ls-files --others --exclude-standard)
    echo "REPO_ROOT=$REPO_ROOT"
    echo "ROOT_BRANCH=${root_branch:-DETACHED}"
    if [ -n "$root_tracked_dirty" ]; then
        echo "ROOT_TRACKED_CLEAN=NO"
        echo "$root_tracked_dirty"
    else
        echo "ROOT_TRACKED_CLEAN=YES"
    fi
    if [ -n "$root_untracked" ]; then
        echo "ROOT_UNTRACKED=PRESERVED"
        while IFS= read -r line; do
            echo "UNTRACKED=$line"
        done <<< "$root_untracked"
    else
        echo "ROOT_UNTRACKED=NONE"
    fi

    current_path=""
    count=0
    while IFS= read -r line; do
        case "$line" in
            "worktree "*)
                current_path="${line#worktree }"
                ;;
            "branch refs/heads/feat-"* | "branch refs/heads/fix-"* | "branch refs/heads/chore-"*)
                echo "CANDIDATE=${line#branch refs/heads/} $current_path"
                count=$((count + 1))
                ;;
        esac
    done < <(git -C "$REPO_ROOT" worktree list --porcelain)
    echo "CANDIDATE_COUNT=$count"

    require_root_main_ready
    echo "ROOT_READY=YES"
    echo "INSPECT=OK"
}

archive_records() {
    local short_name sub dir file base relative destination moved_count copied_count commit_sha dispatch_dir archive_dispatch
    local -a files_to_move leftovers

    require_root_main_ready
    resolve_worktree "$@"
    require_worktree_clean

    short_name=$(echo "$BRANCH" | sed -E 's/^(feat|fix|chore)-//')
    files_to_move=()
    leftovers=()

    for sub in specs plans decisions reviews; do
        dir="$WT_PATH/delivery-records/$sub"
        [ -d "$dir" ] || continue
        while IFS= read -r -d '' file; do
            base=$(basename "$file")
            case "$base" in
                "${short_name}.md" | "${short_name}"-*.md | "${short_name}.html" | "${short_name}"-*.html)
                    files_to_move+=("$file")
                    ;;
                README.md | _template.md | *.html)
                    ;;
                *)
                    leftovers+=("$file")
                    ;;
            esac
        done < <(find "${dir}" -maxdepth 1 -type f \( -name '*.md' -o -name '*.html' \) -print0)
    done

    if [ "${#leftovers[@]}" -gt 0 ]; then
        echo "ERROR: 以下交付记录未以 $short_name 开头，未执行任何归档:" >&2
        printf '%s\n' "${leftovers[@]}" >&2
        echo "" >&2
        echo "短名来自分支名去掉 feat-/fix-/chore- 前缀，当前分支: $BRANCH" >&2
        echo "若文件名已符合项目惯例（YYYY-MM-DD-<名>）、是分支名用了紧凑日期，" >&2
        echo "改分支名（git branch -m 旧 新）再重试，不要改文件名——" >&2
        echo "delivery-records/archive/ 下的历史记录全是带横线日期格式。" >&2
        exit 4
    fi

    moved_count=0
    # bash 3.2 在 set -u 下展开空数组即报 unbound variable；无交付记录的需求要能正常走完归档
    if [ "${#files_to_move[@]}" -gt 0 ]; then
        for file in "${files_to_move[@]}"; do
            relative="${file#"$WT_PATH"/}"
            sub="${relative#delivery-records/}"
            sub="${sub%%/*}"
            base=$(basename "$file")
            destination="delivery-records/archive/$sub/$base"
            git -C "$WT_PATH" mv --sparse "$relative" "$destination"
            moved_count=$((moved_count + 1))
        done
    fi

    copied_count=0
    dispatch_dir="$WT_PATH/.dispatch"
    archive_dispatch="delivery-records/archive/dispatch/$short_name"
    if [ -d "$dispatch_dir" ]; then
        while IFS= read -r -d '' file; do
            relative="${file#"$dispatch_dir"/}"
            mkdir -p "$WT_PATH/$archive_dispatch/$(dirname "$relative")"
            cp "$file" "$WT_PATH/$archive_dispatch/$relative"
            git -C "$WT_PATH" add --sparse "$archive_dispatch/$relative"
            copied_count=$((copied_count + 1))
        done < <(find "$dispatch_dir" -mindepth 2 -maxdepth 2 -type f ! -name '*-draft.md' ! -path "$dispatch_dir/test-audit/*" \( \
            -path "$dispatch_dir/orders/*.md" -o -path "$dispatch_dir/receipts/*.md" -o -path "$dispatch_dir/receipts/*.txt" \
            -o -path "$dispatch_dir/tasks/*.md" -o -name '*-packet.md' -o -name '*-report.md' \) -print0)
    fi

    if [ $((moved_count + copied_count)) -gt 0 ]; then
        git -C "$WT_PATH" commit -m "archive: $BRANCH"
        commit_sha=$(git -C "$WT_PATH" rev-parse HEAD)
        echo "ARCHIVE_COMMIT=$commit_sha"
    fi
    echo "ARCHIVED_COUNT=$moved_count"
    echo "ARCHIVED_DISPATCH_COUNT=$copied_count"
    echo "ARCHIVE=OK"
}

rebase_feature() {
    local rebase_code

    require_root_main_ready
    resolve_worktree "$@"
    require_worktree_clean

    set +e
    git -C "$WT_PATH" rebase main
    rebase_code=$?
    set -e

    if [ "$rebase_code" -ne 0 ]; then
        echo "REBASE=CONFLICT"
        git -C "$WT_PATH" diff --name-only --diff-filter=U
        echo "冲突现场已保留；脚本不会自动选边，也不会自动 abort。" >&2
        exit 5
    fi

    echo "REBASE=OK"
    echo "HEAD=$(git -C "$WT_PATH" rev-parse HEAD)"
}

show_conflicts() {
    resolve_worktree "$@"
    echo "=== 未解决冲突 ==="
    git -C "$WT_PATH" diff --name-only --diff-filter=U
    echo "=== 工作区状态 ==="
    git -C "$WT_PATH" status --short
}

merge_and_cleanup() {
    local merged_sha legacy_branch

    require_root_main_ready
    resolve_worktree "$@"
    require_worktree_clean
    require_untracked_merge_safe

    git -C "$REPO_ROOT" merge --ff-only "$BRANCH"
    merged_sha=$(git -C "$REPO_ROOT" rev-parse HEAD)

    git -C "$REPO_ROOT" worktree remove --force "$WT_PATH"
    git -C "$REPO_ROOT" branch -d "$BRANCH"

    while IFS= read -r legacy_branch; do
        [ -n "$legacy_branch" ] || continue
        if git -C "$REPO_ROOT" branch -d "$legacy_branch"; then
            echo "LEGACY_BRANCH_DELETED=$legacy_branch"
        else
            echo "LEGACY_BRANCH_SKIPPED=$legacy_branch"
        fi
    done < <(git -C "$REPO_ROOT" for-each-ref --format='%(refname:short)' 'refs/heads/worktree-agent-*')

    echo "MERGED_BRANCH=$BRANCH"
    echo "MERGED_SHA=$merged_sha"
    echo "MERGE=OK"
}

framework_finish() {
    local base f log
    local -a outside

    require_root_main_ready
    resolve_worktree "$@"
    require_worktree_clean
    case "$BRANCH" in
        chore-*) ;;
        *)
            echo "ERROR: framework 只合 chore- 分支, 当前是: $BRANCH; 业务分支走 /deploy" >&2
            exit 2
            ;;
    esac

    base=$(git -C "$WT_PATH" merge-base main HEAD)
    outside=()
    while IFS= read -r f; do
        case "$f" in
            "" | agent-framework/* | lessons/* | backlog.md | business-knowledge/* | delivery-records/* | mutations/* | .claude/* \
                | .agents/* | .dsh/* | .gitattributes | .gitignore | AGENTS.md | */AGENTS.md | CLAUDE.md | */CLAUDE.md) ;;
            *) outside+=("$f") ;;
        esac
    done < <(git -C "$WT_PATH" diff --name-only "$base" HEAD)
    if [ "${#outside[@]}" -gt 0 ]; then
        echo "ERROR: 本分支改到了框架路径以外的文件, 不自动合并, 交用户敲 /deploy:" >&2
        printf '%s\n' "${outside[@]}" >&2
        exit 4
    fi

    log="/tmp/scaffold-check-$(basename "$WT_PATH").log"
    if ! (cd "$WT_PATH" && bash agent-framework/scripts/scaffold-check.sh) >"$log" 2>&1; then
        echo "ERROR: 工作区里的框架自检没过, 不合并; 日志 $log" >&2
        grep -E 'FAIL' "$log" | head -n 20 >&2 || true
        exit 4
    fi
    echo "SCAFFOLD=OK"

    archive_records "$WT_PATH"
    rebase_feature "$WT_PATH"
    merge_and_cleanup "$WT_PATH"
}

show_summary() {
    require_root_main_ready
    if ! git -C "$REPO_ROOT" rev-parse HEAD~1 >/dev/null 2>&1; then
        echo "ERROR: main 没有可比较的上一提交" >&2
        exit 2
    fi
    git -C "$REPO_ROOT" diff HEAD~1..HEAD --stat
}

if [ "$#" -lt 1 ]; then
    usage
fi

COMMAND="$1"
shift

case "$COMMAND" in
    inspect)
        [ "$#" -eq 0 ] || usage
        inspect
        ;;
    archive)
        archive_records "$@"
        ;;
    rebase)
        rebase_feature "$@"
        ;;
    conflicts)
        show_conflicts "$@"
        ;;
    merge)
        merge_and_cleanup "$@"
        ;;
    framework)
        framework_finish "$@"
        ;;
    summary)
        [ "$#" -eq 0 ] || usage
        show_summary
        ;;
    *)
        usage
        ;;
esac
