#!/usr/bin/env bash
# dsh-gui-dispatch.sh —— DSH 图形界面派发的公共投递件，由 dispatch-manager.sh、dispatch-dsh.sh
# 与 dispatch-followup.sh source，不单独执行。接收端是项目插件 .dsh/plugins/zda-dispatch-rule.mjs
# （DSH profile 里 zda-dispatch-ingress 组挂在本机 配置的本地桥接端口），按签名核对后经 DSH 会话控制服务建会话、选模型与推理档位、发提示词；
# 签名密钥由 ~/.dsh/launch-secrets.sh 导出 DSH_GITHUB_WEBHOOK_SECRET。
#
# 用法：dsh_gui_dispatch <workspacePath> <title> <prompt> <waitFile> <timeout秒> <strong|fast>
#       dsh_gui_followup <workspacePath> <会话编号> <prompt> <waitFile> <timeout秒>
# DSH 插件按档位从 profile 的两套子代理配置取模型与推理档位，不读桌面默认模型。
# 插件 202 响应体是 {"sessionId": ...}; 设了 ZDA_DISPATCH_SESSION_FILE 时 dsh_gui_dispatch 投递成功后往该文件追加一行 session=<会话编号>;
# 还没重启 DSH 加载新插件时 202 响应体为空, 照常算投递成功, 只是不记会话编号、这张单不能续发。
# dsh_gui_followup 往已建的会话再发一条提示, 等 <waitFile> 在发送之后重新转正 (转正记号的修改时刻晚于发送时刻、哈希对得上) 才返回 0。
# 设了 ZDA_DISPATCH_QUESTION_FILE 时两者同时等这份提问文件: 它在本次投递或续发之后转正就返回 7, 由调用方把提问交主线, 主线用续发答复。
#   0 = 等待的产物已由 publish-artifact.sh 转正（记号在、哈希对得上）
#   2 = 环境或请求构造错
#   3 = 投递失败（端点非 202）
#   5 = 等待窗口到点且连续 ${ZDA_DISPATCH_IDLE:-600} 秒无文件活动, 产物仍没有转正
#       （没落盘、直接写了正式路径、或转正后又改过）
#   7 = 被派的一方在本次投递或续发之后转正了 ZDA_DISPATCH_QUESTION_FILE 指的提问文件, 等主线答复
#   8 = 会话日志末条是 turn/end 且结束原因不是 completed (出错、被中止、被打断), 之后连续 ${ZDA_DISPATCH_IDLE:-600} 秒没有新记录也没有文件活动, 产物仍没有转正; 打印结束原因, 按派发链路故障报用户
#
# 文件活动: <workspacePath> 的 app/ tests/ .dispatch/ 与 /tmp 下名字含工作区名的门禁日志、
# 变异目录, 每 ${ZDA_DISPATCH_SCAN:-30} 秒用标记文件比新旧一次。窗口到点时最近一次活动不足空闲阈值就续等。

# dsh_artifact_published <正式路径>: 记号规则同 publish-artifact.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/../../core/scripts" && pwd)/controlled-common.sh"

dsh_artifact_published() {
  local formal="$1" top real rel mark want got
  [[ -f "${formal}" ]] || return 1
  top="$(git -C "$(dirname "${formal}")" rev-parse --show-toplevel 2>/dev/null)" || return 1
  real="$(cd "$(dirname "${formal}")" && pwd -P)/$(basename "${formal}")"
  rel="${real#"${top}"/}"
  [[ "${rel}" != "${real}" ]] || return 1
  mark="${top}/.dispatch/published/${rel//\//__}.sha256"
  [[ -f "${mark}" ]] || return 1
  want="$(head -n 1 "${mark}")"
  got="$(shasum -a 256 "${formal}" | awk '{print $1}')"
  [[ -n "${want}" && "${want}" == "${got}" ]]
}

dsh_gui_dispatch() {
  local ws="$1" title="$2" prompt="$3" wait_file="$4" timeout="$5" model_tier="$6"
  [[ "${model_tier}" == strong || "${model_tier}" == fast ]] || { echo "ERROR: 模型档位必须是 strong 或 fast" >&2; return 2; }
  local body py session rc=0
  py="$(project_python)" || return 2
  body="$("${py}" -c 'import json,sys; print(json.dumps({"workspacePath":sys.argv[1],"title":sys.argv[2],"prompt":sys.argv[3],"modelTier":sys.argv[4]}))' "${ws}" "${title}" "${prompt}" "${model_tier}")" || { echo "ERROR: 构造请求体失败" >&2; return 2; }
  local sent
  sent=$(date +%s)
  session="$(dsh_post "${body}")" || return $?
  if [[ -n "${ZDA_DISPATCH_SESSION_FILE:-}" && -n "${session}" ]]; then
    printf 'session=%s\n' "${session}" >>"${ZDA_DISPATCH_SESSION_FILE}"
  fi
  echo "已投递（HTTP 202，会话 ${session}），等产物: $wait_file"
  dsh_wait_published "${ws}" "${wait_file}" "${timeout}" 0 "${sent}" "${session}" || rc=$?
  return ${rc}
}

