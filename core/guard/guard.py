#!/usr/bin/env python3
"""三端（Claude Code / DSH / Antigravity）共用的工具调用拦截器。

读中立规则目录（全局 + 项目），在命令或文件写入执行前做正则匹配，命中即拒绝。
Claude Code / DSH / Antigravity 各自的 PreToolUse 入口都调用本文件，输入输出协议相同。

匹配语义：re.IGNORECASE + search()，不开 DOTALL、不开 MULTILINE。
命令先拆成若干「视图」再逐条匹配：本地命令一份；bash -c / sh -c / eval 包着的字符串、
无 -c 的 shell 读入的 heredoc / here-string（<<<）与上游 echo/printf 管道文本各展开一份；
ssh 远端命令（含主机后置选项剥离及喂给它的 heredoc / here-string / 输入文件 / 上游管道文本）
展开成 remote 视图。本地视图里，搜索与文本命令（grep / rg / echo / git log / git commit 等）
引号内的内容、注释、已展开成独立视图的字符串都替换成下划线。
规则 pattern 可用宏：<CMD> 命令开头，<GIT> git 命令开头含全局选项。
退出码恒为 0：输入解析不了放行；单条规则出错时跳过该条、其余照常判，规则名写到标准错误。
"""

from __future__ import annotations

import glob
import json
import os
import re
import shlex
import sys
from dataclasses import dataclass, field
from functools import lru_cache

GLOBAL_RULES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rules")
PROJECT_RULES_SUBPATH = os.path.join(".auto-dev", "guard", "rules")
LEGACY_PROJECT_RULES_SUBPATH = os.path.join("agent-framework", "guard", "rules")

_CONFIG_DIR = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "config"))
if _CONFIG_DIR not in sys.path:
    sys.path.insert(0, _CONFIG_DIR)
try:
    import project_config as _project_config
except Exception:
    _project_config = None

COMMAND_TOOLS = {
    "bash",
    "shell",
    "powershell",
    "run_command",
    "terminal",
    "mcp__terminal__run_in_terminal",
    "monitor",
    "terminal_send",
}
CODE_TOOLS = {"run_code"}
FILE_TOOLS = {"write", "edit", "multiedit", "notebookedit", "str_replace_editor", "create_file"}
PATCH_TOOLS = {"apply_patch", "patch"}

COMMAND_FIELDS = ("command", "cmd", "script", "input", "text")
CONTENT_FIELDS = ("content", "new_string", "new_text", "new_source", "text")

_ANCHOR = (
    r"(?:^|[;&|\n\r(`{]|\$\(|\b(?:then|do|else|elif|if|while|until)\s|!\s|-exec(?:dir)?\s)"
)
_WRAPPER = (
    r"(?:(?:sudo|doas|env|nohup|exec|command|builtin|nice|time|caffeinate|stdbuf|xargs|noglob|nocorrect)"
    r"(?:\s+-[^\s;&|]+(?:[= ][^\s;&|\-][^\s;&|]*)?)*\s+"
    r"|timeout(?:\s+-[-\w]+(?:[= ][^\s;&|\-][^\s;&|]*)?)*\s+\d[\w.]*\s+"
    r"|[A-Za-z_]\w*=(?:'[^']*'|\"[^\"]*\"|[^\s;&|]*)\s+)"
)
CMD_PREFIX = _ANCHOR + r"\s*" + _WRAPPER + r"*\\?(?:[^\s;&|()'\"`<>]*/)?"
GIT_PREFIX = (
    CMD_PREFIX
    + r"git(?:\s+(?:-[Cc]|--git-dir|--work-tree|--namespace|--config-env|--exec-path)(?:=\S+|\s+\S+)"
    + r"|\s+--?[A-Za-z][\w-]*(?:=\S+)?)*\s+"
)
MACROS = (("<CMD>", CMD_PREFIX), ("<GIT>", GIT_PREFIX))

