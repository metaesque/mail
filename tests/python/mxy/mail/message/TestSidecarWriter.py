"""Unit tests for mxy.mail.message.SidecarWriter."""

from pathlib import Path
import tempfile
import unittest

from mxy.mail import core  # Paths
from mxy.mail import message  # SidecarWriter


class TestSidecarWriter(unittest.TestCase):
    """Verify lossless attachment sidecars, sibling guards, and 16KB gate."""

    def test_sanitizeStem(self) -> None:
        """Verify stem sanitization strips .md, symbols, and reserved names."""
        self.assertEqual(
            message.SidecarWriter.sanitizeStem("Quote 2026 (Rev A).pdf"),
            "Quote_2026_Rev_A_.pdf".replace("_.pdf", "_.pdf"),
        )
        self.assertEqual(
            message.SidecarWriter.sanitizeStem("summary.md"),
            "att_summary",
        )
        self.assertEqual(
            message.SidecarWriter.sanitizeStem("   "),
            "attachment",
        )

    def test_assertNotSibling(self) -> None:
        """Verify reserved 5-file sibling filenames raise ValueError."""
        for reserved in core.Paths.SIBLING_FILENAMES:
            with self.assertRaises(ValueError):
                message.SidecarWriter.assertNotSibling(Path(f"/tmp/{reserved}"))
        message.SidecarWriter.assertNotSibling(Path("/tmp/_quote.pdf.md"))

    def test_resolveSidecarPath(self) -> None:
        """Verify idempotent reuse on matching SHA and disambiguation on diff."""
        with tempfile.TemporaryDirectory() as tmp:
            att_dir = Path(tmp).resolve() / "attachments"
            att_dir.mkdir(parents=True)
            sha_a = message.SidecarWriter.textDigest("Quote A")
            sha_b = message.SidecarWriter.textDigest("Quote B")

            p1 = message.SidecarWriter.resolveSidecarPath(
                att_dir, "quote.pdf", sha_a
            )
            self.assertEqual(p1.name, "_quote.pdf.md")
            doc_a = message.SidecarWriter.formatSidecarDoc(
                "quote.pdf", "Quote A", sha_a
            )
            message.SidecarWriter.writeAtomicSha256(p1, doc_a)

            p1_again = message.SidecarWriter.resolveSidecarPath(
                att_dir, "quote.pdf", sha_a
            )
            self.assertEqual(p1_again, p1)

            p2 = message.SidecarWriter.resolveSidecarPath(
                att_dir, "quote.pdf", sha_b
            )
            self.assertEqual(p2.name, f"_quote.pdf_{sha_b[:8]}.md")

    def test_writeSidecar(self) -> None:
        """Verify atomic SHA-256 sidecar write and YAML frontmatter metadata."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = core.Paths(projects_root=root, domain_project="demo")
            writer = message.SidecarWriter(paths=paths)
            att = {
                "filename": "spec.pdf",
                "extracted_text": "Line 1\r\nLine 2\r\n",
                "ocr_engine": "tesseract",
            }
            meta = writer.writeSidecar(
                "01_PWR__Acme", att, message_id="<m1@acme.test>"
            )
            sidecar_p = meta["sidecar_path"]
            self.assertIsNotNone(sidecar_p)
            assert sidecar_p is not None
            self.assertTrue(sidecar_p.is_file())
            self.assertTrue(meta["is_inlined"])
            self.assertEqual(meta["ocr_engine"], "tesseract")
            content = sidecar_p.read_text(encoding="utf-8")
            self.assertTrue(
                'filename: "spec.pdf"' in content
                and 'ocr_engine: "tesseract"' in content
                and "Line 1\nLine 2\n" in content,
                f"unexpected sidecar doc (head={content[:160]!r})",
            )

    def test_renderBlock_inline(self) -> None:
        """Verify <=16KB attachments inline text and zero-text PDFs alert."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = core.Paths(projects_root=root, domain_project="demo")
            writer = message.SidecarWriter(paths=paths)
            lines, meta = writer.renderBlock(
                "01_PWR__Acme",
                {"filename": "quote.txt", "extracted_text": "Total: $125,000"},
            )
            rendered = "\n".join(lines)
            self.assertTrue(meta["is_inlined"])
            self.assertTrue(
                "Sidecar Copy:" in rendered and "Total: $125,000" in rendered,
                f"missing inline content (head={rendered[:160]!r})",
            )

            z_lines, z_meta = writer.renderBlock(
                "01_PWR__Acme",
                {
                    "filename": "scan.pdf",
                    "extracted_text": "",
                    "zero_text_pdf": True,
                    "display_path": "mail/data/scan.pdf",
                },
            )
            z_text = "\n".join(z_lines)
            self.assertTrue(z_meta["zero_text_pdf"])
            self.assertTrue(
                "Scanned PDF Alert:" in z_text and "mail/data/scan.pdf" in z_text,
                f"missing scanned PDF alert: {z_text!r}",
            )

    def test_renderBlock_linked(self) -> None:
        """Verify >16KB attachments link sidecar with bounded head preview."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = core.Paths(projects_root=root, domain_project="demo")
            writer = message.SidecarWriter(paths=paths, inline_max_bytes=128)
            big_body = "\n".join(
                f"Row {idx:03d}: Transformer spec payload" for idx in range(40)
            )
            lines, meta = writer.renderBlock(
                "01_PWR__Acme",
                {"filename": "datasheet.pdf", "extracted_text": big_body},
            )
            rendered = "\n".join(lines)
            self.assertFalse(meta["is_inlined"])
            self.assertTrue(
                "Full Text Sidecar:" in rendered
                and "Head Preview:" in rendered
                and "Row 000:" in rendered
                and "Row 039:" not in rendered,
                f"unexpected linked block (head={rendered[:180]!r})",
            )

    def test_syncMessageAtts(self) -> None:
        """Verify syncMessageAtts writes sidecars and annotates att dicts."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = core.Paths(projects_root=root, domain_project="demo")
            writer = message.SidecarWriter(paths=paths)
            msgs = [
                {
                    "message_id": "<m9@acme.test>",
                    "attachments": [
                        {
                            "filename": "pricing.csv",
                            "extracted_text": "sku,price\ngen,420000\n",
                        }
                    ],
                }
            ]
            receipts = writer.syncMessageAtts("01_PWR__Acme", msgs)
            self.assertEqual(len(receipts), 1)
            att = msgs[0]["attachments"][0]
            self.assertEqual(att["sidecar_rel_path"], "attachments/_pricing.csv.md")
            self.assertTrue(Path(att["sidecar_path"]).is_file())
            self.assertTrue(att["is_inlined"])


if __name__ == "__main__":
    unittest.main()
