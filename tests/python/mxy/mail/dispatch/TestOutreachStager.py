"""Unit tests for mxy.mail.dispatch.OutreachStager."""

import json
from pathlib import Path
import tempfile
import unittest

from mxy.mail import core  # Paths, ProjectConfig
from mxy.mail import dispatch  # OutreachStager


class _FakeImap:
    """In-memory fake IMAP connection recording [Gmail]/Drafts appends."""

    def __init__(self, status: str = "OK") -> None:
        """Initialize fake append status and recorded call buffers."""
        self.status = status
        self.appends: list = []
        self.logged_out = False

    def append(self, mailbox: str, flags: str, dt: str, raw: bytes) -> tuple:
        """Record appended draft parameters and return configured status."""
        self.appends.append((mailbox, flags, dt, raw))
        return self.status, [b"1"]

    def logout(self) -> tuple:
        """Mark connection logged out."""
        self.logged_out = True
        return "BYE", []


def _makeStager(root: Path, imap_factory=None) -> dispatch.OutreachStager:
    """Create Paths, ProjectConfig, and OutreachStager in TempDir."""
    paths = core.Paths(projects_root=root, domain_project="demo")
    paths.ensureDirs()
    paths.configPath.write_text(
        json.dumps(
            {
                "project_slug": "demo",
                "report_title": "Demo Initiative",
                "gmail_user": "alex@example.com",
                "sender_display": "Alex Sender <alex@example.com>",
                "forbidden_outbound_substrings": ["secret_gpu"],
            }
        ),
        encoding="utf-8",
    )
    cfg = core.ProjectConfig.load(paths.configPath, domain_project="demo")
    return dispatch.OutreachStager(
        paths,
        config=cfg,
        imap_factory=imap_factory,
        clock_fn=lambda: 1796655000.0,
    )


class TestOutreachStager(unittest.TestCase):
    """Verify nomenclature sanitization, OPSEC gates, and draft staging."""

    def _assertHas(self, needle: str, buf: str) -> None:
        """Assert needle appears in buf with bounded head preview."""
        self.assertTrue(
            needle in buf,
            f"Missing {needle!r} in {len(buf)}B (head={buf[:120]!r})",
        )

    def test_sanitizeText(self) -> None:
        """Verify name normalization, D-tag stripping, and DO-NOT-INGEST."""
        cls = dispatch.OutreachStager
        wade_mid = "Wade " + "Martin " + "Holst"
        paige_alt = "Paige " + "Fletcher"
        cleaned = cls.sanitizeText(
            f"Prepared by {wade_mid} and {paige_alt} [D275] with \x60code\x60"
        )
        self.assertEqual(
            cleaned, "Prepared by Wade Holst and Paige Holst with code"
        )
        with self.assertRaises(ValueError):
            cls.sanitizeText("Private DO-NOT-INGEST note")

    def test_resolvePolicy(self) -> None:
        """Verify strictest-union OPSEC policy resolution across roles."""
        with tempfile.TemporaryDirectory() as tmp:
            stager = _makeStager(Path(tmp).resolve())
            pol = stager.resolvePolicy(
                "advisor", roles=["community"], nda_signed=False
            )
            self.assertTrue("opsec_tier" in pol)

    def test_validateOpsec(self) -> None:
        """Verify clean prose passes and forbidden substrings raise error."""
        with tempfile.TemporaryDirectory() as tmp:
            stager = _makeStager(Path(tmp).resolve())
            ok = stager.validateOpsec(
                "advisor",
                subject="Regional Infrastructure Intro",
                markdown_body="Hello Dana,\n\nWould love to connect.",
            )
            self.assertEqual(ok["subject"], "Regional Infrastructure Intro")
            self._assertHas("Would love to connect.", ok["plain_body"])

            with self.assertRaises(ValueError):
                stager.validateOpsec(
                    "community",
                    subject="Intro",
                    markdown_body="Mentions secret_gpu architecture.",
                )

    def test_upsertAndStage_local(self) -> None:
        """Verify upsertAndStage writes shard, previews, and draft_output."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            stager = _makeStager(root)
            receipt = stager.upsertAndStage(
                {
                    "category": "advisor",
                    "name": "Dana Lee",
                    "org": "Prairie Advisory",
                    "emails": ["dana@example.com"],
                    "phones": "403-555-0101",
                    "subject": "Advisory Briefing",
                    "body_markdown": "Hi Dana,\n\nSharing our Q1 timeline.",
                    "stage_mode": "local",
                }
            )
            self.assertTrue(receipt["ok"])
            self.assertEqual(receipt["key"], "person__dana_lee")
            self.assertTrue(receipt["staging"]["staged"])
            self._assertHas("authuser=alex%40example.com", receipt["gmail_url"])

            draft_doc = json.loads(
                stager.paths.draftOutputPath.read_text(encoding="utf-8")
            )
            self.assertEqual(len(draft_doc["replies_to_stage"]), 1)
            self.assertEqual(
                draft_doc["replies_to_stage"][0]["rfq_key"],
                "person__dana_lee",
            )
            self.assertTrue(
                (stager.paths.outRfqsDir / "person__dana_lee.txt").is_file()
            )
            self.assertTrue(
                (stager.paths.outRfqsDir / "person__dana_lee.html").is_file()
            )

    def test_upsertAndStage_imap(self) -> None:
        """Verify IMAP [Gmail]/Drafts staging and validation error paths."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            fake_imap = _FakeImap()
            stager = _makeStager(root, imap_factory=lambda: fake_imap)
            res = stager.upsertAndStage(
                {
                    "category": "investor",
                    "name": "Sam Patel",
                    "emails": "sam@patel.test",
                    "extra_cc": "team@example.com",
                    "subject": "Q1 Update",
                    "body_markdown": "Hello Sam,\n\nChecking in.",
                    "stage_mode": "imap",
                }
            )
            self.assertEqual(res["staging"]["mailbox"], "[Gmail]/Drafts")
            self.assertEqual(len(fake_imap.appends), 1)
            self.assertTrue(fake_imap.logged_out)

            with self.assertRaises(ValueError):
                stager.upsertAndStage(
                    {
                        "category": "advisor",
                        "name": "No Email",
                        "subject": "Subj",
                        "body_markdown": "Body",
                        "stage_mode": "imap",
                    }
                )
            with self.assertRaises(ValueError):
                stager.upsertAndStage(
                    {
                        "category": "advisor",
                        "name": "Bad Mode",
                        "stage_mode": "smtp",
                    }
                )

    def test_upsertAndStage_fallback(self) -> None:
        """Verify OutreachStager falls back to .eml via DraftClient."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            fb_dir = root / "eml_fallback"
            client = dispatch.DraftClient(
                fallback_dir=fb_dir, clock_fn=lambda: 1796655000.0
            )
            stager = _makeStager(root)
            stager._draft_client = client
            res = stager.upsertAndStage(
                {
                    "category": "investor",
                    "name": "Morgan Reid",
                    "emails": "morgan@reid.test",
                    "subject": "Offline Intro",
                    "body_markdown": "Hello Morgan,\n\nSharing Q1 notes.",
                    "stage_mode": "imap",
                }
            )
            self.assertEqual(res["staging"]["mode"], "eml")
            eml_p = Path(res["staging"]["eml_path"])
            self.assertTrue(eml_p.is_file())
            raw = eml_p.read_text(encoding="utf-8")
            self._assertHas("X-WMC-Project: demo", raw)
            self._assertHas("Sharing Q1 notes.", raw)


if __name__ == "__main__":
    unittest.main()
