"""Unit tests for mxy.mail.catalog.PartyInspector."""

"""Unit tests for mxy.mail.catalog.PartyInspector."""

import inspect
import json
from pathlib import Path
import tempfile
import unittest

from mxy.mail import catalog  # PartyInspector
from mxy.mail import core  # Paths, StateStore

CUR = "\x24"


def _makePaths(root: Path, slug: str = "demo") -> core.Paths:
    """Create isolated workspace Paths rooted inside TemporaryDirectory."""
    rfq_dir = root / slug / "data" / "mail"
    rfq_dir.mkdir(parents=True, exist_ok=True)
    (root / "mail" / "data").mkdir(parents=True, exist_ok=True)
    cfg_path = rfq_dir / "rfq_config.json"
    if not cfg_path.exists():
        cfg_path.write_text(
            json.dumps(
                {
                    "domain_project": slug,
                    "report_title": "Demo Initiative",
                    "subject_prefix": "[DEMO]",
                    "gmail_user": "alex@example.com",
                }
            ),
            encoding="utf-8",
        )
    sig = inspect.signature(core.Paths)
    kwargs = {}
    for name in sig.parameters:
        if name in ("domain_project", "project", "project_slug", "slug"):
            kwargs[name] = slug
        elif name in ("projects_root", "workspace_root"):
            kwargs[name] = root
        elif name in ("rfq_root", "engine_root"):
            kwargs[name] = root / "mail"
    return core.Paths(**kwargs)


def _sampleRecords() -> list:
    """Return sample BOM vendor and outreach records for inspector tests."""
    return [
        {
            "key": "RFQ-01__Acme_Power",
            "rfq_id": "RFQ-01",
            "vendor_slug": "Acme_Power",
            "vendor_name": "Acme Power Systems",
            "primary_category": "vendor",
            "mode": "rfq",
            "to": "sales@acmepower.ca",
            "configured_emails": ["sales@acmepower.ca"],
            "vendor_domains": ["acmepower.ca"],
            "phones": "403-555-0100",
        },
        {
            "key": "RFQ-01__Acme_Power_West",
            "rfq_id": "RFQ-01",
            "vendor_slug": "Acme_Power_West",
            "vendor_name": "Acme Power West",
            "primary_category": "vendor",
            "mode": "rfq",
            "to": "west@acmepower.ca",
            "configured_emails": ["west@acmepower.ca"],
            "vendor_domains": ["acmepower.ca"],
        },
        {
            "key": "person__dana_lee",
            "rfq_id": "advisor",
            "slug": "dana_lee",
            "vendor_name": "Dana Lee",
            "primary_category": "advisor",
            "mode": "outreach",
            "to": "dana@example.com",
            "configured_emails": ["dana@example.com"],
            "opsec_note": "Tier-1 cleared",
        },
    ]


