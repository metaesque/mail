"""Cached AST import, retired-reference, and ClassDef span auditor."""

import ast
from pathlib import Path
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Set, Tuple


class AstImportAudit:
    """Validates mxy.mail AST imports, retired refs, and spans with caching."""

    SUBPACKAGES: Tuple[str, ...] = (
        "catalog",
        "cli",
        "core",
        "dispatch",
        "hub",
        "message",
        "status",
    )
    ALLOWED_PROJECTS: Tuple[str, ...] = ("mail", "core")
    DEFAULT_MAX_CLASS_SPAN: int = 650
    HARD_MAX_CLASS_SPAN: int = 750
    SKIP_REF_FILES: Tuple[str, ...] = (
        "PackageAudit.py",
        "TestPackageAudit.py",
    )

    def __init__(
        self,
        rel_fn: Callable[[Path], str],
        span_ratchets: Optional[Mapping[str, int]] = None,
        max_class_span: int = DEFAULT_MAX_CLASS_SPAN,
        strict_span: bool = False,
    ) -> None:
        """Bind path formatter, span ratchets, ceiling, and empty AST cache."""
        self._rel_fn = rel_fn
        self.span_ratchets: Mapping[str, int] = (
            span_ratchets if span_ratchets is not None else {}
        )
        self.max_class_span = int(max_class_span)
        self.strict_span = bool(strict_span)
        self._ast_cache: Dict[Path, Tuple[str, ast.AST]] = {}

    def clearCache(self) -> None:
        """Clear cached parsed AST entries before a fresh full-tree audit."""
        self._ast_cache.clear()

    def parseFile(self, py_path: Path) -> Tuple[str, ast.AST]:
        """Parse py_path once and return cached (rel_path, ast.AST) tuple."""
        key = py_path.resolve()
        cached = self._ast_cache.get(key)
        if cached is not None:
            return cached
        rel = self._rel_fn(py_path)
        tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=rel)
        entry = (rel, tree)
        self._ast_cache[key] = entry
        return entry

    @staticmethod
    def hasPackageExports(tree: ast.AST) -> bool:
        """Return True when AST calls PackageExports.bindPackage."""
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if not (
                isinstance(func, ast.Attribute) and func.attr == "bindPackage"
            ):
                continue
            owner = func.value
            if isinstance(owner, ast.Name) and owner.id == "PackageExports":
                return True
            if (
                isinstance(owner, ast.Attribute)
                and owner.attr == "PackageExports"
            ):
                return True
        return False

    @staticmethod
    def enclosingContext(rel_path: str) -> Tuple[Tuple[str, ...], bool, bool]:
        """Infer (enclosing_pkg_parts, is_test, is_init) from rel_path."""
        parts = Path(rel_path).parts
        is_init = parts[-1] == "__init__.py" if parts else False
        is_test = "tests" in parts
        if "mxy" in parts:
            wmc_idx = parts.index("mxy")
            return tuple(parts[wmc_idx:-1]), is_test, is_init
        return (), is_test, is_init

    @staticmethod
    def _resolveFromModule(
        node: ast.ImportFrom, enclosing_pkg: Sequence[str]
    ) -> str:
        """Resolve an ast.ImportFrom node into a dotted module string."""
        if node.level == 0 or not enclosing_pkg:
            return node.module or ""
        keep = len(enclosing_pkg) - (node.level - 1)
        if keep <= 0:
            return ""
        resolved = list(enclosing_pkg[:keep])
        if node.module:
            resolved.extend(s for s in node.module.split(".") if s)
        return ".".join(resolved)

    @classmethod
    def _ownSubpackage(
        cls, enclosing_pkg: Sequence[str], is_test: bool, is_init: bool
    ) -> str:
        """Return enclosing mxy.mail subpackage name for non-init lib files."""
        if (
            not is_test
            and not is_init
            and len(enclosing_pkg) >= 3
            and tuple(enclosing_pkg[:2]) == ("mxy", "mail")
            and enclosing_pkg[2] in cls.SUBPACKAGES
        ):
            return enclosing_pkg[2]
        return ""

    @classmethod
    def _isLeafLibInit(
        cls, enclosing_pkg: Sequence[str], is_test: bool, is_init: bool
    ) -> bool:
        """Return True when rel_path is one of the 7 leaf __init__.py files."""
        return bool(
            is_init
            and not is_test
            and len(enclosing_pkg) == 3
            and tuple(enclosing_pkg[:2]) == ("mxy", "mail")
            and enclosing_pkg[2] in cls.SUBPACKAGES
        )

    def scanRetiredRefs(
        self,
        scan: Sequence[Path],
        retired_shims: Set[str],
        retired_cls: Set[str],
        shim_tag: str,
        cls_tag: str,
    ) -> List[str]:
        """Scan Python files via cached AST for retired shim or class refs."""
        violations: List[str] = []
        for py_path in scan:
            if not py_path.is_file() or py_path.name in self.SKIP_REF_FILES:
                continue
            rel, tree = self.parseFile(py_path)
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.ImportFrom)
                    and node.level == 1
                    and node.module in retired_cls
                ):
                    violations.append(
                        f"[{cls_tag}] {rel}:{node.lineno} imports '.{node.module}'"
                    )
                elif isinstance(node, ast.Attribute):
                    if node.attr in retired_cls:
                        violations.append(
                            f"[{cls_tag}] {rel}:{node.lineno} references '.{node.attr}'"
                        )
                    elif (
                        isinstance(node.value, ast.Name)
                        and node.value.id in ("mail", "rfq")
                        and node.attr in retired_shims
                    ):
                        violations.append(
                            f"[{shim_tag}] {rel}:{node.lineno} references 'rfq.{node.attr}'"
                        )
                elif (
                    isinstance(node, ast.Constant)
                    and isinstance(node.value, str)
                    and node.value.startswith("mxy.mail.")
                    and node.value[len("mxy.mail.") :] in retired_shims
                ):
                    violations.append(
                        f"[{shim_tag}] {rel}:{node.lineno} references '{node.value}'"
                    )
        return violations

    def _checkDottedImport(
        self,
        dotted: str,
        lineno: int,
        rel_path: str,
        is_init: bool,
        violations: List[str],
    ) -> None:
        """Validate import wmc... statements for isolation and modules."""
        segs = [s for s in dotted.split(".") if s]
        if len(segs) < 2 or segs[0] != "mxy":
            return
        if segs[1] not in self.ALLOWED_PROJECTS:
            violations.append(
                f"[CROSS_PROJECT_IMPORT] {rel_path}:{lineno} imports "
                f"'{dotted}' outside mxy.core"
            )
        if not is_init and any(s[:1].isupper() for s in segs[2:]):
            violations.append(
                f"[DIRECT_CLASS_IMPORT] {rel_path}:{lineno} imports class "
                f"module '{dotted}'"
            )

    def _checkFromWmc(
        self,
        full_mod: str,
        aliases: Sequence[ast.alias],
        lineno: int,
        rel_path: str,
        is_init: bool,
        violations: List[str],
    ) -> None:
        """Validate from wmc... import statements for isolation and rules."""
        segs = [s for s in full_mod.split(".") if s]
        if len(segs) >= 2 and segs[1] not in self.ALLOWED_PROJECTS:
            violations.append(
                f"[CROSS_PROJECT_IMPORT] {rel_path}:{lineno} imports from "
                f"'{full_mod}' outside mxy.core"
            )
        elif segs == ["mxy"]:
            for alias in aliases:
                if (
                    not alias.name[:1].isupper()
                    and alias.name not in self.ALLOWED_PROJECTS
                ):
                    violations.append(
                        f"[CROSS_PROJECT_IMPORT] {rel_path}:{lineno} imports "
                        f"'mxy.{alias.name}' outside mxy.core"
                    )
        if is_init:
            return
        if any(s[:1].isupper() for s in segs[2:]):
            violations.append(
                f"[DIRECT_CLASS_IMPORT] {rel_path}:{lineno} imports from "
                f"class module '{full_mod}'"
            )
            return
        for alias in aliases:
            if alias.name == "*" or alias.name[:1].isupper():
                violations.append(
                    f"[DIRECT_CLASS_IMPORT] {rel_path}:{lineno} imports "
                    f"symbol '{full_mod}.{alias.name}'"
                )

    def _checkImportNode(
        self,
        node: ast.AST,
        enclosing_pkg: Tuple[str, ...],
        own_sub: str,
        is_test: bool,
        is_init: bool,
        rel_path: str,
        violations: List[str],
    ) -> None:
        """Inspect a single ast.Import or ast.ImportFrom node."""
        if isinstance(node, ast.Import):
            for alias in node.names:
                segs = [s for s in alias.name.split(".") if s]
                if own_sub and segs[:3] == ["mxy", "mail", own_sub]:
                    violations.append(
                        f"[SELF_SUBPACKAGE_IMPORT] {rel_path}:{node.lineno} "
                        f"imports own subpackage 'mxy.mail.{own_sub}'"
                    )
                self._checkDottedImport(
                    alias.name, node.lineno, rel_path, is_init, violations
                )
            return
        if not isinstance(node, ast.ImportFrom):
            return
        if (
            not is_init
            and not is_test
            and node.level == 1
            and node.module
            and "." not in node.module
            and node.module[:1].isupper()
            and all(a.name != "*" for a in node.names)
        ):
            return
        full_mod = self._resolveFromModule(node, enclosing_pkg)
        f_segs = [s for s in full_mod.split(".") if s]
        if own_sub and (
            (
                f_segs == ["mxy", "mail"]
                and any(a.name == own_sub for a in node.names)
            )
            or f_segs[:3] == ["mxy", "mail", own_sub]
        ):
            violations.append(
                f"[SELF_SUBPACKAGE_IMPORT] {rel_path}:{node.lineno} "
                f"imports own subpackage 'mxy.mail.{own_sub}'"
            )
        if full_mod == "mxy" or full_mod.startswith("mxy."):
            self._checkFromWmc(
                full_mod, node.names, node.lineno, rel_path, is_init, violations
            )

    def checkImportTree(self, tree: ast.AST, rel_path: str) -> List[str]:
        """Inspect AST imports, leaf PackageExports, and self-subpkg rules."""
        violations: List[str] = []
        enclosing_pkg, is_test, is_init = self.enclosingContext(rel_path)
        if self._isLeafLibInit(
            enclosing_pkg, is_test, is_init
        ) and not self.hasPackageExports(tree):
            violations.append(
                f"[MISSING_PACKAGE_EXPORTS] {rel_path} must call "
                "PackageExports.bindPackage"
            )
        own_sub = self._ownSubpackage(enclosing_pkg, is_test, is_init)
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                self._checkImportNode(
                    node, enclosing_pkg, own_sub, is_test, is_init, rel_path, violations
                )
        return violations

    def checkClassSpanTree(
        self,
        tree: ast.AST,
        rel_path: str,
        max_span: Optional[int] = None,
        strict_span: Optional[bool] = None,
    ) -> List[str]:
        """Verify every AST ClassDef span stays within configured bounds."""
        violations: List[str] = []
        base_cap = self.max_class_span if max_span is None else int(max_span)
        use_strict = (
            self.strict_span if strict_span is None else bool(strict_span)
        )
        enclosing_pkg, is_test, _ = self.enclosingContext(rel_path)
        if (
            not use_strict
            and max_span is None
            and is_test
            and len(enclosing_pkg) == 2
        ):
            return violations
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef):
                continue
            end_ln = node.end_lineno or node.lineno
            span = end_ln - node.lineno + 1
            key = f"{rel_path}:{node.name}"
            cap = base_cap
            if (
                not use_strict
                and max_span is None
                and key in self.span_ratchets
            ):
                cap = min(self.span_ratchets[key], self.HARD_MAX_CLASS_SPAN)
            if span > cap:
                violations.append(
                    f"[CLASS_SPAN_EXCEEDED] {key} spans {span}L (max {cap}L)"
                )
        return violations

    def inspectImports(self, py_path: Path) -> List[str]:
        """Audit AST imports in py_path using cached AST parse."""
        rel, tree = self.parseFile(py_path)
        return self.checkImportTree(tree, rel)

    def inspectClassSpans(
        self,
        py_path: Path,
        max_span: Optional[int] = None,
        strict_span: Optional[bool] = None,
    ) -> List[str]:
        """Audit AST ClassDef spans in py_path using cached AST parse."""
        rel, tree = self.parseFile(py_path)
        return self.checkClassSpanTree(
            tree, rel, max_span=max_span, strict_span=strict_span
        )

    def auditSourceText(
        self,
        source_text: str,
        rel_path: str = "mail/lib/python/mxy/mail/core/Sample.py",
        max_span: Optional[int] = None,
        strict_span: bool = True,
    ) -> List[str]:
        """Audit an in-memory Python string for imports and ClassDef spans."""
        tree = ast.parse(source_text, filename=rel_path)
        return [
            *self.checkImportTree(tree, rel_path),
            *self.checkClassSpanTree(
                tree, rel_path, max_span=max_span, strict_span=strict_span
            ),
        ]
