"""Unit tests for mxy.mail.cli.Parser."""

import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from mxy.mail import cli  # PackageAudit, Parser
from mxy.mail import core  # Paths
from mxy.mail import status  # WaveExporter


def _seedProject(root: Path, slug: str = "demo") -> core.Paths:
    """Seed a minimal RFQ project directory inside TemporaryDirectory."""
    paths = core.Paths(projects_root=root, domain_project=slug)
    paths.ensureDirs()
    paths.configPath.write_text(
        json.dumps(
            {
                "project_slug": slug,
                "report_title": "Demo Energy Corp.",
                "gmail_user": "alex@example.com",
            }
        ),
        encoding="utf-8",
    )
    paths.templatePath.write_text(
        "Dear {greeting},\n\n{items_block}\n\nDeadline: {quote_deadline}\n",
        encoding="utf-8",
    )
    paths.vendorsJsonPath.write_text(
        json.dumps(
            [
                {
                    "rfq_id": "01_PWR",
                    "category_title": "Power Generation",
                    "sender_company": "Demo Energy Corp.",
                    "items": ["Item 1 - 2MW Generator"],
                    "vendors": [
                        {
                            "vendor_slug": "Acme_Power",
                            "name": "Acme Power Ltd.",
                            "to_emails": "sales@acme.test",
                        }
                    ],
                }
            ]
        ),
        encoding="utf-8",
    )
    return paths


