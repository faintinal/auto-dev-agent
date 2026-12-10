# shellcheck shell=bash
# verify-lock.sh: 同一工作区一次只跑一条验证链, 由 mutation-check.sh 与 coverage-gate.sh source。
# verify_lock_acquire <FEAT_WT>: 另一条验证链在跑就报出占用者并 exit 2; 占用进程已不在时接管。
# verify_lock_release: 调用方挂在 EXIT 钩子里。
# 口径见 agent-framework/rules/dispatch-standards.md 的「派发后」一个工作区同一时刻只跑一条验证链。

verify_lock_acquire() {
  local owner pid
  VERIFY_LOCK_DIR="/tmp/verify-chain-$(basename "$1").lock"
  if ! mkdir "${VERIFY_LOCK_DIR}" 2>/dev/null; then
    owner="$(cat "${VERIFY_LOCK_DIR}/owner" 2>/dev/null || true)"
    pid="${owner%% *}"
    if [[ "${pid}" =~ ^[0-9]+$ ]] && kill -0 "${pid}" 2>/dev/null; then
      echo "ERROR: 同一工作区另一条验证链在跑（进程 ${owner}），变异与覆盖率门禁不能同时跑，等它结束再跑" >&2
      VERIFY_LOCK_DIR=""
      exit 2
    fi
    rm -f "${VERIFY_LOCK_DIR}/owner"
    rmdir "${VERIFY_LOCK_DIR}" 2>/dev/null
    if ! mkdir "${VERIFY_LOCK_DIR}" 2>/dev/null; then
      echo "ERROR: 取验证链锁失败: ${VERIFY_LOCK_DIR}" >&2
      VERIFY_LOCK_DIR=""
      exit 2
    fi
  fi
  printf '%s %s %s\n' "$$" "$(basename "$0")" "$(date '+%F %T')" >"${VERIFY_LOCK_DIR}/owner"
}

verify_lock_release() {
  [[ -n "${VERIFY_LOCK_DIR:-}" ]] || return 0
  rm -f "${VERIFY_LOCK_DIR}/owner"
  rmdir "${VERIFY_LOCK_DIR}" 2>/dev/null
  VERIFY_LOCK_DIR=""
}
