"""Unit tests for mxy.mail.hub.MessageEnvelope."""

from pathlib import Path
import tempfile
import unittest

from mxy.mail import hub  # MessageEnvelope


class TestMessageEnvelope(unittest.TestCase):
    """Verify multi-channel webhook normalization, serialization, and guards."""

    def test_utcNowIso(self) -> None:
        """Verify deterministic UTC ISO-8601 formatting from epoch seconds."""
        self.assertEqual(
            hub.MessageEnvelope.utcNowIso(1700000000.0),
            "2023-11-14T22:13:20Z",
        )

    def test_buildThreadKey(self) -> None:
        """Verify scoped thread key formatting and blank-input rejection."""
        cls = hub.MessageEnvelope
        self.assertEqual(
            cls.buildThreadKey("demo", "person__dana_lee"),
            "demo:person__dana_lee",
        )
        with self.assertRaises(ValueError):
            cls.buildThreadKey("", "person__dana_lee")

    def test_buildQuarantineKey(self) -> None:
        """Verify deterministic quarantine key normalization across aliases."""
        cls = hub.MessageEnvelope
        q_key = cls.buildQuarantineKey("wa", "403-555-0199")
        self.assertTrue(q_key.startswith("quarantine__whatsapp__14035550199_"))
        self.assertEqual(
            q_key, cls.buildQuarantineKey("whatsapp", "+14035550199")
        )

    def test_fromWebhook(self) -> None:
        """Verify fromWebhook normalizes handles, auto IDs, and quarantine."""
        cls = hub.MessageEnvelope
        known = cls.fromWebhook(
            project_slug="demo",
            channel="wa",
            payload={
                "from": "whatsapp:+1 (403) 555-0101",
                "to": "403-555-0100",
                "text": "Confirmed Tuesday site tour.",
                "id": "wa-msg-42",
                "campaign_profile": "investor_outreach",
                "meta": {"relay": "openclaw"},
            },
            contact_key="person__dana_lee",
            now_ts=1765000000.0,
        )
        self.assertEqual(known.channel, "whatsapp")
        self.assertEqual(known.sender_handle, "+14035550101")
        self.assertEqual(known.recipient_handle, "+14035550100")
        self.assertFalse(known.quarantined)
        self.assertEqual(known.thread_key, "demo:person__dana_lee")
        self.assertEqual(known.dedupKey(), ("whatsapp", "wa-msg-42"))
        self.assertEqual(known.meta["relay"], "openclaw")

        quar = cls.fromWebhook(
            project_slug="demo",
            channel="TG",
            payload={
                "sender": "@Unknown_Visitor",
                "attachments": [{"filename": "spec.pdf"}],
            },
            now_ts=1765000100.0,
        )
        self.assertTrue(quar.quarantined)
        self.assertEqual(quar.channel, "telegram")
        self.assertEqual(quar.sender_handle, "@unknown_visitor")
        self.assertTrue(quar.external_id.startswith("auto-"))
        self.assertTrue(quar.contact_key.startswith("quarantine__telegram__"))
        self.assertEqual(len(quar.attachments), 1)

    def test_createOutbound(self) -> None:
        """Verify createOutbound normalizes handles and round-trips JSONL."""
        cls = hub.MessageEnvelope
        out = cls.createOutbound(
            project_slug="demo",
            channel="mail",
            sender_handle="Alex@Example.com",
            recipient_handle="Dana@Advisor.test",
            contact_key="person__dana_lee",
            subject="Phase 1 Briefing",
            body="Attached is the updated schedule.",
            campaign_profile="investor_outreach",
            meta={"approved_by": "operator"},
            now_ts=1765000200.0,
        )
        self.assertEqual(out.direction, "outbound")
        self.assertEqual(out.channel, "email")
        self.assertEqual(out.sender_handle, "alex@example.com")
        self.assertEqual(out.recipient_handle, "dana@advisor.test")
        self.assertTrue(out.external_id.startswith("out-"))
        self.assertFalse(out.quarantined)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            log_path = root / "envelopes.jsonl"
            log_path.write_text(out.toJsonlLine() + "\n", encoding="utf-8")
            raw_line = log_path.read_text(encoding="utf-8").splitlines()[0]
            restored = cls.fromJsonlLine(raw_line)
            self.assertEqual(restored, out)
            self.assertEqual(restored.toDict(), out.toDict())

    def test_fromDict(self) -> None:
        """Verify fromDict fails closed on malformed fields."""
        cls = hub.MessageEnvelope
        base = cls.createOutbound(
            project_slug="demo",
            channel="sms",
            sender_handle="403-555-0100",
            recipient_handle="403-555-0101",
            contact_key="person__dana_lee",
            body="Ping",
            external_id="sms-1",
            now_ts=1765000300.0,
        ).toDict()

        for field_name, bad_val in (
            ("direction", "sideways"),
            ("project_slug", "  "),
            ("external_id", ""),
            ("contact_key", ""),
            ("body", "   "),
            ("channel", "pigeon"),
            ("sender_handle", "12"),
        ):
            mutated = dict(base)
            mutated[field_name] = bad_val
            with self.assertRaises(ValueError):
                cls.fromDict(mutated)

    def test_fromJsonlLine(self) -> None:
        """Verify fromJsonlLine rejects non-object JSON payloads."""
        with self.assertRaises(ValueError):
            hub.MessageEnvelope.fromJsonlLine("[1, 2, 3]")


if __name__ == "__main__":
    unittest.main()
