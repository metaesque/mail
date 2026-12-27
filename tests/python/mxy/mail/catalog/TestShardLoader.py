"""Unit tests for mxy.mail.catalog.ShardLoader contact shards and OPSEC."""

import json
from pathlib import Path
import tempfile
import unittest

from mxy.mail import catalog  # ShardLoader
from mxy.mail import core  # ProjectConfig


class TestShardLoader(unittest.TestCase):
    """Verify slug normalization, filters, shard parsing, and OPSEC gates."""

    def test_normalizeSlug(self) -> None:
        """Verify slug normalization and personKey formatting."""
        self.assertEqual(
            catalog.ShardLoader.normalizeSlug("person__Dr. Paul Parks!"),
            "dr_paul_parks",
        )
        self.assertEqual(
            catalog.ShardLoader.personKey("Dr. Paul Parks"),
            "person__dr_paul_parks",
        )
        self.assertEqual(
            catalog.ShardLoader.personKey("Paul", key_override="custom__paul"),
            "custom__paul",
        )

    def test_parseRoles(self) -> None:
        """Verify plural role normalization and multi-role category filter."""
        roles = catalog.ShardLoader.parseRoles(
            "Advisors, communities; advisor"
        )
        self.assertEqual(roles, ["advisor", "community"])
        recs = [
            {
                "key": "person__a",
                "primary_category": "advisor",
                "roles": ["community"],
            },
            {"key": "01_CHP__b", "primary_category": "vendor", "roles": []},
        ]
        self.assertEqual(
            len(catalog.ShardLoader.filterByCategory(recs, "communities")), 1
        )
        self.assertEqual(
            len(catalog.ShardLoader.filterByCategory(recs, "vendors")), 1
        )

    def test_filterByRegex(self) -> None:
        """Verify case-insensitive regex compilation and invalid pattern error."""
        recs = [
            {
                "key": "person__paul",
                "vendor_name": "Dr. Paul Parks",
                "roles": ["advisor"],
            },
            {
                "key": "01_CHP__finning",
                "vendor_name": "Finning Canada",
                "roles": [],
            },
        ]
        matched = catalog.ShardLoader.filterByRegex(recs, "paul")
        self.assertEqual([r["key"] for r in matched], ["person__paul"])
        with self.assertRaises(ValueError):
            catalog.ShardLoader.compileRegex("[unclosed")

    def test_buildContacts(self) -> None:
        """Verify shard loading, strictest-union OPSEC, and duplicate guard."""
        cfg = core.ProjectConfig.fromDict(
            {
                "project_slug": "hcip",
                "contact_categories": {
                    "community": {
                        "opsec_tier": 1,
                        "forbidden_outbound_substrings": ["NVL72"],
                    },
                    "advisor": {"opsec_tier": 3},
                },
            },
            domain_project="hcip",
        )
        loader = catalog.ShardLoader(config=cfg)
        with tempfile.TemporaryDirectory() as tmp:
            c_dir = Path(tmp).resolve() / "contacts"
            c_dir.mkdir(parents=True, exist_ok=True)
            adv_p = c_dir / "advisor.json"
            adv_p.write_text(
                json.dumps(
                    {
                        "category": "advisor",
                        "contacts": [
                            {
                                "name": "Dr. Paul Parks",
                                "org": "AMA",
                                "emails": ["paul@ama.ab.ca"],
                                "roles": ["community"],
                                "initial_subject": "Regional Health Briefing",
                                "initial_markdown": "Looking forward to meeting.",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            cat_slug, parsed_items = catalog.ShardLoader.parseShard(adv_p)
            self.assertEqual(cat_slug, "advisor")
            self.assertEqual(len(parsed_items), 1)

            records = loader.buildContacts(c_dir)
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0]["key"], "person__dr_paul_parks")
            self.assertEqual(records[0]["opsec_tier"], 1)
            self.assertTrue(records[0]["has_initial_outreach"])

            with self.assertRaises(ValueError):
                loader.buildContacts(
                    c_dir, existing_keys=("person__dr_paul_parks",)
                )


if __name__ == "__main__":
    unittest.main()
