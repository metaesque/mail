"""Offline unit tests for mxy.mail.dispatch.EmailDraftExporter."""

import json
from pathlib import Path
import tempfile
from typing import List, Tuple
import unittest

from mxy.mail import core  # Paths, ProjectConfig, StateStore
from mxy.mail import dispatch  # EmailDraftExporter


def _makeFixture(
    root: Path,
) -> Tuple[core.Paths, core.StateStore, dispatch.EmailDraftExporter, List[dict]]:
    """Construct Paths, StateStore, EmailDraftExporter, and synthetic record."""
    paths = core.Paths(projects_root=root, domain_project="demo")
    paths.ensureDirs()
    cfg = core.ProjectConfig.fromDict(
        {
            "project_slug": "demo",
            "report_title": "Demo Energy Corp.",
            "gmail_user": "alex@example.com",
            "sender_display": "Alex <alex@example.com>",
            "forbidden_outbound_substrings": ["SECRET_CODENAME"],
        },
        domain_project="demo",
    )
    store = core.StateStore(paths, config=cfg)
    exp = dispatch.EmailDraftExporter(paths, store, config=cfg)
    recs = [
        {
            "key": "01_PWR__Acme",
            "rfq_id": "01_PWR",
            "rfq_ref_id": "DEMO-2026-01_PWR__Acme",
            "vendor_slug": "Acme",
            "vendor_name": "Acme Power",
            "subject_vendor": "Acme",
            "sender_company": "Demo Energy Corp.",
            "category_title": "Gas Power",
            "configured_emails": ["rep@acme.test"],
            "all_known_emails": ["rep@acme.test"],
            "vendor_domains": ["acme.test"],
            "bad_emails": [],
            "extra_cc": [],
            "cc": "ops@example.com",
            "effective_cc": "ops@example.com",
            "to": "rep@acme.test",
            "subject": "Request for Quotation - Gas Power (Demo Energy Corp. - Acme)",
            "all_package_items": ["Item 1 - Power"],
            "scoped_item_numbers": [1],
            "external_thread": False,
        }
    ]
    return paths, store, exp, recs


