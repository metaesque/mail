"""Unit tests for mxy.mail.message.VendorMatcher cross-project and shared matching."""

"""Unit tests for mxy.mail.message.VendorMatcher cross-project and shared matching."""

import json
from pathlib import Path
import tempfile
import unittest

from mxy.mail import core  # Paths, ProjectConfig, Watchlist
from mxy.mail import message  # VendorMatcher


class TestVendorMatcher(unittest.TestCase):
    """Verify campaign ref prefixes, shared inbox tiebreaks, and DSN bounds."""

    def test_extractRefPrefixes(self) -> None:
        """Verify campaign reference prefix extraction and shared frequency."""
        prefixes = message.VendorMatcher.extractRefPrefixes(
            "Ref: HCIP-2026-01_CHP__Finning and HAYS75-2027-02_TENTS__Apex"
        )
        self.assertEqual(prefixes, {"HCIP-2026", "HAYS75-2027"})

        recs = [
            {
                "vendor_domains": ["shared.com"],
                "all_known_emails": ["sales@shared.com", "chp@shared.com"],
            },
            {
                "vendor_domains": ["shared.com"],
                "all_known_emails": ["sales@shared.com"],
            },
        ]
        dom_cnt, em_cnt = message.VendorMatcher.sharedIdentifiers(recs)
        self.assertEqual(dom_cnt["shared.com"], 2)
        self.assertEqual(em_cnt["sales@shared.com"], 2)
        self.assertEqual(em_cnt["chp@shared.com"], 1)

    def test_scoreSharedText(self) -> None:
        """Verify scoreSharedText rewards domain terms and ignores stop words."""
        rec = {
            "rfq_id": "02A_Switchgear",
            "category_title": "800VDC Switchgear",
            "vendor_name": "Eaton Canada",
        }
        high = message.VendorMatcher.scoreSharedText(
            "Proposal for Eaton 800VDC switchgear assembly", rec
        )
        low = message.VendorMatcher.scoreSharedText(
            "Request budgetary quotation for Southern Alberta team", rec
        )
        self.assertGreater(high, low)

    def test_belongsToVendor_refs(self) -> None:
        """Verify project header, legacy header, and reference prefix gates."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            cfg_p = root / "rfq_config.json"
            cfg_p.write_text(
                json.dumps(
                    {
                        "project_slug": "hays",
                        "ref_prefix": "HAYS75-2027",
                        "emit_legacy_hcip_headers": False,
                    }
                ),
                encoding="utf-8",
            )
            cfg = core.ProjectConfig.loadStrict(cfg_p, domain_project="hays")
            rec = {
                "key": "01_STAGE__Apex",
                "rfq_id": "01_STAGE",
                "rfq_ref_id": "HAYS75-2027-01_STAGE__Apex",
                "category_title": "Stage Rentals",
                "vendor_name": "Apex Stage",
                "vendor_domains": ["apexstage.ca"],
                "all_known_emails": ["quotes@apexstage.ca"],
            }
            foreign = {
                "x_wmc_project": "hcip",
                "from": "quotes@apexstage.ca",
                "to": "wade@hq.example.com",
                "full_body": "Hello",
            }
            self.assertFalse(
                message.VendorMatcher.belongsToVendor(foreign, rec, config=cfg)
            )
            legacy_only = {
                "has_legacy_hcip_only": True,
                "from": "quotes@apexstage.ca",
                "to": "wade@hq.example.com",
                "full_body": "Hello",
            }
            self.assertFalse(
                message.VendorMatcher.belongsToVendor(
                    legacy_only, rec, config=cfg
                )
            )
            exact_ref = {
                "from": "alt@otherdomain.ca",
                "to": "wade@hq.example.com",
                "full_body": "Reference: HAYS75-2027-01_STAGE__Apex",
            }
            self.assertTrue(
                message.VendorMatcher.belongsToVendor(exact_ref, rec, config=cfg)
            )

    def test_belongsToVendor_shared(self) -> None:
        """Verify shared-domain keyword tiebreak and DSN bounce matching."""
        cfg = core.ProjectConfig.defaultForProject("hcip")
        rec_chp = {
            "key": "01_CHP__Shared",
            "rfq_id": "01_CHP",
            "rfq_ref_id": "HCIP-RFQ-01_CHP__Shared",
            "category_title": "Gas Turbine Generators",
            "vendor_name": "Shared Industrial",
            "vendor_domains": ["sharedind.com"],
            "all_known_emails": ["info@sharedind.com"],
        }
        rec_civil = {
            "key": "06B_CIVIL__Shared",
            "rfq_id": "06B_CIVIL",
            "rfq_ref_id": "HCIP-RFQ-06B_CIVIL__Shared",
            "category_title": "Earthworks Geotech",
            "vendor_name": "Shared Industrial",
            "vendor_domains": ["sharedind.com"],
            "all_known_emails": ["info@sharedind.com"],
        }
        all_recs = [rec_chp, rec_civil]
        shared = message.VendorMatcher.sharedIdentifiers(all_recs)
        msg_civil = {
            "direction": "VENDOR_INBOUND",
            "from": "info@sharedind.com",
            "to": "wade@hq.example.com",
            "subject": "Re: Earthworks Geotech Proposal",
            "delta_body": "Geotech borehole pricing attached.",
            "full_body": "Geotech borehole pricing attached.",
        }
        self.assertTrue(
            message.VendorMatcher.belongsToVendor(
                msg_civil,
                rec_civil,
                all_records=all_recs,
                shared_info=shared,
                config=cfg,
            )
        )
        self.assertFalse(
            message.VendorMatcher.belongsToVendor(
                msg_civil,
                rec_chp,
                all_records=all_recs,
                shared_info=shared,
                config=cfg,
            )
        )

        dsn_msg = {
            "direction": "BOUNCE_DSN",
            "from": "mailer-daemon@googlemail.com",
            "to": "wade@hq.example.com",
            "bounced_emails": ["dead@sharedind.com"],
            "full_body": "550 user unknown",
        }
        self.assertTrue(
            message.VendorMatcher.belongsToVendor(dsn_msg, rec_chp, config=cfg)
        )

    def test_belongsToVendor_watchlist(self) -> None:
        """Verify watchlist email, Message-ID, and label match with project guard."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = core.Paths(projects_root=root, domain_project="hcip")
            paths.ensureDirs()
            cfg = core.ProjectConfig.defaultForProject("hcip")
            wl = core.Watchlist(paths, config=cfg)
            wl.addRule(email="broker@gmail.com", target_key="01_CHP__Finning")
            wl.addRule(message_id="<chain-7@partner.io>", target_key="01_CHP__Finning")
            wl.addRule(label="HCIP-VIP", target_key="01_CHP__Finning")

            rec = {
                "key": "01_CHP__Finning",
                "rfq_id": "01_CHP",
                "rfq_ref_id": "HCIP-RFQ-01_CHP__Finning",
                "category_title": "Gas CHP",
                "vendor_name": "Finning Canada",
                "vendor_domains": ["finning.com"],
                "all_known_emails": ["rep@finning.com"],
            }
            msg_email = {
                "direction": "VENDOR_INBOUND",
                "from": "Broker <broker@gmail.com>",
                "to": "wade@hq.example.com",
                "subject": "Quote update",
                "full_body": "See attached.",
            }
            self.assertTrue(
                message.VendorMatcher.belongsToVendor(
                    msg_email, rec, config=cfg, watchlist=wl
                )
            )
            msg_ref = {
                "direction": "VENDOR_INBOUND",
                "from": "alt@other.org",
                "to": "wade@hq.example.com",
                "references": "<older@x.io> <chain-7@partner.io>",
                "full_body": "Following up.",
            }
            self.assertTrue(
                message.VendorMatcher.belongsToVendor(
                    msg_ref, rec, config=cfg, watchlist=wl
                )
            )
            msg_foreign_proj = {
                "x_wmc_project": "hays75",
                "direction": "VENDOR_INBOUND",
                "from": "broker@gmail.com",
                "to": "wade@hq.example.com",
                "labels": ["HCIP-VIP"],
                "full_body": "Wrong campaign.",
            }
            self.assertFalse(
                message.VendorMatcher.belongsToVendor(
                    msg_foreign_proj, rec, config=cfg, watchlist=wl
                )
            )

    def test_belongsToVendor_workspace(self) -> None:
        """Verify Workspace-CC vendor mail matches while internal mail does not."""
        cfg = core.ProjectConfig.defaultForProject("hcip")
        rec = {
            "key": "01_CHP__Finning",
            "rfq_id": "01_CHP",
            "rfq_ref_id": "HCIP-RFQ-01_CHP__Finning",
            "category_title": "Gas CHP",
            "vendor_name": "Finning Canada",
            "vendor_domains": ["finning.com"],
            "all_known_emails": ["rep@finning.com"],
        }
        cc_vendor = {
            "direction": "VENDOR_INBOUND",
            "from": "Estimator <rep@finning.com>",
            "to": "inquiries@haysinnovation.ca",
            "cc": "family@haysinnovation.ca, wade@metaxy.org",
            "full_body": "Revised spec sheet attached.",
        }
        self.assertTrue(
            message.VendorMatcher.belongsToVendor(cc_vendor, rec, config=cfg)
        )
        internal_only = {
            "direction": "WADE_OUTBOUND",
            "from": "todd@haysinnovation.ca",
            "to": "family@haysinnovation.ca",
            "cc": "admin@haysinnovation.ca, wade@metaxy.org",
            "full_body": "Internal coordination note.",
        }
        self.assertFalse(
            message.VendorMatcher.belongsToVendor(internal_only, rec, config=cfg)
        )


if __name__ == "__main__":
    unittest.main()