_WRAPPER_WORDS = {
    "sudo", "doas", "env", "nohup", "exec", "command", "builtin", "nice", "time",
    "caffeinate", "stdbuf", "xargs", "noglob", "nocorrect", "timeout",
    "{", "!", "then", "do", "else", "elif", "if", "while", "until",
}
_WRAPPER_ARG_OPTS = {
    "sudo": {"-u", "-g", "-p", "-C", "-D", "-h", "-r", "-t", "-U"},
    "doas": {"-u", "-C"},
    "env": {"-u", "-C", "-S"},
    "nice": {"-n"},
    "xargs": {"-I", "-n", "-L", "-P", "-s", "-d", "-E", "-a"},
    "timeout": {"-s", "-k"},
}
_TEXT_COMMANDS = {"grep", "egrep", "fgrep", "rg", "ag", "ack", "echo", "printf"}
_GIT_TEXT_SUBCOMMANDS = {"grep", "log", "commit", "tag", "notes", "shortlog"}
_GIT_ARG_OPTS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env", "--exec-path"}
_SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}
_SSH_COMMANDS = {"ssh", "autossh"}
_SSH_ARG_LETTERS = set("BbcDEeFIiJLlmOopQRSWw")
_MAX_DEPTH = 4


@dataclass(frozen=True)
class Rule:
    name: str
    target: str
    action: str
    pattern: str
    path_pattern: str | None
    message: str
    source: str
    scope: str = "any"
    host_pattern: str | None = None
    ignore_single_quoted: bool = False


@dataclass(frozen=True)
class View:
    text: str
    text_nosq: str  # 仅最外层：本机 shell 原文去掉单引号内容与注释，其余视图为空串
    scope: str
    host: str | None


@dataclass
class _Word:
    start: int
    end: int = 0
    value: str = ""
    quotes: list = field(default_factory=list)


@dataclass
class _Simple:
    words: list = field(default_factory=list)
    redirs: list = field(default_factory=list)
    heredocs: list = field(default_factory=list)
    sep: str = ""


@lru_cache(maxsize=256)
def _compile(pattern: str, project_root: str = "") -> re.Pattern[str]:
    for macro, expansion in MACROS:
        pattern = pattern.replace(macro, expansion)
    if "<PROJECT_ROOT>" in pattern:
        root_re = re.escape(project_root.rstrip("/")) if project_root else r"(?!x)x"
        pattern = pattern.replace("<PROJECT_ROOT>", root_re)
    return re.compile(pattern, re.IGNORECASE)


def _warn(rule: Rule, exc: BaseException) -> None:
    sys.stderr.write(f"guard: rule {rule.name} skipped ({type(exc).__name__}: {exc})\n")


