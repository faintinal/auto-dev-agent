#!/usr/bin/env python3
"""Rule-file snapshot for harness slimming.

save OUT PATH...            record bytes, label counts and headings of every .md under PATH
diff BEFORE PATH...         compare current state with BEFORE; exit 1 if a [红线] count drops or a heading disappears
refs PATH... --scripts DIR  list headings whose text appears in any non-.md file under DIR (script-dependent, keep verbatim)
"""
import json
import pathlib
import re
import sys

LABELS = ("[红线]", "[事实]", "[方法]")
MIN_HEADING_CHARS = 4


def md_files(paths):
    out = []
    for p in paths:
        path = pathlib.Path(p).expanduser()
        if path.is_dir():
            out.extend(sorted(f for f in path.rglob("*.md") if ".git" not in f.parts))
        elif path.is_file():
            out.append(path)
        else:
            sys.exit(f"not found: {p}")
    return out


def scan(file):
    text = file.read_text(encoding="utf-8")
    headings, fenced = [], False
    for line in text.split("\n"):
        if line.lstrip().startswith("```"):
            fenced = not fenced
            continue
        if not fenced and re.match(r"#{1,6}\s", line):
            headings.append(line.lstrip("#").strip())
    return {
        "bytes": len(text.encode("utf-8")),
        "labels": {k: text.count(k) for k in LABELS},
        "headings": headings,
    }


def collect(paths):
    return {str(f.resolve()): scan(f) for f in md_files(paths)}


def cmd_save(out, paths):
    data = collect(paths)
    pathlib.Path(out).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    total = sum(v["bytes"] for v in data.values())
    print(f"saved {len(data)} files, {total} bytes -> {out}")


def cmd_diff(before_path, paths):
    before = json.loads(pathlib.Path(before_path).read_text(encoding="utf-8"))
    now = collect(paths)
    failed = False
    for name in sorted(set(before) | set(now)):
        b, n = before.get(name), now.get(name)
        if b is None:
            print(f"NEW      {name}")
            continue
        if n is None:
            print(f"GONE     {name}  (was {b['bytes']} bytes, {b['labels']['[红线]']} red lines)")
            failed = failed or b["labels"]["[红线]"] > 0
            continue
        notes = []
        for k in LABELS:
            if b["labels"][k] != n["labels"][k]:
                notes.append(f"{k} {b['labels'][k]}->{n['labels'][k]}")
        if n["labels"]["[红线]"] < b["labels"]["[红线]"]:
            failed = True
        lost = [h for h in b["headings"] if h not in n["headings"]]
        if lost:
            failed = True
            notes.append("lost headings: " + " | ".join(lost))
        if b["bytes"] != n["bytes"] or notes:
            status = "FAIL" if (lost or n["labels"]["[红线]"] < b["labels"]["[红线]"]) else "ok"
            print(f"{status:<8} {name}  {b['bytes']}->{n['bytes']}  " + "; ".join(notes))
    tb = sum(v["bytes"] for v in before.values())
    tn = sum(v["bytes"] for v in now.values())
    lb = sum(sum(v["labels"].values()) for v in before.values())
    ln = sum(sum(v["labels"].values()) for v in now.values())
    pct = (tb - tn) * 100 / tb if tb else 0
    print(f"TOTAL    bytes {tb}->{tn} (-{pct:.0f}%), labeled entries {lb}->{ln}")
    sys.exit(1 if failed else 0)


def cmd_refs(paths, script_dirs):
    corpus = []
    for d in script_dirs:
        root = pathlib.Path(d).expanduser()
        files = [root] if root.is_file() else [
            f for f in root.rglob("*") if f.is_file() and f.suffix != ".md" and ".git" not in f.parts
        ]
        for f in files:
            try:
                corpus.append((f, f.read_text(encoding="utf-8")))
            except (UnicodeDecodeError, OSError):
                continue
    for name, info in collect(paths).items():
        for h in info["headings"]:
            key = re.sub(r"^[\d.]+\s*", "", h)
            if len(key) < MIN_HEADING_CHARS:
                continue
            hits = [str(f) for f, text in corpus if key in text]
            if hits:
                print(f"{name} :: {h}\n    <- " + "\n    <- ".join(hits))


def main(argv):
    if len(argv) < 2:
        sys.exit(__doc__)
    cmd, rest = argv[1], argv[2:]
    if cmd == "save" and len(rest) >= 2:
        cmd_save(rest[0], rest[1:])
    elif cmd == "diff" and len(rest) >= 2:
        cmd_diff(rest[0], rest[1:])
    elif cmd == "refs" and "--scripts" in rest:
        i = rest.index("--scripts")
        cmd_refs(rest[:i], rest[i + 1:])
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv)
