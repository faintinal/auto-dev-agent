import { spawn } from 'node:child_process'
import { readFileSync } from 'node:fs'

export const name = 'guard-bridge'
export const inject = ['tools']

function loadGroups(configPath) {
  const groups = JSON.parse(readFileSync(configPath, 'utf8'))?.hooks?.PreToolUse
  if (!Array.isArray(groups) || groups.length === 0) throw new Error('guard-bridge: ' + configPath + ' has no PreToolUse hooks')
  return groups.map(group => ({
    matcher: new RegExp(group.matcher),
    hooks: group.hooks.map(hook => ({ command: hook.command, timeoutMs: (hook.timeout ?? 10) * 1000 })),
  }))
}

function runHook(hook, payload, cwd) {
  return new Promise(resolve => {
    const child = spawn('/bin/sh', ['-c', hook.command], {
      cwd,
      env: { ...process.env, CLAUDE_PROJECT_DIR: cwd },
      stdio: ['pipe', 'pipe', 'pipe'],
    })
    let stdout = ''
    let stderr = ''
    const timer = setTimeout(() => child.kill('SIGKILL'), hook.timeoutMs)
    child.stdout.on('data', chunk => { stdout += chunk })
    child.stderr.on('data', chunk => { stderr += chunk })
    child.on('error', error => {
      clearTimeout(timer)
      resolve({ code: -1, stdout, stderr: String(error) })
    })
    child.on('close', code => {
      clearTimeout(timer)
      resolve({ code, stdout, stderr })
    })
    child.stdin.end(JSON.stringify(payload))
  })
}

function decide({ code, stdout, stderr }) {
  if (code === 2) return stderr.trim() || 'blocked by guard'
  if (code !== 0) return 'guard 执行失败（退出码 ' + code + '），按拦截处理: ' + stderr.trim().slice(0, 500)
  if (stdout.trim() === '') return undefined
  let output
  try {
    output = JSON.parse(stdout)
  } catch {
    return 'guard 输出不是 JSON，按拦截处理'
  }
  const specific = output?.hookSpecificOutput
  return specific?.permissionDecision === 'deny' ? (specific.permissionDecisionReason ?? 'blocked by guard') : undefined
}

export function apply(ctx, config) {
  const groups = loadGroups(config.configPath)
  ctx.on('tools/pre-execute', async (exec, next) => {
    const matched = groups.filter(group => group.matcher.test(exec.name))
    if (matched.length === 0) return next()
    const cwd = exec.agent?.session.header.cwd ?? process.cwd()
    const payload = {
      session_id: exec.agent?.session.header.id ?? '',
      transcript_path: '',
      cwd,
      hook_event_name: 'PreToolUse',
      tool_name: exec.name,
      tool_input: exec.arguments,
      tool_use_id: exec.callId,
    }
    for (const group of matched) {
      for (const hook of group.hooks) {
        const reason = decide(await runHook(hook, payload, cwd))
        if (reason !== undefined) return { kind: 'deny', reason }
      }
    }
    return next()
  })
}
