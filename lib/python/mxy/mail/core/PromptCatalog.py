"""On-disk config/prompts loader, snippet expander, and draft prompt builder."""

from pathlib import Path
import re
import sys
from typing import Any, Dict, List, Mapping, Optional, Sequence

_COMMON_LIB = Path(__file__).resolve().parents[6] / "core" / "lib" / "python"
if _COMMON_LIB.is_dir() and str(_COMMON_LIB) not in sys.path:
    sys.path.insert(0, str(_COMMON_LIB))

from mxy.core import workspace  # PromptLoader  # noqa: E402

from .Paths import Paths  # noqa: E402
from .ProjectConfig import ProjectConfig  # noqa: E402


class PromptCatalog:
    """Loads canonical RFQ prompt templates and snippets from config/prompts."""

    SNIPPET_MACRO_RE = re.compile(r"\{\{SNIPPET:([A-Za-z0-9_.-]+)\}\}")
    VAR_MACRO_RE = re.compile(r"\{\{([A-Z][A-Z0-9_]*)\}\}")
    BUILTIN_VARS: Dict[str, str] = {
        "FIVE_TICKS": "\x60" * 5,
        "FOUR_TICKS": "\x60" * 4,
        "THREE_TICKS": "\x60" * 3,
    }

    def __init__(self, paths: Paths) -> None:
        """Bind path resolver for workspace and fallback config/prompts dirs."""
        self.paths = paths

    def _candidateDirs(self) -> List[Path]:
        """Return ordered workspace and repo fallback config/prompts dirs."""
        dirs: List[Path] = [self.paths.promptsDir]
        repo_dir = self.paths.repoPromptsDir
        if repo_dir != self.paths.promptsDir:
            dirs.append(repo_dir)
        return dirs

    @staticmethod
    def _normalizeStem(name_or_stem: str) -> str:
        """Strip whitespace and optional trailing .md suffix from template."""
        return workspace.PromptLoader.normalizeStem(name_or_stem)

    def _mergedSnippets(self) -> Dict[str, str]:
        """Load raw snippet bodies with workspace promptsDir overriding repo."""
        merged: Dict[str, str] = {}
        for base in reversed(self._candidateDirs()):
            loader = workspace.PromptLoader(
                projects_root=self.paths.projects_root, prompts_dir=base
            )
            merged.update(loader.loadSnippets())
        return merged

    def readSnippet(self, snippet_name: str, expand_nested: bool = True) -> str:
        """Read config/prompts/snippets/stem.md and expand nested macros."""
        stem = self._normalizeStem(snippet_name)
        if not stem:
            raise ValueError("Empty snippet name.")
        for base in self._candidateDirs():
            cand = base / "snippets" / f"{stem}.md"
            if cand.is_file():
                raw = cand.read_text(encoding="utf-8").strip()
                return self.expandSnippets(raw) if expand_nested else raw
        raise FileNotFoundError(
            f"Missing required prompt snippet 'config/prompts/snippets/{stem}.md'."
        )

    def expandSnippets(self, raw_text: str, max_passes: int = 3) -> str:
        """Expand {{SNIPPET:name}} macros from config/prompts/snippets."""
        out = str(raw_text or "")
        for _ in range(max_passes):
            if not self.SNIPPET_MACRO_RE.search(out):
                return out

            def _repl(match: re.Match) -> str:
                return self.readSnippet(match.group(1), expand_nested=False)

            out = self.SNIPPET_MACRO_RE.sub(_repl, out)

        leftover = self.SNIPPET_MACRO_RE.search(out)
        if leftover is not None:
            macro = leftover.group(1)
            raise ValueError(
                f"Cyclic or unresolved prompt snippet '{{{{SNIPPET:{macro}}}}}'."
            )
        return out

    def readPrompt(self, prompt_name: str) -> str:
        """Read config/prompts/stem.md via PromptLoader with snippet overlay."""
        stem = self._normalizeStem(prompt_name)
        if not stem:
            raise ValueError("Empty prompt template name.")
        snippets = self._mergedSnippets()
        for base in self._candidateDirs():
            cand = base / f"{stem}.md"
            if cand.is_file():
                loader = workspace.PromptLoader(
                    projects_root=self.paths.projects_root, prompts_dir=base
                )
                raw = cand.read_text(encoding="utf-8").strip()
                return loader.expandSnippets(
                    raw, snippets=snippets, strict=True
                ).strip()
        raise FileNotFoundError(
            f"Missing required prompt template 'config/prompts/{stem}.md'."
        )

    @classmethod
    def extractSection(cls, markdown_text: str, section_title: str) -> str:
        """Extract trimmed Markdown beneath a level-2 ATX section heading."""
        pattern = (
            rf"^##[ \t]+{re.escape(section_title)}[ \t]*\n"
            r"([\s\S]*?)(?=^##[ \t]+|\Z)"
        )
        match = re.search(pattern, str(markdown_text or ""), re.MULTILINE)
        return (match.group(1) if match else str(markdown_text or "")).strip()

    @classmethod
    def hydrateVars(
        cls,
        template_text: str,
        variables: Optional[Mapping[str, Any]] = None,
    ) -> str:
        """Substitute UPPER_SNAKE_CASE placeholders or raise ValueError."""
        merged: Dict[str, str] = dict(cls.BUILTIN_VARS)
        if variables:
            for key, val in variables.items():
                merged[str(key)] = "" if val is None else str(val)
        try:
            return workspace.PromptLoader.hydrateTemplate(
                str(template_text or ""), variables=merged, strict=True
            )
        except KeyError as exc:
            raise ValueError(
                f"Unresolved prompt template placeholder {exc} in text."
            ) from exc

    def renderJsonSchema(
        self,
        config: ProjectConfig,
        signature_example: str,
    ) -> str:
        """Render Mode B draft_output.json schema from rfq_draft_json_schema."""
        quote_name = (
            "rfq_quote_schema_cad"
            if config.currency == "CAD"
            else "rfq_quote_schema_usd"
        )
        quote_lines = [
            f"      {ln.strip()}"
            for ln in self.readSnippet(quote_name).splitlines()
            if ln.strip()
        ]
        raw_doc = self.readPrompt("rfq_draft_json_schema")
        schema_sec = self.extractSection(raw_doc, "Draft Output JSON Schema")
        return self.hydrateVars(
            schema_sec,
            {
                "PROJECT_SLUG": config.project_slug,
                "SIGNATURE_EXAMPLE": signature_example,
                "QUOTE_SCHEMA_SNIPPET": "\n".join(quote_lines),
            },
        )

    def renderManifestSec(self) -> str:
        """Render discovered project manifest notes and spec index section."""
        manifest_path = self.paths.manifestPath
        raw_manifest = self.paths.loadManifest()
        if manifest_path is None or not raw_manifest:
            return ""
        summary = ProjectConfig.summarizeManifest(raw_manifest)
        if not summary.get("present"):
            return ""

        manifest_rel = self.paths.formatRel(manifest_path)
        ver = summary["schema_version"] or "1.0"
        lines: List[str] = [
            f"### DISCOVERED PROJECT MANIFEST ({manifest_rel} \u2022 v{ver}):"
        ]
        cad = summary.get("site_cad") or {}
        if cad.get("default_preset"):
            presets_joined = ", ".join(cad.get("presets") or ())
            qtr = cad.get("default_quarter", "")
            cnr = cad.get("default_corner", "")
            lines.append(
                f"* **Site CAD Registry:** default topology "
                f"{cad['default_preset']} ({qtr} {cnr}) \u2022 "
                f"topologies [{presets_joined}]"
            )
        for note in self.paths.manifestNotes():
            suffix = f" - {note['summary']}" if note["summary"] else ""
            lines.append(
                f"* **Authored Note ({note['id']}):** {note['rel_path']}{suffix}"
            )
        for spec_sec, spec_data in (summary.get("specs") or {}).items():
            joined = ", ".join(f"{k}={v}" for k, v in spec_data.items())
            lines.append(f"* **Declarative Spec ({spec_sec}):** {joined}")
        return "\n".join(lines)

    def _collectDraftRules(
        self, config: ProjectConfig, updated_threads: Sequence[Any]
    ) -> List[str]:
        """Collect deduplicated campaign and per-record draft prompt rules."""
        rules: List[str] = list(config.draft_prompt_rules)
        for item in updated_threads:
            rec = item[0] if isinstance(item, (tuple, list)) and item else item
            if isinstance(rec, dict):
                for extra in rec.get("draft_prompt_rules") or ():
                    clean_r = str(extra).strip()
                    if clean_r and clean_r not in rules:
                        rules.append(clean_r)
        if not rules:
            tpl = self.readSnippet("rfq_default_campaign_rule")
            rules = [
                self.hydrateVars(
                    tpl,
                    {
                        "PROJECT_SLUG": config.project_slug,
                        "REPORT_TITLE": config.report_title,
                    },
                )
            ]
        return rules

    def _buildCaptureBlock(
        self,
        config: ProjectConfig,
        draft_rel_path: str,
        capture_rule_num: int,
    ) -> str:
        """Hydrate Mode B JSON or FILE capture instructions block."""
        sig_example = (
            config.signature_example
            or "Best regards,\\n\\n**Wade Holst**\\n<Sender_Company>\\n"
            f"Phone: 415-779-2334\\nEmail: {config.gmail_user}"
        )
        schema_body = self.renderJsonSchema(config, sig_example)
        snippet_name = (
            "rfq_capture_block_json"
            if config.capture_channel in ("JSON", "RFQ")
            else "rfq_capture_block_file"
        )
        return self.hydrateVars(
            self.readSnippet(snippet_name),
            {
                "CAPTURE_RULE_NUM": str(capture_rule_num),
                "PROJECT_SLUG": config.project_slug,
                "DRAFT_REL_PATH": draft_rel_path,
                "JSON_SCHEMA_BODY": schema_body,
            },
        )

    def renderDraftHeader(
        self,
        config: ProjectConfig,
        updated_threads: Sequence[Any],
        now_str: str,
        draft_rel_path: str,
        scanned_pdf_alerts: Sequence[str] = (),
        notes: Optional[str] = None,
    ) -> str:
        """Hydrate rfq_pending_draft_prompt.md for PENDING_DRAFT_PROMPT.md."""
        rules = self._collectDraftRules(config, updated_threads)
        rules_block = "\n".join(
            f"{idx}. {rule_line}" for idx, rule_line in enumerate(rules, 1)
        )
        style_num = len(rules) + 1
        voice = config.email_voice_rule or self.readSnippet(
            "rfq_default_voice_rule"
        )
        capture_sec = self._buildCaptureBlock(
            config, draft_rel_path, style_num + 2
        )
        main_prompt = self.hydrateVars(
            self.readPrompt("rfq_pending_draft_prompt"),
            {
                "THREAD_COUNT": str(len(updated_threads)),
                "REPORT_TITLE": config.report_title,
                "REPORT_TITLE_UPPER": config.report_title.upper(),
                "SYNC_TIMESTAMP": now_str,
                "CAMPAIGN_RULES_BLOCK": rules_block,
                "STYLE_RULE_NUM": str(style_num),
                "EMAIL_VOICE_RULE": voice,
                "PDF_RULE_NUM": str(style_num + 1),
                "CAPTURE_BLOCK_SECTION": capture_sec,
            },
        )

        sections: List[str] = [main_prompt]
        manifest_sec = self.renderManifestSec()
        if manifest_sec:
            sections.append(manifest_sec)
        if scanned_pdf_alerts:
            bullets = "\n".join(
                f"* **ATTACH DIRECTLY TO CHAT:** {item}"
                for item in scanned_pdf_alerts
            )
            sections.append(
                self.hydrateVars(
                    self.readSnippet("rfq_scanned_pdf_alert"),
                    {"SCANNED_PDF_BULLETS": bullets},
                )
            )
        if notes:
            sections.append(f"### \U0001f4de GENERAL CONTEXT / NOTES:\n> {notes}")
        return "\n\n".join(sections)

    # Backward-compatible snake_case aliases for CLI and monolith callers.
    _candidate_dirs = _candidateDirs
    _normalize_stem = _normalizeStem
    read_snippet = readSnippet
    expand_snippets = expandSnippets
    read_prompt = readPrompt
    hydrate_vars = hydrateVars
    render_json_schema_body = renderJsonSchema
    render_manifest_context_section = renderManifestSec
    render_pending_draft_header = renderDraftHeader
