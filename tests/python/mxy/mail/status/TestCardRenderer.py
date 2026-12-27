"""Unit tests for mxy.mail.status.CardRenderer HTML5 card and KPI rendering."""

import unittest

from mxy.mail import status  # CardRenderer


class TestCardRenderer(unittest.TestCase):
    """Verify hex-escaped HTML5 tags, Gmail URLs, KPI strip, and cards."""

    def _assertHas(self, needle: str, buf: str) -> None:
        """Assert needle appears in buf with bounded head preview diagnostics."""
        self.assertTrue(
            needle in buf,
            f"Missing {needle!r} in {len(buf)}B (head={buf[:120]!r})",
        )

    def test_openTag(self) -> None:
        """Verify openTag, el, renderBadge, and stylesheet emit clean markup."""
        cls = status.CardRenderer
        self.assertEqual(cls.openTag("div", {"class": "box", "open": ""}), '\x3cdiv class="box" open\x3e')
        badge = cls.renderBadge("QUOTED", "good")
        self._assertHas('class="pill pill-good"', badge)
        self._assertHas("QUOTED", badge)
        css = cls.stylesheet()
        self._assertHas(".kpi-grid", css)
        self._assertHas(".cat-card", css)

    def test_gmailThreadUrl(self) -> None:
        """Verify exact hex thread ID, RFC822 fallback, and ref search URLs."""
        cls = status.CardRenderer
        rec = {
            "key": "01_CHP__Finning",
            "rfq_ref_id": "HCIP-2026-01_CHP__Finning",
            "sender_email": "wade@hq.example.com",
        }
        url_tid = cls.gmailThreadUrl(rec, {"gm_thrids": ["255"]}, gmail_user="wade@hq.example.com")
        self._assertHas("authuser=wade%40hq.example.com", url_tid)
        self._assertHas("#all/ff", url_tid)

        url_mid = cls.gmailThreadUrl(
            rec,
            {
                "messages": {
                    "m1": {
                        "direction": "WADE_OUTBOUND",
                        "message_id": "\x3cm1@hq.example.com\x3e",
                        "timestamp": 100.0,
                    }
                }
            },
            gmail_user="wade@hq.example.com",
        )
        self._assertHas("rfc822msgid%3Am1%40hq.example.com", url_mid)

        url_ref = cls.gmailThreadUrl(rec, {}, gmail_user="wade@hq.example.com")
        self._assertHas("HCIP-2026-01_CHP__Finning", url_ref)

    def test_renderKpiStrip(self) -> None:
        """Verify KPI strip summarizes BOM total, coverage, variance, triage."""
        model = {
            "currency": "USD",
            "last_sync": "2026-12-16 10:00",
            "bom_vendor_count": 3,
            "bom_categories": [
                {"needs_call": True, "needs_action": True, "has_blind_spot": False},
                {"needs_call": False, "needs_action": False, "has_blind_spot": True},
            ],
            "rollup": {
                "total_bom_pred": 1000000.0,
                "covered_pred": 500000.0,
                "coverage_pct": 50.0,
                "quoted_pkg_cnt": 1,
                "partial_item_cnt": 2,
                "quoted_pkg_variance": "-$20,000 (-4.0%)",
                "partial_item_variance": "+$5,000 (+1.0%)",
            },
        }
        html_out = status.CardRenderer.renderKpiStrip(model, stalled_days=5)
        self._assertHas("Predicted BOM Total", html_out)
        self._assertHas("$1,000,000", html_out)
        self._assertHas("50.0%", html_out)
        self._assertHas("1 Call · 1 Reply · 1 Blind", html_out)

    def test_renderBomTable(self) -> None:
        """Verify BOM table renders capex/spec rows and variance pills."""
        rows = [
            {
                "item_num": 1,
                "full_label": "2MW Gas CHP Genset",
                "pred_cell": "$950,000",
                "min_cell": "$920,000",
                "max_cell": "$940,000",
                "var_cell": "-$20,000 (-2.1%)",
                "var_diff": -20000.0,
                "by_cell": "Finning",
                "is_capex": True,
            },
            {
                "item_num": 2,
                "full_label": "CSA Certification Spec",
                "pred_cell": "—",
                "min_cell": "—",
                "max_cell": "—",
                "var_cell": "—",
                "var_diff": None,
                "by_cell": "—",
                "is_capex": False,
            },
        ]
        tbl = status.CardRenderer.renderBomTable(rows, "USD")
        self._assertHas("Predicted (USD)", tbl)
        self._assertHas("pill-good", tbl)
        self._assertHas('class="spec-row"', tbl)
        self.assertEqual(status.CardRenderer.renderBomTable([], "USD"), "")

    def test_renderCategorySec(self) -> None:
        """Verify BOM category card renders Overview, BOM, Vendors, and summary."""
        vi = {
            "record": {
                "key": "01_CHP__Finning",
                "rfq_ref_id": "HCIP-2026-01_CHP__Finning",
                "configured_emails": ["rep@finning.com"],
            },
            "t_st": {"gm_thrids": ["4096"]},
            "urgency": {"badge": "ACTION", "tone": "danger"},
            "vendor_slug": "Finning",
            "vendor_name": "Finning Canada",
            "log_cmd": "rfq hcip log --only Finning",
            "eff_status": "VENDOR_REPLIED_ACTION_NEEDED",
            "delivered_emails": ["rep@finning.com"],
            "attempted_emails": ["rep@finning.com"],
            "invalid_parts": [],
            "phones": "403-555-0199",
            "timing": {"last_touch_date": "2026-12-15"},
            "quote_entry": {
                "quoted_price_raw": "$930,000",
                "lead_time_weeks": "24w",
            },
            "scope_label": "Full",
            "coverage_summary": "1/1 items",
        }
        cat = {
            "rfq_id": "01_CHP",
            "sender_company": "Acme Ag-Energy Corp.",
            "title": "Gas CHP Generation",
            "bom_ids": "BOM-01",
            "pred_pkg_str": "$950,000",
            "pkg_q_summary": "$930,000",
            "needs_action": True,
            "has_blind_spot": False,
            "needs_call": False,
            "call_now_names": [],
            "has_quote": True,
            "quoted_total_cnt": 1,
            "quoted_full_cnt": 1,
            "quoted_part_cnt": 0,
            "configured_cnt": 1,
            "reached_cnt": 1,
            "replied_cnt": 1,
            "stalled_cnt": 0,
            "unreached_cnt": 0,
            "unsent_cnt": 0,
            "health_parts": ["1 quoted"],
            "bom_rows": [],
            "vendors": [vi],
        }
        summaries = {
            "01_CHP__Finning": {
                "status_headline": "Budgetary quote received",
                "incremental_hops": 2,
                "updated_at": "2026-12-15",
                "confirmed_facts": ["CSA certified"],
            }
        }
        card = status.CardRenderer.renderCategorySec(
            cat, "USD", 5, summaries, gmail_user="wade@hq.example.com"
        )
        self._assertHas("ACTION NEEDED", card)
        self._assertHas("tel:4035550199", card)
        self._assertHas("Running Summary:", card)
        self._assertHas("Budgetary quote received", card)

    def test_renderOutreachSec(self) -> None:
        """Verify outreach shard card renders contact dossier and Gmail link."""
        ocat = {
            "rfq_id": "OUTREACH_ADVISOR",
            "title": "Project Advisors",
            "tracked_cnt": 1,
            "reached_cnt": 1,
            "action_cnt": 0,
            "stalled_cnt": 0,
            "contacts": [
                {
                    "key": "person__mark_speaker",
                    "person_id": "P-01",
                    "display_name": "Mark Speaker",
                    "opsec_tier": 2,
                    "nda_label": "NDA",
                    "urgency": {"badge": "ACTIVE", "tone": "info"},
                    "eff_status": "DELIVERED_AWAITING_REPLY",
                    "emails": "mark@example.com",
                    "phones": "403-555-0101",
                    "last_touch_date": "2026-12-14",
                    "facts_cnt": 3,
                    "next_steps": "Follow up next week",
                    "record": {
                        "key": "person__mark_speaker",
                        "vendor_name": "Mark Speaker",
                        "mode": "outreach",
                    },
                }
            ],
        }
        card = status.CardRenderer.renderOutreachSec(
            ocat, {"threads": {}}, 5, {}, gmail_user="wade@hq.example.com"
        )
        self._assertHas("OUTREACH · 1", card)
        self._assertHas("Mark Speaker", card)
        self._assertHas("3 fact(s)", card)


if __name__ == "__main__":
    unittest.main()
