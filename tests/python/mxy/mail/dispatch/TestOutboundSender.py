"""Unit tests for mxy.mail.dispatch.OutboundSender."""

import io
from pathlib import Path
import ssl
import tempfile
from typing import List, Optional, Tuple
import unittest
from unittest import mock

from mxy.mail import catalog  # ContactUpserter
from mxy.mail import core  # Paths, ProjectConfig, StateStore
from mxy.mail import dispatch  # OutboundSender


class _FakeTtyStdin:
    """Minimal stdin stub reporting interactive TTY capability."""

    @staticmethod
    def isatty() -> bool:
        """Return True to satisfy interactive TTY confirmation gates."""
        return True


class _FakeImap:
    """In-memory IMAP stub for Sent/Drafts searches and Drafts append."""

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
        """Return synthetic UIDVALIDITY token."""
        return code, [b"1001"]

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
    sleeps: Optional[List[float]] = None,
) -> Tuple[core.Paths, core.StateStore, dispatch.OutboundSender, List[dict]]:
    """Build Paths, StateStore, OutboundSender with injected sleep_fn, and records."""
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
        },
        domain_project="demo",
    )
    store = core.StateStore(paths, config=cfg)
    sleep_fn = sleeps.append if sleeps is not None else (lambda _sec: None)
    sender = dispatch.OutboundSender(paths, store, config=cfg, sleep_fn=sleep_fn)
    lt, gt = "\x3c", "\x3e"
    recs = [
        {
            "key": "01_PWR__Acme",
            "rfq_id": "01_PWR",
            "rfq_ref_id": "DEMO-2026-01_PWR__Acme",
            "vendor_slug": "Acme",
            "vendor_name": "Acme Power",
            "configured_emails": ["rep@acme.test"],
            "all_known_emails": ["rep@acme.test"],
            "vendor_domains": ["acme.test"],
            "bad_emails": [],
            "extra_cc": [],
            "cc": "",
            "effective_cc": "",
            "to": "rep@acme.test",
            "phones": "403-555-0100",
            "subject": "Request for Quotation - Power Package",
            "plain_body": "Plain RFQ scope",
            "html_body": f"{lt}div{gt}HTML RFQ scope{lt}/div{gt}",
            "external_thread": False,
        }
    ]
    return paths, store, sender, recs


