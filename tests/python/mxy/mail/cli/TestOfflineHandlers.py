"""Unit tests for mxy.mail.cli.OfflineHandlers offline CLI subcommands."""

import argparse
import io
import json
from pathlib import Path
import tempfile
from typing import Tuple
import unittest
from unittest import mock

from mxy.mail import catalog  # PackageCatalog, PartyInspector
from mxy.mail import cli  # OfflineHandlers
from mxy.mail import core  # Paths, ProjectConfig, PromptRenderer, StateStore
from mxy.mail import message  # HtmlRenderer


def _seedOfflineEnv(
    root: Path,
) -> Tuple[
    core.Paths,
    core.ProjectConfig,
    message.HtmlRenderer,
    catalog.PackageCatalog,
    core.StateStore,
    list,
]:
    """Seed minimal isolated campaign fixture for OfflineHandlers tests."""
    paths = core.Paths(projects_root=root, domain_project="demo")
    paths.ensureDirs()
    paths.configPath.write_text(
        json.dumps(
            {
                "project_slug": "demo",
                "report_title": "Demo Energy Corp.",
                "gmail_user": "alex@example.com",
                "contact_categories": {
                    "advisor": {"mode": "outreach", "opsec_tier": 2}
                },
            }
        ),
        encoding="utf-8",
    )
    paths.templatePath.write_text(
        "Dear {greeting},\n\n{items_block}\n\nDeadline: {quote_deadline}\n",
        encoding="utf-8",
    )
    paths.vendorsJsonPath.write_text(
        json.dumps(
            [
                {
                    "rfq_id": "01_PWR",
                    "category_title": "Power Generation",
                    "sender_company": "Demo Energy Corp.",
                    "items": ["Item 1 - 2MW Generator"],
                    "vendors": [
                        {
                            "vendor_slug": "Acme_Power",
                            "name": "Acme Power Ltd.",
                            "to_emails": "sales@acme.test",
                        }
                    ],
                }
            ]
        ),
        encoding="utf-8",
    )
    cfg = core.ProjectConfig.loadStrict(paths.configPath, domain_project="demo")
    renderer = message.HtmlRenderer(sender_email=cfg.gmail_user)
    pkg_cat = catalog.PackageCatalog(renderer=renderer, config=cfg)
    store = core.StateStore(paths, config=cfg)
    records = pkg_cat.buildMessages(paths.templatePath, paths.vendorsJsonPath)
    return paths, cfg, renderer, pkg_cat, store, records