class _Scanner:
    def __init__(self, text: str) -> None:
        self.s = text
        self.simples: list[_Simple] = []
        self.comments: list[tuple[int, int]] = []
        self.singles: list[tuple[int, int]] = []
        self.continuations: list[int] = []
        self.cur = _Simple()
        self.word: _Word | None = None
        self.redir: str | None = None
        self.expect_delim: bool | None = None
        self.docs: list[tuple[str, bool, _Simple]] = []

    def _word_at(self, i: int) -> _Word:
        if self.word is None:
            self.word = _Word(start=i)
        return self.word

    def _finish_word(self, end: int) -> None:
        word = self.word
        if word is None:
            return
        word.end = end
        self.word = None
        if self.expect_delim is not None:
            self.docs.append((word.value, self.expect_delim, self.cur))
            self.expect_delim = None
        elif self.redir is not None:
            self.cur.redirs.append((self.redir, word))
            self.redir = None
        else:
            self.cur.words.append(word)

    def _end_simple(self, sep: str = "") -> None:
        if self.cur.words or self.cur.redirs or any(doc[2] is self.cur for doc in self.docs):
            self.cur.sep = sep
            self.simples.append(self.cur)
        self.cur = _Simple()
        self.redir = None

    def _read_docs(self, i: int) -> int:
        s = self.s
        n = len(s)
        for delim, strip_tabs, simple in self.docs:
            body_start = i
            while i < n:
                j = s.find("\n", i)
                j = n if j < 0 else j
                line = s[i:j].rstrip("\r")
                if (line.lstrip("\t") if strip_tabs else line) == delim:
                    simple.heredocs.append((body_start, i))
                    i = min(j + 1, n)
                    break
                i = j + 1
            else:
                simple.heredocs.append((body_start, n))
                i = n
        self.docs = []
        return i

    def run(self) -> _Scanner:
        s = self.s
        n = len(s)
        i = 0
        while i < n:
            c = s[i]
            if c == "\n":
                self._finish_word(i)
                self._end_simple("\n")
                i += 1
                if self.docs:
                    i = self._read_docs(i)
                continue
            if c in " \t\r":
                self._finish_word(i)
                i += 1
                continue
            if c == "#" and self.word is None:
                j = s.find("\n", i)
                j = n if j < 0 else j
                self.comments.append((i, j))
                i = j
                continue
            if c == "\\":
                if i + 1 < n and s[i + 1] == "\n":
                    self.continuations.append(i)
                    i += 2
                    continue
                word = self._word_at(i)
                if i + 1 < n:
                    word.value += s[i + 1]
                i += 2
                continue
            if c == "'" or (c == "$" and s.startswith("$'", i)):
                word = self._word_at(i)
                begin = i + (2 if c == "$" else 1)
                j = begin
                while j < n and s[j] != "'":
                    j += 2 if (c == "$" and s[j] == "\\") else 1
                j = min(j, n)
                word.value += s[begin:j]
                word.quotes.append((begin, j, "'", False))
                self.singles.append((begin, j))
                i = j + 1
                continue
            if c == '"':
                word = self._word_at(i)
                j = i + 1
                buf: list[str] = []
                subst = False
                while j < n and s[j] != '"':
                    if s[j] == "\\" and j + 1 < n:
                        nxt = s[j + 1]
                        if nxt in '"\\$`':
                            buf.append(nxt)
                        elif nxt != "\n":
                            buf.append("\\" + nxt)
                        j += 2
                        continue
                    if s[j] == "`" or s.startswith("$(", j):
                        subst = True
                    buf.append(s[j])
                    j += 1
                j = min(j, n)
                word.value += "".join(buf)
                word.quotes.append((i + 1, j, '"', subst))
                i = j + 1
                continue
            if s.startswith("$(", i):
                self._finish_word(i)
                self._end_simple("$(")
                i += 2
                continue
            if c == "&" and s.startswith("&>", i):
                self._finish_word(i)
                op = "&>>" if s.startswith("&>>", i) else "&>"
                self.redir = op
                i += len(op)
                continue
            if c in ";&|()`":
                tok = s[i : i + 2] if s[i : i + 2] in ("&&", "||", ";;", "|&") else c
                self._finish_word(i)
                self._end_simple(tok)
                i += len(tok)
                continue
            if c in "<>":
                word = self.word
                if word is not None and word.value.isdigit() and not word.quotes and word.start + len(word.value) == i:
                    self.word = None
                else:
                    self._finish_word(i)
                if s.startswith("<<<", i):
                    self.redir = "<<<"
                    i += 3
                    continue
                if s.startswith("<<", i):
                    strip_tabs = s.startswith("<<-", i)
                    self.expect_delim = strip_tabs
                    i += 3 if strip_tabs else 2
                    continue
                match = re.match(r"<>|<&|>>|>&|>\||<|>", s[i:])
                op = match.group(0) if match else c
                self.redir = op
                i += len(op)
                continue
            word = self._word_at(i)
            word.value += c
            i += 1
        self._finish_word(n)
        self._end_simple("")
        if self.docs:
            self._read_docs(n)
        return self


