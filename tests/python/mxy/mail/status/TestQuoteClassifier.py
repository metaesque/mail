"""Unit tests for mxy.mail.status.QuoteClassifier."""

import os
from pathlib import Path
import tempfile
import unittest

from mxy.mail import core  # StateStore
from mxy.mail import status  # QuoteClassifier

CUR = "\x24"


class TestQuoteClassifier(unittest.TestCase):
    """Verify currency formatting, capex checks, timing, and quote urgency."""

    def test_formatMoney(self) -> None:
        """Verify numeric money formatting handles None and currencies."""
        cls = status.QuoteClassifier
        self.assertEqual(cls.formatMoney(None), "—")
        self.assertEqual(cls.formatMoney(125000.0, "CAD"), f"{CUR}125,000 CAD")

    def test_formatVariance(self) -> None:
        """Verify positive, negative, and zero-baseline variance strings."""
        cls = status.QuoteClassifier
        self.assertEqual(cls.formatVariance(None, 100.0), "—")
        self.assertEqual(cls.formatVariance(100.0, 0.0), "—")
        self.assertEqual(
            cls.formatVariance(110000.0, 100000.0),
            f"+{CUR}10,000 (+10.0%)",
        )
        self.assertEqual(
            cls.formatVariance(85000.0, 100000.0),
            f"-{CUR}15,000 (-15.0%)",
        )

    def test_parseDateTs(self) -> None:
        """Verify date parsing handles standard formats, ISO, and blanks."""
        cls = status.QuoteClassifier
        self.assertEqual(cls.parseDateTs(""), 0.0)
        self.assertEqual(cls.parseDateTs("not-a-date"), 0.0)
        ts_day = cls.parseDateTs("2026-12-01")
        ts_full = cls.parseDateTs("2026-12-01 12:30:00")
        self.assertGreater(ts_day, 0.0)
        self.assertGreater(ts_full, ts_day)

    def test_computeTiming(self) -> None:
        """Verify thread timing integrates synced messages and call logs."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            v_dir = root / "vendor_threads" / "RFQ-01__Acme"
            (v_dir / "calls").mkdir(parents=True, exist_ok=True)
            log_path = v_dir / "calls" / "log_20261202_090000.md"
            log_path.write_text(
                "Left voicemail with estimator.\n", encoding="utf-8"
            )
            call_ts = status.QuoteClassifier.parseDateTs("2026-12-02 09:00:00")
            os.utime(log_path, (call_ts, call_ts))
            calls = core.StateStore.loadVendorLogs(v_dir)

            out_ts = status.QuoteClassifier.parseDateTs("2026-12-01 08:00:00")
            now_ts = status.QuoteClassifier.parseDateTs("2026-12-08 10:00:00")
            t_st = {
                "messages": {
                    "1": {
                        "direction": "WADE_OUTBOUND",
                        "timestamp": out_ts,
                        "date": "2026-12-01 08:00",
                    },
                    "2": {
                        "direction": "VENDOR_OOO",
                        "timestamp": out_ts + 3600.0,
                        "date": "2026-12-01 09:00",
                    },
                }
            }
            timing = status.QuoteClassifier.computeTiming(
                t_st, calls, now_ts=now_ts
            )
            self.assertFalse(timing["has_inbound_reply"])
            self.assertTrue(timing["awaiting_counterparty"])
            self.assertEqual(timing["days_since_touch"], 6)

    def test_numericQuote(self) -> None:
        """Verify USD/CAD positive numeric quote extraction."""
        cls = status.QuoteClassifier
        q_both = {"quoted_price_usd": 200000.0, "quoted_price_cad": 276000.0}
        self.assertEqual(cls.numericQuote(q_both, "USD"), 200000.0)
        self.assertEqual(cls.numericQuote(q_both, "CAD"), 276000.0)
        self.assertIsNone(cls.numericQuote({"quoted_price_usd": 0}, "USD"))
        self.assertIsNone(cls.numericQuote(None))

    def test_isCapexItem(self) -> None:
        """Verify CapEx vs OpEx and recurring unit classification."""
        cls = status.QuoteClassifier
        self.assertTrue(
            cls.isCapexItem({"name": "15kV Switchgear", "predicted_usd": 500})
        )
        self.assertFalse(
            cls.isCapexItem({"name": "Switchgear", "is_capex": False})
        )
        self.assertFalse(
            cls.isCapexItem({"name": "PR Retainer", "cost_type": "opex"})
        )
        self.assertFalse(
            cls.isCapexItem({"name": "Fiber Lease", "unit": "/mo"})
        )
        self.assertFalse(
            cls.isCapexItem(
                {"name": "Service", "is_capex": None}, {"is_capex": False}
            )
        )
        self.assertFalse(cls.isCapexItem("Annual O&M fee /yr"))

    def test_itemQuotesMap(self) -> None:
        """Verify per-item quote maps for multi-item, single, and declined."""
        cls = status.QuoteClassifier
        rec_multi = {
            "all_package_items": ["Transformer", "Switchgear", "Breaker"],
            "scoped_item_numbers": [1, 2],
        }
        q_partial = {"item_quotes": {"1": 140000, "2": 95000}}
        self.assertEqual(
            cls.itemQuotesMap(rec_multi, q_partial),
            {1: 140000.0, 2: 95000.0},
        )
        rec_single = {"all_package_items": ["Transformer"]}
        self.assertEqual(
            cls.itemQuotesMap(rec_single, {"quoted_price_usd": 140000.0}),
            {1: 140000.0},
        )
        self.assertEqual(
            cls.itemQuotesMap(
                rec_single, {"lead_time_weeks": "Declined - no shop capacity"}
            ),
            {},
        )

    def test_inferScope(self) -> None:
        """Verify full, partial, declined, and pending_rom quote scopes."""
        cls = status.QuoteClassifier
        rec_multi = {
            "all_package_items": ["Transformer", "Switchgear", "Breaker"],
            "scoped_item_numbers": [1, 2],
        }
        self.assertEqual(
            cls.inferScope(rec_multi, {"item_quotes": {"1": 140000, "2": 95000}}),
            "partial",
        )
        rec_single = {"all_package_items": ["Transformer"]}
        self.assertEqual(
            cls.inferScope(rec_single, {"quoted_price_usd": 140000.0}), "full"
        )
        self.assertEqual(
            cls.inferScope(
                rec_single, {"lead_time_weeks": "Declined - no shop capacity"}
            ),
            "declined",
        )
        self.assertEqual(
            cls.inferScope(rec_single, {"notes": "Reviewing drawings"}),
            "pending_rom",
        )

    def test_classifyUrgency(self) -> None:
        """Verify urgency badges across portal, reply, stalled, and full."""
        cls = status.QuoteClassifier
        portal_rec = {"configured_emails": [], "mode": "rfq"}
        u_portal = cls.classifyUrgency(portal_rec, "NOT_SENT", {}, "none")
        self.assertTrue(u_portal["needs_call"])
        self.assertEqual(u_portal["badge"], "[PORTAL/PHONE - CALL]")

        email_rec = {"configured_emails": ["bid@acme.ca"], "mode": "rfq"}
        u_reply = cls.classifyUrgency(
            email_rec, "VENDOR_REPLIED_ACTION_NEEDED", {}, "none"
        )
        self.assertEqual(u_reply["priority"], 10)

        u_stalled = cls.classifyUrgency(
            email_rec,
            "SENT_WAITING",
            {"days_since_touch": 7, "awaiting_counterparty": True},
            "none",
            stalled_days=5,
        )
        self.assertTrue(u_stalled["is_stalled"])
        self.assertTrue(u_stalled["needs_call"])

        u_quoted = cls.classifyUrgency(
            email_rec, "SENT_WAITING", {"days_since_touch": 7}, "full"
        )
        self.assertEqual(u_quoted["badge"], "[QUOTED - FULL]")
        self.assertFalse(u_quoted["needs_call"])


if __name__ == "__main__":
    unittest.main()
