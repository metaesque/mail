"""Unit tests for mxy.mail.core.StateStore persistence, migration, and logs."""

import io
import json
from pathlib import Path
import tempfile
from unittest import mock
import unittest

from mxy.mail import core  # Paths, ProjectConfig, StateStore


class TestStateStore(unittest.TestCase):
    """Verify UID cache, slim thread state, hcip migration, and call notes."""

    def _makeStore(
        self, root: Path, slug: str = "demo"
    ) -> tuple[core.Paths, core.StateStore]:
        """Construct core.Paths and core.StateStore inside temp workspace."""
        paths = core.Paths(projects_root=root, domain_project=slug)
        paths.ensureDirs()
        cfg = core.ProjectConfig.defaultForProject(slug)
        return paths, core.StateStore(paths, config=cfg)

    def test_isOutreach(self) -> None:
        """Verify outreach classification and full_body/delta_body stripping."""
        self.assertTrue(core.StateStore.isOutreach({"mode": "outreach"}))
        self.assertTrue(
            core.StateStore.isOutreach({"rfq_id": "contacts_advisor"})
        )
        self.assertFalse(core.StateStore.isOutreach({"rfq_id": "01_CHP"}))

        slim = core.StateStore.stripHeavyFields(
            {
                "message_id": "<m1@hq.example.com>",
                "full_body": "heavy",
                "delta_body": "delta",
                "attachments": [
                    {
                        "filename": "quote.pdf",
                        "path": "/tmp/quote.pdf",
                        "extracted_text": "omit",
                    }
                ],
            },
            uid_str="101",
        )
        self.assertEqual(slim["uid"], "101")
        self.assertTrue("full_body" not in slim)
        self.assertTrue("extracted_text" not in slim["attachments"][0])

    def test_initThreadState(self) -> None:
        """Verify thread initialization, offline draft status, and activity."""
        state: dict = {"drafted": {"01_CHP__Finning": "2026-12-01"}}
        rec = {
            "key": "01_CHP__Finning",
            "vendor_name": "Finning Canada",
            "configured_emails": ["rep@finning.com"],
        }
        t_st = core.StateStore.initThreadState(state, rec)
        self.assertEqual(t_st["status"], "NOT_SENT")
        self.assertEqual(
            core.StateStore.offlineStatus(state, "01_CHP__Finning", t_st),
            "DRAFT_STAGED",
        )
        self.assertFalse(core.StateStore.isThreadActive(t_st))
        t_st["delivered_emails"] = ["rep@finning.com"]
        self.assertTrue(core.StateStore.isThreadActive(t_st))

    def test_loadState(self) -> None:
        """Verify legacy hcip state migration and embedded body slimming."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths, store = self._makeStore(root, slug="hcip")
            paths.legacyStatePath.write_text(
                json.dumps(
                    {
                        "all_mail_uidvalidity": "777",
                        "all_mail_uid_cache": {"9": {"delta_body": "cached"}},
                        "threads": {
                            "01_CHP__Finning": {
                                "messages": {
                                    "<m1>": {
                                        "message_id": "<m1>",
                                        "full_body": "strip me",
                                    }
                                }
                            }
                        },
                    }
                ),
                encoding="utf-8",
            )
            with mock.patch("sys.stdout", io.StringIO()):
                st = store.loadState()
            self.assertTrue(paths.stateSavePath.is_file())
            slim_m1 = st["threads"]["01_CHP__Finning"]["messages"]["<m1>"]
            self.assertTrue("full_body" not in slim_m1)
            uc = store.loadUidCache()
            self.assertEqual(uc["all_mail_uidvalidity"], "777")
            self.assertTrue("9" in uc["uids"])

    def test_loadSummaries(self) -> None:
        """Verify default quote, summary, and contact ledger persistence."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            _, store = self._makeStore(root, slug="demo")
            self.assertEqual(store.loadQuotes()["quotes"], {})
            saved_p = store.saveSummaries(
                {"summaries": {}}, now_str="2026-12-07"
            )
            self.assertTrue(saved_p.is_file())
            loaded_sum = store.loadSummaries()
            self.assertEqual(loaded_sum["last_updated"], "2026-12-07")
            self.assertEqual(loaded_sum["summaries"], {})
            self.assertTrue("entries" in store.loadContacts())

    def test_logNote(self) -> None:
        """Verify logNote writes timestamped call logs read by loadVendorLogs."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths, store = self._makeStore(root, slug="demo")
            recs = [
                {
                    "key": "01_CHP__Finning",
                    "rfq_id": "01_CHP",
                    "vendor_slug": "Finning",
                    "vendor_name": "Finning Canada",
                    "configured_emails": ["rep@finning.com"],
                }
            ]
            with mock.patch("sys.stdout", io.StringIO()):
                out_p = store.logNote(
                    recs, "Finning", notes="Spoke with Alberta estimator."
                )
            self.assertTrue(out_p.is_file())
            logs = core.StateStore.loadVendorLogs(
                paths.vendorThreadsDir / "01_CHP__Finning"
            )
            self.assertEqual(len(logs), 1)
            log_txt = logs[0]["text"]
            self.assertTrue(
                "Alberta estimator" in log_txt,
                f"Missing note text in {len(log_txt)}B (head={log_txt[ : 120]!r})",
            )

    def test_migrateTranscripts(self) -> None:
        """Verify offline SHA-256 transcript migration and legacy cleanup."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths, store = self._makeStore(root, slug="hcip")
            recs = [
                {
                    "key": "01_CHP__Finning",
                    "rfq_id": "01_CHP",
                    "vendor_name": "Finning Canada",
                    "configured_emails": ["rep@finning.com"],
                    "to": "rep@finning.com",
                },
                {
                    "key": "02_BESS__Tesla",
                    "rfq_id": "02_BESS",
                    "vendor_name": "Tesla Megapack",
                    "configured_emails": ["bess@tesla.test"],
                    "to": "bess@tesla.test",
                },
                {
                    "key": "03_IDLE__Empty",
                    "rfq_id": "03_IDLE",
                    "vendor_name": "Idle Corp",
                    "configured_emails": ["idle@test.ca"],
                    "to": "idle@test.ca",
                },
            ]
            state: dict = {"threads": {}}
            t1 = core.StateStore.initThreadState(state, recs[0])
            t1["gm_thrids"] = ["8801"]
            t1["messages"] = {
                "<m1@finning.com>": {
                    "uid": "101",
                    "message_id": "<m1@finning.com>",
                    "direction": "VENDOR_INBOUND",
                    "from": "rep@finning.com",
                    "to": "wade@hq.example.com",
                    "subject": "Re: Gas CHP",
                    "date": "2026-12-07 09:00",
                    "timestamp": 200.0,
                }
            }
            uid_cache = {
                "uids": {
                    "101": {
                        "message_id": "<m1@finning.com>",
                        "direction": "VENDOR_INBOUND",
                        "delta_body": "Quoted 960,000 USD FOB Alberta.",
                        "full_body": "Quoted 960,000 USD FOB Alberta.",
                        "attachments": [
                            {
                                "filename": "finning_bom.txt",
                                "extracted_text": "2MW Genset line items",
                            }
                        ],
                    }
                }
            }
            leg1 = paths.threadPath("01_CHP__Finning")
            leg1.parent.mkdir(parents=True, exist_ok=True)
            leg1.write_text("# Old Finning Thread\n", encoding="utf-8")

            leg2 = paths.threadPath("02_BESS__Tesla")
            leg2.parent.mkdir(parents=True, exist_ok=True)
            leg2.write_text("# Legacy BESS Snapshot 1.4M\n", encoding="utf-8")

            dry = store.migrateTranscripts(
                recs, uid_cache=uid_cache, state=state, dry_run=True
            )
            self.assertEqual(dry["migrated_count"], 2)
            self.assertEqual(dry["skipped_count"], 1)
            self.assertFalse(paths.transcriptPath("01_CHP__Finning").exists())
            self.assertTrue(leg1.is_file())

            live = store.migrate_transcripts(
                recs, uid_cache=uid_cache, state=state, symlink_legacy=False
            )
            self.assertEqual(live["migrated_count"], 2)
            self.assertEqual(live["legacy_removed_count"], 2)
            self.assertFalse(leg1.exists())
            self.assertFalse(leg2.exists())

            tx1 = paths.transcriptPath("01_CHP__Finning").read_text("utf-8")
            self.assertTrue(
                "Quoted 960,000 USD FOB Alberta." in tx1,
                f"Missing hydrated email body in {len(tx1)}B",
            )
            self.assertTrue(
                (
                    paths.attachmentsDir("01_CHP__Finning")
                    / "_finning_bom.txt.md"
                ).is_file()
            )
            tx2 = paths.transcriptPath("02_BESS__Tesla").read_text("utf-8")
            self.assertTrue(
                "Legacy BESS Snapshot 1.4M" in tx2,
                f"Missing legacy thread snapshot in {len(tx2)}B",
            )

            sym = store.migrateTranscripts(
                [recs[0]],
                uid_cache=uid_cache,
                state=state,
                symlink_legacy=True,
            )
            self.assertEqual(sym["legacy_symlinked_count"], 1)
            self.assertTrue(leg1.is_symlink())


if __name__ == "__main__":
    unittest.main()