class TestParser(unittest.TestCase):
    """Verify project-first CLI parsing, flag reordering, and epilogs."""

    def _assertHas(self, needle: str, buf: str) -> None:
        """Assert needle appears in buf with bounded head preview."""
        self.assertTrue(
            needle in buf,
            f"Missing {needle!r} in {len(buf)}B (head={buf[:120]!r})",
        )

    def test_buildParser(self) -> None:
        """Verify strict <= 650L ClassDef span and complete help epilog."""
        cls = cli.Parser
        self.assertEqual(status.WaveExporter.DEFAULT_MAX_WAVE_BYTES, 184320)
        auditor = cli.PackageAudit()
        parser_mod = auditor.lib_pkg_dir / "cli" / "Parser.py"
        self.assertEqual(
            auditor.inspectClassSpans(parser_mod, strict_span=True), []
        )

        help_txt = cls.buildParser().format_help()
        self._assertHas("RECOMMENDED REAL-WORLD CONTROL FLOW", help_txt)
        self._assertHas("COMMON ACTIONS HOW-TO COOKBOOK", help_txt)
        self._assertHas("cockpit", help_txt)
        self._assertHas("prep-cycle", help_txt)
        self._assertHas("export-corpus", help_txt)
        self._assertHas("next-steps", help_txt)
        self._assertHas("dmarc", help_txt)
        self._assertHas("--migrate-transcripts", help_txt)

    def test_extractRoot(self) -> None:
        """Verify extractRoot handles split, equals, default, and anchored."""
        cls = cli.Parser
        self.assertTrue((cls.extractRoot([]) / "mail").is_dir())
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            self.assertEqual(
                cls.extractRoot(["--projects-root", str(root)]), root
            )
            self.assertEqual(
                cls.extractRoot([f"--projects-root={root}"]), root
            )
            self.assertEqual(cls.extractRoot([], default_root=root), root)

    def test_extractDataDir(self) -> None:
        """Verify extractDataDir parses split, equals, and absent forms."""
        cls = cli.Parser
        self.assertEqual(
            cls.extractDataDir(["demo", "--data-dir", "/tmp/d", "status"]),
            "/tmp/d",
        )
        self.assertEqual(
            cls.extractDataDir(["--data-dir=/tmp/d2", "demo", "status"]),
            "/tmp/d2",
        )
        self.assertIsNone(cls.extractDataDir(["demo", "status"]))

    def test_extractPosTokens(self) -> None:
        """Verify extractPosTokens skips value-bearing and boolean flags."""
        pos = cli.Parser.extractPosTokens(
            [
                "--projects-root",
                "/tmp/ws",
                "demo",
                "--only",
                "^01",
                "log",
                "Acme_Power",
                "--notes=ok",
                "-i",
            ]
        )
        self.assertEqual(pos, ["demo", "log", "Acme_Power"])

    def test_loadVendorEpilog(self) -> None:
        """Verify loadVendorEpilog formats seeded directory without backticks."""
        cls = cli.Parser
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            self.assertEqual(cls.loadVendorEpilog(root, "missing_proj"), "")
            _seedProject(root, slug="demo")
            epilog = cls.loadVendorEpilog(root, "demo")
            self._assertHas("Available Counterparties for 'demo'", epilog)
            self._assertHas("Acme_Power", epilog)
            self.assertTrue(
                "\x60" not in epilog,
                f"Unexpected backtick in {len(epilog)}B (head={epilog[:120]!r})",
            )

    def test_failMissingProj(self) -> None:
        """Verify failMissingProj lists discovered projects and exits 2."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            _seedProject(root, slug="demo")
            err_buf = io.StringIO()
            with mock.patch("sys.stderr", err_buf):
                with self.assertRaises(SystemExit) as ctx:
                    cli.Parser.failMissingProj(root, bad_subcmd="status")
            self.assertEqual(ctx.exception.code, 2)
            self._assertHas("Discovered RFQ projects : demo", err_buf.getvalue())

    def test_parseArgs_reorder(self) -> None:
        """Verify parseArgs supports flags before, between, and after subcmd."""
        cls = cli.Parser
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            _seedProject(root, slug="demo")

            between = cls.parseArgs(
                [
                    "demo", "--only", "^01", "--stalled", "9",
                    "status", "--html", "--no-open",
                ],
                default_root=root,
            )
            self.assertEqual(between.project, "demo")
            self.assertEqual(between.subcommand, "status")
            self.assertEqual(between.only, "^01")
            self.assertEqual(between.stalled, 9)
            self.assertTrue(between.html and between.no_open)

            add_args = cls.parseArgs(
                [
                    "demo", "add", "--category", "advisor", "--name", "Dana Lee",
                    "--emails", "dana@advisor.test", "--nda-signed",
                ],
                default_root=root,
            )
            self.assertEqual(add_args.subcommand, "add")
            self.assertEqual(add_args.name, "Dana Lee")
            self.assertTrue(add_args.nda_signed)

            prep_args = cls.parseArgs(
                ["demo", "prep-cycle", "--sync", "--out", "/tmp/cycle.json"],
                default_root=root,
            )
            self.assertEqual(prep_args.subcommand, "prep-cycle")
            self.assertTrue(prep_args.sync_first)
            self.assertEqual(prep_args.cycle_out, "/tmp/cycle.json")

            mig_args = cls.parseArgs(
                [
                    "demo", "sync", "--migrate-transcripts",
                    "--symlink-legacy", "--dry-run",
                ],
                default_root=root,
            )
            self.assertTrue(
                mig_args.migrate_transcripts
                and mig_args.symlink_legacy
                and mig_args.dry_run
            )

    def test_parseArgs_corpus(self) -> None:
        """Verify export-corpus flags, --stitch-only, and flag reordering."""
        cls = cli.Parser
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            _seedProject(root, slug="demo")

            stitch_args = cls.parseArgs(
                ["demo", "export-corpus", "--stitch-only"], default_root=root
            )
            self.assertEqual(stitch_args.subcommand, "export-corpus")
            self.assertTrue(stitch_args.stitch_only)
            self.assertEqual(stitch_args.max_wave_bytes, 184320)

            reordered = cls.parseArgs(
                [
                    "demo", "--only", "^01", "--max-wave-bytes", "90000",
                    "--gear", "HIGH", "export-corpus", "--max-waves", "4",
                    "--out", "/tmp/corpus_sprint.json", "--dry-run",
                ],
                default_root=root,
            )
            self.assertEqual(reordered.max_wave_bytes, 90000)
            self.assertEqual(reordered.max_waves, 4)
            self.assertEqual(reordered.corpus_gear, "HIGH")
            self.assertTrue(reordered.dry_run and not reordered.stitch_only)

    def test_parseArgs_nextsteps(self) -> None:
        """Verify next-steps --project normalization and 7-day stall default."""
        cls = cli.Parser
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            _seedProject(root, slug="demo")

            by_flag = cls.parseArgs(
                ["next-steps", "--project", "demo"], default_root=root
            )
            self.assertEqual(by_flag.project, "demo")
            self.assertEqual(by_flag.stalled, 7)
            self.assertEqual(by_flag.variance_pct, 15.0)

            by_eq = cls.parseArgs(
                [
                    "--projects-root", str(root), "next-steps",
                    "--project=demo", "--stalled", "10",
                    "--variance-pct", "22.5", "--dry-run",
                ]
            )
            self.assertEqual(by_eq.stalled, 10)
            self.assertEqual(by_eq.variance_pct, 22.5)
            self.assertTrue(by_eq.dry_run)

            by_pos = cls.parseArgs(
                ["demo", "next-steps", "--only", "^01"], default_root=root
            )
            self.assertEqual(by_pos.stalled, 7)
            self.assertEqual(by_pos.only, "^01")

            for bad_ns in (
                ["next-steps"],
                ["next-steps", "--project"],
                ["next-steps", "--project="],
                ["next-steps", "--project", "--dry-run"],
                ["demo", "next-steps", "--project", "other"],
                ["--project", "next-steps", "status"],
            ):
                err_buf = io.StringIO()
                with mock.patch("sys.stderr", err_buf):
                    with self.assertRaises(SystemExit) as ctx_ns:
                        cls.parseArgs(bad_ns, default_root=root)
                self.assertEqual(ctx_ns.exception.code, 2)
                self._assertHas("ERROR:", err_buf.getvalue())

    def test_parseArgs_watch(self) -> None:
        """Verify watch subcommand verbs, flags, and mandatory project guard."""
        cls = cli.Parser
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            _seedProject(root, slug="demo")

            add_ns = cls.parseArgs(
                [
                    "demo", "watch", "add", "--domain", "finning.com",
                    "--label", "HCIP-VIP", "--target", "01_PWR__Acme_Power",
                ],
                default_root=root,
            )
            self.assertEqual(add_ns.subcommand, "watch")
            self.assertEqual(add_ns.watch_action, "add")
            self.assertEqual(add_ns.domain, "finning.com")
            self.assertEqual(add_ns.label, "HCIP-VIP")
            self.assertEqual(add_ns.target, "01_PWR__Acme_Power")

            def_ns = cls.parseArgs(["demo", "watch"], default_root=root)
            self.assertEqual(def_ns.watch_action, "list")

            sug_ns = cls.parseArgs(
                ["demo", "watch", "suggest", "--limit", "5", "--apply"],
                default_root=root,
            )
            self.assertEqual(sug_ns.watch_action, "suggest")
            self.assertEqual(sug_ns.limit, 5)
            self.assertTrue(sug_ns.watch_apply)

            with mock.patch("sys.stderr", io.StringIO()):
                with self.assertRaises(SystemExit) as ctx:
                    cls.parseArgs(["watch", "list"], default_root=root)
            self.assertEqual(ctx.exception.code, 2)

    def test_parseArgs_dmarc(self) -> None:
        """Verify subcommand-first and project-first rfq dmarc parsing."""
        cls = cli.Parser
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            _seedProject(root, slug="demo")

            sub_first = cls.parseArgs(
                [
                    "dmarc",
                    "report.xml",
                    "--target",
                    "haysinnovation.ca",
                    "--fail-only",
                ],
                default_root=root,
            )
            self.assertIsNone(sub_first.project)
            self.assertEqual(sub_first.subcommand, "dmarc")
            self.assertEqual(sub_first.dmarc_files, ["report.xml"])
            self.assertEqual(sub_first.dmarc_target, "haysinnovation.ca")
            self.assertTrue(sub_first.dmarc_fail_only)

            with_root = cls.parseArgs(
                [
                    "--projects-root",
                    str(root),
                    "dmarc",
                    "--imap",
                    "--domain",
                    "hq.example.com",
                    "--days",
                    "14",
                ]
            )
            self.assertIsNone(with_root.project)
            self.assertEqual(with_root.subcommand, "dmarc")
            self.assertTrue(with_root.dmarc_imap)
            self.assertEqual(with_root.dmarc_domains, ["hq.example.com"])
            self.assertEqual(with_root.dmarc_days, 14)

            proj_first = cls.parseArgs(
                ["demo", "dmarc", "--imap", "--json"], default_root=root
            )
            self.assertEqual(proj_first.project, "demo")
            self.assertEqual(proj_first.subcommand, "dmarc")
            self.assertTrue(proj_first.dmarc_imap and proj_first.dmarc_json)

    def test_parseArgs_emaildraft(self) -> None:
        """Verify --emit-email-draft and --email-draft-out on draft and nudge."""
        cls = cli.Parser
        self.assertTrue("--email-draft-out" in cls.FLAGS_TAKING_VALUE)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            _seedProject(root, slug="demo")

            d_ns = cls.parseArgs(
                [
                    "demo", "--email-draft-out", "/tmp/out.txt",
                    "draft", "--emit-email-draft",
                ],
                default_root=root,
            )
            self.assertEqual(d_ns.subcommand, "draft")
            self.assertTrue(d_ns.emit_email_draft)
            self.assertEqual(d_ns.email_draft_out, "/tmp/out.txt")

            n_ns = cls.parseArgs(
                ["demo", "nudge", "--emit-email-draft", "--limit", "2"],
                default_root=root,
            )
            self.assertEqual(n_ns.subcommand, "nudge")
            self.assertTrue(n_ns.emit_email_draft)
            self.assertEqual(n_ns.limit, 2)

    def test_parseArgs_missing(self) -> None:
        """Verify parseArgs exits 2 on missing project and 0 on --help."""
        cls = cli.Parser
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            _seedProject(root, slug="demo")

            for bad_argv in (
                [],
                ["status"],
                ["export-corpus"],
                ["--only", "^01"],
                ["--project", "demo", "status"],
                ["--project=demo", "status"],
            ):
                err_buf = io.StringIO()
                with mock.patch("sys.stderr", err_buf):
                    with self.assertRaises(SystemExit) as ctx:
                        cls.parseArgs(bad_argv, default_root=root)
                self.assertEqual(ctx.exception.code, 2)
                self._assertHas("ERROR:", err_buf.getvalue())

            out_buf = io.StringIO()
            with mock.patch("sys.stdout", out_buf):
                with self.assertRaises(SystemExit) as ctx_h:
                    cls.parseArgs(["--help"], default_root=root)
            self.assertEqual(ctx_h.exception.code, 0)
            self._assertHas("usage: rfq", out_buf.getvalue())


if __name__ == "__main__":
    unittest.main()
