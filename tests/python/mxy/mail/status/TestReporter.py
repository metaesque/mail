"""Unit tests for mxy.mail.status.Reporter hierarchical CLI reports."""

import io
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from mxy.mail import core  # Paths, ProjectConfig, StateStore
from mxy.mail import status  # Reporter


class TestReporter(unittest.TestCase):
    """Verify QuoteClassifier delegation, model building, and text reports."""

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

    def test_formatMoney(self) -> None:
        """Verify QuoteClassifier helper delegations on status.Reporter."""
        cls = status.Reporter
        self.assertEqual(cls.formatMoney(950000.0, "USD"), "$950,000 USD")
        self.assertEqual(cls.formatMoney(None, "USD"), "—")
        var_s = cls.formatVariance(900000.0, 1000000.0)
        self._assertHas("-10.0%", var_s)
        self.assertGreater(cls.parseDateTs("2026-12-07 10:00:00"), 0.0)
        self.assertEqual(
            cls.numericQuote({"quoted_price_usd": 920000.0}, "USD"), 920000.0
        )

    def test_buildModel(self) -> None:
        """Verify buildModel delegates to ModelBuilder and computes rollup."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = core.Paths(projects_root=root, domain_project="hcip")
            cfg = self._makeCfg()
            store = core.StateStore(paths, config=cfg)
            rep = status.Reporter(paths, store, config=cfg)
            model = rep.buildModel(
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
                now_ts=1765100000.0,
            )
            self.assertEqual(model["project_slug"], "hcip")
            self.assertEqual(model["rollup"]["total_bom_pred"], 1000000.0)
            self.assertEqual(model["rollup"]["quoted_pkg_cnt"], 1)

    def test_formatReport(self) -> None:
        """Verify formatReport renders BOM table, rollup, outreach, and flat."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = core.Paths(projects_root=root, domain_project="hcip")
            cfg = self._makeCfg()
            store = core.StateStore(paths, config=cfg)
            rep = status.Reporter(paths, store, config=cfg)
            report = rep.formatReport(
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
                contacts_ledger={
                    "entries": {
                        "person__mark_speaker": {
                            "facts": ["Advises on permitting"],
                            "next_steps": "Follow up Friday",
                        }
                    }
                },
                include_flat=True,
                now_ts=1765100000.0,
            )
            self._assertHas("CATEGORY: 01_CHP", report)
            self._assertHas("BOM PREDICTION ACCURACY ROLLUP", report)
            self._assertHas("OUTREACH CATEGORY: contacts_advisor", report)
            self._assertHas("Mark Speaker", report)
            self._assertHas("FLAT THREAD SUMMARY (2 Tracked)", report)

    def test_printReport(self) -> None:
        """Verify printReport prints hierarchical report and alert box."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = core.Paths(projects_root=root, domain_project="hcip")
            cfg = self._makeCfg()
            store = core.StateStore(paths, config=cfg)
            rep = status.Reporter(paths, store, config=cfg)
            buf = io.StringIO()
            with mock.patch("sys.stdout", buf):
                rep.printReport(
                    self._sampleRecords(),
                    {"last_sync": "2026-12-16 09:00", "threads": {}},
                    {"quotes": {}},
                    contacts_ledger={"entries": {}},
                    now_ts=1765100000.0,
                )
            out = buf.getvalue()
            self._assertHas("HCIP ENERGY CATEGORY", out)
            self._assertHas("01_CHP", out)


if __name__ == "__main__":
    unittest.main()
