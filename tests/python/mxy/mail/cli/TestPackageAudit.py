"""Unit tests for mxy.mail.cli.PackageAudit, Option 1B manifest, and CLI."""

import ast
import importlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from mxy.mail import catalog  # PackageCatalog
from mxy.mail import cli  # CycleRunner, Dispatcher, HubRunner, PackageAudit, Parser
from mxy.mail import core  # Paths, StateStore
from mxy.mail import dispatch  # CallMutator, CallWorkflow, DraftClient, DraftRunner
from mxy.mail import hub  # Adapter, ChatAdapter, Server, WebAdapter
from mxy.mail import message  # DocExtractor, EpisodePartitioner, MailParser, SidecarWriter, TranscriptCompiler
from mxy.mail import status  # CardRenderer, HtmlRenderer, ModelBuilder, Reporter, WaveExporter


def _seedAutoCampaign(root: Path, slug: str = "demo") -> core.Paths:
    """Seed a minimal RFQ campaign fixture inside TemporaryDirectory."""
    paths = core.Paths(projects_root=root, domain_project=slug)
    paths.ensureDirs()
    paths.configPath.write_text(
        json.dumps(
            {
                "project_slug": slug,
                "report_title": "Demo Auto Corp.",
                "gmail_user": "alex@example.com",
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
                    "sender_company": "Demo Auto Corp.",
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
    return paths


class TestPackageAudit(unittest.TestCase):
    """Verify mxy.mail 5-to-10 bounds, PackageExports, AST imports, and CLIs."""

    @classmethod
    def setUpClass(cls) -> None:
        """Warm one live PackageAudit AST cache and audit report for suite."""
        cls._auditor = cli.PackageAudit()
        cls._targets = cls._auditor.collectTargets()
        cls._report = cls._auditor.assertClean()

    def test_collectTargets(self) -> None:
        """Verify 7 subpackages (5-to-12), file lock, zero ratchets, manifest."""
        auditor = self._auditor
        self.assertEqual(auditor.MIN_SUBPKG_FILES, 5)
        self.assertEqual(auditor.MAX_SUBPKG_FILES, 12)
        self.assertEqual(auditor.EXPECTED_SUBPKG_FILES, 60)
        self.assertEqual(auditor.EXPECTED_SUBPKG_TESTS, 60)
        self.assertEqual(auditor.EXPECTED_FLAT_SHIMS, 27)
        self.assertEqual(auditor.EXPECTED_FLAT_TESTS, 27)
        self.assertEqual(auditor.ALLOWED_SUBPKG_COUNTS, (60, 61, 63))
        self.assertEqual(auditor.ALLOWED_FLAT_SHIM_COUNTS, (27, 0))
        self.assertEqual(auditor.SPAN_RATCHETS, {})
        targets = self._targets
        self.assertEqual(len(auditor.SUBPACKAGES), 7)
        self.assertEqual(len(targets["subpackage_inits"]), 7)
        self.assertIn(
            len(targets["subpackage_files"]), auditor.ALLOWED_SUBPKG_COUNTS
        )
        self.assertEqual(
            len(targets["subpackage_tests"]), len(targets["subpackage_files"])
        )
        self.assertIn(
            len(targets["flat_shims"]), auditor.ALLOWED_FLAT_SHIM_COUNTS
        )
        self.assertEqual(
            len(targets["flat_tests"]), len(targets["flat_shims"])
        )
        self.assertEqual(len(targets["bin_scripts"]), 3)
        self.assertEqual(auditor.auditSubpackages(), [])
        self.assertEqual(auditor.auditFlatShims(), [])

        proj_json = auditor.project_root / "project.json"
        self.assertTrue(proj_json.is_file(), "missing mail/project.json")
        manifest = json.loads(proj_json.read_text(encoding="utf-8"))
        self.assertEqual(manifest["schema_version"], 1)
        self.assertEqual(manifest["name"], "mail")
        self.assertTrue(manifest.get("single_sut_tests") is True)
        self.assertEqual(
            manifest["style"], {"module_imports": True, "option_1b": True}
        )

    def test_collectTargets_part2(self) -> None:
        """Verify Part-2 replaced classes are ignored and 0 shims pass."""
        init_src = (
            "from mxy.core import workspace as _w\n"
            "__all__, __getattr__, __dir__ = _w.PackageExports.bindPackage("
            "__name__, __path__, globals())\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            lib_rfq = root / "mail" / "lib" / "python" / "mxy" / "mail"
            tst_rfq = root / "mail" / "tests" / "python" / "mxy" / "mail"
            for sub in cli.PackageAudit.SUBPACKAGES:
                s_dir = lib_rfq / sub
                t_dir = tst_rfq / sub
                s_dir.mkdir(parents=True)
                t_dir.mkdir(parents=True)
                (s_dir / "__init__.py").write_text(init_src, encoding="utf-8")
                for idx in range(5):
                    cname = f"Item{idx}.py"
                    (s_dir / cname).write_text("class X:\n    pass\n", "utf-8")
                    (t_dir / f"Test{cname}").write_text(
                        "class T:\n    pass\n", "utf-8"
                    )
            for sub, old_f, new_f in (
                ("cli", "AutoCycleRunner.py", "CycleRunner.py"),
                ("dispatch", "DraftDispatcher.py", "DraftRunner.py"),
                ("hub", "HubServer.py", "Server.py"),
            ):
                for fname in (old_f, new_f):
                    (lib_rfq / sub / fname).write_text(
                        "class C:\n    pass\n", encoding="utf-8"
                    )
                    (tst_rfq / sub / f"Test{fname}").write_text(
                        "class T:\n    pass\n", encoding="utf-8"
                    )

            synth = cli.PackageAudit(projects_root=root)
            targets = synth.collectTargets()
            lib_names = {p.name for p in targets["subpackage_files"]}
            tst_names = {p.name for p in targets["subpackage_tests"]}
            self.assertTrue("CycleRunner.py" in lib_names)
            self.assertTrue("AutoCycleRunner.py" not in lib_names)
            self.assertTrue("DraftRunner.py" in lib_names)
            self.assertTrue("DraftDispatcher.py" not in lib_names)
            self.assertTrue("Server.py" in lib_names)
            self.assertTrue("HubServer.py" not in lib_names)
            self.assertTrue("TestCycleRunner.py" in tst_names)
            self.assertTrue("TestAutoCycleRunner.py" not in tst_names)
            self.assertEqual(synth.auditSubpackages(), [])
            self.assertEqual(synth.auditFlatShims(), [])

    def test_collectTargets_names(self) -> None:
        """Verify all active subpackage tests obey single-SUT naming."""
        sub_tests = self._targets["subpackage_tests"]
        self.assertIn(len(sub_tests), self._auditor.ALLOWED_SUBPKG_COUNTS)
        bad = []
        for t_path in sub_tests:
            _, tree = self._auditor.ast_audit.parseFile(t_path)
            for node in ast.walk(tree):
                if isinstance(node, ast.FunctionDef) and node.name.startswith(
                    "test_"
                ):
                    if "_and_" in node.name or len(node.name) > 45:
                        bad.append(f"{t_path.name}:{node.name}")
        self.assertEqual(bad, [])

    def test_runAudit(self) -> None:
        """Verify cached full AST audit, zero ratchets, and subpackage exports."""
        auditor = self._auditor
        self.assertEqual(
            auditor.inspectImports(
                auditor.test_pkg_dir / "cli" / "TestCyclePackager.py"
            ),
            [],
        )
        for span_target in (
            auditor.lib_pkg_dir / "cli" / "AstImportAudit.py",
            auditor.lib_pkg_dir / "cli" / "CycleRunner.py",
            auditor.lib_pkg_dir / "cli" / "Dispatcher.py",
            auditor.lib_pkg_dir / "cli" / "DmarcRuaAnalyzer.py",
            auditor.lib_pkg_dir / "cli" / "OfflineHandlers.py",
            auditor.lib_pkg_dir / "cli" / "PackageAudit.py",
            auditor.lib_pkg_dir / "cli" / "WatchCommand.py",
            auditor.lib_pkg_dir / "core" / "IdentityPolicy.py",
            auditor.lib_pkg_dir / "core" / "Watchlist.py",
            auditor.lib_pkg_dir / "dispatch" / "DraftClient.py",
            auditor.lib_pkg_dir / "dispatch" / "DraftRunner.py",
            auditor.lib_pkg_dir / "dispatch" / "ReplyHeaders.py",
            auditor.lib_pkg_dir / "hub" / "Server.py",
            auditor.lib_pkg_dir / "message" / "DmarcGraduationEvaluator.py",
            auditor.lib_pkg_dir / "message" / "DocExtractor.py",
            auditor.lib_pkg_dir / "message" / "SyncProgress.py",
            auditor.lib_pkg_dir / "message" / "TranscriptCompiler.py",
            auditor.lib_pkg_dir / "status" / "CardRenderer.py",
            auditor.lib_pkg_dir / "status" / "SummaryStore.py",
        ):
            self.assertEqual(
                auditor.inspectClassSpans(span_target, strict_span=True), []
            )
        report = self._report
        self.assertTrue(report["ok"])
        self.assertEqual(report["violations"], [])
        self.assertEqual(report["counts"]["leaf_inits"], 7)
        self.assertIn(
            report["counts"]["subpackage_files"], auditor.ALLOWED_SUBPKG_COUNTS
        )
        self.assertEqual(
            report["counts"]["subpackage_tests"],
            report["counts"]["subpackage_files"],
        )
        self.assertIn(
            report["counts"]["flat_shims"], auditor.ALLOWED_FLAT_SHIM_COUNTS
        )
        self.assertEqual(
            report["counts"]["flat_tests"], report["counts"]["flat_shims"]
        )
        self.assertEqual(report["counts"]["bin_scripts"], 3)

        importlib.import_module("mxy.mail.cli.PackageAudit")
        for subpkg, cls_name in (
            (catalog, "PackageCatalog"),
            (cli, "AstImportAudit"),
            (cli, "CycleRunner"),
            (cli, "Dispatcher"),
            (cli, "DmarcRuaAnalyzer"),
            (cli, "HubRunner"),
            (cli, "OfflineHandlers"),
            (cli, "PackageAudit"),
            (cli, "Parser"),
            (cli, "WatchCommand"),
            (core, "IdentityPolicy"),
            (core, "Paths"),
            (core, "Watchlist"),
            (dispatch, "CallMutator"),
            (dispatch, "DraftClient"),
            (dispatch, "DraftRunner"),
            (hub, "Adapter"),
            (hub, "ChatAdapter"),
            (hub, "Server"),
            (hub, "WebAdapter"),
            (message, "DmarcGraduationEvaluator"),
            (message, "DocExtractor"),
            (message, "EpisodePartitioner"),
            (message, "MailParser"),
            (message, "SidecarWriter"),
            (message, "SyncProgress"),
            (message, "TranscriptCompiler"),
            (status, "CardRenderer"),
            (status, "HtmlRenderer"),
            (status, "ModelBuilder"),
            (status, "Reporter"),
            (status, "WaveExporter"),
        ):
            self.assertTrue(isinstance(getattr(subpkg, cls_name), type))

    def test_auditSubpackages(self) -> None:
        """Verify synthetic subpackages enforce 5..12 bounds and PackageExports."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            lib_rfq = root / "mail" / "lib" / "python" / "mxy" / "mail"
            tst_rfq = root / "mail" / "tests" / "python" / "mxy" / "mail"
            for idx, sub in enumerate(cli.PackageAudit.SUBPACKAGES):
                s_dir = lib_rfq / sub
                t_dir = tst_rfq / sub
                s_dir.mkdir(parents=True)
                t_dir.mkdir(parents=True)
                init_body = (
                    '"""Stub."""\n'
                    if idx == 0
                    else (
                        "from mxy.core import workspace as _w\n"
                        "__all__, __getattr__, __dir__ = "
                        "_w.PackageExports.bindPackage("
                        "__name__, __path__, globals())\n"
                    )
                )
                (s_dir / "__init__.py").write_text(init_body, encoding="utf-8")
                file_cnt = 4 if idx == 0 else (13 if idx == 1 else 5)
                for c_idx in range(file_cnt):
                    cname = f"Item{c_idx}.py"
                    (s_dir / cname).write_text("class X:\n    pass\n", "utf-8")
                    (t_dir / f"Test{cname}").write_text(
                        "class T:\n    pass\n", "utf-8"
                    )

            errs = cli.PackageAudit(projects_root=root).auditSubpackages()
            self.assertTrue(
                any("[MISSING_PACKAGE_EXPORTS]" in e for e in errs),
                f"expected MISSING_PACKAGE_EXPORTS in {errs!r}",
            )
            size_errs = [
                e for e in errs if "[SUBPACKAGE_SIZE_OUT_OF_RANGE]" in e
            ]
            self.assertEqual(len(size_errs), 2)

    def test_auditPart1Refs(self) -> None:
        """Verify Part-1 shim tables, 27-shim lock, and flat-test ref guard."""
        auditor = self._auditor
        p1 = set(auditor.RETIRED_PART1_SHIMS)
        p2 = set(auditor.PART2_FLAT_SHIMS)
        self.assertEqual(len(p1), 45)
        self.assertEqual(len(p2), 27)
        self.assertEqual(p1 & p2, set())
        self.assertEqual(len(auditor.RETIRED_PART1_CLASSES), 7)
        self.assertTrue(self._report["ok"])

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            lib_rfq = root / "mail" / "lib" / "python" / "mxy" / "mail"
            tst_rfq = root / "mail" / "tests" / "python" / "mxy" / "mail"
            lib_rfq.mkdir(parents=True)
            tst_rfq.mkdir(parents=True)
            for name in auditor.PART2_FLAT_SHIMS:
                (lib_rfq / name).write_text('"""Shim."""\n', encoding="utf-8")
                (tst_rfq / f"Test{name}").write_text(
                    '"""Test."""\n', encoding="utf-8"
                )
            synth = cli.PackageAudit(projects_root=root)
            self.assertEqual(synth.auditFlatShims(), [])
            self.assertEqual(synth.auditPart1Refs(), [])

            (tst_rfq / "TestHubCli.py").write_text(
                "from mxy import rfq\n_bad = rfq.Paths\n", encoding="utf-8"
            )
            synth.ast_audit.clearCache()
            flat_errs = synth.auditPart1Refs()
            self.assertEqual(len(flat_errs), 1)
            self.assertTrue(
                "[RETIRED_PART1_SHIM]" in flat_errs[0]
                and "TestHubCli.py" in flat_errs[0],
                f"expected flat-test shim error, got {flat_errs!r}",
            )

            (lib_rfq / auditor.PART2_FLAT_SHIMS[0]).unlink()
            bad_cnt = synth.auditFlatShims()
            self.assertTrue(
                any("[FLAT_SHIM_COUNT]" in err for err in bad_cnt),
                f"expected FLAT_SHIM_COUNT in {bad_cnt!r}",
            )

            clean_f = root / "clean.py"
            clean_f.write_text(
                "from mxy.mail import core, mail, status\n"
                "x = core.Paths\n"
                "y = message.DocExtractor\n"
                "z = status.Reporter\n",
                encoding="utf-8",
            )
            self.assertEqual(synth.auditPart1Refs([clean_f]), [])

            dirty_f = root / "dirty.py"
            dirty_f.write_text(
                "import importlib\n"
                "from .StatusReporter import StatusReporter\n"
                'm = importlib.import_module("mxy.mail.Paths")\n'
                "a = rfq.Paths\n"
                "b = mail.AttachmentExtractor\n",
                encoding="utf-8",
            )
            errs = synth.auditPart1Refs([dirty_f])
            self.assertEqual(len(errs), 4)
            self.assertTrue(
                any("[RETIRED_PART1_SHIM]" in e for e in errs)
                and any("[RETIRED_PART1_CLASS]" in e for e in errs),
                f"unexpected auditPart1Refs errs: {errs!r}",
            )

    def test_auditPart2Refs(self) -> None:
        """Verify Part-2 shim and replaced-class ref guard rejects old names."""
        auditor = self._auditor
        self.assertEqual(len(auditor.RETIRED_PART2_CLASSES), 10)
        self.assertTrue(self._report["ok"])

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            synth = cli.PackageAudit(projects_root=root)
            clean_f = root / "clean_part2.py"
            clean_f.write_text(
                "from mxy.mail import cli, dispatch, hub\n"
                "a = cli.CycleRunner\n"
                "b = dispatch.DraftRunner\n"
                "c = hub.Server\n",
                encoding="utf-8",
            )
            self.assertEqual(synth.auditPart2Refs([clean_f]), [])

            dirty_f = root / "dirty_part2.py"
            dirty_f.write_text(
                "import importlib\n"
                "from .HubServer import HubServer\n"
                'm = importlib.import_module("mxy.mail.HubServer")\n'
                "a = rfq.CyclePackager\n"
                "b = cli.CliDispatcher\n",
                encoding="utf-8",
            )
            errs = synth.auditPart2Refs([dirty_f])
            self.assertEqual(len(errs), 4)
            self.assertTrue(
                any("[RETIRED_PART2_SHIM]" in e for e in errs)
                and any("[RETIRED_PART2_CLASS]" in e for e in errs),
                f"unexpected auditPart2Refs errs: {errs!r}",
            )

    def test_auditSourceText_imports(self) -> None:
        """Verify direct class, self-subpackage, and cross-project bans."""
        auditor = cli.PackageAudit()
        clean_src = (
            "from mxy.core import workspace\n"
            "from mxy.mail import cli\n"
            "from .OpsecPolicy import OpsecPolicy\n"
        )
        self.assertEqual(
            auditor.auditSourceText(
                clean_src, "mail/lib/python/mxy/mail/core/Sample.py"
            ),
            [],
        )

        self_sub_errs = auditor.auditSourceText(
            "from mxy.mail import core\nimport mxy.mail.core\n",
            "mail/lib/python/mxy/mail/core/Sample.py",
        )
        self.assertEqual(len(self_sub_errs), 2)
        self.assertTrue(
            all("[SELF_SUBPACKAGE_IMPORT]" in e for e in self_sub_errs),
            f"expected SELF_SUBPACKAGE_IMPORT errors, got {self_sub_errs!r}",
        )
        self.assertEqual(
            auditor.auditSourceText(
                "from mxy.mail import core\n",
                "mail/tests/python/mxy/mail/core/TestSample.py",
            ),
            [],
        )

        leaf_errs = auditor.auditSourceText(
            '"""Leaf without PackageExports."""\n__all__ = []\n',
            "mail/lib/python/mxy/mail/core/__init__.py",
        )
        self.assertTrue(
            any("[MISSING_PACKAGE_EXPORTS]" in e for e in leaf_errs),
            f"expected MISSING_PACKAGE_EXPORTS, got {leaf_errs!r}",
        )

        bad_direct = (
            "from mxy.core.workspace.AtomicFileWriter import AtomicFileWriter\n"
            "from mxy.mail.core import Paths\n"
        )
        for target_rel in (
            "mail/bin/sample_cli.py",
            "mail/tests/python/mxy/mail/TestSampleShim.py",
        ):
            direct_errs = auditor.auditSourceText(bad_direct, target_rel)
            self.assertEqual(len(direct_errs), 2)
            self.assertTrue(
                all("[DIRECT_CLASS_IMPORT]" in err for err in direct_errs)
            )

        cross_errs = auditor.auditSourceText(
            "from mxy import hcip\nimport mxy.tasks.WorkspacePaths\n",
            "mail/lib/python/mxy/mail/cli/Sample.py",
        )
        self.assertTrue(
            any("[CROSS_PROJECT_IMPORT]" in err for err in cross_errs)
        )

    def test_auditSourceText_spans(self) -> None:
        """Verify ClassDef spans exceeding 650 lines fail strict AST audit."""
        auditor = cli.PackageAudit()
        ok_body = "\n".join(f"    ATTR_{idx} = {idx}" for idx in range(645))
        ok_src = f"class BoundedSample:\n{ok_body}\n"
        self.assertEqual(auditor.auditSourceText(ok_src), [])

        tall_body = "\n".join(f"    ATTR_{idx} = {idx}" for idx in range(800))
        tall_src = f"class OversizedSample:\n{tall_body}\n"
        span_errs = auditor.auditSourceText(tall_src)
        self.assertEqual(len(span_errs), 1)
        self.assertTrue(
            "[CLASS_SPAN_EXCEEDED]" in span_errs[0]
            and "max 650L" in span_errs[0],
            f"unexpected span violation message: {span_errs[0]!r}",
        )
        sub_test_errs = auditor.auditSourceText(
            tall_src,
            rel_path="mail/tests/python/mxy/mail/cli/TestOversized.py",
            strict_span=False,
        )
        self.assertEqual(len(sub_test_errs), 1)
        flat_test_errs = auditor.auditSourceText(
            tall_src,
            rel_path="mail/tests/python/mxy/mail/TestLegacyFlat.py",
            strict_span=False,
        )
        self.assertEqual(flat_test_errs, [])

    def test_flow_runRfqAuto(self) -> None:
        """Verify run_rfq_auto.py module imports, exit-2 guard, and receipt."""
        auditor = self._auditor
        bin_path = auditor.bin_dir / "run_rfq_auto.py"
        self.assertEqual(auditor.inspectImports(bin_path), [])

        spec = importlib.util.spec_from_file_location(
            "run_rfq_auto_audit_mod", bin_path
        )
        assert spec is not None and spec.loader is not None
        auto_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(auto_mod)

        with mock.patch("sys.stderr", io.StringIO()):
            with self.assertRaises(SystemExit) as ctx_missing:
                auto_mod.parseArgs([])
        self.assertEqual(ctx_missing.exception.code, 2)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = _seedAutoCampaign(root, slug="demo")
            idle_p = root / "demo_idle_receipt.json"
            out_buf = io.StringIO()
            with mock.patch("sys.stdout", out_buf):
                rc_idle = auto_mod.main(
                    [
                        "demo",
                        "--projects-root",
                        str(root),
                        "--dry-run",
                        "--output",
                        str(idle_p),
                    ]
                )
            self.assertEqual(rc_idle, 0)
            idle_doc = json.loads(idle_p.read_text(encoding="utf-8"))
            self.assertEqual(idle_doc["status"], "idle_no_actionable_threads")
            self.assertTrue(
                "Output:" in out_buf.getvalue(),
                "missing Output receipt in run_rfq_auto dry-run stdout",
            )

            core.StateStore(paths).saveState(
                {
                    "threads": {
                        "01_PWR__Acme_Power": {
                            "status": "VENDOR_REPLIED_ACTION_NEEDED",
                            "messages": {
                                "101": {
                                    "direction": "VENDOR_REPLY",
                                    "message_id": "<101@acme.test>",
                                    "timestamp": 1765000000,
                                }
                            },
                        }
                    }
                }
            )
            paths.pendingPromptPath.write_text(
                "# Actionable Draft Prompt\n", encoding="utf-8"
            )
            ready_p = root / "demo_ready_receipt.json"
            with mock.patch("sys.stdout", io.StringIO()):
                rc_ready = auto_mod.main(
                    [
                        "demo",
                        "--projects-root",
                        str(root),
                        "--dry-run",
                        "--output",
                        str(ready_p),
                    ]
                )
            self.assertEqual(rc_ready, 0)
            ready_doc = json.loads(ready_p.read_text(encoding="utf-8"))
            self.assertEqual(ready_doc["status"], "dry_run_ready")
            self.assertEqual(ready_doc["actionable_count"], 1)


if __name__ == "__main__":
    unittest.main()
