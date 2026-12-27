"""Unit tests for mxy.mail.cli.CycleRunner."""

import imaplib
import json
import os
from pathlib import Path
import tempfile
from typing import Any, Dict, List, Mapping, Optional, Tuple
from unittest import mock
import unittest

from mxy.mail import cli  # CyclePackager, CycleRunner, PackageAudit
from mxy.mail import core  # Paths, ProjectConfig, StateStore

"""Unit tests for mxy.mail.cli.CycleRunner."""

"""Unit tests for mxy.mail.cli.CycleRunner."""

import imaplib
import json
import os
from pathlib import Path
import tempfile
from typing import Any, Dict, List, Mapping, Optional, Tuple
from unittest import mock
import unittest

from mxy.mail import cli  # CyclePackager, CycleRunner, PackageAudit
from mxy.mail import core  # Paths, ProjectConfig, StateStore


def _makeRunner(
    root: Path,
    bridge_caller: Optional[Any] = None,
    draft_stager: Optional[Any] = None,
    bridge_url: str = "http://127.0.0.1:8766",
    clock_fn: Optional[Any] = None,
    sleep_fn: Optional[Any] = None,
) -> Tuple[core.Paths, cli.CycleRunner]:
    """Create isolated Paths, seeded vendor files, and CycleRunner."""
    paths = core.Paths(projects_root=root, domain_project="demo")
    paths.ensureDirs()
    paths.configPath.write_text(
        json.dumps(
            {
                "project_slug": "demo",
                "report_title": "Demo Energy Corp.",
                "gmail_user": "alex@example.com",
                "sender_display": "Alex <alex@example.com>",
                "package_baselines": {
                    "01_PWR": {
                        "bom_ids": "BOM-1",
                        "baseline_usd": 400000.0,
                        "desc": "Power Generation",
                    }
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
                            "vendor_slug": "Acme",
                            "name": "Acme Power",
                            "to_emails": "rep@acme.test",
                            "phones": "403-555-0100",
                        }
                    ],
                }
            ]
        ),
        encoding="utf-8",
    )
    cfg = core.ProjectConfig.load(paths.configPath, domain_project="demo")
    store = core.StateStore(paths, config=cfg)
    runner = cli.CycleRunner(
        paths,
        store=store,
        config=cfg,
        bridge_caller=bridge_caller,
        draft_stager=draft_stager,
        bridge_url=bridge_url,
        clock_fn=clock_fn or (lambda: 1765100000.0),
        sleep_fn=sleep_fn or (lambda _sec: None),
    )
    return paths, runner


