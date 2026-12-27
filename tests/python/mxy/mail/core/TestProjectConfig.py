"""Unit tests for mxy.mail.core.ProjectConfig loading and OPSEC helpers."""

import json
from pathlib import Path
import tempfile
import unittest

from mxy.mail import core  # ProjectConfig


class TestProjectConfig(unittest.TestCase):
    """Verify ProjectConfig normalization, BOM merging, queries, and OPSEC."""

    def test_normalizeCategory(self) -> None:
        """Verify singular/plural category normalization and validation."""
        self.assertEqual(
            core.ProjectConfig.normalizeCategory("Advisors"), "advisor"
        )
        self.assertEqual(
            core.ProjectConfig.validateCategory("communities"), "community"
        )
        with self.assertRaises(ValueError):
            core.ProjectConfig.validateCategory("unknown_bucket")

    def test_fromDict(self) -> None:
        """Verify defaultForProject fields and fromDict baseline hydration."""
        base = core.ProjectConfig.defaultForProject("hays")
        self.assertEqual(base.project_slug, "hays")
        self.assertEqual(base.gmail_label, "HAYS-RFQ")

        cfg = core.ProjectConfig.fromDict(
            {
                "project_slug": "hays",
                "currency": "cad",
                "ref_prefix": "HAYS75-2027-",
                "package_baselines": {"01_TENT": {"baseline_cad": 25000}},
                "compute_variants": {
                    "modes": {
                        "mw": {
                            "sku_a": {
                                "package_baselines_usd": {"01_CHP": 1000}
                            }
                        }
                    }
                },
            },
            domain_project="hays",
        )
        self.assertEqual(cfg.currency, "CAD")
        self.assertEqual(cfg.ref_prefix, "HAYS75-2027")
        self.assertEqual(
            cfg.package_baselines["01_TENT"]["baseline_cad"], 25000
        )
        self.assertTrue("sku_a" in cfg.compute_variants["modes"]["mw"])

    def test_loadStrict_bom(self) -> None:
        """Verify loadStrict merges external bom_source and rejects mismatch."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            rfq_dir = root / "hcip" / "data" / "mail"
            rfq_dir.mkdir(parents=True, exist_ok=True)
            bom_p = root / "hcip" / "data" / "bom_master.json"
            bom_p.write_text(
                json.dumps(
                    {
                        "rfq_package_baselines": {
                            "01_CHP": {"baseline_usd": 900000}
                        }
                    }
                ),
                encoding="utf-8",
            )
            cfg_p = rfq_dir / "rfq_config.json"
            cfg_p.write_text(
                json.dumps(
                    {
                        "project_slug": "hcip",
                        "bom_source": "hcip/data/bom_master.json",
                    }
                ),
                encoding="utf-8",
            )
            loaded = core.ProjectConfig.load(cfg_p, domain_project="hcip")
            self.assertEqual(
                loaded.package_baselines["01_CHP"]["baseline_usd"], 900000
            )
            with self.assertRaises(ValueError):
                core.ProjectConfig.loadStrict(cfg_p, domain_project="other")

            fallback = core.ProjectConfig.load(
                rfq_dir / "missing.json", domain_project="hcip"
            )
            self.assertEqual(fallback.project_slug, "hcip")

    def test_loadStrict_finance(self) -> None:
        """Verify finance/bom.json resolves before legacy hcip_bom_v12.json."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            data_dir = root / "hcip" / "data"
            rfq_dir = data_dir / "mail"
            fin_dir = data_dir / "finance"
            rfq_dir.mkdir(parents=True, exist_ok=True)
            fin_dir.mkdir(parents=True, exist_ok=True)

            legacy_p = data_dir / "hcip_bom_v12.json"
            legacy_p.write_text(
                json.dumps(
                    {
                        "rfq_package_baselines": {
                            "01_CHP": {"baseline_usd": 850000}
                        }
                    }
                ),
                encoding="utf-8",
            )
            cfg_p = rfq_dir / "rfq_config.json"
            cfg_p.write_text(
                json.dumps(
                    {
                        "project_slug": "hcip",
                        "bom_source": "hcip/data/hcip_bom_v12.json",
                    }
                ),
                encoding="utf-8",
            )
            only_legacy = core.ProjectConfig.loadStrict(
                cfg_p, domain_project="hcip"
            )
            self.assertEqual(
                only_legacy.bom_source, "hcip/data/hcip_bom_v12.json"
            )
            self.assertEqual(
                only_legacy.package_baselines["01_CHP"]["baseline_usd"], 850000
            )

            fin_bom = fin_dir / "bom.json"
            fin_bom.write_text(
                json.dumps(
                    {
                        "rfq_package_baselines": {
                            "01_CHP": {"baseline_usd": 925000}
                        }
                    }
                ),
                encoding="utf-8",
            )
            dual_cfg = core.ProjectConfig.loadStrict(
                cfg_p, domain_project="hcip"
            )
            self.assertEqual(dual_cfg.bom_source, "hcip/data/finance/bom.json")
            self.assertEqual(
                dual_cfg.package_baselines["01_CHP"]["baseline_usd"], 925000
            )

            legacy_p.unlink()
            migrated_cfg = core.ProjectConfig.loadStrict(
                cfg_p, domain_project="hcip"
            )
            self.assertEqual(
                migrated_cfg.bom_source, "hcip/data/finance/bom.json"
            )
            self.assertEqual(
                migrated_cfg.package_baselines["01_CHP"]["baseline_usd"],
                925000,
            )

            custom_p = data_dir / "bom_custom.json"
            custom_p.write_text(
                json.dumps(
                    {
                        "rfq_package_baselines": {
                            "01_CHP": {"baseline_usd": 777000}
                        }
                    }
                ),
                encoding="utf-8",
            )
            cfg_p.write_text(
                json.dumps(
                    {
                        "project_slug": "hcip",
                        "bom_source": "hcip/data/bom_custom.json",
                    }
                ),
                encoding="utf-8",
            )
            explicit_cfg = core.ProjectConfig.loadStrict(
                cfg_p, domain_project="hcip"
            )
            self.assertEqual(
                explicit_cfg.bom_source, "hcip/data/bom_custom.json"
            )
            self.assertEqual(
                explicit_cfg.package_baselines["01_CHP"]["baseline_usd"],
                777000,
            )

    def test_resolvePolicy(self) -> None:
        """Verify ProjectConfig OPSEC preset, policy, and outbound checks."""
        cfg = core.ProjectConfig.fromDict(
            {
                "project_slug": "hcip",
                "forbidden_outbound_substrings": ["CONFIDENTIAL_SKU"],
                "contact_categories": {
                    "vendor": {
                        "opsec_tier": 1,
                        "forbidden_outbound_substrings": ["VERA_RUBIN"],
                    }
                },
            },
            domain_project="hcip",
        )
        preset = cfg.categoryPreset("vendor")
        self.assertEqual(preset["opsec_tier"], 1)
        policy = cfg.resolvePolicy("vendor")
        self.assertTrue("VERA_RUBIN" in policy["forbidden_outbound_substrings"])
        with self.assertRaises(ValueError):
            cfg.validateOutbound(
                plain_body="Contains VERA_RUBIN spec",
                extra_forbidden=("VERA_RUBIN",),
            )

    def test_selfAddresses(self) -> None:
        """Verify selfAddresses, Sent query, and Drafts query construction."""
        cfg = core.ProjectConfig.fromDict(
            {
                "gmail_user": "Wade@Hq.Example.com",
                "gmail_cc": "Team@Hq.Example.com, Archive@Hq.Example.com",
            }
        )
        self.assertEqual(
            cfg.selfAddresses(),
            {"wade@hq.example.com", "team@hq.example.com", "archive@hq.example.com"},
        )
        sent_q = cfg.buildSentQuery(["rep@vendor.com"])
        drafts_q = cfg.buildDraftsQuery(["rep@vendor.com"])
        self.assertTrue(
            "to:rep@vendor.com" in sent_q,
            f"Missing to:rep@vendor.com in {len(sent_q)}B (head={sent_q[ : 120]!r})",
        )
        self.assertTrue(
            'subject:"Re:"' in drafts_q,
            f"Missing Re: clause in {len(drafts_q)}B (head={drafts_q[ : 120]!r})",
        )

    def test_summarizeManifest(self) -> None:
        """Verify reference formatting, subject template, and manifest summary."""
        cfg = core.ProjectConfig.defaultForProject("hcip")
        ref_id = cfg.formatRefId("01_CHP__Finning")
        self.assertEqual(ref_id, "HCIP-RFQ-01_CHP__Finning")
        self.assertEqual(
            cfg.formatRefFooter(ref_id),
            "Reference: HCIP-RFQ-01_CHP__Finning",
        )
        subj = cfg.formatSubject("Gas CHP", "Acme Ag-Energy", "Finning")
        self.assertTrue(
            "Gas CHP" in subj,
            f"Missing Gas CHP in {len(subj)}B (head={subj[ : 120]!r})",
        )
        self.assertFalse(core.ProjectConfig.summarizeManifest(None)["present"])

    def test_fromDict_watchlist(self) -> None:
        """Verify optional watchlist config section hydration and defaults."""
        empty_cfg = core.ProjectConfig.fromDict({"project_slug": "demo"})
        self.assertEqual(empty_cfg.watchlist, {})

        cfg = core.ProjectConfig.fromDict(
            {
                "project_slug": "demo",
                "watchlist": {
                    "emails": ["  Alice@Example.com ", ""],
                    "domains": ["vendor.io"],
                    "subjects": ["RFQ Scope"],
                    "message_ids": ["<abc@vendor.io>"],
                    "gmail_labels": ["DEMO-WATCH"],
                    "rules": [
                        {"id": "r1", "domain": "partner.ca", "target_key": "k1"}
                    ],
                },
            },
            domain_project="demo",
        )
        self.assertEqual(cfg.watchlist["emails"], ["Alice@Example.com"])
        self.assertEqual(cfg.watchlist["domains"], ["vendor.io"])
        self.assertEqual(cfg.watchlist["subjects"], ["RFQ Scope"])
        self.assertEqual(cfg.watchlist["message_ids"], ["<abc@vendor.io>"])
        self.assertEqual(cfg.watchlist["gmail_labels"], ["DEMO-WATCH"])
        self.assertEqual(len(cfg.watchlist["rules"]), 1)
        self.assertEqual(cfg.watchlist["rules"][0]["id"], "r1")

    def test_fromDict_identity(self) -> None:
        """Verify first-party domain and address field hydration defaults."""
        base = core.ProjectConfig.fromDict({"project_slug": "hcip"})
        self.assertEqual(base.first_party_domains, ())
        self.assertEqual(base.first_party_addresses, ())
        self.assertTrue(base.use_default_first_party)

        cfg = core.ProjectConfig.fromDict(
            {
                "project_slug": "hcip",
                "first_party_domains": [" ag.haysinnovation.ca ", ""],
                "first_party_addresses": ["desk@partner.ca"],
                "use_default_first_party": False,
            },
            domain_project="hcip",
        )
        self.assertEqual(cfg.first_party_domains, ("ag.haysinnovation.ca",))
        self.assertEqual(cfg.first_party_addresses, ("desk@partner.ca",))
        self.assertFalse(cfg.use_default_first_party)

    def test_identityPolicy(self) -> None:
        """Verify identityPolicy property merges Workspace defaults and cfg."""
        cfg = core.ProjectConfig.fromDict(
            {
                "project_slug": "hcip",
                "gmail_user": "wade@hq.example.com",
                "gmail_cc": "ops@metaxy.org",
                "first_party_domains": ["compute.haysinnovation.ca"],
                "first_party_addresses": ["board@hays75.ca"],
            },
            domain_project="hcip",
        )
        policy = cfg.identityPolicy
        self.assertIs(policy(), policy)
        self.assertTrue(policy.isFirstPartyAddress("inquiries@haysinnovation.ca"))
        self.assertTrue(policy.isFirstPartyAddress("family@haysinnovation.ca"))
        self.assertTrue(policy.isFirstPartyAddress("sherry@haysinnovation.ca"))
        self.assertTrue(policy.isFirstPartyAddress("ops@metaxy.org"))
        self.assertTrue(policy.isFirstPartyAddress("node@compute.haysinnovation.ca"))
        self.assertTrue(policy.isFirstPartyAddress("board@hays75.ca"))
        self.assertFalse(policy.isFirstPartyAddress("rep@vendor.com"))
        self.assertEqual(
            cfg.selfAddresses(), {"wade@hq.example.com", "ops@metaxy.org"}
        )


if __name__ == "__main__":
    unittest.main()
