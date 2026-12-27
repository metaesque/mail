"""Unit tests for mxy.mail.status.NextStepsCompiler offline rollup compiler."""

import argparse
import io
import json
from pathlib import Path
import tempfile
from typing import Dict, List, Tuple
from unittest import mock
import unittest

from mxy.mail import cli  # PackageAudit
from mxy.mail import core  # Paths, ProjectConfig, StateStore
from mxy.mail import message  # TranscriptCompiler
from mxy.mail import status  # NextStepsCompiler, QuoteClassifier

CUR = "\x24"


def _seedCampaign(
    root: Path, slug: str = "hcip"
) -> Tuple[core.Paths, core.ProjectConfig, core.StateStore, List[dict]]:
    """Seed an isolated TemporaryDirectory campaign with 4 vendor records."""
    paths = core.Paths(projects_root=root, domain_project=slug)
    paths.ensureDirs()
    paths.configPath.write_text(
        json.dumps(
            {
                "project_slug": slug,
                "report_title": "HCIP Sovereign Microgrid",
                "currency": "USD",
                "gmail_user": "wade@hq.example.com",
                "sender_display": "Wade Holst <wade@hq.example.com>",
                "package_baselines": {
                    "01_CHP": {
                        "bom_ids": "BOM-01",
                        "baseline_usd": 1000000.0,
                        "desc": "Gas CHP Package",
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    cfg = core.ProjectConfig.load(paths.configPath, domain_project=slug)
    store = core.StateStore(paths, config=cfg)
    recs = [
        {
            "key": "01_CHP__Finning",
            "rfq_id": "01_CHP",
            "vendor_name": "Finning Canada",
            "mode": "rfq",
            "configured_emails": ["jane@finning.com"],
            "phones": "403-555-0101",
            "all_package_items": ["2MW CHP Unit"],
            "scoped_item_numbers": [1],
        },
        {
            "key": "01_CHP__Waterous",
            "rfq_id": "01_CHP",
            "vendor_name": "Waterous Power",
            "mode": "rfq",
            "configured_emails": ["rep@waterous.com"],
            "phones": "403-555-0102",
            "all_package_items": ["2MW CHP Unit"],
            "scoped_item_numbers": [1],
        },
        {
            "key": "01_CHP__Simson",
            "rfq_id": "01_CHP",
            "vendor_name": "Simson Maxwell",
            "mode": "rfq",
            "configured_emails": ["bid@simson.com"],
            "phones": "403-555-0103",
            "all_package_items": ["2MW CHP Unit", "Switchgear"],
            "scoped_item_numbers": [1, 2],
        },
        {
            "key": "01_CHP__Parked",
            "rfq_id": "01_CHP",
            "vendor_name": "Parked Vendor",
            "mode": "rfq",
            "configured_emails": ["info@parked.com"],
            "all_package_items": ["2MW CHP Unit"],
            "scoped_item_numbers": [1],
        },
    ]
    return paths, cfg, store, recs


class TestNextStepsCompiler(unittest.TestCase):
    """Verify DAG parsing, 4-bucket next-step classification, and CLI output."""

    @classmethod
    def setUpClass(cls) -> None:
        """Create shared read-only finance and DAG fixture for rollup tests."""
        cls._ro_tmp = tempfile.TemporaryDirectory()
        cls._ro_root = Path(cls._ro_tmp.name).resolve()
        (
            cls._ro_paths,
            cls._ro_cfg,
            cls._ro_store,
            cls._ro_recs,
        ) = _seedCampaign(cls._ro_root)
        fin_dir = cls._ro_paths.domainDataDir / "finance"
        fin_dir.mkdir(parents=True, exist_ok=True)
        (fin_dir / "bom.json").write_text(
            json.dumps({
                "bom_version": "v12",
                "categories": [{
                    "id": "chp",
                    "items": [{
                        "bom_id": "BOM 5.1",
                        "label": "2MW Gas CHP",
                        "total_usd": 1000000,
                        "rfq_id": "01_CHP",
                    }],
                }],
            }),
            encoding="utf-8",
        )
        (fin_dir / "compute_options.json").write_text(
            json.dumps({
                "options": [
                    {"sku_id": f"sku_{i:02d}", "gpus": 576} for i in range(12)
                ]
            }),
            encoding="utf-8",
        )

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

    def test_parseTranscript_dag(self) -> None:
        """Verify YAML frontmatter, RFC 822 DAG edges, and bare-ack filtering."""
        auditor = cli.PackageAudit()
        mod_p = auditor.lib_pkg_dir / "status" / "NextStepsCompiler.py"
        self.assertEqual(auditor.inspectImports(mod_p), [])
        self.assertEqual(auditor.inspectClassSpans(mod_p, strict_span=True), [])

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths, cfg, _, recs = _seedCampaign(root)
            tx_comp = message.TranscriptCompiler(paths, config=cfg)
            t1 = status.QuoteClassifier.parseDateTs("2026-12-01 08:00:00")
            t2 = status.QuoteClassifier.parseDateTs("2026-12-02 09:00:00")
            t3 = status.QuoteClassifier.parseDateTs("2026-12-02 10:00:00")
            tx_comp.writeTranscript(
                recs[0],
                emails=[
                    {
                        "message_id": "<m1@hq.example.com>", "direction": "WADE_OUTBOUND",
                        "timestamp": t1, "date": "2026-12-01 08:00",
                        "subject": "RFQ - 2MW CHP",
                        "delta_body": "Please quote 2MW CHP genset.",
                    },
                    {
                        "message_id": "<m2@finning.com>", "in_reply_to": "<m1@hq.example.com>",
                        "direction": "VENDOR_INBOUND", "timestamp": t2,
                        "date": "2026-12-02 09:00", "subject": "Re: RFQ - 2MW CHP",
                        "delta_body": "Can you confirm 600V or 4160V bus tie?",
                    },
                    {
                        "message_id": "<m3@finning.com>", "in_reply_to": "<m2@finning.com>",
                        "direction": "VENDOR_INBOUND", "timestamp": t3,
                        "date": "2026-12-02 10:00", "subject": "Re: RFQ - 2MW CHP",
                        "delta_body": "Thanks!",
                    },
                ],
                last_analyzed_node_id="n0001",
            )
            v_dir = paths.vendorThreadsDir / recs[0]["key"]
            dag = status.NextStepsCompiler.parseTranscript(v_dir)
            self.assertTrue(dag["has_transcript"])
            self.assertEqual(len(dag["nodes"]), 3)
            self.assertEqual(dag["last_substantive_node_id"], "n0002")
            self.assertTrue(dag["nodes"][1]["is_substantive"])
            self.assertFalse(dag["nodes"][2]["is_substantive"])
            self.assertTrue({"from": "n0001", "to": "n0002"} in dag["edges"])

    def test_parseTranscript_fallback(self) -> None:
        """Verify dispatch-state fallback nodes, call logs, and OOO noise."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            t_state = {
                "messages": {
                    "1": {
                        "message_id": "<s1@hq.example.com>", "direction": "WADE_OUTBOUND",
                        "timestamp": 100.0, "date": "2026-12-01 08:00",
                        "delta_body": "Could you confirm CSA UL listing?",
                    },
                    "2": {
                        "message_id": "<s2@vendor.com>", "in_reply_to": "<s1@hq.example.com>",
                        "direction": "VENDOR_OOO", "timestamp": 120.0,
                        "date": "2026-12-01 08:05",
                        "delta_body": "Out of office until Monday.",
                    },
                }
            }
            calls = [{
                "filename": "log_20261202.md", "timestamp": 150.0,
                "date": "2026-12-02 09:00",
                "text": "Left voicemail regarding CSA UL listing.",
            }]
            dag = status.NextStepsCompiler.parseTranscript(
                root / "missing_vendor", t_state=t_state, call_logs=calls
            )
            self.assertFalse(dag["has_transcript"])
            self.assertEqual(len(dag["nodes"]), 3)
            self.assertEqual(dag["last_substantive_node_id"], "n0003")
            self.assertEqual(dag["nodes"][0]["actor"], "ours")
            self.assertEqual(dag["nodes"][1]["actor"], "noise")
            self.assertEqual(dag["nodes"][2]["kind"], "CALL_LOG")

    def _seedFourCategoryData(
        self, paths: core.Paths, cfg: core.ProjectConfig, recs: List[dict]
    ) -> Tuple[float, Dict[str, object], Dict[str, object]]:
        """Seed Finning, Waterous, Simson, and Parked threads for rollup."""
        tx_comp = message.TranscriptCompiler(paths, config=cfg)
        now_ts = status.QuoteClassifier.parseDateTs("2026-12-14 12:00:00")
        d_dec01 = status.QuoteClassifier.parseDateTs("2026-12-01 09:00:00")
        d_dec11 = status.QuoteClassifier.parseDateTs("2026-12-11 15:00:00")

        tx_comp.writeTranscript(
            recs[0],
            emails=[
                {
                    "message_id": "<f1@hq.example.com>",
                    "direction": "WADE_OUTBOUND",
                    "timestamp": d_dec01,
                    "date": "2026-12-01 09:00",
                    "delta_body": "Initial CHP RFQ.",
                },
                {
                    "message_id": "<f2@finning.com>",
                    "in_reply_to": "<f1@hq.example.com>",
                    "direction": "VENDOR_INBOUND",
                    "timestamp": d_dec11,
                    "date": "2026-12-11 15:00",
                    "subject": "Re: Gas CHP Voltage",
                    "delta_body": "Budgetary ROM is 1.28M USD. Do you require SCR?",
                },
            ],
            last_analyzed_node_id="n0001",
        )
        paths.analysisPath(recs[0]["key"]).write_text(
            "---\nlast_analyzed_node_id: \"n0001\"\n---\n"
            "## 1. Executive Summary\n* Reviewing SCR.\n\n"
            "[RECORDS_JSONL]\n"
            + json.dumps(
                {"kind": "QA", "question": "Confirm \x60SCR\x60 NOx target?", "owner": "ours"}
            )
            + "\n"
            + json.dumps(
                {"kind": "QUOTE", "price": f"{CUR}1,280,000 USD", "summary": "Unpromoted Layer-A ROM"}
            )
            + "\n[/RECORDS_JSONL]\n",
            encoding="utf-8",
        )
        tx_comp.writeTranscript(
            recs[1],
            emails=[
                {
                    "message_id": "<w1@hq.example.com>",
                    "direction": "WADE_OUTBOUND",
                    "timestamp": d_dec01,
                    "date": "2026-12-01 09:00",
                    "delta_body": "Can you share firm lead time for 2MW CHP?",
                },
                {
                    "message_id": "<w2@waterous.com>",
                    "in_reply_to": "<w1@hq.example.com>",
                    "direction": "VENDOR_INBOUND",
                    "timestamp": d_dec01 + 3600.0,
                    "date": "2026-12-01 10:00",
                    "delta_body": "Received, thanks!",
                },
            ],
            last_analyzed_node_id="n0001",
        )
        state: Dict[str, object] = {
            "last_sync": "2026-12-14 11:45:00",
            "threads": {
                "01_CHP__Finning": {"status": "VENDOR_REPLIED_ACTION_NEEDED"},
                "01_CHP__Waterous": {"status": "SENT_WAITING", "delivered_emails": ["rep@waterous.com"]},
                "01_CHP__Simson": {"status": "SENT_WAITING", "delivered_emails": ["bid@simson.com"]},
                "01_CHP__Parked": {"status": "COMPLETE_FOR_NOW"},
            },
        }
        ledger: Dict[str, object] = {
            "quotes": {
                "01_CHP__Simson": {
                    "quote_scope": "full",
                    "quoted_price_usd": 1300000.0,
                    "quoted_price_raw": f"{CUR}1,300,000 USD",
                }
            }
        }
        return now_ts, state, ledger

    def test_compileRollup_ranked(self) -> None:
        """Verify BALL_IN_OUR_COURT, STALLED_7D+, QUESTIONS, and VARIANCE."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths, cfg, store, recs = _seedCampaign(root)
            now_ts, state, ledger = self._seedFourCategoryData(paths, cfg, recs)
            compiler = status.NextStepsCompiler(paths, store=store, config=cfg)
            rollup = compiler.compileRollup(
                recs, state=state, ledger=ledger, now_ts=now_ts
            )
            cats = rollup["categories"]
            self.assertEqual(rollup["counts"]["parked_threads"], 1)
            self.assertEqual(
                [x["rfq_key"] for x in cats["BALL_IN_OUR_COURT"]],
                ["01_CHP__Finning"],
            )
            self.assertTrue(cats["BALL_IN_OUR_COURT"][0]["needs_synthesis"])
            self.assertEqual(
                [x["rfq_key"] for x in cats["VENDOR_STALLED_7D+"]],
                ["01_CHP__Waterous"],
            )
            self.assertEqual(cats["VENDOR_STALLED_7D+"][0]["days_stalled"], 13)

            qs = cats["UNANSWERED_QUESTIONS"]
            self.assertGreaterEqual(len(qs), 3)
            self.assertEqual(qs[0]["owner"], "ours")
            self.assertEqual(qs[0]["rfq_key"], "01_CHP__Finning")

            vars_l = cats["QUOTE_VARIANCE_REVIEW"]
            self.assertEqual(
                [x["rfq_key"] for x in vars_l],
                ["01_CHP__Simson", "01_CHP__Finning"],
            )
            self.assertTrue("high_baseline_variance" in vars_l[0]["triggers"])
            self.assertTrue(
                "unreconciled_synthesis_quote" in vars_l[1]["triggers"]
            )

    def test_writeRollup(self) -> None:
        """Verify NEXT_STEPS.md and next_steps.json persist with zero backticks."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths, cfg, store, recs = _seedCampaign(root)
            now_ts = status.QuoteClassifier.parseDateTs("2026-12-14 12:00:00")
            summaries = {
                "summaries": {
                    "01_CHP__Finning": {
                        "open_questions": ["Verify \x60CSA\x60 field inspection?"]
                    }
                }
            }
            state = {
                "threads": {
                    "01_CHP__Finning": {"status": "VENDOR_REPLIED_ACTION_NEEDED"}
                }
            }
            compiler = status.NextStepsCompiler(paths, store=store, config=cfg)
            dry = compiler.writeRollup(
                recs, state=state, ledger={"quotes": {}},
                summaries=summaries, dry_run=True, now_ts=now_ts,
            )
            self.assertEqual(dry["status"], "dry_run_ready")
            self.assertFalse(dry["md_path"].exists())

            res = compiler.writeRollup(
                recs, state=state, ledger={"quotes": {}},
                summaries=summaries, now_ts=now_ts,
            )
            self.assertEqual(res["md_rel"], "hcip/data/mail/NEXT_STEPS.md")
            self.assertEqual(res["json_rel"], "hcip/data/mail/next_steps.json")
            self.assertTrue(res["md_path"].is_file() and res["json_path"].is_file())
            md_disk = res["md_path"].read_text(encoding="utf-8")
            self._assertLacks("\x60", md_disk)
            self._assertHas("BALL_IN_OUR_COURT", md_disk)
            self._assertHas("Verify 'CSA' field inspection?", md_disk)
            js_disk = json.loads(res["json_path"].read_text(encoding="utf-8"))
            self.assertEqual(js_disk["schema_version"], "1.0")

    def test_dispatchCli(self) -> None:
        """Verify CLI registration, dry-run mode, and Output stdout lines."""
        vflags = {"--only"}
        cmds = status.NextStepsCompiler.syncCliFlags(("status",), vflags)
        self.assertEqual(cmds, ("status", "next-steps"))
        self.assertTrue("--project" in vflags and "--variance-pct" in vflags)

        parser = argparse.ArgumentParser(prog="rfq")
        sub = parser.add_subparsers(dest="subcommand")
        status.NextStepsCompiler.registerCli(
            sub, lambda: argparse.ArgumentParser(add_help=False),
            argparse.RawDescriptionHelpFormatter,
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths, cfg, store, recs = _seedCampaign(root, slug="hays")
            args = parser.parse_args(
                ["next-steps", "--project", "hays", "--variance-pct", "20"]
            )
            out_buf = io.StringIO()
            with mock.patch("sys.stdout", out_buf):
                status.NextStepsCompiler.dispatchCli(
                    args, paths, cfg, store, recs, {"threads": {}}, {"quotes": {}}
                )
            stdout = out_buf.getvalue()
            self._assertHas("Output: hays/data/mail/NEXT_STEPS.md", stdout)
            self._assertHas("Output: hays/data/mail/next_steps.json", stdout)

            bad = parser.parse_args(["next-steps", "--variance-pct", "0"])
            with mock.patch("sys.stderr", io.StringIO()):
                with self.assertRaises(SystemExit) as ctx_err:
                    status.NextStepsCompiler.dispatchCli(
                        bad, paths, cfg, store, recs, {}, {}
                    )
            self.assertEqual(ctx_err.exception.code, 2)

    def test_compileRollup_finance(self) -> None:
        """Verify finance/bom.json, 12-SKU coverage, and >14d stale trigger."""
        paths = self._ro_paths
        cfg = self._ro_cfg
        store = self._ro_store
        recs = self._ro_recs
        now_ts = status.QuoteClassifier.parseDateTs("2026-12-16 12:00:00")
        state = {
            "threads": {
                "01_CHP__Finning": {"status": "VENDOR_REPLIED_ACTION_NEEDED"},
                "01_CHP__Simson": {
                    "status": "SENT_WAITING",
                    "delivered_emails": ["bid@simson.com"],
                },
            }
        }
        ledger = {
            "last_updated": "2026-12-07 13:00:00",
            "quotes": {
                "01_CHP__Simson": {
                    "quote_scope": "full",
                    "quoted_price_usd": 1000000.0,
                    "quoted_price_raw": f"{CUR}1,000,000 USD",
                    "notes": "Confirmed Nov 23 firm quote",
                }
            },
        }
        summaries = {
            "summaries": {
                "01_CHP__Finning": {"open_questions": ["Confirm 600V bus?"]}
            }
        }
        compiler = status.NextStepsCompiler(paths, store=store, config=cfg)
        res = compiler.writeRollup(
            recs[:3],
            state=state,
            ledger=ledger,
            summaries=summaries,
            dry_run=True,
            now_ts=now_ts,
        )
        doc = res["payload"]
        self.assertEqual(doc["finance_alignment"]["total_compute_skus"], 12)
        self.assertEqual(doc["counts"]["stale_quotes_14d"], 1)
        ball0 = doc["categories"]["BALL_IN_OUR_COURT"][0]
        self.assertTrue("BOM 5.1" in ball0["bom_item_ids"])
        self.assertEqual(
            ball0["compute_sku_coverage"]["coverage_label"], "12/12 SKUs"
        )
        self.assertEqual(ball0["unanswered_questions"], ["Confirm 600V bus?"])
        var0 = doc["categories"]["QUOTE_VARIANCE_REVIEW"][0]
        self.assertEqual(var0["rfq_key"], "01_CHP__Simson")
        self.assertTrue(
            var0["quote_stale"] and "stale_quote_14d" in var0["triggers"]
        )
        self._assertLacks("\x60", res["markdown"])
        self._assertHas("12/12 SKUs", res["markdown"])
        self._assertHas("STALE_14D", res["markdown"])

    def test_analyzeThread_workspace(self) -> None:
        """Verify cached Workspace outbound flips court to AWAITING_VENDOR."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths, cfg, store, recs = _seedCampaign(root)
            now_ts = status.QuoteClassifier.parseDateTs("2026-12-16 12:00:00")
            t1 = status.QuoteClassifier.parseDateTs("2026-12-01 09:00:00")
            t2 = status.QuoteClassifier.parseDateTs("2026-12-05 10:00:00")
            state = {
                "threads": {
                    "01_CHP__Finning": {
                        "status": "VENDOR_REPLIED_ACTION_NEEDED",
                        "messages": {
                            "1": {
                                "message_id": "<v1@finning.com>",
                                "from": "Estimator <jane@finning.com>",
                                "to": "inquiries@haysinnovation.ca",
                                "cc": "family@haysinnovation.ca",
                                "direction": "VENDOR_INBOUND",
                                "timestamp": t1,
                                "date": "2026-12-01 09:00",
                                "delta_body": "Need site elevation details.",
                            },
                            "2": {
                                "message_id": "<ws2@haysinnovation.ca>",
                                "from": "Sherry Holst <sherry@haysinnovation.ca>",
                                "to": "jane@finning.com",
                                "cc": "todd@haysinnovation.ca, wade@metaxy.org",
                                "direction": "VENDOR_INBOUND",
                                "timestamp": t2,
                                "date": "2026-12-05 10:00",
                                "delta_body": "Site elevation is 790m ASL.",
                            },
                        },
                    },
                    "01_CHP__Waterous": {
                        "status": "SENT_WAITING",
                        "messages": {
                            "1": {
                                "message_id": "<ws1@haysinnovation.ca>",
                                "from": "Wade Holst <wade@haysinnovation.ca>",
                                "to": "rep@waterous.com",
                                "cc": "admin@haysinnovation.ca",
                                "direction": "WADE_OUTBOUND",
                                "timestamp": t1,
                                "date": "2026-12-01 09:00",
                                "delta_body": "Please confirm 2MW CHP lead time.",
                            },
                            "2": {
                                "message_id": "<v2@waterous.com>",
                                "from": "rep@waterous.com",
                                "to": "inquiries@haysinnovation.ca",
                                "cc": "family@haysinnovation.ca",
                                "direction": "VENDOR_INBOUND",
                                "timestamp": t2,
                                "date": "2026-12-05 10:00",
                                "delta_body": "Lead time is 28 weeks; confirm bus voltage?",
                            },
                        },
                    },
                }
            }
            compiler = status.NextStepsCompiler(paths, store=store, config=cfg)
            fin_info = compiler.analyzeThread(recs[0], state, {}, now_ts)
            wat_info = compiler.analyzeThread(recs[1], state, {}, now_ts)
            self.assertEqual(fin_info["court"], "AWAITING_VENDOR")
            self.assertFalse(fin_info["ball_ours"])
            self.assertEqual(wat_info["court"], "BALL_IN_OUR_COURT")
            self.assertTrue(wat_info["ball_ours"])

            rollup = compiler.compileRollup(
                recs[:2], state=state, ledger={"quotes": {}}, now_ts=now_ts
            )
            cats = rollup["categories"]
            self.assertEqual(
                [x["rfq_key"] for x in cats["BALL_IN_OUR_COURT"]],
                ["01_CHP__Waterous"],
            )
            self.assertEqual(
                [x["rfq_key"] for x in cats["VENDOR_STALLED_7D+"]],
                ["01_CHP__Finning"],
            )


if __name__ == "__main__":
    unittest.main()
