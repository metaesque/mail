"""Unit tests for mxy.mail.message.ThreadSyncer 4-pass IMAP synchronization."""

"""Unit tests for mxy.mail.message.ThreadSyncer 4-pass IMAP synchronization."""

from email.message import EmailMessage
import io
from pathlib import Path
import tempfile
from typing import Dict, List, Tuple
from unittest import mock
import unittest

from mxy.mail import core  # Paths, ProjectConfig, StateStore, Watchlist
from mxy.mail import message  # DocExtractor, SidecarWriter, ThreadSyncer


class _FakeSyncImap:
    """In-memory Gmail IMAP stub simulating Sent, Drafts, and All Mail."""

    def __init__(self, rfc822_by_uid: Dict[bytes, bytes]) -> None:
        """Bind UID-to-RFC822 map and initialize mailbox state."""
        self.rfc822_by_uid = rfc822_by_uid
        self.current_box = ""
        self.labeled: List[bytes] = []

    def create(self, _label: str) -> Tuple[str, List[bytes]]:
        """Return OK on label creation."""
        return "OK", [b"Created"]

    def select(
        self, box: str, readonly: bool = True
    ) -> Tuple[str, List[bytes]]:
        """Record selected mailbox name and return OK."""
        _ = readonly
        self.current_box = box.strip('"')
        return "OK", [b"2"]

    def response(self, code: str) -> Tuple[str, List[bytes]]:
        """Return synthetic UIDVALIDITY value."""
        return code, [b"4400"]

    def uid(self, cmd: str, *args: object) -> Tuple[str, List[object]]:
        """Simulate SEARCH, FETCH, and STORE across Sent, Drafts, and All Mail."""
        if cmd == "STORE":
            self.labeled.extend(bytes(args[0]).split(b","))  # type: ignore[arg-type]
            return "OK", [b"1"]
        if cmd == "SEARCH":
            if self.current_box == "[Gmail]/Drafts":
                return "OK", [b""]
            if self.current_box == "[Gmail]/Sent Mail":
                return "OK", [b"1"]
            if len(args) >= 3 and args[1] == "X-GM-THRID":
                return "OK", [b" ".join(sorted(self.rfc822_by_uid.keys()))]
            return "OK", [b" ".join(sorted(self.rfc822_by_uid.keys()))]
        if cmd == "FETCH":
            uids = bytes(args[0]).split(b",")  # type: ignore[arg-type]
            spec = str(args[1])
            out: List[object] = []
            for u in uids:
                raw = self.rfc822_by_uid.get(u)
                if not raw:
                    continue
                env = (
                    b"1 (UID "
                    + u
                    + b" X-GM-THRID 8801 BODY[] {"
                    + str(len(raw)).encode()
                    + b"}"
                )
                if "RFC822" in spec:
                    out.append((env, raw))
                else:
                    hdr_only = raw.split(b"\r\n\r\n", 1)[0] + b"\r\n\r\n"
                    out.append((env, hdr_only))
            return "OK", out
        return "OK", []


