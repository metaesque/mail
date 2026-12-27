"""Unit tests for mxy.mail.dispatch.ReplyHeaders."""

import json
from pathlib import Path
import tempfile
import unittest

from mxy.mail import core  # ProjectConfig
from mxy.mail import dispatch  # ReplyHeaders


def _makeRecord() -> dict:
    """Build synthetic vendor record fixture for ReplyHeaders tests."""
    return {
        "key": "01_PWR__Acme",
        "vendor_name": "Acme Power",
        "subject_vendor": "Acme",
        "sender_email": "alex@example.com",
        "sender_display": "Alex <alex@example.com>",
        "to": "rep@acme.test",
        "configured_emails": ["rep@acme.test"],
        "vendor_domains": ["acme.test"],
        "extra_domains": ["subsidiary.test"],
        "cc": "ops@example.com",
        "extra_cc": [],
        "bad_emails": ["dead@acme.test"],
        "subject": "Request for Quotation - Power (Demo Corp. - Acme)",
        "forbidden_outbound_substrings": ["ClassifiedSku"],
    }


def _makeConfig(legacy_headers: bool = False) -> core.ProjectConfig:
    """Construct neutral ProjectConfig for draft and MIME header tests."""
    return core.ProjectConfig.fromDict(
        {
            "project_slug": "demo",
            "report_title": "Demo Corp.",
            "gmail_user": "alex@example.com",
            "sender_display": "Alex <alex@example.com>",
            "message_id_prefix": "demo-rfq",
            "message_id_domain": "example.com",
            "emit_legacy_hcip_headers": legacy_headers,
            "forbidden_outbound_substrings": ["TopSecret"],
            "contact_categories": {
                "advisor": {
                    "mode": "outreach",
                    "opsec_tier": 2,
                    "forbidden_outbound_substrings": ["AdvisorBan"],
                }
            },
        },
        domain_project="demo",
    )


