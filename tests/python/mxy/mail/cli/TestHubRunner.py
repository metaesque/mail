"""Unit tests for mxy.mail.cli.HubRunner and PEP 549/562 package exports."""

import importlib.util
import io
import json
from pathlib import Path
import tempfile
from typing import Any, Dict, List, Optional
import unittest
from unittest import mock

from mxy.mail import catalog  # ContactDir, ContactUpserter, PackageCatalog, PartyInspector, ProfileCatalog
from mxy.mail import cli  # CyclePackager, HubRunner, PackageAudit
from mxy.mail import core  # Paths, ProjectConfig, PromptRenderer, StateStore
from mxy.mail import dispatch  # CallMutator, CallWorkflow, DraftRunner, OutboundSender, OutreachStager, ReplyHeaders
from mxy.mail import hub  # Adapter, ChatAdapter, MessageEnvelope, Server, ThreadRouter, WebAdapter
from mxy.mail import message  # DocExtractor, HtmlRenderer, ImapIndexer, SidecarWriter, ThreadSyncer
from mxy.mail import status  # CardRenderer, CockpitExporter, HtmlRenderer, ModelBuilder, Reporter, SummaryStore, WaveExporter


def _seedDemoProject(root: Path) -> core.Paths:
    """Seed a minimal demo project with config, advisor contact, and web dir."""
    paths = core.Paths(projects_root=root, domain_project="demo")
    paths.ensureDirs()
    (root / "mail" / "web").mkdir(parents=True, exist_ok=True)
    paths.configPath.write_text(
        json.dumps(
            {
                "project_slug": "demo",
                "report_title": "Demo Initiative",
                "gmail_user": "alex@example.com",
                "contact_categories": {
                    "advisor": {"mode": "outreach", "opsec_tier": 2}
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
    return paths


class TestHubRunner(unittest.TestCase):
    """Verify HubRunner subcommands, bin entrypoint, and PEP 562 exports."""

    def _assertHas(self, needle: str, buf: str) -> None:
        """Assert needle appears in buf with bounded head preview."""
        self.assertTrue(
            needle in buf,
            f"Missing {needle!r} in {len(buf)}B (head={buf[:120]!r})",
        )

    def test_buildParser(self) -> None:
        """Verify PEP 549/562 subpackage exports and HubRunner parser help."""
        expectations = (
            (core, ("Paths", "ProjectConfig", "StateStore", "PromptRenderer")),
            (
                message,
                (
                    "DocExtractor",
                    "HtmlRenderer",
                    "ImapIndexer",
                    "SidecarWriter",
                    "ThreadSyncer",
                ),
            ),
            (
                catalog,
                (
                    "PackageCatalog",
                    "ContactUpserter",
                    "ProfileCatalog",
                    "ContactDir",
                    "PartyInspector",
                ),
            ),
            (
                status,
                (
                    "CardRenderer",
                    "CockpitExporter",
                    "HtmlRenderer",
                    "ModelBuilder",
                    "Reporter",
                    "SummaryStore",
                    "WaveExporter",
                ),
            ),
            (
                dispatch,
                (
                    "CallMutator",
                    "CallWorkflow",
                    "OutreachStager",
                    "ReplyHeaders",
                    "OutboundSender",
                    "DraftRunner",
                ),
            ),
            (
                hub,
                (
                    "Adapter",
                    "ChatAdapter",
                    "MessageEnvelope",
                    "WebAdapter",
                    "ThreadRouter",
                    "Server",
                ),
            ),
            (cli, ("CyclePackager", "HubRunner", "PackageAudit")),
        )
        for subpkg, names in expectations:
            dir_names = dir(subpkg)
            for cls_name in names:
                self.assertTrue(cls_name in dir_names)
                self.assertIsInstance(getattr(subpkg, cls_name), type)

        help_txt = cli.HubRunner.buildParser().format_help()
        self._assertHas("mail_hub.py", help_txt)
        self._assertHas("stage-reply", help_txt)

    def test_parseArgs(self) -> None:
        """Verify parseArgs rejects missing or subcommand-first invocations."""
        with mock.patch("sys.stderr", io.StringIO()):
            with self.assertRaises(SystemExit) as ctx_empty:
                cli.HubRunner.parseArgs([])
            self.assertEqual(ctx_empty.exception.code, 2)

            with self.assertRaises(SystemExit) as ctx_sub:
                cli.HubRunner.parseArgs(["threads"])
            self.assertEqual(ctx_sub.exception.code, 2)

            with self.assertRaises(SystemExit) as ctx_flag:
                cli.HubRunner.parseArgs(["--projects-root", "/tmp"])
            self.assertEqual(ctx_flag.exception.code, 2)

        with mock.patch("sys.stdout", io.StringIO()):
            with self.assertRaises(SystemExit) as ctx_help:
                cli.HubRunner.parseArgs(["--help"])
            self.assertEqual(ctx_help.exception.code, 0)

        parsed = cli.HubRunner.parseArgs(["demo", "threads"])
        self.assertEqual(parsed.project, "demo")
        self.assertEqual(parsed.subcommand, "threads")

    def test_buildHubAdapter(self) -> None:
        """Verify buildHubAdapter selects ChatAdapter vs WebAdapter."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = _seedDemoProject(Path(tmp).resolve())
            ws_cfg = core.ProjectConfig.fromDict(
                {"project_slug": "demo", "gmail_user": "alex@example.com"},
                domain_project="demo",
            )
            web_default = cli.HubRunner.buildHubAdapter(paths, ws_cfg)
            self.assertIsInstance(web_default, hub.WebAdapter)

            gchat = cli.HubRunner.buildHubAdapter(
                paths,
                ws_cfg,
                gchat_webhook_url=(
                    "https://chat.googleapis.com/v1/spaces/A/"
                    "messages?key=1&token=2"
                ),
            )
            self.assertIsInstance(gchat, hub.ChatAdapter)
            self.assertEqual(gchat.account_email, "alex@example.com")

            gmail_cfg = core.ProjectConfig.fromDict(
                {"project_slug": "demo", "gmail_user": "person@gmail.com"},
                domain_project="demo",
            )
            fallback = cli.HubRunner.buildHubAdapter(
                paths,
                gmail_cfg,
                gchat_webhook_url=(
                    "https://chat.googleapis.com/v1/spaces/A/"
                    "messages?key=1&token=2"
                ),
            )
            self.assertIsInstance(fallback, hub.WebAdapter)

    def test_run_profiles(self) -> None:
        """Verify contacts upsert/snapshot and profiles list/render commands."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = _seedDemoProject(root)
            root_arg = ["--projects-root", str(root)]

            with mock.patch("sys.stdout", io.StringIO()):
                rc_up = cli.HubRunner.run(
                    [
                        "demo",
                        "contacts",
                        *root_arg,
                        "--contact-key",
                        "person__dana_lee",
                        "--channel",
                        "whatsapp",
                        "--handle",
                        "403-555-0101",
                        "--preferred-channel",
                        "whatsapp",
                    ]
                )
                rc_snap = cli.HubRunner.run(["demo", "contacts", *root_arg])
                rc_list = cli.HubRunner.run(["demo", "profiles", *root_arg])
                rc_rend = cli.HubRunner.run(
                    [
                        "demo",
                        "profiles",
                        *root_arg,
                        "--profile",
                        "investor_outreach",
                        "--contact-key",
                        "person__dana_lee",
                        "--vars-json",
                        json.dumps({"thesis_summary": "800 VDC microgrid"}),
                    ]
                )
            self.assertEqual((rc_up, rc_snap, rc_list, rc_rend), (0, 0, 0, 0))
            draft_p = (
                paths.domain_rfq_dir
                / "metacomm"
                / "rendered_profile_draft.json"
            )
            self._assertHas(
                "800 VDC microgrid", draft_p.read_text(encoding="utf-8")
            )

            with mock.patch("sys.stderr", io.StringIO()):
                rc_err = cli.HubRunner.run(
                    [
                        "demo",
                        "profiles",
                        *root_arg,
                        "--profile",
                        "investor_outreach",
                        "--contact-key",
                        "person__unknown",
                    ]
                )
            self.assertEqual(rc_err, 2)

    def test_run_lifecycle(self) -> None:
        """Verify ingest, threads, stage, approve, serve dry-run, and bin CLI."""
        dispatched: List[str] = []

        def _sender(
            env: hub.MessageEnvelope, _contact: Dict[str, Any]
        ) -> Optional[str]:
            dispatched.append(env.recipient_handle)
            return "ext-cli-1"

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = _seedDemoProject(root)
            root_arg = ["--projects-root", str(root)]
            with mock.patch("sys.stdout", io.StringIO()):
                cli.HubRunner.run(
                    [
                        "demo", "contacts", *root_arg,
                        "--contact-key", "person__dana_lee",
                        "--channel", "whatsapp", "--handle", "+14035550101",
                    ]
                )
                rc_in = cli.HubRunner.run(
                    [
                        "demo", "ingest", *root_arg,
                        "--channel", "whatsapp", "--sender", "+14035550101",
                        "--body", "Ready for call.", "--external-id", "wa-cli-1",
                    ]
                )
                rc_thr = cli.HubRunner.run(
                    [
                        "demo", "threads", *root_arg,
                        "--contact-key", "person__dana_lee",
                    ]
                )
                rc_stg = cli.HubRunner.run(
                    [
                        "demo", "stage-reply", *root_arg,
                        "--contact-key", "person__dana_lee",
                        "--body", "Talk at 2 PM.", "--channel", "whatsapp",
                    ]
                )
            self.assertEqual((rc_in, rc_thr, rc_stg), (0, 0, 0))

            staging_p = (
                paths.domain_rfq_dir / "metacomm" / "outbound_staging.json"
            )
            staged_map = json.loads(staging_p.read_text(encoding="utf-8"))[
                "staged"
            ]
            stage_id = next(iter(staged_map.keys()))

            with mock.patch("sys.stdout", io.StringIO()):
                rc_app = cli.HubRunner.run(
                    [
                        "demo", "approve-reply", *root_arg,
                        "--stage-id", stage_id, "--approved-by", "wade",
                    ],
                    outbound_sender=_sender,
                )
            self.assertEqual(rc_app, 0)
            self.assertEqual(dispatched, ["+14035550101"])

            bin_path = (
                Path(__file__).resolve().parents[5] / "bin" / "mail_hub.py"
            )
            spec = importlib.util.spec_from_file_location(
                "metacomm_hub_bin", bin_path
            )
            assert spec is not None and spec.loader is not None
            bin_mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(bin_mod)
            with mock.patch("sys.stdout", io.StringIO()):
                rc_srv = bin_mod.main(
                    ["demo", "serve", *root_arg, "--dry-run"]
                )
            self.assertEqual(rc_srv, 0)
            manifest_p = (
                paths.domain_rfq_dir / "metacomm" / "server_manifest.json"
            )
            self.assertTrue(manifest_p.is_file())


if __name__ == "__main__":
    unittest.main()
