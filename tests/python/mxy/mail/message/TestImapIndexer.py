"""Unit tests for mxy.mail.message.ImapIndexer IMAP header indexing and matching."""

"""Unit tests for mxy.mail.message.ImapIndexer IMAP header indexing and matching."""

import json
from pathlib import Path
import tempfile
from typing import List, Tuple
import unittest

from mxy.mail import core  # Paths, ProjectConfig, Watchlist
from mxy.mail import message  # ImapIndexer


class _FakeImap:
    """In-memory IMAP stub for ImapIndexer header and label tests."""

    def __init__(self) -> None:
        """Initialize fake mailbox state, created labels, and stored flags."""
        self.created_labels: List[str] = []
        self.stored: List[Tuple[bytes, str]] = []
        self.logged_out = False

    def logout(self) -> None:
        """Mark logout executed."""
        self.logged_out = True

    def create(self, label: str) -> Tuple[str, List[bytes]]:
        """Record created IMAP label."""
        self.created_labels.append(label)
        return "OK", [b"Created"]

    def select(
        self, _box: str, readonly: bool = True
    ) -> Tuple[str, List[bytes]]:
        """Return OK mailbox selection."""
        return "OK", [b"2"]

    def response(self, code: str) -> Tuple[str, List[bytes]]:
        """Return synthetic UIDVALIDITY response."""
        return code, [b"9988"]

    def uid(self, cmd: str, *args: object) -> Tuple[str, List[object]]:
        """Simulate SEARCH, FETCH, and STORE IMAP UID operations."""
        if cmd == "STORE":
            self.stored.append((bytes(args[0]), str(args[2])))  # type: ignore[arg-type]
            return "OK", [b"1"]
        if cmd == "SEARCH":
            return "OK", [b"10 20"]
        if cmd == "FETCH" and str(args[1]) == "(X-GM-THRID)":
            return "OK", [
                b"1 (UID 10 X-GM-THRID 5001)",
                b"2 (UID 20 X-GM-THRID 5002)",
            ]
        raw_hdr = (
            b"From: Estimator <rep@finning.com>\r\n"
            b"To: wade@hq.example.com\r\n"
            b"Subject: Request for Quotation - Gas CHP (Acme Ag-Energy - Finning)\r\n"
            b"Message-ID: <m10@finning.com>\r\n"
            b"X-WMC-Project: hcip\r\n"
            b"X-WMC-RFQ-Key: 01_CHP__Finning\r\n\r\n"
        )
        return "OK", [
            (
                b"1 (UID 10 X-GM-THRID 5001 BODY[HEADER.FIELDS ()] {200}",
                raw_hdr,
            )
        ]


