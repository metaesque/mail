"""AST import, subpackage layout, and ClassDef span auditor for mxy.mail."""

from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .AstImportAudit import AstImportAudit
_RETIRED_PART1_SHIMS: Tuple[str, ...] = (
    "AttachmentExtractor.py", "BounceAndMailParser.py",
    "CampaignProfileCatalog.py", "CockpitExporter.py", "ContactDir.py",
    "ContactUpsertManager.py", "ContactUpserter.py", "GmailHtmlRenderer.py",
    "HtmlRenderer.py", "ImapHeaderIndexer.py", "ImapIndexer.py",
    "MailParser.py", "MimeBuilder.py", "OpsecPolicy.py", "PackageCatalog.py",
    "PartyInspector.py", "Paths.py", "ProfileCatalog.py", "ProjectConfig.py",
    "PromptCatalog.py", "PromptRenderer.py", "QuoteClassifier.py",
    "RfqCockpitExporter.py", "RfqComputeVarianceResolver.py",
    "RfqCounterpartyInspector.py", "RfqPackageCatalog.py",
    "RfqProjectConfig.py", "RfqPromptCatalog.py", "RfqStateStore.py",
    "RfqStatusHtmlRenderer.py", "RfqStatusReporter.py",
    "RfqWorkspacePaths.py", "ShardLoader.py", "StateStore.py",
    "StatusBuilder.py", "StatusCardRenderer.py", "StatusHtmlRenderer.py",
    "StatusReporter.py", "SummaryStore.py", "ThreadSummaryStore.py",
    "ThreadSyncEngine.py", "ThreadSyncer.py", "UnifiedContactDirectory.py",
    "VarianceResolver.py", "VendorMatcher.py",
)
_PART2_FLAT_SHIMS: Tuple[str, ...] = (
    "AutoCycleRunner.py", "CallLogMutator.py", "CallWorkflow.py",
    "CallWorkflowManager.py", "ChannelMessageEnvelope.py",
    "ChatSpaceAdapter.py", "CliDispatcher.py", "CliParser.py",
    "CounterpartyOutreachStager.py", "CyclePackager.py",
    "DraftAndSmtpDispatcher.py", "DraftDispatcher.py",
    "GoogleChatWorkspaceAdapter.py", "HubAdapter.py", "HubCli.py",
    "HubServer.py", "MessageEnvelope.py", "MetacommCli.py",
    "MetacommServer.py", "MetacommWebHubAdapter.py", "OutboundSender.py",
    "OutreachStager.py", "ReplyHeaders.py", "RfqAutoCycleRunner.py",
    "RfqCyclePackager.py", "ThreadRouter.py", "WebHubAdapter.py",
)
_RETIRED_PART1_MAP: Dict[str, str] = {
    "mail/AttachmentExtractor.py": "mail/DocExtractor.py",
    "mail/AttachmentSidecarWriter.py": "mail/SidecarWriter.py",
    "status/CorpusWaveExporter.py": "status/WaveExporter.py",
    "status/StatusBuilder.py": "status/ModelBuilder.py",
    "status/StatusCardRenderer.py": "status/CardRenderer.py",
    "status/StatusHtmlRenderer.py": "status/HtmlRenderer.py",
    "status/StatusReporter.py": "status/Reporter.py",
}


_RETIRED_PART2_MAP: Dict[str, str] = {
    "cli/AutoCycleRunner.py": "cli/CycleRunner.py",
    "cli/CliDispatcher.py": "cli/Dispatcher.py",
    "cli/CliParser.py": "cli/Parser.py",
    "cli/HubCli.py": "cli/HubRunner.py",
    "dispatch/CallLogMutator.py": "dispatch/CallMutator.py",
    "dispatch/DraftDispatcher.py": "dispatch/DraftRunner.py",
    "hub/ChatSpaceAdapter.py": "hub/ChatAdapter.py",
    "hub/HubAdapter.py": "hub/Adapter.py",
    "hub/HubServer.py": "hub/Server.py",
    "hub/WebHubAdapter.py": "hub/WebAdapter.py",
}

