"""Unit tests for mxy.mail.dispatch.CallMutator."""

import datetime
import json
from pathlib import Path
import tempfile
import unittest

from mxy.mail import catalog  # ContactUpserter
from mxy.mail import core  # Paths, ProjectConfig
from mxy.mail import dispatch  # CallMutator


def _makeMutator(root: Path) -> dispatch.CallMutator:
    """Create Paths and CallMutator rooted in TemporaryDirectory."""
    paths = core.Paths(projects_root=root, domain_project="demo")
    paths.ensureDirs()
    paths.configPath.write_text(
        json.dumps(
            {
                "project_slug": "demo",
                "report_title": "Demo Energy Corp.",
                "gmail_user": "alex@example.com",
            }
        ),
        encoding="utf-8",
    )
    cfg = core.ProjectConfig.load(paths.configPath, domain_project="demo")
    return dispatch.CallMutator(paths, config=cfg)


class TestCallMutator(unittest.TestCase):
    """Verify atomic email mutations, OPSEC banners, and audiox staging."""

    def _assertHas(self, needle: str, buf: str) -> None:
        """Assert needle appears in buf with bounded head preview."""
        self.assertTrue(
            needle in buf,
            f"Missing {needle!r} in {len(buf)}B (head={buf[:120]!r})",
        )

    def test_saveJsonPretty(self) -> None:
        """Verify atomic pretty JSON persistence removes temp sibling."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            out_p = root / "nested" / "vendors.json"
            dispatch.CallMutator.saveJsonPretty(out_p, [{"rfq_id": "R1"}])
            self.assertTrue(out_p.is_file())
            self.assertFalse(out_p.with_suffix(".json.tmp").exists())
            self.assertEqual(
                json.loads(out_p.read_text(encoding="utf-8")),
                [{"rfq_id": "R1"}],
            )

    def test_opsecBanner(self) -> None:
        """Verify OPSEC banner across compute, ag-energy, and custom notes."""
        with tempfile.TemporaryDirectory() as tmp:
            mut = _makeMutator(Path(tmp).resolve())
            comp_banner = mut.opsecBanner(
                {
                    "sender_company": "Regional Compute Corp.",
                    "forbidden_outbound_substrings": ["greenhouse", "Hays"],
                }
            )
            self._assertHas("NEVER mention the Hamlet of Hays", comp_banner)
            self._assertHas("[Forbidden terms: greenhouse, Hays]", comp_banner)

            ag_banner = mut.opsecBanner(
                {"sender_company": "Acme Ag-Energy Corp."}
            )
            self._assertHas("NEVER mention compute, AI, GPUs", ag_banner)

            custom = mut.opsecBanner({"opsec_note": "Strict Tier-1 NDA"})
            self.assertEqual(custom, "Strict Tier-1 NDA")

    def test_updateEmails(self) -> None:
        """Verify adding and marking bad emails in vendor JSON and shards."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            mut = _makeMutator(root)
            mut.paths.vendorsJsonPath.write_text(
                json.dumps(
                    [
                        {
                            "rfq_id": "01_CHP",
                            "vendors": [
                                {
                                    "vendor_slug": "Acme",
                                    "vendor_name": "Acme Power",
                                    "to_emails": "old@acme.test",
                                }
                            ],
                        }
                    ]
                ),
                encoding="utf-8",
            )
            v_rec = {
                "key": "01_CHP__Acme",
                "rfq_id": "01_CHP",
                "vendor_slug": "Acme",
                "configured_emails": ["old@acme.test"],
            }
            noop = mut.updateEmails(v_rec)
            self.assertIsNone(noop["updated_path"])

            v_res = mut.updateEmails(
                v_rec,
                add_emails=["new@acme.test"],
                mark_bad_emails=["old@acme.test"],
            )
            self.assertEqual(v_res["added"], ["new@acme.test"])
            self.assertEqual(v_res["marked_bad"], ["old@acme.test"])
            self.assertEqual(v_res["active_emails"], ["new@acme.test"])

            upserter = catalog.ContactUpserter(mut.paths, config=mut.config)
            upserter.upsertContact(
                category="advisor",
                name="Dana Lee",
                emails=["stale@dana.test"],
            )
            c_rec = {
                "key": "person__dana_lee",
                "slug": "dana_lee",
                "primary_category": "advisor",
                "is_contact_shard": True,
            }
            c_res = mut.updateEmails(
                c_rec,
                add_emails="dana@fresh.test",
                mark_bad_emails="stale@dana.test",
            )
            self.assertEqual(c_res["active_emails"], ["dana@fresh.test"])
            self.assertEqual(c_res["marked_bad"], ["stale@dana.test"])

    def test_ingestAudio_stage(self) -> None:
        """Verify ingestAudio stages audio, context.md, and sequence folders."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            mut = _makeMutator(root)
            src_audio = root / "recording.m4a"
            src_audio.write_bytes(b"FAKE-M4A-DATA")
            rec = {
                "key": "01_CHP__Acme",
                "rfq_id": "01_CHP",
                "vendor_slug": "Acme_Power",
                "vendor_name": "Acme Power",
                "category_title": "CHP Generators",
                "sender_company": "Acme Ag-Energy Corp.",
                "phones": "403-555-0100",
                "to": "new@acme.test",
                "vendor_items": ["Item 1 - 2MW CHP"],
            }
            day = datetime.date(2026, 12, 7)
            first = mut.ingestAudio(
                rec, src_audio, notes="Confirmed 12-week lead", call_date=day
            )
            self.assertTrue(first["audio_dest"].is_file())
            self.assertTrue(first["context_path"].is_file())
            self.assertTrue(first["call_log_path"].is_file())
            self.assertEqual(
                first["meeting_dir"].name, "20261207-rfq-acme-power"
            )
            ctx = first["context_path"].read_text(encoding="utf-8")
            self._assertHas("Item 1 - 2MW CHP", ctx)
            self._assertHas("Confirmed 12-week lead", ctx)

            second = mut.ingestAudio(
                rec, src_audio, notes="Follow-up call", call_date=day
            )
            self.assertEqual(
                second["meeting_dir"].name, "20261207-rfq-acme-power-2"
            )

    def test_ingestAudio_errors(self) -> None:
        """Verify ingestAudio rejects empty/missing files and bad extensions."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            mut = _makeMutator(root)
            rec = {
                "key": "01_CHP__Acme",
                "rfq_id": "01_CHP",
                "vendor_name": "Acme Power",
            }
            with self.assertRaises(FileNotFoundError):
                mut.ingestAudio(rec, root / "missing.m4a")

            empty_p = root / "empty.m4a"
            empty_p.write_bytes(b"")
            with self.assertRaises(FileNotFoundError):
                mut.ingestAudio(rec, empty_p)

            bad_ext = root / "notes.txt"
            bad_ext.write_text("not audio", encoding="utf-8")
            with self.assertRaises(ValueError):
                mut.ingestAudio(rec, bad_ext)


if __name__ == "__main__":
    unittest.main()