dsh_gui_followup() {
  local ws="$1" session="$2" prompt="$3" wait_file="$4" timeout="$5"
  local body py sent rc=0
  py="$(project_python)" || return 2
  body="$("${py}" -c 'import json,sys; print(json.dumps({"sessionId":sys.argv[1],"prompt":sys.argv[2]}))' "${session}" "${prompt}")" || { echo "ERROR: 构造请求体失败" >&2; return 2; }
  sent=$(date +%s)
  [[ -n "$(dsh_post "${body}")" ]] || { echo "ERROR: 插件没返回会话编号, 续发可能没送到 (DSH 未重启加载新插件?)" >&2; return 3; }
  echo "已续发（HTTP 202，会话 ${session}），等产物重新转正: $wait_file"
  dsh_wait_published "${ws}" "${wait_file}" "${timeout}" "${sent}" "${sent}" "${session}" || rc=$?
  return ${rc}
}

# dsh_post <请求体>: 签名后投到插件, 成功时 stdout 打印会话编号; 2 = 环境或请求构造错, 3 = 投递失败
dsh_post() {
  local body="$1"
  local endpoint="${ZDA_DISPATCH_ENDPOINT:-http://127.0.0.1:${AUTO_DEV_BRIDGE_PORT:-${AUTO_DEV_BRIDGE_PORT:-3082}}/local/dispatch}"
  local secrets="${ZDA_DISPATCH_SECRETS:-$HOME/.dsh/launch-secrets.sh}"
  local py
  py="$(project_python)" || return 2

  [[ -f "$secrets" ]] || { echo "ERROR: 缺少密钥文件: $secrets" >&2; return 2; }
  # shellcheck source=/dev/null
  source "$secrets" || { echo "ERROR: 加载密钥失败" >&2; return 2; }
  [[ -n "${DSH_GITHUB_WEBHOOK_SECRET:-}" ]] || { echo "ERROR: DSH_GITHUB_WEBHOOK_SECRET 未设置" >&2; return 2; }

  local sig resp http curl_rc=0
  sig="$(printf '%s' "$body" | openssl dgst -sha256 -hmac "$DSH_GITHUB_WEBHOOK_SECRET" -hex | awk '{print $2}')"
  [[ -n "$sig" ]] || { echo "ERROR: 计算签名失败" >&2; return 2; }

  resp="$(mktemp "${TMPDIR:-/tmp}/zda-dispatch-resp.XXXXXX")"
  http="$(curl --noproxy '*' -sS -o "$resp" -w '%{http_code}' --max-time 15 -X POST "$endpoint" -H 'content-type: application/json' -H "X-Zda-Signature: sha256=$sig" --data-binary "$body")" || curl_rc=$?
  if [[ "$curl_rc" -ne 0 || "$http" != "202" ]]; then
    echo "ERROR: 投递失败 curl_exit=$curl_rc HTTP=$http: $(cat "$resp" 2>/dev/null)" >&2
    rm -f "${resp}"
    return 3
  fi
  local session
  session="$("${py}" -c 'import json,sys; print(json.load(open(sys.argv[1]))["sessionId"])' "${resp}" 2>/dev/null)"
  rm -f "${resp}"
  [[ -n "${session}" ]] || echo "提示: 插件没返回会话编号 (DSH 还没重启加载新插件), 这次投递不能续发" >&2
  printf '%s\n' "${session}"
}

# dsh_published_after <正式路径> <时刻秒>: 已转正且转正记号的修改时刻不早于该时刻 (时刻为 0 时只看已转正)
dsh_published_after() {
  local formal="$1" since="$2" top real rel mark
  dsh_artifact_published "${formal}" || return 1
  [[ "${since}" -eq 0 ]] && return 0
  top="$(git -C "$(dirname "${formal}")" rev-parse --show-toplevel 2>/dev/null)" || return 1
  real="$(cd "$(dirname "${formal}")" && pwd -P)/$(basename "${formal}")"
  rel="${real#"${top}"/}"
  mark="${top}/.dispatch/published/${rel//\//__}.sha256"
  [[ $(stat -f %m "${mark}" 2>/dev/null || stat -c %Y "${mark}") -ge ${since} ]]
}

