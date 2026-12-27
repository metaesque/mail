"""Unit tests for mxy.mail.cli.Dispatcher and dispatch_rfqs.py."""

import importlib.util
import io
import json
from pathlib import Path
import tempfile
from typing import List, Tuple
import unittest
from unittest import mock

from mxy.mail import cli  # Dispatcher, PackageAudit
from mxy.mail import core  # Paths, ProjectConfig, StateStore
from mxy.mail import status  # HtmlRenderer, WaveExporter


class _FakeImap:
    """In-memory IMAP stub for Dispatcher stage and draft tests."""

    def __init__(self) -> None:
        """Initialize appended MIME payloads and logout state."""
        self.appended: List[bytes] = []
        self.logged_out = False

    def create(self, _label: str) -> Tuple[str, List[bytes]]:
        """Accept label creation idempotently."""
        return "OK", [b"created"]

    def select(
        self, _box: str, readonly: bool = True
    ) -> Tuple[str, List[bytes]]:
        """Return OK mailbox select."""
        _ = readonly
        return "OK", [b"0"]

    def response(self, code: str) -> Tuple[str, List[bytes]]:
        """Return synthetic UIDVALIDITY."""
        return code, [b"3003"]

    def uid(self, _cmd: str, *_args: object) -> Tuple[str, List[bytes]]:
        """Return empty UID search results."""
        return "OK", [b""]

    def append(
        self, _box: str, _flags: str, _dt: object, raw_bytes: bytes
    ) -> Tuple[str, List[bytes]]:
        """Record appended MIME draft payload."""
        self.appended.append(raw_bytes)
        return "OK", [b"1"]

    def logout(self) -> Tuple[str, List[bytes]]:
        """Record safe logout."""
        self.logged_out = True
        return "BYE", [b"ok"]


def _seedCampaign(root: Path, slug: str = "demo") -> core.Paths:
    """Seed an isolated RFQ project campaign inside TemporaryDirectory."""
    paths = core.Paths(projects_root=root, domain_project=slug)
    paths.ensureDirs()
    paths.configPath.write_text(
        json.dumps(
            {
                "project_slug": slug,
                "report_title": "Demo Energy Corp.",
                "gmail_user": "alex@example.com",
                "sender_display": "Alex <alex@example.com>",
                "forbidden_outbound_substrings": ["ClassifiedSku"],
                "contact_categories": {
                    "advisor": {"mode": "outreach", "opsec_tier": 2}
                },
                "package_baselines": {
                    "01_PWR": {
                        "bom_ids": "BOM-1",
                        "baseline_usd": 500000.0,
                        "desc": "Power Generation",
                    }
                },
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
                            "phones": "403-555-0100",
                        }
                    ],
                }
            ]
        ),
        encoding="utf-8",
    )
    return paths


