"""Unit tests for mxy.mail.catalog.ProfileCatalog."""

import inspect
import json
from pathlib import Path
import tempfile
import unittest

from mxy.mail import catalog  # ProfileCatalog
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
                    "report_title": "Demo Initiative",
                    "subject_prefix": "[DEMO RFQ]",
                    "gmail_user": "alex@example.com",
                    "signature_exact_matches": ["Alex Sender"],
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


class TestProfileCatalog(unittest.TestCase):
    """Verify campaign profile loading, dossier hooks, and OPSEC gates."""

    def _assertHas(self, needle: str, buf: str) -> None:
        """Assert needle appears in buf with bounded head preview diagnostics."""
        self.assertTrue(
            needle in buf,
            f"Missing {needle!r} in {len(buf)}B (head={buf[:120]!r})",
        )

    def test_builtinProfiles(self) -> None:
        """Verify built-in profile IDs and Story Weaver defaults."""
        builtins = catalog.ProfileCatalog.builtinProfiles()
        self.assertEqual(
            set(builtins.keys()),
            set(catalog.ProfileCatalog.BUILTIN_PROFILE_IDS),
        )
        self.assertTrue(builtins["vendor_rfq"]["require_subject"])
        self.assertFalse(builtins["vendor_rfq"]["supports_story_weaver"])
        self.assertTrue(builtins["investor_outreach"]["supports_story_weaver"])

    def test_saveProfile(self) -> None:
        """Verify custom profile persistence, slug normalization, and lookup."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            prof_cat = catalog.ProfileCatalog(_makePaths(root))
            saved = prof_cat.saveProfile(
                "sponsor-outreach",
                {
                    "title": "Community Sponsor Pitch",
                    "default_category": "community",
                    "preferred_channels": ["Email", "WhatsApp"],
                    "require_subject": True,
                    "subject_template": "{project_title}: {topic}",
                    "body_template": "Hi {greeting},\n\n{opening_line}",
                    "forbidden_terms": ["confidential_gpu"],
                },
            )
            self.assertEqual(saved, prof_cat.profilesPath)
            self.assertTrue(saved.is_file())

            loaded = prof_cat.loadProfiles()
            self.assertTrue("sponsor_outreach" in loaded)
            fetched = prof_cat.getProfile("sponsor-outreach")
            self.assertEqual(fetched["id"], "sponsor_outreach")
            self.assertEqual(
                fetched["preferred_channels"], ["email", "whatsapp"]
            )
            self.assertEqual(fetched["forbidden_terms"], ["confidential_gpu"])

            with self.assertRaises(ValueError):
                prof_cat.getProfile("nonexistent_profile")
            with self.assertRaises(ValueError):
                prof_cat.saveProfile("../escape", {"title": "Bad"})

    def test_resolveHooks(self) -> None:
        """Verify dossier context hooks resolve in bounds and reject escapes."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = _makePaths(root)
            prof_cat = catalog.ProfileCatalog(paths)

            proj_doc = root / "demo" / "docs" / "brief.md"
            proj_doc.parent.mkdir(parents=True, exist_ok=True)
            proj_doc.write_text("Project dossier summary.", encoding="utf-8")

            ws_doc = root / "qs" / "stories" / "dana.md"
            ws_doc.parent.mkdir(parents=True, exist_ok=True)
            ws_doc.write_text("Shared story notes.", encoding="utf-8")

            hooks = prof_cat.resolveHooks(
                ["docs/brief.md", "qs/stories/dana.md", "docs/missing.md"]
            )
            self.assertEqual(len(hooks), 3)
            self.assertTrue(hooks[0]["exists"])
            self.assertEqual(hooks[0]["excerpt"], "Project dossier summary.")
            self.assertTrue(hooks[1]["exists"])
            self.assertEqual(hooks[1]["excerpt"], "Shared story notes.")
            self.assertFalse(hooks[2]["exists"])
            self.assertEqual(hooks[2]["excerpt"], "")

            with self.assertRaises(ValueError):
                prof_cat.resolveHooks(["../../outside_secret.txt"])

    def test_validateOutbound(self) -> None:
        """Verify subject requirements and strictest-union OPSEC enforcement."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            prof_cat = catalog.ProfileCatalog(_makePaths(root))
            prof_cat.saveProfile(
                "strict_pitch",
                {
                    "title": "Strict Pitch",
                    "require_subject": True,
                    "forbidden_terms": ["secret_codename"],
                },
            )
            contact = {
                "key": "person__dana_lee",
                "name": "Dana Lee",
                "primary_category": "community",
                "forbidden_outbound_substrings": ["private_cluster"],
            }

            clean = prof_cat.validateOutbound(
                "strict_pitch",
                contact,
                subject="Community Update",
                body="Looking forward to connecting next Tuesday.",
            )
            self.assertEqual(clean["profile_id"], "strict_pitch")
            self.assertTrue("secret_codename" in clean["forbidden_checked"])
            self.assertTrue("private_cluster" in clean["forbidden_checked"])

            with self.assertRaises(ValueError):
                prof_cat.validateOutbound(
                    "strict_pitch", contact, subject="", body="Valid body"
                )
            with self.assertRaises(ValueError):
                prof_cat.validateOutbound(
                    "strict_pitch", contact, subject="Subj", body="   "
                )
            with self.assertRaises(ValueError):
                prof_cat.validateOutbound(
                    "strict_pitch",
                    contact,
                    subject="Update",
                    body="Mentions SECRET_CODENAME in prose.",
                )
            with self.assertRaises(ValueError):
                prof_cat.validateOutbound(
                    "strict_pitch",
                    contact,
                    subject="Update",
                    body="Mentions private_cluster details.",
                )

    def test_renderDraft(self) -> None:
        """Verify draft variable substitution, missing vars, and hook gating."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            prof_cat = catalog.ProfileCatalog(_makePaths(root))
            note_file = root / "demo" / "docs" / "story.md"
            note_file.parent.mkdir(parents=True, exist_ok=True)
            note_file.write_text("Met at regional summit.", encoding="utf-8")

            contact = {
                "key": "person__dana_lee",
                "name": "Dana Lee",
                "primary_category": "investor",
                "nda_signed": True,
                "dossier_files": ["docs/story.md"],
            }
            rendered = prof_cat.renderDraft(
                "investor_outreach",
                contact,
                variables={"thesis_summary": "Phase 1 agrivoltaic microgrid."},
            )
            self._assertHas("Dana Lee", rendered["subject"])
            self._assertHas("Phase 1 agrivoltaic microgrid.", rendered["body"])
            self._assertHas("Alex Sender", rendered["body"])
            self.assertEqual(len(rendered["context_hooks"]), 1)
            self.assertEqual(
                rendered["context_hooks"][0]["excerpt"],
                "Met at regional summit.",
            )

            rfq_draft = prof_cat.renderDraft(
                "vendor_rfq",
                contact,
                variables={"scope_summary": "Switchgear package."},
                extra_hooks=["docs/story.md"],
            )
            self.assertEqual(rfq_draft["context_hooks"], [])

            prof_cat.saveProfile(
                "custom_vars",
                {
                    "title": "Custom Vars",
                    "subject_template": "{topic}",
                    "body_template": "Need {custom_token} today.",
                },
            )
            with self.assertRaises(ValueError):
                prof_cat.renderDraft("custom_vars", contact)


if __name__ == "__main__":
    unittest.main()
