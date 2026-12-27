"""Unit tests for mxy.mail.catalog.MimeBuilder MIME headers and previews."""

from pathlib import Path
import tempfile
import unittest

from mxy.mail import catalog  # MimeBuilder
from mxy.mail import core  # ProjectConfig


class TestMimeBuilder(unittest.TestCase):
    """Verify address parsing, BOM metadata, MIME OPSEC, and preview files."""

    def test_parseEmails(self) -> None:
        """Verify email deduplication, consumer domain filter, and CC merge."""
        addrs = catalog.MimeBuilder.parseEmails(
            "Rep@Finning.com, rep@finning.com"
        )
        self.assertEqual(addrs, ["rep@finning.com"])
        doms = catalog.MimeBuilder.parseDomains("gmail.com, @finning.com.")
        self.assertEqual(doms, ["finning.com"])
        cc = catalog.MimeBuilder.mergeCc(
            "ops@hq.example.com",
            ["ae@finning.com", "wade@hq.example.com"],
            ["rep@finning.com"],
            sender_email="wade@hq.example.com",
        )
        self.assertEqual(cc, "ops@hq.example.com, ae@finning.com")

    def test_parseDomains_firstParty(self) -> None:
        """Verify first-party Workspace and metaxy domains are excluded."""
        cfg = core.ProjectConfig.fromDict(
            {
                "project_slug": "hcip",
                "first_party_domains": ["compute.haysinnovation.ca"],
            },
            domain_project="hcip",
        )
        doms = catalog.MimeBuilder.parseDomains(
            "hq.example.com, metaxy.org, haysinnovation.ca, "
            "compute.haysinnovation.ca, finning.com",
            config=cfg,
        )
        self.assertEqual(doms, ["finning.com"])

    def test_bomMeta(self) -> None:
        """Verify BOM metadata lookup and Gmail external thread queries."""
        cfg = core.ProjectConfig.fromDict(
            {
                "project_slug": "hcip",
                "bom_source": "bom.json",
                "package_baselines": {"01_CHP": {"baseline_usd": 750000}},
            },
            domain_project="hcip",
        )
        meta = catalog.MimeBuilder.bomMeta(
            {"rfq_id": "01_CHP", "category_title": "CHP"}, config=cfg
        )
        self.assertEqual(meta["baseline_usd"], 750000)
        query = catalog.MimeBuilder.externalQuery(
            ["rep@finning.com"], ["finning.com"]
        )
        self.assertTrue(
            "from:finning.com" in query,
            f"Missing domain term in {len(query)}B (head={query[ : 120]!r})",
        )
        self.assertTrue(
            "to:rep@finning.com" in query,
            f"Missing recipient term in {len(query)}B (head={query[ : 120]!r})",
        )

    def test_buildMessage(self) -> None:
        """Verify campaign-agnostic DTO builds unfolded threaded MIME."""
        msg = catalog.MimeBuilder.buildMessage(
            {
                "from_addr": "Alex <alex@example.com>",
                "to": ["dana@example.org"],
                "cc": ["ops@example.com"],
                "bcc": "audit@example.com",
                "reply_to": "reply@example.com",
                "subject": "Re: Project Sync",
                "plain_body": "Plain text note.",
                "html_body": "<" + "p>Plain text note.</" + "p>",
                "in_reply_to": "<m1@example.org>",
                "references": ["<m0@example.org>", "<m1@example.org>"],
                "id_prefix": "mail-sync",
                "id_domain": "example.com",
                "date_ts": 1796655000.0,
                "headers": {"X-WMC-Project": "general", "X-Empty": ""},
            }
        )
        self.assertEqual(msg["From"], "Alex <alex@example.com>")
        self.assertEqual(msg["To"], "dana@example.org")
        self.assertEqual(msg["Cc"], "ops@example.com")
        self.assertEqual(msg["Bcc"], "audit@example.com")
        self.assertEqual(msg["Reply-To"], "reply@example.com")
        self.assertEqual(msg["In-Reply-To"], "<m1@example.org>")
        self.assertEqual(msg["References"], "<m0@example.org> <m1@example.org>")
        self.assertEqual(msg["Message-ID"], "<mail-sync-1796655000@example.com>")
        self.assertEqual(msg["X-WMC-Project"], "general")
        self.assertIsNone(msg["X-Empty"])
        self.assertTrue(msg.is_multipart())

        plain_only = catalog.MimeBuilder.buildMessage(
            {
                "to": "dana@example.org",
                "subject": "Plain Only",
                "plain_body": "Just plain text.",
            },
            clock_fn=lambda: 1796655001.0,
        )
        self.assertFalse(plain_only.is_multipart())
        self.assertEqual(
            plain_only["Message-ID"], "<wmc-msg-1796655001@hq.example.com>"
        )

    def test_buildMessage_opsec(self) -> None:
        """Verify buildMessage rejects missing To and forbidden substrings."""
        with self.assertRaises(ValueError):
            catalog.MimeBuilder.buildMessage({"to": [], "subject": "Empty"})
        with self.assertRaises(ValueError):
            catalog.MimeBuilder.buildMessage(
                {
                    "to": ["dana@example.org"],
                    "subject": "Briefing",
                    "plain_body": "Mentions SECRET_KEY in text.",
                    "forbidden_substrings": ["SECRET_KEY"],
                    "context_label": "dto_test",
                }
            )

    def test_createMime(self) -> None:
        """Verify multipart MIME headers and forbidden substring blocking."""
        cfg = core.ProjectConfig.fromDict(
            {
                "project_slug": "hcip",
                "forbidden_outbound_substrings": ["SECRET_CODE"],
            },
            domain_project="hcip",
        )
        rec = {
            "key": "01_CHP__Finning",
            "rfq_ref_id": "HCIP-01_CHP__Finning",
            "subject": "Request for Quotation - CHP",
            "plain_body": "Clean engineering scope.",
            "html_body": "<" + "p>Clean engineering scope.</" + "p>",
            "cc": "ops@hq.example.com",
            "extra_cc": [],
            "bad_emails": [],
        }
        msg = catalog.MimeBuilder.createMime(
            rec, ["rep@finning.com"], config=cfg
        )
        self.assertEqual(msg["X-WMC-Project"], "hcip")
        self.assertEqual(msg["X-WMC-RFQ-Key"], "01_CHP__Finning")
        self.assertGreater(len(catalog.MimeBuilder.serializeMime(msg)), 50)

        bad_rec = {**rec, "plain_body": "Contains SECRET_CODE leak"}
        with self.assertRaises(ValueError):
            catalog.MimeBuilder.createMime(
                bad_rec, ["rep@finning.com"], config=cfg
            )

    def test_writePreviews(self) -> None:
        """Verify .txt and .html preview creation and overwrite guard."""
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp).resolve() / "out_rfqs"
            rec = {
                "key": "01_CHP__Finning",
                "to": "rep@finning.com",
                "effective_cc": "ops@hq.example.com",
                "phones": "403-555-0100",
                "subject": "RFQ - CHP",
                "plain_body": "Body text",
                "html_body": "<" + "p>Body text</" + "p>",
            }
            self.assertTrue(catalog.MimeBuilder.writePreviews(out_dir, rec))
            self.assertTrue(catalog.MimeBuilder.previewExists(out_dir, rec))
            self.assertFalse(
                catalog.MimeBuilder.writePreviews(
                    out_dir, rec, overwrite=False
                )
            )


if __name__ == "__main__":
    unittest.main()