def _command_index(words: list[_Word]) -> int | None:
    i = 0
    n = len(words)
    while i < n:
        value = words[i].value
        if re.fullmatch(r"[A-Za-z_]\w*=.*", value, re.S):
            i += 1
            continue
        base = os.path.basename(value)
        if base not in _WRAPPER_WORDS:
            return i
        i += 1
        arg_opts = _WRAPPER_ARG_OPTS.get(base, set())
        while i < n and words[i].value.startswith("-") and len(words[i].value) > 1:
            option = words[i].value
            i += 1
            if option in arg_opts and i < n:
                i += 1
        if base == "timeout" and i < n:
            i += 1
    return None


def _quoted_spans(words: list[_Word]) -> list[tuple[int, int]]:
    return [(qs, qe) for word in words for (qs, qe, _kind, subst) in word.quotes if not subst]


def _unescape_text(s: str) -> str:
    return re.sub(
        r"\\([ntr\\])",
        lambda m: {"n": "\n", "t": "\t", "r": "\r", "\\": "\\"}[m.group(1)],
        s,
    )


def _extract_pipe_text(simple: _Simple) -> str | None:
    words = simple.words
    ci = _command_index(words)
    if ci is None:
        return None
    base = os.path.basename(words[ci].value)
    args = words[ci + 1 :]
    if base == "echo":
        j = 0
        interpret_escapes = False
        while j < len(args) and re.fullmatch(r"-[neE]+", args[j].value):
            if "e" in args[j].value:
                interpret_escapes = True
            elif "E" in args[j].value:
                interpret_escapes = False
            j += 1
        if j >= len(args):
            return None
        out = " ".join(w.value for w in args[j:])
        return _unescape_text(out) if interpret_escapes else out
    if base == "printf":
        j = 0
        while j < len(args):
            val = args[j].value
            if val == "--":
                j += 1
                break
            if val == "-v":
                return None
            if val.startswith("-") and len(val) > 1:
                j += 1
                continue
            break
        pargs = [w.value for w in args[j:]]
        if not pargs:
            return None
        fmt = _unescape_text(pargs[0])
        rest = pargs[1:]
        if not rest:
            return fmt
        if "%s" in fmt or "%b" in fmt:
            parts: list[str] = []
            idx = 0
            while idx < len(rest):
                before = idx

                def _sub(m: re.Match[str]) -> str:
                    nonlocal idx
                    if idx >= len(rest):
                        return ""
                    val = rest[idx]
                    idx += 1
                    return _unescape_text(val) if m.group(0) == "%b" else val

                parts.append(re.sub(r"%[sb]", _sub, fmt))
                if idx == before:
                    break
            return "".join(parts)
        return "\n".join([fmt, *rest])
    return None


def _skip_ssh_opts(words: list[_Word], start: int, arg_letters: set[str]) -> int:
    j = start
    while j < len(words):
        value = words[j].value
        if value == "--":
            return j + 1
        if not value.startswith("-") or len(value) < 2:
            return j
        j += 1
        letters = value[1:]
        for k, letter in enumerate(letters):
            if letter in arg_letters:
                if k == len(letters) - 1:
                    j += 1
                break
    return j