class TestCycleRunner(unittest.TestCase):
    """Verify auto-cycle state, loopback queue, ingest watch, and staging."""

    @classmethod
    def setUpClass(cls) -> None:
        """Create shared read-only campaign root for bridge and lookup tests."""
        cls._ro_tmp = tempfile.TemporaryDirectory()
        cls._ro_root = Path(cls._ro_tmp.name).resolve()
        cls._ro_paths, cls._ro_runner = _makeRunner(cls._ro_root)

    @classmethod
    def tearDownClass(cls) -> None:
        """Clean up shared read-only TemporaryDirectory fixture."""
        cls._ro_tmp.cleanup()

    def test_loadState(self) -> None:
        """Verify statePath, loadState, saveState, snapshotFile, loadRecords."""
        auditor = cli.PackageAudit()
        mod_p = auditor.lib_pkg_dir / "cli" / "CycleRunner.py"
        self.assertEqual(auditor.inspectImports(mod_p), [])
        self.assertEqual(auditor.inspectClassSpans(mod_p, strict_span=True), [])

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            _, runner = _makeRunner(root)
            self.assertEqual(runner.loadState()["last_applied_sha256"], "")
            saved_p = runner.saveState({"last_applied_sha256": "abc123"})
            self.assertEqual(saved_p, runner.statePath())
            self.assertEqual(
                runner.loadState()["last_applied_sha256"], "abc123"
            )

            missing_snap = cli.CycleRunner.snapshotFile(root / "missing.json")
            self.assertFalse(missing_snap["exists"])
            present_snap = cli.CycleRunner.snapshotFile(saved_p)
            self.assertTrue(present_snap["exists"])
            self.assertGreater(present_snap["size"], 0)
            self.assertTrue(present_snap["sha256"])

            recs = runner.loadRecords()
            self.assertEqual(len(recs), 1)
            self.assertEqual(recs[0]["key"], "01_PWR__Acme")

    def test_enqueueCycle(self) -> None:
        """Verify enqueueCycle enforces loopback hosts and checks HTTP codes."""
        calls: List[Tuple[str, Dict[str, Any]]] = []

        def _bridgeOk(
            url: str, payload: Mapping[str, Any], _timeout: float
        ) -> Tuple[int, Dict[str, Any]]:
            calls.append((url, dict(payload)))
            return 202, {"queued": True}

        paths = self._ro_paths
        cfg = self._ro_runner.config
        store = self._ro_runner.store
        runner = cli.CycleRunner(
            paths,
            store=store,
            config=cfg,
            bridge_caller=_bridgeOk,
            clock_fn=lambda: 1765100000.0,
            sleep_fn=lambda _sec: None,
        )
        res = runner.enqueueCycle({"target": "new", "gear": "HIGH"})
        self.assertEqual(res["status_code"], 202)
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0][0].endswith("/composer-queue"))

        remote = cli.CycleRunner(
            paths,
            store=store,
            config=cfg,
            bridge_caller=_bridgeOk,
            bridge_url="https://remote.example:8766",
            clock_fn=lambda: 1765100000.0,
            sleep_fn=lambda _sec: None,
        )
        with self.assertRaises(PermissionError):
            remote.enqueueCycle({"target": "new"})

        failing = cli.CycleRunner(
            paths,
            store=store,
            config=cfg,
            bridge_caller=lambda _u, _p, _t: (403, {"error": "Bad token"}),
            clock_fn=lambda: 1765100000.0,
            sleep_fn=lambda _sec: None,
        )
        with self.assertRaises(RuntimeError):
            failing.enqueueCycle({"target": "new"})

    def test_awaitIngest(self) -> None:
        """Verify awaitIngest detects settled JSON updates and times out."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            draft_p = root / "draft_output.json"
            now_box = [100.0]

            def _sleepWrite(sec: float) -> None:
                now_box[0] += sec
                if now_box[0] >= 102.0 and not draft_p.exists():
                    draft_p.write_text(
                        json.dumps({"project_slug": "demo"}), encoding="utf-8"
                    )

            _, runner = _makeRunner(
                root, clock_fn=lambda: now_box[0], sleep_fn=_sleepWrite
            )
            base = runner.snapshotFile(draft_p)
            settled = runner.awaitIngest(
                draft_p, base, timeout_sec=10.0, poll_interval_sec=1.0
            )
            self.assertTrue(settled["exists"])
            self.assertTrue(settled["sha256"])

            def _sleepNoop(sec: float) -> None:
                now_box[0] += sec

            _, stuck = _makeRunner(
                root, clock_fn=lambda: now_box[0], sleep_fn=_sleepNoop
            )
            with self.assertRaises(TimeoutError):
                stuck.awaitIngest(
                    draft_p, settled, timeout_sec=3.0, poll_interval_sec=1.0
                )

    def test_applyDraft(self) -> None:
        """Verify applyDraft dry-run, staging seam, cockpit refresh, and skip."""
        staged_calls: List[bool] = []

        def _stager(
            _recs: List[dict],
            state: dict,
            ledger: dict,
            _draft_p: Path,
            overwrite: bool,
        ) -> None:
            staged_calls.append(overwrite)
            state.setdefault("drafted", {})["01_PWR__Acme"] = "2026-12-07"
            ledger.setdefault("quotes", {})["01_PWR__Acme"] = {
                "rfq_key": "01_PWR__Acme",
                "quoted_price_raw": "390,000 USD",
                "quoted_price_usd": 390000.0,
            }

        with tempfile.TemporaryDirectory() as tmp:
            paths, runner = _makeRunner(
                Path(tmp).resolve(), draft_stager=_stager
            )
            recs = runner.loadRecords()
            draft_p = paths.draftOutputPath
            draft_p.parent.mkdir(parents=True, exist_ok=True)
            draft_p.write_text(
                json.dumps(
                    {
                        "project_slug": "demo",
                        "replies_to_stage": [
                            {
                                "rfq_key": "01_PWR__Acme",
                                "reply_markdown": "Thanks for the estimate.",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )

            dry = runner.applyDraft(
                draft_file=draft_p, records=recs, dry_run=True
            )
            self.assertEqual(dry["status"], "dry_run_validated")
            self.assertFalse(dry["draft_staged"])
            self.assertEqual(len(staged_calls), 0)

            first = runner.applyDraft(draft_file=draft_p, records=recs)
            self.assertEqual(first["status"], "drafts_staged")
            self.assertTrue(first["draft_staged"])
            self.assertFalse(first["idempotent_skip"])
            self.assertEqual(len(staged_calls), 1)
            self.assertTrue(paths.dashboardPath.is_file())

            second = runner.applyDraft(draft_file=draft_p, records=recs)
            self.assertEqual(second["status"], "idempotent_skip")
            self.assertTrue(second["idempotent_skip"])
            self.assertEqual(len(staged_calls), 1)

            forced = runner.applyDraft(
                draft_file=draft_p, records=recs, overwrite=True
            )
            self.assertEqual(forced["status"], "drafts_staged")
            self.assertEqual(len(staged_calls), 2)

    def test_applyDraft_creds(self) -> None:
        """Verify _runImapDraft prefers mail_credentials.json over env."""
        logins: List[Tuple[str, int, str, str]] = []

        class _FakeSsl:
            def __init__(self, host: str, port: int, **_kw: Any) -> None:
                self._host = host
                self._port = port

            def login(self, user: str, pw: str) -> Tuple[str, List[bytes]]:
                logins.append((self._host, self._port, user, pw))
                return "OK", [b"ok"]

            def create(self, _label: str) -> Tuple[str, List[bytes]]:
                return "OK", [b"ok"]

            def logout(self) -> Tuple[str, List[bytes]]:
                return "BYE", [b"bye"]

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            cred_p = root / "mail_credentials.json"
            cred_p.write_text(
                json.dumps(
                    {
                        "default_account": "alex",
                        "accounts": {
                            "alex": {
                                "email": "alex@example.com",
                                "imap_host": "imap.cred.test",
                                "imap_port": 1993,
                                "password": "cred file pw",
                            },
                            "other": {
                                "email": "other@example.org",
                                "password": "wrong pw",
                            },
                        },
                    }
                ),
                encoding="utf-8",
            )
            os.chmod(cred_p, 0o600)
            paths, runner = _makeRunner(root)
            recs = runner.loadRecords()
            draft_p = paths.draftOutputPath
            draft_p.parent.mkdir(parents=True, exist_ok=True)
            draft_p.write_text(
                json.dumps({"project_slug": "demo", "replies_to_stage": []}),
                encoding="utf-8",
            )
            with mock.patch.object(imaplib, "IMAP4_SSL", _FakeSsl), \
                mock.patch.object(runner.dispatcher, "runDraft"):
                with mock.patch.dict(
                    "os.environ",
                    {
                        "WMC_MAIL_CREDENTIALS": str(cred_p),
                        "GMAIL_APP_PASSWORD": "env fallback pw",
                    },
                    clear=False,
                ):
                    runner.applyDraft(draft_file=draft_p, records=recs)
                with mock.patch.dict(
                    "os.environ",
                    {
                        "WMC_MAIL_CREDENTIALS": str(root / "missing.json"),
                        "GMAIL_APP_PASSWORD": "env fallback pw",
                    },
                    clear=False,
                ):
                    runner.applyDraft(
                        draft_file=draft_p, records=recs, overwrite=True
                    )
        self.assertEqual(
            logins,
            [
                ("imap.cred.test", 1993, "alex@example.com", "credfilepw"),
                ("imap.gmail.com", 993, "alex@example.com", "envfallbackpw"),
            ],
        )

    def test_runCycle_apply(self) -> None:
        """Verify runCycle across idle, enqueue, and apply-only workflows."""
        enqueued: List[Dict[str, Any]] = []
        staged: List[Path] = []

        def _bridge(
            _url: str, payload: Mapping[str, Any], _timeout: float
        ) -> Tuple[int, Dict[str, Any]]:
            enqueued.append(dict(payload))
            return 200, {"ok": True}

        def _stager(
            _recs: List[dict],
            _state: dict,
            _ledger: dict,
            draft_p: Path,
            _ov: bool,
        ) -> None:
            staged.append(draft_p)

        with tempfile.TemporaryDirectory() as tmp:
            paths, runner = _makeRunner(
                Path(tmp).resolve(),
                bridge_caller=_bridge,
                draft_stager=_stager,
            )
            idle = runner.runCycle(enqueue=True, refresh_cockpit=True)
            self.assertEqual(idle["status"], "idle_no_actionable_threads")
            self.assertFalse(idle["enqueued"])
            self.assertTrue("cockpit_output_path" in idle["output_paths"])

            paths.pendingPromptPath.parent.mkdir(parents=True, exist_ok=True)
            paths.pendingPromptPath.write_text(
                "Actionable reply for 01_PWR__Acme\n", encoding="utf-8"
            )
            runner.store.saveState(
                {
                    "last_sync": "2026-12-07 11:30:00",
                    "threads": {
                        "01_PWR__Acme": {
                            "status": "VENDOR_REPLIED_ACTION_NEEDED",
                            "messages": {},
                        }
                    },
                }
            )
            queued = runner.runCycle(enqueue=True)
            self.assertEqual(queued["status"], "enqueued_to_composer")
            self.assertTrue(queued["enqueued"])
            self.assertEqual(len(enqueued), 1)

            paths.draftOutputPath.write_text(
                json.dumps(
                    {
                        "project_slug": "demo",
                        "replies_to_stage": [
                            {
                                "rfq_key": "01_PWR__Acme",
                                "reply_markdown": "Confirmed receipt.",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            applied = runner.runCycle(enqueue=False, apply_draft=True)
            self.assertEqual(applied["status"], "drafts_staged")
            self.assertEqual(len(staged), 1)

    def test_runCycle_tiers(self) -> None:
        """Verify 4 Neon default, frontier override, and prompt enrichment."""
        enqueued: List[Dict[str, Any]] = []

        def _bridge(
            _url: str, payload: Mapping[str, Any], _timeout: float
        ) -> Tuple[int, Dict[str, Any]]:
            enqueued.append(dict(payload))
            return 200, {"ok": True}

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths, runner = _makeRunner(root, bridge_caller=_bridge)
            paths.pendingPromptPath.parent.mkdir(parents=True, exist_ok=True)
            paths.pendingPromptPath.write_text(
                "# HEADER\n\n---\n\n## THREAD #1: 01_PWR__Acme\n",
                encoding="utf-8",
            )
            runner.store.saveState(
                {
                    "last_sync": "2026-12-16 11:30:00",
                    "threads": {
                        "01_PWR__Acme": {
                            "status": "VENDOR_REPLIED_ACTION_NEEDED",
                            "messages": {},
                        }
                    },
                }
            )
            std_res = runner.runCycle(enqueue=True)
            self.assertEqual(std_res["tier"], "standard")
            self.assertEqual(std_res["model"], "4 Neon")
            self.assertEqual(enqueued[-1]["tier"], "standard")
            self.assertEqual(enqueued[-1]["model"], "4 Neon")
            self.assertEqual(enqueued[-1]["gear"], "HIGH")
            prompt_md = paths.pendingPromptPath.read_text(encoding="utf-8")
            self.assertTrue(
                cli.CyclePackager.ALIGNMENT_HEADING in prompt_md,
                f"Missing alignment block in {len(prompt_md)}B "
                f"(head={prompt_md[:120]!r})",
            )

            fr_res = runner.runCycle(enqueue=True, tier="frontier")
            self.assertEqual(fr_res["tier"], "frontier")
            self.assertEqual(fr_res["model"], "4 Carbon")
            self.assertEqual(enqueued[-1]["tier"], "frontier")
            self.assertEqual(enqueued[-1]["model"], "4 Carbon")

            with self.assertRaises(ValueError):
                runner.runCycle(enqueue=False, tier="invalid_tier")


if __name__ == "__main__":
    unittest.main()