class TestOutboundSender(unittest.TestCase):
    """Verify previews, cold staging, upserted initials, and SMTP TTY locks."""

    def _assertHas(self, needle: str, buf: str) -> None:
        """Assert needle appears in buf with bounded head preview."""
        self.assertTrue(
            needle in buf,
            f"Missing {needle!r} in {len(buf)}B (head={buf[:120]!r})",
        )

    def test_augmentQuery(self) -> None:
        """Verify outreach recipient email augmentation on base queries."""
        cls = dispatch.OutboundSender
        self.assertEqual(cls.augmentQuery("label:rfq", []), "label:rfq")
        augmented = cls.augmentQuery(
            "label:rfq",
            [
                {
                    "mode": "outreach",
                    "configured_emails": ["dana@advisor.test"],
                }
            ],
        )
        self.assertEqual(augmented, "(label:rfq) OR (to:dana@advisor.test)")

    def test_runPreview(self) -> None:
        """Verify runPreview writes pairs, skips non-stageable, and emits Output."""
        with tempfile.TemporaryDirectory() as tmp:
            paths, _, sender, recs = _makeFixture(Path(tmp).resolve())
            extra = [
                {
                    "key": "person__no_init",
                    "mode": "outreach",
                    "has_initial_outreach": False,
                    "configured_emails": ["silent@advisor.test"],
                },
                {
                    "key": "01_PWR__Organic",
                    "external_thread": True,
                    "configured_emails": ["org@acme.test"],
                },
                {
                    "key": "01_PWR__Portal",
                    "external_thread": False,
                    "configured_emails": [],
                },
            ]
            buf = io.StringIO()
            with mock.patch("sys.stdout", buf):
                sender.runPreview(extra + recs, limit=1)
            self.assertTrue((paths.outRfqsDir / "01_PWR__Acme.txt").is_file())
            self.assertTrue((paths.outRfqsDir / "01_PWR__Acme.html").is_file())
            self._assertHas("CREATED PREVIEW", buf.getvalue())
            self._assertHas("Output: demo/data/mail/out_rfqs", buf.getvalue())

            buf2 = io.StringIO()
            with mock.patch("sys.stdout", buf2):
                sender.runPreview(recs, overwrite=False)
            self._assertHas("Already in", buf2.getvalue())

    def test_runStage(self) -> None:
        """Verify runStage appends initial draft via injected sleep_fn."""
        with tempfile.TemporaryDirectory() as tmp:
            sleeps: List[float] = []
            _, _, sender, recs = _makeFixture(
                Path(tmp).resolve(), sleeps=sleeps
            )
            fake_imap = _FakeImap()
            state: dict = {"sent": {}, "drafted": {}, "threads": {}}

            with mock.patch("sys.stdout", io.StringIO()):
                sender.runStage(fake_imap, recs, recs, state)
            self.assertEqual(len(fake_imap.appended), 1)
            self.assertTrue("01_PWR__Acme" in state["drafted"])
            self.assertEqual(sleeps, [0.3])

            state["threads"]["01_PWR__Acme"]["status"] = (
                "DELIVERED_AWAITING_REPLY"
            )
            with mock.patch("sys.stdout", io.StringIO()):
                sender.runStage(fake_imap, recs, recs, state)
            self.assertEqual(len(fake_imap.appended), 1)

    def test_runStage_fallback(self) -> None:
        """Verify runStage falls back to .eml via injected DraftClient."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths, store, _, recs = _makeFixture(root)
            fb_dir = root / "eml_fallback"
            client = dispatch.DraftClient(
                fallback_dir=fb_dir, clock_fn=lambda: 1796655000.0
            )
            sender = dispatch.OutboundSender(
                paths,
                store,
                config=store.config,
                sleep_fn=lambda _sec: None,
                draft_client=client,
            )
            broken_imap = _FakeImap()
            broken_imap.append = mock.Mock(side_effect=OSError("offline"))
            state: dict = {"sent": {}, "drafted": {}, "threads": {}}
            with mock.patch("sys.stdout", io.StringIO()):
                sender.runStage(broken_imap, recs, recs, state)
            eml_files = list(fb_dir.glob("*.eml"))
            self.assertEqual(len(eml_files), 1)
            self._assertHas(
                "Plain RFQ scope", eml_files[0].read_text(encoding="utf-8")
            )

    def test_stageUpsertedInitials(self) -> None:
        """Verify stageUpsertedInitials persists shards and stages drafts."""
        with tempfile.TemporaryDirectory() as tmp:
            paths, _, sender, recs = _makeFixture(Path(tmp).resolve())
            fake_imap = _FakeImap()
            state: dict = {"sent": {}, "drafted": {}, "threads": {}}
            upserter = catalog.ContactUpserter(paths, config=sender.config)

            contacts_to_upsert = [
                {
                    "category": "advisor",
                    "name": "Dana Lee",
                    "emails": ["dana@advisor.test"],
                    "initial_subject": "Grid Advisory Inquiry",
                    "initial_markdown": "Hello Dana,\n\nChecking Q1 schedule.",
                },
                {
                    "category": "advisor",
                    "name": "Sam Patel",
                    "emails": ["sam@advisor.test"],
                    "initial_subject": "Intro",
                    "initial_markdown": "Hello Sam,\n\nIntro note.",
                },
            ]
            replies_list = [{"rfq_key": "person__sam_patel"}]

            buf = io.StringIO()
            with mock.patch("sys.stdout", buf):
                rebuilt, staged = sender.stageUpsertedInitials(
                    fake_imap,
                    recs,
                    state,
                    contacts_to_upsert,
                    replies_list,
                    contact_mgr=upserter,
                )
            self.assertEqual(staged, 1)
            self.assertEqual(len(fake_imap.appended), 1)
            self.assertTrue("person__dana_lee" in state["drafted"])
            self.assertTrue("person__sam_patel" not in state["drafted"])
            keys = {r["key"] for r in rebuilt}
            self.assertTrue("person__dana_lee" in keys)
            self.assertTrue("01_PWR__Acme" in keys)
            self._assertHas("STAGED INITIAL OUTREACH DRAFT", buf.getvalue())

    def test_runSend(self) -> None:
        """Verify runSend refuses non-TTY, aborts mismatch, and sends on lock."""
        with tempfile.TemporaryDirectory() as tmp:
            sleeps: List[float] = []
            _, _, sender, recs = _makeFixture(
                Path(tmp).resolve(), sleeps=sleeps
            )
            fake_imap = _FakeImap()
            state: dict = {"sent": {}, "drafted": {}, "threads": {}}
            ctx = ssl.create_default_context()

            with (
                mock.patch("sys.stdout", io.StringIO()),
                mock.patch("sys.stdin", io.StringIO()),
            ):
                with self.assertRaises(SystemExit):
                    sender.runSend(
                        fake_imap,
                        "smtp.gmail.com",
                        465,
                        "pw",
                        ctx,
                        recs,
                        recs,
                        state,
                    )

            with (
                mock.patch("sys.stdout", io.StringIO()),
                mock.patch("sys.stdin", _FakeTtyStdin()),
                mock.patch("builtins.input", return_value="CANCEL"),
                mock.patch("smtplib.SMTP_SSL") as smtp_cls,
            ):
                sender.runSend(
                    fake_imap,
                    "smtp.gmail.com",
                    465,
                    "pw",
                    ctx,
                    recs,
                    recs,
                    state,
                )
                smtp_cls.assert_not_called()

            with (
                mock.patch("sys.stdout", io.StringIO()),
                mock.patch("sys.stdin", _FakeTtyStdin()),
                mock.patch("builtins.input", return_value="SEND DEMO"),
                mock.patch("smtplib.SMTP_SSL") as smtp_cls,
            ):
                sender.runSend(
                    fake_imap,
                    "smtp.gmail.com",
                    465,
                    "pw",
                    ctx,
                    recs,
                    recs,
                    state,
                )
                smtp_inst = smtp_cls.return_value.__enter__.return_value
                smtp_inst.sendmail.assert_called_once()
            self.assertTrue("01_PWR__Acme" in state["sent"])
            self.assertEqual(sleeps, [])


if __name__ == "__main__":
    unittest.main()