class TestImapIndexer(unittest.TestCase):
    """Verify IMAP quoting, header fetching, shared matching, and sweeps."""

    def test_quoteRaw(self) -> None:
        """Verify X-GM-RAW query quoting escapes backslashes and quotes."""
        quoted = message.ImapIndexer.quoteRaw('subject:"Gas CHP" path\\a')
        self.assertEqual(quoted, '"subject:\\"Gas CHP\\" path\\\\a"')

    def test_safeLogout(self) -> None:
        """Verify safeLogout invokes logout cleanly without raising."""
        fake = _FakeImap()
        message.ImapIndexer.safeLogout(fake)  # type: ignore[arg-type]
        self.assertTrue(fake.logged_out)

    def test_selectMailbox(self) -> None:
        """Verify selectMailbox returns OK status and UIDVALIDITY string."""
        fake = _FakeImap()
        ok, uv = message.ImapIndexer.selectMailbox(fake, "[Gmail]/All Mail")  # type: ignore[arg-type]
        self.assertTrue(ok)
        self.assertEqual(uv, "9988")

    def test_applyLabel(self) -> None:
        """Verify ensureLabel creates label and applyLabel stores UIDs."""
        fake = _FakeImap()
        message.ImapIndexer.ensureLabel(fake, "HCIP-RFQ")  # type: ignore[arg-type]
        message.ImapIndexer.applyLabel(
            fake, "[Gmail]/All Mail", [b"10", b"20"], "HCIP-RFQ"  # type: ignore[arg-type]
        )
        self.assertEqual(len(fake.created_labels), 1)
        self.assertEqual(len(fake.stored), 1)

    def test_indexHeaders(self) -> None:
        """Verify indexHeaders parses X-GM-THRID and X-WMC-RFQ-Key headers."""
        fake = _FakeImap()
        entries = message.ImapIndexer.indexHeaders(
            fake, "[Gmail]/Sent Mail", 'subject:"Request for Quotation"'  # type: ignore[arg-type]
        )
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["thrid"], "5001")
        self.assertEqual(entries[0]["x_rfq_key"], "01_CHP__Finning")

    def test_threadIdsForUids(self) -> None:
        """Verify findExternalUids and threadIdsForUids return expected IDs."""
        fake = _FakeImap()
        ext_uids = message.ImapIndexer.findExternalUids(
            fake, "[Gmail]/All Mail", {"thread_query": "from:finning.com"}  # type: ignore[arg-type]
        )
        self.assertEqual(ext_uids, [b"10", b"20"])
        thrids = message.ImapIndexer.threadIdsForUids(fake, [b"10", b"20"])  # type: ignore[arg-type]
        self.assertEqual(thrids, ["5001", "5002"])

    def test_matchVendor(self) -> None:
        """Verify shared-inbox subject disambiguation across sibling records."""
        with tempfile.TemporaryDirectory() as tmp:
            cfg_p = Path(tmp).resolve() / "rfq_config.json"
            cfg_p.write_text(
                json.dumps({"project_slug": "hcip"}), encoding="utf-8"
            )
            cfg = core.ProjectConfig.loadStrict(cfg_p, domain_project="hcip")
            rec_a = {
                "key": "01_CHP__Shared",
                "rfq_id": "01_CHP",
                "category_title": "Gas CHP",
                "vendor_name": "Shared Corp",
                "subject_vendor": "Shared",
                "all_known_emails": ["sales@shared.com"],
                "vendor_domains": ["shared.com"],
            }
            rec_b = {
                "key": "06B_CIVIL__Shared",
                "rfq_id": "06B_CIVIL",
                "category_title": "Civil Earthworks",
                "vendor_name": "Shared Corp",
                "subject_vendor": "Shared",
                "all_known_emails": ["sales@shared.com"],
                "vendor_domains": ["shared.com"],
            }
            idx_entries = [
                {
                    "uid": b"1",
                    "thrid": "701",
                    "x_wmc_project": "hcip",
                    "x_rfq_key": "",
                    "subject": "Request for Quotation - Gas CHP (HCIP)",
                    "from_addrs": {"wade@hq.example.com"},
                    "to_addrs": {"sales@shared.com"},
                    "cc_addrs": set(),
                }
            ]
            matched_a = message.ImapIndexer.matchVendor(
                idx_entries, rec_a, all_records=[rec_a, rec_b], config=cfg
            )
            matched_b = message.ImapIndexer.matchVendor(
                idx_entries, rec_b, all_records=[rec_a, rec_b], config=cfg
            )
            self.assertEqual(len(matched_a), 1)
            self.assertEqual(len(matched_b), 0)

    def test_hasReplyDraft(self) -> None:
        """Verify reply-draft guard detects matching X-WMC-Reply-Target."""
        cfg = core.ProjectConfig.defaultForProject("hcip")
        rec = {
            "key": "01_CHP__Shared",
            "rfq_id": "01_CHP",
            "category_title": "Gas CHP",
            "vendor_name": "Shared Corp",
            "subject_vendor": "Shared",
            "all_known_emails": ["sales@shared.com"],
            "vendor_domains": ["shared.com"],
        }
        drafts = [
            {
                "x_wmc_project": "hcip",
                "x_rfq_key": "01_CHP__Shared",
                "x_reply_target": "<in9@shared.com>",
                "in_reply_to": "<in9@shared.com>",
                "thrid": "701",
                "subject": "Re: Gas CHP",
            }
        ]
        self.assertTrue(
            message.ImapIndexer.hasReplyDraft(
                drafts, rec, "<in9@shared.com>", ["701"], config=cfg
            )
        )

    def test_sweepDomains(self) -> None:
        """Verify domain sweeping and participant/domain entry matching."""
        fake = _FakeImap()
        cfg = core.ProjectConfig.defaultForProject("hcip")
        rec = {
            "key": "01_CHP__Finning",
            "all_known_emails": ["rep@finning.com"],
            "vendor_domains": ["finning.com"],
        }
        swept = message.ImapIndexer.sweepDomains(
            fake, "[Gmail]/All Mail", [rec], newer_than_days=30, config=cfg  # type: ignore[arg-type]
        )
        self.assertEqual(len(swept), 1)
        self.assertTrue(
            message.ImapIndexer.entryMatches(swept[0], rec, config=cfg)
        )

    def test_fetchHeaders_labels(self) -> None:
        """Verify fetchHeaders parses X-GM-LABELS and keeps backward compat."""

        class _LabelImap(_FakeImap):
            """IMAP stub emitting X-GM-LABELS alongside routing headers."""

            def uid(self, cmd: str, *args: object) -> Tuple[str, List[object]]:
                """Return X-GM-LABELS tuple when requested."""
                if cmd == "FETCH" and str(args[1]) == "(X-GM-LABELS)":
                    return "OK", [
                        b'1 (UID 10 X-GM-LABELS ("\\\\Inbox" "HCIP-VIP" CustomLbl))'
                    ]
                return super().uid(cmd, *args)

        entries = message.ImapIndexer.fetchHeaders(_LabelImap(), [b"10"])  # type: ignore[arg-type]
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["labels"], ["Inbox", "HCIP-VIP", "CustomLbl"])

    def test_sweepDomains_watchlist(self) -> None:
        """Verify sweepDomains emits watchlist X-GM-RAW terms and matches entries."""
        queries: List[str] = []

        class _SpyImap(_FakeImap):
            """IMAP stub capturing X-GM-RAW search queries."""

            def uid(self, cmd: str, *args: object) -> Tuple[str, List[object]]:
                """Record SEARCH queries and delegate to _FakeImap."""
                if cmd == "SEARCH" and len(args) >= 3:
                    queries.append(str(args[2]))
                return super().uid(cmd, *args)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = core.Paths(projects_root=root, domain_project="hcip")
            paths.ensureDirs()
            cfg = core.ProjectConfig.defaultForProject("hcip")
            wl = core.Watchlist(paths, config=cfg)
            wl.addRule(label="HCIP-WATCH", target_key="01_CHP__Finning")
            wl.addRule(domain="partner-turbine.io", target_key="01_CHP__Finning")
            rec = {
                "key": "01_CHP__Finning",
                "all_known_emails": ["rep@finning.com"],
                "vendor_domains": ["finning.com"],
            }
            message.ImapIndexer.sweepDomains(
                _SpyImap(), "[Gmail]/All Mail", [rec], newer_than_days=30, config=cfg, watchlist=wl  # type: ignore[arg-type]
            )
            joined_q = " ".join(queries)
            self.assertTrue(
                "HCIP-WATCH" in joined_q,
                f"Missing HCIP-WATCH in {len(joined_q)}B (head={joined_q[:120]!r})",
            )
            self.assertTrue(
                "partner-turbine.io" in joined_q,
                f"Missing partner-turbine.io in {len(joined_q)}B (head={joined_q[:120]!r})",
            )
            lbl_entry = {
                "uid": b"55",
                "thrid": "9001",
                "x_wmc_project": "",
                "x_rfq_key": "",
                "subject": "Unrelated Subject",
                "from_addrs": {"stranger@gmail.com"},
                "to_addrs": {"wade@hq.example.com"},
                "cc_addrs": set(),
                "labels": ["HCIP-WATCH"],
            }
            self.assertTrue(
                message.ImapIndexer.entryMatches(lbl_entry, rec, config=cfg, watchlist=wl)
            )

    def test_collectWatchUids(self) -> None:
        """Verify collectWatchUids returns UIDs matched by unscoped rules only."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = core.Paths(projects_root=root, domain_project="hcip")
            paths.ensureDirs()
            cfg = core.ProjectConfig.defaultForProject("hcip")
            wl = core.Watchlist(paths, config=cfg)
            wl.addRule(label="HCIP-GLOBAL")
            wl.addRule(label="HCIP-SCOPED", target_key="01_CHP__Finning")
            entries = [
                {"uid": b"11", "labels": ["HCIP-GLOBAL"], "subject": "A"},
                {"uid": b"12", "labels": ["HCIP-SCOPED"], "subject": "B"},
                {"uid": b"13", "labels": ["INBOX"], "subject": "C"},
            ]
            self.assertEqual(
                message.ImapIndexer.collectWatchUids(entries, wl), {b"11"}
            )


if __name__ == "__main__":
    unittest.main()
