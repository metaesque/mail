"""Unit tests for mxy.mail.hub.ThreadRouter."""

import json
from pathlib import Path
import tempfile
from typing import Any, Callable, Dict, List, Optional, Tuple
import unittest

from mxy.mail import catalog  # ContactDir, ContactUpserter
from mxy.mail import core  # Paths, ProjectConfig
from mxy.mail import hub  # MessageEnvelope, ThreadRouter


def _makeRouter(
    root: Path,
    outbound_sender: Optional[
        Callable[[hub.MessageEnvelope, Dict[str, Any]], Optional[str]]
    ] = None,
) -> Tuple[hub.ThreadRouter, catalog.ContactDir]:
    """Create isolated Paths, seeded ContactDir, and ThreadRouter in TempDir."""
    paths = core.Paths(projects_root=root, domain_project="demo")
    paths.ensureDirs()
    paths.configPath.write_text(
        json.dumps(
            {
                "project_slug": "demo",
                "report_title": "Demo Initiative",
                "gmail_user": "alex@example.com",
                "forbidden_outbound_substrings": ["SecretGpu"],
                "contact_categories": {
                    "advisor": {
                        "mode": "outreach",
                        "opsec_tier": 2,
                        "forbidden_outbound_substrings": ["AdvisorBan"],
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    cfg = core.ProjectConfig.load(paths.configPath, domain_project="demo")
    upserter = catalog.ContactUpserter(paths, config=cfg)
    upserter.upsertContact(
        category="advisor",
        name="Dana Lee",
        emails=["dana@advisor.test"],
        phones="403-555-0101",
    )
    c_dir = catalog.ContactDir(paths, config=cfg, upsert_mgr=upserter)
    c_dir.upsertHandles(
        "person__dana_lee",
        handles={"whatsapp": "+14035550101"},
        preferred_channel="whatsapp",
        campaign_profile="investor_outreach",
    )
    tick = [1765000000.0]

    def _clock() -> float:
        tick[0] += 10.0
        return tick[0]

    router = hub.ThreadRouter(
        paths,
        config=cfg,
        directory=c_dir,
        outbound_sender=outbound_sender,
        clock_fn=_clock,
    )
    return router, c_dir


class TestThreadRouter(unittest.TestCase):
    """Verify inbound routing, quarantine isolation, and human-gated approval."""

    def test_ingestInbound(self) -> None:
        """Verify inbound routing, deduplication, and unknown quarantine."""
        with tempfile.TemporaryDirectory() as tmp:
            router, _ = _makeRouter(Path(tmp).resolve())
            self.assertEqual(router.loadEnvelopes(), [])
            self.assertTrue(
                str(router.ledgerPath).endswith("messages_ledger.jsonl")
            )
            self.assertTrue(
                str(router.stagingPath).endswith("outbound_staging.json")
            )

            routed = router.ingestInbound(
                "wa",
                {
                    "from": "403-555-0101",
                    "text": "Available Tuesday morning.",
                    "id": "wa-msg-1",
                },
            )
            self.assertEqual(routed["status"], "routed")
            self.assertFalse(routed["duplicate"])
            self.assertFalse(routed["quarantined"])
            self.assertEqual(routed["contact_key"], "person__dana_lee")
            self.assertEqual(
                routed["envelope"]["campaign_profile"], "investor_outreach"
            )

            dup = router.ingestInbound(
                "whatsapp",
                {
                    "from": "+14035550101",
                    "text": "Available Tuesday morning.",
                    "id": "wa-msg-1",
                },
            )
            self.assertEqual(dup["status"], "duplicate")
            self.assertTrue(dup["duplicate"])

            quar = router.ingestInbound(
                "telegram",
                {
                    "from": "@stranger_bot",
                    "text": "Unsolicited ping",
                    "id": "tg-99",
                },
            )
            self.assertEqual(quar["status"], "quarantined")
            self.assertTrue(quar["quarantined"])
            self.assertTrue(
                quar["contact_key"].startswith("quarantine__telegram__")
            )
            self.assertEqual(len(router.loadEnvelopes()), 2)

    def test_listThreads(self) -> None:
        """Verify listThreads excludes quarantined threads by default."""
        with tempfile.TemporaryDirectory() as tmp:
            router, _ = _makeRouter(Path(tmp).resolve())
            router.ingestInbound(
                "wa",
                {"from": "403-555-0101", "text": "Hello", "id": "wa-1"},
            )
            router.ingestInbound(
                "sms",
                {"from": "587-555-0199", "text": "Who is this?", "id": "s-1"},
            )

            clean_threads = router.listThreads(include_quarantined=False)
            self.assertEqual(len(clean_threads), 1)
            self.assertEqual(
                clean_threads[0]["contact_key"], "person__dana_lee"
            )
            self.assertEqual(len(router.listThreads(include_quarantined=True)), 2)

    def test_getThread(self) -> None:
        """Verify getThread resolves contact or thread keys and raises KeyError."""
        with tempfile.TemporaryDirectory() as tmp:
            router, _ = _makeRouter(Path(tmp).resolve())
            router.ingestInbound(
                "wa",
                {"from": "403-555-0101", "text": "Hello", "id": "wa-1"},
            )
            quar = router.ingestInbound(
                "sms",
                {"from": "587-555-0199", "text": "Who is this?", "id": "s-1"},
            )
            thr = router.getThread("person__dana_lee")
            self.assertEqual(thr["message_count"], 1)
            q_thr = router.getThread(quar["thread_key"])
            self.assertTrue(q_thr["quarantined"])
            with self.assertRaises(KeyError):
                router.getThread("person__nonexistent")

    def test_stageOutbound(self) -> None:
        """Verify stageOutbound blocks OPSEC leaks and quarantined contacts."""
        with tempfile.TemporaryDirectory() as tmp:
            router, _ = _makeRouter(Path(tmp).resolve())
            with self.assertRaises(ValueError):
                router.stageOutbound(
                    "quarantine__sms__15875550199_abcd1234",
                    body="Cannot reply to quarantine.",
                )
            with self.assertRaises(ValueError):
                router.stageOutbound(
                    "person__dana_lee",
                    body="Leaking SecretGpu architecture.",
                )
            with self.assertRaises(ValueError):
                router.stageOutbound(
                    "person__dana_lee",
                    body="Leaking AdvisorBan detail.",
                )

            staged = router.stageOutbound(
                "person__dana_lee",
                body="Tuesday at 10 AM works well.",
                channel="email",
                subject="Tuesday Call",
            )
            self.assertEqual(staged["status"], "PENDING_APPROVAL")
            self.assertEqual(staged["channel"], "email")
            self.assertEqual(staged["sender_handle"], "alex@example.com")
            self.assertEqual(staged["recipient_handle"], "dana@advisor.test")
            self.assertEqual(len(router.loadEnvelopes()), 0)

            thr = router.getThread("person__dana_lee")
            self.assertEqual(thr["pending_outbound_count"], 1)

    def test_approveOutbound(self) -> None:
        """Verify approveOutbound invokes sender seam, logs JSONL, and locks."""
        dispatched: List[str] = []

        def _sender(
            env: hub.MessageEnvelope, _contact: Dict[str, Any]
        ) -> Optional[str]:
            dispatched.append(env.recipient_handle)
            return "provider-ext-777"

        with tempfile.TemporaryDirectory() as tmp:
            router, _ = _makeRouter(
                Path(tmp).resolve(), outbound_sender=_sender
            )
            staged = router.stageOutbound(
                "person__dana_lee",
                body="Confirming our Tuesday call.",
            )
            sid = staged["stage_id"]

            with self.assertRaises(ValueError):
                router.approveOutbound(sid, approved_by="   ")
            with self.assertRaises(ValueError):
                router.approveOutbound("stg_missing")

            res = router.approveOutbound(sid, approved_by="wade")
            self.assertEqual(res["status"], "sent")
            self.assertEqual(res["staged"]["status"], "SENT")
            self.assertEqual(
                res["staged"]["sent_external_id"], "provider-ext-777"
            )
            self.assertEqual(dispatched, ["+14035550101"])
            self.assertEqual(len(router.loadEnvelopes()), 1)

            again = router.approveOutbound(sid, approved_by="wade")
            self.assertEqual(again["status"], "already_sent")
            self.assertEqual(len(dispatched), 1)

    def test_rejectOutbound(self) -> None:
        """Verify rejectOutbound marks REJECTED and prevents later approval."""
        with tempfile.TemporaryDirectory() as tmp:
            router, _ = _makeRouter(Path(tmp).resolve())
            staged = router.stageOutbound(
                "person__dana_lee",
                body="Draft needing revision.",
            )
            sid = staged["stage_id"]
            rejected = router.rejectOutbound(sid, reason="Wrong date")
            self.assertEqual(rejected["status"], "REJECTED")
            self.assertEqual(rejected["reject_reason"], "Wrong date")
            self.assertEqual(len(router.loadEnvelopes()), 0)

            with self.assertRaises(ValueError):
                router.approveOutbound(sid)
            with self.assertRaises(ValueError):
                router.rejectOutbound(sid)
            with self.assertRaises(ValueError):
                router.rejectOutbound("stg_unknown")

    def test_envelopesForContact(self) -> None:
        """Verify envelopesForContact filters quarantine and sets timestamps."""
        with tempfile.TemporaryDirectory() as tmp:
            router, _ = _makeRouter(Path(tmp).resolve())
            quar = router.ingestInbound(
                "telegram",
                {"from": "@unknown_user", "text": "Spam", "id": "q-1"},
            )
            self.assertEqual(
                router.envelopesForContact(quar["contact_key"]), []
            )
            router.ingestInbound(
                "wa",
                {
                    "from": "403-555-0101",
                    "text": "Term sheet comments ready.",
                    "id": "wa-42",
                },
            )
            envs = router.envelopesForContact("person__dana_lee")
            self.assertEqual(len(envs), 1)
            self.assertEqual(envs[0]["channel_kind"], "METACOMM_MSG")
            self.assertGreater(envs[0]["timestamp"], 1700000000.0)

    def test_refreshTranscript(self) -> None:
        """Verify refreshTranscript skips empty/quarantine and writes nodes."""
        with tempfile.TemporaryDirectory() as tmp:
            router, _ = _makeRouter(Path(tmp).resolve())
            self.assertIsNone(router.refreshTranscript("person__dana_lee"))
            quar = router.ingestInbound(
                "telegram",
                {"from": "@unknown_user", "text": "Spam", "id": "q-1"},
            )
            self.assertIsNone(router.refreshTranscript(quar["contact_key"]))

            router.ingestInbound(
                "wa",
                {
                    "from": "403-555-0101",
                    "text": "Term sheet comments ready.",
                    "id": "wa-42",
                },
            )
            receipt = router.refreshTranscript("person__dana_lee")
            assert receipt is not None
            tx_txt = receipt["transcript_path"].read_text(encoding="utf-8")
            self.assertTrue(
                "METACOMM_MSG" in tx_txt
                and "Term sheet comments ready." in tx_txt,
                f"Missing METACOMM_MSG node in {len(tx_txt)}B "
                f"(head={tx_txt[:120]!r})",
            )


if __name__ == "__main__":
    unittest.main()
