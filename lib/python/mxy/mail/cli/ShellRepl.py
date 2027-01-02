"""Interactive REPL shell for the categorized mmail CLI."""

import shlex
import sys
from typing import Callable, FrozenSet, List, Optional, Sequence, TextIO, Tuple


class ShellRepl:
    """Runs an interactive mmail shell with optional active project context."""

    EXIT_TOKENS: FrozenSet[str] = frozenset({"exit", "quit", "q"})
    HELP_TOKENS: FrozenSet[str] = frozenset({"help", "?", "helpsh"})
    SHELL_TOKENS: FrozenSet[str] = frozenset({"shell", "sh"})
    PROJECT_TOKENS: FrozenSet[str] = frozenset({"project", "use"})
    CLEAR_TOKENS: FrozenSet[str] = frozenset({"clear", "none", "unset", "-"})
    PROJECT_FLAGS: FrozenSet[str] = frozenset({"-p", "--project"})
    HELP_FLAGS: FrozenSet[str] = frozenset({"-h", "--help"})
    DEFAULT_CATEGORIES: FrozenSet[str] = frozenset({
        "inbox", "in",
        "outreach", "out",
        "calls", "cal",
        "corpus", "co",
        "security", "sec",
    })

    def __init__(
        self,
        dispatch_fn: Callable[[List[str]], int],
        active_project: Optional[str] = None,
        input_fn: Optional[Callable[[str], str]] = None,
        out: Optional[TextIO] = None,
        err: Optional[TextIO] = None,
        category_tokens: Optional[Sequence[str]] = None,
    ) -> None:
        """Bind dispatcher callback, optional active project, and I/O seams."""
        self._dispatch_fn = dispatch_fn
        cleaned = (active_project or "").strip()
        self.active_project: Optional[str] = cleaned or None
        self._input_fn = input_fn if input_fn is not None else input
        self._out = out if out is not None else sys.stdout
        self._err = err if err is not None else sys.stderr
        self._categories: FrozenSet[str] = (
            frozenset(tok.lower() for tok in category_tokens)
            if category_tokens is not None
            else self.DEFAULT_CATEGORIES
        )

    def promptText(self) -> str:
        """Return interactive prompt reflecting any active project slug."""
        if self.active_project:
            return f"mmail[{self.active_project}]> "
        return "mmail> "

    @classmethod
    def _hasProjectFlag(cls, tokens: Sequence[str]) -> bool:
        """Return True when tokens already specify -p or --project."""
        for tok in tokens:
            if tok in cls.PROJECT_FLAGS or tok.startswith("--project="):
                return True
        return False

    def _injectProject(self, tokens: List[str]) -> List[str]:
        """Append -p <active_project> to categorized commands missing it."""
        if not self.active_project or not tokens:
            return list(tokens)
        if tokens[0].lower() not in self._categories:
            return list(tokens)
        if self._hasProjectFlag(tokens):
            return list(tokens)
        if any(tok in self.HELP_FLAGS for tok in tokens):
            return list(tokens)
        return [*tokens, "-p", self.active_project]

    def _handleProjectCmd(self, tokens: List[str]) -> int:
        """Show, set, or clear the active REPL project context."""
        if len(tokens) == 1:
            current = self.active_project or "(none)"
            self._out.write(f"Active project: {current}\n")
            return 0
        if len(tokens) > 2:
            self._err.write("Usage: project [<slug>|clear]\n")
            return 2
        target = tokens[1].strip()
        if target.lower() in self.CLEAR_TOKENS:
            self.active_project = None
            self._out.write("Cleared active project.\n")
            return 0
        self.active_project = target
        self._out.write(f"Active project set to '{target}'.\n")
        return 0

    def _callDispatch(self, argv: List[str]) -> int:
        """Invoke dispatch_fn while converting SystemExit and interrupts."""
        try:
            rc = self._dispatch_fn(argv)
            return int(rc) if isinstance(rc, int) else 0
        except SystemExit as exc:
            if exc.code is None:
                return 0
            if isinstance(exc.code, int):
                return exc.code
            self._err.write(f"{exc.code}\n")
            return 1
        except KeyboardInterrupt:
            self._err.write("\nInterrupted.\n")
            return 130

    def runLine(self, raw_line: str) -> Tuple[bool, int]:
        """Parse and execute one REPL line, returning (continue, exit_code)."""
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            return True, 0
        try:
            tokens = shlex.split(stripped, comments=True)
        except ValueError as exc:
            self._err.write(f"Parse error: {exc}\n")
            return True, 2
        if not tokens:
            return True, 0
        head = tokens[0].lower()
        if head in self.EXIT_TOKENS and len(tokens) == 1:
            return False, 0
        if head in self.HELP_TOKENS and len(tokens) == 1:
            return True, self._callDispatch(["helpsh"])
        if head in self.SHELL_TOKENS:
            self._err.write(
                "Already inside mmail shell; type 'exit' or 'quit' to leave.\n"
            )
            return True, 2
        if head in self.PROJECT_TOKENS:
            return True, self._handleProjectCmd(tokens)
        return True, self._callDispatch(self._injectProject(tokens))

    def run(self) -> int:
        """Run interactive input loop until exit, quit, or EOF."""
        last_rc = 0
        while True:
            try:
                line = self._input_fn(self.promptText())
            except EOFError:
                self._out.write("\n")
                break
            except KeyboardInterrupt:
                self._out.write("\n")
                last_rc = 130
                continue
            keep_going, last_rc = self.runLine(line)
            if not keep_going:
                break
        return last_rc
