"""Unit tests for mxy.mail.core.PromptCatalog snippet expansion and headers."""

import json
from pathlib import Path
import tempfile
import unittest

from mxy.mail import core  # Paths, ProjectConfig, PromptCatalog


class TestPromptCatalog(unittest.TestCase):
    """Verify snippet loading, macro hydration, schema body, and draft headers."""

    def _assertHas(self, needle: str, buf: str) -> None:
        """Assert needle appears in buf with bounded head preview diagnostics."""
        self.assertTrue(
            needle in buf,
            f"Missing {needle!r} in {len(buf)}B (head={buf[ : 120]!r})",
        )

    @staticmethod
    def _seedPrompts(root: Path) -> core.Paths:
        """Populate minimal config/prompts and snippets inside temp workspace."""
        prompts_dir = root / "config" / "prompts"
        snippets_dir = prompts_dir / "snippets"
        snippets_dir.mkdir(parents=True, exist_ok=True)
        (snippets_dir / "leaf_a.md").write_text("Alpha rule", encoding="utf-8")
        (snippets_dir / "nested_b.md").write_text(
            "Nested: {{SNIPPET:leaf_a}}", encoding="utf-8"
        )
        (snippets_dir / "rfq_quote_schema_usd.md").write_text(
            '"rfq_key": "<key>",\n"quoted_price_usd": 1000', encoding="utf-8"
        )
        (snippets_dir / "rfq_thread_summary_schema.md").write_text(
            '"rfq_key": "<key>",\n"through_message_id": "<id>"',
            encoding="utf-8",
        )
        (snippets_dir / "rfq_default_campaign_rule.md").write_text(
            "Campaign {{PROJECT_SLUG}} ({{REPORT_TITLE}})", encoding="utf-8"
        )
        (snippets_dir / "rfq_default_voice_rule.md").write_text(
            "Direct professional tone.", encoding="utf-8"
        )
        (snippets_dir / "rfq_capture_block_file.md").write_text(
            "Rule {{CAPTURE_RULE_NUM}} -> {{DRAFT_REL_PATH}}\n"
            "{{FIVE_TICKS}}text\n{{JSON_SCHEMA_BODY}}\n{{FIVE_TICKS}}",
            encoding="utf-8",
        )
        (snippets_dir / "rfq_scanned_pdf_alert.md").write_text(
            "SCANNED PDFS:\n{{SCANNED_PDF_BULLETS}}", encoding="utf-8"
        )
        (prompts_dir / "rfq_pending_draft_prompt.md").write_text(
            "# {{REPORT_TITLE_UPPER}} ({{THREAD_COUNT}} threads at {{SYNC_TIMESTAMP}})\n"
            "{{CAMPAIGN_RULES_BLOCK}}\n"
            "{{STYLE_RULE_NUM}}. {{EMAIL_VOICE_RULE}}\n"
            "{{PDF_RULE_NUM}}. Attach scanned PDFs.\n"
            "{{CAPTURE_BLOCK_SECTION}}",
            encoding="utf-8",
        )
        paths = core.Paths(projects_root=root, domain_project="demo")
        paths.ensureDirs()
        return paths

    def test_readSnippet(self) -> None:
        """Verify nested snippet expansion and cyclic macro failure guard."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = self._seedPrompts(root)
            cat = core.PromptCatalog(paths)
            self.assertEqual(cat.readSnippet("nested_b"), "Nested: Alpha rule")

            cyc_p = root / "config" / "prompts" / "snippets" / "cyc.md"
            cyc_p.write_text("Loop {{SNIPPET:cyc}}", encoding="utf-8")
            with self.assertRaises(ValueError):
                cat.readSnippet("cyc")

    def test_hydrateVars(self) -> None:
        """Verify readPrompt template loading and placeholder validation."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = self._seedPrompts(root)
            cat = core.PromptCatalog(paths)
            hydrated = cat.hydrateVars(
                "Fence={{THREE_TICKS}} Slug={{SLUG}}", {"SLUG": "demo"}
            )
            self._assertHas("Slug=demo", hydrated)
            with self.assertRaises(ValueError):
                cat.hydrateVars("Missing={{UNKNOWN_KEY}}", {})

    def test_renderJsonSchema(self) -> None:
        """Verify JSON schema hydration and manifest context rendering."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = self._seedPrompts(root)
            (root / "demo" / "data" / "demo_manifest.json").write_text(
                json.dumps(
                    {
                        "schema_version": "1.2",
                        "site_cad": {
                            "default_preset": "nw_grid",
                            "presets": ["nw_grid"],
                        },
                        "collections": {
                            "spec_vault": {"topics_dir": "demo/data/topics"}
                        },
                    }
                ),
                encoding="utf-8",
            )
            cat = core.PromptCatalog(paths)
            cfg = core.ProjectConfig.defaultForProject("demo")
            schema = cat.renderJsonSchema(cfg, "Best,\\nWade")
            self._assertHas('"project_slug": "demo"', schema)
            manifest_sec = cat.renderManifestSec()
            self._assertHas("nw_grid", manifest_sec)
            self._assertHas("spec_vault", manifest_sec)

    def test_renderDraftHeader(self) -> None:
        """Verify renderDraftHeader combines rules, manifest, PDFs, and notes."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = self._seedPrompts(root)
            cat = core.PromptCatalog(paths)
            cfg = core.ProjectConfig.defaultForProject("demo")
            header = cat.renderDraftHeader(
                cfg,
                updated_threads=[
                    ({"draft_prompt_rules": ["Check lead time."]}, [])
                ],
                now_str="2026-12-07 08:00",
                draft_rel_path="demo/data/mail/draft_output.json",
                scanned_pdf_alerts=["mail/data/_uid_attachments/1/scan.pdf"],
                notes="Verify delivery schedule",
            )
            self._assertHas("Check lead time.", header)
            self._assertHas("scan.pdf", header)
            self._assertHas("Verify delivery schedule", header)


if __name__ == "__main__":
    unittest.main()