def _analyze(
    text: str,
    simple: _Simple,
    piped_stdin: str | None = None,
) -> tuple[list[tuple[int, int]], list[tuple[str, str | None, str | None]]]:
    masks: list[tuple[int, int]] = []
    inner: list[tuple[str, str | None, str | None]] = []
    words = simple.words
    ci = _command_index(words)
    if ci is None:
        return masks, inner
    base = os.path.basename(words[ci].value)
    args = words[ci + 1 :]

    if base in _TEXT_COMMANDS:
        masks.extend(_quoted_spans(args))
        return masks, inner

    if base == "git":
        j = ci + 1
        while j < len(words) and words[j].value.startswith("-"):
            j += 2 if words[j].value in _GIT_ARG_OPTS else 1
        if j < len(words) and words[j].value in _GIT_TEXT_SUBCOMMANDS:
            masks.extend(_quoted_spans(words[j + 1 :]))
            masks.extend(simple.heredocs)
        return masks, inner

    if base in _SHELLS or base == "su":
        j = ci + 1
        has_c = False
        while j < len(words):
            value = words[j].value
            if value == "--":
                j += 1
                break
            if value[:1] in ("-", "+") and len(value) > 1:
                if not value.startswith("--") and "c" in value[1:]:
                    has_c = True
                    if base == "su":
                        j += 1
                        break
                j += 2 if value in ("-o", "+o", "-O", "+O") else 1
                continue
            if base == "su":
                j += 1
                continue
            break
        if has_c and j < len(words):
            script = words[j]
            inner.append((script.value, None, None))
            masks.append((script.start, script.end))
        elif not has_c and base != "su" and (j >= len(words) or words[j].value.startswith("-")):
            for body_start, body_end in simple.heredocs:
                inner.append((text[body_start:body_end], None, None))
                masks.append((body_start, body_end))
            for op, redir_word in simple.redirs:
                if op == "<<<":
                    inner.append((redir_word.value, None, None))
                    masks.append((redir_word.start, redir_word.end))
            if piped_stdin:
                inner.append((piped_stdin, None, None))
        return masks, inner

    if base == "eval" and args:
        inner.append((" ".join(word.value for word in args), None, None))
        masks.append((args[0].start, args[-1].end))
        return masks, inner

    if base in _SSH_COMMANDS:
        arg_letters = _SSH_ARG_LETTERS | ({"M"} if base == "autossh" else set())
        j = _skip_ssh_opts(words, ci + 1, arg_letters)
        if j >= len(words):
            return masks, inner
        host = words[j].value
        rk = _skip_ssh_opts(words, j + 1, arg_letters)
        remote = words[rk:]
        remote_text = " ".join(word.value for word in remote)
        for op, redir_word in simple.redirs:
            if op == "<":
                remote_text += f" < {redir_word.value}"
            elif op == "<<<":
                remote_text = (
                    remote_text + " <<EOF\n" + redir_word.value
                    if remote_text
                    else redir_word.value
                )
                masks.append((redir_word.start, redir_word.end))
        for body_start, body_end in simple.heredocs:
            remote_text += " <<EOF\n" + text[body_start:body_end]
            masks.append((body_start, body_end))
        if piped_stdin:
            remote_text = (
                remote_text + " <<EOF\n" + piped_stdin
                if remote_text
                else piped_stdin
            )
        if remote:
            masks.append((remote[0].start, remote[-1].end))
        if remote_text.strip():
            inner.append((remote_text, "remote", host))
        return masks, inner

    return masks, inner


def _apply_masks(chars: list[str], spans) -> None:
    for start, end in spans:
        for k in range(max(start, 0), min(end, len(chars))):
            chars[k] = "_"


def command_views(command: str, scope: str = "local", host: str | None = None, depth: int = 0) -> list[View]:
    scanner = _Scanner(command).run()
    masks = list(scanner.comments)
    inner: list[tuple[str, str | None, str | None]] = []
    prev_pipe_text: str | None = None
    for simple in scanner.simples:
        simple_masks, simple_inner = _analyze(command, simple, piped_stdin=prev_pipe_text)
        masks.extend(simple_masks)
        inner.extend(simple_inner)
        prev_pipe_text = _extract_pipe_text(simple) if simple.sep in ("|", "|&") else None
    chars = list(command)
    for pos in scanner.continuations:
        chars[pos] = " "
        if pos + 1 < len(chars):
            chars[pos + 1] = " "
    raw_chars = list(chars)
    _apply_masks(chars, masks)
    text_nosq = ""
    if depth == 0:
        _apply_masks(raw_chars, scanner.comments + scanner.singles)
        text_nosq = "".join(raw_chars)
    views = [View("".join(chars), text_nosq, scope, host)]
    if depth < _MAX_DEPTH:
        for inner_text, inner_scope, inner_host in inner:
            if inner_scope is None:
                views.extend(command_views(inner_text, scope, host, depth + 1))
            else:
                views.extend(command_views(inner_text, inner_scope, inner_host, depth + 1))
    return views


