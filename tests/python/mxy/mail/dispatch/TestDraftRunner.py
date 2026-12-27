"""Unit tests for mxy.mail.dispatch.DraftRunner."""

import io
import json
from pathlib import Path
import ssl
import tempfile
from typing import List, Tuple
import unittest
from unittest import mock

from mxy.mail import core  # Paths, ProjectConfig, StateStore
from mxy.mail import dispatch  # DraftRunner

CUR = "\x24"


class _FakeImap:
    """In-memory IMAP stub for DraftRunner tests."""

    def __init__(self) -> None:
        """Initialize appended Drafts bytes ledger."""
        self.appended: List[bytes] = []

    def select(
        self, _box: str, readonly: bool = True
    ) -> Tuple[str, List[bytes]]:
        """Return OK mailbox select."""
        _ = readonly
        return "OK", [b"0"]

    def response(self, code: str) -> Tuple[str, List[bytes]]:
        """Return synthetic UIDVALIDITY."""
        return code, [b"2002"]

    def uid(self, _cmd: str, *_args: object) -> Tuple[str, List[bytes]]:
        """Return empty UID search results."""
        return "OK", [b""]

    def append(
        self, _box: str, _flags: str, _dt: object, raw_bytes: bytes
    ) -> Tuple[str, List[bytes]]:
        """Record appended MIME draft payload."""
        self.appended.append(raw_bytes)
        return "OK", [b"1"]


def _makeFixture(
    root: Path,
) -> Tuple[core.Paths, core.StateStore, dispatch.DraftRunner, List[dict]]:
    """Construct Paths, StateStore, DraftRunner, and synthetic record."""
    paths = core.Paths(projects_root=root, domain_project="demo")
    paths.ensureDirs()
    cfg = core.ProjectConfig.fromDict(
        {
            "project_slug": "demo",
            "report_title": "Demo Energy Corp.",
            "gmail_user": "alex@example.com",
            "sender_display": "Alex <alex@example.com>",
            "contact_categories": {
                "advisor": {"mode": "outreach", "opsec_tier": 2}
            },
            "package_baselines": {
                "01_PWR": {
                    "bom_ids": "BOM 1.1",
                    "baseline_usd": 500000,
                    "desc": "Power Generation",
                }
            },
        },
        domain_project="demo",
    )
    store = core.StateStore(paths, config=cfg)
    disp = dispatch.DraftRunner(paths, store, config=cfg)
    lt, gt = "\x3c", "\x3e"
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
            "phones": "403-555-0100",
            "subject": "Request for Quotation - Gas Power (Demo Energy Corp. - Acme)",
            "plain_body": "Scope",
            "html_body": f"{lt}div{gt}Scope{lt}/div{gt}",
            "all_package_items": ["Item 1 - Power"],
            "scoped_item_numbers": [1],
            "external_thread": False,
        }
    ]
    return paths, store, disp, recs