class TestReplyHeaders(unittest.TestCase):
    """Verify leak-safe reply headers, subject forking, MIME, and OPSEC."""

    def _assertHas(self, needle: str, buf: str) -> None:
        """Assert needle appears in buf with bounded head preview."""
        self.assertTrue(
            needle in buf,
            f"Missing {needle!r} in {len(buf)}B (head={buf[:120]!r})",
        )

    def _assertLacks(self, needle: str, buf: str) -> None:
        """Assert needle is absent from buf with bounded head preview."""
        self.assertTrue(
            needle not in buf,
            f"Unexpected {needle!r} in {len(buf)}B (head={buf[:120]!r})",
        )

    def test_collectBurst(self) -> None:
        """Verify collectBurst outbound windowing and 4-message fallback."""
        cls = dispatch.ReplyHeaders
        self.assertEqual(cls.collectBurst([]), [])
        inbound_only = [
            {"direction": "VENDOR_INBOUND", "id": idx} for idx in range(6)
        ]
        self.assertEqual(len(cls.collectBurst(inbound_only)), 4)
        mixed = [
            {"direction": "VENDOR_INBOUND", "id": 1},
            {"direction": "WADE_OUTBOUND", "id": 2},
            {"direction": "VENDOR_INBOUND", "id": 3},
        ]
        burst = cls.collectBurst(mixed)
        self.assertEqual([m["id"] for m in burst], [2, 3])

    def test_isMultiVendorTo(self) -> None:
        """Verify multi-vendor To detection across allowed and foreign domains."""
        rec = _makeRecord()
        cls = dispatch.ReplyHeaders
        self.assertFalse(cls.isMultiVendorTo(["alex@example.com"], rec))
        self.assertFalse(cls.isMultiVendorTo(["eng@subsidiary.test"], rec))
        self.assertTrue(
            cls.isMultiVendorTo(["rep@acme.test", "rival@other.test"], rec)
        )
        self.assertTrue(cls.isMultiVendorTo(["stranger@other.test"], rec))

    def test_isMultiVendorTo_workspace(self) -> None:
        """Verify first-party Workspace groups never trigger multi-vendor To."""
        rec = _makeRecord()
        cls = dispatch.ReplyHeaders
        self.assertFalse(
            cls.isMultiVendorTo(
                [
                    "rep@acme.test",
                    "inquiries@haysinnovation.ca",
                    "family@haysinnovation.ca",
                    "wade@metaxy.org",
                ],
                rec,
            )
        )
        self.assertFalse(
            cls.isMultiVendorTo(
                ["todd@haysinnovation.ca", "sherry@haysinnovation.ca"], rec
            )
        )

    def test_buildReplyAll(self) -> None:
        """Verify buildReplyAll overrides, burst CCs, and foreign leak blocks."""
        rec = _makeRecord()
        cls = dispatch.ReplyHeaders
        to_init, cc_init = cls.buildReplyAll(None, rec)
        self.assertEqual(to_init, "rep@acme.test")
        self.assertEqual(cc_init, "ops@example.com")

        to_ov, cc_ov = cls.buildReplyAll(
            None,
            rec,
            entry_extra_cc=["lead@acme.test"],
            to_override="lead@acme.test",
        )
        self.assertEqual(to_ov, "lead@acme.test")
        self._assertLacks("lead@acme.test", cc_ov)

        msgs = [
            {
                "direction": "WADE_OUTBOUND",
                "from": "alex@example.com",
                "to": "rep@acme.test, rival@other.test",
                "cc": "ops@example.com",
            },
            {
                "direction": "VENDOR_INBOUND",
                "from": "rep@acme.test",
                "to": "alex@example.com",
                "cc": "eng@acme.test, dead@acme.test, mailer-daemon@google.com",
            },
        ]
        to_in, cc_in = cls.buildReplyAll(msgs[-1], rec, burst_msgs=msgs)
        self.assertEqual(to_in, "rep@acme.test")
        self._assertHas("eng@acme.test", cc_in)
        self._assertLacks("rival@other.test", cc_in)
        self._assertLacks("dead@acme.test", cc_in)
        self._assertLacks("mailer-daemon@google.com", cc_in)

        to_shared, _ = cls.buildReplyAll(msgs[0], rec)
        self.assertEqual(to_shared, "rep@acme.test")

    def test_buildReplyAll_workspace(self) -> None:
        """Verify Workspace group sends/CCs keep vendor in To and never leak."""
        rec = _makeRecord()
        cls = dispatch.ReplyHeaders
        ws_outbound = {
            "direction": "VENDOR_INBOUND",
            "from": "todd@haysinnovation.ca",
            "to": "rep@acme.test, family@haysinnovation.ca",
            "cc": "inquiries@haysinnovation.ca, eng@acme.test",
        }
        to_hdr, cc_hdr = cls.buildReplyAll(
            ws_outbound, rec, burst_msgs=[ws_outbound]
        )
        self.assertEqual(to_hdr, "rep@acme.test")
        self._assertLacks("family@haysinnovation.ca", to_hdr)
        self._assertLacks("todd@haysinnovation.ca", to_hdr)
        self._assertHas("eng@acme.test", cc_hdr)

        ws_inbound = {
            "direction": "VENDOR_INBOUND",
            "from": "rep@acme.test",
            "to": "inquiries@haysinnovation.ca",
            "cc": "sherry@haysinnovation.ca, wade@metaxy.org, eng@acme.test",
        }
        to_in, cc_in = cls.buildReplyAll(
            ws_inbound, rec, burst_msgs=[ws_outbound, ws_inbound]
        )
        self.assertEqual(to_in, "rep@acme.test")
        self._assertLacks("inquiries@haysinnovation.ca", to_in)
        self._assertHas("eng@acme.test", cc_in)

    def test_ensureRePrefix(self) -> None:
        """Verify Re prefix deduplication on empty and prefixed subjects."""
        cls = dispatch.ReplyHeaders
        self.assertEqual(cls.ensureRePrefix(""), "Re:")
        self.assertEqual(cls.ensureRePrefix("Re: Quote"), "Re: Quote")
        self.assertEqual(cls.ensureRePrefix("Quote"), "Re: Quote")

    def test_normalizeReplySpec(self) -> None:
        """Verify campaign-agnostic subject, In-Reply-To, and References DTO."""
        cls = dispatch.ReplyHeaders
        empty = cls.normalizeReplySpec([], fallback_subject="Weekly Sync")
        self.assertEqual(empty["subject"], "Re: Weekly Sync")
        self.assertIsNone(empty["in_reply_to"])
        self.assertIsNone(empty["references"])

        msgs = [
            {"direction": "BOUNCE_DSN", "message_id": "<dsn@x>"},
            {
                "direction": "INBOUND",
                "message_id": "<m2@peer.test>",
                "references": "<m1@example.com>",
                "subject": "Quarterly Review (Metaxy)",
            },
        ]
        plain = cls.normalizeReplySpec(msgs, fallback_subject="Fallback")
        self.assertEqual(plain["subject"], "Re: Quarterly Review (Metaxy)")
        self.assertEqual(plain["in_reply_to"], "<m2@peer.test>")
        self.assertEqual(
            plain["references"], "<m1@example.com> <m2@peer.test>"
        )
        forked = cls.normalizeReplySpec(msgs, fork_label="PartnerA")
        self.assertEqual(
            forked["subject"], "Re: Quarterly Review (Metaxy - PartnerA)"
        )

    def test_normalizeReplyTargets(self) -> None:
        """Verify campaign-agnostic reply-all To/Cc normalization without BOM."""
        cls = dispatch.ReplyHeaders
        msgs = [
            {
                "direction": "OUTBOUND",
                "to": "alice@peer.test, outsider@other.test",
                "cc": "ops@example.com",
            },
            {
                "direction": "INBOUND",
                "from": "alice@peer.test",
                "to": "me@example.com",
                "cc": "bob@peer.test, dead@peer.test, postmaster@peer.test",
            },
        ]
        to_hdr, cc_hdr = cls.normalizeReplyTargets(
            msgs[-1],
            sender_email="me@example.com",
            fallback_to="alice@peer.test",
            base_cc=["team@example.com"],
            extra_cc=["extra@peer.test"],
            excluded_addrs=["dead@peer.test"],
            allowed_domains=["peer.test"],
            burst_msgs=msgs,
        )
        self.assertEqual(to_hdr, "alice@peer.test")
        self._assertHas("bob@peer.test", cc_hdr)
        self._assertHas("team@example.com", cc_hdr)
        self._assertHas("extra@peer.test", cc_hdr)
        self._assertLacks("outsider@other.test", cc_hdr)
        self._assertLacks("dead@peer.test", cc_hdr)
        self._assertLacks("postmaster@peer.test", cc_hdr)

    def test_resolveSubjectRefs(self) -> None:
        """Verify silent thread forking, References chaining, and overrides."""
        rec = _makeRecord()
        cls = dispatch.ReplyHeaders
        silent = [
            {"direction": "BOUNCE_DSN", "message_id": "<dsn@x>"},
            {
                "direction": "WADE_OUTBOUND",
                "message_id": "<m1@example.com>",
                "references": "<m0@example.com>",
                "subject": "Request for Quotation - Power (Demo Corp.)",
            },
        ]
        subj, irt, refs = cls.resolveSubjectRefs(rec, silent)
        self.assertEqual(
            subj, "Re: Request for Quotation - Power (Demo Corp. - Acme)"
        )
        self.assertEqual(irt, "<m1@example.com>")
        self.assertEqual(refs, "<m0@example.com> <m1@example.com>")

        ov_subj, ov_irt, _ = cls.resolveSubjectRefs(
            rec, silent, subj_override="Custom Thread Subject"
        )
        self.assertEqual(ov_subj, "Custom Thread Subject")
        self.assertEqual(ov_irt, "<m1@example.com>")

    def test_buildReplyMime(self) -> None:
        """Verify buildReplyMime headers, legacy toggle, and multipart bodies."""
        rec = _makeRecord()
        rh = dispatch.ReplyHeaders(config=_makeConfig(legacy_headers=True))
        lt, gt = "\x3c", "\x3e"
        html_body = f"{lt}div{gt}Confirmed schedule.{lt}/div{gt}"
        mime = rh.buildReplyMime(
            rec,
            "01_PWR__Acme",
            "rep@acme.test",
            "ops@example.com",
            "Re: Power Quote",
            "Confirmed schedule.",
            html_body,
            target_id="<in1@acme.test>",
            in_reply_to="<in1@acme.test>",
            refs="<m0@example.com> <in1@acme.test>",
            tag_kind="nudge",
        )
        self.assertEqual(mime["To"], "rep@acme.test")
        self.assertEqual(mime["Cc"], "ops@example.com")
        self.assertEqual(mime["X-WMC-Project"], "demo")
        self.assertEqual(mime["X-WMC-RFQ-Key"], "01_PWR__Acme")
        self.assertEqual(mime["X-HCIP-RFQ-Key"], "01_PWR__Acme")
        self.assertEqual(mime["X-WMC-Reply-Target"], "<in1@acme.test>")
        self.assertEqual(mime["X-HCIP-Reply-Target"], "<in1@acme.test>")
        self.assertEqual(mime["In-Reply-To"], "<in1@acme.test>")
        self._assertHas("-nudge-01_PWR__Acme-", str(mime["Message-ID"]))
        self.assertTrue(mime.is_multipart())

        rh_modern = dispatch.ReplyHeaders(
            config=_makeConfig(legacy_headers=False)
        )
        mime2 = rh_modern.buildReplyMime(
            rec,
            "01_PWR__Acme",
            "rep@acme.test",
            "",
            "Re: Power",
            "Plain",
            html_body,
        )
        self.assertIsNone(mime2["Cc"])
        self.assertIsNone(mime2["X-HCIP-RFQ-Key"])
        self.assertIsNone(mime2["In-Reply-To"])

    def test_validateFullDraft(self) -> None:
        """Verify validateFullDraft accepts valid upserts, quotes, summaries."""
        rec = _makeRecord()
        rh = dispatch.ReplyHeaders(config=_makeConfig())
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            draft_p = root / "valid_draft.json"
            draft_p.write_text(
                json.dumps(
                    {
                        "project_slug": "demo",
                        "contacts_to_upsert": [
                            {
                                "category": "advisor",
                                "name": "Dana Lee",
                                "initial_subject": "Grid Advisory Intro",
                                "initial_markdown": "Hello Dana, checking availability.",
                            }
                        ],
                        "replies_to_stage": [
                            {
                                "rfq_key": "01_PWR__Acme",
                                "reply_markdown": "Thank you for the proposal.",
                            }
                        ],
                        "quotes_extracted": [
                            {
                                "rfq_key": "01_PWR__Acme",
                                "quote_scope": "partial",
                                "item_quotes": {"1": 125000.0},
                            }
                        ],
                        "facts_extracted": [{"rfq_key": "person__dana_lee"}],
                        "thread_summaries": [
                            {
                                "rfq_key": "01_PWR__Acme",
                                "through_message_id": "<m1@acme.test>",
                                "status_headline": "Partial budgetary estimate received.",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            full = rh.validateFullDraft(draft_p, [rec])
            self.assertEqual(len(full["replies_to_stage"]), 1)
            self.assertEqual(len(full["contacts_to_upsert"]), 1)
            self.assertEqual(len(full["thread_summaries"]), 1)

    def test_validateDraft(self) -> None:
        """Verify validateDraft fails closed on slug, key, quote, and OPSEC."""
        rec = _makeRecord()
        rh = dispatch.ReplyHeaders(config=_makeConfig())
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            with self.assertRaises(FileNotFoundError):
                rh.validateDraft(root / "missing.json", [rec])

            bad_cases = [
                {"project_slug": "other"},
                {
                    "project_slug": "demo",
                    "replies_to_stage": [
                        {"rfq_key": "unknown__key", "reply_markdown": "Hi"}
                    ],
                },
                {
                    "project_slug": "demo",
                    "replies_to_stage": [
                        {
                            "rfq_key": "01_PWR__Acme",
                            "reply_markdown": "Leaks ClassifiedSku.",
                        }
                    ],
                },
                {
                    "project_slug": "demo",
                    "quotes_extracted": [
                        {"rfq_key": "01_PWR__Acme", "quote_scope": "bogus"}
                    ],
                },
                {
                    "project_slug": "demo",
                    "quotes_extracted": [
                        {"rfq_key": "01_PWR__Acme", "item_quotes": {"1": True}}
                    ],
                },
            ]
            for idx, payload in enumerate(bad_cases):
                case_p = root / f"bad_{idx}.json"
                case_p.write_text(json.dumps(payload), encoding="utf-8")
                with self.assertRaises(ValueError):
                    rh.validateDraft(case_p, [rec])


if __name__ == "__main__":
    unittest.main()
