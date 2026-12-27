"""Unit tests for mxy.mail.catalog.PackageCatalog compilation and BOM items."""

import datetime
import json
from pathlib import Path
import tempfile
import unittest

from mxy.mail import catalog  # PackageCatalog
from mxy.mail import core  # ProjectConfig


class TestPackageCatalog(unittest.TestCase):
    """Verify deadline calculation, BOM item normalization, and messages."""

    def test_defaultDeadline(self) -> None:
        """Verify >4-day Monday deadline rule and shortItemLabel extraction."""
        fri = datetime.date(2026, 12, 4)
        self.assertEqual(
            catalog.PackageCatalog.defaultDeadline(fri),
            "Monday, December 14, 2026",
        )
        lbl = catalog.PackageCatalog.shortItemLabel(
            "Item 1 - **2MW Gas CHP**: Natural gas generator package", 1
        )
        self.assertEqual(lbl, "2MW Gas CHP")

    def test_normalizeBomItems(self) -> None:
        """Verify 1-based BOM item baseline inference and template stripping."""
        items = catalog.PackageCatalog.normalizeBomItems(
            {}, ["Item 1 - Turnkey CHP"], baseline_val=900000.0, currency="USD"
        )
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["predicted_amount"], 900000.0)

        tmpl = "Subject: Ignored\n\nDear {greeting},\n\n{items_block}\n"
        self.assertEqual(
            catalog.PackageCatalog.extractBodyTmpl(tmpl),
            "Dear {greeting},\n\n{items_block}",
        )

    def test_buildMessages(self) -> None:
        """Verify buildMessages compiles BOM vendors and contact shards."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            rfq_dir = root / "hcip" / "data" / "mail"
            c_dir = rfq_dir / "contacts"
            c_dir.mkdir(parents=True, exist_ok=True)
            tmpl_p = rfq_dir / "rfq_template.txt"
            tmpl_p.write_text(
                "Dear {greeting},\n\n{items_block}\n{special_notes_block}\n",
                encoding="utf-8",
            )
            vendors_p = rfq_dir / "rfq_vendors.json"
            vendors_p.write_text(
                json.dumps(
                    [
                        {
                            "rfq_id": "01_CHP",
                            "category_title": "Gas CHP",
                            "sender_company": "Acme Ag-Energy Corp.",
                            "items": [
                                "Item 1 - 2MW CHP",
                                "Item 2 - Switchgear",
                            ],
                            "vendors": [
                                {
                                    "vendor_slug": "Finning",
                                    "name": "Finning Canada",
                                    "to_emails": "rep@finning.com",
                                    "item_indices": [1],
                                }
                            ],
                        }
                    ]
                ),
                encoding="utf-8",
            )
            (c_dir / "advisor.json").write_text(
                json.dumps(
                    [
                        {
                            "name": "Dr. Paul Parks",
                            "emails": ["paul@ama.ab.ca"],
                        }
                    ]
                ),
                encoding="utf-8",
            )
            cfg = core.ProjectConfig.fromDict(
                {
                    "project_slug": "hcip",
                    "package_baselines": {
                        "01_CHP": {
                            "bom_ids": "BOM 1.1",
                            "baseline_usd": 1000000,
                        }
                    },
                },
                domain_project="hcip",
            )
            pkg_cat = catalog.PackageCatalog(config=cfg)
            recs = pkg_cat.buildMessages(tmpl_p, vendors_p)
            self.assertEqual(len(recs), 2)
            self.assertEqual(recs[0]["key"], "01_CHP__Finning")
            self.assertEqual(recs[0]["scoped_item_numbers"], [1])
            self.assertEqual(recs[1]["key"], "person__dr_paul_parks")

            advisors = catalog.PackageCatalog.filterByCategory(recs, "advisor")
            self.assertEqual(len(advisors), 1)
            out_dir = rfq_dir / "out_rfqs"
            self.assertTrue(
                catalog.PackageCatalog.writePreviews(out_dir, recs[0])
            )

    def test_buildMessages_emptyto(self) -> None:
        """Verify phone-only vendors with empty to_emails compile cleanly."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            rfq_dir = root / "hcip" / "data" / "mail"
            rfq_dir.mkdir(parents=True, exist_ok=True)
            tmpl_p = rfq_dir / "rfq_template.txt"
            tmpl_p.write_text("Dear {greeting},\n\n{items_block}\n", encoding="utf-8")
            vendors_p = rfq_dir / "rfq_vendors.json"
            vendors_p.write_text(
                json.dumps(
                    [
                        {
                            "rfq_id": "01_CHP",
                            "category_title": "Gas CHP",
                            "sender_company": "Acme Ag-Energy Corp.",
                            "items": ["Item 1 - 2MW CHP"],
                            "vendors": [
                                {
                                    "vendor_slug": "Phone_Only",
                                    "name": "Phone Only Vendor",
                                    "to_emails": "",
                                    "phones": "403-555-0199",
                                }
                            ],
                        }
                    ]
                ),
                encoding="utf-8",
            )
            cfg = core.ProjectConfig.defaultForProject("hcip")
            recs = catalog.PackageCatalog(config=cfg).buildMessages(
                tmpl_p, vendors_p, include_contacts=False
            )
            self.assertEqual(len(recs), 1)
            self.assertEqual(recs[0]["configured_emails"], [])
            self.assertEqual(recs[0]["to"], "")
            self.assertIsNone(recs[0]["msg"]["To"])


if __name__ == "__main__":
    unittest.main()
