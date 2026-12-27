"""Unit tests for mxy.mail.catalog.ContactUpserter."""

import inspect
import json
from pathlib import Path
import tempfile
import unittest

from mxy.mail import catalog  # ContactUpserter
from mxy.mail import core  # Paths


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
                    "report_title": "Demo Campaign",
                    "sender_name": "Alex Sender",
                    "sender_email": "alex@example.com",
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


class TestContactUpserter(unittest.TestCase):
    """Verify sharded contact upserts, call notes, and ledger summaries."""

    def _assertHas(self, needle: str, buf: str) -> None:
        """Assert needle appears in buf with bounded head preview diagnostics."""
        self.assertTrue(
            needle in buf,
            f"Missing {needle!r} in {len(buf)}B (head={buf[:120]!r})",
        )

    def test_saveJsonAtomic(self) -> None:
        """Verify atomic JSON writes persist cleanly without leftover .tmp."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            out_path = root / "nested" / "sample.json"
            catalog.ContactUpserter.saveJsonAtomic(out_path, {"ok": True})
            self.assertTrue(out_path.is_file())
            self.assertFalse((root / "nested" / "sample.json.tmp").exists())
            self.assertEqual(
                json.loads(out_path.read_text(encoding="utf-8")),
                {"ok": True},
            )

    def test_appendNote(self) -> None:
        """Verify appendNote creates sequential files on timestamp collision."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            upserter = catalog.ContactUpserter(_makePaths(root))
            first = upserter.appendNote("person__dana_lee", "First call note")
            second = upserter.appendNote("person__dana_lee", "Second call note")
            self.assertTrue(first.is_file())
            self.assertTrue(second.is_file())
            self.assertNotEqual(first, second)
            self.assertEqual(
                first.read_text(encoding="utf-8"), "First call note\n"
            )
            self.assertEqual(
                second.read_text(encoding="utf-8"), "Second call note\n"
            )

    def test_upsertContact(self) -> None:
        """Verify contact creation, phone/email merge, and shard promotion."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = _makePaths(root)
            upserter = catalog.ContactUpserter(paths)

            created = upserter.upsertContact(
                category="advisor",
                name="Dana Lee",
                org="Prairie Advisory",
                emails=["dana@example.com"],
                phones="403-555-0101",
                person_id="P-101",
                note="Initial intro call",
            )
            self.assertEqual(created["action"], "created")
            self.assertEqual(created["key"], "person__dana_lee")
            self.assertIsNotNone(created["note_path"])
            self.assertTrue(paths.shardPath("advisor").is_file())

            updated = upserter.upsertContact(
                category="advisor",
                name="Dana Lee",
                emails="dana@example.com, dlee@advisory.ca",
                phones="403-555-0101 / 403-555-0199",
                opsec_tier=1,
                nda_signed=True,
                extra_cc=["ops@example.com"],
                extra_domains=["advisory.ca"],
            )
            self.assertEqual(updated["action"], "updated")
            rec = updated["contact"]
            self.assertEqual(
                rec["emails"], ["dana@example.com", "dlee@advisory.ca"]
            )
            self.assertEqual(rec["phones"], "403-555-0101 / 403-555-0199")
            self.assertEqual(rec["opsec_tier"], 1)
            self.assertTrue(rec["nda_signed"])

            moved = upserter.upsertContact(
                category="investor",
                name="Dana Lee",
                person_id="p-101",
            )
            self.assertEqual(moved["action"], "moved")
            self.assertEqual(moved["moved_from"], "advisor")
            self.assertTrue("advisor" in moved["contact"]["roles"])
            self.assertFalse(paths.shardPath("advisor").exists())
            self.assertTrue(paths.shardPath("investor").is_file())

    def test_applyUpserts(self) -> None:
        """Verify batch contacts_to_upsert normalization and error guards."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            upserter = catalog.ContactUpserter(_makePaths(root))
            batch = upserter.applyUpserts(
                [
                    {
                        "category": "community",
                        "name": "Sam Patel",
                        "organization": "Civic Group",
                        "email": "sam@civic.org",
                        "phone": "587-555-0122",
                        "opsec_tier": 2,
                        "initial_body": "Hello Sam,",
                    }
                ]
            )
            self.assertEqual(len(batch), 1)
            self.assertEqual(batch[0]["key"], "person__sam_patel")
            self.assertEqual(
                batch[0]["contact"]["initial_markdown"], "Hello Sam,"
            )

            with self.assertRaises(ValueError):
                upserter.applyUpserts([{"name": "No Category"}])
            with self.assertRaises(ValueError):
                upserter.applyUpserts([{"category": "advisor"}])

    def test_loadLedger(self) -> None:
        """Verify loadLedger returns empty schema when missing or corrupt."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = _makePaths(root)
            upserter = catalog.ContactUpserter(paths)
            self.assertEqual(
                upserter.loadLedger(),
                {"entries": {}, "last_updated": None},
            )
            paths.contacts_ledger_path.parent.mkdir(parents=True, exist_ok=True)
            paths.contacts_ledger_path.write_text("{bad json", encoding="utf-8")
            self.assertEqual(
                upserter.loadLedger(),
                {"entries": {}, "last_updated": None},
            )

    def test_mergeFacts(self) -> None:
        """Verify mergeFacts deduplicates fact bullets and updates next_steps."""
        ledger = {"entries": {}, "last_updated": None}
        count = catalog.ContactUpserter.mergeFacts(
            ledger,
            [
                {
                    "rfq_key": "person__dana_lee",
                    "person_id": "P-101",
                    "facts": ["Confirmed Q1 availability", "Prefers email"],
                    "next_steps": "Send technical brief",
                },
                {
                    "key": "person__dana_lee",
                    "facts": ["Prefers email", "Reviewed NDA"],
                },
            ],
        )
        self.assertEqual(count, 2)
        slot = ledger["entries"]["person__dana_lee"]
        self.assertEqual(slot["person_id"], "P-101")
        self.assertEqual(
            slot["facts"],
            ["Confirmed Q1 availability", "Prefers email", "Reviewed NDA"],
        )
        self.assertEqual(slot["next_steps"], "Send technical brief")
        with self.assertRaises(ValueError):
            catalog.ContactUpserter.mergeFacts(ledger, [{"facts": ["No key"]}])

    def test_saveLedger(self) -> None:
        """Verify saveLedger persists JSON and renders CONTACTS_SUMMARY.md."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = _makePaths(root)
            upserter = catalog.ContactUpserter(paths)
            ledger = upserter.loadLedger()
            upserter.mergeFacts(
                ledger,
                [
                    {
                        "rfq_key": "person__dana_lee",
                        "person_id": "P-101",
                        "facts": ["Signed mutual NDA"],
                        "next_steps": "Schedule site tour",
                    }
                ],
            )
            records = [
                {
                    "key": "person__dana_lee",
                    "vendor_name": "Dana Lee",
                    "is_contact_shard": True,
                    "primary_category": "advisor",
                    "roles": ["investor"],
                    "opsec_tier": 1,
                    "nda_signed": True,
                    "to": "dana@example.com",
                    "phones": "403-555-0101",
                    "opsec_note": "Cleared for Tier-1 docs",
                }
            ]
            summary_p = upserter.saveLedger(
                ledger,
                records,
                state={"threads": {}, "drafted": {"person__dana_lee": True}},
            )
            self.assertTrue(paths.contacts_ledger_path.is_file())
            self.assertTrue(summary_p.is_file())
            md_text = summary_p.read_text(encoding="utf-8")
            self._assertHas("person__dana_lee", md_text)
            self._assertHas("DRAFT_STAGED", md_text)
            self._assertHas("Signed mutual NDA", md_text)
            self._assertHas("Schedule site tour", md_text)


if __name__ == "__main__":
    unittest.main()
