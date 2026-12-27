"""Unit tests for mxy.mail.message.TranscriptCompiler YAML, DAG, and watermarks."""

"""Unit tests for mxy.mail.message.TranscriptCompiler YAML, DAG, and watermarks."""

from pathlib import Path
import tempfile
import unittest

from mxy.mail import core  # Paths, ProjectConfig
from mxy.mail import message  # SidecarWriter, TranscriptCompiler


class TestTranscriptCompiler(unittest.TestCase):
    """Verify deterministic YAML frontmatter, 6-kind nodes, and SHA cutover."""

    def _assertHas(self, needle: str, buf: str) -> None:
        """Assert needle appears in buf with bounded head preview diagnostics."""
        self.assertTrue(
            needle in buf,
            f"Missing {needle!r} in {len(buf)}B (head={buf[ : 120]!r})",
        )

    def _assertLacks(self, needle: str, buf: str) -> None:
        """Assert needle is absent from buf with bounded head diagnostics."""
        self.assertTrue(
            needle not in buf,
            f"Unexpected {needle!r} in {len(buf)}B (head={buf[ : 120]!r})",
        )

    @staticmethod
    def _sampleRecord() -> dict:
        """Return sample RFQ record with OPSEC bans and contact metadata."""
        return {
            "key": "01_CHP__Finning",
            "rfq_id": "01_CHP",
            "vendor_name": "Finning Canada",
            "sender_company": "Acme Ag-Energy Corp.",
            "primary_category": "vendor",
            "roles": ["vendor", "expert"],
            "opsec_tier": 1,
            "forbidden_outbound_substrings": ["VERA_RUBIN"],
            "to": "Jane Doe <jane@finning.com>",
            "effective_cc": "ops@hq.example.com",
            "phones": "403-555-0199",
        }

    def test_isBareAck(self) -> None:
        """Verify courtesy acknowledgments are distinguished from facts."""
        cls = message.TranscriptCompiler
        self.assertTrue(cls.isBareAck("Thanks!"))
        self.assertTrue(cls.isBareAck("Got it, thanks!"))
        self.assertTrue(cls.isBareAck("Received, thank you Wade!"))
        self.assertTrue(
            cls.isBareAck("Hi Wade,\nReceived with thanks.\n\nBest,\nJane")
        )
        self.assertFalse(cls.isBareAck("Got it, lead time is 24 weeks."))
        self.assertFalse(
            cls.isBareAck("Budgetary price is 940000 USD with 24-week lead.")
        )

    def test_isSubstantive(self) -> None:
        """Verify bounce, OOO, and bare-ack exclusion from watermarks."""
        cls = message.TranscriptCompiler
        self.assertFalse(
            cls.isSubstantive({"kind": "DSN_BOUNCE", "body": "550 unknown"})
        )
        self.assertFalse(
            cls.isSubstantive(
                {"kind": "EMAIL_INBOUND", "is_ooo": True, "body": "Out of office"}
            )
        )
        self.assertFalse(
            cls.isSubstantive(
                {"kind": "EMAIL_INBOUND", "body": "Got it, thanks!", "attachments": []}
            )
        )
        self.assertTrue(
            cls.isSubstantive(
                {
                    "kind": "EMAIL_INBOUND",
                    "body": "Got it, price is 940000 USD.",
                    "attachments": [],
                }
            )
        )
        self.assertTrue(
            cls.isSubstantive(
                {
                    "kind": "EMAIL_INBOUND",
                    "body": "Thanks!",
                    "attachments": [{"filename": "quote.pdf"}],
                }
            )
        )
        self.assertTrue(
            cls.isSubstantive({"kind": "CALL_LOG", "body": "Confirmed 2MW spec"})
        )

    def test_compileRecord(self) -> None:
        """Verify YAML frontmatter, all 6 node kinds, inline quote, and AudioX."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = core.Paths(projects_root=root, domain_project="hcip")
            cfg = core.ProjectConfig.fromDict(
                {
                    "project_slug": "hcip",
                    "gmail_user": "wade@hq.example.com",
                    "sender_display": "Wade Holst <wade@hq.example.com>",
                    "forbidden_outbound_substrings": ["GLOBAL_BAN"],
                },
                domain_project="hcip",
            )
            compiler = message.TranscriptCompiler(paths, config=cfg)
            self.assertIsInstance(compiler.sidecars, message.SidecarWriter)
            rec = self._sampleRecord()
            inline_full = (
                "Please see answers inline below.\n\n"
                "> Item 1 - 2MW CHP\n"
                "Quoted at 940000 USD."
            )
            emails = [
                {
                    "message_id": "<m1@hq.example.com>",
                    "direction": "WADE_OUTBOUND",
                    "gm_thrid": "18c002",
                    "timestamp": 100.0,
                    "date": "2026-12-07 08:00",
                    "from": "Wade Holst <wade@hq.example.com>",
                    "to": "Jane Doe <jane@finning.com>",
                    "subject": "RFQ - Gas CHP",
                    "delta_body": "Initial RFQ scope.",
                    "full_body": "Initial RFQ scope.",
                },
                {
                    "message_id": "<dsn@googlemail.com>",
                    "direction": "BOUNCE_DSN",
                    "in_reply_to": "<m1@hq.example.com>",
                    "gm_thrid": "18c001",
                    "timestamp": 120.0,
                    "date": "2026-12-07 08:02",
                    "from": "mailer-daemon@googlemail.com",
                    "to": "wade@hq.example.com",
                    "subject": "Delivery Status Notification",
                    "bounced_emails": ["dead@finning.com"],
                    "delta_body": "550 user unknown",
                },
                {
                    "message_id": "<m2@finning.com>",
                    "direction": "VENDOR_INBOUND",
                    "in_reply_to": "<m1@hq.example.com>",
                    "references": "<m1@hq.example.com>",
                    "gm_thrid": "18c002",
                    "timestamp": 200.0,
                    "date": "2026-12-07 09:00",
                    "from": "Jane Doe <jane@finning.com>",
                    "to": "wade@hq.example.com",
                    "subject": "Re: RFQ - Gas CHP",
                    "delta_body": inline_full,
                    "full_body": inline_full,
                    "attachments": [
                        {
                            "filename": "spec.txt",
                            "extracted_text": "Genset datasheet v1",
                        }
                    ],
                },
                {
                    "message_id": "<m3@finning.com>",
                    "direction": "VENDOR_INBOUND",
                    "in_reply_to": "<m2@finning.com>",
                    "gm_thrid": "18c002",
                    "timestamp": 500.0,
                    "date": "2026-12-07 12:00",
                    "from": "Jane Doe <jane@finning.com>",
                    "to": "wade@hq.example.com",
                    "subject": "Re: RFQ - Gas CHP",
                    "delta_body": "Thanks!",
                    "full_body": "Thanks!",
                },
            ]
            calls = [
                {
                    "filename": "log_20261207_093000.md",
                    "timestamp": 250.0,
                    "date": "2026-12-07 09:30",
                    "text": "Estimator confirmed CSA certification.",
                }
            ]
            mc_msgs = [
                {
                    "external_id": "tg-501",
                    "channel": "telegram",
                    "direction": "inbound",
                    "sender_handle": "@jane_finning",
                    "recipient_handle": "@wade_holst",
                    "timestamp": 300.0,
                    "created_at": "2026-12-07 10:00:00Z",
                    "body": "Sent updated heat-rate curve.",
                }
            ]
            ax_mtgs = [
                {
                    "meeting_id": "mtg_finning_01",
                    "timestamp": 400.0,
                    "date": "2026-12-07 11:00",
                    "meeting_dir": str(
                        root / "hcip" / "data" / "audio" / "meetings" / "20261207_finning"
                    ),
                    "summary": "Reviewed exhaust heat exchanger tie-in.",
                }
            ]

            t_state: dict = {"gm_thrids": ["18c002", "18c001"]}
            receipt = compiler.writeTranscript(
                rec,
                t_state=t_state,
                emails=emails,
                call_logs=calls,
                metacomm_msgs=mc_msgs,
                audiox_meetings=ax_mtgs,
                last_synced_at="2026-12-07 12:05:00",
                last_analyzed_node_id="n0003",
            )
            self.assertEqual(receipt["node_count"], 7)
            self.assertEqual(receipt["last_substantive_node_id"], "n0006")
            self.assertEqual(t_state["last_substantive_node_id"], "n0006")

            tx_txt = receipt["transcript_path"].read_text(encoding="utf-8")
            for expected in (
                "schema_version: 1",
                'project_slug: "hcip"',
                'rfq_key: "01_CHP__Finning"',
                'last_substantive_node_id: "n0006"',
                'last_analyzed_node_id: "n0003"',
                'person_slug: "person__jane_doe"',
                'person_slug: "person__wade_holst"',
                "EMAIL_OUTBOUND",
                "DSN_BOUNCE",
                "EMAIL_INBOUND",
                "CALL_LOG",
                "METACOMM_MSG",
                "AUDIOX_MEETING",
                "Raw-Body-SHA256:",
                "### Quoted Inline Context",
                "> Item 1 - 2MW CHP",
                "hcip/data/audio/meetings/20261207_finning/transcript.md",
                "attachments/_spec.txt.md",
            ):
                self._assertHas(expected, tx_txt)
            self._assertLacks('last_substantive_node_id: "n0007"', tx_txt)

    def test_writeTranscript_symlink(self) -> None:
        """Verify legacy thread.md removal vs symlink after SHA-256 check."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = core.Paths(projects_root=root, domain_project="hcip")
            compiler = message.TranscriptCompiler(paths)
            rec = self._sampleRecord()
            key = rec["key"]

            legacy_p = paths.threadPath(key)
            legacy_p.parent.mkdir(parents=True, exist_ok=True)
            legacy_p.write_text("# Old Thread Log\n", encoding="utf-8")

            r_del = compiler.writeTranscript(
                rec,
                emails=[
                    {
                        "message_id": "<m1@hq.example.com>",
                        "direction": "WADE_OUTBOUND",
                        "timestamp": 100.0,
                        "date": "2026-12-07",
                        "delta_body": "Hello Finning",
                    }
                ],
                symlink_legacy=False,
            )
            self.assertEqual(r_del["legacy_action"], "removed")
            self.assertTrue(paths.transcriptPath(key).is_file())
            self.assertFalse(legacy_p.exists())

            r_sym = compiler.writeTranscript(
                rec,
                emails=[
                    {
                        "message_id": "<m1@hq.example.com>",
                        "direction": "WADE_OUTBOUND",
                        "timestamp": 100.0,
                        "date": "2026-12-07",
                        "delta_body": "Hello Finning",
                    }
                ],
                symlink_legacy=True,
            )
            self.assertEqual(r_sym["legacy_action"], "symlinked")
            self.assertTrue(legacy_p.is_symlink())
            self.assertEqual(
                legacy_p.resolve(), paths.transcriptPath(key).resolve()
            )

    def test_migrateLegacyMd(self) -> None:
        """Verify uncached legacy thread.md wraps losslessly into transcript.md."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = core.Paths(projects_root=root, domain_project="hcip")
            compiler = message.TranscriptCompiler(paths)
            rec = self._sampleRecord()
            legacy_p = paths.threadPath(rec["key"])
            legacy_p.parent.mkdir(parents=True, exist_ok=True)
            legacy_p.write_text(
                "# Legacy Thread\nHistorical quote 910,000 USD.\n",
                encoding="utf-8",
            )
            res = compiler.migrateLegacyMd(
                rec, legacy_p, last_synced_at="2026-12-09 10:00:00"
            )
            self.assertEqual(res["legacy_action"], "removed")
            self.assertFalse(legacy_p.exists())
            migrated = res["transcript_path"].read_text(encoding="utf-8")
            self._assertHas("Historical quote 910,000 USD.", migrated)
            self._assertHas("legacy_thread_snapshot.md", migrated)


if __name__ == "__main__":
    unittest.main()