_JS_STRING = r"""(?:"((?:[^"\\\n]|\\.)*)"|'((?:[^'\\\n]|\\.)*)'|`((?:[^`\\]|\\.)*)`)"""
_JS_STRING_RE = re.compile(_JS_STRING, re.S)
_RUN_CODE_COMMAND = re.compile(
    r"(?:(\b(?:command|cmd)\s*:\s*)|(\b(?:execSync|execFileSync|execFile|spawnSync|exec|spawn)\s*\(\s*))"
    + _JS_STRING,
    re.S,
)
_JS_ESCAPES = {"n": "\n", "t": "\t", "r": "\r"}


def _unescape_js(literal: str) -> str:
    return re.sub(r"\\(.)", lambda m: _JS_ESCAPES.get(m.group(1), m.group(1)), literal, flags=re.S)


def _parse_js_string_array(code: str, start: int) -> list[str] | None:
    m = re.match(r"\s*,\s*\[", code[start:])
    if not m:
        return None
    pos = start + m.end()
    n = len(code)
    items: list[str] = []
    while pos < n:
        ws = re.match(r"[\s,]*", code[pos:])
        if ws:
            pos += ws.end()
        if pos >= n or code[pos] == "]":
            return items
        sm = _JS_STRING_RE.match(code, pos)
        if sm:
            lit = next(g for g in sm.groups() if g is not None)
            items.append(_unescape_js(lit))
            pos = sm.end()
            continue
        skip = re.match(r"[^,\]]+", code[pos:])
        if not skip:
            break
        pos += skip.end()
    return items


def run_code_commands(code: str) -> str | None:
    found = []
    for match in _RUN_CODE_COMMAND.finditer(code):
        is_func = match.group(2) is not None
        literal = next(group for group in match.groups()[2:] if group is not None)
        cmd = _unescape_js(literal)
        if is_func:
            arr = _parse_js_string_array(code, match.end())
            if arr:
                cmd = " ".join([shlex.quote(cmd), *(shlex.quote(arg) for arg in arr)])
        found.append(cmd)
    return "\n".join(found) if found else None


def _parse_rule_file(path: str) -> Rule | None:
    with open(path, encoding="utf-8") as handle:
        text = handle.read()
    if not text.startswith("---"):
        return None
    parts = text.split("---", 2)
    if len(parts) < 3:
        return None

    fields: dict[str, str] = {}
    for line in parts[1].split("\n"):
        if not line.strip() or line.lstrip() != line or line.lstrip().startswith("-"):
            continue
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        fields[key.strip()] = value.strip()

    if fields.get("enabled", "true").lower() == "false":
        return None
    pattern = fields.get("pattern")
    name = fields.get("name")
    if not pattern or not name:
        return None

    return Rule(
        name=name,
        target=fields.get("target", "command"),
        action=fields.get("action", "block"),
        pattern=pattern,
        path_pattern=fields.get("path_pattern"),
        message=parts[2].strip(),
        source=path,
        scope=fields.get("scope", "any"),
        host_pattern=fields.get("host_pattern"),
        ignore_single_quoted=fields.get("ignore", "") == "single-quoted",
    )


def _project_root(payload: dict) -> str | None:
    for candidate in (
        os.environ.get("AUTO_DEV_PROJECT_DIR"),
        os.environ.get("CLAUDE_PROJECT_DIR"),
        payload.get("cwd") if isinstance(payload.get("cwd"), str) else None,
        os.getcwd(),
    ):
        if not candidate:
            continue
        if _project_config is not None:
            found = _project_config.find_project_root(candidate)
            if found is not None:
                return str(found)
        current = os.path.abspath(candidate)
        while True:
            if os.path.isdir(os.path.join(current, PROJECT_RULES_SUBPATH)) or os.path.isdir(
                os.path.join(current, LEGACY_PROJECT_RULES_SUBPATH)
            ):
                return current
            parent = os.path.dirname(current)
            if parent == current:
                break
            current = parent
    return None