class TestDispatcher(unittest.TestCase):
    """Verify offline, IMAP, and bin/dispatch_rfqs.py CLI execution flows."""

    @classmethod
    def setUpClass(cls) -> None:
        """Create shared read-only campaign fixture and cached dispatch_rfqs."""
        cls._ro_tmp = tempfile.TemporaryDirectory()
        cls._ro_root = Path(cls._ro_tmp.name).resolve()
        cls._ro_paths = _seedCampaign(cls._ro_root)
        cls._ro_cfg = core.ProjectConfig.loadStrict(
            cls._ro_paths.configPath, domain_project="demo"
        )
        bin_path = (
            Path(__file__).resolve().parents[5] / "bin" / "dispatch_rfqs.py"
        )
        spec = importlib.util.spec_from_file_location(
            "dispatch_rfqs_shared_bin", bin_path
        )
        assert spec is not None and spec.loader is not None
        bin_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bin_mod)
        cls._bin_mod = bin_mod

    @classmethod
    def tearDownClass(cls) -> None:
        """Clean up shared read-only TemporaryDirectory fixture."""
        cls._ro_tmp.cleanup()

    def _assertHas(self, needle: str, buf: str) -> None:
        """Assert needle appears in buf with bounded head preview."""
        self.assertTrue(
            needle in buf,
            f"Missing {needle!r} in {len(buf)}B (head={buf[:120]!r})",
        )

    def test_printPaths(self) -> None:
        """Verify strict <= 650L ClassDef span, printPaths, and bin cutover."""
        auditor = cli.PackageAudit()
        disp_mod = auditor.lib_pkg_dir / "cli" / "Dispatcher.py"
        self.assertEqual(
            auditor.inspectClassSpans(disp_mod, strict_span=True), []
        )
        self.assertTrue(isinstance(status.HtmlRenderer, type))
        self.assertTrue(isinstance(status.WaveExporter, type))

        buf = io.StringIO()
        with mock.patch("sys.stdout", buf):
            cli.Dispatcher.printPaths(self._ro_paths, self._ro_cfg)
        self._assertHas("Demo Energy Corp.", buf.getvalue())

        parsed = self._bin_mod.parseCliArgs(
            ["demo", "--projects-root", str(self._ro_root), "status"]
        )
        self.assertEqual(parsed.project, "demo")
        self.assertEqual(parsed.subcommand, "status")
        self.assertTrue("cockpit" in self._bin_mod.KNOWN_SUBCOMMANDS)

    def test_runAdd(self) -> None:
        """Verify add subcommand writes contact shard and summary rollup."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = _seedCampaign(root)
            disp = cli.Dispatcher(default_root=root)
            with mock.patch("sys.stdout", io.StringIO()):
                disp.run(
                    [
                        "demo", "add", "--category", "advisor",
                        "--name", "Dana Lee", "--emails", "dana@advisor.test",
                        "--note", "Intro call",
                    ]
                )
            self.assertTrue(paths.shardPath("advisor").is_file())
            self.assertTrue(paths.contactsSumPath.is_file())
            self._assertHas(
                "Dana Lee", paths.contactsSumPath.read_text(encoding="utf-8")
            )

    def test_runLog(self) -> None:
        """Verify log subcommand appends call notes and updates email."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = _seedCampaign(root)
            disp = cli.Dispatcher(default_root=root)
            with mock.patch("sys.stdout", io.StringIO()):
                disp.run(
                    [
                        "demo", "log", "Acme_Power",
                        "--notes", "Confirmed estimator email.",
                        "--add-email", "est@acme.test",
                    ]
                )
            calls_dir = paths.vendorThreadsDir / "01_PWR__Acme_Power" / "calls"
            self.assertEqual(len(list(calls_dir.glob("log_*.md"))), 1)

    def test_runShow(self) -> None:
        """Verify show subcommand prints single-counterparty detail report."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            _seedCampaign(root)
            disp = cli.Dispatcher(default_root=root)
            with mock.patch("sys.stdout", io.StringIO()):
                disp.run(
                    [
                        "demo", "log", "Acme_Power",
                        "--notes", "Confirmed estimator email.",
                    ]
                )
            show_buf = io.StringIO()
            with mock.patch("sys.stdout", show_buf):
                disp.run(["demo", "show", "Acme_Power"])
            self._assertHas(
                "COUNTERPARTY RECORD: Acme Power Ltd.", show_buf.getvalue()
            )
            self._assertHas("Confirmed estimator email.", show_buf.getvalue())

    def test_runAck(self) -> None:
        """Verify ack parks thread COMPLETE_FOR_NOW and --unack reopens it."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = _seedCampaign(root)
            disp = cli.Dispatcher(default_root=root)
            with mock.patch("sys.stdout", io.StringIO()):
                disp.run(
                    [
                        "demo", "ack", "Acme_Power",
                        "--reason", "Waiting on drawing",
                    ]
                )
            store = core.StateStore(paths)
            self.assertEqual(
                store.loadState()["threads"]["01_PWR__Acme_Power"]["status"],
                "COMPLETE_FOR_NOW",
            )
            with mock.patch("sys.stdout", io.StringIO()):
                disp.run(["demo", "ack", "Acme_Power", "--unack"])
            self.assertNotEqual(
                store.loadState()["threads"]["01_PWR__Acme_Power"]["status"],
                "COMPLETE_FOR_NOW",
            )

    def test_runStatus(self) -> None:
        """Verify status renders flat table and HTML5 report with Output path."""
        disp = cli.Dispatcher(default_root=self._ro_root)
        st_buf = io.StringIO()
        with mock.patch("sys.stdout", st_buf):
            disp.run(["demo", "status", "--flat"])
        self._assertHas("FLAT THREAD SUMMARY", st_buf.getvalue())

        with tempfile.TemporaryDirectory() as tmp:
            html_out = Path(tmp).resolve() / "custom_status.html"
            html_buf = io.StringIO()
            with mock.patch("sys.stdout", html_buf):
                disp.run(
                    [
                        "demo", "status", "--html", "--no-open",
                        "--html-out", str(html_out),
                    ]
                )
            self.assertTrue(html_out.is_file())
            self._assertHas("Output:", html_buf.getvalue())

    def test_runCalls(self) -> None:
        """Verify calls subcommand prints prioritized call queue offline."""
        disp = cli.Dispatcher(default_root=self._ro_root)
        out_buf = io.StringIO()
        with mock.patch("sys.stdout", out_buf):
            disp.run(["demo", "calls"])
        self._assertHas("CALL QUEUE", out_buf.getvalue())

    def test_runImapCmd(self) -> None:
        """Verify stage, draft, and pre-IMAP OPSEC rejection before login."""
        fake_imap = _FakeImap()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = _seedCampaign(root)
            disp = cli.Dispatcher(
                imap_factory=lambda: fake_imap, default_root=root
            )
            with mock.patch("sys.stdout", io.StringIO()), mock.patch(
                "time.sleep"
            ):
                disp.run(["demo", "stage"])
            self.assertEqual(len(fake_imap.appended), 1)
            self.assertTrue(fake_imap.logged_out)

            bad_draft = root / "bad_draft.json"
            bad_draft.write_text(
                json.dumps(
                    {
                        "project_slug": "demo",
                        "replies_to_stage": [
                            {
                                "rfq_key": "01_PWR__Acme_Power",
                                "reply_markdown": "Leaking ClassifiedSku.",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            no_imap = cli.Dispatcher(
                imap_factory=lambda: self.fail("IMAP opened before OPSEC check"),
                default_root=root,
            )
            with mock.patch("sys.stderr", io.StringIO()):
                with self.assertRaises(SystemExit) as ctx_opsec:
                    no_imap.run(["demo", "draft", str(bad_draft)])
            self.assertEqual(ctx_opsec.exception.code, 2)

            ok_draft = paths.draftOutputPath
            ok_draft.write_text(
                json.dumps(
                    {
                        "project_slug": "demo",
                        "replies_to_stage": [
                            {
                                "rfq_key": "01_PWR__Acme_Power",
                                "reply_markdown": "Thank you for the update.",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            with mock.patch("sys.stdout", io.StringIO()):
                disp.run(["demo", "draft", str(ok_draft)])
            self.assertEqual(len(fake_imap.appended), 2)

    def test_run_guards(self) -> None:
        """Verify exit code 2 on unknown project, missing category, 0 match."""
        disp = cli.Dispatcher(default_root=self._ro_root)
        for bad_cmd in (
            ["unknown_proj", "status"],
            ["demo", "add", "--name", "No Cat"],
            ["demo", "status", "--only", "NoSuchVendor999"],
        ):
            with mock.patch("sys.stderr", io.StringIO()):
                with self.assertRaises(SystemExit) as ctx:
                    disp.run(bad_cmd)
            self.assertEqual(ctx.exception.code, 2)

    def test_run_offline(self) -> None:
        """Verify preview Output receipt, nudge dry-run, cockpit, and prep-cycle."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = _seedCampaign(root)
            disp = cli.Dispatcher(default_root=root)
            prev_buf = io.StringIO()
            with mock.patch("sys.stdout", prev_buf):
                disp.run(["demo", "preview"])
            self._assertHas("Output: demo/data/mail/out_rfqs", prev_buf.getvalue())
            with mock.patch("sys.stdout", io.StringIO()):
                disp.run(["demo", "nudge", "--dry-run"])
                disp.run(["demo", "cockpit", "--role", "family"])
                disp.run(["demo", "prep-cycle"])
            self.assertTrue(
                (paths.outRfqsDir / "01_PWR__Acme_Power.txt").is_file()
            )
            self.assertTrue(
                (paths.domain_rfq_dir / "cockpit_summary.json").is_file()
            )
            self.assertTrue(
                (paths.domain_rfq_dir / "pending_gemini_cycle.json").is_file()
            )

    def test_run_migrate(self) -> None:
        """Verify offline --migrate-transcripts avoids IMAP and verifies SHA."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = _seedCampaign(root)
            key = "01_PWR__Acme_Power"
            store = core.StateStore(paths)
            state = store.loadState()
            t_st = state.setdefault("threads", {}).setdefault(key, {})
            t_st["gm_thrids"] = ["9901"]
            t_st["messages"] = {
                "<m1@acme.test>": {
                    "uid": "55", "message_id": "<m1@acme.test>",
                    "direction": "VENDOR_INBOUND", "from": "sales@acme.test",
                    "to": "alex@example.com", "subject": "Re: Power Generation",
                    "date": "2026-12-08 09:00", "timestamp": 300.0,
                }
            }
            store.saveState(state)
            store.saveUidCache({
                "all_mail_uidvalidity": "3003",
                "uids": {
                    "55": {
                        "message_id": "<m1@acme.test>",
                        "direction": "VENDOR_INBOUND",
                        "delta_body": "Budgetary 2MW quote 490,000 USD.",
                        "full_body": "Budgetary 2MW quote 490,000 USD.",
                    }
                },
            })
            paths.summariesPath.write_text(json.dumps({
                "last_updated": "2026-12-08 09:05:00",
                "summaries": {
                    key: {
                        "rfq_key": key,
                        "status_headline": "Quoted 490k USD for 2MW",
                        "through_message_id": "<m1@acme.test>",
                    }
                },
            }), encoding="utf-8")
            legacy_p = paths.threadPath(key)
            legacy_p.parent.mkdir(parents=True, exist_ok=True)
            legacy_p.write_text("# Legacy Acme Thread\n", encoding="utf-8")

            no_imap = cli.Dispatcher(
                imap_factory=lambda: self.fail("IMAP opened on offline migrate"),
                default_root=root,
            )
            with mock.patch.dict("os.environ", {"GMAIL_APP_PASSWORD": ""}, clear=False):
                dry_buf, ap_buf = io.StringIO(), io.StringIO()
                with mock.patch("sys.stdout", dry_buf):
                    no_imap.run(["demo", "sync", "--migrate-transcripts", "--dry-run"])
                self._assertHas("Transcript Migration (DRY-RUN)", dry_buf.getvalue())
                self.assertFalse(paths.transcriptPath(key).exists())
                with mock.patch("sys.stdout", ap_buf):
                    no_imap.run(["demo", "sync", "--migrate-transcripts"])
                self._assertHas("Transcript Migration (APPLIED)", ap_buf.getvalue())
                self.assertTrue(paths.transcriptPath(key).is_file())
                self.assertTrue(paths.summaryMdPath(key).is_file())
                self.assertFalse(legacy_p.exists())
                with mock.patch("sys.stdout", io.StringIO()):
                    no_imap.run(["demo", "sync", "--migrate-transcripts", "--symlink-legacy"])
                self.assertTrue(legacy_p.is_symlink())

    def test_run_corpus(self) -> None:
        """Verify offline export-corpus and --stitch-only avoid IMAP."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = _seedCampaign(root)
            key = "01_PWR__Acme_Power"
            tx_p = paths.transcriptPath(key)
            tx_p.parent.mkdir(parents=True, exist_ok=True)
            tx_p.write_text(
                "---\nschema_version: 1\nproject_slug: \"demo\"\n"
                f"rfq_key: \"{key}\"\nlast_substantive_node_id: \"n0004\"\n"
                "last_analyzed_node_id: \"n0001\"\n---\n\n"
                "# Transcript\nQuoted 2MW generator package at 485000 USD.\n",
                encoding="utf-8",
            )
            paths.summaryPath(key).write_text(
                f"---\nrfq_key: \"{key}\"\nlast_analyzed_node_id: \"n0001\"\n---\n"
                "# Legacy Layer-A\n- **layer_a_epoch:** 1\n\n"
                "## 1. Executive Summary\n* Prior Layer-A baseline.\n",
                encoding="utf-8",
            )
            no_imap = cli.Dispatcher(
                imap_factory=lambda: self.fail("IMAP opened on export-corpus"),
                default_root=root,
            )
            with mock.patch.dict("os.environ", {"GMAIL_APP_PASSWORD": ""}, clear=False):
                stitch_buf, exp_buf, idle_buf = io.StringIO(), io.StringIO(), io.StringIO()
                with mock.patch("sys.stdout", stitch_buf):
                    no_imap.run(["demo", "export-corpus", "--stitch-only"])
                self._assertHas("Output: demo/data/mail/vendor_threads", stitch_buf.getvalue())
                self.assertTrue(paths.analysisPath(key).is_file())
                self.assertTrue(paths.conversationPath(key).is_file())
                with mock.patch("sys.stdout", exp_buf):
                    no_imap.run(["demo", "export-corpus", "--gear", "MED"])
                self._assertHas("Output: demo/data/mail/pending_corpus_sprint.json", exp_buf.getvalue())
                manifest = json.loads(
                    (paths.domain_rfq_dir / "pending_corpus_sprint.json").read_text(encoding="utf-8")
                )
                self.assertEqual(manifest["kind"], "corpus")
                paths.analysisPath(key).write_text(
                    f"---\nrfq_key: \"{key}\"\nlast_analyzed_node_id: \"n0004\"\n---\n"
                    "## 1. Executive Summary\n* Caught up through n0004.\n",
                    encoding="utf-8",
                )
                with mock.patch("sys.stdout", idle_buf):
                    no_imap.run(["demo", "export-corpus"])
                self._assertHas("status=idle_all_threads_fresh", idle_buf.getvalue())

    def test_run_nextsteps(self) -> None:
        """Verify dispatch_rfqs.py next-steps --project slug runs offline."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = _seedCampaign(root)
            key = "01_PWR__Acme_Power"
            tx_p = paths.transcriptPath(key)
            tx_p.parent.mkdir(parents=True, exist_ok=True)
            tx_p.write_text(
                "---\nschema_version: 1\nproject_slug: \"demo\"\n"
                f"rfq_key: \"{key}\"\nlast_substantive_node_id: \"n0002\"\n"
                "last_analyzed_node_id: \"n0001\"\n---\n\n"
                "## [n0001] EMAIL_OUTBOUND — 2026-12-01 08:00\n"
                "```rfc822\nDate: 2026-12-01 08:00\nMessage-ID: <m1@demo.test>\n"
                "Subject: RFQ - Power Generation\n```\n"
                "```text\nInitial 2MW generator RFQ.\n```\n\n"
                "## [n0002] EMAIL_INBOUND — 2026-12-03 10:00\n"
                "```rfc822\nDate: 2026-12-03 10:00\nMessage-ID: <m2@acme.test>\n"
                "In-Reply-To: <m1@demo.test>\nSubject: Re: RFQ - Power Generation\n```\n"
                "```text\nCan you confirm 4160V switchgear tie-in voltage?\n```\n",
                encoding="utf-8",
            )
            core.StateStore(paths).saveState({
                "last_sync": "2026-12-03 10:05:00",
                "threads": {key: {"status": "VENDOR_REPLIED_ACTION_NEEDED"}},
            })
            no_imap = cli.Dispatcher(
                imap_factory=lambda: self.fail("IMAP opened on next-steps"),
                default_root=root,
            )
            with mock.patch.dict("os.environ", {"GMAIL_APP_PASSWORD": ""}, clear=False):
                dry_buf, out_buf = io.StringIO(), io.StringIO()
                with mock.patch("sys.stdout", dry_buf):
                    no_imap.run(["demo", "next-steps", "--dry-run"])
                self._assertHas("dry_run_ready", dry_buf.getvalue())
                self.assertFalse(paths.nextStepsMdPath.exists())
                with mock.patch("sys.stdout", out_buf):
                    self._bin_mod.main(
                        ["next-steps", "--project", "demo", "--projects-root", str(root)]
                    )
                stdout = out_buf.getvalue()
                self._assertHas("Output: demo/data/mail/NEXT_STEPS.md", stdout)
                self._assertHas("Output: demo/data/mail/next_steps.json", stdout)
                self.assertTrue("\x60" not in stdout, f"Unexpected backtick in {len(stdout)}B")
                payload = json.loads(paths.nextStepsJsonPath.read_text(encoding="utf-8"))
                self.assertEqual(payload["counts"]["BALL_IN_OUR_COURT"], 1)
                self.assertGreaterEqual(payload["counts"]["UNANSWERED_QUESTIONS"], 1)

    def test_run_watch(self) -> None:
        """Verify rfq watch verbs run offline and tolerate missing vendor to."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = _seedCampaign(root)
            no_imap = cli.Dispatcher(
                imap_factory=lambda: self.fail("IMAP opened on watch command"),
                default_root=root,
            )
            with mock.patch.dict("os.environ", {"GMAIL_APP_PASSWORD": ""}, clear=False):
                add_buf = io.StringIO()
                with mock.patch("sys.stdout", add_buf):
                    no_imap.run(
                        [
                            "demo", "watch", "add", "--domain", "partner.ca",
                            "--target", "01_PWR__Acme_Power",
                        ]
                    )
                self._assertHas("Output: demo/data/mail/watchlist.json", add_buf.getvalue())
                self.assertTrue(paths.watchlistPath.is_file())

                list_buf = io.StringIO()
                with mock.patch("sys.stdout", list_buf):
                    no_imap.run(["demo", "watch", "list"])
                self._assertHas("domain=partner.ca", list_buf.getvalue())

                sug_buf = io.StringIO()
                with mock.patch("sys.stdout", sug_buf):
                    no_imap.run(["demo", "watch", "suggest", "--limit", "5"])
                self._assertHas("domain=acme.test", sug_buf.getvalue())

                rm_buf = io.StringIO()
                with mock.patch("sys.stdout", rm_buf):
                    no_imap.run(["demo", "watch", "remove", "--domain", "partner.ca"])
                self._assertHas("Removed 1 rule(s)", rm_buf.getvalue())

                vendors = json.loads(paths.vendorsJsonPath.read_text(encoding="utf-8"))
                vendors[0]["vendors"][0]["to_emails"] = ""
                paths.vendorsJsonPath.write_text(json.dumps(vendors), encoding="utf-8")

                broken_list = io.StringIO()
                with mock.patch("sys.stdout", broken_list):
                    no_imap.run(["demo", "watch", "list"])
                self._assertHas("WATCHLIST RULES (demo)", broken_list.getvalue())

                broken_sug, broken_err = io.StringIO(), io.StringIO()
                with mock.patch("sys.stdout", broken_sug), mock.patch("sys.stderr", broken_err):
                    no_imap.run(["demo", "watch", "suggest", "--limit", "5"])
                self._assertHas("SUGGESTED WATCHLIST RULES (demo)", broken_sug.getvalue())

    def test_run_dmarc(self) -> None:
        """Verify subcommand-first and project-first rfq dmarc dispatch."""
        lt, gt = "\x3c", "\x3e"
        rua_xml = (
            f'{lt}?xml version="1.0"?{gt}{lt}feedback{gt}'
            f"{lt}report_metadata{gt}{lt}org_name{gt}google.com{lt}/org_name{gt}"
            f"{lt}report_id{gt}disp-1{lt}/report_id{gt}{lt}/report_metadata{gt}"
            f"{lt}policy_published{gt}{lt}domain{gt}haysinnovation.ca{lt}/domain{gt}"
            f"{lt}p{gt}reject{lt}/p{gt}{lt}/policy_published{gt}"
            f"{lt}record{gt}{lt}row{gt}{lt}source_ip{gt}209.85.220.41{lt}/source_ip{gt}"
            f"{lt}count{gt}4{lt}/count{gt}{lt}policy_evaluated{gt}"
            f"{lt}disposition{gt}none{lt}/disposition{gt}"
            f"{lt}dkim{gt}pass{lt}/dkim{gt}{lt}spf{gt}pass{lt}/spf{gt}"
            f"{lt}/policy_evaluated{gt}{lt}/row{gt}{lt}/record{gt}"
            f"{lt}/feedback{gt}"
        ).encode("utf-8")

        class _DmarcImap(_FakeImap):
            """IMAP stub returning one DMARC RUA attachment email."""

            def __init__(self, raw_eml: bytes) -> None:
                """Store raw RFC822 message bytes for UID 1."""
                super().__init__()
                self._raw = raw_eml

            def uid(self, cmd: str, *_args: object) -> Tuple[str, List[object]]:
                """Serve UID 1 for SEARCH and FETCH."""
                if cmd == "SEARCH":
                    return "OK", [b"1"]
                if cmd == "FETCH":
                    return "OK", [(b"1 (UID 1 RFC822)", self._raw)]
                return "OK", []

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            _seedCampaign(root)
            xml_p = root / "sample.xml"
            xml_p.write_bytes(rua_xml)

            disp = cli.Dispatcher(default_root=root)
            out_buf = io.StringIO()
            with mock.patch("sys.stdout", out_buf):
                disp.run(
                    ["dmarc", str(xml_p), "--target", "haysinnovation.ca"]
                )
            stdout = out_buf.getvalue()
            self._assertHas("haysinnovation.ca", stdout)
            for ln in stdout.splitlines():
                self.assertLessEqual(len(ln), 80)

            from email.message import EmailMessage

            eml = EmailMessage()
            eml["From"] = "noreply-dmarc-support@google.com"
            eml["To"] = "admin@haysinnovation.ca"
            eml["Subject"] = "Report domain: haysinnovation.ca"
            eml.set_content("Attached.")
            eml.add_attachment(
                rua_xml, maintype="text", subtype="xml", filename="rua.xml"
            )
            fake_imap = _DmarcImap(eml.as_bytes())
            imap_disp = cli.Dispatcher(
                imap_factory=lambda: fake_imap, default_root=root
            )
            imap_buf = io.StringIO()
            with mock.patch("sys.stdout", imap_buf):
                imap_disp.run(["demo", "dmarc", "--imap"])
            self._assertHas("haysinnovation.ca", imap_buf.getvalue())
            self.assertTrue(fake_imap.logged_out)

            with mock.patch("sys.stderr", io.StringIO()):
                with self.assertRaises(SystemExit) as ctx_bad:
                    disp.run(["unknown_proj", "dmarc", str(xml_p)])
            self.assertEqual(ctx_bad.exception.code, 2)

    def test_run_emaildraft(self) -> None:
        """Verify --emit-email-draft exports replies and nudges without IMAP."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = _seedCampaign(root)
            draft_p = paths.draftOutputPath
            draft_p.write_text(
                json.dumps(
                    {
                        "project_slug": "demo",
                        "replies_to_stage": [
                            {
                                "rfq_key": "01_PWR__Acme_Power",
                                "reply_markdown": "Confirming 2MW specs.",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            no_imap = cli.Dispatcher(
                imap_factory=lambda: self.fail("IMAP opened on --emit-email-draft"),
                default_root=root,
            )
            with mock.patch.dict("os.environ", {"GMAIL_APP_PASSWORD": ""}, clear=False):
                out_buf = io.StringIO()
                with mock.patch("sys.stdout", out_buf):
                    no_imap.run(
                        ["demo", "draft", str(draft_p), "--emit-email-draft"]
                    )
                stdout = out_buf.getvalue()
                self._assertHas("[EMAIL_DRAFT]", stdout)
                self._assertHas("Confirming 2MW specs.", stdout)
                self.assertTrue("\x60" not in stdout)

                out_file = root / "exported_drafts.txt"
                file_buf = io.StringIO()
                with mock.patch("sys.stdout", file_buf):
                    no_imap.run(
                        [
                            "demo", "draft", str(draft_p),
                            "--emit-email-draft", "--email-draft-out", str(out_file),
                        ]
                    )
                self._assertHas("Output:", file_buf.getvalue())
                self._assertHas("[EMAIL_DRAFT]", out_file.read_text(encoding="utf-8"))

                core.StateStore(paths).saveState(
                    {
                        "sent": {"01_PWR__Acme_Power": "2020-01-01 09:00"},
                        "drafted": {},
                        "threads": {
                            "01_PWR__Acme_Power": {
                                "status": "DELIVERED_AWAITING_REPLY",
                                "delivered_emails": ["sales@acme.test"],
                                "messages": {
                                    "<out1@example.com>": {
                                        "message_id": "<out1@example.com>",
                                        "direction": "WADE_OUTBOUND",
                                        "from": "alex@example.com",
                                        "to": "sales@acme.test",
                                        "subject": "RFQ - Power Generation",
                                        "date": "2020-01-01 09:00",
                                        "timestamp": 1577869200.0,
                                    }
                                },
                            }
                        },
                    }
                )
                nudge_buf = io.StringIO()
                with mock.patch("sys.stdout", nudge_buf):
                    no_imap.run(["demo", "nudge", "--emit-email-draft", "--limit", "1"])
                self._assertHas("[EMAIL_DRAFT]", nudge_buf.getvalue())
                self._assertHas("nudge-01_PWR__Acme_Power", nudge_buf.getvalue())


if __name__ == "__main__":
    unittest.main()
