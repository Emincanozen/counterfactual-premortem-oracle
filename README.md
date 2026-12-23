# Counterfactual Pre-Mortem Oracle

[![CI](https://github.com/Emincanozen/counterfactual-premortem-oracle/actions/workflows/ci.yml/badge.svg)](https://github.com/Emincanozen/counterfactual-premortem-oracle/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

**Assume you ran it and it went wrong. How?** An agent skill, and a small script that also works alone, for the moment before you run something that is hard to undo: a cleanup script, a cron job, a migration, a sync, a mass mailing.

The script lists the lines that delete, overwrite, send, execute remote code or hide an error, each with the question to answer first. It only reads the file, never runs it, and needs Python 3.10 or later and no package.

## Example

```bash
#!/bin/bash
BACKUP=/mnt/disk/backup
rsync -a --delete ~/photos/ $BACKUP/photos/
find $BACKUP -mtime +7 -delete
rm -rf "$TMP_DIR/"*
curl -X POST https://example.com/done 2>/dev/null
```

```console
$ python3 scripts/counterfactual_engine.py cleanup.sh --intent "nothing deleted"
cleanup.sh:1 [HIDE]
    #!/bin/bash
    ? No 'set -e -u pipefail': the script goes on after a failed command or with an empty variable.
cleanup.sh:3 [DESTROY]  <-- CONTRADICTS THE REQUEST
    rsync -a --delete ~/photos/ $BACKUP/photos/
    ? If the source is empty or its disk is not mounted, the destination is emptied. Is the source checked first?
cleanup.sh:4 [DESTROY]  <-- CONTRADICTS THE REQUEST
    find $BACKUP -mtime +7 -delete
    ? Run the same find without -delete: is the list exactly the expected one?
cleanup.sh:5 [DESTROY]  <-- CONTRADICTS THE REQUEST
    rm -rf "$TMP_DIR/"*
    ? What does each variable expand to if it is empty or unset? List the exact targets first.
cleanup.sh:6 [SEND]
    curl -X POST https://example.com/done 2>/dev/null
    ? Is it production or a test endpoint? What does a retry create twice?
cleanup.sh:6 [HIDE]
    curl -X POST https://example.com/done 2>/dev/null
    ? The failure is hidden: how will anyone know it did not work?

6 line(s) to clear up. Unlisted lines were not judged safe, only not recognised: read the whole file.
```

## There is no safety score, on purpose

The first version gave a score out of 100. It gave 100 and `SAFE_TO_PROCEED` to a Python file running `subprocess.run(["rm", "-rf", "/data"], timeout=60)`, because the call had a timeout. A tool that knows a list of patterns cannot say that a script is safe, only that it recognised nothing, so it now says exactly that. **If you used the old score or the old JSON fields in a pipeline, they are gone.** `--strict` now returns 1 when a line destroys or sends something, or contradicts `--intent`.

## Install the skill

```bash
npx skills add Emincanozen/counterfactual-premortem-oracle
```

Or clone it into the skills folder of your agent, for example `~/.claude/skills/counterfactual-premortem-oracle` (Claude Code) or `~/.agents/skills/counterfactual-premortem-oracle` (Codex). [`SKILL.md`](SKILL.md) holds the part a script cannot do: six questions about the way back, a stop halfway, a false success, a second run, the wrong target and what was really asked, then a clear go or stop.

## Use the script alone

```bash
python3 scripts/counterfactual_engine.py FILE [FILE...] [--intent "read only, nothing sent"] [--format json] [--strict]
```

It reads scripts, SQL, plans in Markdown and diffs (added lines only). `--intent` recognises limits written in English, French or Turkish.

## Limits

- It knows 24 patterns. A dangerous line written another way is not listed.
- It does not follow variables, functions or other files.
- It is a reading aid, not a sandbox and not a permission.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

The dangerous lines in the tests are text to scan. Nothing runs them.

## License

[MIT](LICENSE)
