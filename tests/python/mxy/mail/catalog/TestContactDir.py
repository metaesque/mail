"""Unit tests for mxy.mail.catalog.ContactDir."""

import inspect
import json
from pathlib import Path
import tempfile
import unittest

from mxy.mail import catalog  # ContactDir, ContactUpserter, PackageCatalog
from mxy.mail import core  # Paths, ProjectConfig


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


class TestContactDir(unittest.TestCase):
    """Verify multi-channel handle normalization, collisions, and routing."""

    def test_normalizeChannel(self) -> None:
        """Verify channel alias normalization and invalid channel rejection."""
        cls = catalog.ContactDir
        self.assertEqual(cls.normalizeChannel("mail"), "email")
        self.assertEqual(cls.normalizeChannel("phone"), "sms")
        self.assertEqual(cls.normalizeChannel("wa"), "whatsapp")
        self.assertEqual(cls.normalizeChannel("TG"), "telegram")
        self.assertEqual(cls.normalizeChannel("discord"), "discord")
        with self.assertRaises(ValueError):
            cls.normalizeChannel("fax")

    def test_normalizeHandle(self) -> None:
        """Verify handle normalization across email, E.164, TG, and Discord."""
        cls = catalog.ContactDir
        self.assertEqual(
            cls.normalizeHandle("email", " Dana@Example.COM "),
            "dana@example.com",
        )
        self.assertEqual(
            cls.normalizeHandle("sms", "403-555-0142"),
            "+14035550142",
        )
        self.assertEqual(
            cls.normalizeHandle("whatsapp", "whatsapp:+1 (587) 555-0199"),
            "+15875550199",
        )
        self.assertEqual(
            cls.normalizeHandle("signal", "+44 20 7946 0958"),
            "+442079460958",
        )
        self.assertEqual(
            cls.normalizeHandle("telegram", "@Dana_Lee"),
            "@dana_lee",
        )
        self.assertEqual(
            cls.normalizeHandle("telegram", "-100123456789"),
            "-100123456789",
        )
        self.assertEqual(
            cls.normalizeHandle("discord", "123456789012345678"),
            "123456789012345678",
        )
        self.assertEqual(
            cls.normalizeHandle("discord", "@Dana.Lee"),
            "dana.lee",
        )
        with self.assertRaises(ValueError):
            cls.normalizeHandle("email", "bad-email")
        with self.assertRaises(ValueError):
            cls.normalizeHandle("sms", "12345")
        with self.assertRaises(ValueError):
            cls.normalizeHandle("telegram", "@ab")

    def test_buildDir(self) -> None:
        """Verify buildDir merges shard records, ledger facts, and handles."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = _makePaths(root)
            cfg = core.ProjectConfig.load(
                paths.configPath, domain_project=paths.domain_project
            )
            upserter = catalog.ContactUpserter(paths, config=cfg)
            upserter.upsertContact(
                category="advisor",
                name="Dana Lee",
                org="Prairie Advisory",
                emails=["dana@example.com"],
                phones="403-555-0101",
            )
            ledger = upserter.loadLedger()
            upserter.mergeFacts(
                ledger,
                [
                    {
                        "rfq_key": "person__dana_lee",
                        "person_id": "P-101",
                        "facts": ["Prefers WhatsApp"],
                        "next_steps": "Send briefing",
                    }
                ],
            )
            upserter.saveJsonAtomic(paths.contacts_ledger_path, ledger)

            pkg_cat = catalog.PackageCatalog(config=cfg)
            c_dir = catalog.ContactDir(
                paths, config=cfg, catalog=pkg_cat, upsert_mgr=upserter
            )
            c_dir.upsertHandles(
                "person__dana_lee",
                handles={"whatsapp": "+14035550101", "telegram": "@dana_lee"},
                preferred_channel="wa",
                campaign_profile="personal_catchup",
                dossier_files=["docs/dana.md"],
            )

            directory = c_dir.buildDir()
            entry = directory["person__dana_lee"]
            self.assertEqual(entry["person_id"], "P-101")
            self.assertEqual(entry["preferred_channel"], "whatsapp")
            self.assertEqual(entry["campaign_profile"], "personal_catchup")
            self.assertEqual(entry["facts"], ["Prefers WhatsApp"])
            self.assertEqual(entry["handles"]["email"], ["dana@example.com"])
            self.assertEqual(entry["handles"]["sms"], ["+14035550101"])
            self.assertEqual(entry["handles"]["whatsapp"], ["+14035550101"])
            self.assertEqual(entry["handles"]["telegram"], ["@dana_lee"])

    def test_upsertHandles(self) -> None:
        """Verify upsertHandles rejects duplicate handle on same channel."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            c_dir = catalog.ContactDir(_makePaths(root))
            c_dir.upsertHandles(
                "person__dana_lee",
                handles={"email": "shared@example.com", "sms": "403-555-0101"},
                name="Dana Lee",
                primary_category="advisor",
            )
            with self.assertRaises(ValueError):
                c_dir.upsertHandles(
                    "person__sam_patel",
                    handles={"email": "SHARED@example.com"},
                    name="Sam Patel",
                )
            with self.assertRaises(ValueError):
                c_dir.upsertHandles("", handles={"email": "a@b.com"})

    def test_resolveByHandle(self) -> None:
        """Verify inbound handle resolution returns matching contact or None."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            c_dir = catalog.ContactDir(_makePaths(root))
            c_dir.upsertHandles(
                "person__dana_lee",
                handles={
                    "email": "dana@example.com",
                    "signal": "+14035550101",
                },
                preferred_channel="signal",
                name="Dana Lee",
            )
            hit = c_dir.resolveByHandle("signal", "403-555-0101")
            assert hit is not None
            self.assertEqual(hit["key"], "person__dana_lee")
            self.assertIsNone(
                c_dir.resolveByHandle("email", "unknown@example.com")
            )

    def test_resolveTarget(self) -> None:
        """Verify outbound target routing honors preference and overrides."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            c_dir = catalog.ContactDir(_makePaths(root))
            c_dir.upsertHandles(
                "person__dana_lee",
                handles={
                    "email": "dana@example.com",
                    "signal": "+14035550101",
                },
                preferred_channel="signal",
                name="Dana Lee",
            )
            chan, h_val, entry = c_dir.resolveTarget("person__dana_lee")
            self.assertEqual(chan, "signal")
            self.assertEqual(h_val, "+14035550101")
            self.assertEqual(entry["name"], "Dana Lee")

            e_chan, e_val, _ = c_dir.resolveTarget(
                "person__dana_lee", requested_channel="mail"
            )
            self.assertEqual(e_chan, "email")
            self.assertEqual(e_val, "dana@example.com")

            with self.assertRaises(ValueError):
                c_dir.resolveTarget(
                    "person__dana_lee", requested_channel="telegram"
                )
            with self.assertRaises(ValueError):
                c_dir.resolveTarget("person__missing")


if __name__ == "__main__":
    unittest.main()
