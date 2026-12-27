"""Unit tests for mxy.mail.status.CockpitExporter and status legacy shims."""

"""Unit tests for mxy.mail.status.CockpitExporter Gate-1 viability JSON."""

import json
from pathlib import Path
import tempfile
import unittest

from mxy.mail import core  # Paths, ProjectConfig, StateStore
from mxy.mail import status  # CockpitExporter, QuoteClassifier, Reporter

CUR = "\x24"


def _makeExporter(root: Path) -> status.CockpitExporter:
    """Create Paths, StateStore, and CockpitExporter in TempDir."""
    paths = core.Paths(projects_root=root, domain_project="demo")
    paths.ensureDirs()
    paths.configPath.write_text(
        json.dumps(
            {
                "project_slug": "demo",
                "report_title": "Demo Microgrid",
                "currency": "USD",
                "gmail_user": "alex@example.com",
                "package_baselines": {
                    "01_CHP": {
                        "bom_ids": "BOM-01",
                        "baseline_usd": 500000.0,
                        "desc": "CHP Generators",
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    cfg = core.ProjectConfig.load(paths.configPath, domain_project="demo")
    store = core.StateStore(paths, config=cfg)
    return status.CockpitExporter(paths, store, config=cfg)


def _sampleRecords() -> list:
    """Build quoted, unread-reply, and bounced vendor records for cockpit."""
    return [
        {
            "key": "01_CHP__acme",
            "rfq_id": "01_CHP",
            "package_category_title": "CHP Generators",
            "vendor_slug": "Acme",
            "vendor_name": "Acme Power",
            "mode": "rfq",
            "configured_emails": ["sales@acme.test"],
            "phones": "403-555-0100",
            "all_package_items": ["2MW CHP Unit"],
            "scoped_item_numbers": [1],
            "bom_items": [
                {
                    "item_num": 1,
                    "bom_id": "BOM-01A",
                    "short_label": "2MW CHP Unit",
                    "predicted_amount": 500000.0,
                }
            ],
        },
        {
            "key": "01_CHP__beta",
            "rfq_id": "01_CHP",
            "package_category_title": "CHP Generators",
            "vendor_slug": "Beta",
            "vendor_name": "Beta Engines",
            "mode": "rfq",
            "configured_emails": ["rep@beta.test"],
            "phones": "403-555-0200",
            "all_package_items": ["2MW CHP Unit"],
            "scoped_item_numbers": [1],
        },
    ]


class TestCockpitExporter(unittest.TestCase):
    """Verify Gate-1 cockpit payload, advisor OPSEC redaction, and shims."""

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

    def test_validateRole(self) -> None:
        """Verify role validation, funnel buckets, and email redaction."""
        cls = status.CockpitExporter
        self.assertEqual(
            status.Reporter.formatMoney(1000.0, "USD"),
            f"{CUR}1,000 USD",
        )
        self.assertEqual(cls.validateRole(" Advisor "), "advisor")
        with self.assertRaises(ValueError):
            cls.validateRole("guest")

        self.assertEqual(
            cls.classifyBucket("BOUNCED_UNREACHED", "none"), "bounced"
        )
        self.assertEqual(
            cls.classifyBucket("VENDOR_REPLIED_ACTION_NEEDED", "full"),
            "replied_needs_response",
        )
        self.assertEqual(cls.classifyBucket("SENT_WAITING", "full"), "quoted")
        self.assertEqual(
            cls.classifyBucket("NOT_SENT", "none"), "not_contacted"
        )
        self.assertEqual(cls.classifyBucket("SENT_WAITING", "none"), "sent")

        redacted = cls.redactEmails("Email rep@beta.test or alex@example.com")
        self._assertLacks("rep@beta.test", redacted)
        self._assertHas(cls.REDACTED_EMAIL_TOKEN, redacted)

    def test_buildPayload_redaction(self) -> None:
        """Verify root cockpit pricing/actions and advisor OPSEC redaction."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            exporter = _makeExporter(root)
            self.assertIsInstance(exporter.reporter, status.Reporter)
            recs = _sampleRecords()
            now_ts = status.QuoteClassifier.parseDateTs("2026-12-07 12:00:00")
            state: dict = {"last_sync": "2026-12-07 11:50:00", "threads": {}}
            t1 = core.StateStore.initThreadState(state, recs[0])
            t1["status"] = "SENT_WAITING"
            t1["delivered_emails"] = ["sales@acme.test"]

            t2 = core.StateStore.initThreadState(state, recs[1])
            t2["status"] = "BOUNCED_UNREACHED"
            t2["bounced_emails"] = {"rep@beta.test": "550 User unknown"}

            ledger = {
                "quotes": {
                    "01_CHP__acme": {
                        "quote_scope": "full",
                        "quoted_price_usd": 480000.0,
                        "quoted_price_raw": f"{CUR}480,000 USD",
                        "notes": "Includes controls",
                    }
                }
            }
            summaries = {
                "summaries": {
                    "01_CHP__beta": {
                        "open_items": "Verify replacement for rep@beta.test"
                    }
                }
            }

            root_doc = exporter.buildPayload(
                recs,
                state,
                ledger,
                role="root",
                now_ts=now_ts,
                thread_summaries=summaries,
            )
            self.assertFalse(root_doc["redacted"])
            self.assertEqual(root_doc["funnel_totals"]["quoted"], 1)
            self.assertEqual(root_doc["funnel_totals"]["bounced"], 1)
            self.assertEqual(root_doc["packages"][0]["quoted_mid"], 480000.0)
            self.assertEqual(len(root_doc["next_actions"]), 1)
            self.assertEqual(
                root_doc["next_actions"][0]["action_type"], "call_bounced"
            )
            root_doc["next_actions"][0][
                "gmail_url"
            ] = "https://mail.google.com/mail/?authuser=alex@example.com"

            adv_doc = exporter.projectForRole(root_doc, "advisor")
            self.assertTrue(adv_doc["redacted"])
            self.assertIsNone(adv_doc["packages"][0]["quoted_mid"])
            self.assertEqual(
                adv_doc["packages"][0]["variance_str"],
                exporter.REDACTED_TOKEN,
            )
            v0 = adv_doc["packages"][0]["vendors"][0]
            self.assertIsNone(v0["quote_amount"])
            self.assertEqual(v0["emails"], [])
            act0 = adv_doc["next_actions"][0]
            self.assertEqual(act0["emails"], [])
            self._assertLacks("rep@beta.test", act0["open_questions"])
            self._assertHas(
                exporter.REDACTED_EMAIL_TOKEN, act0["open_questions"]
            )
            self._assertLacks("rep@beta.test", act0["call_script"])
            self._assertLacks("alex@example.com", act0["gmail_url"])
            self._assertHas(exporter.REDACTED_EMAIL_TOKEN, act0["gmail_url"])

    def test_buildPayload_finance(self) -> None:
        """Verify finance/{bom,compute_options}.json, >14d stale, and NEXT_STEPS."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            exporter = _makeExporter(root)
            paths = exporter.paths
            fin_dir = paths.domainDataDir / "finance"
            fin_dir.mkdir(parents=True, exist_ok=True)
            (fin_dir / "bom.json").write_text(
                json.dumps(
                    {
                        "bom_version": "v12",
                        "categories": [
                            {
                                "id": "chp",
                                "items": [
                                    {
                                        "bom_id": "BOM-01B",
                                        "label": "Cold-Start Preheat",
                                        "total_usd": 35000,
                                        "rfq_id": "01_CHP",
                                    }
                                ],
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            (fin_dir / "compute_options.json").write_text(
                json.dumps(
                    {
                        "options": [
                            {"sku_id": f"sku_{i:02d}", "gpus": 576}
                            for i in range(12)
                        ]
                    }
                ),
                encoding="utf-8",
            )
            paths.nextStepsMdPath.write_text(
                "# RFQ Next-Steps Rollup\n\n"
                "## 3. UNANSWERED_QUESTIONS\n\n"
                "1. **[OURS] 01_CHP__beta (transcript_dag):** "
                "Confirm 600V switchgear tie with rep@beta.test?\n",
                encoding="utf-8",
            )
            ana_p = paths.analysisPath("01_CHP__acme")
            ana_p.parent.mkdir(parents=True, exist_ok=True)
            ana_p.write_text(
                "[RECORDS_JSONL]\n"
                + json.dumps(
                    {
                        "kind": "QA",
                        "question": "Clarify SCR urea tank lead time with sales@acme.test?",
                        "status": "open",
                    }
                )
                + "\n[/RECORDS_JSONL]\n",
                encoding="utf-8",
            )

            recs = _sampleRecords()
            now_ts = status.QuoteClassifier.parseDateTs("2026-12-16 12:00:00")
            state = {
                "last_sync": "2026-12-16 11:30:00",
                "threads": {
                    "01_CHP__acme": {
                        "status": "SENT_WAITING",
                        "delivered_emails": ["sales@acme.test"],
                    },
                    "01_CHP__beta": {
                        "status": "VENDOR_REPLIED_ACTION_NEEDED",
                        "delivered_emails": ["rep@beta.test"],
                    },
                },
            }
            ledger = {
                "quotes": {
                    "01_CHP__acme": {
                        "quote_scope": "full",
                        "quoted_price_usd": 495000.0,
                        "quoted_price_raw": f"{CUR}495,000 USD",
                        "notes": "Confirmed Nov 20 turnkey proposal",
                    }
                }
            }
            doc = exporter.buildPayload(
                recs,
                state,
                ledger,
                role="root",
                now_ts=now_ts,
                thread_summaries={"summaries": {}},
            )
            fa = doc["finance_alignment"]
            self.assertTrue(fa["bom_exists"])
            self.assertTrue(fa["compute_options_exists"])
            self.assertTrue(fa["next_steps_md_exists"])
            self.assertEqual(fa["total_compute_skus"], 12)
            self.assertEqual(fa["stale_quotes_count"], 1)

            vendors = {v["key"]: v for v in doc["packages"][0]["vendors"]}
            v_acme = vendors["01_CHP__acme"]
            self.assertTrue("BOM-01A" in v_acme["bom_item_ids"])
            self.assertTrue("BOM-01B" in v_acme["bom_item_ids"])
            self.assertEqual(
                v_acme["compute_sku_coverage"]["coverage_label"], "12/12 SKUs"
            )
            self.assertEqual(v_acme["quote_date"], "2026-11-20")
            self.assertGreater(v_acme["quote_age_days"], 14)
            self.assertTrue(v_acme["quote_stale"])
            self.assertEqual(len(v_acme["unanswered_questions"]), 1)

            act = doc["next_actions"][0]
            self.assertEqual(act["key"], "01_CHP__beta")
            self.assertEqual(
                act["compute_sku_coverage"]["coverage_label"], "12/12 SKUs"
            )
            self.assertEqual(len(act["unanswered_questions"]), 1)
            self._assertHas("rep@beta.test", act["unanswered_questions"][0])

            adv = exporter.projectForRole(doc, "advisor")
            adv_acme = adv["packages"][0]["vendors"][0]
            self._assertLacks(
                "sales@acme.test", adv_acme["unanswered_questions"][0]
            )
            self._assertHas(
                exporter.REDACTED_EMAIL_TOKEN,
                adv_acme["unanswered_questions"][0],
            )
            self._assertLacks(
                "rep@beta.test", adv["next_actions"][0]["unanswered_questions"][0]
            )

    def test_exportCockpit(self) -> None:
        """Verify exportCockpit and snake_case wrappers persist JSON file."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            exporter = _makeExporter(root)
            recs = _sampleRecords()
            now_ts = status.QuoteClassifier.parseDateTs("2026-12-07 12:00:00")
            out_path, payload = exporter.export_cockpit(
                recs,
                {"threads": {}},
                {"quotes": {}},
                role="family",
                now_ts=now_ts,
                thread_summaries={"summaries": {}},
            )
            self.assertEqual(out_path, exporter.default_output_path())
            self.assertTrue(out_path.is_file())
            on_disk = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(on_disk["role"], "family")
            self.assertFalse(payload["redacted"])


if __name__ == "__main__":
    unittest.main()
