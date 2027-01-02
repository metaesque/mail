"""Unit tests for mxy.mail.cli.Router."""

import io
import json
from pathlib import Path
import tempfile
from typing import List, Optional
import unittest

from mxy.mail import cli  # Router
from mxy.mail import core  # Paths


def _seedProject(root: Path, slug: str = "demo") -> None:
    """Seed minimal project config files inside TemporaryDirectory."""
    paths = core.Paths(projects_root=root, domain_project=slug)
    paths.ensureDirs()
    paths.configPath.write_text(
        json.dumps({"project_slug": slug, "gmail_user": "a@example.com"}),
        encoding="utf-8",
    )
    paths.templatePath.write_text("Hello {greeting}\n", encoding="utf-8")
    paths.vendorsJsonPath.write_text("[]", encoding="utf-8")


class _StubDispatcher:
    """Captures in-process Dispatcher.run calls during Router tests."""

    def __init__(
        self, calls: List[List[str]], exit_code: Optional[int] = None
    ) -> None:
        """Record dispatched argv lists and optional SystemExit code."""
        self._calls = calls
        self._exit_code = exit_code

    def run(self, argv: List[str]) -> None:
        """Record argv and optionally raise SystemExit."""
        self._calls.append(list(argv))
        if self._exit_code is not None:
            raise SystemExit(self._exit_code)