class TestOfflineHandlers(unittest.TestCase):
    """Verify OfflineHandlers path receipts, add, log, show, ack, and migrate."""

    def _assertHas(self, needle: str, buf: str) -> None:
        """Assert needle appears in buf with bounded head diagnostics."""
        self.assertTrue(
            needle in buf,
            f"Missing {needle!r} in {len(buf)}B (head={buf[:120]!r})",
        )

    def test_printPaths(self) -> None:
        """Verify printPaths prints workspace-relative engine and domain dirs."""
        with tempfile.TemporaryDirectory() as tmp:
            paths, cfg, _, _, _, _ = _seedOfflineEnv(Path(tmp).resolve())
            buf = io.StringIO()
            with mock.patch("sys.stdout", buf):
                cli.OfflineHandlers.printPaths(paths, cfg)
            out = buf.getvalue()
            self._assertHas("demo (Demo Energy Corp.)", out)
            self._assertHas("demo/data/mail", out)

    def test_runAdd(self) -> None:
        """Verify runAdd writes shard, summary, and Output receipts."""
        with tempfile.TemporaryDirectory() as tmp:
            paths, cfg, renderer, pkg_cat, store, _ = _seedOfflineEnv(
                Path(tmp).resolve()
            )
            args = argparse.Namespace(
                project="demo",
                category="advisor",
                name="Dana Lee",
                org="Advisory Inc.",
                email="dana@advisor.test",
                phone="403-555-0102",
                roles=None,
                person_id="",
                opsec_note="",
                opsec_tier=None,
                nda_signed=False,
                note="Initial intro call",
                initial_subject="",
                initial_body="",
                thread_query="",
                extra_cc=None,
                slug="",
                key_override="",
                ag_company_name=None,
                self_test=False,
            )
            buf = io.StringIO()
            with mock.patch("sys.stdout", buf):
                cli.OfflineHandlers.runAdd(
                    args, paths, cfg, renderer, pkg_cat, store.loadState(), "", ""
                )
            out = buf.getvalue()
            self._assertHas("Output: demo/data/mail/contacts/advisor.json", out)
            self._assertHas("Output: demo/data/mail/CONTACTS_SUMMARY.md", out)
            self.assertTrue(paths.shardPath("advisor").is_file())

    def test_runLog(self) -> None:
        """Verify runLog writes call note and emits thread folder Output receipt."""
        with tempfile.TemporaryDirectory() as tmp:
            paths, cfg, _, _, store, records = _seedOfflineEnv(
                Path(tmp).resolve()
            )
            inspector = catalog.PartyInspector(paths, store, config=cfg)
            args = argparse.Namespace(
                note_file=None,
                notes="Confirmed estimator lead time.",
                audio_file=None,
                add_email=None,
                mark_bad=None,
            )
            buf = io.StringIO()
            with mock.patch("sys.stdout", buf):
                cli.OfflineHandlers.runLog(
                    args, paths, cfg, store, inspector, records, "Acme_Power"
                )
            self._assertHas(
                "Output: demo/data/mail/vendor_threads/01_PWR__Acme_Power",
                buf.getvalue(),
            )

    def test_runShow(self) -> None:
        """Verify runShow renders counterparty detail timeline."""
        with tempfile.TemporaryDirectory() as tmp:
            paths, cfg, _, _, store, records = _seedOfflineEnv(
                Path(tmp).resolve()
            )
            inspector = catalog.PartyInspector(paths, store, config=cfg)
            args = argparse.Namespace(full=False, copy=False)
            buf = io.StringIO()
            with mock.patch("sys.stdout", buf):
                cli.OfflineHandlers.runShow(
                    args,
                    cfg,
                    store,
                    inspector,
                    records,
                    "Acme_Power",
                    store.loadState(),
                    store.loadUidCache(),
                    store.loadQuotes(),
                )
            self._assertHas("COUNTERPARTY RECORD: Acme Power Ltd.", buf.getvalue())

    def test_runShow_copy(self) -> None:
        """Verify runShow routes clipboard copy through injected cmd_runner."""
        with tempfile.TemporaryDirectory() as tmp:
            paths, cfg, _, _, store, records = _seedOfflineEnv(
                Path(tmp).resolve()
            )
            inspector = catalog.PartyInspector(paths, store, config=cfg)
            args = argparse.Namespace(full=False, copy=True)
            seen: list = []

            def _fakeRun(cmd, **kwargs) -> None:
                seen.append((list(cmd), kwargs.get("input", "")))

            buf = io.StringIO()
            with mock.patch("sys.stdout", buf):
                cli.OfflineHandlers.runShow(
                    args,
                    cfg,
                    store,
                    inspector,
                    records,
                    "Acme_Power",
                    store.loadState(),
                    store.loadUidCache(),
                    store.loadQuotes(),
                    cmd_runner=_fakeRun,
                    which_fn=lambda name: "/usr/bin/pbcopy"
                    if name == "pbcopy"
                    else None,
                )
            self.assertEqual(len(seen), 1)
            self.assertEqual(seen[0][0], ["pbcopy"])
            self._assertHas("COUNTERPARTY RECORD: Acme Power Ltd.", seen[0][1])
            self._assertHas(
                "Copied counterparty inspection report to macOS clipboard.",
                buf.getvalue(),
            )

    def test_runAck(self) -> None:
        """Verify runAck parks thread and emits dashboard and state Output paths."""
        with tempfile.TemporaryDirectory() as tmp:
            paths, cfg, _, _, store, records = _seedOfflineEnv(
                Path(tmp).resolve()
            )
            inspector = catalog.PartyInspector(paths, store, config=cfg)
            prompt_renderer = core.PromptRenderer(paths, store=store, config=cfg)
            state = store.loadState()
            args = argparse.Namespace(reason="Awaiting CAD", unack=False)
            buf = io.StringIO()
            with mock.patch("sys.stdout", buf):
                cli.OfflineHandlers.runAck(
                    args,
                    paths,
                    cfg,
                    store,
                    inspector,
                    prompt_renderer,
                    records,
                    records,
                    "Acme_Power",
                    state,
                )
            out = buf.getvalue()
            self._assertHas("COMPLETE_FOR_NOW", out)
            self._assertHas("Output: demo/data/mail/STATUS_DASHBOARD.md", out)
            self._assertHas("Output: demo/data/mail/rfq_dispatch_state.json", out)

    def test_runMigrate(self) -> None:
        """Verify runMigrate compiles transcript.md and emits Output receipt."""
        with tempfile.TemporaryDirectory() as tmp:
            paths, cfg, _, _, store, records = _seedOfflineEnv(
                Path(tmp).resolve()
            )
            key = "01_PWR__Acme_Power"
            legacy_p = paths.threadPath(key)
            legacy_p.parent.mkdir(parents=True, exist_ok=True)
            legacy_p.write_text("# Legacy Thread\n", encoding="utf-8")
            args = argparse.Namespace(symlink_legacy=False, dry_run=False)
            buf = io.StringIO()
            with mock.patch("sys.stdout", buf):
                res = cli.OfflineHandlers.runMigrate(
                    args,
                    paths,
                    cfg,
                    store,
                    records,
                    store.loadState(),
                    store.loadUidCache(),
                )
            self.assertEqual(res["migrated_count"], 1)
            self._assertHas("Output: demo/data/mail/vendor_threads", buf.getvalue())
            self.assertTrue(paths.transcriptPath(key).is_file())


if __name__ == "__main__":
    unittest.main()