# dsh_wait_published <workspacePath> <waitFile> <timeout秒> <时刻秒> [<提问起算时刻秒> [<会话编号>]]: 等 waitFile 在该时刻之后转正, 退出码同文件头;
#   设了 ZDA_DISPATCH_QUESTION_FILE 且给了提问起算时刻时, 提问文件在该时刻之后转正就返回 7;
#   给了会话编号时, 会话日志末条是起算时刻之后的非 completed turn/end 且之后连续空闲阈值无新记录、无文件活动就返回 8
dsh_wait_published() {
  local ws="$1" wait_file="$2" timeout="$3" since="$4" question_since="${5:-}" session="${6:-}"
  local session_since="${question_since:-${since}}" ended="" end_at
  local question="${ZDA_DISPATCH_QUESTION_FILE:-}"
  local idle="${ZDA_DISPATCH_IDLE:-600}" scan="${ZDA_DISPATCH_SCAN:-30}"
  local deadline=$(( $(date +%s) + timeout ))
  local marker next_marker
  marker="$(mktemp "${TMPDIR:-/tmp}/zda-dispatch-activity.XXXXXX")"
  local last_active last_scan now
  last_active=$(date +%s); last_scan=${last_active}
  while true; do
    if dsh_published_after "$wait_file" "${since}"; then
      rm -f "${marker}"
      return 0
    fi
    if [[ -n "${question}" && -n "${question_since}" ]] && dsh_published_after "${question}" "${question_since}"; then
      rm -f "${marker}"
      return 7
    fi
    now=$(date +%s)
    if [[ $(( now - last_scan )) -ge ${scan} ]]; then
      next_marker="$(mktemp "${TMPDIR:-/tmp}/zda-dispatch-activity.XXXXXX")"
      if dsh_workspace_active "$ws" "${marker}"; then
        last_active=${now}
      fi
      rm -f "${marker}"; marker="${next_marker}"; last_scan=${now}
      if [[ -n "${session}" ]]; then
        ended="$(dsh_session_ended "${session}" "${session_since}")" || ended=""
      fi
    fi
    if [[ -n "${ended}" ]]; then
      end_at="${ended%%$'\t'*}"
      if [[ $(( now - end_at )) -ge ${idle} && $(( now - last_active )) -ge ${idle} ]]; then
        rm -f "${marker}"
        echo "ERROR: DSH 会话 ${session} 已结束（${ended#*$'\t'}）而产物没转正: ${wait_file}; 按派发链路故障报用户, 不另起等待" >&2
        return 8
      fi
    fi
    if [[ ${now} -ge ${deadline} && $(( now - last_active )) -ge ${idle} ]]; then
      rm -f "${marker}"
      if [[ -f "$wait_file" ]]; then
        echo "ERROR: ${timeout}s 窗口到点且已连续 ${idle}s 无文件活动, 产物已落盘但没经 publish-artifact.sh 转正，或转正后又改过: $wait_file" >&2
      else
        echo "ERROR: ${timeout}s 窗口到点且已连续 ${idle}s 无文件活动, 产物未落盘: $wait_file" >&2
      fi
      return 5
    fi
    sleep 3
  done
}

# dsh_session_ended <会话编号> <时刻秒>: 会话日志末条是该时刻之后的 turn/end 且结束原因不是 completed 时, 打印「结束时刻秒<TAB>原因」返回 0
dsh_session_ended() {
  local session="$1" since="$2" log py
  for log in "${HOME}"/.dsh/sessions/*/"${session}"/session.v4.jsonl.zstd; do
    [[ -f "${log}" ]] || continue
    py="$(project_python)" || return 1
    { zstdcat "${log}" 2>/dev/null || true; } | tail -n 1 | "${py}" -c '
import json, sys
try:
    rec = json.loads(sys.stdin.read())
    reason = rec["data"]["reason"]
    end = int(rec["time"]) // 1000
except (ValueError, KeyError, TypeError):
    sys.exit(1)
kind = reason.get("kind")
if rec.get("type") != "turn/end" or kind == "completed" or end < int(sys.argv[1]):
    sys.exit(1)
detail = (reason.get("error") or {}).get("message") or (reason.get("reason") or {}).get("kind") or ""
print("%d\t%s: %s" % (end, kind, detail) if detail else "%d\t%s" % (end, kind))
' "${since}"
    return
  done
  return 1
}

# dsh_workspace_active <workspacePath> <标记文件>: 标记之后有文件被写过返回 0
dsh_workspace_active() {
  local ws="$1" marker="$2" name dir
  name="$(basename "${ws}")"
  for dir in "${ws}/app" "${ws}/tests" "${ws}/.dispatch"; do
    [[ -d "${dir}" ]] || continue
    [[ -n "$(find "${dir}" -newer "${marker}" -type f -print -quit 2>/dev/null)" ]] && return 0
  done
  [[ -n "$(find /tmp -maxdepth 2 -newer "${marker}" -type f -path "*${name}*" -print -quit 2>/dev/null)" ]]
}
