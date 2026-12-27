"""Unit tests for mxy.mail.core.PromptRenderer ledgers, alerts, and prompts."""

"""Unit tests for mxy.mail.core.PromptRenderer ledgers, alerts, and prompts."""

import io
import json
from pathlib import Path
import tempfile
from unittest import mock
import unittest

from mxy.mail import core  # Paths, ProjectConfig, PromptRenderer, StateStore

CUR = "\x24"


class TestPromptRenderer(unittest.TestCase):
    """Verify Markdown quote ledgers, dashboards, alerts, and draft prompts."""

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

    def _fixture(
        self, root: Path
    ) -> tuple[core.Paths, core.StateStore, core.PromptRenderer, list[dict]]:
        """Create core.Paths, StateStore, PromptRenderer, and sample record."""
        paths = core.Paths(projects_root=root, domain_project="hcip")
        paths.ensureDirs()
        cfg = core.ProjectConfig.fromDict(
            {
                "project_slug": "hcip",
                "report_title": "HCIP",
                "package_baselines": {
                    "01_CHP": {
                        "bom_ids": "BOM 1.1",
                        "baseline_usd": 1000000,
                        "desc": "Gas CHP",
                    }
                },
            },
            domain_project="hcip",
        )
        store = core.StateStore(paths, config=cfg)
        renderer = core.PromptRenderer(paths, store=store, config=cfg)
        recs = [
            {
                "key": "01_CHP__Finning",
                "rfq_id": "01_CHP",
                "rfq_ref_id": "HCIP-2026-01_CHP__Finning",
                "vendor_slug": "Finning",
                "vendor_name": "Finning Canada",
                "sender_company": "Acme Ag-Energy Corp.",
                "configured_emails": ["rep@finning.com"],
                "phones": "403-555-0100",
                "to": "rep@finning.com",
                "subject": "Request for Quotation - Gas CHP",
                "all_package_items": ["Item 1 - CHP"],
                "scoped_item_numbers": [1],
            }
        ]
        return paths, store, renderer, recs

    def test_writeQuotesVsBom(self) -> None:
        """Verify quote comparison Markdown and dashboard rendering."""
        with tempfile.TemporaryDirectory() as tmp:
            _, _, renderer, recs = self._fixture(Path(tmp).resolve())
            ledger = {
                "quotes": {
                    "01_CHP__Finning": {
                        "quoted_price_raw": f"{CUR}950,000 USD",
                        "quoted_price_usd": 950000,
                        "lead_time_weeks": "24",
                        "notes": "Ex-works Alberta",
                    }
                }
            }
            q_out = renderer.writeQuotesVsBom(ledger, recs)
            self.assertTrue(q_out.is_file())
            self._assertHas("Finning Canada", q_out.read_text(encoding="utf-8"))

            state: dict = {"last_sync": "2026-12-07 08:00", "threads": {}}
            d_out = renderer.writeDashboard(recs, state)
            self.assertTrue(d_out.is_file())
            self._assertHas(
                "01_CHP__Finning", d_out.read_text(encoding="utf-8")
            )

    def test_writeBounceReport(self) -> None:
        """Verify BOUNCE_REPORT.md output and TextTable alert box summary."""
        with tempfile.TemporaryDirectory() as tmp:
            _, _, renderer, recs = self._fixture(Path(tmp).resolve())
            state: dict = {
                "threads": {
                    "01_CHP__Finning": {
                        "status": "BOUNCED_UNREACHED",
                        "bounced_emails": {"bad@finning.com": "550 unknown"},
                        "attempted_emails": ["bad@finning.com"],
                        "delivered_emails": [],
                        "messages": {},
                    }
                }
            }
            b_out = renderer.writeBounceReport(recs, state)
            self.assertTrue(b_out.is_file())
            self._assertHas("550 unknown", b_out.read_text(encoding="utf-8"))

            buf = io.StringIO()
            with mock.patch("sys.stdout", buf):
                renderer.printAlertBox(recs, state)
            rendered = buf.getvalue()
            self._assertHas("UNREACHED", rendered)
            self._assertHas("Counterparty", rendered)
            self._assertHas("Action / Details", rendered)
            self._assertHas("01_CHP__Finning", rendered)
            self._assertHas("$", rendered)

    def test_printStatusTable(self) -> None:
        """Verify printStatusTable output and PENDING_DRAFT_PROMPT.md bundle."""
        with tempfile.TemporaryDirectory() as tmp:
            paths, _, renderer, recs = self._fixture(Path(tmp).resolve())
            state: dict = {"threads": {}}
            buf = io.StringIO()
            with mock.patch("sys.stdout", buf):
                renderer.printStatusTable(recs, state, {"quotes": {}})
            self._assertHas("01_CHP", buf.getvalue())

            msg = {
                "message_id": "<in1@finning.com>",
                "direction": "VENDOR_INBOUND",
                "from": "rep@finning.com",
                "to": "wade@hq.example.com",
                "subject": "Re: Gas CHP",
                "date": "2026-12-07 08:15",
                "delta_body": "Attached is our updated proposal.",
                "attachments": [
                    {
                        "filename": "scan.pdf",
                        "path": "/tmp/scan.pdf",
                        "display_path": "mail/data/_uid_attachments/1/scan.pdf",
                        "zero_text_pdf": True,
                        "extracted_text": "",
                    }
                ],
            }
            alerts = renderer.buildDraftPrompt(
                [(recs[0], [msg], [msg], [])],
                state,
                now_str="2026-12-07 08:30",
                notes="Confirm commissioning lead time",
            )
            self.assertEqual(len(alerts), 1)
            self.assertTrue(paths.pendingPromptPath.is_file())
            prompt_md = paths.pendingPromptPath.read_text(encoding="utf-8")
            self._assertHas("Attached is our updated proposal.", prompt_md)
            self._assertHas("Confirm commissioning lead time", prompt_md)

    def test_buildDraftPrompt_sidecar(self) -> None:
        """Verify >16,384B prompt attachments link sidecar while <=16KB inline."""
        with tempfile.TemporaryDirectory() as tmp:
            paths, _, renderer, recs = self._fixture(Path(tmp).resolve())
            state: dict = {"threads": {}}
            over_txt = ("Genset technical row\n" * 820) + "SIDECAR_ONLY_TAIL"
            self.assertGreater(len(over_txt.encode("utf-8")), 16384)
            msg = {
                "message_id": "<in2@finning.com>",
                "direction": "VENDOR_INBOUND",
                "from": "rep@finning.com",
                "to": "wade@hq.example.com",
                "subject": "Re: Gas CHP",
                "date": "2026-12-07 10:00",
                "delta_body": "See short summary and full datasheet.",
                "attachments": [
                    {
                        "filename": "short.txt",
                        "extracted_text": "INLINE_950K_USD",
                    },
                    {
                        "filename": "full_datasheet.pdf",
                        "extracted_text": over_txt,
                        "ocr_engine": "vision",
                    },
                ],
            }
            renderer.buildDraftPrompt(
                [(recs[0], [msg], [msg], [])],
                state,
                now_str="2026-12-07 10:15",
            )
            prompt_md = paths.pendingPromptPath.read_text(encoding="utf-8")
            self._assertHas("INLINE_950K_USD", prompt_md)
            self._assertHas(
                "hcip/data/mail/vendor_threads/01_CHP__Finning/attachments/_full_datasheet.pdf.md",
                prompt_md,
            )
            self._assertLacks("SIDECAR_ONLY_TAIL", prompt_md)
            sidecar_p = (
                paths.attachmentsDir("01_CHP__Finning")
                / "_full_datasheet.pdf.md"
            )
            self.assertTrue(sidecar_p.is_file())
            self._assertHas(
                "SIDECAR_ONLY_TAIL", sidecar_p.read_text(encoding="utf-8")
            )

    def test_buildDraftPrompt_layer(self) -> None:
        """Verify Layer-A RECORDS_JSONL injection and Section 1 brief fallback."""
        with tempfile.TemporaryDirectory() as tmp:
            paths, _, renderer, recs = self._fixture(Path(tmp).resolve())
            key = recs[0]["key"]
            ana_p = paths.analysisPath(key)
            ana_p.parent.mkdir(parents=True, exist_ok=True)
            ana_p.write_text(
                "---\n"
                f'rfq_key: "{key}"\n'
                'through_message_id: "<m1@finning.com>"\n'
                'updated_at: "2026-12-09 11:00:00"\n'
                "---\n"
                "# Layer-A Forensic Analysis\n"
                "- **layer_a_epoch:** 1\n\n"
                "## 1. Executive Summary\n"
                "* Finning quoted 2MW gas CHP with exhaust heat recovery.\n\n"
                "[RECORDS_JSONL]\n"
                + json.dumps(
                    {
                        "kind": "QUOTE",
                        "price": f"{CUR}935,000 USD",
                        "summary": "2MW \x60Cat G3516H\x60 genset FOB Edmonton",
                    }
                )
                + "\n"
                + json.dumps(
                    {
                        "kind": "FACT",
                        "summary": "22-week factory delivery window",
                    }
                )
                + "\n"
                + json.dumps(
                    {
                        "kind": "FACT",
                        "summary": "DO-NOT-INGEST confidential rumor",
                    }
                )
                + "\n[/RECORDS_JSONL]\n",
                encoding="utf-8",
            )
            msgs = [
                {
                    "message_id": "<m1@finning.com>",
                    "direction": "VENDOR_INBOUND",
                    "from": "rep@finning.com",
                    "to": "wade@hq.example.com",
                    "subject": "Re: Gas CHP",
                    "date": "2026-12-08 09:00",
                    "timestamp": 100.0,
                    "delta_body": "Initial proposal.",
                },
                {
                    "message_id": "<m2@finning.com>",
                    "direction": "VENDOR_INBOUND",
                    "from": "rep@finning.com",
                    "to": "wade@hq.example.com",
                    "subject": "Re: Gas CHP",
                    "date": "2026-12-09 11:30",
                    "timestamp": 200.0,
                    "delta_body": "Updated heat-recovery drawing attached.",
                },
            ]
            state: dict = {"threads": {}}
            renderer.buildDraftPrompt(
                [(recs[0], msgs, [msgs[1]], [])],
                state,
                now_str="2026-12-09 12:00",
                summaries_payload={"summaries": {}},
            )
            prompt_md = paths.pendingPromptPath.read_text(encoding="utf-8")
            self._assertHas(
                "Finning quoted 2MW gas CHP with exhaust heat recovery.",
                prompt_md,
            )
            self._assertHas("LAYER-A ATTESTED RECORDS (analysis.md):", prompt_md)
            self._assertHas(
                f"{CUR}935,000 USD - 2MW 'Cat G3516H' genset FOB Edmonton",
                prompt_md,
            )
            self._assertHas("22-week factory delivery window", prompt_md)
            self._assertLacks("DO-NOT-INGEST", prompt_md)

            paths.summaryPath(key).write_text(
                "---\n"
                "schema_version: 1\n"
                f'rfq_key: "{key}"\n'
                'through_message_id: "<m1@finning.com>"\n'
                'updated_at: "2026-12-09 12:10:00"\n'
                "incremental_hops: 1\n"
                "---\n\n"
                f"# Executive Summary: {key}\n\n"
                "* **Status Headline:** Layer-B 5-minute executive brief headline\n",
                encoding="utf-8",
            )
            renderer.buildDraftPrompt(
                [(recs[0], msgs, [msgs[1]], [])],
                state,
                now_str="2026-12-09 12:15",
                summaries_payload={"summaries": {}},
            )
            prompt_b = paths.pendingPromptPath.read_text(encoding="utf-8")
            self._assertHas(
                "Layer-B 5-minute executive brief headline", prompt_b
            )
            self._assertHas("LAYER-A ATTESTED RECORDS (analysis.md):", prompt_b)


if __name__ == "__main__":
    unittest.main()
