"""Attachment text/table extractor with stdlib DOCX/PPTX and local PDF OCR."""

from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
import xml.etree.ElementTree as ET
import zipfile

from mxy.core import mail as common_mail  # AttachmentReader
from mxy.mail import core  # Paths


class DocExtractor:
    """Extracts text and tables from attachments with DOCX/PPTX and PDF OCR."""

    MACOS_VISION_OCR_SWIFT = r"""
import Foundation
import PDFKit
import Vision
import CoreGraphics

guard CommandLine.arguments.count > 1 else { exit(1) }
let url = URL(fileURLWithPath: CommandLine.arguments[1])
guard let doc = PDFDocument(url: url) else { exit(1) }
let maxPages = min(doc.pageCount, 15)
var allLines: [String] = []

for idx in 0..<maxPages {
    guard let page = doc.page(at: idx) else { continue }
    let bounds = page.bounds(for: .mediaBox)
    let scale: CGFloat = 2.0
    let width = max(Int(bounds.width * scale), 1)
    let height = max(Int(bounds.height * scale), 1)
    let colorSpace = CGColorSpaceCreateDeviceRGB()
    guard let ctx = CGContext(
        data: nil,
        width: width,
        height: height,
        bitsPerComponent: 8,
        bytesPerRow: 0,
        space: colorSpace,
        bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
    ) else { continue }
    ctx.setFillColor(CGColor(red: 1, green: 1, blue: 1, alpha: 1))
    ctx.fill(CGRect(x: 0, y: 0, width: width, height: height))
    ctx.saveGState()
    ctx.scaleBy(x: scale, y: scale)
    page.draw(with: .mediaBox, to: ctx)
    ctx.restoreGState()
    guard let cgImg = ctx.makeImage() else { continue }

    let req = VNRecognizeTextRequest()
    req.recognitionLevel = .accurate
    req.usesLanguageCorrection = true
    let handler = VNImageRequestHandler(cgImage: cgImg, options: [:])
    try? handler.perform([req])
    if let results = req.results {
        let pageText = results.compactMap { obs in obs.topCandidates(1).first?.string }.joined(separator: "\n")
        if !pageText.isEmpty {
            allLines.append("--- Page \(idx + 1) ---")
            allLines.append(pageText)
        }
    }
}
print(allLines.joined(separator: "\n"))
"""

    def __init__(
        self,
        cmd_runner: Optional[Callable[..., Any]] = None,
        which_fn: Optional[Callable[[str], Optional[str]]] = None,
        pdf_text_fn: Optional[Callable[[Path], str]] = None,
    ) -> None:
        """Bind optional subprocess, binary-lookup, and PDF-text seams."""
        self._cmd_runner = cmd_runner
        self._which_fn = which_fn
        self._pdf_text_fn = pdf_text_fn
        self._reader = common_mail.AttachmentReader(
            cmd_runner=self._cmd_runner,
            which_fn=self._which_fn,
            pdf_text_fn=self._pdf_text_fn,
        )

    def _which(self, binary: str) -> Optional[str]:
        """Resolve an external binary path via injected or stdlib lookup."""
        lookup = self._which_fn if self._which_fn is not None else shutil.which
        return lookup(binary)

    def _runCmd(self, cmd: Sequence[str], timeout: float = 30.0) -> Any:
        """Execute an external CLI command via the injected cmd_runner seam."""
        runner = (
            self._cmd_runner if self._cmd_runner is not None else subprocess.run
        )
        return runner(
            list(cmd),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )

    @staticmethod
    def _hasMinChars(text: str, threshold: int = 25) -> bool:
        """Return True when non-whitespace character count meets threshold."""
        return len(re.sub(r"\s+", "", text or "")) >= threshold

    @classmethod
    def extractDocx(cls, file_path: Path) -> str:
        """Extract paragraphs, tables, headers, and footers from a DOCX file."""
        if not file_path.exists() or file_path.stat().st_size == 0:
            return f"[Empty 0-byte DOCX attachment: {file_path.name}]"
        try:
            with zipfile.ZipFile(file_path, "r") as zf:
                names = set(zf.namelist())
                has_parts = "word/document.xml" in names or any(
                    re.match(r"^word/(?:header|footer)\d*\.xml\Z", n)
                    for n in names
                )
            if not has_parts:
                return (
                    "[Unrecognized DOCX structure (missing "
                    f"word/document.xml): {file_path.name}]"
                )
            combined = common_mail.AttachmentReader.extractDocx(file_path)
            if not combined:
                return (
                    "[Empty DOCX attachment (no extractable text): "
                    f"{file_path.name}]"
                )
            return combined[:20000]
        except (zipfile.BadZipFile, ET.ParseError, KeyError, OSError) as exc:
            return (
                f"[Corrupt or unreadable DOCX attachment "
                f"{file_path.name}: {exc}]"
            )

    @classmethod
    def extractPptx(cls, file_path: Path) -> str:
        """Extract ordered slide text, tables, and speaker notes from a PPTX."""
        if not file_path.exists() or file_path.stat().st_size == 0:
            return f"[Empty 0-byte PPTX attachment: {file_path.name}]"
        try:
            with zipfile.ZipFile(file_path, "r") as zf:
                has_slides = any(
                    re.match(r"^ppt/slides/slide\d+\.xml\Z", n)
                    for n in zf.namelist()
                )
            if not has_slides:
                return (
                    "[Unrecognized PPTX structure (missing "
                    f"ppt/slides/slide*.xml): {file_path.name}]"
                )
            combined = common_mail.AttachmentReader.extractPptx(file_path)
            combined = combined.replace("\nNotes: ", "\n[Speaker Notes]\n")
            if not combined:
                return (
                    "[Empty PPTX attachment (no extractable slide text): "
                    f"{file_path.name}]"
                )
            return combined[:25000]
        except (zipfile.BadZipFile, ET.ParseError, KeyError, OSError) as exc:
            return (
                f"[Corrupt or unreadable PPTX attachment "
                f"{file_path.name}: {exc}]"
            )

    def _ocrViaOcrmypdf(self, file_path: Path) -> str:
        """Run ocrmypdf sidecar OCR via common_mail.AttachmentReader."""
        if not self._which("ocrmypdf"):
            return ""
        scoped = common_mail.AttachmentReader(
            cmd_runner=self._cmd_runner,
            which_fn=lambda n: self._which(n) if n == "ocrmypdf" else None,
        )
        txt, _ = scoped.ocrPdf(file_path)
        return txt if self._hasMinChars(txt) else ""

    def _ocrViaTesseract(self, file_path: Path) -> str:
        """Run pdftoppm plus tesseract OCR via common_mail.AttachmentReader."""
        if not (self._which("pdftoppm") and self._which("tesseract")):
            return ""
        scoped = common_mail.AttachmentReader(
            cmd_runner=self._cmd_runner,
            which_fn=lambda n: (
                self._which(n) if n in ("pdftoppm", "tesseract") else None
            ),
        )
        txt, _ = scoped.ocrPdf(file_path)
        return txt if self._hasMinChars(txt) else ""

    def _ocrViaVision(self, file_path: Path) -> str:
        """Run macOS Swift Vision OCR fallback on Darwin hosts."""
        if not (sys.platform == "darwin" and self._which("swift")):
            return ""
        try:
            with tempfile.TemporaryDirectory() as td:
                swift_file = Path(td) / "vision_ocr.swift"
                swift_file.write_text(
                    self.MACOS_VISION_OCR_SWIFT, encoding="utf-8"
                )
                res = self._runCmd(
                    ["swift", str(swift_file), str(file_path)], timeout=45
                )
                txt = (getattr(res, "stdout", "") or "").strip()
                if self._hasMinChars(txt):
                    return txt
        except Exception:
            pass
        return ""

    def ocrPdf(self, file_path: Path) -> Tuple[str, Optional[str]]:
        """Attempt local PDF OCR and return (extracted_text, engine_name)."""
        txt = self._ocrViaOcrmypdf(file_path)
        if txt:
            return txt, "ocrmypdf"
        txt = self._ocrViaTesseract(file_path)
        if txt:
            return txt, "tesseract"
        txt = self._ocrViaVision(file_path)
        if txt:
            return txt, "macOS-Vision"
        return "", None

    @staticmethod
    def _extractTabular(
        file_path: Path, ext: str
    ) -> Tuple[str, Dict[str, object]]:
        """Extract Markdown tables from CSV or Excel workbooks."""
        flags: Dict[str, object] = {"zero_text_pdf": False, "ocr_engine": None}
        try:
            import pandas as pd

            if ext == ".csv":
                df = pd.read_csv(file_path)
                return df.to_markdown(index=False)[:20000], flags
            sheets = pd.read_excel(file_path, sheet_name=None)
            blocks = []
            for s_name, df in sheets.items():
                clean = df.dropna(how="all").dropna(axis=1, how="all")
                if not clean.empty:
                    try:
                        tbl_str = clean.to_markdown(index=False)
                    except Exception:
                        tbl_str = clean.to_string(index=False)
                    blocks.append(f"--- Sheet: {s_name} ---\n{tbl_str}")
            return "\n\n".join(blocks)[:20000], flags
        except Exception as exc:
            if ext == ".csv":
                raw = file_path.read_text(encoding="utf-8", errors="replace")
                return raw[:15000], flags
            return (
                f"[Excel Attachment saved to {file_path.name} "
                f"(install openpyxl: {exc})]",
                flags,
            )

    def _readPdfText(self, file_path: Path) -> str:
        """Read embedded PDF text via injected pdf_text_fn or pypdf."""
        if self._pdf_text_fn is not None:
            return str(self._pdf_text_fn(file_path) or "").strip()
        try:
            import pypdf

            reader = pypdf.PdfReader(str(file_path))
            return "\n".join(
                p.extract_text() or "" for p in reader.pages
            ).strip()
        except Exception:
            return ""

    def _extractPdf(self, file_path: Path) -> Tuple[str, Dict[str, object]]:
        """Extract text from PDF via pypdf, pdftotext, or local OCR."""
        base_flags: Dict[str, object] = {
            "zero_text_pdf": False,
            "ocr_engine": None,
        }
        if not file_path.exists() or file_path.stat().st_size == 0:
            return (
                f"[Empty 0-byte PDF attachment: {file_path.name}]",
                base_flags,
            )
        combined = self._readPdfText(file_path)
        if self._hasMinChars(combined):
            return combined[:20000], base_flags

        if self._which("pdftotext"):
            try:
                res = self._runCmd(
                    ["pdftotext", "-layout", str(file_path), "-"], timeout=15
                )
                out = (getattr(res, "stdout", "") or "").strip()
                if self._hasMinChars(out):
                    return out[:20000], base_flags
            except Exception:
                pass

        ocr_txt, ocr_engine = self.ocrPdf(file_path)
        if ocr_txt:
            return (
                f"[Local OCR ({ocr_engine}) from Scanned PDF "
                f"{file_path.name}]\n{ocr_txt[:20000]}",
                {"zero_text_pdf": False, "ocr_engine": ocr_engine},
            )
        return (
            "SCANNED IMAGE PDF (ZERO TEXT EXTRACTED) -- ATTACH "
            f"{file_path} DIRECTLY TO CHAT",
            {"zero_text_pdf": True, "ocr_engine": None},
        )

    def extractText(self, file_path: Path) -> Tuple[str, Dict[str, object]]:
        """Extract text or Markdown tables from file_path with OCR metadata."""
        ext = file_path.suffix.lower()
        base_flags: Dict[str, object] = {
            "zero_text_pdf": False,
            "ocr_engine": None,
        }
        if ext in (".txt", ".md", ".json"):
            raw, _ = self._reader.extractText(file_path)
            return raw[:15000], base_flags
        if ext == ".docx":
            return self.extractDocx(file_path), base_flags
        if ext == ".pptx":
            return self.extractPptx(file_path), base_flags
        if ext in (".xlsx", ".xls", ".csv"):
            return self._extractTabular(file_path, ext)
        if ext == ".pdf":
            return self._extractPdf(file_path)
        return f"[Binary Attachment saved to {file_path.name}]", base_flags

    def upgradePdfs(
        self, uid_cache: dict, paths: core.Paths, force_reocr: bool = False
    ) -> int:
        """Re-extract legacy PDF, DOCX, or PPTX stubs in uid_cache."""
        upgraded = 0
        raw_shared = getattr(paths, "sharedAttsDir", None)
        shared_dir = (
            raw_shared()
            if callable(raw_shared)
            else (raw_shared or paths.shared_attachments_dir)
        )
        for uid_str, parsed in uid_cache.get("uids", {}).items():
            for att in parsed.get("attachments", []):
                fname = str(att.get("filename", ""))
                f_low = fname.lower()
                old_txt = str(att.get("extracted_text", ""))
                is_pdf = f_low.endswith(".pdf") and (
                    old_txt.startswith("[PDF Attachment saved to ")
                    or (force_reocr and bool(att.get("zero_text_pdf", False)))
                )
                is_office = f_low.endswith((".docx", ".pptx")) and (
                    old_txt.startswith("[Binary Attachment saved to ")
                    or not old_txt.strip()
                )
                if not (is_pdf or is_office):
                    continue
                cand = paths.resolveAttachment(att, str(uid_str))
                if not cand.is_file() and fname:
                    fb = shared_dir / f"{uid_str}_{fname}"
                    if fb.is_file():
                        cand = fb
                if cand.is_file():
                    new_txt, meta = self.extractText(cand)
                    att["extracted_text"] = new_txt
                    att["zero_text_pdf"] = meta["zero_text_pdf"]
                    att["ocr_engine"] = meta["ocr_engine"]
                    upgraded += 1
        return upgraded
