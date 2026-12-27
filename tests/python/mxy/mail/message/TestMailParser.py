"""Unit tests for mxy.mail.message.MailParser MIME, DSN, OOO, and inline parsing."""

import email
from email.message import EmailMessage
import email.policy
from pathlib import Path
import tempfile
import unittest

from mxy.mail import core  # ProjectConfig
from mxy.mail import message  # DocExtractor, MailParser


class TestMailParser(unittest.TestCase):
    """Verify inline reply cues, DSN bounce parsing, OOOs, and attachments."""

    def _assertHas(self, needle: str, buf: str) -> None:
        """Assert needle appears in buf with bounded head preview diagnostics."""
        self.assertTrue(
            needle in buf,
            f"Missing {needle!r} in {len(buf)}B (head={buf[:120]!r})",
        )

    def test_stripQuoted(self) -> None:
        """Verify quoted history stripping vs inline reply cue preservation."""
        normal = (
            "Attached is our formal quote.\n\n"
            "On Mon, Dec 7, 2026 at 8:00 AM Wade wrote:\n"
            "> Original RFQ scope"
        )
        self.assertFalse(
            message.MailParser.hasInlineCue("Attached is our quote.")
        )
        self.assertEqual(
            message.MailParser.stripQuoted(normal),
            "Attached is our formal quote.",
        )

        inline_body = (
            "Hi Wade, please see our answers inline below.\n\n"
            "On Mon, Dec 7, 2026 at 8:00 AM Wade wrote:\n"
            "> Item 1 - 2MW CHP\n"
            "Lead time is 26 weeks."
        )
        self.assertTrue(message.MailParser.hasInlineCue(inline_body))
        kept = message.MailParser.stripQuoted(inline_body)
        self._assertHas("Lead time is 26 weeks.", kept)

        uid_cache = {
            "uids": {
                "1": {
                    "full_body": inline_body,
                    "delta_body": "Hi Wade, please see our answers inline below.",
                }
            }
        }
        self.assertEqual(message.MailParser.refreshInline(uid_cache), 1)
        self._assertHas(
            "Lead time is 26 weeks.", uid_cache["uids"]["1"]["delta_body"]
        )

    def test_parseEmailBytes(self) -> None:
        """Verify DSN bounce extraction and inbound MIME attachment parsing."""
        cfg = core.ProjectConfig.fromDict(
            {
                "project_slug": "hcip",
                "gmail_user": "wade@hq.example.com",
                "gmail_cc": "ops@hq.example.com",
                "ref_prefix": "HCIP-2026",
            },
            domain_project="hcip",
        )
        parser = message.MailParser(config=cfg)
        self.assertIsInstance(parser.extractor, message.DocExtractor)

        dsn_msg = EmailMessage()
        dsn_msg["From"] = (
            "Mail Delivery Subsystem <mailer-daemon@googlemail.com>"
        )
        dsn_msg["To"] = "wade@hq.example.com"
        dsn_msg["Subject"] = "Delivery Status Notification (Failure)"
        dsn_msg["Message-ID"] = "<dsn1@googlemail.com>"
        dsn_msg.set_content(
            "Your message wasn't delivered to dead@vendor.com because the "
            "address couldn't be found.\n"
            "X-WMC-Project: hcip\n"
            "X-WMC-RFQ-Key: 01_CHP__Vendor\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            att_dir = Path(tmp).resolve() / "atts"
            parsed_dsn = parser.parseEmailBytes(dsn_msg.as_bytes(), att_dir)
            self.assertEqual(parsed_dsn["direction"], "BOUNCE_DSN")
            self.assertEqual(parsed_dsn["bounced_emails"], ["dead@vendor.com"])
            self.assertEqual(parsed_dsn["x_wmc_project"], "hcip")
            self.assertEqual(parsed_dsn["x_rfq_key"], "01_CHP__Vendor")

            in_msg = EmailMessage()
            in_msg["From"] = "Estimator <rep@vendor.com>"
            in_msg["To"] = "wade@hq.example.com"
            in_msg["Subject"] = "Re: Gas CHP Quote"
            in_msg["Message-ID"] = "<in1@vendor.com>"
            in_msg.set_content("Please find notes attached.")
            in_msg.add_attachment(
                b"Turnkey price 980000 USD",
                maintype="text",
                subtype="plain",
                filename="quote_notes.txt",
            )
            parsed_in = parser.parseEmailBytes(in_msg.as_bytes(), att_dir)
            self.assertEqual(parsed_in["direction"], "VENDOR_INBOUND")
            self.assertEqual(len(parsed_in["attachments"]), 1)
            self._assertHas(
                "980000 USD", parsed_in["attachments"][0]["extracted_text"]
            )

    def test_parseEmailBytes_refs(self) -> None:
        """Verify folded Message-ID, In-Reply-To, and References normalize cleanly."""
        raw_email = (
            b"From: Estimator <rep@vendor.com>\r\n"
            b"To: wade@hq.example.com\r\n"
            b"Subject: Re: Folded Thread\r\n"
            b"Message-ID: <child-3@vendor.com>\r\n"
            b"In-Reply-To:  <parent-2@hq.example.com>\r\n"
            b"References: <root-1@hq.example.com>\r\n"
            b"\t<parent-2@hq.example.com>\r\n"
            b"\r\n"
            b"Body text.\r\n"
        )
        parser = message.MailParser(config=core.ProjectConfig.defaultForProject("hcip"))
        with tempfile.TemporaryDirectory() as tmp:
            parsed = parser.parseEmailBytes(raw_email, Path(tmp).resolve() / "atts")
        self.assertEqual(parsed["message_id"], "<child-3@vendor.com>")
        self.assertEqual(parsed["in_reply_to"], "<parent-2@hq.example.com>")
        self.assertEqual(
            parsed["references"], "<root-1@hq.example.com> <parent-2@hq.example.com>"
        )

    def test_parseEmailBytes_workspace(self) -> None:
        """Verify Workspace groups and metaxy senders tag outbound vs inbound."""
        cfg = core.ProjectConfig.fromDict(
            {"project_slug": "hcip", "gmail_user": "wade@hq.example.com"},
            domain_project="hcip",
        )
        parser = message.MailParser(config=cfg)
        with tempfile.TemporaryDirectory() as tmp:
            att_dir = Path(tmp).resolve() / "atts"
            for sender in (
                "Admin <admin@haysinnovation.ca>",
                "wade@haysinnovation.ca",
                "Inquiries <inquiries@haysinnovation.ca>",
                "todd@haysinnovation.ca",
                "sherry@haysinnovation.ca",
                "family@haysinnovation.ca",
                "wade@metaxy.org",
            ):
                out_msg = EmailMessage()
                out_msg["From"] = sender
                out_msg["To"] = "rep@vendor.com"
                out_msg["Subject"] = "Follow-up"
                out_msg.set_content("Checking schedule.")
                parsed = parser.parseEmailBytes(out_msg.as_bytes(), att_dir)
                self.assertEqual(parsed["direction"], "WADE_OUTBOUND")

            in_msg = EmailMessage()
            in_msg["From"] = "Estimator <rep@vendor.com>"
            in_msg["To"] = "inquiries@haysinnovation.ca"
            in_msg["Cc"] = "family@haysinnovation.ca, todd@haysinnovation.ca"
            in_msg["Subject"] = "Re: Proposal"
            in_msg.set_content("Updated pricing enclosed.")
            parsed_in = parser.parseEmailBytes(in_msg.as_bytes(), att_dir)
            self.assertEqual(parsed_in["direction"], "VENDOR_INBOUND")

    def test_isVacationOoo(self) -> None:
        """Verify pure vacation OOO returns True while referrals stay inbound."""
        raw = EmailMessage()
        raw["Auto-Submitted"] = "auto-replied"
        parsed = email.message_from_bytes(
            raw.as_bytes(), policy=email.policy.default
        )
        self.assertTrue(
            message.MailParser.isVacationOoo(
                parsed,
                "rep@vendor.com",
                "Automatic reply: RFQ",
                "I am out of the office until Monday.",
                has_atts=False,
            )
        )
        self.assertFalse(
            message.MailParser.isVacationOoo(
                parsed,
                "rep@vendor.com",
                "Automatic reply: RFQ",
                "I am out of the office; contact backup@vendor.com.",
                has_atts=False,
            )
        )

    def test_belongsToVendor(self) -> None:
        """Verify VendorMatcher delegation helpers on MailParser."""
        prefixes = message.MailParser.extractRefPrefixes(
            "HCIP-2026-01_CHP__Finning"
        )
        self.assertTrue("HCIP-2026" in prefixes)
        rec = {
            "key": "01_CHP__Finning",
            "rfq_id": "01_CHP",
            "rfq_ref_id": "HCIP-2026-01_CHP__Finning",
            "category_title": "Gas CHP",
            "vendor_name": "Finning Canada",
            "vendor_domains": ["finning.com"],
            "all_known_emails": ["rep@finning.com"],
        }
        dom_cnt, _ = message.MailParser.sharedIdentifiers([rec])
        self.assertEqual(dom_cnt["finning.com"], 1)
        self.assertGreater(
            message.MailParser.scoreSharedText("Finning CHP proposal", rec), 0
        )
        self.assertTrue(
            message.MailParser.belongsToVendor(
                {"from": "rep@finning.com", "to": "wade@hq.example.com"}, rec
            )
        )


if __name__ == "__main__":
    unittest.main()
