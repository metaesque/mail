"""Unit tests for mxy.mail.message.DocExtractor."""

from pathlib import Path
import tempfile
from types import SimpleNamespace
from typing import Any, List
import unittest
from unittest import mock
import zipfile

from mxy.mail import core  # Paths
from mxy.mail import message  # DocExtractor


def _writeDocx(path: Path) -> None:
    """Create a minimal valid DOCX archive with header, paragraph, and table."""
    w_ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    hdr_xml = (
        f'<w:hdr xmlns:w="{w_ns}">'
        "<w:p><w:r><w:t>Vendor Proposal Header</w:t></w:r></w:p>"
        "</w:hdr>"
    )
    doc_xml = (
        f'<w:document xmlns:w="{w_ns}"><w:body>'
        "<w:p><w:r><w:t>Scope summary paragraph.</w:t></w:r></w:p>"
        "<w:tbl>"
        "<w:tr><w:tc><w:p><w:r><w:t>Item</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>Price</w:t></w:r></w:p></w:tc></w:tr>"
        "<w:tr><w:tc><w:p><w:r><w:t>2MW Gen</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>$420,000</w:t></w:r></w:p></w:tc></w:tr>"
        "</w:tbl>"
        "</w:body></w:document>"
    )
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("word/header1.xml", hdr_xml)
        zf.writestr("word/document.xml", doc_xml)


def _writePptx(path: Path) -> None:
    """Create a minimal valid PPTX archive with 1 slide and speaker notes."""
    p_ns = "http://schemas.openxmlformats.org/presentationml/2006/main"
    a_ns = "http://schemas.openxmlformats.org/drawingml/2006/main"
    slide_xml = (
        f'<p:sld xmlns:p="{p_ns}" xmlns:a="{a_ns}">'
        "<p:cSld><p:spTree><p:sp><p:txBody>"
        "<a:p><a:r><a:t>Modular Substation Deck</a:t></a:r></a:p>"
        "</p:txBody></p:sp></p:spTree></p:cSld></p:sld>"
    )
    notes_xml = (
        f'<p:notes xmlns:p="{p_ns}" xmlns:a="{a_ns}">'
        "<p:cSld><p:spTree><p:sp><p:txBody>"
        "<a:p><a:r><a:t>Lead time is 14 weeks EXW.</a:t></a:r></a:p>"
        "<a:p><a:r><a:t>1</a:t></a:r></a:p>"
        "</p:txBody></p:sp></p:spTree></p:cSld></p:notes>"
    )
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("ppt/slides/slide1.xml", slide_xml)
        zf.writestr("ppt/notesSlides/notesSlide1.xml", notes_xml)


