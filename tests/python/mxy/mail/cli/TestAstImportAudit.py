"""Unit tests for mxy.mail.cli.AstImportAudit cached AST checks."""

import ast
from pathlib import Path
import tempfile
import unittest

from mxy.mail import cli  # AstImportAudit


class TestAstImportAudit(unittest.TestCase):
    """Verify AST parse caching, retired ref scans, imports, and spans."""

    def test_parseFile_cache(self) -> None:
        """Verify parseFile caches AST objects until clearCache is called."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            sample = root / "sample.py"
            sample.write_text("X = 1\n", encoding="utf-8")
            audit = cli.AstImportAudit(
                lambda p: p.resolve().relative_to(root).as_posix()
            )
            rel1, tree1 = audit.parseFile(sample)
            rel2, tree2 = audit.parseFile(sample)
            self.assertEqual(rel1, "sample.py")
            self.assertEqual(rel2, "sample.py")
            self.assertIs(tree1, tree2)

            audit.clearCache()
            _, tree3 = audit.parseFile(sample)
            self.assertIsNot(tree1, tree3)

    def test_hasPackageExports(self) -> None:
        """Verify PackageExports.bindPackage detection on parsed ASTs."""
        good = ast.parse(
            "from mxy.core import workspace as _w\n"
            "__all__, __getattr__, __dir__ = _w.PackageExports.bindPackage("
            "__name__, __path__, globals())\n"
        )
        bad = ast.parse("__all__ = []\n")
        self.assertTrue(cli.AstImportAudit.hasPackageExports(good))
        self.assertFalse(cli.AstImportAudit.hasPackageExports(bad))

    def test_scanRetiredRefs(self) -> None:
        """Verify cached retired shim and replaced class reference scanning."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            clean_p = root / "clean.py"
            clean_p.write_text("from mxy.mail import core\nx = core.Paths\n", "utf-8")
            dirty_p = root / "dirty.py"
            dirty_p.write_text(
                "from .OldClass import OldClass\n"
                'a = "mxy.mail.OldShim"\n'
                "b = rfq.OldShim\n"
                "c = mod.OldClass\n",
                encoding="utf-8",
            )
            audit = cli.AstImportAudit(
                lambda p: p.resolve().relative_to(root).as_posix()
            )
            self.assertEqual(
                audit.scanRetiredRefs(
                    [clean_p], {"OldShim"}, {"OldClass"}, "SHIM", "CLS"
                ),
                [],
            )
            errs = audit.scanRetiredRefs(
                [dirty_p], {"OldShim"}, {"OldClass"}, "SHIM", "CLS"
            )
            self.assertEqual(len(errs), 4)
            self.assertTrue(any("[SHIM]" in e for e in errs))
            self.assertTrue(any("[CLS]" in e for e in errs))

    def test_checkImportTree(self) -> None:
        """Verify sibling relative, self-subpackage, direct, and cross bans."""
        audit = cli.AstImportAudit(lambda p: p.as_posix())
        clean_tree = ast.parse(
            "from mxy.core import workspace\n"
            "from mxy.mail import core\n"
            "from .Parser import Parser\n"
        )
        self.assertEqual(
            audit.checkImportTree(
                clean_tree, "mail/lib/python/mxy/mail/cli/Sample.py"
            ),
            [],
        )
        bad_tree = ast.parse(
            "from mxy.mail import cli\n"
            "from mxy.mail.core import Paths\n"
            "from mxy import todo\n"
        )
        errs = audit.checkImportTree(
            bad_tree, "mail/lib/python/mxy/mail/cli/Sample.py"
        )
        self.assertTrue(any("[SELF_SUBPACKAGE_IMPORT]" in e for e in errs))
        self.assertTrue(any("[DIRECT_CLASS_IMPORT]" in e for e in errs))
        self.assertTrue(any("[CROSS_PROJECT_IMPORT]" in e for e in errs))

    def test_checkClassSpanTree(self) -> None:
        """Verify ClassDef span limit, ratchet override, and strict mode."""
        rel = "mail/lib/python/mxy/mail/cli/Tall.py"
        body = "\n".join(f"    A_{i} = {i}" for i in range(660))
        tree = ast.parse(f"class Tall:\n{body}\n", filename=rel)
        audit = cli.AstImportAudit(
            lambda p: p.as_posix(),
            span_ratchets={f"{rel}:Tall": 680},
            strict_span=False,
        )
        self.assertEqual(audit.checkClassSpanTree(tree, rel), [])
        strict_errs = audit.checkClassSpanTree(tree, rel, strict_span=True)
        self.assertEqual(len(strict_errs), 1)
        self.assertTrue("[CLASS_SPAN_EXCEEDED]" in strict_errs[0])

    def test_auditSourceText(self) -> None:
        """Verify combined import and span violations on in-memory source."""
        audit = cli.AstImportAudit(lambda p: p.as_posix())
        src = (
            "from mxy.mail.core import Paths\n"
            "class Huge:\n"
            + "\n".join(f"    V_{i} = {i}" for i in range(655))
            + "\n"
        )
        errs = audit.auditSourceText(src)
        self.assertTrue(any("[DIRECT_CLASS_IMPORT]" in e for e in errs))
        self.assertTrue(any("[CLASS_SPAN_EXCEEDED]" in e for e in errs))


if __name__ == "__main__":
    unittest.main()