class TestPartyInspector(unittest.TestCase):
    """Verify counterparty directory, single resolution, ack, and detail."""

    def _assertHas(self, needle: str, buf: str) -> None:
        """Assert needle appears in buf with bounded head preview diagnostics."""
        self.assertTrue(
            needle in buf,
            f"Missing {needle!r} in {len(buf)}B (head={buf[:120]!r})",
        )

    def _assertLacks(self, needle: str, buf: str) -> None:
        """Assert needle is absent from buf with bounded head diagnostics."""
        self.assertTrue(
            needle not in buf,
            f"Unexpected {needle!r} in {len(buf)}B (head={buf[:120]!r})",
        )

    def test_formatDirectory(self) -> None:
        """Verify directory output groups records cleanly with zero backticks."""
        empty_txt = catalog.PartyInspector.formatDirectory([], "demo")
        self._assertHas("(none configured)", empty_txt)
        self._assertLacks("\x60", empty_txt)

        dir_txt = catalog.PartyInspector.formatDirectory(
            _sampleRecords(), project_slug="demo"
        )
        self._assertHas("[RFQ-01]", dir_txt)
        self._assertHas("Acme_Power", dir_txt)
        self._assertHas("person__dana_lee", dir_txt)
        self._assertLacks("\x60", dir_txt)

    def test_resolveSingle(self) -> None:
        """Verify single match, exact disambiguation, and failure messages."""
        recs = _sampleRecords()
        cls = catalog.PartyInspector

        hit = cls.resolveSingle(recs, "dana_lee", project_slug="demo")
        self.assertEqual(hit["key"], "person__dana_lee")

        exact = cls.resolveSingle(recs, "Acme_Power", project_slug="demo")
        self.assertEqual(exact["key"], "RFQ-01__Acme_Power")

        with self.assertRaises(ValueError):
            cls.resolveSingle(recs, "", project_slug="demo")
        with self.assertRaises(ValueError):
            cls.resolveSingle(recs, "Nonexistent_Vendor", project_slug="demo")
        with self.assertRaises(ValueError):
            cls.resolveSingle(recs, "Acme_Power.*", project_slug="demo")

    def test_latestTargetId(self) -> None:
        """Verify latestTargetId prioritizes newer call logs or inbound IDs."""
        cls = catalog.PartyInspector
        self.assertEqual(cls.latestTargetId({}, []), "")

        t_st = {
            "messages": {
                "1": {
                    "message_id": "<out1@ex>",
                    "direction": "WADE_OUTBOUND",
                    "timestamp": 100.0,
                },
                "2": {
                    "message_id": "<in1@ex>",
                    "direction": "VENDOR_INBOUND",
                    "timestamp": 200.0,
                },
            }
        }
        self.assertEqual(cls.latestTargetId(t_st, []), "<in1@ex>")

        newer_calls = [
            {"filename": "log_20261207_090000.md", "timestamp": 300.0}
        ]
        self.assertEqual(
            cls.latestTargetId(t_st, newer_calls), "log_20261207_090000.md"
        )

    def test_ackParty(self) -> None:
        """Verify ackParty parks thread COMPLETE_FOR_NOW and unack reopens."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = _makePaths(root)
            store = core.StateStore(paths)
            inspector = catalog.PartyInspector(paths, store)
            rec = _sampleRecords()[0]
            state: dict = {"threads": {}, "drafted": {}}
            t_st = core.StateStore.initThreadState(state, rec)
            t_st["messages"] = {
                "10": {
                    "message_id": "<msg-10@acme>",
                    "direction": "VENDOR_INBOUND",
                    "timestamp": 500.0,
                }
            }

            acked = inspector.ackParty(
                rec,
                state,
                reason="Waiting on revised drawing",
                now_str="2026-12-07 09:00:00",
            )
            self.assertEqual(acked["action"], "acked")
            self.assertEqual(acked["status"], "COMPLETE_FOR_NOW")
            self.assertEqual(acked["acked_target_id"], "<msg-10@acme>")
            self.assertEqual(
                state["threads"][rec["key"]]["acked_reason"],
                "Waiting on revised drawing",
            )

            unacked = inspector.ackParty(rec, state, unack=True)
            self.assertEqual(unacked["action"], "unacked")
            self.assertEqual(
                unacked["status"], "VENDOR_REPLIED_ACTION_NEEDED"
            )
            self.assertTrue(
                "acked_target_id" not in state["threads"][rec["key"]]
            )

    def test_resolveTranscriptPath_fallback(self) -> None:
        """Verify transcript.md preference and legacy thread.md read fallback."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = _makePaths(root)
            store = core.StateStore(paths)
            inspector = catalog.PartyInspector(paths, store)
            rec = _sampleRecords()[0]
            key = rec["key"]

            self.assertEqual(
                inspector.resolveTranscriptPath(key),
                paths.transcriptPath(key),
            )
            self.assertEqual(inspector.readTranscript(key), "")

            leg_p = paths.threadPath(key)
            leg_p.parent.mkdir(parents=True, exist_ok=True)
            leg_p.write_text("# Legacy Thread Body\n", encoding="utf-8")
            self.assertEqual(
                inspector.resolve_transcript_path(key), leg_p
            )
            self._assertHas(
                "Legacy Thread Body", inspector.read_transcript(key)
            )
            leg_detail = inspector.formatDetail(rec, {"threads": {}})
            self._assertHas("thread.md (exists)", leg_detail)

            canon_p = paths.transcriptPath(key)
            canon_p.write_text("---\nschema_version: 1\n---\nCanonical\n", "utf-8")
            self.assertEqual(inspector.resolveTranscriptPath(key), canon_p)
            self._assertHas("Canonical", inspector.readTranscript(key))
            canon_detail = inspector.formatDetail(rec, {"threads": {}})
            self._assertHas("transcript.md (exists)", canon_detail)

    def test_formatDetail_bodies(self) -> None:
        """Verify formatDetail renders quote, dossier, summary, and bodies."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = _makePaths(root)
            store = core.StateStore(paths)
            inspector = catalog.PartyInspector(paths, store)
            rec = _sampleRecords()[2]
            key = rec["key"]

            v_dir = paths.vendorThreadsDir / key
            (v_dir / "calls").mkdir(parents=True, exist_ok=True)
            (v_dir / "thread.md").write_text("# Thread\n", encoding="utf-8")
            (v_dir / "calls" / "log_20261207_080000.md").write_text(
                "Confirmed technical review call.\n", encoding="utf-8"
            )

            state: dict = {"threads": {}, "drafted": {}}
            t_st = core.StateStore.initThreadState(state, rec)
            t_st["gm_thrids"] = ["18c0001"]
            t_st["delivered_emails"] = ["dana@example.com"]
            t_st["attempted_emails"] = ["dana@example.com"]
            t_st["messages"] = {
                "42": {
                    "uid": "42",
                    "message_id": "<m42@example.com>",
                    "direction": "VENDOR_INBOUND",
                    "date": "2026-12-07 08:30",
                    "from": "dana@example.com",
                    "to": "alex@example.com",
                    "subject": "Re: Briefing",
                    "timestamp": 1000.0,
                }
            }
            uid_cache = {
                "uids": {
                    "42": {
                        "message_id": "<m42@example.com>",
                        "delta_body": "Attached is the signed checklist.",
                        "attachments": [
                            {
                                "filename": "checklist.pdf",
                                "extracted_text": "All items verified.",
                            }
                        ],
                    }
                }
            }
            price_raw = f"{CUR}12,500 CAD"
            ledger = {
                "quotes": {
                    key: {
                        "quoted_price_raw": price_raw,
                        "quote_scope": "advisory",
                        "lead_time_weeks": 2,
                        "notes": "Fixed retainer",
                    }
                }
            }
            contacts_ledger = {
                "entries": {
                    key: {
                        "facts": ["Available in January"],
                        "next_steps": "Confirm kickoff date",
                    }
                }
            }
            summaries = {
                "summaries": {
                    key: {
                        "updated_at": "2026-12-07 08:35",
                        "through_message_id": "<m42@example.com>",
                        "incremental_hops": 1,
                        "status_headline": "Checklist received and verified",
                        "confirmed_facts": ["NDA on file"],
                    }
                }
            }

            detail = inspector.formatDetail(
                rec,
                state,
                uid_cache=uid_cache,
                ledger=ledger,
                contacts_ledger=contacts_ledger,
                summaries_payload=summaries,
                include_bodies=True,
            )
            self._assertHas("COUNTERPARTY RECORD: Dana Lee", detail)
            self._assertHas(price_raw, detail)
            self._assertHas("Available in January", detail)
            self._assertHas("Checklist received and verified", detail)
            self._assertHas("Attached is the signed checklist.", detail)
            self._assertHas("All items verified.", detail)
            self._assertHas("Confirmed technical review call.", detail)

    def test_formatDetail_freshness(self) -> None:
        """Verify watermark freshness, 5-file siblings, and Layer-A fallback."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = _makePaths(root)
            store = core.StateStore(paths)
            inspector = catalog.PartyInspector(paths, store)
            rec = _sampleRecords()[0]
            key = rec["key"]

            tx_p = paths.transcriptPath(key)
            tx_p.parent.mkdir(parents=True, exist_ok=True)
            tx_p.write_text(
                "---\n" "schema_version: 1\n" f'rfq_key: "{key}"\n'
                'last_substantive_node_id: "n0006"\n' 'last_analyzed_node_id: "n0003"\n'
                "---\n# Transcript\n", encoding="utf-8"
            )
            paths.summaryPath(key).write_text(
                "---\n"
                f'rfq_key: "{key}"\n'
                'last_analyzed_node_id: "n0003"\n'
                "---\n"
                "# Legacy Layer-A Summary\n"
                "- **layer_a_epoch:** 1\n\n"
                "## 1. Executive Summary\n"
                "* Acme proposed \x602MW\x60 backup power skid.\n\n"
                "[RECORDS_JSONL]\n"
                + json.dumps(
                    { "kind": "QUOTE", "price": f"{CUR}480,000 CAD",
                    "summary": "Turnkey \x602MW\x60 skid", }
                )
                + "\n"
                + json.dumps(
                    {
                        "kind": "FACT",
                        "summary": "CSA Z299 certified",
                    }
                )
                + "\n[/RECORDS_JSONL]\n",
                encoding="utf-8",
            )

            stale_detail = inspector.formatDetail(rec, {"threads": {}})
            self.assertFalse(paths.summaryPath(key).exists())
            self.assertTrue(paths.analysisPath(key).is_file())
            self._assertLacks("\x60", stale_detail)
            self._assertHas(
                "Corpus Freshness  : STALE (last_substantive_node_id=n0006 | "
                "last_analyzed_node_id=n0003 | needs_synthesis=yes)",
                stale_detail,
            )
            self._assertHas(
                "5-File Siblings   : transcript.md=yes, analysis.md=yes, "
                "summary.md=no, details.md=no, conversation.md=no",
                stale_detail,
            )
            self._assertHas(
                "LAYER-A ANALYSIS RECORDS (analysis.md):", stale_detail
            )
            self._assertHas(
                f"Quote: {CUR}480,000 CAD - Turnkey '2MW' skid", stale_detail
            )
            self._assertHas("Fact: CSA Z299 certified", stale_detail)
            self._assertHas(
                "Headline: Acme proposed '2MW' backup power skid.",
                stale_detail,
            )

            paths.analysisPath(key).write_text(
                "---\n"
                f'rfq_key: "{key}"\n'
                'last_analyzed_node_id: "n0006"\n'
                "---\n"
                "## 1. Executive Summary\n"
                "* Updated Layer-A through n0006.\n",
                encoding="utf-8",
            )
            paths.summaryPath(key).write_text(
                "---\n"
                "schema_version: 1\n"
                f'rfq_key: "{key}"\n'
                'through_message_id: "<m6@acmepower.ca>"\n'
                'updated_at: "2026-12-09 15:00:00"\n'
                "incremental_hops: 0\n"
                "---\n\n"
                f"# Executive Summary: {key}\n\n"
                "* **Status Headline:** 5-minute Layer-B brief through n0006\n",
                encoding="utf-8",
            )
            paths.detailsPath(key).write_text("# Details\n", encoding="utf-8")
            paths.conversationPath(key).write_text(
                "# Stitched Dossier\n", encoding="utf-8"
            )

            fresh_detail = inspector.formatDetail(rec, {"threads": {}})
            self._assertLacks("\x60", fresh_detail)
            self._assertHas(
                "Corpus Freshness  : FRESH (last_substantive_node_id=n0006 | "
                "last_analyzed_node_id=n0006 | needs_synthesis=no)",
                fresh_detail,
            )
            self._assertHas(
                "5-File Siblings   : transcript.md=yes, analysis.md=yes, "
                "summary.md=yes, details.md=yes, conversation.md=yes",
                fresh_detail,
            )
            self._assertHas(
                "Headline: 5-minute Layer-B brief through n0006",
                fresh_detail,
            )


if __name__ == "__main__":
    unittest.main()