class TestRouter(unittest.TestCase):
    """Verify dnd-style help, categorized routing, REPL, and legacy pass."""

    def _assertHas(self, needle: str, buf: str) -> None:
        """Assert needle appears in buf with bounded head preview."""
        self.assertTrue(
            needle in buf,
            f"Missing {needle!r} in {len(buf)}B (head={buf[:120]!r})",
        )

    def test_categoryTokens(self) -> None:
        """Verify categoryTokens returns all 5 categories and aliases."""
        tokens = cli.Router.categoryTokens()
        for expected in (
            "inbox", "in", "outreach", "out", "calls", "cal",
            "corpus", "co", "security", "sec",
        ):
            self.assertIn(expected, tokens)

    def test_resolveCategory(self) -> None:
        """Verify resolveCategory matches canonical names and aliases."""
        self.assertEqual(cli.Router.resolveCategory("in")["name"], "inbox")
        self.assertEqual(cli.Router.resolveCategory("OUT")["name"], "outreach")
        self.assertEqual(cli.Router.resolveCategory("cal")["name"], "calls")
        self.assertEqual(cli.Router.resolveCategory("co")["name"], "corpus")
        self.assertEqual(cli.Router.resolveCategory("sec")["name"], "security")
        self.assertIsNone(cli.Router.resolveCategory("unknown"))

    def test_resolveSubcommand(self) -> None:
        """Verify resolveSubcommand maps aliases to legacy verbs across all 18."""
        cases = (
            ("inbox", "st", "status"),
            ("in", "sy", "sync"),
            ("in", "s", "show"),
            ("inbox", "ack", "ack"),
            ("in", "w", "watch"),
            ("outreach", "pr", "preview"),
            ("out", "sg", "stage"),
            ("out", "dr", "draft"),
            ("out", "nu", "nudge"),
            ("outreach", "send", "send"),
            ("calls", "q", "calls"),
            ("cal", "l", "log"),
            ("cal", "add", "add"),
            ("corpus", "cp", "cockpit"),
            ("co", "pc", "prep-cycle"),
            ("co", "ex", "export-corpus"),
            ("co", "ns", "next-steps"),
            ("sec", "dm", "dmarc"),
        )
        for cat, alias, legacy in cases:
            spec = cli.Router.resolveSubcommand(cat, alias)
            self.assertIsNotNone(spec)
            self.assertEqual(spec["legacy"], legacy)
        self.assertIsNone(cli.Router.resolveSubcommand("inbox", "bogus"))

    def test_formatHelp(self) -> None:
        """Verify canonical dnd layout, col-28 alignment, and zero banners."""
        text = cli.Router.formatHelp(exe_path="/opt/bin/mmail")
        lines = text.splitlines()
        self.assertEqual(
            lines[0],
            "/opt/bin/mmail The CLI for Metaxy Mail & Stakeholder Outreach.",
        )
        self.assertTrue(lines[1].startswith("  shell|sh"))
        for row in lines[1:]:
            self.assertEqual(row[27].isspace(), False)
        for forbidden in ("├", "└", "│", "COOKBOOK", "CONTROL FLOW", "===="):
            self.assertTrue(
                forbidden not in text,
                f"Unexpected {forbidden!r} in {len(text)}B",
            )
        for marker in (
            "  inbox|in", "    status|st", "    watch|w",
            "  outreach|out", "    preview|pr", "    send",
            "  calls|cal", "    queue|q", "  corpus|co",
            "    export|ex", "    next-steps|ns", "  security|sec",
            "    dmarc|dm",
        ):
            self._assertHas(marker, text)

    def test_formatHelp_category(self) -> None:
        """Verify category-scoped help limits output to one category."""
        text = cli.Router.formatHelp(exe_path="/opt/mmail", category="inbox")
        self._assertHas("  inbox|in", text)
        self._assertHas("    sync|sy", text)
        self.assertTrue("  outreach|out" not in text)

    def test_translateArgs_categories(self) -> None:
        """Verify categorized routes translate aliases and flags anywhere."""
        cases = (
            (["inbox", "sync", "-p", "hcip"], ["hcip", "sync"]),
            (["-p", "hcip", "in", "st", "--html"], ["hcip", "status", "--html"]),
            (["calls", "-p", "hcip", "q", "--limit", "5"], ["hcip", "calls", "--limit", "5"]),
            (["co", "ex", "--project=hcip", "--stitch-only"], ["hcip", "export-corpus", "--stitch-only"]),
            (["co", "ns", "-p", "hcip", "--dry-run"], ["hcip", "next-steps", "--dry-run"]),
            (["sec", "dm", "--target", "metaxy.org"], ["dmarc", "--target", "metaxy.org"]),
            (["security", "dmarc", "-p", "hcip", "--imap"], ["hcip", "dmarc", "--imap"]),
            (["inbox", "w", "-p", "hcip", "add", "--domain", "x.io"], ["hcip", "watch", "add", "--domain", "x.io"]),
        )
        for raw, expected in cases:
            plan = cli.Router.translateArgs(raw)
            self.assertEqual(plan["action"], "dispatch")
            self.assertEqual(plan["argv"], expected)

    def test_translateArgs_legacy(self) -> None:
        """Verify positional legacy commands pass through unmodified."""
        for raw in (
            ["hcip", "status", "--html"],
            ["next-steps", "--project", "hcip"],
            ["dmarc", "--target", "haysinnovation.ca"],
            ["hcip", "export-corpus", "--stitch-only"],
        ):
            plan = cli.Router.translateArgs(raw)
            self.assertEqual(plan["action"], "dispatch")
            self.assertTrue(plan["legacy"])
            self.assertEqual(plan["argv"], raw)

    def test_translateArgs_errors(self) -> None:
        """Verify missing project, bad subcommand, and flag errors exit 2."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            _seedProject(root, slug="demo")

            miss = cli.Router.translateArgs(
                ["inbox", "status"], default_root=root
            )
            self.assertEqual(miss["action"], "error")
            self.assertEqual(miss["code"], 2)
            self._assertHas("Discovered RFQ projects : demo", miss["message"])

            bad_sub = cli.Router.translateArgs(
                ["inbox", "bogus", "-p", "demo"], default_root=root
            )
            self.assertEqual(bad_sub["action"], "error")
            self._assertHas("Unknown subcommand", bad_sub["message"])

            conflict = cli.Router.translateArgs(
                ["inbox", "status", "-p", "a", "--project", "b"]
            )
            self.assertEqual(conflict["action"], "error")
            self._assertHas("Conflicting projects", conflict["message"])

    def test_run_help(self) -> None:
        """Verify --help, -h, helpsh, and bare invocation print dnd help."""
        for argv in ([], ["--help"], ["-h"], ["helpsh"]):
            out = io.StringIO()
            router = cli.Router(out=out)
            rc = router.run(argv, exe_path="/usr/local/bin/mmail")
            self.assertEqual(rc, 0)
            self._assertHas("/usr/local/bin/mmail The CLI for", out.getvalue())

    def test_run_dispatch(self) -> None:
        """Verify run invokes Dispatcher in-process and converts SystemExit."""
        calls: List[List[str]] = []
        router = cli.Router(
            dispatcher_factory=lambda _r: _StubDispatcher(calls, exit_code=2),
            out=io.StringIO(),
            err=io.StringIO(),
        )
        rc = router.run(["in", "st", "-p", "hcip"])
        self.assertEqual(rc, 2)
        self.assertEqual(calls, [["hcip", "status"]])

    def test_run_shell(self) -> None:
        """Verify shell|sh launches ShellRepl with active project context."""
        calls: List[List[str]] = []
        lines = iter(["in st", "helpsh", "quit"])
        out = io.StringIO()
        router = cli.Router(
            dispatcher_factory=lambda _r: _StubDispatcher(calls),
            input_fn=lambda _p: next(lines),
            out=out,
            err=io.StringIO(),
        )
        rc = router.run(["sh", "-p", "hcip"], exe_path="/opt/bin/mmail")
        self.assertEqual(rc, 0)
        self.assertEqual(calls, [["hcip", "status"]])
        self._assertHas("/opt/bin/mmail The CLI for", out.getvalue())


if __name__ == "__main__":
    unittest.main()
