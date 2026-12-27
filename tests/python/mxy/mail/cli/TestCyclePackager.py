import argparse
import io
import json
from pathlib import Path
import tempfile
from typing import Any, Dict, List, Tuple
from unittest import mock
import unittest

from mxy.mail import cli  # CyclePackager, PackageAudit
from mxy.mail import core  # Paths, ProjectConfig, StateStore
from mxy.mail import message  # SidecarWriter
from mxy.mail import status  # Reporter

"""Unit tests for mxy.mail.cli.CyclePackager and hub legacy shims."""

"""Unit tests for mxy.mail.cli.CyclePackager and hub legacy shims."""

import argparse
import importlib
import io
import json
from pathlib import Path
import tempfile
from typing import Any, Dict, List, Tuple
from unittest import mock
import unittest

from mxy import mail  # ChannelMessageEnvelope, CyclePackager, GoogleChatWorkspaceAdapter, MetacommWebHubAdapter
from mxy.mail import cli  # CyclePackager, PackageAudit
from mxy.mail import core  # Paths, ProjectConfig, StateStore
from mxy.mail import hub  # ChatSpaceAdapter, MessageEnvelope, WebHubAdapter
from mxy.mail import message  # SidecarWriter
from mxy.mail import status  # Reporter


def _makeFixture(
    root: Path,
) -> Tuple[core.Paths, core.ProjectConfig, core.StateStore, List[dict]]:
    """Build Paths, ProjectConfig, StateStore, and sample vendor record."""
    paths = core.Paths(projects_root=root, domain_project="demo")
    paths.ensureDirs()
    (root / "AGENTS.md").write_text("# Root Agents\n", encoding="utf-8")
    bom_p = root / "demo" / "data" / "bom.json"
    bom_p.parent.mkdir(parents=True, exist_ok=True)
    bom_p.write_text(
        json.dumps(
            {
                "rfq_package_baselines": {
                    "01_PWR": {
                        "bom_ids": "BOM-1",
                        "baseline_usd": 400000.0,
                        "desc": "Power Generation",
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    paths.configPath.write_text(
        json.dumps(
            {
                "project_slug": "demo",
                "report_title": "Demo Energy Corp.",
                "gmail_user": "alex@example.com",
                "bom_source": "demo/data/bom.json",
                "capture_channel": "RFQ:demo",
            }
        ),
        encoding="utf-8",
    )
    paths.vendorsJsonPath.write_text("[]\n", encoding="utf-8")
    cfg = core.ProjectConfig.load(paths.configPath, domain_project="demo")
    store = core.StateStore(paths, config=cfg)
    recs = [
        {
            "key": "01_PWR__Acme",
            "rfq_id": "01_PWR",
            "package_category_title": "Power Generation",
            "vendor_slug": "Acme",
            "vendor_name": "Acme Power",
            "mode": "rfq",
            "configured_emails": ["rep@acme.test"],
            "all_package_items": ["Item 1 - Generator"],
            "scoped_item_numbers": [1],
        }
    ]
    return paths, cfg, store, recs


class TestCyclePackager(unittest.TestCase):
    """Verify cycle prompt inspection, ATTACH specs, CLI routing, and shims."""

    @classmethod
    def setUpClass(cls) -> None:
        """Create shared read-only fixture for outputPath and resolveContext."""
        cls._ro_tmp = tempfile.TemporaryDirectory()
        cls._ro_root = Path(cls._ro_tmp.name).resolve()
        (
            cls._ro_paths,
            cls._ro_cfg,
            cls._ro_store,
            cls._ro_recs,
        ) = _makeFixture(cls._ro_root)
        fin_dir = cls._ro_paths.domainDataDir / "finance"
        fin_dir.mkdir(parents=True, exist_ok=True)
        (fin_dir / "bom.json").write_text("{}", encoding="utf-8")
        (fin_dir / "compute_options.json").write_text("{}", encoding="utf-8")
        cls._ro_paths.nextStepsMdPath.write_text("# Next Steps\n", encoding="utf-8")
        cls._ro_paths.pendingPromptPath.parent.mkdir(parents=True, exist_ok=True)
        cls._ro_paths.pendingPromptPath.write_text(
            "01_PWR__Acme pending reply\n", encoding="utf-8"
        )
        cls._ro_pdf = cls._ro_paths.domain_rfq_dir / "scan.pdf"
        cls._ro_pdf.write_bytes(b"%PDF-1.4")

    @classmethod
    def tearDownClass(cls) -> None:
        """Clean up shared read-only TemporaryDirectory fixture."""
        cls._ro_tmp.cleanup()

    def _assertHas(self, needle: str, buf: str) -> None:
        """Assert needle appears in buf with bounded head preview diagnostics."""
        self.assertTrue(
            needle in buf,
            f"Missing {needle!r} in {len(buf)}B (head={buf[:120]!r})",
        )

    def _assertLacks(self, needle: str, buf: str) -> None:
        """Assert needle is absent from buf with bounded head diagnostics."""
        self.assertTrue(
            needle not in buf,
            f"Unexpected {needle!r} in {len(buf)}B (head={buf[:120]!r})",
        )

    def test_outputPath(self) -> None:
        """Verify AST audit bounds, package exports, and outputPath target."""
        auditor = cli.PackageAudit()
        mod_p = auditor.lib_pkg_dir / "cli" / "CyclePackager.py"
        self.assertEqual(auditor.inspectImports(mod_p), [])
        self.assertEqual(auditor.inspectClassSpans(mod_p, strict_span=True), [])
        self.assertTrue(isinstance(message.SidecarWriter, type))
        self.assertTrue(isinstance(status.Reporter, type))

        pkg = cli.CyclePackager(
            self._ro_paths, self._ro_store, config=self._ro_cfg
        )
        self.assertEqual(pkg.outputPath().name, "pending_gemini_cycle.json")

    def test_inspectPrompt(self) -> None:
        """Verify actionable reply detection and zero-text PDF collection."""
        with tempfile.TemporaryDirectory() as tmp:
            paths, cfg, store, recs = _makeFixture(Path(tmp).resolve())
            pkg = cli.CyclePackager(paths, store, config=cfg)

            empty = pkg.inspectPrompt(recs, {"threads": {}})
            self.assertFalse(empty["pending_prompt_exists"])
            self.assertFalse(empty["ready_to_stage"])
            self.assertEqual(empty["actionable_count"], 0)

            pdf_p = (
                paths.vendorThreadsDir
                / "01_PWR__Acme"
                / "attachments"
                / "quote_scan.pdf"
            )
            pdf_p.parent.mkdir(parents=True, exist_ok=True)
            pdf_p.write_bytes(b"%PDF-1.4")
            extra_pdf = paths.domain_rfq_dir / "alert_scan.pdf"
            extra_pdf.write_bytes(b"%PDF-1.4")
            rel_extra = paths.formatRel(extra_pdf)

            paths.pendingPromptPath.parent.mkdir(parents=True, exist_ok=True)
            paths.pendingPromptPath.write_text(
                f"Thread 01_PWR__Acme\nATTACH {rel_extra} DIRECTLY\n",
                encoding="utf-8",
            )

            unsynced = pkg.inspectPrompt(recs, {})
            self.assertTrue(unsynced["ready_to_stage"])
            self.assertEqual(unsynced["actionable_keys"], ["01_PWR__Acme"])

            state = {
                "last_sync": "2026-12-07 10:00:00",
                "threads": {
                    "01_PWR__Acme": {
                        "status": "VENDOR_REPLIED_ACTION_NEEDED",
                        "messages": {
                            "1": {
                                "direction": "VENDOR_INBOUND",
                                "attachments": [
                                    {
                                        "filename": "quote_scan.pdf",
                                        "zero_text_pdf": True,
                                    }
                                ],
                            }
                        },
                    }
                },
            }
            inspected = pkg.inspectPrompt(recs, state)
            self.assertTrue(inspected["ready_to_stage"])
            self.assertEqual(len(inspected["scanned_pdf_alerts"]), 2)

    def test_resolveContext(self) -> None:
        """Verify finance/NEXT_STEPS discovery and 4 Neon / 4 Carbon tiers."""
        paths = self._ro_paths
        pdf_rel = paths.formatRel(self._ro_pdf)
        pkg = cli.CyclePackager(paths, self._ro_store, config=self._ro_cfg)
        ctx = pkg.resolveContext(scanned_pdfs=[pdf_rel], include_prompt=True)
        self.assertTrue("AGENTS.md" in ctx)
        self.assertTrue("demo/data/finance/bom.json" in ctx)
        self.assertTrue("demo/data/finance/compute_options.json" in ctx)
        self.assertTrue("demo/data/mail/NEXT_STEPS.md" in ctx)
        self.assertTrue(pdf_rel in ctx)
        self.assertTrue(paths.formatRel(paths.pendingPromptPath) in ctx)

        insp = pkg.inspectPrompt(self._ro_recs, {})
        spec = pkg.buildAttachSpec(ctx, insp)
        self.assertEqual(spec["target"], "new")
        self.assertEqual(spec["gear"], "HIGH")
        self.assertEqual(spec["tier"], "standard")
        self.assertEqual(spec["model"], "4 Neon")
        self.assertLessEqual(len(spec["pack_name"]), 20)
        prompt_txt = spec["prompt"]
        self.assertTrue(prompt_txt.startswith("[HIGH]\n"))
        self._assertLacks("\x60", prompt_txt)

        fr_spec = pkg.buildAttachSpec(ctx, insp, tier="frontier")
        self.assertEqual(fr_spec["tier"], "frontier")
        self.assertEqual(fr_spec["model"], "4 Carbon")
        self.assertEqual(fr_spec["gear"], "HIGH")
        with self.assertRaises(ValueError):
            pkg.resolveTierSpec("bogus")

    def test_enrichPrompt(self) -> None:
        """Verify idempotent PENDING_DRAFT_PROMPT.md BOM/12-SKU/NEXT_STEPS."""
        with tempfile.TemporaryDirectory() as tmp:
            paths, cfg, store, recs = _makeFixture(Path(tmp).resolve())
            fin_dir = paths.domainDataDir / "finance"
            fin_dir.mkdir(parents=True, exist_ok=True)
            (fin_dir / "bom.json").write_text(json.dumps({
                "bom_version": "v12",
                "categories": [{
                    "id": "pwr",
                    "items": [{
                        "bom_id": "BOM 5.1", "label": "2MW Gas CHP",
                        "total_usd": 400000, "rfq_id": "01_PWR",
                    }],
                }],
            }), encoding="utf-8")
            (fin_dir / "compute_options.json").write_text(json.dumps({
                "options": [{"sku_id": f"sku_{i:02d}", "gpus": 576} for i in range(12)]
            }), encoding="utf-8")
            paths.nextStepsJsonPath.write_text(json.dumps({
                "counts": {
                    "BALL_IN_OUR_COURT": 1, "VENDOR_STALLED_7D+": 0,
                    "UNANSWERED_QUESTIONS": 1, "QUOTE_VARIANCE_REVIEW": 1,
                    "stale_quotes_14d": 1,
                },
                "categories": {
                    "UNANSWERED_QUESTIONS": [{
                        "rfq_key": "01_PWR__Acme", "owner": "ours",
                        "question": "Confirm \x60600V\x60 paralleling?",
                    }]
                },
            }), encoding="utf-8")
            seed_prompt = "# DRAFT HEADER\n\n---\n\n## THREAD #1: 01_PWR__Acme\n"
            paths.pendingPromptPath.write_text(seed_prompt, encoding="utf-8")
            state = {
                "last_sync": "2026-12-16 10:00:00",
                "threads": {"01_PWR__Acme": {"status": "VENDOR_REPLIED_ACTION_NEEDED"}},
            }
            ledger = {
                "quotes": {
                    "01_PWR__Acme": {
                        "quoted_price_usd": 410000,
                        "notes": "Confirmed Nov 20 proposal",
                    }
                }
            }
            pkg = cli.CyclePackager(paths, store, config=cfg)
            now_ts = 1797422400.0
            pkg.enrichPrompt(recs, state, ledger=ledger, now_ts=now_ts, dry_run=True)
            self.assertEqual(
                paths.pendingPromptPath.read_text(encoding="utf-8"), seed_prompt
            )

            blk = pkg.enrichPrompt(recs, state, ledger=ledger, now_ts=now_ts)
            self._assertLacks("\x60", blk)
            disk_1 = paths.pendingPromptPath.read_text(encoding="utf-8")
            self._assertHas("BOM 5.1 2MW Gas CHP", disk_1)
            self._assertHas("12/12 SKUs", disk_1)
            self._assertHas("STALE_14D", disk_1)
            self._assertHas("Confirm '600V' paralleling?", disk_1)

            pkg.enrichPrompt(recs, state, ledger=ledger, now_ts=now_ts)
            disk_2 = paths.pendingPromptPath.read_text(encoding="utf-8")
            self.assertEqual(disk_1, disk_2)
            self.assertEqual(disk_2.count(pkg.ALIGNMENT_HEADING), 1)

    def test_packageCycle(self) -> None:
        """Verify packageCycle invokes sync_runner and writes atomic JSON."""
        sync_calls: List[Dict[str, Any]] = []

        def _syncRunner(
            _recs: List[dict], _all: List[dict], state: dict,
            _uids: dict, _ledger: dict, opts: Dict[str, Any],
        ) -> None:
            sync_calls.append(dict(opts))
            state["last_sync"] = "2026-12-07 11:00:00"

        with tempfile.TemporaryDirectory() as tmp:
            paths, cfg, store, recs = _makeFixture(Path(tmp).resolve())
            pkg = cli.CyclePackager(
                paths, store, config=cfg, sync_runner=_syncRunner
            )
            state: dict = {"threads": {}}
            out_p, payload = pkg.packageCycle(
                recs, recs, state, {}, {"quotes": {}},
                run_sync=True, sync_opts={"newer_than_days": 30},
                now_ts=1765100000.0,
            )
            self.assertTrue(out_p.is_file())
            self.assertEqual(len(sync_calls), 1)
            self.assertEqual(sync_calls[0]["newer_than_days"], 30)
            self.assertTrue(payload["synced"])
            self.assertEqual(payload["tier"], "standard")
            self.assertEqual(payload["model"], "4 Neon")
            self.assertEqual(payload["last_sync"], "2026-12-07 11:00:00")
            self.assertEqual(
                payload["post_ingest"]["cockpit_command"], "rfq demo cockpit"
            )

    def test_dispatchCli(self) -> None:
        """Verify syncCliFlags, registerCli, and dispatchCli --tier routing."""
        vflags = {"--only"}
        cmds = cli.CyclePackager.syncCliFlags(("status",), vflags)
        self.assertEqual(cmds, ("status", "cockpit", "prep-cycle"))
        self.assertTrue(
            "--role" in vflags and "--out" in vflags and "--tier" in vflags
        )

        def _shared() -> argparse.ArgumentParser:
            p = argparse.ArgumentParser(add_help=False)
            p.add_argument("--stalled", type=int, default=5)
            return p

        parser = argparse.ArgumentParser(prog="rfq demo")
        sub = parser.add_subparsers(dest="subcommand")
        cli.CyclePackager.registerCli(
            parser, sub, _shared, argparse.RawDescriptionHelpFormatter
        )

        with tempfile.TemporaryDirectory() as tmp:
            paths, cfg, store, recs = _makeFixture(Path(tmp).resolve())
            c_args = parser.parse_args(["cockpit", "--role", "advisor"])
            c_buf = io.StringIO()
            with mock.patch("sys.stdout", c_buf):
                c_out = cli.CyclePackager.dispatchCli(
                    c_args, paths, cfg, store, recs, recs,
                    {"threads": {}}, {}, {"quotes": {}},
                )
            self.assertTrue(c_out.is_file())
            self._assertHas("Output: demo/data/mail/cockpit_summary.json", c_buf.getvalue())
            c_doc = json.loads(c_out.read_text(encoding="utf-8"))
            self.assertEqual(c_doc["role"], "advisor")
            self.assertTrue(c_doc["redacted"])

            p_args = parser.parse_args(["prep-cycle", "--tier", "frontier"])
            p_buf = io.StringIO()
            with mock.patch("sys.stdout", p_buf):
                p_out = cli.CyclePackager.dispatchCli(
                    p_args, paths, cfg, store, recs, recs,
                    {"threads": {}}, {}, {"quotes": {}},
                )
            self._assertHas("Output: demo/data/mail/pending_gemini_cycle.json", p_buf.getvalue())
            p_doc = json.loads(p_out.read_text(encoding="utf-8"))
            self.assertEqual(p_doc["attach_spec"]["tier"], "frontier")
            self.assertEqual(p_doc["attach_spec"]["model"], "4 Carbon")

            bad_tier = parser.parse_args(["prep-cycle", "--tier", "bogus"])
            with mock.patch("sys.stderr", io.StringIO()):
                with self.assertRaises(SystemExit) as tier_err:
                    cli.CyclePackager.dispatchCli(
                        bad_tier, paths, cfg, store, recs, recs,
                        {"threads": {}}, {}, {"quotes": {}},
                    )
            self.assertEqual(tier_err.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
