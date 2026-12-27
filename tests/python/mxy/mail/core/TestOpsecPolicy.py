"""Unit tests for mxy.mail.core.OpsecPolicy multi-hat OPSEC and manifests."""

import unittest

from mxy.mail import core  # OpsecPolicy, ProjectConfig


class TestOpsecPolicy(unittest.TestCase):
    """Verify strictest-union OPSEC resolution, outbound guards, and specs."""

    def _sampleConfig(self) -> core.ProjectConfig:
        """Build an in-memory ProjectConfig with multi-category OPSEC rules."""
        return core.ProjectConfig.fromDict(
            {
                "project_slug": "demo",
                "gmail_user": "wade@hq.example.com",
                "gmail_cc": "ops@hq.example.com",
                "forbidden_outbound_substrings": ["TOP_SECRET"],
                "contact_categories": {
                    "community": {
                        "opsec_tier": 1,
                        "forbidden_outbound_substrings": ["NVL72", "GPU"],
                        "always_forbidden_outbound_substrings": [
                            "INTERNAL_PIN"
                        ],
                        "draft_prompt_rules": ["Keep tone agricultural."],
                    },
                    "advisor": {
                        "opsec_tier": 3,
                        "forbidden_outbound_substrings": ["PRE_NDA_ONLY"],
                    },
                },
            },
            domain_project="demo",
        )

    def test_categoryPreset(self) -> None:
        """Verify vendor CC defaults vs outreach omit_ref_footer presets."""
        cfg = self._sampleConfig()
        vendor = core.OpsecPolicy.categoryPreset(cfg, "vendors")
        self.assertEqual(vendor["category"], "vendor")
        self.assertEqual(vendor["gmail_cc"], "ops@hq.example.com")
        self.assertFalse(vendor["omit_ref_footer"])

        advisor = core.OpsecPolicy.categoryPreset(cfg, "advisors")
        self.assertEqual(advisor["category"], "advisor")
        self.assertEqual(advisor["gmail_cc"], "")
        self.assertTrue(advisor["omit_ref_footer"])

    def test_resolvePolicy(self) -> None:
        """Verify strictest-union forbidden terms and NDA tier-3 relaxation."""
        cfg = self._sampleConfig()
        pre_nda = core.OpsecPolicy.resolvePolicy(
            cfg, "advisor", roles=("community",), nda_signed=False
        )
        self.assertEqual(pre_nda["opsec_tier"], 1)
        self.assertTrue("NVL72" in pre_nda["forbidden_outbound_substrings"])
        self.assertTrue(
            "INTERNAL_PIN" in pre_nda["forbidden_outbound_substrings"]
        )

        post_nda = core.OpsecPolicy.resolvePolicy(
            cfg, "advisor", roles=("community",), nda_signed=True
        )
        self.assertEqual(post_nda["opsec_tier"], 3)
        self.assertTrue(
            "NVL72" not in post_nda["forbidden_outbound_substrings"]
        )
        self.assertTrue(
            "INTERNAL_PIN" in post_nda["forbidden_outbound_substrings"]
        )

    def test_findViolations(self) -> None:
        """Verify findViolations reports all matching fields without config."""
        clean = core.OpsecPolicy.findViolations(
            ("NVL72", ""),
            subject="Greenhouse Quote",
            plain_body="Clean scope.",
        )
        self.assertEqual(clean, [])
        hits = core.OpsecPolicy.findViolations(
            ("NVL72", "SECRET", "NVL72"),
            subject="nvl72 inquiry",
            plain_body="Plain body",
            html_body="Contains secret leak",
        )
        self.assertEqual(
            hits, [("Subject", "NVL72"), ("HTML body", "SECRET")]
        )

    def test_checkOutbound(self) -> None:
        """Verify checkOutbound blocks leaks with optional context and scope."""
        core.OpsecPolicy.checkOutbound(
            ("SECRET_TOKEN",),
            subject="General Update",
            plain_body="All clear.",
        )
        with self.assertRaises(ValueError) as ctx:
            core.OpsecPolicy.checkOutbound(
                ("SECRET_TOKEN",),
                subject="Draft",
                plain_body="Mentions secret_token here.",
                context_label="email_1",
                scope_label="general",
            )
        err = str(ctx.exception)
        self.assertTrue(
            "Plain body for 'email_1'" in err,
            f"Missing context in {len(err)}B (head={err[ : 120]!r})",
        )
        self.assertTrue(
            "in project 'general'" in err,
            f"Missing scope in {len(err)}B (head={err[ : 120]!r})",
        )

    def test_validateOutbound(self) -> None:
        """Verify validateOutbound blocks forbidden terms case-insensitively."""
        cfg = self._sampleConfig()
        core.OpsecPolicy.validateOutbound(
            cfg,
            subject="Greenhouse Quote",
            plain_body="Clean agricultural scope.",
        )
        with self.assertRaises(ValueError):
            core.OpsecPolicy.validateOutbound(
                cfg,
                subject="Update",
                plain_body="Includes nvl72 cluster rack.",
                extra_forbidden=("NVL72",),
                context_label="unit_test",
            )

    def test_summarizeManifest(self) -> None:
        """Verify manifest notes, entities, site_cad, and collection specs."""
        empty = core.OpsecPolicy.summarizeManifest(None)
        self.assertFalse(empty["present"])
        summary = core.OpsecPolicy.summarizeManifest(
            {
                "schema_version": "2.0",
                "manifest_id": "demo_m",
                "project": "demo",
                "title": "Demo Manifest",
                "corporate_entities": [{"legal_name": "Metaxy Research Inc."}],
                "site_cad": {
                    "default_site_id": "hays",
                    "presets": ["alpha"],
                },
                "collections": {
                    "notes": {
                        "items": [
                            {
                                "id": "n1",
                                "path": "data/notes/n1.md",
                                "summary": "First note",
                            }
                        ]
                    },
                    "financial_cpa": {"bom_json": "data/bom.json"},
                },
            }
        )
        self.assertTrue(summary["present"])
        self.assertEqual(summary["entities"], ("Metaxy Research Inc.",))
        self.assertEqual(len(summary["notes"]), 1)
        self.assertEqual(
            summary["specs"]["financial_cpa"]["bom_json"], "data/bom.json"
        )


if __name__ == "__main__":
    unittest.main()
