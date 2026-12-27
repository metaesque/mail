"""Unit tests for mxy.mail.status.HtmlRenderer standalone HTML5 reports."""

from pathlib import Path
import tempfile
import unittest
from unittest import mock

from mxy.mail import core  # Paths, ProjectConfig, StateStore
from mxy.mail import status  # HtmlRenderer, Reporter


class TestHtmlRenderer(unittest.TestCase):
    """Verify HTML5 dashboard rendering, summaries, and atomic file writes."""

    def _assertHas(self, needle: str, buf: str) -> None:
        """Assert needle appears in buf with bounded head preview diagnostics."""
        self.assertTrue(
            needle in buf,
            f"Missing {needle!r} in {len(buf)}B (head={buf[:120]!r})",
        )

    @staticmethod
    def _sampleRecords() -> list:
        """Return sample BOM vendor and outreach contact records."""
        return [
            {
                "key": "01_CHP__Finning",
                "rfq_id": "01_CHP",
                "category_title": "Gas CHP Generation",
                "vendor_slug": "Finning",
                "vendor_name": "Finning Canada",
                "subject_vendor": "Finning",
                "sender_company": "Acme Ag-Energy Corp.",
                "configured_emails": ["rep@finning.com"],
                "all_known_emails": ["rep@finning.com"],
                "bad_emails": [],
                "phones": "403-555-0199",
                "all_package_items": ["Item 1 - 2MW Gas CHP Genset"],
                "scoped_item_numbers": [1],
                "bom_items": [
                    {
                        "item_num": 1,
                        "bom_id": "BOM-01A",
                        "short_label": "2MW Gas CHP Genset",
                        "predicted_amount": 1000000.0,
                        "is_capex": True,
                    }
                ],
            },
            {
                "key": "person__mark_speaker",
                "rfq_id": "contacts_advisor",
                "mode": "outreach",
                "primary_category": "advisor",
                "person_id": "P-01",
                "vendor_name": "Mark Speaker",
                "to": "mark@example.com",
                "phones": "403-555-0101",
                "opsec_tier": 2,
                "nda_signed": True,
            },
        ]

    @staticmethod
    def _makeCfg() -> core.ProjectConfig:
        """Build campaign config with package_baselines for 01_CHP."""
        return core.ProjectConfig.fromDict(
            {
                "project_slug": "hcip",
                "report_title": "HCIP Energy",
                "currency": "USD",
                "gmail_user": "wade@hq.example.com",
                "package_baselines": {
                    "01_CHP": {
                        "bom_ids": "BOM-01",
                        "baseline_usd": 1000000.0,
                        "desc": "Gas CHP Package",
                    }
                },
            },
            domain_project="hcip",
        )

    def test_renderHtml(self) -> None:
        """Verify standalone HTML5 document includes KPI, toolbar, and cards."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = core.Paths(projects_root=root, domain_project="hcip")
            cfg = self._makeCfg()
            store = core.StateStore(paths, config=cfg)
            renderer = status.HtmlRenderer(paths, store, config=cfg)
            self.assertIsInstance(renderer.reporter, status.Reporter)

            doc = renderer.renderHtml(
                self._sampleRecords(),
                {"last_sync": "2026-12-16 09:00", "threads": {}},
                {
                    "quotes": {
                        "01_CHP__Finning": {
                            "quoted_price_usd": 950000.0,
                            "quoted_price_raw": "$950,000 USD",
                            "quote_scope": "full",
                        }
                    }
                },
                contacts_ledger={"entries": {}},
                thread_summaries={
                    "summaries": {
                        "01_CHP__Finning": {
                            "status_headline": "Budgetary quote received",
                            "incremental_hops": 1,
                        }
                    }
                },
                now_ts=1765100000.0,
            )
            self._assertHas("\x3c!DOCTYPE html\x3e", doc)
            self._assertHas("HCIP Energy RFQ Status Dashboard", doc)
            self._assertHas("filterCategories(", doc)
            self._assertHas("Predicted BOM Total", doc)
            self._assertHas("Budgetary quote received", doc)
            self._assertHas("Mark Speaker", doc)

    def test_writeReport(self) -> None:
        """Verify atomic writeReport persists HTML without opening browser."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = core.Paths(projects_root=root, domain_project="hcip")
            cfg = self._makeCfg()
            store = core.StateStore(paths, config=cfg)
            renderer = status.HtmlRenderer(paths, store, config=cfg)
            out_p = root / "custom_report.html"

            with mock.patch("webbrowser.open") as m_open:
                written = renderer.writeReport(
                    self._sampleRecords(),
                    {"last_sync": "2026-12-16 09:00", "threads": {}},
                    {"quotes": {}},
                    contacts_ledger={"entries": {}},
                    thread_summaries={"summaries": {}},
                    output_path=out_p,
                    open_browser=False,
                    now_ts=1765100000.0,
                )
            self.assertEqual(written, out_p.resolve())
            self.assertTrue(written.is_file())
            self.assertFalse(written.with_suffix(".html.tmp").exists())
            m_open.assert_not_called()
            content = written.read_text(encoding="utf-8")
            self._assertHas("HCIP Energy", content)

    def test_writeReport_browser(self) -> None:
        """Verify writeReport opens resolved file URI when open_browser=True."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = core.Paths(projects_root=root, domain_project="hcip")
            cfg = self._makeCfg()
            store = core.StateStore(paths, config=cfg)
            renderer = status.HtmlRenderer(paths, store, config=cfg)

            with mock.patch("webbrowser.open") as m_open:
                written = renderer.writeReport(
                    self._sampleRecords(),
                    {"last_sync": "2026-12-16 09:00", "threads": {}},
                    {"quotes": {}},
                    contacts_ledger={"entries": {}},
                    thread_summaries={"summaries": {}},
                    open_browser=True,
                    now_ts=1765100000.0,
                )
            self.assertEqual(written, paths.statusHtmlPath)
            m_open.assert_called_once_with(written.resolve().as_uri())


if __name__ == "__main__":
    unittest.main()
