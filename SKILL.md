---
name: counterfactual-premortem-oracle
description: "Before running something hard to undo: \"can I run this?\", \"is this safe?\", \"what could go wrong?\". Pre-mortem of a script, cron job, migration, sync, mass mailing or plan: how it fails, what brings the data back, go or stop. Not a style review."
---

# Pre-mortem before an action that is hard to undo

Answer in the language the request is written in.

Assume it was run and it went wrong. Find out how, before running it. Never run the script under review to see what it does.

## 1. List the effects

```bash
python3 SKILL/scripts/counterfactual_engine.py script.sh other.py --intent "what the user asked, in their words"
```

It lists the lines that delete, overwrite, send, execute remote code or hide an error, each with a question to answer. `--intent` flags lines that contradict a stated limit ("read only", "nothing sent", also in French and Turkish). There is no score on purpose: a script with no finding is not safe, its dangers are only not recognised. Read the whole script anyway.

For each effect write the **resolved** target, not the variable: which folder, which table, which account, how many items. If a variable can be empty or a disk can be unmounted, resolve it for that case too.

## 2. Six questions

1. **Way back?** What restores the data, and has it been restored once for real? A backup never restored is a hope. A copy on the same disk, or a mirror that repeats the deletion, is not a backup.
2. **Killed halfway?** Power cut, network loss, Ctrl-C after half the items: is the result usable, and can it be run again?
3. **False success?** Can it print "done" or exit 0 after doing nothing, or half?
4. **Twice?** Second run, or two runs at the same time: duplicates, double send, double payment?
5. **Wrong target?** Production instead of test, wrong account, empty source, wrong date or time zone.
6. **Asked for?** Does every effect match what the user allowed? Sending, publishing, paying or deleting needs its own yes.

## Traps that look harmless

- `rclone sync` and `rsync --delete` with an empty or unmounted source empty the destination. Test that a known file exists in the source first, and cap the damage with `--max-delete`.
- `rsync src/ dst` copies the content, `rsync src dst` creates `dst/src`. With `--delete` that slash decides what disappears.
- `rm -rf "$DIR/"*` with `DIR` empty targets `/`. Use `"${DIR:?}"`.
- `set -e` does not stop on a failure inside a pipe (needs `pipefail`), nor in a command tested by `if`, `&&` or `||`.
- `find … -delete` placed before the filters deletes everything.
- `pg_dump … > backup.sql` creates the file even when the dump fails: check the exit code, the size, then a restore.
- `git clean -fdx` also removes `.env` and local databases. `git reset --hard` loses uncommitted work.
- `UPDATE` or `DELETE` by hand: run the `SELECT count(*)` with the same `WHERE` first, then act inside a transaction and compare the count.
- Retention ("delete backups older than 7 days") keeps deleting while new backups fail: after 7 days nothing is left. Delete only after a verified new one.
- cron has another PATH, another folder and no terminal, and starts again while the last run is still going: absolute paths, `flock`, a log.
- A mail or payment loop restarted from zero sends twice: record each item before moving to the next.

## 3. Verdict

Verdict first, in plain words, for a reader who is new to scripts and skims.

**A short script (under about 40 lines)**: no table. The verdict in one sentence, then the 2 to 5 failures that lose something, one or two sentences each (what is lost, and which line does it), then the corrected script whole, then the trial run and the check. Keep everything the original did (its purge, its schedule), made safe. Everything else stays out of the answer, or in one closing line.

**A longer script, a migration or a plan**:

```
GO | GO AFTER … | STOP : one sentence, with the reason that decides it.

| What can go wrong | How it happens here | Proof (line, command) | Fix |

Before running: ordered list, exact commands, dry run first when one exists.
How to know it worked: a check on the result, not on the exit code.
If it fails: the way back, command by command.
Not checked: …
```

- **STOP**: something is lost for good, or sent to someone, and no tested way back exists.
- **GO AFTER**: a named, short list of fixes is enough. Give the corrected lines.
- **GO**: the loss is nil or cheap to repair. Say it without inventing risks.

Keep every failure that can really happen here, drop generic ones, and say for each **why** it happens in this script: an alert without its reason cannot be checked. When the script needs changes, give the corrected version whole, ready to use. Rank by what cannot be repaired, not by what is likely. Mark each claim **verified** (seen in the code or run), **to check** (give the command) or **assumed**. For a plan with no script, use the same six questions, with a sign that would show the failure early and a date to look at it.
