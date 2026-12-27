"""Outbound prose sanitizer, 2-level Gmail HTML renderer, and draft loader."""

import json
from pathlib import Path
import re
from typing import Any, List, Optional, Sequence, Tuple

from mxy.core import mail as common_mail  # MimeCodec


class HtmlRenderer:
    """Sanitizes AI punctuation tells and compiles Markdown into Gmail HTML."""

    SECTION_HEADING_COLOR = "#5b21b6"
    DEFAULT_SENDER_EMAIL = "wade@hq.example.com"
    DEFAULT_SIGNATURE_EXACT = ("Wade Holst, Ph.D.", "Wade Holst")
    DEFAULT_SIGNATURE_PREFIXES = ("**Wade Holst",)
    DEFAULT_REF_PREFIXES = ("RFQ Reference:", "Reference:")

    def __init__(
        self,
        sender_email: str = "",
        signature_exact_matches: Optional[Sequence[str]] = None,
        signature_prefix_matches: Optional[Sequence[str]] = None,
        ref_labels: Optional[Sequence[str]] = None,
    ) -> None:
        """Configure sender email, signature markers, and reference labels."""
        self.sender_email = sender_email or self.DEFAULT_SENDER_EMAIL
        self.signature_exact_matches: Tuple[str, ...] = (
            tuple(signature_exact_matches)
            if signature_exact_matches is not None
            else self.DEFAULT_SIGNATURE_EXACT
        )
        self.signature_prefix_matches: Tuple[str, ...] = (
            tuple(signature_prefix_matches)
            if signature_prefix_matches is not None
            else self.DEFAULT_SIGNATURE_PREFIXES
        )
        if ref_labels is not None:
            norm_refs = tuple(
                f"{lbl.rstrip(':')}:"
                for lbl in ref_labels
                if str(lbl).strip()
            )
            self.ref_prefixes: Tuple[str, ...] = (
                norm_refs or self.DEFAULT_REF_PREFIXES
            )
        else:
            self.ref_prefixes = self.DEFAULT_REF_PREFIXES
        self._codec = common_mail.MimeCodec(
            sender_email=self.sender_email,
            signature_exact_matches=self.signature_exact_matches,
            signature_prefix_matches=self.signature_prefix_matches,
            ref_labels=self.ref_prefixes,
        )

    def _isSignatureOpener(self, stripped: str) -> bool:
        """Return True if stripped line opens the sender signature block."""
        if stripped in self.signature_exact_matches:
            return True
        return any(
            stripped.startswith(pref)
            for pref in self.signature_prefix_matches
        )

    def _isRefFooterLine(self, stripped: str) -> bool:
        """Return True if stripped line is a trailing reference footer."""
        return any(stripped.startswith(pref) for pref in self.ref_prefixes)

    def _hasRefFooter(self, clean_md: str) -> bool:
        """Return True if any line in clean_md starts with a ref prefix."""
        return any(
            self._isRefFooterLine(ln.strip()) for ln in clean_md.splitlines()
        )

    @staticmethod
    def escapeMdCell(val: Any) -> str:
        """Escape pipe and newline characters for Markdown table cells."""
        return common_mail.MimeCodec.escapeMdCell(val)

    @staticmethod
    def renumberItems(items_list: List[str]) -> List[str]:
        """Renumber filtered 'Item N' prefixes sequentially starting at 1."""
        renumbered: List[str] = []
        for idx, text in enumerate(items_list, 1):
            renumbered.append(
                re.sub(r"^Item\s+\d+", f"Item {idx}", text.strip())
            )
        return renumbered

    @staticmethod
    def boldLeadIn(text: str) -> str:
        """Bold leading label before colon or 'Item N -' when unbolded."""
        if "**" in text:
            return text
        m = re.match(r"^([^:]{3,220}:)(\s+.*)$", text)
        if m is not None:
            return f"**{m.group(1)}**{m.group(2)}"
        m_dash = re.match(
            r"^(Item\s+\d+\s*(?:\([^)]+\))?\s*-\s*)(\S.*)$", text
        )
        if m_dash is not None:
            return f"**{m_dash.group(1)}**{m_dash.group(2)}"
        return text

    @staticmethod
    def sanitizeProse(md_body: str) -> str:
        """Strip inline backticks and normalize em/en-dashes to hyphens."""
        return common_mail.MimeCodec.sanitizeProse(md_body)

    @staticmethod
    def formatInlineMd(escaped_text: str) -> str:
        """Convert **bold** spans to strong tags on HTML-escaped text."""
        return common_mail.MimeCodec.formatInlineMd(escaped_text)

    @staticmethod
    def classifyListLine(raw_line: str) -> Optional[Tuple[int, str, str]]:
        """Return (level, 'ul'|'ol', item_text) for list lines, or None."""
        return common_mail.MimeCodec.classifyListLine(raw_line)

    def markdownToHtml(self, md_body: str) -> str:
        """Convert Markdown prose into Gmail-safe HTML with 2-level lists."""
        return self._codec.markdownToHtml(md_body)

    def stripMd(self, md_body: str) -> str:
        """Sanitize outbound prose and strip Markdown headings and bolding."""
        return common_mail.MimeCodec.stripMd(md_body)

    @staticmethod
    def parseDraftFile(draft_file: Path) -> Any:
        """Load JSON draft_output.json or extract RFQ/JSON capture payload."""
        raw = draft_file.read_text(
            encoding="utf-8-sig", errors="replace"
        ).strip()
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            pass

        m_rfq = re.search(
            r"\[RFQ(?::([A-Za-z0-9_-]+))?\]\s*([\s\S]*?)\s*"
            r"\[/RFQ(?::[A-Za-z0-9_-]+)?\]",
            raw,
            re.IGNORECASE,
        )
        m_json = (
            None
            if m_rfq is not None
            else re.search(
                r"\[JSON\]\s*([\s\S]*?)\s*\[/JSON\]", raw, re.IGNORECASE
            )
        )
        if m_rfq is not None or m_json is not None:
            slug = (
                (m_rfq.group(1) or "").strip().lower()
                if m_rfq is not None
                else ""
            )
            inner = (
                m_rfq.group(2) if m_rfq is not None else m_json.group(1)  # type: ignore[union-attr]
            ).strip()
            ticks = "\x60" * 3
            if inner.startswith(ticks) and inner.endswith(ticks):
                inner = "\n".join(inner.splitlines()[1:-1]).strip()
            parsed = json.loads(inner)
            if (
                slug
                and isinstance(parsed, dict)
                and not str(parsed.get("project_slug") or "").strip()
            ):
                parsed = {"project_slug": slug, **parsed}
            return parsed

        raise ValueError(
            "Could not parse valid JSON or [RFQ]/[JSON] capture block from "
            f"{draft_file}"
        )

    # Backward-compatible snake_case aliases for CLI and monolith callers.
    _is_signature_opener = _isSignatureOpener
    _is_reference_footer_line = _isRefFooterLine
    _document_has_reference_footer = _hasRefFooter
    escape_md_cell = escapeMdCell
    renumber_items = renumberItems
    bold_lead_in = boldLeadIn
    sanitize_outbound_prose = sanitizeProse
    format_inline_md = formatInlineMd
    classify_list_line = classifyListLine
    markdown_to_gmail_html = markdownToHtml
    strip_md_formatting = stripMd
    parse_draft_payload_file = parseDraftFile
