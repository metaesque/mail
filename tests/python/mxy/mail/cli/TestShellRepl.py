"""Unit tests for mxy.mail.cli.ShellRepl."""

import io
from typing import List
import unittest

from mxy.mail import cli  # ShellRepl


class TestShellRepl(unittest.TestCase):
    """Verify prompt formatting, project context, and REPL dispatch safety."""

    def _assertHas(self, needle: str, buf: str) -> None:
        """Assert needle appears in buf with bounded head preview."""
        self.assertTrue(
            needle in buf,
            f"Missing {needle!r} in {len(buf)}B (head={buf[:120]!r})",
        )

    def test_promptText(self) -> None:
        """Verify promptText switches between bare and project-scoped forms."""
        repl = cli.ShellRepl(lambda argv: 0)
        self.assertEqual(repl.promptText(), "mmail> ")
        scoped = cli.ShellRepl(lambda argv: 0, active_project="hcip")
        self.assertEqual(scoped.promptText(), "mmail[hcip]> ")

    def test_runLine_blank(self) -> None:
        """Verify blank lines and hash comments are ignored cleanly."""
        calls: List[List[str]] = []
        repl = cli.ShellRepl(lambda argv: calls.append(argv) or 0)
        self.assertEqual(repl.runLine(""), (True, 0))
        self.assertEqual(repl.runLine("   "), (True, 0))
        self.assertEqual(repl.runLine("# comment only"), (True, 0))
        self.assertEqual(calls, [])

    def test_runLine_exit(self) -> None:
        """Verify exit, quit, and q terminate the REPL loop."""
        repl = cli.ShellRepl(lambda argv: 0)
        for token in ("exit", "quit", "q"):
            self.assertEqual(repl.runLine(token), (False, 0))

    def test_runLine_help(self) -> None:
        """Verify help, ?, and helpsh route to helpsh."""
        seen: List[List[str]] = []
        repl = cli.ShellRepl(lambda argv: seen.append(argv) or 0)
        for token in ("help", "?", "helpsh"):
            self.assertEqual(repl.runLine(token), (True, 0))
        self.assertEqual(seen, [["helpsh"], ["helpsh"], ["helpsh"]])

    def test_runLine_nested(self) -> None:
        """Verify nested shell or sh invocations are rejected with code 2."""
        seen: List[List[str]] = []
        err = io.StringIO()
        repl = cli.ShellRepl(lambda argv: seen.append(argv) or 0, err=err)
        self.assertEqual(repl.runLine("shell"), (True, 2))
        self.assertEqual(repl.runLine("sh -p hcip"), (True, 2))
        self.assertEqual(seen, [])
        self._assertHas("Already inside mmail shell", err.getvalue())

    def test_runLine_project(self) -> None:
        """Verify project/use commands inspect, set, clear, and guard args."""
        out = io.StringIO()
        err = io.StringIO()
        repl = cli.ShellRepl(lambda argv: 0, out=out, err=err)

        self.assertEqual(repl.runLine("project"), (True, 0))
        self._assertHas("Active project: (none)", out.getvalue())

        self.assertEqual(repl.runLine("use hcip"), (True, 0))
        self.assertEqual(repl.active_project, "hcip")

        self.assertEqual(repl.runLine("project clear"), (True, 0))
        self.assertIsNone(repl.active_project)

        self.assertEqual(repl.runLine("project a b"), (True, 2))
        self._assertHas("Usage: project", err.getvalue())

    def test_runLine_inject(self) -> None:
        """Verify active project auto-injects on categorized commands only."""
        seen: List[List[str]] = []
        repl = cli.ShellRepl(
            lambda argv: seen.append(argv) or 0, active_project="hcip"
        )
        self.assertEqual(repl.runLine("in st"), (True, 0))
        self.assertEqual(repl.runLine("inbox sync -p hays75"), (True, 0))
        self.assertEqual(repl.runLine("inbox --help"), (True, 0))
        self.assertEqual(repl.runLine("hcip status"), (True, 0))
        self.assertEqual(
            seen,
            [
                ["in", "st", "-p", "hcip"],
                ["inbox", "sync", "-p", "hays75"],
                ["inbox", "--help"],
                ["hcip", "status"],
            ],
        )

    def test_runLine_syntax(self) -> None:
        """Verify malformed quotes report shlex ValueError with exit code 2."""
        err = io.StringIO()
        repl = cli.ShellRepl(lambda argv: 0, err=err)
        self.assertEqual(repl.runLine('calls log "unterminated'), (True, 2))
        self._assertHas("Parse error:", err.getvalue())

    def test_runLine_sysexit(self) -> None:
        """Verify SystemExit and KeyboardInterrupt inside dispatch are caught."""
        err = io.StringIO()

        def _dispatch(argv: List[str]) -> int:
            if argv[0] == "exit2":
                raise SystemExit(2)
            if argv[0] == "exit0":
                raise SystemExit(None)
            raise KeyboardInterrupt()

        repl = cli.ShellRepl(_dispatch, err=err)
        self.assertEqual(repl.runLine("exit2"), (True, 2))
        self.assertEqual(repl.runLine("exit0"), (True, 0))
        self.assertEqual(repl.runLine("ctrlc"), (True, 130))
        self._assertHas("Interrupted.", err.getvalue())

    def test_run_loop(self) -> None:
        """Verify run processes scripted inputs, prompts, and EOF cleanly."""
        seen: List[List[str]] = []
        prompts: List[str] = []
        lines = iter(["project hcip", "inbox status", "quit"])
        out = io.StringIO()

        def _fakeInput(prompt: str) -> str:
            prompts.append(prompt)
            return next(lines)

        repl = cli.ShellRepl(
            lambda argv: seen.append(argv) or 0,
            input_fn=_fakeInput,
            out=out,
        )
        self.assertEqual(repl.run(), 0)
        self.assertEqual(prompts, ["mmail> ", "mmail[hcip]> ", "mmail[hcip]> "])
        self.assertEqual(seen, [["inbox", "status", "-p", "hcip"]])

    def test_run_interrupt(self) -> None:
        """Verify run survives KeyboardInterrupt and exits on EOFError."""
        events = iter([KeyboardInterrupt(), EOFError()])
        out = io.StringIO()

        def _fakeInput(_prompt: str) -> str:
            ev = next(events)
            raise ev

        repl = cli.ShellRepl(lambda argv: 0, input_fn=_fakeInput, out=out)
        self.assertEqual(repl.run(), 130)


if __name__ == "__main__":
    unittest.main()
