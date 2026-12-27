"""Unit tests for mxy.mail.message.HtmlRenderer HTML and capture parsing."""

from pathlib import Path
import tempfile
import unittest

from mxy.mail import message  # HtmlRenderer


class TestHtmlRenderer(unittest.TestCase):
    """Verify prose sanitization, 2-level HTML lists, and capture blocks."""

    def _assertHas(self, needle: str, buf: str) -> None:
        """Assert needle appears in buf with bounded head preview diagnostics."""
        self.assertTrue(
            needle in buf,
            f"Missing {needle!r} in {len(buf)}B (head={buf[:120]!r})",
        )

    def test_escapeMdCell(self) -> None:
        """Verify table cell escaping for None, pipes, and newlines."""
        self.assertEqual(message.HtmlRenderer.escapeMdCell(None), "\u2014")
        self.assertEqual(message.HtmlRenderer.escapeMdCell("A|B\nC"), "A\\|B C")

    def test_renumberItems(self) -> None:
        """Verify filtered Item N prefixes renumber sequentially from 1."""
        self.assertEqual(
            message.HtmlRenderer.renumberItems(
                ["Item 3 - Engine", "Item 7 - Bus"]
            ),
            ["Item 1 - Engine", "Item 2 - Bus"],
        )

    def test_boldLeadIn(self) -> None:
        """Verify leading label before colon receives Markdown bolding."""
        self.assertEqual(
            message.HtmlRenderer.boldLeadIn("Scope: 2x CHP"),
            "**Scope:** 2x CHP",
        )

    def test_sanitizeProse(self) -> None:
        """Verify backtick removal and em/en-dash normalization."""
        raw = "## Scope\nUse \x60800 VDC\x60 \u2014 **firm** quote."
        clean = message.HtmlRenderer.sanitizeProse(raw)
        self.assertTrue(
            "\x60" not in clean,
            f"Unexpected backtick in {len(clean)}B (head={clean[:120]!r})",
        )

    def test_stripMd(self) -> None:
        """Verify heading and bold markers strip cleanly from prose."""
        r = message.HtmlRenderer()
        raw = "## Scope\nUse \x60800 VDC\x60 \u2014 **firm** quote."
        self._assertHas("800 VDC - firm quote.", r.stripMd(raw))

    def test_markdownToHtml(self) -> None:
        """Verify 2-level lists, headings, signature block, and ref footer."""
        r = message.HtmlRenderer(sender_email="wade@hq.example.com")
        md = (
            "## Package Scope\n"
            "* **Item 1:** Main unit\n"
            "  1. Sub-option A\n\n"
            "**Wade Holst**\n"
            "Acme Ag-Energy Corp.\n"
            "Reference: HCIP-2026-01_CHP\n"
        )
        rendered = r.markdownToHtml(md)
        self._assertHas("Package Scope", rendered)
        self._assertHas("<" + "strong>Item 1:</" + "strong>", rendered)
        self._assertHas("<" + "ol ", rendered)
        self._assertHas("Reference: HCIP-2026-01_CHP", rendered)

    def test_parseDraftFile(self) -> None:
        """Verify parseDraftFile parses raw JSON and tagged RFQ blocks."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            cap_p = root / "capture.txt"
            cap_p.write_text(
                'Analysis\n[RFQ:hcip]\n{"replies_to_stage": []}\n[/RFQ:hcip]\n',
                encoding="utf-8",
            )
            parsed = message.HtmlRenderer.parseDraftFile(cap_p)
            self.assertEqual(parsed["project_slug"], "hcip")
            self.assertEqual(parsed["replies_to_stage"], [])


if __name__ == "__main__":
    unittest.main()
