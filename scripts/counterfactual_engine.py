#!/usr/bin/env python3
"""List the lines of a script, diff or plan that can destroy, overwrite, send or hide something.

  counterfactual_engine.py FILE [FILE...] [--intent "read only, nothing sent"] [--format json] [--strict]

It gives NO safety score: it only knows the patterns below. Zero findings means "nothing
recognised", never "safe". Each finding comes with the question to answer before running.
--strict exits 1 when at least one finding is irreversible or contradicts --intent.
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path

# kind, regex, question. Lines are tested raw AND flattened (quotes, commas, brackets removed),
# so subprocess.run(["git", "push", "--force"]) is seen like the shell command.
RULES = [
    ("DESTROY", r"\brm\s+(?:-\S+\s+)*-\w*[rf]", "What does each variable expand to if it is empty or unset? List the exact targets first."),
    ("DESTROY", r"\bfind\b.*\s-delete\b|\bfind\b.*-exec\s+rm\b", "Run the same find without -delete: is the list exactly the expected one?"),
    ("DESTROY", r"\bshutil\.rmtree\b|\bos\.(?:remove|unlink|rmdir)\b|\.unlink\(|\.rmdir\(|\bfs\.(?:rm|rmSync|unlink|unlinkSync|rmdir|rmdirSync)\b|\brimraf\b|\bRemove-Item\b", "Is the path resolved and checked to sit inside the intended folder?"),
    ("DESTROY", r"\b(?:rsync|robocopy)\b.*(?:--delete|/MIR)", "If the source is empty or its disk is not mounted, the destination is emptied. Is the source checked first?"),
    ("DESTROY", r"\brclone\s+(?:sync|move|delete|purge|cleanup)\b", "sync deletes on the destination whatever is missing in the source. Has --dry-run been read? Would copy be enough?"),
    ("DESTROY", r"\bgit\s+(?:reset\s+--hard|clean\s+-\w*[fdx]|checkout\s+--\s|restore\s|stash\s+(?:drop|clear)|branch\s+-D|filter-(?:repo|branch))", "Uncommitted or ignored files (.env, local data) are lost here. Is git status clean, and what is ignored?"),
    ("DESTROY", r"\bgit\s+push\b.*(?:--force\b|\s-f\b|\+\w+:|--mirror|--delete)", "Which commits on the remote disappear? Read the remote log first."),
    ("DESTROY", r"\b(?:DROP|TRUNCATE)\s+(?:TABLE|DATABASE|SCHEMA|COLUMN|INDEX)\b|\bDROP\s+COLUMN\b", "Has a dump been restored somewhere else, not only created?"),
    ("DESTROY", r"\bDELETE\s+FROM\b(?!.*\bWHERE\b)|\bUPDATE\s+\S+\s+SET\b(?!.*\bWHERE\b)", "No WHERE on this line: every row is touched. How many rows does the matching SELECT COUNT return?"),
    ("DESTROY", r"\bDELETE\s+FROM\b.*\bWHERE\b|\bUPDATE\s+\S+\s+SET\b.*\bWHERE\b|\.delete_many\(|\.deleteMany\(", "How many rows does the matching SELECT COUNT return, and is it in a transaction?"),
    ("DESTROY", r"\bdd\s+.*\bof=|\bmkfs|\bwipefs\b|\bparted\b|\bfdisk\b|\bdiskutil\s+erase|\bFormat-Volume\b", "Device names change between boots. Is the target identified by serial number or UUID?"),
    ("DESTROY", r"\bdocker\s+(?:system|volume|image|container)\s+prune\b|\bdocker\s+compose\s+down\b.*(?:\s-v\b|--volumes)|\bdocker\s+volume\s+rm\b", "Which named volumes hold data (databases)?"),
    ("DESTROY", r"\b(?:terraform|tofu)\s+(?:destroy|apply)\b|\bkubectl\s+delete\b|\bgcloud\b.*\bdelete\b|\baws\s+s3\s+(?:rm|sync\b.*--delete)", "Which live resources does the plan output list?"),
    ("DESTROY", r"\bprisma\s+(?:migrate\s+reset|db\s+push)|\bsupabase\s+db\s+reset|\bmanage\.py\s+flush\b", "Which database does the current .env point to?"),
    ("OVERWRITE", r"\b(?:mv|cp)\s+(?!.*(?:\s-n\b|--no-clobber|--backup|\s-i\b))\S+\s+\S+|\bshutil\.(?:move|copy\w*)\b|\bos\.(?:rename|replace)\b|\bfs\.(?:rename|copyFile)\w*\b", "What if the destination already exists?"),
    ("OVERWRITE", r"\bsed\s+(?:-\w+\s+)*-i|\bperl\s+-\w*i|\btee\s+(?!-a)\S|\.write_text\(|\.write_bytes\(|\bopen\([^)]*['\"]w[bt+]*['\"]|\bwriteFile(?:Sync)?\(|(?<![>\d&=-])>\s*(?!/dev/null|&|>)[\"'$~./\w]\S*\s*$", "A crash halfway leaves a truncated file. Is it written to a temporary file, then renamed?"),
    ("OVERWRITE", r"\bcrontab\s+(?!-[le])\S", "This replaces the whole crontab. Was crontab -l saved?"),
    ("SEND", r"\bgit\s+push\b|\bgh\s+(?:repo|pr|release|gist|issue)\s+(?:create|edit|delete|merge)\b|\b(?:npm|pnpm|yarn|cargo|gem)\s+publish\b|\btwine\s+upload\b|\bvercel\b.*--prod|\beas\s+(?:submit|update)\b", "Public or visible to others once sent. Is there an explicit yes for this exact action?"),
    ("SEND", r"\bsmtplib\b|\.send_message\(|\bsendMail\(|\bsendmail\b|\bmail\s+-s\b|messages\(\)\.send|api\.telegram\.org|hooks\.slack\.com", "Who receives it, how many, and what happens if the script runs twice?"),
    ("SEND", r"\bcurl\b.*(?:-X\s*(?:POST|PUT|PATCH|DELETE)|\s-d\s|--data|\s-F\s)|\brequests\.(?:post|put|patch|delete)\(|\bhttpx\.(?:post|put|patch|delete)\(|\baxios\.(?:post|put|patch|delete)\(|method:?\s+(?:POST|PUT|PATCH|DELETE)\b", "Is it production or a test endpoint? What does a retry create twice?"),
    ("SEND", r"\bstripe\.\w+\.create|\bpaymentIntents\.create|\bcharges\.create|\brefunds?\.create", "Live or test key? Is there an idempotency key?"),
    ("EXECUTE", r"\bcurl\b.*\|\s*(?:sudo\s+)?(?:ba|z)?sh\b|\bwget\b.*\|\s*(?:sudo\s+)?(?:ba|z)?sh\b|\beval\s*\(|(?<![\w.])exec\s*\(|\bshell=True\b|\bInvoke-Expression\b|\biex\b", "Who controls the text that gets executed?"),
    ("EXECUTE", r"\bsudo\b|\bchmod\s+(?:-R\s+)?[0-7]*777\b|\bchown\s+-R\b", "Does it need these rights, and on which exact path?"),
    ("HIDE", r"\|\|\s*true\b|2>\s*/dev/null|\bset\s+\+e\b|-ErrorAction\s+SilentlyContinue|\bcatch\s*(?:\([^)]*\))?\s*\{\s*\}|\bexcept[^:]*:\s*pass\b", "The failure is hidden: how will anyone know it did not work?"),
]
RULES = [(kind, re.compile(rx, re.I), question) for kind, rx, question in RULES]
IRREVERSIBLE = {"DESTROY", "SEND"}
INTENTS = [
    (re.compile(r"read[- ]?only|no (?:write|edit|change)|lecture seule|ne (?:rien )?modifi|rien (?:changer|modifier)|sadece oku|de[gğ]i[sş]tirme", re.I), {"DESTROY", "OVERWRITE", "SEND"}),
    (re.compile(r"local only|offline|don'?t push|no (?:network|push|send)|nothing sent|rien (?:envoyer|publier)|ne (?:rien )?(?:pousse|publie|envoie)|hors ligne|g[oö]nderme|yay[iı]nlama|push(?:lama|'?lama)", re.I), {"SEND"}),
    (re.compile(r"no delet|don'?t delete|nothing deleted|(?:rien|ne) (?:rien )?supprim|silme\b", re.I), {"DESTROY"}),
]
COMMENT = re.compile(r"^\s*(?:#(?!!)|//|--\s|\*|<!--|REM\b)", re.I)


def flatten(line: str) -> str:
    return re.sub(r"[\"'`\[\](),]+", " ", line)


def scan(path: Path, intent: str) -> list[dict]:
    source = path.read_text(encoding="utf-8", errors="replace")
    is_diff = path.suffix in {".diff", ".patch"} or source.startswith("diff --git")
    lines = source.splitlines()
    found: list[dict] = []

    def add(kind: str, number: int, text: str, question: str) -> None:
        if not any(f["line"] == number and f["kind"] == kind for f in found):
            found.append({"file": str(path), "line": number, "kind": kind, "code": text.strip()[:120], "question": question})

    for number, line in enumerate(lines, 1):
        if is_diff and not line.startswith("+"):
            continue
        text = line[1:] if is_diff else line
        if COMMENT.match(text) and path.suffix not in {".md", ".txt"}:
            continue
        for kind, regex, question in RULES:
            if regex.search(text) or regex.search(flatten(text)):
                add(kind, number, text, question)

    if path.suffix == ".py" and not is_diff:
        try:
            for node in ast.walk(ast.parse(source)):
                if isinstance(node, ast.ExceptHandler) and all(isinstance(b, (ast.Pass, ast.Continue)) for b in node.body):
                    add("HIDE", node.lineno, lines[node.lineno - 1], "The failure is hidden: how will anyone know it did not work?")
        except SyntaxError as exc:
            add("HIDE", exc.lineno or 1, lines[(exc.lineno or 1) - 1] if lines else "", f"Python syntax error: {exc.msg}. It cannot run.")
    is_shell = path.suffix in {".sh", ".bash", ".zsh"} or re.match(r"#!.*\b(?:ba|z)?sh\b", source)
    if is_shell and not is_diff and any(f["kind"] in {"DESTROY", "OVERWRITE", "SEND"} for f in found):
        strict = " ".join(re.findall(r"^\s*set\s+-.*$|^#!.*\s-\w+", source, re.M))
        lacks = [name for name, rx in (("-e", r"-\w*e"), ("-u", r"-\w*u"), ("pipefail", r"pipefail")) if not re.search(rx, strict)]
        if lacks:
            add("HIDE", 1, lines[0], f"No 'set {' '.join(lacks)}': the script goes on after a failed command or with an empty variable.")

    forbidden = set().union(*(kinds for regex, kinds in INTENTS if regex.search(intent))) if intent else set()
    for item in found:
        item["contradicts_intent"] = item["kind"] in forbidden
    return sorted(found, key=lambda f: f["line"])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("target", nargs="+")
    parser.add_argument("--intent", default="", help="what the user allowed, in their words (en, fr or tr)")
    parser.add_argument("--format", choices=["markdown", "json"], default="markdown")
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()
    paths = [Path(t) for t in args.target]
    missing = [str(p) for p in paths if not p.is_file()]
    if missing:
        print(f"error: not a file: {', '.join(missing)}", file=sys.stderr)
        return 2
    found = [item for p in paths for item in scan(p, args.intent)]
    if args.format == "json":
        print(json.dumps(found, indent=2, ensure_ascii=False))
    else:
        for item in found:
            flag = "  <-- CONTRADICTS THE REQUEST" if item["contradicts_intent"] else ""
            print(f"{item['file']}:{item['line']} [{item['kind']}]{flag}\n    {item['code']}\n    ? {item['question']}")
        if args.intent and not any(regex.search(args.intent) for regex, _ in INTENTS):
            print("note: --intent matched no known limit (read only, nothing sent, nothing deleted). Compare it by hand.")
        print(f"\n{len(found)} line(s) to clear up. Unlisted lines were not judged safe, only not recognised: read the whole file.")
    return 1 if args.strict and any(f["kind"] in IRREVERSIBLE or f["contradicts_intent"] for f in found) else 0


if __name__ == "__main__":
    raise SystemExit(main())