class TestDocExtractor(unittest.TestCase):
    """Verify DOCX/PPTX extraction, injected subprocess OCR, and cache upgrades."""

    def test_extractDocx(self) -> None:
        """Verify DOCX headers, paragraphs, tables, and empty-file guard."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            docx_p = root / "quote.docx"
            _writeDocx(docx_p)
            text = message.DocExtractor.extractDocx(docx_p)
            self.assertTrue(
                "Vendor Proposal Header" in text
                and "Scope summary paragraph." in text
                and "| 2MW Gen | $420,000 |" in text,
                f"unexpected DOCX extract (head={text[:160]!r})",
            )
            empty_p = root / "empty.docx"
            empty_p.write_bytes(b"")
            empty_txt = message.DocExtractor.extractDocx(empty_p)
            self.assertTrue(
                "Empty 0-byte DOCX" in empty_txt,
                f"missing empty DOCX guard: {empty_txt!r}",
            )

    def test_extractPptx(self) -> None:
        """Verify PPTX slide text, speaker notes, and corrupt archive guard."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            pptx_p = root / "deck.pptx"
            _writePptx(pptx_p)
            text = message.DocExtractor.extractPptx(pptx_p)
            self.assertTrue(
                "--- Slide 1 ---" in text
                and "Modular Substation Deck" in text
                and "Lead time is 14 weeks EXW." in text,
                f"unexpected PPTX extract (head={text[:160]!r})",
            )
            bad_p = root / "corrupt.pptx"
            bad_p.write_bytes(b"not-a-zip")
            bad_txt = message.DocExtractor.extractPptx(bad_p)
            self.assertTrue(
                "Corrupt or unreadable PPTX" in bad_txt,
                f"missing corrupt PPTX guard: {bad_txt!r}",
            )

    def test_ocrPdf(self) -> None:
        """Verify OCR fallback order and injected cmd_runner execution."""
        seen_cmds: List[List[str]] = []

        def _fakeRunner(cmd: List[str], **_kw: Any) -> SimpleNamespace:
            seen_cmds.append(list(cmd))
            if cmd[0] == "ocrmypdf":
                sidecar_idx = cmd.index("--sidecar") + 1
                Path(cmd[sidecar_idx]).write_text(
                    "Budgetary gas CHP proposal total $950,000 USD",
                    encoding="utf-8",
                )
            return SimpleNamespace(stdout="", returncode=0)

        ext_ocr = message.DocExtractor(
            cmd_runner=_fakeRunner,
            which_fn=lambda name: f"/usr/bin/{name}" if name == "ocrmypdf" else None,
        )
        txt, engine = ext_ocr.ocrPdf(Path("/tmp/fake_scan.pdf"))
        self.assertEqual(engine, "ocrmypdf")
        self.assertTrue("$950,000" in txt, f"missing OCR text in {txt!r}")
        self.assertEqual(seen_cmds[0][0], "ocrmypdf")

        ext_fallback = message.DocExtractor()
        with mock.patch.object(
            ext_fallback, "_ocrViaOcrmypdf", return_value=""
        ), mock.patch.object(
            ext_fallback,
            "_ocrViaTesseract",
            return_value="Scanned quote total $95,000",
        ), mock.patch.object(
            ext_fallback, "_ocrViaVision", return_value=""
        ):
            txt2, engine2 = ext_fallback.ocrPdf(Path("/tmp/fake_scan.pdf"))
        self.assertEqual(engine2, "tesseract")
        self.assertTrue("$95,000" in txt2, f"missing OCR text in {txt2!r}")

    def test_extractText(self) -> None:
        """Verify plain text, binary fallback, and zero-text PDF without subprocesses."""
        ext = message.DocExtractor(
            cmd_runner=lambda _cmd, **_kw: SimpleNamespace(stdout="", returncode=0),
            which_fn=lambda _name: None,
            pdf_text_fn=lambda _path: "",
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            txt_p = root / "notes.txt"
            txt_p.write_text("Generator lead time: 18 weeks", encoding="utf-8")
            body, meta = ext.extractText(txt_p)
            self.assertEqual(body, "Generator lead time: 18 weeks")
            self.assertEqual(meta["zero_text_pdf"], False)

            bin_p = root / "cad.dwg"
            bin_p.write_bytes(b"\x00\x01\x02")
            bin_body, _ = ext.extractText(bin_p)
            self.assertTrue(
                "[Binary Attachment saved to cad.dwg]" in bin_body,
                f"unexpected binary fallback: {bin_body!r}",
            )

            pdf_p = root / "scan.pdf"
            pdf_p.write_bytes(b"%PDF-1.4\n%%EOF\n")
            pdf_body, pdf_meta = ext.extractText(pdf_p)
            self.assertTrue(pdf_meta["zero_text_pdf"])
            self.assertTrue(
                "SCANNED IMAGE PDF" in pdf_body,
                f"missing zero-text PDF alert: {pdf_body!r}",
            )

    def test_extractText_pdftotext(self) -> None:
        """Verify extractText delegates to injected cmd_runner for pdftotext."""
        seen: List[List[str]] = []

        def _fakeRun(cmd: List[str], **_kw: Any) -> SimpleNamespace:
            seen.append(list(cmd))
            return SimpleNamespace(
                stdout="Budgetary quote for 2MW gas CHP genset: $980,000 USD EXW",
                returncode=0,
            )

        ext = message.DocExtractor(
            cmd_runner=_fakeRun,
            which_fn=lambda name: "/usr/bin/pdftotext" if name == "pdftotext" else None,
            pdf_text_fn=lambda _path: "",
        )
        with tempfile.TemporaryDirectory() as tmp:
            pdf_p = Path(tmp).resolve() / "quote.pdf"
            pdf_p.write_bytes(b"%PDF-1.4\n%%EOF\n")
            body, meta = ext.extractText(pdf_p)
            self.assertEqual(meta["zero_text_pdf"], False)
            self.assertTrue("$980,000" in body, f"missing pdftotext body: {body!r}")
            self.assertEqual(seen[0][0], "pdftotext")

    def test_upgradePdfs(self) -> None:
        """Verify upgradePdfs re-extracts legacy DOCX and scanned PDF stubs."""
        ext = message.DocExtractor(
            which_fn=lambda _name: None, pdf_text_fn=lambda _path: ""
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = core.Paths(projects_root=root, domain_project="demo")
            paths.ensureDirs()
            docx_p = paths.sharedAttsDir / "42_spec.docx"
            _writeDocx(docx_p)
            uid_cache = {
                "uids": {
                    "42": {
                        "attachments": [
                            {
                                "filename": "spec.docx",
                                "saved_path": str(docx_p),
                                "extracted_text": (
                                    "[Binary Attachment saved to spec.docx]"
                                ),
                            }
                        ]
                    }
                }
            }
            count = ext.upgradePdfs(uid_cache, paths)
            self.assertEqual(count, 1)
            new_txt = uid_cache["uids"]["42"]["attachments"][0][
                "extracted_text"
            ]
            self.assertTrue(
                "Scope summary paragraph." in new_txt,
                f"expected upgraded DOCX text, got {new_txt[:120]!r}",
            )


if __name__ == "__main__":
    unittest.main()