def load_rules(payload: dict, directories: list[str] | None = None) -> list[Rule]:
    if directories is None:
        root = _project_root(payload)
        if _project_config is not None:
            cfg = _project_config.load_config(root)
            directories = [str(p) for p in _project_config.resolve_guard_rule_dirs(cfg)]
        else:
            directories = [GLOBAL_RULES_DIR]
            if root:
                for sub in (PROJECT_RULES_SUBPATH, LEGACY_PROJECT_RULES_SUBPATH):
                    cand = os.path.join(root, sub)
                    if os.path.isdir(cand):
                        directories.append(cand)

    rules: list[Rule] = []
    seen: set[str] = set()
    for directory in directories:
        for path in sorted(glob.glob(os.path.join(directory, "*.md"))):
            try:
                rule = _parse_rule_file(path)
            except (OSError, UnicodeDecodeError) as exc:
                sys.stderr.write(f"guard: rule file {path} skipped ({type(exc).__name__}: {exc})\n")
                continue
            if rule is None:
                continue
            if rule.name in seen:
                sys.stderr.write(f"guard: rule {rule.name} in {path} skipped (duplicate name)\n")
                continue
            seen.add(rule.name)
            rules.append(rule)
    return rules


def _first_string(source: dict, keys) -> str | None:
    for key in keys:
        value = source.get(key)
        if isinstance(value, str) and value:
            return value
    return None


def _patch_file_changes(patch: str) -> list[tuple[str, list[str]]]:
    """补丁形态：按文件头分组提取每个文件的新增行。"""
    blocks: list[tuple[str, list[str]]] = []
    cur_path: str | None = None
    cur_added: list[str] = []
    cur_always = False

    def _flush() -> None:
        nonlocal cur_path, cur_added, cur_always
        if cur_path is not None and (cur_added or cur_always):
            blocks.append((cur_path, cur_added))
        cur_path = None
        cur_added = []
        cur_always = False

    for line in patch.splitlines():
        if line.startswith("*** Add File: "):
            _flush()
            cur_path = line.partition(": ")[2].strip()
            cur_always = True
            continue
        if line.startswith("*** Update File: "):
            _flush()
            cur_path = line.partition(": ")[2].strip()
            cur_always = False
            continue
        if line.startswith("*** Move to: "):
            new_path = line.partition(": ")[2].strip()
            cur_path = new_path
            cur_always = True
            continue
        if line.startswith(("*** Delete File: ", "*** End Patch")):
            _flush()
            continue
        if line.startswith("*** "):
            continue
        if line.startswith("diff --git "):
            _flush()
            parts = line.split()
            if len(parts) >= 4:
                target = parts[-1].strip()
                if target.startswith("b/"):
                    target = target[2:]
                cur_path = target
            continue
        if line.startswith("Index: "):
            _flush()
            cur_path = line.partition(": ")[2].strip()
            continue
        if line.startswith("+++ "):
            target = line[4:].split("\t", 1)[0].strip()
            if target == "/dev/null":
                _flush()
            else:
                if target.startswith("b/"):
                    target = target[2:]
                cur_path = target
            continue
        if line.startswith("--- "):
            continue
        if cur_path is not None and line.startswith("+"):
            cur_added.append(line[1:])
    _flush()
    return blocks


def _match_views(rule: Rule, views: list[View], project_root: str = "") -> bool:
    regex = _compile(rule.pattern, project_root)
    host_regex = _compile(rule.host_pattern, project_root) if rule.host_pattern else None
    for view in views:
        if rule.scope == "local" and view.scope != "local":
            continue
        if rule.scope == "remote":
            if view.scope != "remote":
                continue
            if host_regex is not None and not (view.host and host_regex.search(view.host)):
                continue
        if regex.search(view.text_nosq if rule.ignore_single_quoted else view.text):
            return True
    return False