class PackageAudit:
    """Audits mxy.mail subpackages, flat shims, tests, and bin CLIs via AST."""

    SUBPACKAGES: Tuple[str, ...] = (
        "catalog",
        "cli",
        "core",
        "dispatch",
        "hub",
        "message",
        "status",
    )
    MIN_SUBPKG_FILES: int = 5
    MAX_SUBPKG_FILES: int = 12
    EXPECTED_FLAT_SHIMS: int = 27
    ALLOWED_FLAT_SHIM_COUNTS: Tuple[int, ...] = (27, 0)
    RETIRED_PART1_SHIMS: Tuple[str, ...] = _RETIRED_PART1_SHIMS
    PART2_FLAT_SHIMS: Tuple[str, ...] = _PART2_FLAT_SHIMS
    RETIRED_PART1_CLASSES: Tuple[str, ...] = tuple(_RETIRED_PART1_MAP)
    RETIRED_PART2_CLASSES: Tuple[str, ...] = tuple(_RETIRED_PART2_MAP)
    EXPECTED_SUBPKG_FILES: int = 60
    ALLOWED_SUBPKG_COUNTS: Tuple[int, ...] = (60, 61, 63)
    EXPECTED_SUBPKG_TESTS: int = 60
    EXPECTED_FLAT_TESTS: int = 27
    EXPECTED_BIN_SCRIPTS: int = 3
    DEFAULT_MAX_CLASS_SPAN: int = 650
    HARD_MAX_CLASS_SPAN: int = 750
    ALLOWED_PROJECTS: Tuple[str, ...] = ("mail", "core")
    SPAN_RATCHETS: Dict[str, int] = {}

    def __init__(
        self,
        projects_root: Optional[Path] = None,
        max_class_span: int = DEFAULT_MAX_CLASS_SPAN,
        strict_span: bool = False,
    ) -> None:
        """Anchor audit paths via __file__ and bind cached AST auditor."""
        default_root = Path(__file__).resolve().parents[6]
        self.projects_root = (
            Path(projects_root).expanduser().resolve()
            if projects_root is not None
            else default_root
        )
        self.project_root = self.projects_root / "mail"
        self.lib_pkg_dir = (
            self.project_root / "lib" / "python" / "mxy" / "mail"
        )
        self.test_pkg_dir = (
            self.project_root / "tests" / "python" / "mxy" / "mail"
        )
        self.bin_dir = self.project_root / "bin"
        self.max_class_span = int(max_class_span)
        self.strict_span = bool(strict_span)
        self.ast_audit = AstImportAudit(
            self._relPath,
            span_ratchets=self.SPAN_RATCHETS,
            max_class_span=self.max_class_span,
            strict_span=self.strict_span,
        )

    def _relPath(self, path: Path) -> str:
        """Format path as POSIX string relative to projects_root."""
        try:
            return path.resolve().relative_to(self.projects_root).as_posix()
        except ValueError:
            return path.as_posix()

    def _isReplacedRetired(
        self, sub: str, filename: str, is_test: bool = False
    ) -> bool:
        """Return True when a retired class already has its replacement."""
        base = filename[4:] if is_test and filename.startswith("Test") else filename
        key = f"{sub}/{base}"
        repl = _RETIRED_PART1_MAP.get(key) or _RETIRED_PART2_MAP.get(key)
        return bool(repl and (self.lib_pkg_dir / repl).is_file())

    def collectTargets(self) -> Dict[str, List[Path]]:
        """Collect leaf inits, subpkg classes, shims, tests, and bin CLIs."""
        subpkg_inits: List[Path] = []
        subpkg_files: List[Path] = []
        subpkg_tests: List[Path] = []
        for sub in self.SUBPACKAGES:
            sub_dir = self.lib_pkg_dir / sub
            if sub_dir.is_dir():
                init_p = sub_dir / "__init__.py"
                if init_p.is_file():
                    subpkg_inits.append(init_p)
                subpkg_files.extend(
                    p
                    for p in sorted(sub_dir.glob("*.py"))
                    if p.name != "__init__.py"
                    and not self._isReplacedRetired(sub, p.name)
                )
            t_dir = self.test_pkg_dir / sub
            if t_dir.is_dir():
                subpkg_tests.extend(
                    p
                    for p in sorted(t_dir.glob("Test*.py"))
                    if not self._isReplacedRetired(sub, p.name, is_test=True)
                )

        flat_shims = [
            p
            for p in sorted(self.lib_pkg_dir.glob("*.py"))
            if p.name != "__init__.py"
        ]
        flat_tests = (
            sorted(self.test_pkg_dir.glob("Test*.py"))
            if self.test_pkg_dir.is_dir()
            else []
        )
        bin_scripts = (
            sorted(self.bin_dir.glob("*.py")) if self.bin_dir.is_dir() else []
        )
        return {
            "subpackage_inits": subpkg_inits,
            "subpackage_files": subpkg_files,
            "flat_shims": flat_shims,
            "subpackage_tests": subpkg_tests,
            "flat_tests": flat_tests,
            "bin_scripts": bin_scripts,
        }

    def auditSubpackages(self) -> List[str]:
        """Verify 7 subpackages (5-to-10 classes), PackageExports, and tests."""
        violations: List[str] = []
        pep420_parents = (
            self.project_root / "lib",
            self.project_root / "lib" / "python",
            self.project_root / "lib" / "python" / "mxy",
            self.project_root / "tests",
            self.project_root / "tests" / "python",
            self.project_root / "tests" / "python" / "mxy",
        )
        for parent in pep420_parents:
            init_p = parent / "__init__.py"
            if init_p.exists():
                violations.append(
                    f"[PEP420_INIT_FORBIDDEN] {self._relPath(init_p)}"
                )

        actual_subs = sorted(
            d.name
            for d in self.lib_pkg_dir.iterdir()
            if d.is_dir() and not d.name.startswith((".", "__"))
        )
        if tuple(actual_subs) != self.SUBPACKAGES:
            violations.append(
                f"[SUBPACKAGE_SET_MISMATCH] expected {list(self.SUBPACKAGES)}, "
                f"found {actual_subs}"
            )

        for sub in self.SUBPACKAGES:
            sub_dir = self.lib_pkg_dir / sub
            init_p = sub_dir / "__init__.py"
            if not init_p.is_file():
                violations.append(
                    f"[MISSING_SUBPKG_INIT] mxy/rfq/{sub}/__init__.py"
                )
            else:
                rel_i, init_tree = self.ast_audit.parseFile(init_p)
                if not self.ast_audit.hasPackageExports(init_tree):
                    violations.append(
                        f"[MISSING_PACKAGE_EXPORTS] {rel_i} must call "
                        "PackageExports.bindPackage"
                    )
            cls_files = [
                p
                for p in sorted(sub_dir.glob("*.py"))
                if p.name != "__init__.py"
                and not self._isReplacedRetired(sub, p.name)
            ]
            count = len(cls_files)
            if not (self.MIN_SUBPKG_FILES <= count <= self.MAX_SUBPKG_FILES):
                violations.append(
                    f"[SUBPACKAGE_SIZE_OUT_OF_RANGE] mxy.mail.{sub} has "
                    f"{count} class files (expected "
                    f"{self.MIN_SUBPKG_FILES}..{self.MAX_SUBPKG_FILES})"
                )
            for cls_f in cls_files:
                mirror = self.test_pkg_dir / sub / f"Test{cls_f.name}"
                if not mirror.is_file():
                    violations.append(
                        f"[MISSING_SUBPKG_TEST] {self._relPath(mirror)}"
                    )
        return violations

    def auditFlatShims(self) -> List[str]:
        """Verify flat compatibility shims (72 pre-rm or 27 Part-2) and tests."""
        violations: List[str] = []
        shims = [
            p
            for p in sorted(self.lib_pkg_dir.glob("*.py"))
            if p.name != "__init__.py"
        ]
        if len(shims) not in self.ALLOWED_FLAT_SHIM_COUNTS:
            violations.append(
                f"[FLAT_SHIM_COUNT] expected {list(self.ALLOWED_FLAT_SHIM_COUNTS)} "
                f"flat shims, found {len(shims)}"
            )
        for shim_p in shims:
            mirror = self.test_pkg_dir / f"Test{shim_p.name}"
            if not mirror.is_file():
                violations.append(
                    f"[MISSING_FLAT_SHIM_TEST] {self._relPath(mirror)}"
                )
        flat_tests = (
            sorted(self.test_pkg_dir.glob("Test*.py"))
            if self.test_pkg_dir.is_dir()
            else []
        )
        if len(flat_tests) != len(shims):
            violations.append(
                f"[FLAT_TEST_COUNT] expected {len(shims)} flat "
                f"tests, found {len(flat_tests)}"
            )
        return violations

    def auditPart1Refs(
        self, py_paths: Optional[Sequence[Path]] = None
    ) -> List[str]:
        """Reject references to retired Part-1 flat shims or replaced classes."""
        retired_shims = {Path(name).stem for name in self.RETIRED_PART1_SHIMS}
        retired_cls = {Path(rel).stem for rel in self.RETIRED_PART1_CLASSES}
        if py_paths is None:
            targets = self.collectTargets()
            part2 = set(self.PART2_FLAT_SHIMS)
            part2_tests = {f"Test{name}" for name in part2}
            scan: Sequence[Path] = [
                *targets["bin_scripts"],
                *targets["subpackage_files"],
                *targets["subpackage_tests"],
                *(p for p in targets["flat_shims"] if p.name in part2),
                *(p for p in targets["flat_tests"] if p.name in part2_tests),
            ]
        else:
            scan = list(py_paths)
        return self.ast_audit.scanRetiredRefs(
            scan,
            retired_shims,
            retired_cls,
            "RETIRED_PART1_SHIM",
            "RETIRED_PART1_CLASS",
        )

    def auditPart2Refs(
        self, py_paths: Optional[Sequence[Path]] = None
    ) -> List[str]:
        """Reject references to retired Part-2 flat shims or replaced classes."""
        retired_shims = {Path(name).stem for name in self.PART2_FLAT_SHIMS}
        retired_cls = {Path(rel).stem for rel in self.RETIRED_PART2_CLASSES}
        if py_paths is None:
            targets = self.collectTargets()
            scan: Sequence[Path] = [
                *targets["bin_scripts"],
                *targets["subpackage_files"],
                *targets["subpackage_tests"],
            ]
        else:
            scan = list(py_paths)
        return self.ast_audit.scanRetiredRefs(
            scan,
            retired_shims,
            retired_cls,
            "RETIRED_PART2_SHIM",
            "RETIRED_PART2_CLASS",
        )

    def inspectImports(self, py_path: Path) -> List[str]:
        """Audit AST imports in py_path for module-only and isolation rules."""
        return self.ast_audit.inspectImports(py_path)

    def inspectClassSpans(
        self,
        py_path: Path,
        max_span: Optional[int] = None,
        strict_span: Optional[bool] = None,
    ) -> List[str]:
        """Audit AST ClassDef spans in py_path against <=650L/ratchet bounds."""
        return self.ast_audit.inspectClassSpans(
            py_path, max_span=max_span, strict_span=strict_span
        )

    def auditSourceText(
        self,
        source_text: str,
        rel_path: str = "mail/lib/python/mxy/mail/core/Sample.py",
        max_span: Optional[int] = None,
        strict_span: bool = True,
    ) -> List[str]:
        """Audit an in-memory Python string for imports and ClassDef spans."""
        return self.ast_audit.auditSourceText(
            source_text,
            rel_path=rel_path,
            max_span=max_span,
            strict_span=strict_span,
        )

    def runAudit(self) -> Dict[str, Any]:
        """Run full layout, import, and ClassDef span audit across mxy.mail."""
        self.ast_audit.clearCache()
        targets = self.collectTargets()
        part2 = set(self.PART2_FLAT_SHIMS)
        part2_tests = {f"Test{name}" for name in part2}
        core_scan: List[Path] = [
            *targets["bin_scripts"],
            *targets["subpackage_files"],
            *targets["subpackage_tests"],
        ]
        p1_scan: List[Path] = [
            *core_scan,
            *(p for p in targets["flat_shims"] if p.name in part2),
            *(p for p in targets["flat_tests"] if p.name in part2_tests),
        ]
        violations: List[str] = [
            *self.auditSubpackages(),
            *self.auditFlatShims(),
            *self.auditPart1Refs(p1_scan),
            *self.auditPart2Refs(core_scan),
        ]
        sub_cnt = len(targets["subpackage_files"])
        tst_cnt = len(targets["subpackage_tests"])
        if sub_cnt not in self.ALLOWED_SUBPKG_COUNTS:
            violations.append(
                f"[SUBPACKAGE_FILE_COUNT] expected one of "
                f"{list(self.ALLOWED_SUBPKG_COUNTS)} subpackage class files, "
                f"found {sub_cnt}"
            )
        if tst_cnt not in self.ALLOWED_SUBPKG_COUNTS or tst_cnt != sub_cnt:
            violations.append(
                f"[SUBPACKAGE_TEST_COUNT] expected {sub_cnt} matching "
                f"subpackage tests in {list(self.ALLOWED_SUBPKG_COUNTS)}, "
                f"found {tst_cnt}"
            )
        if len(targets["bin_scripts"]) != self.EXPECTED_BIN_SCRIPTS:
            violations.append(
                f"[BIN_SCRIPT_COUNT] expected {self.EXPECTED_BIN_SCRIPTS} "
                f"bin CLIs, found {len(targets['bin_scripts'])}"
            )
        all_files: List[Path] = [
            self.lib_pkg_dir / "__init__.py",
            self.test_pkg_dir / "__init__.py",
            *targets["subpackage_inits"],
            *core_scan,
            *targets["flat_shims"],
            *targets["flat_tests"],
        ]
        seen = set()
        scanned = 0
        for py_path in all_files:
            if py_path in seen or not py_path.is_file():
                continue
            seen.add(py_path)
            scanned += 1
            rel, tree = self.ast_audit.parseFile(py_path)
            violations.extend(self.ast_audit.checkImportTree(tree, rel))
            violations.extend(self.ast_audit.checkClassSpanTree(tree, rel))

        deduped = list(dict.fromkeys(violations))
        return {
            "ok": len(deduped) == 0,
            "counts": {
                "subpackages": len(self.SUBPACKAGES),
                "leaf_inits": len(targets["subpackage_inits"]),
                "subpackage_files": sub_cnt,
                "flat_shims": len(targets["flat_shims"]),
                "subpackage_tests": tst_cnt,
                "flat_tests": len(targets["flat_tests"]),
                "bin_scripts": len(targets["bin_scripts"]),
                "scanned_files": scanned,
            },
            "violations": deduped,
        }

    def assertClean(self) -> Dict[str, Any]:
        """Execute runAudit and raise AssertionError if any violation exists."""
        result = self.runAudit()
        if not result["ok"]:
            joined = "\n  - ".join(result["violations"])
            raise AssertionError(
                f"mxy.mail PackageAudit found {len(result['violations'])} "
                f"violation(s):\n  - {joined}"
            )
        return result