class TestThreadSyncer(unittest.TestCase):
    """Verify 4-pass IMAP sync, transcript.md, sidecars, and prompt bundles."""

    def _assertHas(self, needle: str, buf: str) -> None:
        """Assert needle appears in buf with bounded head preview diagnostics."""
        self.assertTrue(
            needle in buf,
            f"Missing {needle!r} in {len(buf)}B (head={buf[:120]!r})",
        )

    @staticmethod
    def _record() -> dict:
        """Return sample vendor record for 4-pass ThreadSyncer tests."""
        return {
            "key": "01_CHP__Finning",
            "rfq_id": "01_CHP",
            "rfq_ref_id": "HCIP-2026-01_CHP__Finning",
            "vendor_slug": "Finning",
            "vendor_name": "Finning Canada",
            "subject_vendor": "Finning",
            "sender_company": "Acme Ag-Energy Corp.",
            "category_title": "Gas CHP",
            "configured_emails": ["rep@finning.com"],
            "all_known_emails": ["rep@finning.com"],
            "vendor_domains": ["finning.com"],
            "bad_emails": [],
            "extra_cc": [],
            "cc": "",
            "effective_cc": "",
            "to": "rep@finning.com",
            "phones": "403-555-0100",
            "subject": "Request for Quotation - Gas CHP (Acme Ag-Energy - Finning)",
            "all_package_items": ["Item 1 - 2MW CHP"],
            "scoped_item_numbers": [1],
            "external_thread": False,
        }

    def test_syncThreads_actionable(self) -> None:
        """Verify syncThreads writes transcript, ProgressTable, and Output receipts."""
        out_msg = EmailMessage()
        out_msg["From"] = "Wade Holst <wade@hq.example.com>"
        out_msg["To"] = "rep@finning.com"
        out_msg["Subject"] = "Request for Quotation - Gas CHP"
        out_msg["Date"] = "Mon, 07 Dec 2026 08:00:00 +0000"
        out_msg["Message-ID"] = "<out1@hq.example.com>"
        out_msg["X-WMC-Project"] = "hcip"
        out_msg["X-WMC-RFQ-Key"] = "01_CHP__Finning"
        out_msg.set_content("Initial RFQ scope.")

        in_msg = EmailMessage()
        in_msg["From"] = "Estimator <rep@finning.com>"
        in_msg["To"] = "wade@hq.example.com"
        in_msg["Subject"] = "Re: Request for Quotation - Gas CHP"
        in_msg["Date"] = "Mon, 07 Dec 2026 09:00:00 +0000"
        in_msg["Message-ID"] = "<in1@finning.com>"
        in_msg["In-Reply-To"] = "<out1@hq.example.com>"
        in_msg.set_content("Budgetary price is 975000 USD.")
        in_msg.add_attachment(
            b"Item 1 - 2MW Gas CHP - 975000 USD",
            maintype="text",
            subtype="plain",
            filename="quote_spec.txt",
        )

        fake_imap = _FakeSyncImap(
            {b"1": out_msg.as_bytes(), b"2": in_msg.as_bytes()}
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = core.Paths(projects_root=root, domain_project="hcip")
            paths.ensureDirs()
            key = "01_CHP__Finning"
            legacy_p = paths.threadPath(key)
            legacy_p.parent.mkdir(parents=True, exist_ok=True)
            legacy_p.write_text("# Legacy Thread\n", encoding="utf-8")

            cfg = core.ProjectConfig.fromDict(
                {"project_slug": "hcip", "ref_prefix": "HCIP-2026"},
                domain_project="hcip",
            )
            store = core.StateStore(paths, config=cfg)
            syncer = message.ThreadSyncer(paths, store, config=cfg)
            self.assertIsInstance(syncer.extractor, message.DocExtractor)
            self.assertIsInstance(syncer.sidecars, message.SidecarWriter)
            rec = self._record()
            state = store.loadState()
            uid_cache = store.loadUidCache()
            ledger = store.loadQuotes()

            out_buf = io.StringIO()
            with mock.patch("sys.stdout", out_buf):
                syncer.syncThreads(
                    fake_imap,  # type: ignore[arg-type]
                    [rec],
                    [rec],
                    state,
                    uid_cache,
                    ledger,
                )

            stdout = out_buf.getvalue()
            self._assertHas("Syncing counterparty threads (1 total)", stdout)
            self._assertHas("Output: hcip/data/mail/PENDING_DRAFT_PROMPT.md", stdout)
            self._assertHas("Output: hcip/data/mail/STATUS_DASHBOARD.md", stdout)

            t_st = state["threads"][key]
            self.assertEqual(t_st["status"], "VENDOR_REPLIED_ACTION_NEEDED")
            self.assertEqual(t_st["last_substantive_node_id"], "n0002")
            self.assertEqual(len(t_st["transcript_sha256"]), 64)
            self.assertTrue(paths.pendingPromptPath.is_file())

            tx_p = paths.transcriptPath(key)
            self.assertTrue(tx_p.is_file())
            self.assertFalse(legacy_p.exists())
            tx_txt = tx_p.read_text(encoding="utf-8")
            self._assertHas("schema_version: 1", tx_txt)
            self._assertHas('project_slug: "hcip"', tx_txt)
            self._assertHas('last_substantive_node_id: "n0002"', tx_txt)
            self._assertHas("EMAIL_OUTBOUND", tx_txt)
            self._assertHas("EMAIL_INBOUND", tx_txt)
            self._assertHas("Budgetary price is 975000 USD.", tx_txt)
            self._assertHas("attachments/_quote_spec.txt.md", tx_txt)
            self.assertTrue(
                (paths.attachmentsDir(key) / "_quote_spec.txt.md").is_file()
            )
            self.assertTrue(paths.dashboardPath.is_file())
            self.assertEqual(sorted(fake_imap.labeled), [b"1", b"2"])

    def test_syncThreads_bounced(self) -> None:
        """Verify syncThreads classifies DSN bounces and emits Output receipts."""
        dsn_msg = EmailMessage()
        dsn_msg["From"] = "mailer-daemon@googlemail.com"
        dsn_msg["To"] = "wade@hq.example.com"
        dsn_msg["Subject"] = "Delivery Status Notification (Failure)"
        dsn_msg["Date"] = "Mon, 07 Dec 2026 08:05:00 +0000"
        dsn_msg["Message-ID"] = "<dsn1@googlemail.com>"
        dsn_msg.set_content(
            "Your message wasn't delivered to rep@finning.com because the "
            "address couldn't be found.\n"
            "X-WMC-Project: hcip\n"
            "X-WMC-RFQ-Key: 01_CHP__Finning\n"
        )
        fake_imap = _FakeSyncImap({b"1": dsn_msg.as_bytes()})
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = core.Paths(projects_root=root, domain_project="hcip")
            paths.ensureDirs()
            cfg = core.ProjectConfig.fromDict(
                {"project_slug": "hcip", "ref_prefix": "HCIP-2026"},
                domain_project="hcip",
            )
            store = core.StateStore(paths, config=cfg)
            syncer = message.ThreadSyncer(paths, store, config=cfg)
            rec = self._record()
            state = store.loadState()
            uid_cache = store.loadUidCache()

            out_buf = io.StringIO()
            with mock.patch("sys.stdout", out_buf):
                syncer.syncThreads(
                    fake_imap,  # type: ignore[arg-type]
                    [rec],
                    [rec],
                    state,
                    uid_cache,
                    {"quotes": {}},
                )
            self._assertHas(
                "Output: hcip/data/mail/STATUS_DASHBOARD.md", out_buf.getvalue()
            )
            t_st = state["threads"]["01_CHP__Finning"]
            self.assertEqual(t_st["status"], "BOUNCED_UNREACHED")
            self.assertTrue("rep@finning.com" in t_st["bounced_emails"])
            self.assertIsNone(t_st["last_substantive_node_id"])
            tx_txt = paths.transcriptPath("01_CHP__Finning").read_text(
                encoding="utf-8"
            )
            self._assertHas("DSN_BOUNCE", tx_txt)
            self._assertHas("last_substantive_node_id: null", tx_txt)

    def test_syncThreads_watchlist(self) -> None:
        """Verify syncThreads captures Gmail-label watchlisted external replies."""
        wl_msg = EmailMessage()
        wl_msg["From"] = "Advisor <advisor@gmail.com>"
        wl_msg["To"] = "wade@hq.example.com"
        wl_msg["Subject"] = "Off-domain referral for CHP"
        wl_msg["Date"] = "Mon, 07 Dec 2026 10:00:00 +0000"
        wl_msg["Message-ID"] = "<wl-1@gmail.com>"
        wl_msg.set_content("Recommending revised pricing for Finning.")

        class _LabelSyncImap(_FakeSyncImap):
            """IMAP stub emitting X-GM-LABELS for watchlisted UID."""

            def uid(self, cmd: str, *args: object) -> Tuple[str, List[object]]:
                """Return X-GM-LABELS tuple for UID 1."""
                if cmd == "FETCH" and str(args[1]) == "(X-GM-LABELS)":
                    return "OK", [b'1 (UID 1 X-GM-LABELS ("HCIP-WATCH"))']
                return super().uid(cmd, *args)

        fake_imap = _LabelSyncImap({b"1": wl_msg.as_bytes()})
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = core.Paths(projects_root=root, domain_project="hcip")
            paths.ensureDirs()
            cfg = core.ProjectConfig.fromDict(
                {"project_slug": "hcip", "ref_prefix": "HCIP-2026"},
                domain_project="hcip",
            )
            wl = core.Watchlist(paths, config=cfg)
            wl.addRule(label="HCIP-WATCH", target_key="01_CHP__Finning")
            store = core.StateStore(paths, config=cfg)
            syncer = message.ThreadSyncer(paths, store, config=cfg, watchlist=wl)
            rec = self._record()
            state = store.loadState()
            uid_cache = store.loadUidCache()

            out_buf = io.StringIO()
            with mock.patch("sys.stdout", out_buf):
                syncer.syncThreads(
                    fake_imap, [rec], [rec], state, uid_cache, {"quotes": {}}  # type: ignore[arg-type]
                )
            t_st = state["threads"]["01_CHP__Finning"]
            self.assertEqual(t_st["status"], "VENDOR_REPLIED_ACTION_NEEDED")
            tx_txt = paths.transcriptPath("01_CHP__Finning").read_text(
                encoding="utf-8"
            )
            self._assertHas("Recommending revised pricing for Finning.", tx_txt)

    def test_syncThreads_workspace(self) -> None:
        """Verify Workspace outbound follow-up yields awaiting-vendor status."""
        in_msg = EmailMessage()
        in_msg["From"] = "Estimator <rep@finning.com>"
        in_msg["To"] = "inquiries@haysinnovation.ca"
        in_msg["Cc"] = "family@haysinnovation.ca"
        in_msg["Subject"] = "Re: Request for Quotation - Gas CHP"
        in_msg["Date"] = "Mon, 07 Dec 2026 09:00:00 +0000"
        in_msg["Message-ID"] = "<in1@finning.com>"
        in_msg.set_content("Can you share target gas pressure?")

        ws_reply = EmailMessage()
        ws_reply["From"] = "Todd Holst <todd@haysinnovation.ca>"
        ws_reply["To"] = "rep@finning.com"
        ws_reply["Cc"] = "sherry@haysinnovation.ca, wade@metaxy.org"
        ws_reply["Subject"] = "Re: Request for Quotation - Gas CHP"
        ws_reply["Date"] = "Mon, 07 Dec 2026 11:00:00 +0000"
        ws_reply["Message-ID"] = "<ws2@haysinnovation.ca>"
        ws_reply["In-Reply-To"] = "<in1@finning.com>"
        ws_reply.set_content("Supply pressure is 45 psig.")

        fake_imap = _FakeSyncImap(
            {b"1": in_msg.as_bytes(), b"2": ws_reply.as_bytes()}
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = core.Paths(projects_root=root, domain_project="hcip")
            paths.ensureDirs()
            cfg = core.ProjectConfig.fromDict(
                {"project_slug": "hcip", "ref_prefix": "HCIP-2026"},
                domain_project="hcip",
            )
            store = core.StateStore(paths, config=cfg)
            syncer = message.ThreadSyncer(paths, store, config=cfg)
            rec = self._record()
            state = store.loadState()
            uid_cache = {
                "all_mail_uidvalidity": "4400",
                "uids": {
                    "2": {
                        "message_id": "<ws2@haysinnovation.ca>",
                        "from": "Todd Holst <todd@haysinnovation.ca>",
                        "to": "rep@finning.com",
                        "cc": "sherry@haysinnovation.ca, wade@metaxy.org",
                        "subject": "Re: Request for Quotation - Gas CHP",
                        "date": "2026-12-07 11:00",
                        "timestamp": 1796641200.0,
                        "direction": "VENDOR_INBOUND",
                        "bounced_emails": [],
                        "cc_bounced": False,
                        "bounce_reason": "",
                        "in_reply_to": "<in1@finning.com>",
                        "references": "<in1@finning.com>",
                        "full_body": "Supply pressure is 45 psig.",
                        "delta_body": "Supply pressure is 45 psig.",
                        "attachments": [],
                    }
                },
            }
            with mock.patch("sys.stdout", io.StringIO()):
                syncer.syncThreads(
                    fake_imap, [rec], [rec], state, uid_cache, {"quotes": {}}  # type: ignore[arg-type]
                )
            t_st = state["threads"]["01_CHP__Finning"]
            self.assertEqual(t_st["status"], "DELIVERED_AWAITING_REPLY (1/1)")
            self.assertEqual(t_st["delivered_emails"], ["rep@finning.com"])
            self.assertEqual(
                t_st["messages"]["<ws2@haysinnovation.ca>"]["direction"],
                "WADE_OUTBOUND",
            )


if __name__ == "__main__":
    unittest.main()