def _match_file(rule: Rule, file_path: str | None, texts: list[str], project_root: str = "") -> bool:
    if rule.path_pattern:
        if not file_path or not _compile(rule.path_pattern, project_root).search(file_path):
            return False
    regex = _compile(rule.pattern, project_root)
    return any(regex.search(text) for text in texts)


def _safe_views(command: str) -> list[View]:
    try:
        return command_views(command)
    except Exception as exc:
        sys.stderr.write(f"guard: command split failed, raw text used ({type(exc).__name__}: {exc})\n")
        return [View(command, command, "local", None)]


def evaluate(payload: dict, rules: list[Rule] | None = None) -> list[Rule]:
    tool_name = str(payload.get("tool_name", "")).lower()
    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, dict):
        return []

    if rules is None:
        rules = load_rules(payload)
    project_root = (
        payload.get("project_root")
        if isinstance(payload.get("project_root"), str)
        else _project_root(payload) or (payload.get("cwd") if isinstance(payload.get("cwd"), str) else "")
    ) or ""
    hits: list[Rule] = []

    command = None
    if tool_name in COMMAND_TOOLS:
        command = _first_string(tool_input, COMMAND_FIELDS)
    elif tool_name in CODE_TOOLS:
        code = _first_string(tool_input, ("code",))
        command = run_code_commands(code) if code else None
    if tool_name in COMMAND_TOOLS or tool_name in CODE_TOOLS:
        if command is None:
            return []
        views = _safe_views(command)
        for rule in rules:
            if rule.target != "command":
                continue
            try:
                if _match_views(rule, views, project_root):
                    hits.append(rule)
            except Exception as exc:
                _warn(rule, exc)
        return hits

    if tool_name in FILE_TOOLS:
        file_path = _first_string(tool_input, ("file_path", "path", "notebook_path"))
        texts = [tool_input[key] for key in CONTENT_FIELDS if isinstance(tool_input.get(key), str)]
        edits = tool_input.get("edits")
        if isinstance(edits, list):
            for edit in edits:
                if isinstance(edit, dict):
                    texts.extend(
                        edit[key] for key in CONTENT_FIELDS if isinstance(edit.get(key), str)
                    )
        if not texts:
            return []
        for rule in rules:
            if rule.target != "file":
                continue
            try:
                if _match_file(rule, file_path, texts, project_root):
                    hits.append(rule)
            except Exception as exc:
                _warn(rule, exc)
        return hits

    if tool_name in PATCH_TOOLS:
        patch = _first_string(tool_input, ("patch", "input", "command"))
        if patch is None:
            return []
        file_changes = _patch_file_changes(patch)
        if not file_changes:
            return []
        for rule in rules:
            if rule.target != "file":
                continue
            try:
                if any(
                    _match_file(rule, file_path, ["\n".join(added_lines)], project_root)
                    for file_path, added_lines in file_changes
                ):
                    hits.append(rule)
            except Exception as exc:
                _warn(rule, exc)
        return hits

    return []


def build_response(hits: list[Rule]) -> dict | None:
    blocking = [rule for rule in hits if rule.action == "block"]
    warning = [rule for rule in hits if rule.action != "block"]

    if blocking:
        text = "\n\n".join(f"**[{rule.name}]**\n{rule.message}" for rule in blocking)
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": text,
            },
            "systemMessage": text,
        }
    if warning:
        text = "\n\n".join(f"**[{rule.name}]**\n{rule.message}" for rule in warning)
        return {"systemMessage": text}
    return None


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
        return 0
    if not isinstance(payload, dict):
        return 0
    try:
        response = build_response(evaluate(payload))
    except Exception as exc:
        sys.stderr.write(f"guard: evaluation failed, allowed ({type(exc).__name__}: {exc})\n")
        return 0
    if response is not None:
        json.dump(response, sys.stdout, ensure_ascii=False)
        sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
