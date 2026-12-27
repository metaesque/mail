"""Unit tests for mxy.mail.core.Watchlist guards, merging, matching, and suggest."""

import json
from pathlib import Path
import tempfile
import unittest

from mxy.mail import core  # Paths, ProjectConfig, Watchlist


class TestWatchlist(unittest.TestCase):
    """Verify core.Watchlist freemail blocking, config merge, matching, and suggest."""

    @staticmethod
    def _makeFixture(
        root: Path, wl_cfg: dict = None
    ) -> tuple:
        """Create isolated demo campaign Paths, ProjectConfig, and Watchlist."""
        paths = core.Paths(projects_root=root, domain_project="demo")
        paths.ensureDirs()
        raw_cfg = {
            "project_slug": "demo",
            "gmail_user": "wade@hq.example.com",
            "gmail_label": "DEMO-RFQ",
        }
        if wl_cfg:
            raw_cfg["watchlist"] = wl_cfg
        paths.configPath.write_text(json.dumps(raw_cfg), encoding="utf-8")
        cfg = core.ProjectConfig.loadStrict(paths.configPath, domain_project="demo")
        return paths, cfg, core.Watchlist(paths, config=cfg)

    def test_isFreemailDomain(self) -> None:
        """Verify freemail domain and subdomain detection vs corporate hosts."""
        self.assertTrue(core.Watchlist.isFreemailDomain("gmail.com"))
        self.assertTrue(core.Watchlist.isFreemailDomain("@OUTLOOK.COM"))
        self.assertTrue(core.Watchlist.isFreemailDomain("mail.yahoo.com"))
        self.assertTrue(core.Watchlist.isFreemailDomain("proton.me"))
        self.assertFalse(core.Watchlist.isFreemailDomain("finning.com"))
        self.assertFalse(core.Watchlist.isFreemailDomain("hq.example.com"))

    def test_validateRule_freemail(self) -> None:
        """Verify bare freemail domain wildcards fail unless scoped."""
        for bad_dom in ("gmail.com", "*.googlemail.com", "icloud.com", "yahoo.com"):
            with self.assertRaises(ValueError):
                core.Watchlist.validateRule({"domain": bad_dom})

        scoped_email = core.Watchlist.validateRule(
            {"domain": "gmail.com", "email": "vendor.rep@gmail.com"}
        )
        self.assertEqual(scoped_email["email"], "vendor.rep@gmail.com")
        self.assertEqual(scoped_email["domain"], "gmail.com")

        scoped_thread = core.Watchlist.validateRule(
            {"domain": "gmail.com", "message_id": "<msg-1@gmail.com>"}
        )
        self.assertEqual(scoped_thread["message_id"], "msg-1@gmail.com")

        scoped_subj = core.Watchlist.validateRule(
            {"domain": "outlook.com", "subject": "HCIP Quote"}
        )
        self.assertEqual(scoped_subj["subject"], "HCIP Quote")

        with self.assertRaises(ValueError):
            core.Watchlist.validateRule({"note": "empty rule"})

    def test_loadMerged_dedup(self) -> None:
        """Verify rfq_config.json merges with watchlist.json without duplicates."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            _, _, wl = self._makeFixture(
                root,
                wl_cfg={
                    "domains": ["finning.com"],
                    "emails": ["alice@gmail.com"],
                    "gmail_labels": ["DEMO-VIP"],
                },
            )
            wl.addRule(domain="finning.com")
            wl.addRule(domain="cat.com", target_key="01_CHP__Cat")
            merged = wl.loadMerged()
            self.assertEqual(len(merged), 4)
            sources = {r.get("domain") or r.get("email") or r.get("label"): r["source"] for r in merged}
            self.assertEqual(sources["finning.com"], "config")
            self.assertEqual(sources["alice@gmail.com"], "config")
            self.assertEqual(sources["DEMO-VIP"], "config")
            self.assertEqual(sources["cat.com"], "watchlist")

    def test_addRule_persist(self) -> None:
        """Verify atomic addRule persistence and idempotent upsert."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths, _, wl = self._makeFixture(root)
            r1 = wl.addRule(email="Bob@Vendor.io", target_key="k1", note="Primary")
            self.assertTrue(paths.watchlistPath.is_file())
            self.assertEqual(r1["email"], "bob@vendor.io")
            wl.addRule(email="bob@vendor.io", target_key="k1", note="Updated")
            doc = wl.loadFile()
            self.assertEqual(len(doc["rules"]), 1)
            self.assertEqual(doc["rules"][0]["note"], "Updated")

    def test_removeRule_guard(self) -> None:
        """Verify removeRule deletes mutable rules and protects config rules."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            _, _, wl = self._makeFixture(root, wl_cfg={"domains": ["locked.ca"]})
            added = wl.addRule(domain="mutable.ca")
            removed = wl.removeRule(rule_id=added["id"])
            self.assertEqual(len(removed), 1)
            self.assertEqual(wl.loadFile()["rules"], [])
            with self.assertRaises(ValueError):
                wl.removeRule(domain="locked.ca")

    def test_matchesEntry_all(self) -> None:
        """Verify email, domain, subject, Message-ID chain, and label matching."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            _, _, wl = self._makeFixture(root)
            wl.addRule(email="rep@gmail.com", target_key="k_email")
            wl.addRule(domain="acme-power.com", target_key="k_dom")
            wl.addRule(subject="Gas CHP Pricing", target_key="k_subj")
            wl.addRule(message_id="<root-42@partner.io>", target_key="k_mid")
            wl.addRule(label="DEMO-PRIORITY", target_key="k_lbl")
            wl.addRule(domain="gmail.com", subject="Scoped Thread", target_key="k_and")

            e1 = {"from": "Rep <rep@gmail.com>", "subject": "Hello"}
            self.assertEqual(len(wl.matchesEntry(e1, target_key="k_email")), 1)
            self.assertEqual(wl.matchesEntry(e1, target_key="k_dom"), [])

            e2 = {"from": "sales@sub.acme-power.com", "subject": "Re: Fwd: Gas CHP Pricing"}
            self.assertEqual(len(wl.matchesEntry(e2, target_key="k_dom")), 1)
            self.assertEqual(len(wl.matchesEntry(e2, target_key="k_subj")), 1)

            e3 = {
                "from": "other@example.org",
                "references": "<older@x.io> <root-42@partner.io>",
                "labels": ["INBOX", "demo-priority"],
            }
            self.assertEqual(len(wl.matchesEntry(e3, target_key="k_mid")), 1)
            self.assertEqual(len(wl.matchesEntry(e3, target_key="k_lbl")), 1)

            e4_miss = {"from": "someone@gmail.com", "subject": "Unrelated"}
            self.assertEqual(wl.matchesEntry(e4_miss, target_key="k_and"), [])
            e4_hit = {"from": "someone@gmail.com", "subject": "Re: Scoped Thread update"}
            self.assertEqual(len(wl.matchesEntry(e4_hit, target_key="k_and")), 1)

    def test_buildRawTerms(self) -> None:
        """Verify safe X-GM-RAW query compilation and freemail omission."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            _, _, wl = self._makeFixture(root)
            wl.addRule(email="rep@gmail.com")
            wl.addRule(domain="finning.com")
            wl.addRule(subject="CHP Quote")
            wl.addRule(message_id="<m1@finning.com>")
            wl.addRule(label="DEMO-RFQ")
            wl.addRule(domain="gmail.com", subject="Private Thread")

            terms = wl.buildRawTerms()
            joined = " || ".join(terms)
            for needle in (
                "(from:rep@gmail.com OR to:rep@gmail.com)",
                "(from:@finning.com OR to:@finning.com)",
                'subject:"CHP Quote"',
                "rfc822msgid:m1@finning.com",
                'label:"DEMO-RFQ"',
                'subject:"Private Thread"',
            ):
                self.assertTrue(
                    needle in joined,
                    f"Missing {needle!r} in {len(joined)}B (head={joined[:120]!r})",
                )
            for bad_clause in ("from:@gmail.com", "to:@gmail.com"):
                self.assertFalse(
                    bad_clause in joined,
                    f"Unexpected freemail wildcard {bad_clause!r} in {joined[:160]!r}",
                )

    def test_suggestRules(self) -> None:
        """Verify offline suggestions propose safe rules from state and records."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            _, _, wl = self._makeFixture(root)
            state = {
                "threads": {
                    "01_CHP__Vendor": {
                        "messages": {
                            "101": {
                                "from": "Alice <alice@gmail.com>",
                                "to": "wade@hq.example.com",
                                "message_id": "<reply-101@gmail.com>",
                                "direction": "VENDOR_REPLY",
                                "labels": ["HCIP-PRIORITY"],
                            },
                            "102": {
                                "from": "sales@turbines.io",
                                "to": "wade@hq.example.com",
                                "message_id": "<reply-102@turbines.io>",
                                "direction": "VENDOR_REPLY",
                            },
                        }
                    }
                }
            }
            records = [
                {"rfq_key": "02_BESS__Cell", "emails": ["quote@bess-corp.com"]},
                {
                    "key": "01_PWR__Acme_Power",
                    "all_known_emails": ["sales@acme.test"],
                    "vendor_domains": ["acme.test"],
                },
            ]
            sugs = wl.suggestRules(state=state, records=records, limit=15)
            self.assertTrue(len(sugs) >= 5)
            self.assertFalse(any(r.get("domain") == "gmail.com" for r in sugs))
            self.assertTrue(any(r.get("email") == "alice@gmail.com" for r in sugs))
            self.assertTrue(any(r.get("domain") == "turbines.io" for r in sugs))
            self.assertTrue(any(r.get("domain") == "bess-corp.com" for r in sugs))
            self.assertTrue(any(r.get("domain") == "acme.test" for r in sugs))
            self.assertTrue(any(r.get("message_id") == "reply-101@gmail.com" for r in sugs))
            self.assertTrue(any(r.get("label") == "DEMO-RFQ" for r in sugs))


if __name__ == "__main__":
    unittest.main()