class TestEmailDraftExporter(unittest.TestCase):
    """Verify Mode B EMAIL_DRAFT payload validation, formatting, and exports."""

    def _assertHas(self, needle: str, buf: str) -> None:
        """Assert needle appears in buf with bounded head diagnostics."""
        self.assertTrue(
            needle in buf,
            f"Missing {needle!r} in {len(buf)}B (head={buf[:120]!r})",
        )

    def test_normalizeSlug(self) -> None:
        """Verify slug sanitization produces safe <=64-char alphanumeric tokens."""
        self.assertEqual(
            dispatch.EmailDraftExporter.normalizeSlug("reply:01 PWR/Acme!"),
            "reply_01_PWR_Acme",
        )
        self.assertEqual(
            dispatch.EmailDraftExporter.normalizeSlug("___"), "rfq"
        )
        self.assertLessEqual(
            len(dispatch.EmailDraftExporter.normalizeSlug("a" * 90)), 64
        )

    def test_buildPayload(self) -> None:
        """Verify schema fields, backtick stripping, and invalid-input errors."""
        bt = "\x60"
        payload = dispatch.EmailDraftExporter.buildPayload(
            to_addrs="Rep <rep@acme.test>",
            cc_addrs=["ops@example.com"],
            subject=f"Re: Quote {bt}check{bt}\nline2",
            body_md=f"Hello {bt}team{bt} — confirming specs.",
            account="alex@example.com",
            in_reply_to="<m1@acme.test>",
            references="<m0@example.com> <m1@acme.test>",
            slug="reply-01_PWR__Acme",
            stage_mode="eml",
            forbidden_terms=["SECRET_CODENAME", "SECRET_CODENAME"],
        )
        self.assertEqual(payload["to"], ["rep@acme.test"])
        self.assertEqual(payload["cc"], ["ops@example.com"])
        self.assertEqual(payload["subject"], "Re: Quote 'check' line2")
        self.assertTrue(bt not in payload["body_md"])
        self.assertEqual(
            payload["references"], ["<m0@example.com>", "<m1@acme.test>"]
        )
        self.assertEqual(payload["forbidden_terms"], ["SECRET_CODENAME"])
        self.assertEqual(payload["stage_mode"], "eml")

        with self.assertRaises(ValueError):
            dispatch.EmailDraftExporter.buildPayload(
                to_addrs="", subject="Ok", body_md="Body"
            )
        with self.assertRaises(ValueError):
            dispatch.EmailDraftExporter.buildPayload(
                to_addrs="a@b.test", subject="Ok", body_md="Body", stage_mode="smtp"
            )

    def test_formatBlock(self) -> None:
        """Verify standalone [EMAIL_DRAFT] block syntax and forbidden key guard."""
        payload = dispatch.EmailDraftExporter.buildPayload(
            to_addrs="rep@acme.test",
            subject="Re: Gas Power",
            body_md="Thanks for sending the datasheet.",
            slug="reply-acme",
        )
        block = dispatch.EmailDraftExporter.formatBlock(payload)
        self._assertHas("[EMAIL_DRAFT]\n{", block)
        self._assertHas("\n[/EMAIL_DRAFT]", block)
        self.assertTrue("\x60" not in block)
        inner = block.split("\n", 1)[1].rsplit("\n", 1)[0]
        parsed = json.loads(inner)
        self.assertEqual(parsed["to"], ["rep@acme.test"])
        self.assertEqual(parsed["stage_mode"], "imap_or_eml")

        for bad_key in ("auto_send", "smtp_host", "unknown_extra"):
            with self.assertRaises(ValueError):
                dispatch.EmailDraftExporter.formatBlock({**payload, bad_key: True})

    def test_formatBlocks(self) -> None:
        """Verify multi-block concatenation and empty-list handling."""
        self.assertEqual(dispatch.EmailDraftExporter.formatBlocks([]), "")
        p1 = dispatch.EmailDraftExporter.buildPayload(
            to_addrs="a@acme.test", subject="Subj 1", body_md="Body 1"
        )
        p2 = dispatch.EmailDraftExporter.buildPayload(
            to_addrs="b@acme.test", subject="Subj 2", body_md="Body 2"
        )
        out = dispatch.EmailDraftExporter.formatBlocks([p1, p2])
        self.assertEqual(out.count("[EMAIL_DRAFT]"), 2)
        self.assertEqual(out.count("[/EMAIL_DRAFT]"), 2)
        self.assertTrue("\x60" not in out)

    def test_exportReplies(self) -> None:
        """Verify offline reply export resolves headers, ref footer, and OPSEC."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths, _, exp, recs = _makeFixture(root)
            state: dict = {
                "sent": {"01_PWR__Acme": "2026-11-20 09:00"},
                "drafted": {},
                "threads": {
                    "01_PWR__Acme": {
                        "status": "VENDOR_REPLIED_ACTION_NEEDED",
                        "messages": {
                            "<in1@acme.test>": {
                                "message_id": "<in1@acme.test>",
                                "direction": "VENDOR_INBOUND",
                                "from": "rep@acme.test",
                                "to": "alex@example.com",
                                "subject": "Request for Quotation - Gas Power (Demo Energy Corp. - Acme)",
                                "date": "2026-11-21 10:00",
                                "timestamp": 1795100000.0,
                            }
                        },
                    }
                },
            }
            draft_p = paths.draftOutputPath
            draft_p.write_text(
                json.dumps(
                    {
                        "project_slug": "demo",
                        "replies_to_stage": [
                            {
                                "rfq_key": "01_PWR__Acme",
                                "reply_markdown": "Thanks for the budgetary specs.",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            res = exp.exportReplies(recs, state, draft_p)
            self.assertEqual(res["count"], 1)
            item = res["payloads"][0]
            self.assertEqual(item["to"], ["rep@acme.test"])
            self.assertEqual(item["in_reply_to"], "<in1@acme.test>")
            self._assertHas("DEMO-2026-01_PWR__Acme", item["body_md"])
            self._assertHas("[EMAIL_DRAFT]", res["text"])
            self.assertTrue("\x60" not in res["text"])

            bad_p = root / "bad_opsec.json"
            bad_p.write_text(
                json.dumps(
                    {
                        "project_slug": "demo",
                        "replies_to_stage": [
                            {
                                "rfq_key": "01_PWR__Acme",
                                "reply_markdown": "Do not leak SECRET_CODENAME.",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                exp.exportReplies(recs, state, bad_p)

    def test_exportNudges(self) -> None:
        """Verify offline stalled nudge export respects threshold and limit."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            _, _, exp, recs = _makeFixture(root)
            base_ts = 1795000000.0
            state = {
                "sent": {"01_PWR__Acme": "2026-11-20 09:00"},
                "drafted": {},
                "threads": {
                    "01_PWR__Acme": {
                        "status": "DELIVERED_AWAITING_REPLY",
                        "delivered_emails": ["rep@acme.test"],
                        "messages": {
                            "<out1@example.com>": {
                                "message_id": "<out1@example.com>",
                                "direction": "WADE_OUTBOUND",
                                "from": "alex@example.com",
                                "to": "rep@acme.test",
                                "subject": "Request for Quotation - Gas Power (Demo Energy Corp.)",
                                "date": "2026-11-20 09:00",
                                "timestamp": base_ts,
                            }
                        },
                    }
                },
            }
            res = exp.exportNudges(
                recs,
                state,
                {"quotes": {}},
                nudge_md_fn=lambda r, dt: f"Dear {r['vendor_name']}, following up from {dt}.",
                stalled_days=5,
                limit=1,
                now_ts=base_ts + 8 * 86400,
            )
            self.assertEqual(res["count"], 1)
            self.assertEqual(res["payloads"][0]["slug"], "nudge-01_PWR__Acme")
            self._assertHas("[EMAIL_DRAFT]", res["text"])
            self.assertTrue("\x60" not in res["text"])


if __name__ == "__main__":
    unittest.main()
