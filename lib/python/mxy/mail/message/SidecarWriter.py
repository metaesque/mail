"""Lossless attachment Markdown sidecar writer with 16,384-byte inline gate."""

import hashlib
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from mxy.mail import core  # Paths


class SidecarWriter:
    """Persists untruncated attachment sidecars and renders inline/link blocks."""

    INLINE_MAX_BYTES: int = 16384
    PREVIEW_MAX_LINES: int = 10
    PREVIEW_MAX_CHARS: int = 600
    RESERVED_SIBLINGS: Tuple[str, ...] = core.Paths.SIBLING_FILENAMES

    def __init__(
        self,
        paths: Optional[core.Paths] = None,
        inline_max_bytes: int = INLINE_MAX_BYTES,
    ) -> None:
        """Bind optional workspace Paths and inline UTF-8 byte ceiling."""
        self.paths = paths
        self.inline_max_bytes = max(int(inline_max_bytes), 1)

    @staticmethod
    def _normalizeText(raw_text: Any) -> str:
        """Normalize CRLF/CR line endings into LF without truncating content."""
        return str(raw_text or "").replace("\r\n", "\n").replace("\r", "\n")

    @classmethod
    def textDigest(cls, raw_text: Any) -> str:
        """Compute lowercase hex SHA-256 of line-normalized UTF-8 text."""
        norm = cls._normalizeText(raw_text)
        return hashlib.sha256(norm.encode("utf-8")).hexdigest()

    @classmethod
    def sanitizeStem(cls, raw_filename: str) -> str:
        """Sanitize attachment filename into a safe sidecar stem."""
        base = Path(str(raw_filename or "").strip()).name
        if base.lower().endswith(".md"):
            base = base[:-3]
        cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", base)
        cleaned = re.sub(r"_+", "_", cleaned).strip("._")
        if not cleaned:
            cleaned = "attachment"
        reserved_low = {s.lower() for s in cls.RESERVED_SIBLINGS}
        if f"{cleaned}.md".lower() in reserved_low:
            cleaned = f"att_{cleaned}"
        return cleaned

    @classmethod
    def assertNotSibling(cls, target_path: Path) -> None:
        """Raise ValueError if target_path collides with reserved siblings."""
        reserved_low = {s.lower() for s in cls.RESERVED_SIBLINGS}
        if target_path.name.lower() in reserved_low:
            raise ValueError(
                f"Attachment sidecar {target_path.name!r} collides with "
                "reserved 5-file vendor_threads sibling contract."
            )

    @classmethod
    def resolveSidecarPath(
        cls, att_dir: Path, raw_filename: str, sha256_hex: str
    ) -> Path:
        """Resolve idempotent or collision-disambiguated _stem.md path."""
        stem = cls.sanitizeStem(raw_filename)
        primary = att_dir / f"_{stem}.md"
        cls.assertNotSibling(primary)
        if not primary.is_file():
            return primary
        try:
            existing = primary.read_text(encoding="utf-8", errors="replace")
        except OSError:
            existing = ""
        marker = f"raw_text_sha256: {sha256_hex}"
        if marker in existing:
            return primary
        short_sha = sha256_hex[:8] or "collision"
        disambig = att_dir / f"_{stem}_{short_sha}.md"
        cls.assertNotSibling(disambig)
        return disambig

    @classmethod
    def formatSidecarDoc(
        cls,
        filename: str,
        raw_text: str,
        sha256_hex: str,
        ocr_engine: Optional[str] = None,
        message_id: str = "",
    ) -> str:
        """Format lossless YAML-headed Markdown sidecar with full body text."""
        norm = cls._normalizeText(raw_text)
        byte_len = len(norm.encode("utf-8"))
        line_cnt = len(norm.splitlines()) if norm else 0
        safe_name = str(filename or "attachment").replace('"', "'")
        safe_mid = str(message_id or "").replace('"', "'")
        ocr_val = f'"{ocr_engine}"' if ocr_engine else "null"
        header_lines = [
            "---",
            "schema_version: 1",
            f'filename: "{safe_name}"',
            f"extracted_bytes: {byte_len}",
            f"line_count: {line_cnt}",
            f"raw_text_sha256: {sha256_hex}",
            f"ocr_engine: {ocr_val}",
            f'message_id: "{safe_mid}"',
            "---",
            "",
        ]
        body = norm if norm.endswith("\n") else f"{norm}\n"
        return "\n".join(header_lines) + body

    @staticmethod
    def writeAtomicSha256(path: Path, content: str) -> str:
        """Write UTF-8 text atomically and verify on-disk SHA-256 digest."""
        path.parent.mkdir(parents=True, exist_ok=True)
        raw_bytes = content.encode("utf-8")
        expected_sha = hashlib.sha256(raw_bytes).hexdigest()
        tmp_path = path.with_name(f".{path.name}.tmp")
        tmp_path.write_bytes(raw_bytes)
        tmp_path.replace(path)
        actual_sha = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual_sha != expected_sha:
            raise IOError(
                f"SHA-256 verification failed for {path}: "
                f"expected {expected_sha}, got {actual_sha}"
            )
        return expected_sha

    @classmethod
    def buildPreview(cls, raw_text: str) -> str:
        """Extract deterministic head preview lines for oversized attachments."""
        norm = cls._normalizeText(raw_text).strip()
        if not norm:
            return ""
        kept: List[str] = []
        chars = 0
        for line in norm.splitlines():
            if len(kept) >= cls.PREVIEW_MAX_LINES:
                break
            next_len = chars + len(line) + (1 if kept else 0)
            if next_len > cls.PREVIEW_MAX_CHARS:
                rem = max(cls.PREVIEW_MAX_CHARS - chars, 0)
                if rem > 16:
                    kept.append(line[:rem] + "...")
                break
            kept.append(line)
            chars = next_len
        return "\n".join(kept)

    def _resolveAttDir(
        self, rfq_key: str, vendor_dir: Optional[Path]
    ) -> Optional[Path]:
        """Resolve vendor_threads/rfq_key/attachments directory when anchored."""
        if vendor_dir is not None:
            return Path(vendor_dir) / core.Paths.ATTACHMENTS_DIRNAME
        if self.paths is not None and str(rfq_key or "").strip():
            return self.paths.attachmentsDir(rfq_key)
        return None

    def writeSidecar(
        self,
        rfq_key: str,
        att: Mapping[str, Any],
        vendor_dir: Optional[Path] = None,
        message_id: str = "",
    ) -> Dict[str, Any]:
        """Persist untruncated extracted attachment text and return metadata."""
        fname = str(att.get("filename") or "attachment").strip() or "attachment"
        norm = self._normalizeText(att.get("extracted_text") or "")
        byte_size = len(norm.encode("utf-8"))
        line_cnt = len(norm.splitlines()) if norm else 0
        text_sha = self.textDigest(norm)
        ocr_eng = str(att.get("ocr_engine") or "").strip() or None
        zero_pdf = bool(att.get("zero_text_pdf", False))
        is_inlined = byte_size <= self.inline_max_bytes

        att_dir = self._resolveAttDir(rfq_key, vendor_dir)
        sidecar_p: Optional[Path] = None
        file_sha = ""
        stem = self.sanitizeStem(fname)
        rel_path = f"attachments/_{stem}.md"
        ws_rel = str(att.get("sidecar_workspace_rel") or rel_path)

        if norm and att_dir is not None:
            sidecar_p = self.resolveSidecarPath(att_dir, fname, text_sha)
            doc = self.formatSidecarDoc(
                fname,
                norm,
                text_sha,
                ocr_engine=ocr_eng,
                message_id=message_id,
            )
            file_sha = self.writeAtomicSha256(sidecar_p, doc)
            rel_path = f"attachments/{sidecar_p.name}"
            ws_rel = (
                self.paths.formatRel(sidecar_p)
                if self.paths is not None
                else rel_path
            )
        elif att.get("sidecar_rel_path"):
            rel_path = str(att["sidecar_rel_path"])

        return {
            "filename": fname,
            "sidecar_path": sidecar_p,
            "rel_path": rel_path if norm else "",
            "workspace_rel_path": ws_rel if norm else "",
            "byte_size": byte_size,
            "line_count": line_cnt,
            "raw_text_sha256": text_sha,
            "file_sha256": file_sha,
            "is_inlined": is_inlined,
            "ocr_engine": ocr_eng,
            "zero_text_pdf": zero_pdf,
        }

    def renderBlock(
        self,
        rfq_key: str,
        att: Mapping[str, Any],
        vendor_dir: Optional[Path] = None,
        message_id: str = "",
        use_workspace_rel: bool = False,
    ) -> Tuple[List[str], Dict[str, Any]]:
        """Render inline (<=16KB) or linked (>16KB) Markdown lines for att."""
        meta = self.writeSidecar(
            rfq_key, att, vendor_dir=vendor_dir, message_id=message_id
        )
        norm = self._normalizeText(att.get("extracted_text") or "")
        ocr_tag = f" [OCR via {meta['ocr_engine']}]" if meta["ocr_engine"] else ""
        link_p = (
            meta["workspace_rel_path"]
            if use_workspace_rel and meta["workspace_rel_path"]
            else meta["rel_path"]
        )
        lines: List[str] = [f"### Attachment: {meta['filename']}{ocr_tag}"]
        if meta["zero_text_pdf"] and not norm.strip():
            disp = str(att.get("display_path") or att.get("path") or meta["filename"])
            lines.append(
                f"* **Scanned PDF Alert:** Zero extractable text; inspect binary {disp}"
            )
            return lines, meta
        if not norm:
            return lines, meta

        if meta["is_inlined"]:
            if link_p:
                lines.append(
                    f"* **Sidecar Copy:** {link_p} "
                    f"({meta['byte_size']} B | SHA-256: {meta['raw_text_sha256'][:12]})"
                )
            lines.extend(["```text", norm.rstrip("\n"), "```"])
            return lines, meta

        lines.extend(
            [
                f"* **Full Text Sidecar:** {link_p}",
                f"* **Extracted Size:** {meta['byte_size']} bytes "
                f"({meta['line_count']} lines; inline threshold "
                f"{self.inline_max_bytes} bytes)",
                f"* **Raw-Text-SHA256:** {meta['raw_text_sha256']}",
            ]
        )
        preview = self.buildPreview(norm)
        if preview:
            lines.extend(["* **Head Preview:**", "```text", preview, "```"])
        return lines, meta

    def syncMessageAtts(
        self,
        rfq_key: str,
        messages: Sequence[dict],
        vendor_dir: Optional[Path] = None,
    ) -> List[Dict[str, Any]]:
        """Write lossless sidecars across messages and annotate att dicts."""
        receipts: List[Dict[str, Any]] = []
        for msg in messages or ():
            if not isinstance(msg, dict):
                continue
            mid = str(msg.get("message_id") or "")
            for att in msg.get("attachments") or ():
                if not isinstance(att, dict):
                    continue
                meta = self.writeSidecar(
                    rfq_key, att, vendor_dir=vendor_dir, message_id=mid
                )
                att["sidecar_rel_path"] = meta["rel_path"]
                att["sidecar_workspace_rel"] = meta["workspace_rel_path"]
                att["raw_text_sha256"] = meta["raw_text_sha256"]
                att["extracted_bytes"] = meta["byte_size"]
                att["is_inlined"] = meta["is_inlined"]
                if meta["sidecar_path"] is not None:
                    att["sidecar_path"] = str(meta["sidecar_path"])
                receipts.append(meta)
        return receipts