def _stalledState(base_ts: float) -> dict:
    """Build stalled thread dispatch state for nudge tests."""
    return {
        "sent": {"01_PWR__Acme": "2026-11-20 09:00"},
        "drafted": {},
        "threads": {
            "01_PWR__Acme": {
                "status": "DELIVERED_AWAITING_REPLY",
                "delivered_emails": ["rep@acme.test"],
                "gm_thrids": ["555"],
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


class TestDraftRunner(unittest.TestCase):
    """Verify reply drafts, stalled nudges, and OutboundSender delegation."""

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
        """Verify collectBurst returns messages since last outbound hop."""
        msgs = [
            {"direction": "WADE_OUTBOUND", "message_id": "<m1@example.com>"},
            {"direction": "VENDOR_INBOUND", "message_id": "<m2@acme.test>"},
        ]
        self.assertEqual(len(dispatch.DraftRunner.collectBurst(msgs)), 2)

    def test_isMultiVendorTo(self) -> None:
        """Verify foreign vendor domain detection on outbound To headers."""
        with tempfile.TemporaryDirectory() as tmp:
            _, _, _, recs = _makeFixture(Path(tmp).resolve())
            self.assertTrue(
                dispatch.DraftRunner.isMultiVendorTo(
                    ["rep@acme.test", "rival@other.test"], recs[0]
                )
            )
            self.assertFalse(
                dispatch.DraftRunner.isMultiVendorTo(["rep@acme.test"], recs[0])
            )

    def test_buildReplyAll(self) -> None:
        """Verify leak-safe To and Cc header resolution for threaded reply."""
        with tempfile.TemporaryDirectory() as tmp:
            _, _, _, recs = _makeFixture(Path(tmp).resolve())
            to_s, cc_s = dispatch.DraftRunner.buildReplyAll(None, recs[0])
            self.assertEqual(to_s, "rep@acme.test")
            self.assertEqual(cc_s, "ops@example.com")

    def test_resolveSubjectRefs(self) -> None:
        """Verify subject forking and In-Reply-To resolution on outbound."""
        with tempfile.TemporaryDirectory() as tmp:
            _, _, _, recs = _makeFixture(Path(tmp).resolve())
            msgs = [
                {
                    "direction": "WADE_OUTBOUND",
                    "message_id": "<m1@example.com>",
                    "references": "",
                    "from": "alex@example.com",
                    "to": "rep@acme.test, rival@other.test",
                    "subject": "Request for Quotation - Gas Power (Demo Energy Corp.)",
                }
            ]
            subj, irt, _ = dispatch.DraftRunner.resolveSubjectRefs(
                recs[0], msgs
            )
            self._assertHas("Acme", subj)
            self.assertEqual(irt, "<m1@example.com>")

    def test_validateDraft(self) -> None:
        """Verify validateDraft pre-IMAP checks return replies and quotes."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            _, _, disp, recs = _makeFixture(root)
            draft_p = root / "draft.json"
            draft_p.write_text(
                json.dumps(
                    {
                        "project_slug": "demo",
                        "replies_to_stage": [
                            {
                                "rfq_key": "01_PWR__Acme",
                                "reply_markdown": "Thanks for the update.",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            replies, quotes = disp.validateDraft(draft_p, recs)
            self.assertEqual(len(replies), 1)
            self.assertEqual(quotes, [])

    def test_nudgeMarkdown(self) -> None:
        """Verify nudgeMarkdown appends ref footer on RFQ and omits outreach."""
        with tempfile.TemporaryDirectory() as tmp:
            _, _, disp, recs = _makeFixture(Path(tmp).resolve())
            v_md = disp.nudgeMarkdown(recs[0], "2026-11-28 09:00")
            self._assertHas("DEMO-2026-01_PWR__Acme", v_md)
            self._assertHas("President & CEO, Demo Energy Corp.", v_md)

            outreach_rec = {
                "key": "person__dana_lee",
                "mode": "outreach",
                "vendor_name": "Dana Lee",
                "rfq_ref_id": "DEMO-OUTREACH",
            }
            o_md = disp.nudgeMarkdown(outreach_rec, "2026-11-28")
            self._assertLacks("DEMO-OUTREACH", o_md)

    def test_runDraft(self) -> None:
        """Verify runDraft stages upserted initials, replies, and ledgers."""
        with tempfile.TemporaryDirectory() as tmp:
            paths, _, disp, recs = _makeFixture(Path(tmp).resolve())
            fake_imap = _FakeImap()
            state: dict = {"sent": {}, "drafted": {}, "threads": {}}
            ledger: dict = {"quotes": {}}
            draft_p = paths.draftOutputPath
            draft_p.write_text(
                json.dumps(
                    {
                        "project_slug": "demo",
                        "contacts_to_upsert": [
                            {
                                "category": "advisor",
                                "name": "Dana Lee",
                                "emails": ["dana@advisor.test"],
                                "initial_subject": "Advisory Intro",
                                "initial_markdown": "Hello Dana,\n\nChecking in.",
                            }
                        ],
                        "replies_to_stage": [
                            {
                                "rfq_key": "01_PWR__Acme",
                                "reply_markdown": "Thank you for confirming.",
                            }
                        ],
                        "quotes_extracted": [
                            {
                                "rfq_key": "01_PWR__Acme",
                                "quoted_price_raw": f"{CUR}480,000 USD",
                                "quoted_price_usd": 480000,
                            }
                        ],
                        "facts_extracted": [
                            {
                                "rfq_key": "person__dana_lee",
                                "facts": ["Available next month"],
                            }
                        ],
                        "thread_summaries": [
                            {
                                "rfq_key": "01_PWR__Acme",
                                "through_message_id": "initial-01_PWR__Acme",
                                "status_headline": "Budgetary quote confirmed.",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            with mock.patch("sys.stdout", io.StringIO()):
                disp.runDraft(fake_imap, recs, state, ledger, draft_p)
            self.assertEqual(len(fake_imap.appended), 2)
            self.assertTrue("01_PWR__Acme" in ledger["quotes"])
            self.assertTrue("person__dana_lee" in state["drafted"])
            self.assertTrue(paths.quotesVsBomPath.is_file())
            self.assertTrue(paths.contactsLedgerPath.is_file())

    def test_runDraft_fallback(self) -> None:
        """Verify runDraft falls back to .eml via injected DraftClient."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths, store, _, recs = _makeFixture(root)
            fb_dir = root / "eml_fallback"
            client = dispatch.DraftClient(
                fallback_dir=fb_dir, clock_fn=lambda: 1796655000.0
            )
            disp = dispatch.DraftRunner(
                paths, store, config=store.config, draft_client=client
            )
            broken_imap = _FakeImap()
            broken_imap.append = mock.Mock(side_effect=OSError("offline"))
            state: dict = {"sent": {}, "drafted": {}, "threads": {}}
            ledger: dict = {"quotes": {}}
            draft_p = paths.draftOutputPath
            draft_p.write_text(
                json.dumps(
                    {
                        "project_slug": "demo",
                        "replies_to_stage": [
                            {
                                "rfq_key": "01_PWR__Acme",
                                "reply_markdown": "Offline reply body.",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            with mock.patch("sys.stdout", io.StringIO()):
                disp.runDraft(broken_imap, recs, state, ledger, draft_p)
            eml_files = list(fb_dir.glob("*.eml"))
            self.assertEqual(len(eml_files), 1)
            raw = eml_files[0].read_text(encoding="utf-8")
            self._assertHas("Offline reply body.", raw)

    def test_exportReplyDrafts(self) -> None:
        """Verify exportReplyDrafts emits zero-backtick EMAIL_DRAFT offline."""
        with tempfile.TemporaryDirectory() as tmp:
            paths, _, disp, recs = _makeFixture(Path(tmp).resolve())
            state: dict = {"sent": {}, "drafted": {}, "threads": {}}
            draft_p = paths.draftOutputPath
            draft_p.write_text(
                json.dumps(
                    {
                        "project_slug": "demo",
                        "replies_to_stage": [
                            {
                                "rfq_key": "01_PWR__Acme",
                                "reply_markdown": "Offline Mode B reply body.",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            res = disp.exportReplyDrafts(recs, state, draft_p)
            self.assertEqual(res["count"], 1)
            self._assertHas("[EMAIL_DRAFT]", res["text"])
            self._assertHas("Offline Mode B reply body.", res["text"])
            self.assertTrue("\x60" not in res["text"])

    def test_runNudge_dryrun(self) -> None:
        """Verify runNudge rejects missing IMAP live and previews dry-run."""
        with tempfile.TemporaryDirectory() as tmp:
            _, _, disp, recs = _makeFixture(Path(tmp).resolve())
            base_ts = 1795000000.0
            state = _stalledState(base_ts)
            ledger: dict = {"quotes": {}}

            with self.assertRaises(ValueError):
                disp.runNudge(None, recs, recs, state, ledger, dry_run=False)

            with mock.patch("sys.stdout", io.StringIO()):
                dry = disp.runNudge(
                    None, recs, recs, state, ledger,
                    stalled_days=5, dry_run=True, now_ts=base_ts + 8 * 86400,
                )
            self.assertEqual(len(dry), 1)
            self.assertTrue(dry[0]["forked_thread"])

    def test_runNudge_live(self) -> None:
        """Verify runNudge stages forked stalled follow-up draft via IMAP."""
        with tempfile.TemporaryDirectory() as tmp:
            _, _, disp, recs = _makeFixture(Path(tmp).resolve())
            fake_imap = _FakeImap()
            base_ts = 1795000000.0
            state = _stalledState(base_ts)
            with mock.patch("sys.stdout", io.StringIO()):
                live = disp.runNudge(
                    fake_imap, recs, recs, state, {"quotes": {}},
                    stalled_days=5, limit=1, dry_run=False,
                    now_ts=base_ts + 8 * 86400,
                )
            self.assertEqual(len(live), 1)
            self.assertEqual(len(fake_imap.appended), 1)

    def test_exportNudgeDrafts(self) -> None:
        """Verify exportNudgeDrafts emits stalled follow-up EMAIL_DRAFT offline."""
        with tempfile.TemporaryDirectory() as tmp:
            _, _, disp, recs = _makeFixture(Path(tmp).resolve())
            base_ts = 1795000000.0
            state = _stalledState(base_ts)
            res = disp.exportNudgeDrafts(
                recs,
                state,
                {"quotes": {}},
                stalled_days=5,
                limit=1,
                now_ts=base_ts + 8 * 86400,
            )
            self.assertEqual(res["count"], 1)
            self._assertHas("[EMAIL_DRAFT]", res["text"])
            self._assertHas("nudge-01_PWR__Acme", res["text"])
            self.assertTrue("\x60" not in res["text"])

    def test_runPreview(self) -> None:
        """Verify runPreview delegates initial preview rendering cleanly."""
        with tempfile.TemporaryDirectory() as tmp:
            paths, _, disp, recs = _makeFixture(Path(tmp).resolve())
            with mock.patch("sys.stdout", io.StringIO()):
                disp.runPreview(recs)
            self.assertTrue((paths.outRfqsDir / "01_PWR__Acme.txt").is_file())

    def test_runStage(self) -> None:
        """Verify runStage appends cold initial RFQ draft via OutboundSender."""
        with tempfile.TemporaryDirectory() as tmp:
            _, _, disp, recs = _makeFixture(Path(tmp).resolve())
            fake_imap = _FakeImap()
            state: dict = {"sent": {}, "drafted": {}, "threads": {}}
            with mock.patch("sys.stdout", io.StringIO()), mock.patch(
                "time.sleep"
            ):
                disp.runStage(fake_imap, recs, recs, state)
            self.assertEqual(len(fake_imap.appended), 1)

    def test_runSend(self) -> None:
        """Verify runSend enforces non-TTY safety abort via OutboundSender."""
        with tempfile.TemporaryDirectory() as tmp:
            _, _, disp, recs = _makeFixture(Path(tmp).resolve())
            fake_imap = _FakeImap()
            state: dict = {"sent": {}, "drafted": {}, "threads": {}}
            ctx = ssl.create_default_context()
            with mock.patch("sys.stdout", io.StringIO()), mock.patch(
                "sys.stdin", io.StringIO()
            ):
                with self.assertRaises(SystemExit):
                    disp.runSend(
                        fake_imap, "smtp.gmail.com", 465, "pw", ctx,
                        recs, recs, state,
                    )


if __name__ == "__main__":
    unittest.main()
