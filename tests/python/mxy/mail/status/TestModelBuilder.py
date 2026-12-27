"""Unit tests for mxy.mail.status.ModelBuilder BOM and outreach models."""

from pathlib import Path
import tempfile
import unittest

from mxy.mail import core  # Paths, ProjectConfig, StateStore
from mxy.mail import status  # ModelBuilder


class TestModelBuilder(unittest.TestCase):
    """Verify BOM accuracy, outreach shard aggregation, and model rollups."""

    @staticmethod
    def _bomRecord() -> dict:
        """Return sample BOM vendor record with 2 CapEx items."""
        return {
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
            "all_package_items": [
                "Item 1 - 2MW Gas CHP Genset",
                "Item 2 - Waste Heat Boiler",
            ],
            "scoped_item_numbers": [1, 2],
            "bom_items": [
                {
                    "item_num": 1,
                    "bom_id": "BOM-01A",
                    "short_label": "2MW Gas CHP Genset",
                    "predicted_amount": 800000.0,
                    "is_capex": True,
                },
                {
                    "item_num": 2,
                    "bom_id": "BOM-01B",
                    "short_label": "Waste Heat Boiler",
                    "predicted_amount": 200000.0,
                    "is_capex": True,
                },
            ],
        }

    @staticmethod
    def _outreachRecord() -> dict:
        """Return sample non-BOM advisor outreach contact record."""
        return {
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
        }

    def test_buildBomCategory(self) -> None:
        """Verify BOM category funnel, full-package quote, and row variance."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = core.Paths(projects_root=root, domain_project="hcip")
            cfg = core.ProjectConfig.fromDict(
                {
                    "project_slug": "hcip",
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
            store = core.StateStore(paths, config=cfg)
            builder = status.ModelBuilder(paths, store, config=cfg)
            rec = self._bomRecord()
            state = {
                "sent": {"01_CHP__Finning": "2026-12-01"},
                "threads": {
                    "01_CHP__Finning": {
                        "status": "DELIVERED_AWAITING_REPLY (1/1)",
                        "delivered_emails": ["rep@finning.com"],
                        "attempted_emails": ["rep@finning.com"],
                        "messages": {
                            "m1": {
                                "direction": "VENDOR_INBOUND",
                                "timestamp": 1765000000.0,
                            }
                        },
                    }
                },
            }
            quotes = {
                "01_CHP__Finning": {
                    "quoted_price_usd": 950000.0,
                    "quoted_price_raw": "$950,000 USD",
                    "quote_scope": "full",
                }
            }
            cat = builder.buildBomCategory(
                "01_CHP", [rec], state, quotes, stalled_days=5, now_ts=1765100000.0
            )
            self.assertEqual(cat["rfq_id"], "01_CHP")
            self.assertEqual(cat["reached_cnt"], 1)
            self.assertEqual(cat["quoted_full_cnt"], 1)
            self.assertTrue(cat["has_full_quote"])
            self.assertEqual(cat["full_mid"], 950000.0)
            self.assertEqual(len(cat["bom_rows"]), 2)
            self.assertTrue(
                "-5.0%" in cat["pkg_q_summary"],
                f"expected -5.0% variance in {cat['pkg_q_summary']!r}",
            )

    def test_buildOutreachCat(self) -> None:
        """Verify outreach category aggregates contacts, NDA labels, and facts."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = core.Paths(projects_root=root, domain_project="hcip")
            cfg = core.ProjectConfig.defaultForProject("hcip")
            store = core.StateStore(paths, config=cfg)
            builder = status.ModelBuilder(paths, store, config=cfg)
            rec = self._outreachRecord()
            state = {
                "threads": {
                    "person__mark_speaker": {
                        "status": "VENDOR_REPLIED_ACTION_NEEDED",
                        "delivered_emails": ["mark@example.com"],
                        "attempted_emails": ["mark@example.com"],
                        "messages": {
                            "m2": {
                                "direction": "VENDOR_INBOUND",
                                "timestamp": 1765000000.0,
                            }
                        },
                    }
                }
            }
            contacts_entries = {
                "person__mark_speaker": {
                    "facts": ["Advises on AER permitting"],
                    "next_steps": "Schedule intro call",
                }
            }
            ocat = builder.buildOutreachCat(
                "advisor",
                [rec],
                state,
                contacts_entries,
                stalled_days=5,
                now_ts=1765100000.0,
            )
            self.assertEqual(ocat["rfq_id"], "contacts_advisor")
            self.assertEqual(ocat["tracked_cnt"], 1)
            self.assertEqual(ocat["action_cnt"], 1)
            c0 = ocat["contacts"][0]
            self.assertEqual(c0["nda_label"], "NDA")
            self.assertEqual(c0["facts_cnt"], 1)
            self.assertEqual(c0["next_steps"], "Schedule intro call")

    def test_buildModel(self) -> None:
        """Verify buildModel compiles BOM, outreach, and overall BOM rollup."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = core.Paths(projects_root=root, domain_project="hcip")
            cfg = core.ProjectConfig.fromDict(
                {
                    "project_slug": "hcip",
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
            store = core.StateStore(paths, config=cfg)
            builder = status.ModelBuilder(paths, store, config=cfg)
            model = builder.buildModel(
                [self._bomRecord(), self._outreachRecord()],
                {"last_sync": "2026-12-16 09:00", "threads": {}},
                {
                    "quotes": {
                        "01_CHP__Finning": {
                            "quoted_price_usd": 900000.0,
                            "quote_scope": "full",
                        }
                    }
                },
                contacts_ledger={"entries": {}},
                now_ts=1765100000.0,
            )
            self.assertEqual(model["project_slug"], "hcip")
            self.assertEqual(model["bom_vendor_count"], 1)
            self.assertEqual(model["outreach_contact_count"], 1)
            self.assertEqual(len(model["bom_categories"]), 1)
            self.assertEqual(len(model["outreach_categories"]), 1)
            self.assertEqual(model["rollup"]["total_bom_pred"], 1000000.0)
            self.assertEqual(model["rollup"]["coverage_pct"], 100.0)
            self.assertTrue(
                "-10.0%" in model["rollup"]["quoted_pkg_variance"],
                f"unexpected variance: {model['rollup']['quoted_pkg_variance']!r}",
            )


if __name__ == "__main__":
    unittest.main()
