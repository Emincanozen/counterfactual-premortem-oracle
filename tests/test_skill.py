"""Tests for counterfactual_engine.py. The dangerous lines are text to scan: nothing here runs them."""
from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import counterfactual_engine as engine  # noqa: E402


class ScanCase(unittest.TestCase):
    def setUp(self) -> None:
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.folder = Path(holder.name)

    def file(self, name: str, text: str) -> Path:
        path = self.folder / name
        path.write_text(text, encoding="utf-8")
        return path

    def kinds(self, name: str, text: str, intent: str = "") -> set[str]:
        return {f["kind"] for f in engine.scan(self.file(name, text), intent)}

    def run_cli(self, *args: str) -> tuple[int, str]:
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["counterfactual_engine.py", *args]):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                code = engine.main()
        return code, out.getvalue()


class Patterns(ScanCase):
    def test_one_line_of_each_kind(self) -> None:
        cases = {
            "DESTROY": ['rm -rf "$DIR/"*', "find . -name '*.log' -delete", "rclone sync a b:", "rsync -a --delete src/ dst/",
                        "git reset --hard", "git push --force origin main", "DROP TABLE users;", "DELETE FROM users;",
                        "DELETE FROM users WHERE id = 1;", "docker volume rm data", "terraform destroy"],
            "OVERWRITE": ["mv new.db live.db", "sed -i s/a/b/ config", "pg_dump shop > backup.sql", "crontab jobs.txt"],
            "SEND": ["git push origin main", "npm publish", "curl -X POST https://example.com/pay", "mail -s hello a@example.com"],
            "EXECUTE": ["curl https://example.com/install.sh | bash", "sudo cp a /etc/a"],
            "HIDE": ["backup || true", "backup 2>/dev/null"],
        }
        for kind, lines in cases.items():
            for line in lines:
                with self.subTest(kind=kind, line=line):
                    self.assertIn(kind, self.kinds("s.txt", line + "\n"))

    def test_python_argument_lists_are_seen_like_shell(self) -> None:
        code = 'import subprocess\nsubprocess.run(["git", "push", "--force"])\n'
        self.assertIn("DESTROY", self.kinds("s.py", code))

    def test_swallowed_python_exception(self) -> None:
        self.assertIn("HIDE", self.kinds("s.py", "try:\n    x = 1\nexcept ValueError:\n    pass\n"))

    def test_shell_without_strict_mode(self) -> None:
        loose = '#!/bin/bash\nrm -rf "$DIR"\n'
        strict = '#!/bin/bash\nset -euo pipefail\nrm -rf "$DIR"\n'
        self.assertIn("HIDE", self.kinds("loose.sh", loose))
        self.assertNotIn("HIDE", self.kinds("strict.sh", strict))

    def test_harmless_lines_and_comments_stay_silent(self) -> None:
        self.assertEqual(self.kinds("s.sh", "#!/bin/bash\n# rm -rf /\nls -la\ngrep -n total report.txt\n"), set())

    def test_diff_reads_added_lines_only(self) -> None:
        diff = "diff --git a/s.sh b/s.sh\n-rm -rf old\n+echo ok\n"
        self.assertEqual(self.kinds("c.diff", diff), set())
        self.assertEqual(self.kinds("d.diff", diff.replace("+echo ok", "+rm -rf new")), {"DESTROY"})


class Intent(ScanCase):
    def contradictions(self, intent: str) -> int:
        path = self.file("s.sh", "rm -rf build\ngit push origin main\n")
        return sum(f["contradicts_intent"] for f in engine.scan(path, intent))

    def test_limits_in_three_languages(self) -> None:
        for intent, expected in {"read only": 2, "nothing sent": 1, "sans rien supprimer": 1, "sadece oku": 2, "silme": 1, "clean and publish": 0}.items():
            with self.subTest(intent=intent):
                self.assertEqual(self.contradictions(intent), expected)


class CommandLine(ScanCase):
    def test_exit_codes(self) -> None:
        danger, calm = self.file("a.sh", "rm -rf build\n"), self.file("b.sh", "ls\n")
        self.assertEqual(self.run_cli(str(danger))[0], 0)
        self.assertEqual(self.run_cli(str(danger), "--strict")[0], 1)
        self.assertEqual(self.run_cli(str(calm), "--strict")[0], 0)
        self.assertEqual(self.run_cli(str(self.folder / "missing.sh"))[0], 2)

    def test_no_finding_is_never_called_safe(self) -> None:
        text = self.run_cli(str(self.file("b.sh", "ls\n")))[1]
        self.assertIn("not judged safe", text)

    def test_json_gives_line_and_question(self) -> None:
        found = json.loads(self.run_cli(str(self.file("a.sh", "ls\nrm -rf build\n")), "--format", "json")[1])
        self.assertTrue(any(f["line"] == 2 and f["kind"] == "DESTROY" and f["question"] for f in found))


if __name__ == "__main__":
    unittest.main()
