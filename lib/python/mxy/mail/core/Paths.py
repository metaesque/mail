"""Zero-CWD path resolver isolating campaign state from engine UID caches."""

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .ProjectConfig import ProjectConfig


class Paths:
    """Resolves shared mail/data caches, prompts, and project/data/mail state."""

    CONFIG_FILENAME = "rfq_config.json"
    STATE_FILENAME = "rfq_dispatch_state.json"
    UID_CACHE_FILENAME = "rfq_uid_cache.json"
    QUOTES_LEDGER_FILENAME = "vendor_quotes_ledger.json"
    THREAD_SUMMARIES_FILENAME = "thread_summaries.json"
    CONTACTS_DIRNAME = "contacts"
    CONTACTS_LEDGER_FILENAME = "contacts_ledger.json"
    CONTACTS_SUMMARY_FILENAME = "CONTACTS_SUMMARY.md"
    DRAFT_OUTPUT_FILENAME = "draft_output.json"
    PENDING_PROMPT_FILENAME = "PENDING_DRAFT_PROMPT.md"
    STATUS_HTML_FILENAME = "STATUS_REPORT.html"
    NEXT_STEPS_MD_FILENAME = "NEXT_STEPS.md"
    NEXT_STEPS_JSON_FILENAME = "next_steps.json"
    TEMPLATE_FILENAME = "rfq_template.txt"
    VENDORS_FILENAME = "rfq_vendors.json"
    TRANSCRIPT_FILENAME = "transcript.md"
    LEGACY_THREAD_FILENAME = "thread.md"
    ANALYSIS_FILENAME = "analysis.md"
    SUMMARY_MD_FILENAME = "summary.md"
    DETAILS_FILENAME = "details.md"
    CONVERSATION_FILENAME = "conversation.md"
    CONTEXT_FILENAME = "context.md"
    ATTACHMENTS_DIRNAME = "attachments"
    SIBLING_FILENAMES: Tuple[str, ...] = (
        "transcript.md",
        "analysis.md",
        "summary.md",
        "details.md",
        "conversation.md",
    )

    MANIFEST_SPEC_KEYS = (
        "manifest_path",
        "topics_dir",
        "deliverables_dir",
        "source_json",
        "compiled_xlsx",
        "renders_dir",
        "gantt_json",
        "corp_dot",
        "schematic_dot",
    )

    WATCHLIST_FILENAME = "watchlist.json"

    def __init__(
        self,
        projects_root: Optional[Path] = None,
        domain_project: Optional[str] = None,
        explicit_data_dir: Optional[str] = None,
        state_in_domain_dir: Optional[bool] = None,
    ) -> None:
        """Anchor engine cache, config/prompts, and domain RFQ directories."""
        self._repo_projects_root: Path = Path(__file__).resolve().parents[6]
        self.projects_root: Path = (
            Path(projects_root).expanduser().resolve()
            if projects_root
            else self._repo_projects_root
        )
        self.rfq_project_root: Path = self.projects_root / "mail"
        self.engine_data_dir: Path = self.rfq_project_root / "data"

        if explicit_data_dir:
            self.domain_rfq_dir = self._resolveExplicitDir(explicit_data_dir)
            self.domain_project = (
                domain_project.strip()
                if domain_project
                else self._inferProject(self.domain_rfq_dir)
            )
        else:
            eff_proj = (domain_project or "project").strip() or "project"
            self.domain_project = eff_proj
            primary = (
                self.projects_root / eff_proj / "data" / "mail"
            ).resolve()
            legacy = (
                self.projects_root / eff_proj / "data" / "vendors"
            ).resolve()
            self.domain_rfq_dir = (
                primary if primary.is_dir() or not legacy.is_dir() else legacy
            )

        if state_in_domain_dir is not None:
            self.state_in_domain_dir: bool = bool(state_in_domain_dir)
        else:
            self.state_in_domain_dir = self._detectDomainState()

    def _resolveExplicitDir(self, explicit_data_dir: str) -> Path:
        """Normalize an explicit campaign data or data/rfq directory path."""
        cand = Path(explicit_data_dir).expanduser().resolve()
        if (
            (cand / self.VENDORS_FILENAME).exists()
            or (cand / self.CONFIG_FILENAME).exists()
            or cand.name in ("mail", "rfq", "vendors")
        ):
            return cand
        nested = cand / "mail"
        if (nested / self.VENDORS_FILENAME).exists() or (
            nested / self.CONFIG_FILENAME
        ).exists():
            return nested.resolve()
        return cand

    def _inferProject(self, rfq_dir: Path) -> str:
        """Infer project slug when explicit_data_dir lies under workspace."""
        try:
            rel = rfq_dir.resolve().relative_to(self.projects_root)
            if rel.parts:
                return rel.parts[0]
        except ValueError:
            pass
        return rfq_dir.name or "project"

    def _detectDomainState(self) -> bool:
        """Default mutable state isolation to True unless disabled in config."""
        cfg_file = self.domain_rfq_dir / self.CONFIG_FILENAME
        if cfg_file.is_file():
            try:
                raw = json.loads(cfg_file.read_text(encoding="utf-8"))
                if isinstance(raw, dict) and "state_in_domain_dir" in raw:
                    return bool(raw["state_in_domain_dir"])
            except (OSError, json.JSONDecodeError):
                pass
        return True

    @classmethod
    def discoverProjects(cls, projects_root: Path) -> List[str]:
        """Return sorted project slugs containing data/rfq/rfq_config.json."""
        root = Path(projects_root).expanduser().resolve()
        if not root.is_dir():
            return []
        found: List[str] = []
        for child in sorted(root.iterdir(), key=lambda p: p.name):
            if child.is_symlink() or not child.is_dir() or child.name.startswith((".", "_")):
                continue
            if (child / "data" / "mail" / cls.CONFIG_FILENAME).is_file():
                found.append(child.name)
        return found

    @property
    def promptsDir(self) -> Path:
        """Return workspace config/prompts directory for prompt templates."""
        return self.projects_root / "config" / "prompts"

    @property
    def repoPromptsDir(self) -> Path:
        """Return repository-anchored config/prompts fallback directory."""
        return self._repo_projects_root / "config" / "prompts"

    @property
    def activeStateDir(self) -> Path:
        """Return directory holding mutable campaign state and draft buffers."""
        if self.state_in_domain_dir:
            return self.domain_rfq_dir
        return self.engine_data_dir

    def ensureDirs(self) -> None:
        """Create required shared UID cache and campaign output directories."""
        for folder in (
            self.engine_data_dir,
            self.sharedAttsDir,
            self.domain_rfq_dir,
            self.promptsArchiveDir,
            self.vendorThreadsDir,
        ):
            folder.mkdir(parents=True, exist_ok=True)

    def missingFiles(self) -> List[Path]:
        """Return missing required per-project RFQ campaign input files."""
        required = (self.configPath, self.templatePath, self.vendorsJsonPath)
        return [p for p in required if not p.is_file()]

    @property
    def configPath(self) -> Path:
        """Return project/data/mail/rfq_config.json path."""
        return self.domain_rfq_dir / self.CONFIG_FILENAME

    @property
    def watchlistPath(self) -> Path:
        """Return project/data/mail/watchlist.json path."""
        return self.domain_rfq_dir / self.WATCHLIST_FILENAME

    watchlist_path = watchlistPath

    @property
    def templatePath(self) -> Path:
        """Return project/data/mail/rfq_template.txt path."""
        return self.domain_rfq_dir / self.TEMPLATE_FILENAME

    @property
    def vendorsJsonPath(self) -> Path:
        """Return project/data/mail/rfq_vendors.json path."""
        return self.domain_rfq_dir / self.VENDORS_FILENAME

    @property
    def domainDataDir(self) -> Path:
        """Return project/data directory anchoring manifests and specs."""
        if self.domain_rfq_dir.name in ("mail", "rfq", "vendors"):
            return self.domain_rfq_dir.parent
        cand = self.projects_root / self.domain_project / "data"
        return cand.resolve() if cand.is_dir() else self.domain_rfq_dir

    @property
    def manifestPath(self) -> Optional[Path]:
        """Discover optional project/data/*_manifest.json read-only."""
        d_dir = self.domainDataDir
        if not d_dir.is_dir():
            return None
        preferred = (
            d_dir / f"{self.domain_project}_manifest.json",
            d_dir / "project_manifest.json",
        )
        for cand in preferred:
            if cand.is_file():
                return cand.resolve()
        matches = sorted(
            d_dir.glob("*_manifest.json"), key=lambda item: item.name
        )
        for cand in matches:
            if (
                cand.is_file()
                and not cand.name.startswith(".")
                and not cand.name.endswith((".bak", ".tmp", ".prev.json"))
            ):
                return cand.resolve()
        return None

    def _resolveManifestRel(self, raw_rel: str) -> Path:
        """Resolve a workspace-relative or project-relative manifest path."""
        clean = str(raw_rel or "").strip()
        if not clean:
            return Path()
        ws_cand = (self.projects_root / clean).resolve()
        if ws_cand.exists():
            return ws_cand
        proj_cand = (self.domainDataDir.parent / clean).resolve()
        if proj_cand.exists():
            return proj_cand
        return ws_cand

    def loadManifest(self) -> Optional[Dict[str, Any]]:
        """Load optional per-project manifest JSON read-only when present."""
        m_path = self.manifestPath
        if m_path is None or not m_path.is_file():
            return None
        raw = json.loads(m_path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else None

    def manifestNotes(self) -> List[Dict[str, Any]]:
        """Return authored note descriptors from manifest collections.notes."""
        manifest = self.loadManifest()
        if not manifest:
            return []
        notes_cfg = (manifest.get("collections") or {}).get("notes") or {}
        if not isinstance(notes_cfg, dict):
            return []
        auto_hydrate = bool(notes_cfg.get("auto_hydrate", True))
        discovered: List[Dict[str, Any]] = []
        for entry in notes_cfg.get("items") or ():
            if not isinstance(entry, dict):
                continue
            raw_path = str(entry.get("path") or "").strip()
            if not raw_path:
                continue
            resolved = self._resolveManifestRel(raw_path)
            fmt = str(entry.get("format") or resolved.suffix.lstrip("."))
            discovered.append(
                {
                    "id": str(entry.get("id") or resolved.stem),
                    "rel_path": self.formatRel(resolved),
                    "abs_path": resolved,
                    "exists": resolved.is_file(),
                    "format": fmt,
                    "summary": str(entry.get("summary") or "").strip(),
                    "auto_hydrate": auto_hydrate,
                }
            )
        return discovered

    def manifestSpecs(self) -> List[Dict[str, Any]]:
        """Return declarative spec and CAD descriptors from manifest."""
        manifest = self.loadManifest()
        if not manifest:
            return []
        out: List[Dict[str, Any]] = []
        site_cad = manifest.get("site_cad")
        if isinstance(site_cad, dict):
            for out_rel in site_cad.get("compiled_outputs") or ():
                resolved = self._resolveManifestRel(str(out_rel))
                out.append(
                    {
                        "section": "site_cad",
                        "key": resolved.name,
                        "rel_path": self.formatRel(resolved),
                        "abs_path": resolved,
                        "exists": resolved.exists(),
                    }
                )
        collections = manifest.get("collections") or {}
        if not isinstance(collections, dict):
            return out
        for sec_name, sec_obj in collections.items():
            if sec_name == "notes" or not isinstance(sec_obj, dict):
                continue
            for key in self.MANIFEST_SPEC_KEYS:
                raw_val = str(sec_obj.get(key) or "").strip()
                if not raw_val:
                    continue
                resolved = self._resolveManifestRel(raw_val)
                out.append(
                    {
                        "section": str(sec_name),
                        "key": key,
                        "rel_path": self.formatRel(resolved),
                        "abs_path": resolved,
                        "exists": resolved.exists(),
                    }
                )
        return out

    @property
    def contactsDir(self) -> Path:
        """Return project/data/mail/contacts directory for category shards."""
        return self.domain_rfq_dir / self.CONTACTS_DIRNAME

    def shardPath(self, category: str) -> Path:
        """Return canonical project/data/mail/contacts/category.json path."""
        norm = ProjectConfig.validateCategory(category)
        return self.contactsDir / f"{norm}.json"

    def discoverShards(self) -> List[Path]:
        """Return sorted existing category JSON shards inside contactsDir."""
        c_dir = self.contactsDir
        if not c_dir.is_dir():
            return []
        out: List[Path] = []
        for p in sorted(c_dir.glob("*.json"), key=lambda item: item.name):
            if (
                p.is_file()
                and not p.name.startswith(".")
                and not p.name.endswith((".bak", ".tmp", ".prev.json"))
            ):
                out.append(p)
        return out

    @property
    def contactsLedgerPath(self) -> Path:
        """Return project/data/mail/contacts_ledger.json path."""
        return self.domain_rfq_dir / self.CONTACTS_LEDGER_FILENAME

    @property
    def contactsSumPath(self) -> Path:
        """Return project/data/mail/CONTACTS_SUMMARY.md path."""
        return self.domain_rfq_dir / self.CONTACTS_SUMMARY_FILENAME

    @property
    def summariesPath(self) -> Path:
        """Return project/data/mail/thread_summaries.json path."""
        return self.domain_rfq_dir / self.THREAD_SUMMARIES_FILENAME

    @property
    def legacyStatePath(self) -> Path:
        """Return legacy mail/data/rfq_dispatch_state.json migration path."""
        return self.engine_data_dir / self.STATE_FILENAME

    @property
    def stateSavePath(self) -> Path:
        """Return canonical target path for persisting dispatch state."""
        return self.activeStateDir / self.STATE_FILENAME

    @property
    def statePath(self) -> Path:
        """Return active project/data/mail/rfq_dispatch_state.json path."""
        return self.activeStateDir / self.STATE_FILENAME

    @property
    def uidCachePath(self) -> Path:
        """Return shared mail/data/rfq_uid_cache.json path."""
        eng = self.engine_data_dir / self.UID_CACHE_FILENAME
        dom = self.domain_rfq_dir / self.UID_CACHE_FILENAME
        if not eng.exists() and dom.exists():
            return dom
        return eng

    @property
    def sharedAttsDir(self) -> Path:
        """Return shared mail/data/_uid_attachments directory."""
        return self.engine_data_dir / "_uid_attachments"

    @property
    def promptsArchiveDir(self) -> Path:
        """Return prompts/archive directory inside activeStateDir."""
        return self.activeStateDir / "prompts" / "archive"

    @property
    def pendingPromptPath(self) -> Path:
        """Return PENDING_DRAFT_PROMPT.md path inside activeStateDir."""
        return self.activeStateDir / self.PENDING_PROMPT_FILENAME

    @property
    def draftOutputPath(self) -> Path:
        """Return draft_output.json path inside activeStateDir."""
        return self.activeStateDir / self.DRAFT_OUTPUT_FILENAME

    @property
    def quotesLedgerPath(self) -> Path:
        """Return project/data/mail/vendor_quotes_ledger.json path."""
        return self.domain_rfq_dir / self.QUOTES_LEDGER_FILENAME

    @property
    def outRfqsDir(self) -> Path:
        """Return project/data/mail/out_rfqs preview directory."""
        return self.domain_rfq_dir / "out_rfqs"

    @property
    def vendorThreadsDir(self) -> Path:
        """Return project/data/mail/vendor_threads directory."""
        return self.domain_rfq_dir / "vendor_threads"

    @property
    def dashboardPath(self) -> Path:
        """Return project/data/mail/STATUS_DASHBOARD.md path."""
        return self.domain_rfq_dir / "STATUS_DASHBOARD.md"

    @property
    def statusHtmlPath(self) -> Path:
        """Return project/data/mail/STATUS_REPORT.html path."""
        return self.domain_rfq_dir / self.STATUS_HTML_FILENAME

    @property
    def bounceReportPath(self) -> Path:
        """Return project/data/mail/BOUNCE_REPORT.md path."""
        return self.domain_rfq_dir / "BOUNCE_REPORT.md"

    @property
    def quotesVsBomPath(self) -> Path:
        """Return project/data/mail/VENDOR_QUOTES_VS_BOM.md path."""
        return self.domain_rfq_dir / "VENDOR_QUOTES_VS_BOM.md"

    @property
    def nextStepsMdPath(self) -> Path:
        """Return project/data/mail/NEXT_STEPS.md path."""
        return self.domain_rfq_dir / self.NEXT_STEPS_MD_FILENAME

    @property
    def nextStepsJsonPath(self) -> Path:
        """Return project/data/mail/next_steps.json path."""
        return self.domain_rfq_dir / self.NEXT_STEPS_JSON_FILENAME

    def resolveDraftFile(self, raw_arg: Optional[str] = None) -> Path:
        """Resolve draft JSON or capture path within explicit or state dir."""
        if not raw_arg:
            return self.draftOutputPath
        cand = Path(raw_arg).expanduser()
        if cand.is_absolute() or cand.exists():
            return cand.resolve()
        dom_cand = self.domain_rfq_dir / raw_arg
        if dom_cand.exists():
            return dom_cand.resolve()
        return (self.activeStateDir / raw_arg).resolve()

    def resolveAttachment(self, att: dict, uid_str: str) -> Path:
        """Self-heal cached attachment paths across legacy and shared dirs."""
        raw_p = str(att.get("path", "")).strip()
        if raw_p:
            p = Path(raw_p)
            if p.exists():
                return p
            for old_seg in (
                "/hcip/data/mail/vendor_threads/_uid_attachments/",
                "/hcip/data/vendors/vendor_threads/_uid_attachments/",
            ):
                if old_seg in raw_p:
                    remapped = Path(
                        raw_p.replace(old_seg, "/mail/data/_uid_attachments/")
                    )
                    if remapped.exists():
                        att["path"] = str(remapped)
                        return remapped

        fname = str(att.get("filename", "")).strip()
        if uid_str and fname:
            fallback = self.sharedAttsDir / str(uid_str) / fname
            if fallback.exists():
                att["path"] = str(fallback)
                return fallback

        return Path(raw_p) if raw_p else Path()

    def _threadDir(self, rfq_key: str) -> Path:
        """Validate rfq_key as a single safe segment under vendorThreadsDir."""
        clean = str(rfq_key or "").strip()
        if (
            not clean
            or clean in (".", "..")
            or "/" in clean
            or "\\" in clean
        ):
            raise ValueError(f"Invalid rfq_key path segment: {rfq_key!r}")
        return self.vendorThreadsDir / clean

    def siblingPath(self, rfq_key: str, name: str) -> Path:
        """Return validated 5-file sibling path inside vendor_threads/rfq_key."""
        clean_name = str(name or "").strip()
        if clean_name not in self.SIBLING_FILENAMES:
            allowed = ", ".join(self.SIBLING_FILENAMES)
            raise ValueError(
                f"Invalid vendor_threads sibling {name!r}; "
                f"expected one of: {allowed}"
            )
        return self._threadDir(rfq_key) / clean_name

    def transcriptPath(self, rfq_key: str) -> Path:
        """Return canonical vendor_threads/rfq_key/transcript.md path."""
        return self._threadDir(rfq_key) / self.TRANSCRIPT_FILENAME

    def threadPath(self, rfq_key: str) -> Path:
        """Return legacy vendor_threads/rfq_key/thread.md fallback path."""
        return self._threadDir(rfq_key) / self.LEGACY_THREAD_FILENAME

    def summaryMdPath(self, rfq_key: str) -> Path:
        """Return vendor_threads/rfq_key/summary.md executive brief path."""
        return self._threadDir(rfq_key) / self.SUMMARY_MD_FILENAME

    def _analysisPath(self, rfq_key: str) -> Path:
        """Return vendor_threads/rfq_key/analysis.md Layer-A dossier path."""
        return self._threadDir(rfq_key) / self.ANALYSIS_FILENAME

    def _detailsPath(self, rfq_key: str) -> Path:
        """Return vendor_threads/rfq_key/details.md Layer-B details path."""
        return self._threadDir(rfq_key) / self.DETAILS_FILENAME

    def _conversationPath(self, rfq_key: str) -> Path:
        """Return vendor_threads/rfq_key/conversation.md stitched path."""
        return self._threadDir(rfq_key) / self.CONVERSATION_FILENAME

    def _contextPath(self, rfq_key: str) -> Path:
        """Return optional vendor_threads/rfq_key/context.md path."""
        return self._threadDir(rfq_key) / self.CONTEXT_FILENAME

    def attachmentsDir(self, rfq_key: str) -> Path:
        """Return vendor_threads/rfq_key/attachments sidecar directory."""
        return self._threadDir(rfq_key) / self.ATTACHMENTS_DIRNAME

    def formatRel(self, path: Path) -> str:
        """Return path relative to projects_root when inside workspace."""
        try:
            return str(path.resolve().relative_to(self.projects_root))
        except ValueError:
            return str(path)

    # Backward-compatible snake_case method and property aliases.
    _infer_project_from_rfq_dir = _inferProject
    _detect_state_in_domain_dir = _detectDomainState
    _resolve_manifest_rel_path = _resolveManifestRel
    discover_rfq_projects = discoverProjects
    prompts_dir = promptsDir
    repo_prompts_dir = repoPromptsDir
    active_state_dir = activeStateDir
    ensure_dirs = ensureDirs
    missing_required_campaign_files = missingFiles
    config_path = configPath
    template_path = templatePath
    vendors_json_path = vendorsJsonPath
    domain_data_dir = domainDataDir
    project_manifest_path = manifestPath
    load_project_manifest = loadManifest
    discover_manifest_notes = manifestNotes
    discover_manifest_specs = manifestSpecs
    contacts_dir = contactsDir
    contact_shard_path = shardPath
    discover_contact_shards = discoverShards
    contacts_ledger_path = contactsLedgerPath
    contacts_summary_path = contactsSumPath
    thread_summaries_path = summariesPath
    legacy_engine_state_path = legacyStatePath
    dispatch_state_save_path = stateSavePath
    dispatch_state_path = statePath
    uid_cache_path = uidCachePath
    shared_attachments_dir = sharedAttsDir
    prompts_archive_dir = promptsArchiveDir
    pending_prompt_path = pendingPromptPath
    default_draft_output_path = draftOutputPath
    quotes_ledger_path = quotesLedgerPath
    out_rfqs_dir = outRfqsDir
    vendor_threads_dir = vendorThreadsDir
    status_dashboard_path = dashboardPath
    status_html_path = statusHtmlPath
    bounce_report_path = bounceReportPath
    quotes_vs_bom_path = quotesVsBomPath
    next_steps_md_path = nextStepsMdPath
    next_steps_json_path = nextStepsJsonPath
    resolve_draft_file = resolveDraftFile
    resolve_cached_attachment = resolveAttachment
    format_rel = formatRel
    sibling_path = siblingPath
    transcript_path = transcriptPath
    thread_path = threadPath
    summary_md_path = summaryMdPath
    attachments_dir = attachmentsDir
    analysisPath = _analysisPath
    summaryPath = summaryMdPath
    detailsPath = _detailsPath
    conversationPath = _conversationPath
    contextPath = _contextPath
    analysis_path = _analysisPath
    summary_path = summaryMdPath
    details_path = _detailsPath
    conversation_path = _conversationPath
    context_path = _contextPath
