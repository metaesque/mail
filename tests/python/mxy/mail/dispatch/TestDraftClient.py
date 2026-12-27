"""Unit tests for mxy.mail.dispatch.DraftClient IMAP and .eml staging."""

from email.message import EmailMessage
from pathlib import Path
import tempfile
from typing import List, Tuple
import unittest

from mxy.mail import dispatch  # DraftClient


class _FakeImap:
    """In-memory IMAP stub capturing Drafts append calls and logout."""

    def __init__(
        self, status: str = "OK", fail_exc: Exception | None = None
    ) -> None:
        """Configure append status or exception and call ledger."""
        self.status = status
        self.fail_exc = fail_exc
        self.appends: List[Tuple[str, str, str, bytes]] = []
        self.logged_out = False

    def append(
        self, mailbox: str, flags: str, dt: str, raw: bytes
    ) -> Tuple[str, List[bytes]]:
        """Record append call or raise configured failure."""
        if self.fail_exc is not None:
            raise self.fail_exc
        self.appends.append((mailbox, flags, dt, raw))
        return self.status, [b"1"]

    def logout(self) -> Tuple[str, List[bytes]]:
        """Record logout call."""
        self.logged_out = True
        return "BYE", []


def _sampleMessage() -> EmailMessage:
    """Build minimal RFC 5322 EmailMessage for DraftClient tests."""
    msg = EmailMessage()
    msg["From"] = "Alex <alex@example.com>"
    msg["To"] = "dana@example.org"
    msg["Subject"] = "Draft Sync Check"
    msg.set_content("Human-gated draft body.")
    return msg


class TestDraftClient(unittest.TestCase):
    """Verify unfolded serialization, IMAP Drafts append, and .eml fallback."""

    def test_serializeMessage(self) -> None:
        """Verify serializeMessage handles EmailMessage and raw bytes."""
        raw = dispatch.DraftClient.serializeMessage(_sampleMessage())
        self.assertTrue(
            b"Subject: Draft Sync Check" in raw,
            f"Missing subject in {len(raw)}B (head={raw[:120]!r})",
        )
        self.assertEqual(
            dispatch.DraftClient.serializeMessage(b"Raw: 1\r\n\r\nHi"),
            b"Raw: 1\r\n\r\nHi",
        )

    def test_stageEml(self) -> None:
        """Verify atomic .eml write, collision suffix, and missing dir guard."""
        client = dispatch.DraftClient(clock_fn=lambda: 1796655000.0)
        with self.assertRaises(ValueError):
            client.stageEml(_sampleMessage(), slug="no_dir")

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp).resolve() / "eml_drafts"
            r1 = client.stageEml(_sampleMessage(), slug="My Draft!", out_dir=out_dir)
            r2 = client.stageEml(_sampleMessage(), slug="My Draft!", out_dir=out_dir)
            p1 = Path(r1["eml_path"])
            p2 = Path(r2["eml_path"])
            self.assertTrue(p1.is_file())
            self.assertTrue(p2.is_file())
            self.assertNotEqual(p1, p2)
            self.assertEqual(r1["mode"], "eml")
            self.assertEqual(r1["bytes"], len(p1.read_bytes()))

    def test_appendImap(self) -> None:
        """Verify live IMAP append logs out owned factory and preserves caller."""
        owned_imap = _FakeImap()
        client = dispatch.DraftClient(
            imap_factory=lambda: owned_imap,
            clock_fn=lambda: 1796655000.0,
        )
        res = client.appendImap(_sampleMessage())
        self.assertEqual(res["mode"], "imap")
        self.assertEqual(res["mailbox"], "[Gmail]/Drafts")
        self.assertEqual(len(owned_imap.appends), 1)
        self.assertEqual(owned_imap.appends[0][0], '"[Gmail]/Drafts"')
        self.assertTrue(owned_imap.logged_out)

        shared_imap = _FakeImap()
        res2 = client.appendImap(_sampleMessage(), imap=shared_imap)
        self.assertEqual(res2["status"], "OK")
        self.assertFalse(shared_imap.logged_out)

    def test_appendImap_error(self) -> None:
        """Verify non-OK IMAP status and missing factory raise RuntimeError."""
        no_imap = dispatch.DraftClient()
        with self.assertRaises(RuntimeError):
            no_imap.appendImap(_sampleMessage())

        bad_imap = _FakeImap(status="NO")
        client = dispatch.DraftClient(imap_factory=lambda: bad_imap)
        with self.assertRaises(RuntimeError):
            client.appendImap(_sampleMessage())
        self.assertTrue(bad_imap.logged_out)

    def test_stageDraft_imap(self) -> None:
        """Verify stageDraft prefers IMAP Drafts when connection is healthy."""
        fake_imap = _FakeImap()
        with tempfile.TemporaryDirectory() as tmp:
            fb_dir = Path(tmp).resolve() / "fallback"
            client = dispatch.DraftClient(
                fallback_dir=fb_dir, clock_fn=lambda: 1796655000.0
            )
            res = client.stageDraft(_sampleMessage(), imap=fake_imap, slug="ok")
            self.assertEqual(res["mode"], "imap")
            self.assertFalse(fb_dir.exists())

    def test_stageDraft_fallback(self) -> None:
        """Verify stageDraft falls back to atomic .eml on IMAP outage."""
        broken = _FakeImap(fail_exc=OSError("network unreachable"))
        with tempfile.TemporaryDirectory() as tmp:
            fb_dir = Path(tmp).resolve() / "fallback"
            client = dispatch.DraftClient(
                imap_factory=lambda: broken,
                fallback_dir=fb_dir,
                clock_fn=lambda: 1796655000.0,
            )
            res = client.stageDraft(_sampleMessage(), slug="offline_case")
            self.assertEqual(res["mode"], "eml")
            self.assertTrue(Path(res["eml_path"]).is_file())
            self.assertTrue(
                "network unreachable" in res["fallback_reason"],
                f"Missing reason in {res['fallback_reason']!r}",
            )
            with self.assertRaises(OSError):
                client.stageDraft(
                    _sampleMessage(), slug="strict", allow_fallback=False
                )

    def test_stageDraft_offline(self) -> None:
        """Verify stageDraft stages .eml directly when no IMAP factory exists."""
        with tempfile.TemporaryDirectory() as tmp:
            fb_dir = Path(tmp).resolve() / "offline"
            client = dispatch.DraftClient(
                fallback_dir=fb_dir, clock_fn=lambda: 1796655000.0
            )
            res = client.stageDraft(_sampleMessage(), slug="direct_offline")
            self.assertEqual(res["mode"], "eml")
            self.assertEqual(res["fallback_reason"], "offline_no_imap")
            self.assertTrue(Path(res["eml_path"]).is_file())

        strict_client = dispatch.DraftClient()
        with self.assertRaises(RuntimeError):
            strict_client.stageDraft(_sampleMessage(), slug="no_fallback")


if __name__ == "__main__":
    unittest.main()
