# mail Project Interface Index

Auto-generated interface index. Attach alongside CLI scripts or WORKSPACE_INTERFACE.md
so AI collaborators can pinpoint exact class files before requesting source.

## 1. CLI Entrypoints (bin/)

- See mail/docs/CLI.md and WORKSPACE_CLI.md for CLI flags, subcommands, and Make targets.
- Entrypoints (3): dispatch_rfqs.py, mail_hub.py, run_rfq_auto.py

## 2. Python Library Classes (lib/python/mxy/)

### mail/lib/python/mxy/mail/catalog/ContactDir.py (535 lines, 20,318 bytes | Test: OK (mail/tests/python/mxy/mail/catalog/TestContactDir.py))

- Summary: Unified multi-channel contact directory with collision and OPSEC guards.
- WMC Imports: mxy.core (workspace), mxy.mail (core)
- Class ContactDir - Bridges contact shards, ledger facts, and multi-channel handles.
  - __init__(self, paths: core.Paths, config: Optional[core.ProjectConfig] = None, catalog: Optional[PackageCatalog] = None, upsert_mgr: Optional[ContactUpserter] = None) -> None - Bind workspace paths, config, package catalog, and upserter.
  - handlesPath(self) -> Path - Return project/data/mail/metacomm/channel_handles.json path.
  - normalizeChannel(cls, raw_channel: str) -> str - Normalize and validate a channel identifier against CHANNELS.
  - normalizeHandle(cls, channel: str, raw_handle: str) -> str - Normalize a channel handle into canonical form or raise error.
  - loadOverlay(self) -> Dict[str, Dict[str, Any]] - Load per-contact handle overrides from channel_handles.json.
  - buildDir(self, include_vendors: bool = True, include_contacts: bool = True) -> Dict[str, Dict[str, Any]] - Compile unified contact records across shards, ledger, and handles.
  - upsertHandles(self, contact_key: str, handles: Optional[Mapping[str, Any]] = None, preferred_channel: Optional[str] = None, campaign_profile: Optional[str] = None, dossier_files: Optional[Sequence[str]] = None, name: str = '', primary_category: str = '', roles: Optional[Sequence[str]] = None) -> Dict[str, Any] - Validate and persist multi-channel handles without collisions.
  - resolveByHandle(self, channel: str, raw_handle: str, directory: Optional[Mapping[str, Dict[str, Any]]] = None) -> Optional[Dict[str, Any]] - Resolve an inbound (channel, handle) pair to its unique contact.
  - resolveTarget(self, contact_key: str, requested_channel: Optional[str] = None, directory: Optional[Mapping[str, Dict[str, Any]]] = None) -> Tuple[str, str, Dict[str, Any]] - Return (channel, handle, entry) for outbound routing on contact.

### mail/lib/python/mxy/mail/catalog/ContactUpserter.py (598 lines, 22,974 bytes | Test: OK (mail/tests/python/mxy/mail/catalog/TestContactUpserter.py))

- Summary: Sharded contact upserter, contacts_ledger store, and summary renderer.
- WMC Imports: mxy.mail (core), mxy.mail (message)
- Class ContactUpserter - Manages sharded contact upserts, call notes, and CONTACTS_SUMMARY.md.
  - __init__(self, paths: core.Paths, config: Optional[core.ProjectConfig] = None) -> None - Bind workspace path resolver and campaign configuration.
  - saveJsonAtomic(path: Path, payload: Any) -> None - Write JSON payload atomically via a .tmp sibling file.
  - appendNote(self, contact_key: str, note_text: str) -> Path - Write a timestamped note into vendor_threads/contact_key/calls/.
  - upsertContact(self, category: str, name: str, org: str = '', emails: Any = None, phones: str = '', roles: Any = None, person_id: str = '', opsec_note: str = '', opsec_tier: Optional[int] = None, nda_signed: Optional[bool] = None, note: str = '', initial_subject: str = '', initial_markdown: str = '', thread_query: str = '', extra_cc: Any = None, extra_domains: Any = None, sender_company: str = '', greeting: str = '', slug: str = '', key_override: str = '') -> Dict[str, Any] - Insert or update a contact across shards preserving person__slug.
  - applyUpserts(self, raw_contacts: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]] - Batch-apply contacts_to_upsert entries from a Mode B payload.
  - loadLedger(self) -> Dict[str, Any] - Load contacts_ledger.json from project/data/mail/.
  - mergeFacts(ledger: Dict[str, Any], facts_extracted: Sequence[Dict[str, Any]]) -> int - Merge facts_extracted entries from Mode B into contacts_ledger.
  - saveLedger(self, ledger: Dict[str, Any], all_records: Sequence[dict], state: Optional[dict] = None) -> Path - Persist contacts_ledger.json and render CONTACTS_SUMMARY.md.
  - writeSummary(self, all_records: Sequence[dict], ledger: Optional[Dict[str, Any]] = None, state: Optional[dict] = None) -> Path - Render CONTACTS_SUMMARY.md across non-BOM outreach contacts.

### mail/lib/python/mxy/mail/catalog/MimeBuilder.py (305 lines, 11,479 bytes | Test: OK (mail/tests/python/mxy/mail/catalog/TestMimeBuilder.py))

- Summary: RFQ address parser, BOM metadata lookup, unfolded MIME builder, and previewer.
- WMC Imports: mxy.core (mail), mxy.mail (core)
- Class MimeBuilder - Builds validated multipart RFQ MIME messages, queries, and preview files.
  - parseEmails(raw_val: Any) -> List[str] - Extract deduplicated lowercase email addresses from raw input.
  - parseDomains(cls, raw_domains: Any, config: Optional[core.ProjectConfig] = None) -> List[str] - Extract non-consumer corporate domains from a string or iterable.
  - vendorEmails(cls, vendor: dict) -> List[str] - Return configured active email addresses for a vendor or contact.
  - badEmails(cls, vendor: dict) -> List[str] - Return known bounced or invalid email addresses for a vendor entry.
  - extraCc(cls, category: dict, vendor: dict, sender_email: str = '') -> List[str] - Merge category-level and vendor-level extra CC addresses.
  - cleanSubjLabel(vendor: dict) -> str - Compute concise vendor label for per-vendor outbound subject lines.
  - mergeCc(cls, base_cc: str, extra_cc_list: List[str], exclude_addrs: List[str], sender_email: str = '') -> str - Combine base CC and extra CC addresses excluding To, bad, and self.
  - bomMeta(cls, record: dict, config: Optional[core.ProjectConfig] = None) -> dict - Return BOM IDs, USD/CAD baselines, and description for a record.
  - serializeMime(cls, msg: EmailMessage) -> bytes - Serialize EmailMessage with max_line_length 998 for clean headers.
  - buildMessage(cls, spec: Mapping[str, Any], clock_fn: Callable[[], float] = time.time) -> EmailMessage - Build unfolded RFC 5322 multipart EmailMessage from a plain DTO.
  - createMime(cls, record: dict, target_emails: List[str], config: Optional[core.ProjectConfig] = None) -> EmailMessage - Build validated multipart plain+HTML MIME email for target_emails.
  - externalQuery(cls, configured_emails: List[str], vendor_domains: List[str], gmail_label: str = '') -> str - Build Gmail X-GM-RAW query string for external organic threads.
  - previewExists(out_dir: Path, record: dict) -> bool - Return True when both .txt and .html preview files exist for record.
  - writePreviews(cls, out_dir: Path, record: dict, overwrite: bool = False) -> bool - Write local .txt and .html RFQ previews; return True if written.

### mail/lib/python/mxy/mail/catalog/PackageCatalog.py (535 lines, 22,914 bytes | Test: OK (mail/tests/python/mxy/mail/catalog/TestPackageCatalog.py))

- Summary: Project-agnostic RFQ package, vendor, and outreach record catalog.
- WMC Imports: mxy.mail (core), mxy.mail (message)
- Class PackageCatalog - Compiles rfq_config, template, vendors, and shards into RFQ records.
  - __init__(self, renderer: Optional[message.HtmlRenderer] = None, config: Optional[core.ProjectConfig] = None) -> None - Bind HTML renderer and campaign configuration instance.
  - defaultDeadline(ref_date: Optional[datetime.date] = None) -> str - Return closest Monday strictly more than four days after ref_date.
  - shortItemLabel(raw_item: str, fallback_num: int, max_len: int = 72) -> str - Extract concise scope title from a full RFQ item line.
  - normalizeBomItems(cls, cat: dict, all_items: Sequence[str], baseline_val: float = 0.0, currency: str = 'USD') -> List[dict] - Build 1-based per-item Predicted BOM metadata aligned to items.
  - extractBodyTmpl(template_text: str) -> str - Strip header metadata lines above 'Dear ' from rfq_template.txt.
  - personKey(slug_or_name: str, key_override: str = '') -> str - Return category-free person__slug key unless key_override is set.
  - parseRoles(raw_roles: Any) -> List[str] - Normalize comma-delimited or iterable roles into category slugs.
  - filterByCategory(records: Sequence[dict], category: Optional[str]) -> List[dict] - Filter records where normalized category matches primary or roles.
  - filterByRegex(records: Sequence[dict], pattern: Optional[str]) -> List[dict] - Filter records matching pattern on any identifier field or metadata.
  - bomMeta(record: dict, config: Optional[core.ProjectConfig] = None) -> dict - Return BOM IDs, USD/CAD baselines, and description for a record.
  - createMime(record: dict, target_emails: List[str], config: Optional[core.ProjectConfig] = None) -> EmailMessage - Build validated multipart plain+HTML MIME email for target_emails.
  - writePreviews(out_dir: Path, record: dict, overwrite: bool = False) -> bool - Write local .txt and .html RFQ previews; return True if written.
  - buildContacts(self, contacts_dir: Optional[Path], self_test: bool = False, cc_override: Optional[str] = None, existing_keys: Optional[Sequence[str]] = None) -> List[dict] - Load per-category contacts/*.json shards into validated records.
  - buildMessages(self, template_path: Path, json_path: Path, override_company: Optional[str] = None, self_test: bool = False, quote_deadline: str = '', cc_addr: Optional[str] = None, include_contacts: bool = True, contacts_dir: Optional[Path] = None) -> List[dict] - Compile all package, vendor, and optional contact shard records.

### mail/lib/python/mxy/mail/catalog/PartyInspector.py (606 lines, 23,004 bytes | Test: OK (mail/tests/python/mxy/mail/catalog/TestPartyInspector.py))

- WMC Imports: mxy.core (log), mxy.mail (core), mxy.mail (dispatch), mxy.mail (status)
- Class PartyInspector - Formats counterparty directories, inspects timelines, and parks threads.
  - __init__(self, paths: core.Paths, store: core.StateStore, config: Optional[core.ProjectConfig] = None) -> None - Bind workspace path resolver, state store, config, and stitcher.
  - formatDirectory(records: Sequence[dict], project_slug: str = '') -> str - Render grouped backtick-free directory of counterparties.
  - resolveSingle(cls, records: Sequence[dict], query: Optional[str], project_slug: str = '', subcommand: str = 'log') -> dict - Resolve query to one counterparty record or raise ValueError.
  - latestTargetId(t_st: Mapping[str, Any], call_logs: Sequence[dict]) -> str - Return latest actionable inbound Message-ID or call-log filename.
  - ackParty(self, record: dict, state: dict, reason: str = '', unack: bool = False, now_str: Optional[str] = None) -> Dict[str, Any] - Mark counterparty thread COMPLETE_FOR_NOW or reopen when unack.
  - resolveTranscriptPath(self, rfq_key: str) -> Path - Return transcript.md when present, else legacy thread.md fallback.
  - readTranscript(self, rfq_key: str) -> str - Read transcript.md text with fallback to legacy thread.md.
  - formatDetail(self, record: dict, state: dict, uid_cache: Optional[dict] = None, ledger: Optional[dict] = None, contacts_ledger: Optional[dict] = None, summaries_payload: Optional[dict] = None, include_bodies: bool = False) -> str - Render complete multi-thread metadata, summary, emails, and calls.

### mail/lib/python/mxy/mail/catalog/ProfileCatalog.py (443 lines, 16,647 bytes | Test: OK (mail/tests/python/mxy/mail/catalog/TestProfileCatalog.py))

- Summary: Pluggable MetaComm campaign profiles with dossier hooks and OPSEC gates.
- WMC Imports: mxy.core (workspace), mxy.mail (core), mxy.mail (message)
- Class ProfileCatalog - Loads built-in and custom campaign profiles with dossier OPSEC gates.
  - __init__(self, paths: core.Paths, config: Optional[core.ProjectConfig] = None, renderer: Optional[message.HtmlRenderer] = None) -> None - Bind workspace path resolver, campaign config, and prose renderer.
  - profilesPath(self) -> Path - Return project/data/mail/campaign_profiles.json path.
  - builtinProfiles(cls) -> Dict[str, Dict[str, Any]] - Return neutral built-in campaign profile descriptors.
  - loadProfiles(self) -> Dict[str, Dict[str, Any]] - Return merged built-in profiles and campaign_profiles overrides.
  - getProfile(self, profile_id: str) -> Dict[str, Any] - Lookup a single campaign profile by slug or raise ValueError.
  - saveProfile(self, profile_id: str, spec: Mapping[str, Any]) -> Path - Validate and persist a project-scoped campaign profile override.
  - resolveHooks(self, raw_hooks: Sequence[str]) -> List[Dict[str, Any]] - Resolve Story Weaver dossier context hooks inside workspace bounds.
  - validateOutbound(self, profile_id: str, contact: Mapping[str, Any], subject: str = '', body: str = '') -> Dict[str, Any] - Sanitize prose and enforce strictest-union contact/profile OPSEC.
  - renderDraft(self, profile_id: str, contact: Mapping[str, Any], variables: Optional[Mapping[str, Any]] = None, extra_hooks: Sequence[str] = ()) -> Dict[str, Any] - Hydrate a campaign profile draft with hooks and verify OPSEC.

### mail/lib/python/mxy/mail/catalog/ShardLoader.py (449 lines, 18,041 bytes | Test: OK (mail/tests/python/mxy/mail/catalog/TestShardLoader.py))

- Summary: Sharded outreach contact loader, slug normalizer, and record filter.
- WMC Imports: mxy.mail (core), mxy.mail (message)
- Class ShardLoader - Loads contacts/*.json shards into OPSEC-validated outreach records.
  - __init__(self, renderer: Optional[message.HtmlRenderer] = None, config: Optional[core.ProjectConfig] = None) -> None - Bind HTML renderer and project configuration for shard compilation.
  - normalizeSlug(raw_text: str) -> str - Convert a person or entity name into a lowercase underscore slug.
  - personKey(cls, slug_or_name: str, key_override: str = '') -> str - Return category-free person__slug key unless key_override is set.
  - parseRoles(raw_roles: Any) -> List[str] - Normalize comma-delimited or iterable roles into category slugs.
  - filterByCategory(cls, records: Sequence[dict], category: Optional[str]) -> List[dict] - Filter records where normalized category matches primary or roles.
  - compileRegex(pattern: Optional[str]) -> Optional[Pattern[str]] - Compile case-insensitive regex for --only or raise ValueError.
  - filterByRegex(cls, records: Sequence[dict], pattern: Optional[str]) -> List[dict] - Filter records matching pattern on any identifier field or metadata.
  - parseShard(shard_path: Path) -> Tuple[str, List[dict]] - Parse contacts/category.json shard supporting object or list root.
  - buildContacts(self, contacts_dir: Optional[Path], self_test: bool = False, cc_override: Optional[str] = None, existing_keys: Optional[Sequence[str]] = None) -> List[dict] - Load per-category contacts/*.json shards into validated records.

### mail/lib/python/mxy/mail/cli/AstImportAudit.py (389 lines, 14,377 bytes | Test: OK (mail/tests/python/mxy/mail/cli/TestAstImportAudit.py))

- Summary: Cached AST import, retired-reference, and ClassDef span auditor.
- Class AstImportAudit - Validates mxy.mail AST imports, retired refs, and spans with caching.
  - __init__(self, rel_fn: Callable[[Path], str], span_ratchets: Optional[Mapping[str, int]] = None, max_class_span: int = DEFAULT_MAX_CLASS_SPAN, strict_span: bool = False) -> None - Bind path formatter, span ratchets, ceiling, and empty AST cache.
  - clearCache(self) -> None - Clear cached parsed AST entries before a fresh full-tree audit.
  - parseFile(self, py_path: Path) -> Tuple[str, ast.AST] - Parse py_path once and return cached (rel_path, ast.AST) tuple.
  - hasPackageExports(tree: ast.AST) -> bool - Return True when AST calls PackageExports.bindPackage.
  - enclosingContext(rel_path: str) -> Tuple[Tuple[str, ...], bool, bool] - Infer (enclosing_pkg_parts, is_test, is_init) from rel_path.
  - scanRetiredRefs(self, scan: Sequence[Path], retired_shims: Set[str], retired_cls: Set[str], shim_tag: str, cls_tag: str) -> List[str] - Scan Python files via cached AST for retired shim or class refs.
  - checkImportTree(self, tree: ast.AST, rel_path: str) -> List[str] - Inspect AST imports, leaf PackageExports, and self-subpkg rules.
  - checkClassSpanTree(self, tree: ast.AST, rel_path: str, max_span: Optional[int] = None, strict_span: Optional[bool] = None) -> List[str] - Verify every AST ClassDef span stays within configured bounds.
  - inspectImports(self, py_path: Path) -> List[str] - Audit AST imports in py_path using cached AST parse.
  - inspectClassSpans(self, py_path: Path, max_span: Optional[int] = None, strict_span: Optional[bool] = None) -> List[str] - Audit AST ClassDef spans in py_path using cached AST parse.
  - auditSourceText(self, source_text: str, rel_path: str = 'mail/lib/python/mxy/mail/core/Sample.py', max_span: Optional[int] = None, strict_span: bool = True) -> List[str] - Audit an in-memory Python string for imports and ClassDef spans.

### mail/lib/python/mxy/mail/cli/CyclePackager.py (639 lines, 28,385 bytes | Test: OK (mail/tests/python/mxy/mail/cli/TestCyclePackager.py))

- Summary: One-command Gemini RFQ cycle packager and cockpit/prep-cycle CLI router.
- WMC Imports: mxy.core (workspace), mxy.mail (core), mxy.mail (message), mxy.mail (status), mxy.core (mail)
- Class CyclePackager - Packages actionable RFQ prompts into HIGH-gear ATTACH specs.
  - __init__(self, paths: core.Paths, store: core.StateStore, config: Optional[core.ProjectConfig] = None, sync_runner: Optional[Callable[..., None]] = None) -> None - Bind workspace paths, state store, project config, and sync seam.
  - outputPath(self) -> Path - Return canonical domain output path for pending_gemini_cycle.json.
  - inspectPrompt(self, records: Sequence[dict], state: Mapping[str, Any]) -> Dict[str, Any] - Inspect dispatch state and PENDING_DRAFT_PROMPT.md for replies.
  - resolveContext(self, scanned_pdfs: Sequence[str] = (), include_prompt: bool = True) -> List[str] - Resolve existing governance, finance, NEXT_STEPS, and RFQ state files.
  - resolveTierSpec(cls, tier: Optional[str] = None) -> Dict[str, str] - Resolve validated tier routing dict ('standard' 4 Neon or 'frontier').
  - renderAlignmentBlock(self, records: Sequence[dict], state: Mapping[str, Any], ledger: Optional[Mapping[str, Any]] = None, now_ts: Optional[float] = None) -> str - Render zero-backtick v12 BOM line-item, 12-SKU, and NEXT_STEPS block.
  - enrichPrompt(self, records: Sequence[dict], state: Mapping[str, Any], ledger: Optional[Mapping[str, Any]] = None, now_ts: Optional[float] = None, dry_run: bool = False) -> str - Idempotently inject v12 BOM and NEXT_STEPS block into draft prompt.
  - buildAttachSpec(self, context_files: Sequence[str], inspection: Mapping[str, Any], tier: str = DEFAULT_TIER) -> Dict[str, Any] - Build HIGH-gear Mode B ATTACH composer specification via PromptLoader.
  - buildPayload(self, records: Sequence[dict], state: Mapping[str, Any], synced: bool = False, now_ts: Optional[float] = None, tier: str = DEFAULT_TIER) -> Dict[str, Any] - Build complete pending_gemini_cycle.json payload dictionary.
  - packageCycle(self, records: List[dict], all_records: List[dict], state: dict, uid_cache: dict, ledger: dict, run_sync: bool = False, output_path: Optional[Path] = None, sync_opts: Optional[Mapping[str, Any]] = None, now_ts: Optional[float] = None, tier: str = DEFAULT_TIER, dry_run: bool = False) -> Tuple[Path, Dict[str, Any]] - Optionally sync, enrich PENDING_DRAFT_PROMPT.md, and write cycle JSON.
  - syncCliFlags(cls, base_subcommands: Sequence[str], value_flags: Set[str]) -> Tuple[str, ...] - Register cockpit and prep-cycle subcommands and value flags.
  - registerCli(cls, parser: argparse.ArgumentParser, subparsers: Any, shared_factory: Callable[[], argparse.ArgumentParser], fmt_cls: Any, sub_epilog: Optional[str] = None) -> None - Attach cockpit and prep-cycle subparsers to main RFQ CLI parser.
  - dispatchCli(cls, args: argparse.Namespace, paths: core.Paths, cfg: core.ProjectConfig, store: core.StateStore, records: List[dict], all_records: List[dict], state: dict, uid_cache: dict, ledger: dict, sync_runner: Optional[Callable[..., None]] = None) -> Path - Execute cockpit or prep-cycle CLI subcommand and print receipt.

### mail/lib/python/mxy/mail/cli/CycleRunner.py (658 lines, 26,655 bytes | Test: OK (mail/tests/python/mxy/mail/cli/TestCycleRunner.py))

- Summary: Stateful Sync-to-Gemini-to-Gmail Draft pipeline orchestrator.
- WMC Imports: mxy.core (mail), mxy.core (workspace), mxy.mail (catalog), mxy.mail (core), mxy.mail (dispatch), mxy.mail (message), mxy.mail (status)
- Class CycleRunner - Orchestrates IMAP sync, loopback enqueue, ingest watch, and drafts.
  - __init__(self, paths: core.Paths, store: Optional[core.StateStore] = None, config: Optional[core.ProjectConfig] = None, packager: Optional[CyclePackager] = None, dispatcher: Optional[dispatch.DraftRunner] = None, cockpit_exporter: Optional[status.CockpitExporter] = None, records_loader: Optional[Callable[[], List[dict]]] = None, sync_runner: Optional[Callable[..., None]] = None, bridge_caller: Optional[BridgeCallerFn] = None, draft_stager: Optional[DraftStagerFn] = None, imap_factory: Optional[Callable[[], Any]] = None, bridge_url: str = DEFAULT_BRIDGE_URL, clock_fn: Callable[[], float] = time.time, sleep_fn: Callable[[float], None] = time.sleep) -> None - Bind RFQ workspace collaborators and injectable IO/clock seams.
  - statePath(self) -> Path - Return canonical domain path for auto_cycle_state.json.
  - loadState(self) -> Dict[str, Any] - Load persisted auto-cycle ledger dictionary or empty baseline.
  - saveState(self, payload: Mapping[str, Any]) -> Path - Persist auto_cycle_state.json atomically and return its path.
  - snapshotFile(file_path: Path) -> Dict[str, Any] - Return existence, size, mtime_ns, and SHA-256 digest for file.
  - loadRecords(self) -> List[dict] - Compile campaign vendor and outreach contact records.
  - enqueueCycle(self, attach_spec: Mapping[str, Any], timeout_sec: float = BRIDGE_TIMEOUT_SEC) -> Dict[str, Any] - POST HIGH-gear ATTACH spec to loopback /composer-queue.
  - awaitIngest(self, draft_file: Path, baseline: Mapping[str, Any], timeout_sec: float = DEFAULT_TIMEOUT_SEC, poll_interval_sec: float = DEFAULT_POLL_SEC) -> Dict[str, Any] - Poll draft_file until mtime/SHA-256 advances and JSON settles.
  - refreshCockpit(self, all_records: List[dict], state: dict, ledger: dict, role: str = 'root', stalled_days: int = 5, now_ts: Optional[float] = None) -> Dict[str, Any] - Write STATUS_DASHBOARD.md and cockpit_summary.json receipts.
  - applyDraft(self, draft_file: Optional[Path] = None, records: Optional[List[dict]] = None, state: Optional[dict] = None, ledger: Optional[dict] = None, overwrite: bool = False, dry_run: bool = False, role: str = 'root', stalled_days: int = 5, now_ts: Optional[float] = None) -> Dict[str, Any] - Validate draft_output.json pre-IMAP, stage drafts, and refresh.
  - runCycle(self, records: Optional[List[dict]] = None, run_sync: bool = False, enqueue: bool = True, await_ingest: bool = False, apply_draft: bool = False, refresh_cockpit: bool = False, draft_file: Optional[Path] = None, overwrite: bool = False, dry_run: bool = False, role: str = 'root', stalled_days: int = 5, timeout_sec: float = DEFAULT_TIMEOUT_SEC, poll_interval_sec: float = DEFAULT_POLL_SEC, sync_opts: Optional[Mapping[str, Any]] = None, now_ts: Optional[float] = None, tier: str = CyclePackager.DEFAULT_TIER) -> Dict[str, Any] - Execute end-to-end sync, packaging, enqueue, watch, and staging.

### mail/lib/python/mxy/mail/cli/Dispatcher.py (704 lines, 26,716 bytes | Test: OK (mail/tests/python/mxy/mail/cli/TestDispatcher.py))

- WMC Imports: mxy.core (mail), mxy.mail (catalog), mxy.mail (core), mxy.mail (dispatch), mxy.mail (message), mxy.mail (status)
- Class Dispatcher - Executes offline, IMAP, and SMTP rfq CLI subcommands per project.
  - __init__(self, imap_factory: Optional[Callable[[], Any]] = None, default_root: Optional[Path] = None) -> None - Bind optional injectable IMAP factory and default projects root.
  - printPaths(paths: core.Paths, cfg: core.ProjectConfig) -> None - Print workspace-relative engine, domain, and manifest paths.
  - runAdd(cls, args: argparse.Namespace, paths: core.Paths, cfg: core.ProjectConfig, renderer: message.HtmlRenderer, pkg_cat: catalog.PackageCatalog, state: dict, eff_deadline: str, eff_cc: str) -> None - Delegate contact shard upsert and summary refresh to OfflineHandlers.
  - runLog(cls, args: argparse.Namespace, paths: core.Paths, cfg: core.ProjectConfig, store: core.StateStore, inspector: catalog.PartyInspector, scoped_records: List[dict], effective_only: Optional[str]) -> None - Delegate call note, email, and audiox logging to OfflineHandlers.
  - runShow(cls, args: argparse.Namespace, cfg: core.ProjectConfig, store: core.StateStore, inspector: catalog.PartyInspector, scoped_records: List[dict], effective_only: Optional[str], state: dict, uid_cache: dict, ledger: dict) -> None - Delegate single-counterparty detail inspection to OfflineHandlers.
  - runAck(cls, args: argparse.Namespace, paths: core.Paths, cfg: core.ProjectConfig, store: core.StateStore, inspector: catalog.PartyInspector, prompt_renderer: core.PromptRenderer, scoped_records: List[dict], all_records: List[dict], effective_only: Optional[str], state: dict) -> None - Delegate thread ack/unack state transitions to OfflineHandlers.
  - runStatus(args: argparse.Namespace, paths: core.Paths, cfg: core.ProjectConfig, store: core.StateStore, prompt_renderer: core.PromptRenderer, records: List[dict], state: dict, ledger: dict, stalled_threshold: int) -> None - Render terminal or standalone HTML5 category and BOM status report.
  - runCalls(args: argparse.Namespace, paths: core.Paths, cfg: core.ProjectConfig, store: core.StateStore, records: List[dict], state: dict, ledger: dict, stalled_threshold: int) -> None - Print prioritized phone call queue or launch interactive stepper.
  - runMigrate(cls, args: argparse.Namespace, paths: core.Paths, cfg: core.ProjectConfig, store: core.StateStore, records: List[dict], state: dict, uid_cache: dict) -> Dict[str, Any] - Delegate offline transcript.md migration to OfflineHandlers.
  - runImapCmd(self, args: argparse.Namespace, paths: core.Paths, cfg: core.ProjectConfig, store: core.StateStore, dispatcher: dispatch.DraftRunner, records: List[dict], all_records: List[dict], state: dict, uid_cache: dict, ledger: dict, stalled_threshold: int) -> None - Enforce pre-IMAP draft OPSEC gate and dispatch IMAP/SMTP command.
  - run(self, raw_argv: Optional[Sequence[str]] = None) -> None - Parse CLI arguments and execute the requested rfq subcommand.

### mail/lib/python/mxy/mail/cli/DmarcRuaAnalyzer.py (626 lines, 28,686 bytes | Test: OK (mail/tests/python/mxy/mail/cli/TestDmarcRuaAnalyzer.py))

- Summary: RFC 7489 DMARC RUA aggregate report parser, IMAP reader, and CLI table.
- WMC Imports: mxy.core (mail), mxy.mail (core), mxy.mail (message)
- Class DmarcRuaAnalyzer - Parses local or IMAP DMARC RUA reports and renders <=80-col tables.
  - __init__(self, imap_factory: Optional[Callable[[], Any]] = None, max_bytes: int = MAX_DECOMPRESS_BYTES) -> None - Bind optional injectable IMAP factory and decompression byte cap.
  - parseXmlBytes(self, raw_xml: bytes, source: str = '<memory>') -> Dict[str, Any] - Parse raw RFC 7489 DMARC RUA XML bytes into a report dictionary.
  - parseEmlBytes(self, raw_eml: bytes, source: str = '<eml>') -> Tuple[List[Dict[str, Any]], List[str]] - Extract and parse DMARC RUA attachments from raw RFC822 bytes.
  - loadPath(self, path_like: Any) -> Tuple[List[Dict[str, Any]], List[str]] - Load DMARC RUA reports from a local file or directory tree.
  - loadImap(self, user_email: str = '', domains: Sequence[str] = (), mailbox: str = DEFAULT_MAILBOX, days: int = DEFAULT_DAYS) -> Tuple[List[Dict[str, Any]], List[str]] - Fetch DMARC RUA attachments read-only via IMAP (zero delete/expunge).
  - summarize(cls, reports: Sequence[Mapping[str, Any]], domains: Sequence[str] = (), errors: Sequence[str] = ()) -> Dict[str, Any] - Deduplicate RUA reports and roll up per-domain and per-IP stats.
  - renderReport(cls, summary: Mapping[str, Any], fail_only: bool = False) -> str - Render zero-backtick strictly <= 80-column SPF/DKIM ASCII tables.
  - resolveTarget(cls, target: str, projects_root: Path, project_slug: Optional[str] = None, config: Optional[core.ProjectConfig] = None) -> Dict[str, Any] - Resolve --target as a domain filter or discovered RFQ project slug.
  - syncCliFlags(cls, base_subcommands: Sequence[str], value_flags: Set[str]) -> Tuple[str, ...] - Register dmarc subcommand and value flags onto cli.Parser.
  - registerCli(cls, subparsers: Any, shared_factory: Callable[[], argparse.ArgumentParser], fmt_cls: Any, sub_epilog: Optional[str] = None) -> None - Attach dmarc subparser onto the main RFQ CLI parser.
  - dispatchCli(cls, args: argparse.Namespace, projects_root: Path, project_slug: Optional[str] = None, config: Optional[core.ProjectConfig] = None, imap_factory: Optional[Callable[[], Any]] = None) -> Dict[str, Any] - Execute rfq dmarc CLI subcommand and emit table or JSON report.

### mail/lib/python/mxy/mail/cli/HubRunner.py (490 lines, 18,300 bytes | Test: OK (mail/tests/python/mxy/mail/cli/TestHubRunner.py))

- Summary: Zero-CWD CLI parser and subcommand dispatcher for the MetaComm hub.
- WMC Imports: mxy.core (workspace), mxy.mail (catalog), mxy.mail (core), mxy.mail (hub)
- Class HubRunner - Executes project-isolated MetaComm switchboard and profile commands.
  - buildParser(cls) -> argparse.ArgumentParser - Build project-first CLI parser for mail_hub.py.
  - parseArgs(cls, argv: Optional[Sequence[str]] = None) -> argparse.Namespace - Validate mandatory positional project slug before parsing flags.
  - buildHubAdapter(paths: core.Paths, cfg: core.ProjectConfig, gchat_webhook_url: str = '') -> hub.Adapter - Instantiate ChatAdapter when configured, else WebAdapter.
  - run(cls, argv: Optional[Sequence[str]] = None, outbound_sender: Optional[Callable[[hub.MessageEnvelope, Dict[str, Any]], Optional[str]]] = None) -> int - Execute MetaComm CLI command and return POSIX exit code.

### mail/lib/python/mxy/mail/cli/OfflineHandlers.py (296 lines, 11,035 bytes | Test: OK (mail/tests/python/mxy/mail/cli/TestOfflineHandlers.py))

- Summary: Offline RFQ CLI subcommand handlers with workspace-relative Output receipts.
- WMC Imports: mxy.mail (catalog), mxy.mail (core), mxy.mail (message)
- Class OfflineHandlers - Executes offline add, log, show, ack, migrate, and path CLI handlers.
  - printPaths(paths: core.Paths, cfg: core.ProjectConfig) -> None - Print workspace-relative engine, domain, and manifest paths.
  - runAdd(cls, args: argparse.Namespace, paths: core.Paths, cfg: core.ProjectConfig, renderer: message.HtmlRenderer, pkg_cat: catalog.PackageCatalog, state: dict, eff_deadline: str, eff_cc: str) -> None - Validate OPSEC, upsert contact shard entry, and emit Output paths.
  - runLog(cls, args: argparse.Namespace, paths: core.Paths, cfg: core.ProjectConfig, store: core.StateStore, inspector: catalog.PartyInspector, scoped_records: List[dict], effective_only: Optional[str]) -> None - Record call notes, estimator emails, or audiox calls with Output path.
  - runShow(cls, args: argparse.Namespace, cfg: core.ProjectConfig, store: core.StateStore, inspector: catalog.PartyInspector, scoped_records: List[dict], effective_only: Optional[str], state: dict, uid_cache: dict, ledger: dict, cmd_runner: Optional[Callable[..., Any]] = None, which_fn: Optional[Callable[[str], Optional[str]]] = None) -> None - Render and print single-counterparty timeline and summary report.
  - runAck(cls, args: argparse.Namespace, paths: core.Paths, cfg: core.ProjectConfig, store: core.StateStore, inspector: catalog.PartyInspector, prompt_renderer: core.PromptRenderer, scoped_records: List[dict], all_records: List[dict], effective_only: Optional[str], state: dict) -> None - Mark counterparty COMPLETE_FOR_NOW or reopen and emit Output paths.
  - runMigrate(cls, args: argparse.Namespace, paths: core.Paths, cfg: core.ProjectConfig, store: core.StateStore, records: List[dict], state: dict, uid_cache: dict) -> Dict[str, Any] - Compile SHA-256-verified transcript.md files offline without IMAP.

### mail/lib/python/mxy/mail/cli/PackageAudit.py (444 lines, 17,944 bytes | Test: OK (mail/tests/python/mxy/mail/cli/TestPackageAudit.py))

- Summary: AST import, subpackage layout, and ClassDef span auditor for mxy.mail.
- Class PackageAudit - Audits mxy.mail subpackages, flat shims, tests, and bin CLIs via AST.
  - __init__(self, projects_root: Optional[Path] = None, max_class_span: int = DEFAULT_MAX_CLASS_SPAN, strict_span: bool = False) -> None - Anchor audit paths via __file__ and bind cached AST auditor.
  - collectTargets(self) -> Dict[str, List[Path]] - Collect leaf inits, subpkg classes, shims, tests, and bin CLIs.
  - auditSubpackages(self) -> List[str] - Verify 7 subpackages (5-to-10 classes), PackageExports, and tests.
  - auditFlatShims(self) -> List[str] - Verify flat compatibility shims (72 pre-rm or 27 Part-2) and tests.
  - auditPart1Refs(self, py_paths: Optional[Sequence[Path]] = None) -> List[str] - Reject references to retired Part-1 flat shims or replaced classes.
  - auditPart2Refs(self, py_paths: Optional[Sequence[Path]] = None) -> List[str] - Reject references to retired Part-2 flat shims or replaced classes.
  - inspectImports(self, py_path: Path) -> List[str] - Audit AST imports in py_path for module-only and isolation rules.
  - inspectClassSpans(self, py_path: Path, max_span: Optional[int] = None, strict_span: Optional[bool] = None) -> List[str] - Audit AST ClassDef spans in py_path against <=650L/ratchet bounds.
  - auditSourceText(self, source_text: str, rel_path: str = 'mail/lib/python/mxy/mail/core/Sample.py', max_span: Optional[int] = None, strict_span: bool = True) -> List[str] - Audit an in-memory Python string for imports and ClassDef spans.
  - runAudit(self) -> Dict[str, Any] - Run full layout, import, and ClassDef span audit across mxy.mail.
  - assertClean(self) -> Dict[str, Any] - Execute runAudit and raise AssertionError if any violation exists.

### mail/lib/python/mxy/mail/cli/Parser.py (636 lines, 29,376 bytes | Test: OK (mail/tests/python/mxy/mail/cli/TestParser.py))

- WMC Imports: mxy.mail (catalog), mxy.mail (core), mxy.mail (message), mxy.mail (status)
- Class Parser - Builds and parses project-first rfq CLI arguments and help epilogs.
  - buildParser(cls, vendor_epilog: str = '') -> argparse.ArgumentParser - Build project-first CLI parser (rfq <project> <subcommand> [opts]).
  - extractRoot(cls, argv: Sequence[str], default_root: Optional[Path] = None) -> Path - Extract --projects-root from argv or resolve default projects root.
  - extractDataDir(argv: Sequence[str]) -> Optional[str] - Extract --data-dir override from raw argv tokens when present.
  - loadVendorEpilog(projects_root: Path, project_slug: str, explicit_data_dir: Optional[str] = None) -> str - Load counterparty directory epilog text for --help when on disk.
  - extractPosTokens(cls, argv: Sequence[str]) -> List[str] - Return positional tokens while skipping values bound to known flags.
  - failMissingProj(cls, projects_root: Path, bad_subcmd: Optional[str] = None, extra_reason: str = '') -> None - Print discovered RFQ projects and exit with status 2 pre-disk.
  - parseArgs(cls, raw_argv: Optional[Sequence[str]] = None, default_root: Optional[Path] = None) -> argparse.Namespace - Validate mandatory positional project and parse all CLI flags.

### mail/lib/python/mxy/mail/cli/Router.py (453 lines, 18,377 bytes | Test: OK (mail/tests/python/mxy/mail/cli/TestRouter.py))

- Summary: Categorized two-level CLI router with dnd-style help and REPL dispatch.
- WMC Imports: mxy.mail (core)
- Class Router - Routes categorized mmail commands, dnd help, shell REPL, and legacy.
  - __init__(self, default_root: Optional[Path] = None, dispatcher_factory: Optional[Callable[[Optional[Path]], Any]] = None, input_fn: Optional[Callable[[str], str]] = None, out: Optional[TextIO] = None, err: Optional[TextIO] = None, allow_empty_help: bool = True) -> None - Bind default workspace root, dispatcher factory, and I/O seams.
  - categoryTokens(cls) -> Tuple[str, ...] - Return all canonical category names and short aliases.
  - resolveCategory(cls, token: str) -> Optional[Dict[str, Any]] - Resolve a category name or alias to its specification dictionary.
  - resolveSubcommand(cls, category: str, token: str) -> Optional[Dict[str, str]] - Resolve a subcommand name or alias inside a category.
  - formatHelp(cls, exe_path: str = 'mmail', category: Optional[str] = None) -> str - Format canonical dnd-style help for top-level or one category.
  - translateArgs(cls, raw_argv: Sequence[str], default_root: Optional[Path] = None) -> Dict[str, Any] - Classify raw CLI argv into help, shell, categorized, or legacy.
  - run(self, raw_argv: Optional[Sequence[str]] = None, exe_path: Optional[str] = None) -> int - Execute categorized mmail CLI, dnd help, REPL, or legacy dispatch.

### mail/lib/python/mxy/mail/cli/ShellRepl.py (150 lines, 5,847 bytes | Test: OK (mail/tests/python/mxy/mail/cli/TestShellRepl.py))

- Summary: Interactive REPL shell for the categorized mmail CLI.
- Class ShellRepl - Runs an interactive mmail shell with optional active project context.
  - __init__(self, dispatch_fn: Callable[[List[str]], int], active_project: Optional[str] = None, input_fn: Optional[Callable[[str], str]] = None, out: Optional[TextIO] = None, err: Optional[TextIO] = None, category_tokens: Optional[Sequence[str]] = None) -> None - Bind dispatcher callback, optional active project, and I/O seams.
  - promptText(self) -> str - Return interactive prompt reflecting any active project slug.
  - runLine(self, raw_line: str) -> Tuple[bool, int] - Parse and execute one REPL line, returning (continue, exit_code).
  - run(self) -> int - Run interactive input loop until exit, quit, or EOF.

### mail/lib/python/mxy/mail/cli/WatchCommand.py (297 lines, 11,183 bytes | Test: OK (mail/tests/python/mxy/mail/cli/TestWatchCommand.py))

- Summary: Offline CLI plugin for managing per-campaign rfq watchlists.
- WMC Imports: mxy.mail (core)
- Class WatchCommand - Implements offline 'rfq <project> watch {add,list,remove,suggest}'.
  - syncCliFlags(cls, base_subcommands: Sequence[str], value_flags: Set[str]) -> Tuple[str, ...] - Register watch subcommand and value flags onto cli.Parser.
  - registerCli(cls, subparsers: Any, shared_factory: Callable[[], argparse.ArgumentParser], fmt_cls: Any, sub_epilog: Optional[str] = None) -> None - Attach offline watch subparser onto the main RFQ CLI parser.
  - formatRules(cls, rules: Sequence[Mapping[str, Any]], project_slug: str = '', heading: str = 'WATCHLIST RULES') -> str - Render backtick-free summary lines for watchlist rules or proposals.
  - dispatchCli(cls, args: argparse.Namespace, paths: core.Paths, cfg: core.ProjectConfig, store: core.StateStore, records: Sequence[Mapping[str, Any]], state: Mapping[str, Any], uid_cache: Mapping[str, Any]) -> Any - Execute offline watch add, list, remove, or suggest sub-verb.

### mail/lib/python/mxy/mail/core/IdentityPolicy.py (257 lines, 9,352 bytes | Test: OK (mail/tests/python/mxy/mail/core/TestIdentityPolicy.py))

- Summary: First-party domain, Workspace group, and court-turn identity policy.
- Class IdentityPolicy - Identifies first-party addresses/domains and classifies thread turns.
  - extractAddresses(cls, raw_value: Any) -> List[str] - Extract deduplicated lowercase email addresses from headers/seqs.
  - fromConfig(cls, config: Optional[Any] = None, extra_domains: Sequence[str] = (), extra_addresses: Sequence[str] = (), include_defaults: Optional[bool] = None) -> 'IdentityPolicy' - Build merged first-party IdentityPolicy from optional config.
  - allDomains(self) -> Tuple[str, ...] - Return sorted tuple of recognized first-party domains.
  - allAddresses(self) -> Tuple[str, ...] - Return sorted tuple of explicit first-party email addresses.
  - isFirstPartyDomain(self, raw_domain_or_addr: Any) -> bool - Return True when bare domain or email address is first-party.
  - isFirstPartyAddress(self, raw_addr: Any) -> bool - Return True when any parsed address matches first-party rules.
  - isFirstPartySender(self, from_or_msg: Any) -> bool - Return True when a From header or message dict is first-party.
  - filterExternalAddrs(self, raw_addrs: Any) -> List[str] - Return deduplicated non-first-party email addresses.
  - classifyDirection(self, msg_or_from: Any, existing_direction: str = '', is_bounce: bool = False, is_ooo: bool = False) -> str - Classify message direction with first-party sender precedence.
  - classifyCourt(self, messages: Sequence[Mapping[str, Any]], acked: bool = False, sent_initial: bool = False, status_hint: str = '') -> str - Classify thread ownership as BALL_IN_OUR_COURT or AWAITING_VENDOR.

### mail/lib/python/mxy/mail/core/OpsecPolicy.py (310 lines, 11,649 bytes | Test: OK (mail/tests/python/mxy/mail/core/TestOpsecPolicy.py))

- Summary: Multi-category OPSEC policy resolver and project manifest summarizer.
- WMC Imports: mxy.core (mail)
- Class OpsecPolicy - Computes strictest-union OPSEC policies and summarizes manifests.
  - categoryPreset(cls, config: Any, category: str) -> Dict[str, Any] - Return resolved preset dictionary for a contact category.
  - resolvePolicy(cls, config: Any, primary_category: str, roles: Sequence[str] = (), nda_signed: bool = False, explicit_opsec_tier: Optional[int] = None, extra_forbidden: Sequence[str] = ()) -> Dict[str, Any] - Compute strictest-union OPSEC policy across primary and roles.
  - findViolations(cls, forbidden: Sequence[str], subject: str = '', plain_body: str = '', html_body: str = '') -> List[Tuple[str, str]] - Return (field_name, term) pairs for forbidden outbound matches.
  - validateOutbound(cls, config: Any, subject: str = '', plain_body: str = '', html_body: str = '', context_label: str = '', extra_forbidden: Sequence[str] = (), override_forbidden: Optional[Sequence[str]] = None) -> None - Raise ValueError when outbound text contains forbidden terms.
  - checkOutbound(cls, forbidden: Sequence[str], subject: str = '', plain_body: str = '', html_body: str = '', context_label: str = '', scope_label: str = '') -> None - Raise ValueError when outbound text matches forbidden terms.
  - extractManifestSpecs(collections: Dict[str, Any]) -> Dict[str, Dict[str, str]] - Extract declarative collection path mappings from a manifest.
  - summarizeManifest(cls, raw_manifest: Optional[Dict[str, Any]]) -> Dict[str, Any] - Summarize manifest notes, site_cad defaults, and specs.

### mail/lib/python/mxy/mail/core/Paths.py (622 lines, 24,085 bytes | Test: OK (mail/tests/python/mxy/mail/core/TestPaths.py))

- Summary: Zero-CWD path resolver isolating campaign state from engine UID caches.
- Class Paths - Resolves shared mail/data caches, prompts, and project/data/mail state.
  - __init__(self, projects_root: Optional[Path] = None, domain_project: Optional[str] = None, explicit_data_dir: Optional[str] = None, state_in_domain_dir: Optional[bool] = None) -> None - Anchor engine cache, config/prompts, and domain RFQ directories.
  - discoverProjects(cls, projects_root: Path) -> List[str] - Return sorted project slugs containing data/rfq/rfq_config.json.
  - promptsDir(self) -> Path - Return workspace config/prompts directory for prompt templates.
  - repoPromptsDir(self) -> Path - Return repository-anchored config/prompts fallback directory.
  - activeStateDir(self) -> Path - Return directory holding mutable campaign state and draft buffers.
  - ensureDirs(self) -> None - Create required shared UID cache and campaign output directories.
  - missingFiles(self) -> List[Path] - Return missing required per-project RFQ campaign input files.
  - configPath(self) -> Path - Return project/data/mail/rfq_config.json path.
  - watchlistPath(self) -> Path - Return project/data/mail/watchlist.json path.
  - templatePath(self) -> Path - Return project/data/mail/rfq_template.txt path.
  - vendorsJsonPath(self) -> Path - Return project/data/mail/rfq_vendors.json path.
  - domainDataDir(self) -> Path - Return project/data directory anchoring manifests and specs.
  - manifestPath(self) -> Optional[Path] - Discover optional project/data/*_manifest.json read-only.
  - loadManifest(self) -> Optional[Dict[str, Any]] - Load optional per-project manifest JSON read-only when present.
  - manifestNotes(self) -> List[Dict[str, Any]] - Return authored note descriptors from manifest collections.notes.
  - manifestSpecs(self) -> List[Dict[str, Any]] - Return declarative spec and CAD descriptors from manifest.
  - contactsDir(self) -> Path - Return project/data/mail/contacts directory for category shards.
  - shardPath(self, category: str) -> Path - Return canonical project/data/mail/contacts/category.json path.
  - discoverShards(self) -> List[Path] - Return sorted existing category JSON shards inside contactsDir.
  - contactsLedgerPath(self) -> Path - Return project/data/mail/contacts_ledger.json path.
  - contactsSumPath(self) -> Path - Return project/data/mail/CONTACTS_SUMMARY.md path.
  - summariesPath(self) -> Path - Return project/data/mail/thread_summaries.json path.
  - legacyStatePath(self) -> Path - Return legacy mail/data/rfq_dispatch_state.json migration path.
  - stateSavePath(self) -> Path - Return canonical target path for persisting dispatch state.
  - statePath(self) -> Path - Return active project/data/mail/rfq_dispatch_state.json path.
  - uidCachePath(self) -> Path - Return shared mail/data/rfq_uid_cache.json path.
  - sharedAttsDir(self) -> Path - Return shared mail/data/_uid_attachments directory.
  - promptsArchiveDir(self) -> Path - Return prompts/archive directory inside activeStateDir.
  - pendingPromptPath(self) -> Path - Return PENDING_DRAFT_PROMPT.md path inside activeStateDir.
  - draftOutputPath(self) -> Path - Return draft_output.json path inside activeStateDir.
  - quotesLedgerPath(self) -> Path - Return project/data/mail/vendor_quotes_ledger.json path.
  - outRfqsDir(self) -> Path - Return project/data/mail/out_rfqs preview directory.
  - vendorThreadsDir(self) -> Path - Return project/data/mail/vendor_threads directory.
  - dashboardPath(self) -> Path - Return project/data/mail/STATUS_DASHBOARD.md path.
  - statusHtmlPath(self) -> Path - Return project/data/mail/STATUS_REPORT.html path.
  - bounceReportPath(self) -> Path - Return project/data/mail/BOUNCE_REPORT.md path.
  - quotesVsBomPath(self) -> Path - Return project/data/mail/VENDOR_QUOTES_VS_BOM.md path.
  - nextStepsMdPath(self) -> Path - Return project/data/mail/NEXT_STEPS.md path.
  - nextStepsJsonPath(self) -> Path - Return project/data/mail/next_steps.json path.
  - resolveDraftFile(self, raw_arg: Optional[str] = None) -> Path - Resolve draft JSON or capture path within explicit or state dir.
  - resolveAttachment(self, att: dict, uid_str: str) -> Path - Self-heal cached attachment paths across legacy and shared dirs.
  - siblingPath(self, rfq_key: str, name: str) -> Path - Return validated 5-file sibling path inside vendor_threads/rfq_key.
  - transcriptPath(self, rfq_key: str) -> Path - Return canonical vendor_threads/rfq_key/transcript.md path.
  - threadPath(self, rfq_key: str) -> Path - Return legacy vendor_threads/rfq_key/thread.md fallback path.
  - summaryMdPath(self, rfq_key: str) -> Path - Return vendor_threads/rfq_key/summary.md executive brief path.
  - attachmentsDir(self, rfq_key: str) -> Path - Return vendor_threads/rfq_key/attachments sidecar directory.
  - formatRel(self, path: Path) -> str - Return path relative to projects_root when inside workspace.

### mail/lib/python/mxy/mail/core/ProjectConfig.py (622 lines, 23,561 bytes | Test: OK (mail/tests/python/mxy/mail/core/TestProjectConfig.py))

- Summary: Per-project RFQ campaign config loader and multi-category OPSEC guard.
- Class ProjectConfig - Declarative campaign settings loaded from data/rfq/rfq_config.json.
  - normalizeCategory(cls, raw_category: str) -> str - Normalize singular or plural category token to singular slug.
  - validateCategory(cls, raw_category: str) -> str - Normalize and validate category against KNOWN_CONTACT_CATEGORIES.
  - defaultForProject(cls, domain_project: str = 'project') -> 'ProjectConfig' - Return project-neutral baseline settings for test fixtures.
  - fromDict(cls, raw: Dict[str, Any], domain_project: str = 'project') -> 'ProjectConfig' - Hydrate ProjectConfig from parsed JSON over neutral defaults.
  - loadStrict(cls, config_path: Path, domain_project: Optional[str] = None) -> 'ProjectConfig' - Load required rfq_config.json and merge bom_source baselines.
  - load(cls, config_path: Optional[Path], domain_project: str = 'project') -> 'ProjectConfig' - Load rfq_config.json if present, else return neutral defaults.
  - categoryPreset(self, category: str) -> Dict[str, Any] - Return resolved preset dictionary for a contact category.
  - resolvePolicy(self, primary_category: str, roles: Sequence[str] = (), nda_signed: bool = False, explicit_opsec_tier: Optional[int] = None, extra_forbidden: Sequence[str] = ()) -> Dict[str, Any] - Compute strictest-union OPSEC policy across primary and roles.
  - validateOutbound(self, subject: str = '', plain_body: str = '', html_body: str = '', context_label: str = '', extra_forbidden: Sequence[str] = (), override_forbidden: Optional[Sequence[str]] = None) -> None - Raise ValueError when outbound text contains forbidden terms.
  - selfAddresses(self) -> Set[str] - Return lowercase sender and base CC addresses to exclude.
  - identityPolicy(self) -> IdentityPolicy - Return merged first-party IdentityPolicy for this campaign.
  - formatRefId(self, base_key: str) -> str - Format outbound campaign reference token for a vendor key.
  - formatRefFooter(self, ref_id: str) -> str - Format trailing reference footer line for outbound emails.
  - formatSubject(self, category_title: str, sender_company: str, vendor_subj_label: str) -> str - Render initial outbound RFQ subject line from subject_template.
  - buildSentQuery(self, extra_emails: Sequence[str] = ()) -> str - Build Gmail X-GM-RAW search query for indexing Sent Mail.
  - buildDraftsQuery(self, extra_emails: Sequence[str] = ()) -> str - Build Gmail X-GM-RAW search query for indexing Drafts.
  - summarizeManifest(cls, raw_manifest: Optional[Dict[str, Any]]) -> Dict[str, Any] - Summarize manifest notes, site_cad defaults, and specs.

### mail/lib/python/mxy/mail/core/PromptCatalog.py (319 lines, 12,536 bytes | Test: OK (mail/tests/python/mxy/mail/core/TestPromptCatalog.py))

- Summary: On-disk config/prompts loader, snippet expander, and draft prompt builder.
- WMC Imports: mxy.core (workspace)
- Class PromptCatalog - Loads canonical RFQ prompt templates and snippets from config/prompts.
  - __init__(self, paths: Paths) -> None - Bind path resolver for workspace and fallback config/prompts dirs.
  - readSnippet(self, snippet_name: str, expand_nested: bool = True) -> str - Read config/prompts/snippets/stem.md and expand nested macros.
  - expandSnippets(self, raw_text: str, max_passes: int = 3) -> str - Expand {{SNIPPET:name}} macros from config/prompts/snippets.
  - readPrompt(self, prompt_name: str) -> str - Read config/prompts/stem.md via PromptLoader with snippet overlay.
  - extractSection(cls, markdown_text: str, section_title: str) -> str - Extract trimmed Markdown beneath a level-2 ATX section heading.
  - hydrateVars(cls, template_text: str, variables: Optional[Mapping[str, Any]] = None) -> str - Substitute UPPER_SNAKE_CASE placeholders or raise ValueError.
  - renderJsonSchema(self, config: ProjectConfig, signature_example: str) -> str - Render Mode B draft_output.json schema from rfq_draft_json_schema.
  - renderManifestSec(self) -> str - Render discovered project manifest notes and spec index section.
  - renderDraftHeader(self, config: ProjectConfig, updated_threads: Sequence[Any], now_str: str, draft_rel_path: str, scanned_pdf_alerts: Sequence[str] = (), notes: Optional[str] = None) -> str - Hydrate rfq_pending_draft_prompt.md for PENDING_DRAFT_PROMPT.md.

### mail/lib/python/mxy/mail/core/PromptRenderer.py (681 lines, 28,718 bytes | Test: OK (mail/tests/python/mxy/mail/core/TestPromptRenderer.py))

- WMC Imports: mxy.core (log), mxy.mail (catalog), mxy.mail (message), mxy.mail (status)
- Class PromptRenderer - Renders RFQ Markdown ledgers, dashboards, alert boxes, and prompts.
  - __init__(self, paths: Paths, store: Optional[StateStore] = None, config: Optional[ProjectConfig] = None, prompt_catalog: Optional[PromptCatalog] = None) -> None - Bind workspace paths, state store, project config, and sidecars.
  - writeQuotesVsBom(self, ledger: dict, records: List[dict]) -> Path - Persist vendor_quotes_ledger.json and render VENDOR_QUOTES_VS_BOM.md.
  - writeDashboard(self, records: List[dict], state: dict) -> Path - Write STATUS_DASHBOARD.md and refresh CONTACTS_SUMMARY.md.
  - writeBounceReport(self, records: List[dict], state: dict) -> Path - Write BOUNCE_REPORT.md in project/data/rfq.
  - printAlertBox(self, records: List[dict], state: dict) -> None - Print actionable terminal summary of unreached, staged, or unsent items.
  - printStatusTable(self, records: List[dict], state: dict, ledger: dict, stalled_days: int = 5, include_flat: bool = False) -> None - Print hierarchical per-category status and Predicted-vs-Quoted report.
  - buildDraftPrompt(self, updated_threads: list, state: dict, now_str: str, full_history: bool = False, notes: Optional[str] = None, summaries_payload: Optional[Dict[str, Any]] = None) -> List[str] - Write active PENDING_DRAFT_PROMPT.md and archive; return PDF alerts.

### mail/lib/python/mxy/mail/core/StateStore.py (638 lines, 25,509 bytes | Test: OK (mail/tests/python/mxy/mail/core/TestStateStore.py))

- WMC Imports: mxy.mail (catalog), mxy.mail (dispatch), mxy.mail (hub), mxy.mail (message), mxy.mail (status)
- Class StateStore - Manages shared UID caches in mail/data and campaign state per project.
  - __init__(self, paths: Paths, config: Optional[ProjectConfig] = None, prompt_catalog: Optional[PromptCatalog] = None, summary_store: Optional[status.SummaryStore] = None) -> None - Bind workspace paths, project config, prompts, and summary store.
  - isOutreach(record: dict) -> bool - Return True when record uses non-BOM outreach correspondence mode.
  - stripHeavyFields(msg: dict, uid_str: Optional[str] = None) -> dict - Strip full email bodies before persisting slim thread metadata.
  - initThreadState(state: dict, record: dict) -> dict - Return or initialize mutable thread state dict for record key.
  - offlineStatus(state: dict, key: str, t_st: dict) -> str - Resolve display status when initial drafts were staged offline.
  - isThreadActive(t_st: dict) -> bool - Return True when thread has delivered recipients or inbound mail.
  - loadUidCache(self) -> dict - Load split RFC822 and OCR UID cache from rfq/data.
  - saveUidCache(self, uid_cache: dict) -> None - Save UID cache atomically into mail/data/rfq_uid_cache.json.
  - loadState(self) -> dict - Load slim thread dispatch state, migrating legacy hcip once.
  - saveState(self, state: dict) -> None - Persist slim thread dispatch state into active campaign directory.
  - loadQuotes(self) -> dict - Load vendor_quotes_ledger.json from project/data/rfq.
  - loadSummaries(self) -> Dict[str, Any] - Load thread_summaries.json from project/data/rfq.
  - saveSummaries(self, summaries_payload: Dict[str, Any], now_str: Optional[str] = None) -> Path - Persist thread_summaries.json atomically into project/data/rfq.
  - loadContacts(self) -> Dict[str, Any] - Load contacts_ledger.json from project/data/rfq.
  - loadVendorLogs(vendor_folder: Path) -> List[dict] - Load timestamped call and meeting notes from vendor_folder/calls.
  - logNote(self, records: List[dict], only_filter: Optional[str], note_file: Optional[str] = None, notes: Optional[str] = None, audio_file: Optional[str] = None, add_emails: Optional[str] = None, mark_bad_emails: Optional[str] = None) -> Path - Record call notes, update estimator emails, or stage audiox calls.
  - migrateTranscripts(self, records: Sequence[dict], uid_cache: Optional[dict] = None, state: Optional[dict] = None, symlink_legacy: bool = False, dry_run: bool = False) -> Dict[str, Any] - Compile transcript.md offline and retire thread.md post-SHA check.

### mail/lib/python/mxy/mail/core/VarianceResolver.py (632 lines, 34,900 bytes | Test: OK (mail/tests/python/mxy/mail/core/TestVarianceResolver.py))

- Summary: OPSEC-safe per-SKU RFQ baseline, BoP delta, and sensitivity resolver.
- Class VarianceResolver - Resolves per-SKU package baselines, BoP deltas, and quote variance.
  - __init__(self, config: Optional[ProjectConfig] = None) -> None - Bind RFQ project configuration and index compute variant tables.
  - isEnabled(self) -> bool - Return True when compute_variants modes are configured.
  - listModes(self) -> Tuple[str, ...] - Return configured sizing mode identifiers in declaration order.
  - listSkuIds(self, sizing_mode: Optional[str] = None) -> Tuple[str, ...] - Return configured SKU identifiers for the requested sizing mode.
  - classifyDomain(cls, rfq_id: str) -> str - Classify package prefix into ag_energy, compute, or shared silo.
  - validateOpsec(cls, domain_silo: str, text: str) -> None - Raise ValueError if text violates Two-Domain OPSEC silo rules.
  - resolveBopDeltas(self, sku_id: Optional[str] = None, sizing_mode: Optional[str] = None) -> Dict[str, Any] - Return bus, hydronics, civil, pod, and crane deltas for a SKU.
  - resolveBaseline(self, rfq_id: str, sku_id: Optional[str] = None, sizing_mode: Optional[str] = None) -> Dict[str, Any] - Resolve OPSEC-safe per-SKU baseline, delta, and scope note.
  - buildRollup(self, bom_categories: Sequence[Mapping[str, Any]], sizing_mode: Optional[str] = None, currency: Optional[str] = None) -> Dict[str, Any] - Compute Predicted-vs-Quoted BOM variance across all SKUs.
  - formatLines(cls, sensitivity: Mapping[str, Any], currency: str = 'USD') -> List[str] - Render ASCII sensitivity rollup lines for status reports.
  - parseBomIds(cls, raw_text: Any) -> List[str] - Extract deduplicated canonical BOM and OpEx item identifiers.
  - loadFinance(cls, paths: Any, config: Optional[ProjectConfig] = None) -> Dict[str, Any] - Auto-discover categorized finance/bom.json and compute_options.json.
  - alignThread(cls, record: Mapping[str, Any], quote_entry: Optional[Mapping[str, Any]] = None, finance: Optional[Mapping[str, Any]] = None, config: Optional[ProjectConfig] = None, now_ts: Optional[float] = None, last_inbound_ts: float = 0.0, layer_quotes: Sequence[Mapping[str, Any]] = (), ledger_updated: str = '', stale_days: int = DEFAULT_STALE_QUOTE_DAYS) -> Dict[str, Any] - Cross-reference one vendor thread against v12 BOM, 12 SKUs, and quote age.
  - formatFinanceSummary(cls, finance: Mapping[str, Any], alignments: Sequence[Mapping[str, Any]] = (), stale_days: int = DEFAULT_STALE_QUOTE_DAYS) -> Dict[str, Any] - Summarize discovered finance BOM, 12-SKU picklist, and stale quote counts.

### mail/lib/python/mxy/mail/core/Watchlist.py (625 lines, 25,536 bytes | Test: OK (mail/tests/python/mxy/mail/core/TestWatchlist.py))

- Summary: Per-campaign sender, domain, and thread watchlist store and matcher.
- Class Watchlist - Manages merged campaign watchlists, freemail guards, and matching.
  - __init__(self, paths: Paths, config: Optional[ProjectConfig] = None, clock_fn: Optional[Callable[[], datetime]] = None) -> None - Bind campaign paths, project configuration, and optional clock.
  - isFreemailDomain(cls, domain: str) -> bool - Return True when domain is or sits under a consumer freemail host.
  - validateRule(cls, raw_rule: Mapping[str, Any], source: str = 'watchlist') -> Dict[str, Any] - Normalize a rule and reject bare freemail domain wildcards.
  - loadFile(self) -> Dict[str, Any] - Load mutable project/data/mail/watchlist.json or empty baseline.
  - loadMerged(self) -> List[Dict[str, Any]] - Merge read-only rfq_config.json rules with mutable watchlist.json.
  - addRule(self, email: str = '', domain: str = '', subject: str = '', message_id: str = '', label: str = '', target_key: str = '', note: str = '', rule_id: str = '', enabled: bool = True) -> Dict[str, Any] - Validate and upsert a rule into project/data/mail/watchlist.json.
  - removeRule(self, rule_id: str = '', email: str = '', domain: str = '', subject: str = '', message_id: str = '', label: str = '') -> List[Dict[str, Any]] - Remove matching rules from watchlist.json without touching config.
  - matchesEntry(self, entry: Mapping[str, Any], target_key: Optional[str] = None, include_unscoped: bool = True, rules: Optional[Sequence[Mapping[str, Any]]] = None) -> List[Dict[str, Any]] - Return merged enabled rules matching an email or IMAP header dict.
  - buildRawTerms(self, rules: Optional[Sequence[Mapping[str, Any]]] = None) -> List[str] - Compile enabled rules into safe, deduplicated X-GM-RAW clauses.
  - suggestRules(self, state: Optional[Mapping[str, Any]] = None, uid_cache: Optional[Mapping[str, Any]] = None, records: Sequence[Mapping[str, Any]] = (), limit: int = 20) -> List[Dict[str, Any]] - Propose unseen watchlist rules offline from state, cache, and records.

### mail/lib/python/mxy/mail/dispatch/CallMutator.py (339 lines, 12,855 bytes | Test: OK (mail/tests/python/mxy/mail/dispatch/TestCallMutator.py))

- Summary: Atomic vendor/contact email shard mutator and audiox recording stager.
- WMC Imports: mxy.mail (catalog), mxy.mail (core)
- Class CallMutator - Updates estimator emails across JSON shards and stages audiox calls.
  - __init__(self, paths: core.Paths, config: Optional[core.ProjectConfig] = None) -> None - Bind workspace paths and campaign configuration.
  - saveJsonPretty(path: Path, payload: Any) -> None - Write JSON atomically via a .tmp sibling preserving key order.
  - opsecBanner(self, record: dict) -> str - Return concise pre-call OPSEC and entity-isolation reminder.
  - updateEmails(self, record: dict, add_emails: Any = None, mark_bad_emails: Any = None) -> Dict[str, Any] - Atomically add active emails or mark bad emails in vendor/shard.
  - ingestAudio(self, record: dict, audio_file: Path, notes: str = '', call_date: Optional[datetime.date] = None) -> Dict[str, Path] - Stage call recording and context.md into data/audiox/meetings/.

### mail/lib/python/mxy/mail/dispatch/CallWorkflow.py (581 lines, 22,570 bytes | Test: OK (mail/tests/python/mxy/mail/dispatch/TestCallWorkflow.py))

- Summary: Prioritized vendor phone call queue, script builder, and interactive stepper.
- WMC Imports: mxy.mail (catalog), mxy.mail (core), mxy.mail (status)
- Class CallWorkflow - Builds prioritized call queues, OPSEC scripts, and interactive call logs.
  - __init__(self, paths: core.Paths, store: core.StateStore, reporter: Optional[status.Reporter] = None, config: Optional[core.ProjectConfig] = None) -> None - Bind workspace paths, state store, status reporter, and config.
  - gmailThreadUrl(cls, record: dict, t_st: Optional[dict] = None, gmail_user: str = '') -> str - Build account-scoped Gmail URL for exact thread ID or RFC822 search.
  - opsecBanner(self, record: dict) -> str - Return concise pre-call OPSEC and entity-isolation reminder.
  - callScript(self, record: dict, call_tier: str, timing: Dict[str, Any], bounced_emails: Dict[str, str], delivered_emails: Sequence[str]) -> str - Render 30-to-45-second spoken script for P0, P1, or P2 call tiers.
  - buildQueue(self, records: Sequence[dict], state: dict, ledger: dict, stalled_days: int = status.Reporter.DEFAULT_STALLED_DAYS, limit: Optional[int] = None, now_ts: Optional[float] = None, thread_summaries: Optional[dict] = None) -> List[Dict[str, Any]] - Return prioritized list of counterparties needing a phone call.
  - formatQueue(self, queue: Sequence[Dict[str, Any]], stalled_days: int = status.Reporter.DEFAULT_STALLED_DAYS) -> str - Render human-scannable call sheet with phones, URLs, and scripts.
  - printQueue(self, records: Sequence[dict], state: dict, ledger: dict, stalled_days: int = status.Reporter.DEFAULT_STALLED_DAYS, limit: Optional[int] = None, now_ts: Optional[float] = None, thread_summaries: Optional[dict] = None) -> List[Dict[str, Any]] - Build and print prioritized phone call queue; return queue items.
  - updateEmails(self, record: dict, add_emails: Any = None, mark_bad_emails: Any = None) -> Dict[str, Any] - Atomically add active emails or mark bad emails in vendor/shard.
  - ingestAudio(self, record: dict, audio_file: Path, notes: str = '', call_date: Optional[datetime.date] = None) -> Dict[str, Path] - Stage call recording and context.md into data/audiox/meetings/.
  - runInteractive(self, queue: Sequence[Dict[str, Any]], input_fn: Callable[[str], str] = input, open_gmail: bool = False, browser_open_fn: Optional[Callable[[str], Any]] = None) -> int - Step through calls interactively, opening threads and logging.

### mail/lib/python/mxy/mail/dispatch/DraftClient.py (76 lines, 2,647 bytes | Test: OK (mail/tests/python/mxy/mail/dispatch/TestDraftClient.py))

- Summary: Human-gated Gmail IMAP Drafts client delegating to mxy.core.mail.
- WMC Imports: mxy.core (mail)
- Class DraftClient - Stages MIME drafts into IMAP Drafts or atomic offline .eml files.
  - __init__(self, imap_factory: Optional[Callable[[], Any]] = None, mailbox: str = DEFAULT_MAILBOX, fallback_dir: Optional[Path] = None, clock_fn: Callable[[], float] = time.time, quote_mailbox: bool = True) -> None - Bind optional IMAP factory, target mailbox, .eml dir, and clock.
  - serializeMessage(cls, msg: Union[EmailMessage, bytes]) -> bytes - Serialize EmailMessage with unfolded policy or pass through bytes.
  - stageEml(self, msg: Union[EmailMessage, bytes], slug: str = 'draft', out_dir: Optional[Path] = None) -> Dict[str, Any] - Atomically persist raw RFC 5322 MIME bytes to a local .eml file.
  - appendImap(self, msg: Union[EmailMessage, bytes], imap: Optional[Any] = None, mailbox: Optional[str] = None) -> Dict[str, Any] - Append MIME draft into IMAP Drafts without sending or expunging.
  - stageDraft(self, msg: Union[EmailMessage, bytes], imap: Optional[Any] = None, slug: str = 'draft', fallback_dir: Optional[Path] = None, allow_fallback: bool = True, mailbox: Optional[str] = None) -> Dict[str, Any] - Append to IMAP Drafts, falling back to local .eml when offline.

### mail/lib/python/mxy/mail/dispatch/DraftRunner.py (651 lines, 24,517 bytes | Test: OK (mail/tests/python/mxy/mail/dispatch/TestDraftRunner.py))

- Summary: Stages threaded reply drafts, stalled follow-up nudges, and initial RFQs.
- WMC Imports: mxy.core (mail), mxy.mail (catalog), mxy.mail (core), mxy.mail (message), mxy.mail (status)
- Class DraftRunner - Stages reply drafts, follow-up nudges, previews, initial RFQs, and SMTP.
  - __init__(self, paths: core.Paths, store: core.StateStore, renderer: Optional[message.HtmlRenderer] = None, config: Optional[core.ProjectConfig] = None, draft_client: Optional[Any] = None) -> None - Bind workspace paths, state store, HTML renderer, and config.
  - collectBurst(msgs: List[dict]) -> List[dict] - Return messages since the last WADE_OUTBOUND message for burst CCs.
  - isMultiVendorTo(cls, outbound_to_addrs: List[str], record: dict, primary_set: Optional[Set[str]] = None) -> bool - Return True when WADE_OUTBOUND To spans foreign vendors or domains.
  - buildReplyAll(cls, last_msg: Optional[dict], record: dict, entry_extra_cc: Optional[List[str]] = None, to_override: Optional[object] = None, burst_msgs: Optional[List[dict]] = None) -> Tuple[str, str] - Compute leak-safe (To, Cc) headers for a threaded reply.
  - resolveSubjectRefs(cls, record: dict, msgs: Sequence[dict], subj_override: Optional[object] = None) -> Tuple[str, Optional[str], Optional[str]] - Resolve (subject, in_reply_to, references) for active or silent threads.
  - validateFullDraft(self, draft_file: Path, all_records: List[dict]) -> Dict[str, List[dict]] - Validate project_slug, rfq_key membership, upserts, and OPSEC pre-IMAP.
  - validateDraft(self, draft_file: Path, all_records: List[dict]) -> Tuple[List[dict], List[dict]] - Validate draft_file pre-IMAP; return (replies_to_stage, quotes).
  - runPreview(self, records: List[dict], limit: Optional[int] = None, overwrite: bool = False) -> None - Render initial outbound RFQ and outreach previews into out_rfqs/.
  - runDraft(self, imap: imaplib.IMAP4_SSL, all_records: List[dict], state: dict, ledger: dict, draft_file: Path, overwrite: bool = False) -> None - Apply upserts, facts, summaries, and stage validated reply drafts.
  - exportReplyDrafts(self, all_records: List[dict], state: dict, draft_file: Path, stage_mode: str = EmailDraftExporter.DEFAULT_STAGE_MODE) -> Dict[str, Any] - Export validated reply drafts as offline Mode B EMAIL_DRAFT blocks.
  - nudgeMarkdown(self, record: dict, last_touch_date: str) -> str - Build polite Tier-1 follow-up Markdown body for a stalled thread.
  - runNudge(self, imap: Optional[imaplib.IMAP4_SSL], records: List[dict], all_records: List[dict], state: dict, ledger: dict, stalled_days: int = status.Reporter.DEFAULT_STALLED_DAYS, limit: Optional[int] = None, overwrite: bool = False, dry_run: bool = False, now_ts: Optional[float] = None) -> List[Dict[str, Any]] - Stage polite follow-up drafts on stalled threads in Gmail Drafts.
  - exportNudgeDrafts(self, records: List[dict], state: dict, ledger: dict, stalled_days: int = status.Reporter.DEFAULT_STALLED_DAYS, limit: Optional[int] = None, now_ts: Optional[float] = None, stage_mode: str = EmailDraftExporter.DEFAULT_STAGE_MODE) -> Dict[str, Any] - Export stalled follow-up nudges as offline Mode B EMAIL_DRAFT blocks.
  - runStage(self, imap: imaplib.IMAP4_SSL, records: List[dict], all_records: List[dict], state: dict, limit: Optional[int] = None, self_test: bool = False, force_new_recipients: bool = False, force_restage: bool = False) -> None - Stage cold initial RFQ and outreach drafts into [Gmail]/Drafts.
  - runSend(self, imap: imaplib.IMAP4_SSL, smtp_host: str, smtp_port: int, app_pw: str, ssl_ctx: ssl.SSLContext, records: List[dict], all_records: List[dict], state: dict, limit: Optional[int] = None, self_test: bool = False, force_new_recipients: bool = False) -> None - Transmit unsent initial/replacement RFQs via SMTP after TTY lock.

### mail/lib/python/mxy/mail/dispatch/EmailDraftExporter.py (406 lines, 15,695 bytes | Test: OK (mail/tests/python/mxy/mail/dispatch/TestEmailDraftExporter.py))

- Summary: Human-gated Mode B EMAIL_DRAFT JSON exporter for RFQ replies and nudges.
- WMC Imports: mxy.mail (catalog), mxy.mail (core), mxy.mail (message), mxy.mail (status)
- Class EmailDraftExporter - Formats OPSEC-validated RFQ drafts as standalone Mode B EMAIL_DRAFT blocks.
  - __init__(self, paths: core.Paths, store: core.StateStore, renderer: Optional[message.HtmlRenderer] = None, config: Optional[core.ProjectConfig] = None) -> None - Bind workspace paths, state store, prose renderer, and campaign config.
  - normalizeSlug(cls, raw_slug: str, prefix: str = 'rfq') -> str - Normalize an arbitrary key into a safe <=64-char EMAIL_DRAFT slug.
  - buildPayload(cls, to_addrs: Any, subject: str, body_md: str, cc_addrs: Any = None, account: str = '', in_reply_to: Optional[str] = None, references: Any = None, slug: str = '', stage_mode: str = DEFAULT_STAGE_MODE, forbidden_terms: Sequence[str] = ()) -> Dict[str, Any] - Build a schema-validated, zero-backtick EMAIL_DRAFT JSON dictionary.
  - formatBlock(cls, payload: Mapping[str, Any]) -> str - Validate allowlisted keys and render one standalone EMAIL_DRAFT block.
  - formatBlocks(cls, payloads: Sequence[Mapping[str, Any]]) -> str - Render zero or more EMAIL_DRAFT payloads separated by blank lines.
  - exportReplies(self, all_records: List[dict], state: dict, draft_file: Path, stage_mode: str = DEFAULT_STAGE_MODE) -> Dict[str, Any] - Validate draft_file offline and export reply EMAIL_DRAFT blocks.
  - exportNudges(self, records: List[dict], state: dict, ledger: dict, nudge_md_fn: Callable[[dict, str], str], stalled_days: int = status.Reporter.DEFAULT_STALLED_DAYS, limit: Optional[int] = None, now_ts: Optional[float] = None, stage_mode: str = DEFAULT_STAGE_MODE) -> Dict[str, Any] - Compile stalled follow-up threads offline into EMAIL_DRAFT blocks.

### mail/lib/python/mxy/mail/dispatch/OutboundSender.py (632 lines, 23,583 bytes | Test: OK (mail/tests/python/mxy/mail/dispatch/TestOutboundSender.py))

- Summary: Initial RFQ previewer, cold Gmail Drafts stager, and TTY-locked SMTP sender.
- WMC Imports: mxy.mail (catalog), mxy.mail (core), mxy.mail (message)
- Class OutboundSender - Renders previews, stages cold initial drafts, and transmits SMTP RFQs.
  - __init__(self, paths: core.Paths, store: core.StateStore, config: Optional[core.ProjectConfig] = None, sleep_fn: Optional[Callable[[float], None]] = None, draft_client: Optional[DraftClient] = None) -> None - Bind workspace paths, state store, config, sleep, and client.
  - augmentQuery(base_query: str, records: Sequence[dict]) -> str - Append outreach recipient To terms onto base Gmail X-GM-RAW query.
  - runPreview(self, records: List[dict], limit: Optional[int] = None, overwrite: bool = False) -> None - Render initial outbound RFQ and outreach previews into out_rfqs/.
  - stageUpsertedInitials(self, imap: imaplib.IMAP4_SSL, all_records: List[dict], state: dict, contacts_to_upsert: List[dict], replies_list: List[dict], contact_mgr: Optional[catalog.ContactUpserter] = None, overwrite: bool = False, renderer: Optional[message.HtmlRenderer] = None) -> Tuple[List[dict], int] - Upsert contacts and stage any new initial outreach drafts in Gmail.
  - runStage(self, imap: imaplib.IMAP4_SSL, records: List[dict], all_records: List[dict], state: dict, limit: Optional[int] = None, self_test: bool = False, force_new_recipients: bool = False, force_restage: bool = False) -> None - Stage cold initial RFQ and outreach drafts into [Gmail]/Drafts.
  - runSend(self, imap: imaplib.IMAP4_SSL, smtp_host: str, smtp_port: int, app_pw: str, ssl_ctx: ssl.SSLContext, records: List[dict], all_records: List[dict], state: dict, limit: Optional[int] = None, self_test: bool = False, force_new_recipients: bool = False) -> None - Transmit unsent initial/replacement RFQs via SMTP after TTY lock.

### mail/lib/python/mxy/mail/dispatch/OutreachStager.py (529 lines, 20,306 bytes | Test: OK (mail/tests/python/mxy/mail/dispatch/TestOutreachStager.py))

- Summary: Portal-safe RFQ contact shard upserter and human-gated draft stager.
- WMC Imports: mxy.core (workspace), mxy.mail (catalog), mxy.mail (core), mxy.mail (message)
- Class OutreachStager - Upserts validated contacts and stages human-gated outreach drafts.
  - __init__(self, paths: core.Paths, config: Optional[core.ProjectConfig] = None, upsert_mgr: Optional[catalog.ContactUpserter] = None, store: Optional[core.StateStore] = None, renderer: Optional[message.HtmlRenderer] = None, imap_factory: Optional[Callable[[], Any]] = None, clock_fn: Callable[[], float] = time.time, draft_client: Optional[DraftClient] = None) -> None - Bind RFQ workspace paths, strictest-union OPSEC config, and seams.
  - sanitizeText(cls, raw_value: Any, allow_newlines: bool = False) -> str - Normalize names, strip backticks/D-tags, reject DO-NOT-INGEST.
  - resolvePolicy(self, primary_category: str, roles: Sequence[str] = (), nda_signed: bool = False, opsec_tier: Optional[int] = None) -> Dict[str, Any] - Resolve strictest-union ProjectConfig OPSEC policy across roles.
  - validateOpsec(self, primary_category: str, roles: Sequence[str] = (), nda_signed: bool = False, opsec_tier: Optional[int] = None, subject: str = '', markdown_body: str = '', context_label: str = 'portal_outreach') -> Dict[str, Any] - Validate outbound subject and Markdown body against OPSEC rules.
  - gmailUrl(self, contact_key: str, name: str, emails: Sequence[str], thread_query: str = '', state: Optional[Mapping[str, Any]] = None) -> str - Build account-scoped Gmail URL for an upserted contact record.
  - upsertAndStage(self, payload: Mapping[str, Any]) -> Dict[str, Any] - Validate OPSEC, upsert contact shard, and stage outreach draft.

### mail/lib/python/mxy/mail/dispatch/ReplyHeaders.py (550 lines, 22,109 bytes | Test: OK (mail/tests/python/mxy/mail/dispatch/TestReplyHeaders.py))

- WMC Imports: mxy.core (mail), mxy.mail (catalog), mxy.mail (core), mxy.mail (message), mxy.mail (status)
- Class ReplyHeaders - Computes leak-safe reply headers, forked subjects, and validated drafts.
  - __init__(self, config: Optional[core.ProjectConfig] = None, renderer: Optional[message.HtmlRenderer] = None) -> None - Bind campaign configuration and Gmail HTML prose renderer.
  - collectBurst(msgs: List[dict]) -> List[dict] - Return messages since the last WADE_OUTBOUND message for burst CCs.
  - isMultiVendorTo(cls, outbound_to_addrs: List[str], record: dict, primary_set: Optional[Set[str]] = None) -> bool - Return True when WADE_OUTBOUND To spans foreign vendors or domains.
  - normalizeReplyTargets(cls, last_msg: Optional[Mapping[str, Any]], sender_email: str, fallback_to: Any, base_cc: Any = (), extra_cc: Any = (), excluded_addrs: Sequence[str] = (), allowed_addrs: Sequence[str] = (), allowed_domains: Sequence[str] = (), to_override: Optional[object] = None, burst_msgs: Optional[Sequence[Mapping[str, Any]]] = None) -> Tuple[str, str] - Compute campaign-agnostic leak-safe (To, Cc) headers from DTOs.
  - buildReplyAll(cls, last_msg: Optional[dict], record: dict, entry_extra_cc: Optional[List[str]] = None, to_override: Optional[object] = None, burst_msgs: Optional[List[dict]] = None) -> Tuple[str, str] - Compute leak-safe (To, Cc) headers for a threaded reply.
  - ensureRePrefix(subject_str: str) -> str - Ensure subject_str begins with Re: without duplicating prefixes.
  - normalizeReplySpec(cls, msgs: Sequence[Mapping[str, Any]], fallback_subject: str = '', subject_override: Optional[object] = None, fork_label: str = '', noise_directions: Sequence[str] = ('BOUNCE_DSN', 'VENDOR_OOO')) -> Dict[str, Optional[str]] - Normalize campaign-agnostic subject, In-Reply-To, and References.
  - resolveSubjectRefs(cls, record: dict, msgs: Sequence[dict], subj_override: Optional[object] = None) -> Tuple[str, Optional[str], Optional[str]] - Resolve (subject, in_reply_to, references) for active or silent threads.
  - buildReplyMime(self, rec: dict, key: str, to_addr: str, cc_str: str, subj: str, plain_body: str, html_body: str, target_id: str = '', in_reply_to: Optional[str] = None, refs: Optional[str] = None, tag_kind: str = 'reply') -> EmailMessage - Construct an unfolded threaded reply or nudge EmailMessage.
  - validateFullDraft(self, draft_file: Path, all_records: List[dict]) -> Dict[str, List[dict]] - Validate project_slug, rfq_key membership, upserts, and OPSEC pre-IMAP.
  - validateDraft(self, draft_file: Path, all_records: List[dict]) -> Tuple[List[dict], List[dict]] - Validate draft_file pre-IMAP; return (replies_to_stage, quotes).

### mail/lib/python/mxy/mail/hub/Adapter.py (140 lines, 5,465 bytes | Test: OK (mail/tests/python/mxy/mail/hub/TestAdapter.py))

- Summary: Pluggable switchboard hub adapter contract and Google account guards.
- Class Adapter - Base contract for Workspace Chat and self-hosted web/relay adapters.
  - __init__(self, account_email: str = '') -> None - Bind normalized operator account email for eligibility checks.
  - normalizeEmail(raw_account: str) -> str - Extract and lowercase an RFC-style email address from raw text.
  - extractDomain(cls, raw_account: str) -> str - Return lowercase domain portion of raw_account, or empty string.
  - isConsumerAccount(cls, raw_account: str) -> bool - Return True when raw_account uses gmail.com or googlemail.com.
  - isWorkspaceAccount(cls, raw_account: str) -> bool - Return True when raw_account uses a non-consumer custom domain.
  - selectAdapterKind(cls, raw_account: str) -> str - Select google_chat_workspace for Workspace domains else web hub.
  - adapterKind(self) -> str - Return canonical adapter identifier string.
  - supportsAccount(self, account_email: Optional[str] = None) -> bool - Return True when this adapter supports target or bound account.
  - assertSupported(self, account_email: Optional[str] = None) -> str - Verify adapter compatibility for account or raise PermissionError.
  - postJson(url: str, payload: Mapping[str, Any], headers: Optional[Mapping[str, str]] = None, timeout_sec: float = 15.0) -> Tuple[int, Dict[str, Any]] - Send an HTTP JSON POST request and return (status_code, dict).
  - publishEnvelope(self, envelope: MessageEnvelope, contact: Optional[Mapping[str, Any]] = None) -> Dict[str, Any] - Publish an inbound or outbound envelope into the hub surface.

### mail/lib/python/mxy/mail/hub/ChatAdapter.py (298 lines, 10,826 bytes | Test: OK (mail/tests/python/mxy/mail/hub/TestChatAdapter.py))

- Summary: Google Workspace Chat threaded space adapter with Cards v2 and HTTP seam.
- WMC Imports: mxy.core (workspace), mxy.mail (core)
- Class ChatAdapter(Adapter) - Publishes per-recipient MetaComm threads into Google Chat spaces.
  - resolveAccountEmail(cls, paths: Optional[core.Paths] = None, account_email: str = '', config: Optional[core.ProjectConfig] = None, environ: Optional[Mapping[str, str]] = None) -> str - Resolve Workspace account email from arg, config, file, or env.
  - __init__(self, paths: core.Paths, account_email: str = '', webhook_url: str = '', space_name: str = '', bearer_token: str = '', http_transport: Optional[HttpTransportFn] = None, config: Optional[core.ProjectConfig] = None, environ: Optional[Mapping[str, str]] = None) -> None - Bind Workspace account, space or webhook endpoint, and HTTP seam.
  - threadsPath(self) -> Path - Return path to persisted Google Chat per-recipient bindings.
  - supportsAccount(self, account_email: Optional[str] = None) -> bool - Return True strictly for non-consumer Google Workspace accounts.
  - loadBindings(self) -> Dict[str, Dict[str, Any]] - Load persisted thread_key to Google Chat thread metadata mapping.
  - resolveThreadKey(self, envelope: MessageEnvelope) -> str - Resolve deterministic Google Chat threadKey for envelope.
  - buildTargetUrl(self) -> Tuple[str, Dict[str, str]] - Construct Google Chat webhook or REST API URL and headers.
  - buildCardPayload(self, envelope: MessageEnvelope, contact: Optional[Mapping[str, Any]] = None) -> Dict[str, Any] - Format a Google Chat Cards v2 threaded message payload.
  - publishEnvelope(self, envelope: MessageEnvelope, contact: Optional[Mapping[str, Any]] = None) -> Dict[str, Any] - Dispatch envelope to Google Chat and persist thread binding.

### mail/lib/python/mxy/mail/hub/MessageEnvelope.py (320 lines, 12,116 bytes | Test: OK (mail/tests/python/mxy/mail/hub/TestMessageEnvelope.py))

- Summary: Canonical multi-channel message envelope with OpenClaw webhook parsing.
- WMC Imports: mxy.mail (catalog)
- Class MessageEnvelope - Immutable multi-channel message frame for inbound and outbound hops.
  - utcNowIso(now_ts: Optional[float] = None) -> str - Format epoch seconds or current UTC time as YYYY-MM-DDTHH:MM:SSZ.
  - buildThreadKey(project_slug: str, contact_key: str) -> str - Build isolated per-recipient thread key scoped to project_slug.
  - buildQuarantineKey(cls, channel: str, normalized_handle: str) -> str - Build isolated quarantine contact_key for unrecognized sender.
  - dedupKey(self) -> Tuple[str, str] - Return idempotent (channel, external_id) deduplication tuple.
  - fromWebhook(cls, project_slug: str, channel: str, payload: Mapping[str, Any], contact_key: str = '', quarantined: bool = False, now_ts: Optional[float] = None) -> 'MessageEnvelope' - Normalize an OpenClaw or relay inbound webhook into an envelope.
  - createOutbound(cls, project_slug: str, channel: str, sender_handle: str, recipient_handle: str, contact_key: str, body: str, subject: str = '', external_id: str = '', campaign_profile: str = '', meta: Optional[Mapping[str, Any]] = None, now_ts: Optional[float] = None) -> 'MessageEnvelope' - Construct a validated outbound envelope for a verified contact.
  - toDict(self) -> Dict[str, Any] - Serialize envelope into a JSON-compatible dictionary.
  - toJsonlLine(self) -> str - Serialize envelope as a compact single-line JSON record.
  - fromDict(cls, raw: Mapping[str, Any]) -> 'MessageEnvelope' - Hydrate MessageEnvelope from a parsed dictionary.
  - fromJsonlLine(cls, line: str) -> 'MessageEnvelope' - Parse a single JSONL line into a MessageEnvelope.

### mail/lib/python/mxy/mail/hub/Server.py (565 lines, 21,205 bytes | Test: OK (mail/tests/python/mxy/mail/hub/TestServer.py))

- Summary: BorgWebServer-backed MetaComm switchboard HTTP gateway and webhook router.
- WMC Imports: mxy.core (web), mxy.mail (core)
- Class Server - Composes BorgWebServer with webhooks, RBAC thread views, and staging.
  - __init__(self, paths: core.Paths, config: Optional[core.ProjectConfig] = None, router: Optional[ThreadRouter] = None, hub_adapter: Optional[Adapter] = None, auth: Optional[Any] = None, policy: Optional[Any] = None, webhook_secret: str = '', auth_secret: str = 'wmc-metacomm-local-dev-secret', web_root: Optional[Path] = None, actions: Optional[Sequence[Mapping[str, Any]]] = None, cli_runner: Optional[Callable[[List[str], float], Tuple[int, str, str]]] = None, clock_fn: Callable[[], float] = time.time) -> None - Bind workspace paths, ThreadRouter, Adapter, and BorgWebServer.
  - defaultActions(cls, project_slug: str, projects_root: Optional[Path] = None) -> List[Dict[str, Any]] - Build root-only /actionz descriptors for auto cycle and cockpit.
  - defaultPolicy(cls, root_email: str = '') -> Any - Create default RBAC policy for root, operator, advisor, and public.
  - verifySignature(self, headers: Mapping[str, str], raw_body: bytes) -> bool - Verify OpenClaw webhook shared token or HMAC-SHA256 signature.
  - dispatchRequest(self, method: str, raw_target: str, headers: Optional[Mapping[str, str]] = None, body: bytes = b'') -> Tuple[int, Dict[str, str], Iterator[bytes]] - Route /api/metacomm/* endpoints and delegate static/Borg routes.
  - resolvePort(cls, environ: Optional[Mapping[str, str]] = None) -> int - Return valid PORT env override in 1..65535 or DEFAULT_PORT 7703.
  - createHttpServer(self, host: str = '127.0.0.1', port: Optional[int] = None, bind_and_activate: bool = True) -> ThreadingHTTPServer - Create a ThreadingHTTPServer bound to Server.dispatchRequest.

### mail/lib/python/mxy/mail/hub/ThreadRouter.py (592 lines, 22,224 bytes | Test: OK (mail/tests/python/mxy/mail/hub/TestThreadRouter.py))

- Summary: Idempotent multi-channel thread router and human-gated outbound stager.
- WMC Imports: mxy.core (workspace), mxy.mail (catalog), mxy.mail (core), mxy.mail (message)
- Class ThreadRouter - Routes inbound webhooks to isolated threads and gates outbound replies.
  - __init__(self, paths: core.Paths, config: Optional[core.ProjectConfig] = None, directory: Optional[catalog.ContactDir] = None, profiles: Optional[catalog.ProfileCatalog] = None, outbound_sender: Optional[Callable[[MessageEnvelope, Dict[str, Any]], Optional[str]]] = None, clock_fn: Callable[[], float] = time.time) -> None - Bind workspace paths, contact directory, profiles, and IO seams.
  - ledgerPath(self) -> Path - Return append-only project/data/mail/metacomm/messages_ledger.jsonl.
  - stagingPath(self) -> Path - Return project/data/mail/metacomm/outbound_staging.json path.
  - loadEnvelopes(self) -> List[MessageEnvelope] - Load chronological envelopes from JSONL ledger, deduplicating.
  - envelopesForContact(self, contact_key: str, include_quarantined: bool = False) -> List[Dict[str, Any]] - Return chronological METACOMM_MSG dicts for contact_key.
  - refreshTranscript(self, contact_key: str, record: Optional[Mapping[str, Any]] = None, emails: Sequence[Mapping[str, Any]] = (), call_logs: Sequence[Mapping[str, Any]] = ()) -> Optional[Dict[str, Any]] - Compile transcript.md for contact_key including METACOMM_MSG nodes.
  - ingestInbound(self, channel: str, payload: Mapping[str, Any], directory_snapshot: Optional[Mapping[str, Dict[str, Any]]] = None) -> Dict[str, Any] - Ingest an inbound webhook payload idempotently into its thread.
  - loadStaged(self) -> Dict[str, Dict[str, Any]] - Load staged outbound reply records keyed by stage_id.
  - listThreads(self, include_quarantined: bool = False) -> List[Dict[str, Any]] - Aggregate chronological per-recipient threads and staging state.
  - getThread(self, contact_or_thread_key: str) -> Dict[str, Any] - Return isolated thread view for contact or thread key.
  - stageOutbound(self, contact_key: str, body: str, subject: str = '', channel: Optional[str] = None, profile_id: Optional[str] = None, sender_handle: str = '') -> Dict[str, Any] - Validate OPSEC and stage a human-gated PENDING_APPROVAL reply.
  - approveOutbound(self, stage_id: str, approved_by: str = 'operator', send_fn: Optional[Callable[[MessageEnvelope, Dict[str, Any]], Optional[str]]] = None) -> Dict[str, Any] - Approve a staged outbound reply, re-verify OPSEC, send, and log.
  - rejectOutbound(self, stage_id: str, reason: str = '') -> Dict[str, Any] - Mark a staged outbound draft REJECTED without sending or logging.

### mail/lib/python/mxy/mail/hub/WebAdapter.py (239 lines, 9,338 bytes | Test: OK (mail/tests/python/mxy/mail/hub/TestWebAdapter.py))

- Summary: Self-hosted web switchboard feed adapter with Telegram and Discord relays.
- WMC Imports: mxy.core (workspace), mxy.mail (core)
- Class WebAdapter(Adapter) - Persists unified web-hub thread feeds and relays to Telegram/Discord.
  - __init__(self, paths: core.Paths, account_email: str = '', telegram_bot_token: str = '', telegram_chat_id: str = '', telegram_topics: Optional[Mapping[str, int]] = None, discord_webhook_url: str = '', http_transport: Optional[HttpTransportFn] = None) -> None - Bind workspace paths, operator account, and optional bot relays.
  - feedPath(self) -> Path - Return canonical path to project/data/mail/metacomm/web_hub_feed.json.
  - supportsAccount(self, account_email: Optional[str] = None) -> bool - Return True for consumer Gmail, Workspace, and offline accounts.
  - loadFeed(self) -> Dict[str, Any] - Load persisted web-hub feed cards and per-thread relay bindings.
  - formatCard(envelope: MessageEnvelope, contact: Optional[Mapping[str, Any]] = None) -> Dict[str, Any] - Build a sanitized web-hub card dictionary from envelope metadata.
  - buildTelegramReq(self, card: Mapping[str, Any]) -> Optional[Tuple[str, Dict[str, Any]]] - Build Telegram Bot sendMessage URL and JSON body when configured.
  - buildDiscordReq(self, card: Mapping[str, Any], discord_thread_id: str = '') -> Optional[Tuple[str, Dict[str, Any]]] - Build Discord webhook URL and JSON body with thread isolation.
  - publishEnvelope(self, envelope: MessageEnvelope, contact: Optional[Mapping[str, Any]] = None) -> Dict[str, Any] - Persist card to web_hub_feed.json idempotently and trigger relays.

### mail/lib/python/mxy/mail/message/DmarcGraduationEvaluator.py (452 lines, 18,035 bytes | Test: OK (mail/tests/python/mxy/mail/message/TestDmarcGraduationEvaluator.py))

- Summary: Multi-day DMARC graduation verifier and app-mail subdomain isolation check.
- WMC Imports: mxy.mail (core)
- Class DmarcGraduationEvaluator - Evaluates DMARC RUA readiness for p=quarantine/reject and subdomain split.
  - computeSpan(cls, reports: Sequence[Mapping[str, Any]]) -> Dict[str, Any] - Compute observation span days and distinct UTC dates from RUA reports.
  - recommendedDns(cls, domain: str, target_policy: str = DEFAULT_TARGET_POLICY, mail_subdomain: str = DEFAULT_MAIL_SUBDOMAIN, rua_email: str = '', spf_include: str = DEFAULT_SPF_INCLUDE) -> Dict[str, Any] - Build exact DNS TXT upgrade records for DMARC, SPF -all, and mail sub.
  - checkSubdomainIsolation(cls, domain: str, records: Sequence[Mapping[str, Any]], mail_subdomain: str = DEFAULT_MAIL_SUBDOMAIN, policy: Optional[core.IdentityPolicy] = None) -> Dict[str, Any] - Inspect RUA records for third-party or failing app mail on the apex.
  - evaluate(cls, reports: Sequence[Mapping[str, Any]], domains: Sequence[str] = (), config: Optional[core.ProjectConfig] = None, min_days: int = DEFAULT_MIN_DAYS, min_pass_pct: float = DEFAULT_MIN_PASS_PCT, target_policy: str = DEFAULT_TARGET_POLICY, mail_subdomain: str = DEFAULT_MAIL_SUBDOMAIN) -> Dict[str, Any] - Evaluate multi-day RUA reports for DMARC and subdomain graduation.
  - renderReport(cls, result: Mapping[str, Any]) -> str - Render zero-backtick strictly <= 80-column graduation summary.

### mail/lib/python/mxy/mail/message/DocExtractor.py (371 lines, 14,603 bytes | Test: OK (mail/tests/python/mxy/mail/message/TestDocExtractor.py))

- Summary: Attachment text/table extractor with stdlib DOCX/PPTX and local PDF OCR.
- WMC Imports: mxy.core (mail), mxy.mail (core)
- Class DocExtractor - Extracts text and tables from attachments with DOCX/PPTX and PDF OCR.
  - __init__(self, cmd_runner: Optional[Callable[..., Any]] = None, which_fn: Optional[Callable[[str], Optional[str]]] = None, pdf_text_fn: Optional[Callable[[Path], str]] = None) -> None - Bind optional subprocess, binary-lookup, and PDF-text seams.
  - extractDocx(cls, file_path: Path) -> str - Extract paragraphs, tables, headers, and footers from a DOCX file.
  - extractPptx(cls, file_path: Path) -> str - Extract ordered slide text, tables, and speaker notes from a PPTX.
  - ocrPdf(self, file_path: Path) -> Tuple[str, Optional[str]] - Attempt local PDF OCR and return (extracted_text, engine_name).
  - extractText(self, file_path: Path) -> Tuple[str, Dict[str, object]] - Extract text or Markdown tables from file_path with OCR metadata.
  - upgradePdfs(self, uid_cache: dict, paths: core.Paths, force_reocr: bool = False) -> int - Re-extract legacy PDF, DOCX, or PPTX stubs in uid_cache.

### mail/lib/python/mxy/mail/message/EpisodePartitioner.py (601 lines, 21,529 bytes | Test: OK (mail/tests/python/mxy/mail/message/TestEpisodePartitioner.py))

- Summary: Two-mode RFQ counterparty merger and general-inbox episode partitioner.
- Class EpisodePartitioner - Merges Mode-1 RFQ channels and splits Mode-2 inbox References graphs.
  - __init__(self, epoch_max_bytes: int = EPOCH_MAX_BYTES, dormancy_days: float = DEFAULT_DORMANCY_DAYS) -> None - Configure byte rotation threshold and Mode-2 dormancy window.
  - normalizeSubject(cls, raw_subject: str) -> str - Strip reply/forward prefixes and normalize subject whitespace.
  - extractHandles(item: Mapping[str, Any]) -> Set[str] - Extract normalized lowercase email or channel participant handles.
  - parseRefs(cls, raw_val: Any) -> List[str] - Parse deduplicated RFC 822 Message-ID tokens from header values.
  - estimateBytes(cls, node: Mapping[str, Any], inline_max: int = SidecarWriter.INLINE_MAX_BYTES) -> int - Estimate compiled UTF-8 byte footprint for a single node.
  - classifyBulk(cls, msg: Mapping[str, Any]) -> Optional[str] - Return bulk/automated filter category for Mode-2 inbox mail.
  - filterInbox(cls, messages: Sequence[Mapping[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]] - Partition general-inbox messages into (kept, filtered_noise).
  - rotateShards(self, nodes: Sequence[Mapping[str, Any]], base_overhead: int = 1024) -> List[Dict[str, Any]] - Pack complete chronological nodes into <= ~180 KB epoch shards.
  - mergeMode1(self, project_slug: str, rfq_key: str, emails: Sequence[Mapping[str, Any]] = (), call_logs: Sequence[Mapping[str, Any]] = (), metacomm_msgs: Sequence[Mapping[str, Any]] = (), audiox_meetings: Sequence[Mapping[str, Any]] = ()) -> Dict[str, Any] - Merge all counterparty channels and rotate shards above ~180 KB.
  - buildRefComponents(cls, messages: Sequence[Mapping[str, Any]]) -> List[List[Dict[str, Any]]] - Group messages into connected RFC 822 References graph components.
  - splitMode2(self, messages: Sequence[Mapping[str, Any]], prefilter: bool = True, dormancy_days: Optional[float] = None) -> Dict[str, Any] - Pre-filter Mode-2 inbox noise and split References into episodes.

### mail/lib/python/mxy/mail/message/HtmlRenderer.py (191 lines, 7,225 bytes | Test: OK (mail/tests/python/mxy/mail/message/TestHtmlRenderer.py))

- Summary: Outbound prose sanitizer, 2-level Gmail HTML renderer, and draft loader.
- WMC Imports: mxy.core (mail)
- Class HtmlRenderer - Sanitizes AI punctuation tells and compiles Markdown into Gmail HTML.
  - __init__(self, sender_email: str = '', signature_exact_matches: Optional[Sequence[str]] = None, signature_prefix_matches: Optional[Sequence[str]] = None, ref_labels: Optional[Sequence[str]] = None) -> None - Configure sender email, signature markers, and reference labels.
  - escapeMdCell(val: Any) -> str - Escape pipe and newline characters for Markdown table cells.
  - renumberItems(items_list: List[str]) -> List[str] - Renumber filtered 'Item N' prefixes sequentially starting at 1.
  - boldLeadIn(text: str) -> str - Bold leading label before colon or 'Item N -' when unbolded.
  - sanitizeProse(md_body: str) -> str - Strip inline backticks and normalize em/en-dashes to hyphens.
  - formatInlineMd(escaped_text: str) -> str - Convert **bold** spans to strong tags on HTML-escaped text.
  - classifyListLine(raw_line: str) -> Optional[Tuple[int, str, str]] - Return (level, 'ul'|'ol', item_text) for list lines, or None.
  - markdownToHtml(self, md_body: str) -> str - Convert Markdown prose into Gmail-safe HTML with 2-level lists.
  - stripMd(self, md_body: str) -> str - Sanitize outbound prose and strip Markdown headings and bolding.
  - parseDraftFile(draft_file: Path) -> Any - Load JSON draft_output.json or extract RFQ/JSON capture payload.

### mail/lib/python/mxy/mail/message/ImapIndexer.py (544 lines, 20,168 bytes | Test: OK (mail/tests/python/mxy/mail/message/TestImapIndexer.py))

- Summary: Bulk Gmail IMAP UID/header fetcher, domain sweeper, and project matcher.
- WMC Imports: mxy.core (mail), mxy.mail (catalog), mxy.mail (core)
- Class ImapIndexer - Indexes Gmail IMAP mailboxes and matches vendor headers per project.
  - safeLogout(imap: imaplib.IMAP4_SSL) -> None - Close IMAP session cleanly without raising socket teardown errors.
  - quoteRaw(gm_query: str) -> str - Escape backslashes and double quotes for IMAP X-GM-RAW queries.
  - selectMailbox(imap: imaplib.IMAP4_SSL, mailbox: str, readonly: bool = True) -> Tuple[bool, Optional[str]] - Select mailbox and return (ok, uidvalidity_str).
  - ensureLabel(imap: imaplib.IMAP4_SSL, label_name: str) -> None - Create Gmail label via IMAP if it does not already exist.
  - applyLabel(imap: imaplib.IMAP4_SSL, mailbox: str, uids: List[bytes], label_name: str) -> None - Apply +X-GM-LABELS to UIDs in chunks of 100 and restore readonly.
  - fetchHeaders(cls, imap: imaplib.IMAP4_SSL, uids: List[bytes]) -> List[dict] - Bulk-fetch X-GM-THRID, X-GM-LABELS, and routing headers for UIDs.
  - indexHeaders(cls, imap: imaplib.IMAP4_SSL, mailbox: str, gm_query: str) -> List[dict] - Search mailbox via X-GM-RAW and return parsed header entries.
  - matchVendor(cls, index_entries: List[dict], record: dict, all_records: Optional[List[dict]] = None, config: Optional[core.ProjectConfig] = None) -> List[dict] - Match Sent/Drafts headers to record, disambiguating shared contacts.
  - hasReplyDraft(cls, draft_entries: List[dict], record: dict, target_id: str, gm_thrids: List[str], config: Optional[core.ProjectConfig] = None) -> bool - Return True when Drafts already holds an unsent reply for target_id.
  - findExternalUids(cls, imap: imaplib.IMAP4_SSL, mailbox: str, record: dict) -> List[bytes] - Search mailbox using record thread_query for external threads.
  - threadIdsForUids(imap: imaplib.IMAP4_SSL, uids: List[bytes], mailbox: Optional[str] = None) -> List[str] - Fetch deduplicated X-GM-THRID strings for a list of UIDs.
  - sweepDomains(cls, imap: imaplib.IMAP4_SSL, mailbox: str, records: List[dict], newer_than_days: int = 120, config: Optional[core.ProjectConfig] = None, watchlist: Optional[core.Watchlist] = None, wl_rules: Optional[List[dict]] = None) -> List[dict] - Sweep All Mail across vendor domains, contacts, and watchlist rules.
  - collectWatchUids(cls, entries: List[dict], watchlist: core.Watchlist, wl_rules: Optional[List[dict]] = None) -> Set[bytes] - Return UIDs matching unscoped campaign watchlist rules.
  - entryMatches(cls, entry: dict, record: dict, config: Optional[core.ProjectConfig] = None, watchlist: Optional[core.Watchlist] = None, wl_rules: Optional[List[dict]] = None, include_unscoped: bool = True) -> bool - Return True when header entry matches record or watchlist rule.

### mail/lib/python/mxy/mail/message/MailParser.py (328 lines, 12,507 bytes | Test: OK (mail/tests/python/mxy/mail/message/TestMailParser.py))

- Summary: RFC822 MIME parser, DSN bounce analyzer, OOO filter, and quote stripper.
- WMC Imports: mxy.core (mail), mxy.mail (catalog), mxy.mail (core)
- Class MailParser - Parses RFC822 messages, bounce DSNs, vacation OOOs, and ownership.
  - __init__(self, extractor: Optional[DocExtractor] = None, config: Optional[core.ProjectConfig] = None) -> None - Bind attachment text/OCR extractor and campaign configuration.
  - hasInlineCue(cls, top_text: str) -> bool - Return True when top_text announces inline answers in quoted text.
  - stripQuoted(cls, text: str) -> str - Remove quoted history unless top prose signals inline answers.
  - refreshInline(cls, uid_cache: dict) -> int - Recompute delta_body on cached messages announcing inline replies.
  - extractRefPrefixes(cls, text: str) -> Set[str] - Extract uppercase campaign reference prefixes from message text.
  - detectBounceDsn(self, msg: email.message.EmailMessage, from_hdr: str, subj_hdr: str, full_body: str) -> dict - Inspect MIME message for DSN bounce status, recipients, and keys.
  - isVacationOoo(cls, msg: email.message.EmailMessage, from_hdr: str, subj_hdr: str, delta_body: str, has_atts: bool, self_addrs: Optional[Set[str]] = None) -> bool - Return True when message is a pure vacation OOO without referrals.
  - parseEmailBytes(self, raw_bytes: bytes, att_cache_dir: Path) -> dict - Parse raw RFC822 bytes, attachments, and direction/project tags.
  - sharedIdentifiers(records: List[dict]) -> Tuple[Dict[str, int], Dict[str, int]] - Count domain and email frequency across records for shared contacts.
  - scoreSharedText(text: str, record: dict) -> int - Score keyword overlap when disambiguating shared vendor domains.
  - belongsToVendor(cls, parsed_msg: dict, record: dict, all_records: Optional[List[dict]] = None, shared_info: Optional[Tuple[Dict[str, int], Dict[str, int]]] = None, config: Optional[core.ProjectConfig] = None, watchlist: Optional[core.Watchlist] = None, wl_rules: Optional[List[dict]] = None) -> bool - Return True when parsed_msg belongs to record project and vendor.

### mail/lib/python/mxy/mail/message/SidecarWriter.py (300 lines, 11,648 bytes | Test: OK (mail/tests/python/mxy/mail/message/TestSidecarWriter.py))

- Summary: Lossless attachment Markdown sidecar writer with 16,384-byte inline gate.
- WMC Imports: mxy.mail (core)
- Class SidecarWriter - Persists untruncated attachment sidecars and renders inline/link blocks.
  - __init__(self, paths: Optional[core.Paths] = None, inline_max_bytes: int = INLINE_MAX_BYTES) -> None - Bind optional workspace Paths and inline UTF-8 byte ceiling.
  - textDigest(cls, raw_text: Any) -> str - Compute lowercase hex SHA-256 of line-normalized UTF-8 text.
  - sanitizeStem(cls, raw_filename: str) -> str - Sanitize attachment filename into a safe sidecar stem.
  - assertNotSibling(cls, target_path: Path) -> None - Raise ValueError if target_path collides with reserved siblings.
  - resolveSidecarPath(cls, att_dir: Path, raw_filename: str, sha256_hex: str) -> Path - Resolve idempotent or collision-disambiguated _stem.md path.
  - formatSidecarDoc(cls, filename: str, raw_text: str, sha256_hex: str, ocr_engine: Optional[str] = None, message_id: str = '') -> str - Format lossless YAML-headed Markdown sidecar with full body text.
  - writeAtomicSha256(path: Path, content: str) -> str - Write UTF-8 text atomically and verify on-disk SHA-256 digest.
  - buildPreview(cls, raw_text: str) -> str - Extract deterministic head preview lines for oversized attachments.
  - writeSidecar(self, rfq_key: str, att: Mapping[str, Any], vendor_dir: Optional[Path] = None, message_id: str = '') -> Dict[str, Any] - Persist untruncated extracted attachment text and return metadata.
  - renderBlock(self, rfq_key: str, att: Mapping[str, Any], vendor_dir: Optional[Path] = None, message_id: str = '', use_workspace_rel: bool = False) -> Tuple[List[str], Dict[str, Any]] - Render inline (<=16KB) or linked (>16KB) Markdown lines for att.
  - syncMessageAtts(self, rfq_key: str, messages: Sequence[dict], vendor_dir: Optional[Path] = None) -> List[Dict[str, Any]] - Write lossless sidecars across messages and annotate att dicts.

### mail/lib/python/mxy/mail/message/SyncProgress.py (219 lines, 8,168 bytes | Test: OK (mail/tests/python/mxy/mail/message/TestSyncProgress.py))

- Summary: Eager-header ProgressTable loop reporter and Output receipts for mail sync.
- WMC Imports: mxy.core (log), mxy.mail (core)
- Class SyncProgress - Renders eager ProgressTable sync loops and workspace Output receipts.
  - __init__(self, paths: core.Paths, config: core.ProjectConfig, stream: Optional[TextIO] = None, clock: Optional[Callable[[], float]] = None, quiet: bool = False, cmd_runner: Optional[Callable[..., Any]] = None, which_fn: Optional[Callable[[str], Optional[str]]] = None) -> None - Bind workspace paths, config, output stream, clock, and seams.
  - startDownloadTable(self, total: int, every: Optional[int] = None) -> log.ProgressTable - Create eager-header ProgressTable for downloading missing RFC822 UIDs.
  - startThreadTable(self, total: int, every: Optional[int] = 1) -> log.ProgressTable - Create eager-header ProgressTable for per-counterparty sync passes.
  - recordThread(self, table: log.ProgressTable, rec: dict, t_state: dict, pend_new: Sequence[str]) -> bool - Format counterparty sync state and emit one ProgressTable step row.
  - emitReceipts(self, actionable: Sequence[tuple], scanned_alerts: Sequence[str], elapsed: float, copy_clipboard: bool = False) -> List[str] - Emit workspace-relative Output receipts, PDF alerts, and CLI hints.

### mail/lib/python/mxy/mail/message/ThreadSyncer.py (652 lines, 28,622 bytes | Test: OK (mail/tests/python/mxy/mail/message/TestThreadSyncer.py))

- Summary: Four-pass incremental Gmail IMAP thread synchronizer and prompt builder.
- WMC Imports: mxy.mail (catalog), mxy.mail (core)
- Class ThreadSyncer - Synchronizes Gmail threads, bounce DSNs, and attachments per project.
  - __init__(self, paths: core.Paths, store: core.StateStore, parser: Optional[MailParser] = None, extractor: Optional[DocExtractor] = None, config: Optional[core.ProjectConfig] = None, progress: Optional[SyncProgress] = None, watchlist: Optional[core.Watchlist] = None) -> None - Bind workspace paths, state store, mail parser, OCR, and watchlist.
  - syncThreads(self, imap: imaplib.IMAP4_SSL, records: List[dict], all_records: List[dict], state: dict, uid_cache: dict, ledger: dict, copy_clipboard: bool = False, full_history: bool = False, notes: Optional[str] = None, reocr_pdfs: bool = False, newer_than_days: int = 120) -> None - Execute 4-pass IMAP sync and write transcripts, ledgers, and prompt.

### mail/lib/python/mxy/mail/message/TranscriptCompiler.py (639 lines, 28,191 bytes | Test: OK (mail/tests/python/mxy/mail/message/TestTranscriptCompiler.py))

- Summary: Deterministic YAML + 6-kind multi-channel RFQ transcript.md compiler.
- WMC Imports: mxy.mail (core)
- Class TranscriptCompiler - Compiles multi-channel RFQ histories into SHA-256-verified transcripts.
  - __init__(self, paths: core.Paths, config: Optional[core.ProjectConfig] = None, sidecar_writer: Optional[SidecarWriter] = None, partitioner: Optional[EpisodePartitioner] = None) -> None - Bind workspace paths, campaign config, sidecar writer, and splitter.
  - personSlug(raw_name: str, fallback_handle: str = '') -> str - Normalize display name or handle local-part into person__slug.
  - isBareAck(cls, text: str) -> bool - Return True when prose is a short courtesy ack with zero facts.
  - isSubstantive(cls, node: Mapping[str, Any]) -> bool - Return True when node advances last_substantive_node_id.
  - formatYaml(cls, meta: Mapping[str, Any]) -> str - Render deterministic YAML frontmatter fence from ordered mapping.
  - buildParticipants(self, record: Mapping[str, Any], nodes: Sequence[Mapping[str, Any]]) -> Dict[str, Dict[str, str]] - Build deterministic handle-to-identity participants dictionary.
  - compileNodes(self, merged_items: Sequence[Mapping[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, str]], str] - Build canonical nodes, causal dag_edges, and substantive watermark.
  - renderShard(self, frontmatter: Mapping[str, Any], rfq_key: str, nodes: Sequence[Mapping[str, Any]], vendor_dir: Optional[Path] = None) -> str - Render complete YAML frontmatter plus chronological node sections.
  - compileRecord(self, record: Mapping[str, Any], t_state: Optional[Mapping[str, Any]] = None, emails: Sequence[Mapping[str, Any]] = (), call_logs: Sequence[Mapping[str, Any]] = (), metacomm_msgs: Sequence[Mapping[str, Any]] = (), audiox_meetings: Sequence[Mapping[str, Any]] = (), last_synced_at: str = '', last_analyzed_node_id: str = '', vendor_dir: Optional[Path] = None) -> Dict[str, Any] - Compile frontmatter, nodes, and rotated shards for one RFQ record.
  - writeTranscript(self, record: Mapping[str, Any], t_state: Optional[Dict[str, Any]] = None, emails: Sequence[Mapping[str, Any]] = (), call_logs: Sequence[Mapping[str, Any]] = (), metacomm_msgs: Sequence[Mapping[str, Any]] = (), audiox_meetings: Sequence[Mapping[str, Any]] = (), last_synced_at: str = '', last_analyzed_node_id: str = '', symlink_legacy: bool = False, vendor_dir: Optional[Path] = None) -> Dict[str, Any] - Atomically persist transcript.md (+ epochs) and retire thread.md.
  - migrateLegacyMd(self, record: Mapping[str, Any], legacy_path: Path, last_synced_at: str = '', symlink_legacy: bool = False) -> Dict[str, Any] - Losslessly wrap an uncached legacy thread.md into transcript.md.

### mail/lib/python/mxy/mail/message/VendorMatcher.py (307 lines, 10,638 bytes | Test: OK (mail/tests/python/mxy/mail/message/TestVendorMatcher.py))

- Summary: Cross-project email ownership matcher and shared-inbox disambiguator.
- WMC Imports: mxy.mail (catalog), mxy.mail (core)
- Class VendorMatcher - Matches parsed RFC822 messages to project-isolated vendor threads.
  - extractRefPrefixes(cls, text: str) -> Set[str] - Extract uppercase campaign reference prefixes from message text.
  - sharedIdentifiers(records: List[dict]) -> Tuple[Dict[str, int], Dict[str, int]] - Count domain and email frequency across records for shared contacts.
  - scoreSharedText(cls, text: str, record: dict) -> int - Score keyword overlap when disambiguating shared vendor domains.
  - belongsToVendor(cls, parsed_msg: dict, record: dict, all_records: Optional[List[dict]] = None, shared_info: Optional[Tuple[Dict[str, int], Dict[str, int]]] = None, config: Optional[core.ProjectConfig] = None, watchlist: Optional[core.Watchlist] = None, wl_rules: Optional[List[dict]] = None) -> bool - Return True when parsed_msg belongs to record project and vendor.

### mail/lib/python/mxy/mail/status/CardRenderer.py (622 lines, 23,444 bytes | Test: OK (mail/tests/python/mxy/mail/status/TestCardRenderer.py))

- Summary: HTML5 card, KPI strip, BOM table, and vendor row renderer for RFQ status.
- WMC Imports: mxy.mail (catalog), mxy.mail (core)
- Class CardRenderer - Renders KPI strips, BOM variance tables, and category HTML5 cards.
  - openTag(name: str, attrs: Optional[Dict[str, Optional[str]]] = None) -> str - Build an opening HTML tag via hex escapes safe from stream filters.
  - el(name: str, content: str = '', attrs: Optional[Dict[str, Optional[str]]] = None) -> str - Wrap raw HTML content inside an opening and closing tag.
  - stylesheet(cls) -> str - Return standalone CSS loaded from tracked mail/web/status_report.css.
  - gmailThreadUrl(record: dict, t_st: Optional[dict] = None, gmail_user: str = '') -> str - Build account-scoped Gmail URL for thread ID or RFC822 search.
  - renderBadge(cls, text: str, tone: str = 'neutral') -> str - Render a styled urgency or status pill span.
  - renderKpiStrip(cls, model: Mapping[str, Any], stalled_days: int) -> str - Render top four-card KPI summary grid for the HTML5 dashboard.
  - renderBomTable(cls, bom_rows: Sequence[Mapping[str, Any]], cur_code: str) -> str - Render Predicted-vs-Quoted BOM HTML table for a package card.
  - renderVendorRows(cls, vendors: Sequence[Mapping[str, Any]], summaries: Mapping[str, Any], gmail_user: str = '') -> str - Render per-vendor status, mailto/tel links, quotes, and summaries.
  - renderCategorySec(cls, cat: Mapping[str, Any], cur_code: str, stalled_days: int, summaries: Mapping[str, Any], gmail_user: str = '') -> str - Render collapsible BOM category card with Overview, BOM, Vendors.
  - renderOutreachSec(cls, ocat: Mapping[str, Any], state: Mapping[str, Any], stalled_days: int, summaries: Mapping[str, Any], gmail_user: str = '') -> str - Render collapsible stakeholder outreach shard card.

### mail/lib/python/mxy/mail/status/CockpitExporter.py (622 lines, 26,534 bytes | Test: OK (mail/tests/python/mxy/mail/status/TestCockpitExporter.py))

- Summary: Gate-1 viability cockpit JSON exporter with SKU variance and RBAC.
- WMC Imports: mxy.mail (core), mxy.mail (dispatch)
- Class CockpitExporter - Exports Gate-1 viability cockpit JSON with role-scoped OPSEC redaction.
  - __init__(self, paths: core.Paths, store: core.StateStore, config: Optional[core.ProjectConfig] = None, reporter: Optional[Reporter] = None, call_mgr: Optional[dispatch.CallWorkflow] = None) -> None - Bind workspace paths, state store, config, reporter, and calls.
  - outputPath(self) -> Path - Return canonical domain output path for cockpit_summary.json.
  - validateRole(cls, role: str) -> str - Normalize and validate cockpit viewer role against ALLOWED_ROLES.
  - classifyBucket(cls, eff_status: str, quote_scope: str) -> str - Classify a vendor thread into one mutually exclusive funnel bucket.
  - redactEmails(cls, text: str) -> str - Replace RFC-style email addresses inside free text with token.
  - buildPayload(self, records: Sequence[dict], state: dict, ledger: dict, role: str = 'root', stalled_days: int = Reporter.DEFAULT_STALLED_DAYS, now_ts: Optional[float] = None, thread_summaries: Optional[dict] = None) -> Dict[str, Any] - Build role-scoped Gate-1 viability cockpit dictionary.
  - projectForRole(cls, payload: Mapping[str, Any], role: str) -> Dict[str, Any] - Return deep-copied cockpit payload projected to viewer role.
  - exportCockpit(self, records: Sequence[dict], state: dict, ledger: dict, role: str = 'root', output_path: Optional[Path] = None, stalled_days: int = Reporter.DEFAULT_STALLED_DAYS, now_ts: Optional[float] = None, thread_summaries: Optional[dict] = None) -> Tuple[Path, Dict[str, Any]] - Build and atomically persist cockpit_summary.json; return receipt.

### mail/lib/python/mxy/mail/status/DossierStitcher.py (636 lines, 22,969 bytes | Test: OK (mail/tests/python/mxy/mail/status/TestDossierStitcher.py))

- Summary: 5-file RFQ dossier stitcher, Layer-A promoter, and RECORDS_JSONL reader.
- WMC Imports: mxy.mail (core), mxy.mail (message)
- Class DossierStitcher - Promotes legacy Layer-A files, parses RECORDS_JSONL, and stitches.
  - __init__(self, paths: core.Paths, config: Optional[core.ProjectConfig] = None) -> None - Bind workspace path resolver and campaign configuration.
  - sanitizeText(raw_text: Any) -> str - Normalize line endings and replace backticks with single quotes.
  - isLegacyLayerA(text: str) -> bool - Return True when summary.md carries Layer-A markers or JSONL.
  - promoteLegacy(self, rfq_key: str, dry_run: bool = False) -> Dict[str, Any] - Promote legacy Layer-A summary.md to analysis.md without data loss.
  - parseFrontmatter(cls, text: str) -> Dict[str, str] - Extract YAML frontmatter scalars and top-level metadata bullets.
  - nodeRank(cls, node_id: Any) -> int - Convert n-prefixed node identifier like n0006 into integer rank.
  - inspectFreshness(self, rfq_key: str, t_state: Optional[Mapping[str, Any]] = None) -> Dict[str, Any] - Compare substantive vs analyzed watermarks and 5-file presence.
  - parseRecordsJsonl(cls, text: str) -> List[Dict[str, Any]] - Parse validated 9-Kind RECORDS_JSONL objects from Layer-A text.
  - readRecords(self, rfq_key: str, kinds: Optional[Sequence[str]] = None) -> List[Dict[str, Any]] - Read 9-Kind RECORDS_JSONL entries from analysis.md for rfq_key.
  - parseSection1Brief(cls, text: str, rfq_key: str = '') -> Optional[Dict[str, Any]] - Hydrate a 5-field executive summary dict from analysis.md Section 1.
  - formatLayerALines(self, rfq_key: str, max_items: int = 8) -> List[str] - Render backtick-free Layer-A QUOTE and FACT lines from analysis.md.
  - stitchDossier(self, rfq_key: str, promote_legacy: bool = True) -> Dict[str, Any] - Stitch regular-file conversation.md in reader-priority order.
  - stitchCampaign(self, rfq_keys: Optional[Sequence[str]] = None, promote_legacy: bool = True) -> Dict[str, Any] - Stitch conversation.md across discovered or specified threads.

### mail/lib/python/mxy/mail/status/HtmlRenderer.py (262 lines, 8,882 bytes | Test: OK (mail/tests/python/mxy/mail/status/TestHtmlRenderer.py))

- Summary: Standalone HTML5 dashboard renderer for RFQ category and BOM status.
- WMC Imports: mxy.mail (core)
- Class HtmlRenderer - Renders structured Reporter models into standalone HTML5 files.
  - __init__(self, paths: core.Paths, store: core.StateStore, reporter: Optional[Reporter] = None, config: Optional[core.ProjectConfig] = None) -> None - Bind workspace path resolver, state store, reporter, and config.
  - renderHtml(self, records: Sequence[dict], state: dict, ledger: dict, contacts_ledger: Optional[dict] = None, thread_summaries: Optional[dict] = None, stalled_days: int = Reporter.DEFAULT_STALLED_DAYS, now_ts: Optional[float] = None) -> str - Render complete standalone HTML5 status report document.
  - writeReport(self, records: Sequence[dict], state: dict, ledger: dict, contacts_ledger: Optional[dict] = None, thread_summaries: Optional[dict] = None, stalled_days: int = Reporter.DEFAULT_STALLED_DAYS, output_path: Optional[Path] = None, open_browser: bool = True, now_ts: Optional[float] = None) -> Path - Write standalone HTML status report atomically and optionally open.

### mail/lib/python/mxy/mail/status/ModelBuilder.py (517 lines, 23,715 bytes | Test: OK (mail/tests/python/mxy/mail/status/TestModelBuilder.py))

- Summary: Structured BOM accuracy, outreach category, and SKU rollup model builder.
- WMC Imports: mxy.mail (catalog), mxy.mail (core)
- Class ModelBuilder - Compiles structured RFQ category, BOM variance, and outreach models.
  - __init__(self, paths: core.Paths, store: core.StateStore, config: Optional[core.ProjectConfig] = None) -> None - Bind workspace path resolver, state store, and project config.
  - buildBomCategory(self, rfq_id: str, cat_records: Sequence[dict], state: dict, quotes_dict: Dict[str, dict], stalled_days: int, now_ts: float) -> Dict[str, Any] - Build structured Overview, BOM accuracy, and Vendors model.
  - buildOutreachCat(self, cat_slug: str, cat_records: Sequence[dict], state: dict, contact_entries: Dict[str, Any], stalled_days: int, now_ts: float) -> Dict[str, Any] - Build structured Overview and Contacts model for outreach shard.
  - buildModel(self, records: Sequence[dict], state: dict, ledger: dict, contacts_ledger: Optional[dict] = None, stalled_days: int = QuoteClassifier.DEFAULT_STALLED_DAYS, now_ts: Optional[float] = None) -> Dict[str, Any] - Build complete structured status and BOM accuracy model.

### mail/lib/python/mxy/mail/status/NextStepsCompiler.py (676 lines, 38,059 bytes | Test: OK (mail/tests/python/mxy/mail/status/TestNextStepsCompiler.py))

- Summary: Offline RFQ vendor stall, open-question, and next-step rollup compiler.
- WMC Imports: mxy.mail (catalog), mxy.mail (core), mxy.mail (message)
- Class NextStepsCompiler - Compiles offline NEXT_STEPS.md and next_steps.json campaign rollups.
  - __init__(self, paths: core.Paths, store: Optional[core.StateStore] = None, config: Optional[core.ProjectConfig] = None, clock_fn: Callable[[], float] = time.time) -> None - Bind workspace paths, state store, campaign config, and clock.
  - mdPath(self) -> Path - Return canonical domain output path for NEXT_STEPS.md.
  - jsonPath(self) -> Path - Return canonical domain output path for next_steps.json.
  - parseTranscript(cls, vendor_dir: Path, t_state: Optional[Mapping[str, Any]] = None, call_logs: Sequence[Mapping[str, Any]] = (), policy: Optional[core.IdentityPolicy] = None) -> Dict[str, Any] - Parse transcript.md (+ epochs) into frontmatter, nodes, and DAG.
  - analyzeThread(self, record: dict, state: Mapping[str, Any], quotes_dict: Mapping[str, dict], now_ts: float, summaries: Optional[Mapping[str, Any]] = None, finance: Optional[Mapping[str, Any]] = None, ledger_updated: str = '') -> Dict[str, Any] - Analyze one counterparty thread DAG, watermarks, BOM/SKU, and quote state.
  - compileRollup(self, records: Sequence[dict], state: Optional[Mapping[str, Any]] = None, ledger: Optional[Mapping[str, Any]] = None, summaries: Optional[Mapping[str, Any]] = None, stalled_days: int = DEFAULT_STALLED_DAYS, variance_pct: float = DEFAULT_VARIANCE_PCT, now_ts: Optional[float] = None) -> Dict[str, Any] - Compile ranked 4-category offline next-steps rollup dictionary.
  - renderMarkdown(cls, payload: Mapping[str, Any]) -> str - Render zero-backtick NEXT_STEPS.md brief from compiled rollup.
  - writeRollup(self, records: Sequence[dict], **opts: Any) -> Dict[str, Any] - Compile and atomically persist NEXT_STEPS.md and next_steps.json.
  - syncCliFlags(cls, base_subcommands: Sequence[str], value_flags: Set[str]) -> Tuple[str, ...] - Register next-steps subcommand and value flags onto CliParser.
  - registerCli(cls, subparsers: Any, shared_factory: Callable[[], argparse.ArgumentParser], fmt_cls: Any, sub_epilog: Optional[str] = None) -> None - Attach offline next-steps subparser onto the main RFQ CLI parser.
  - dispatchCli(cls, args: argparse.Namespace, paths: core.Paths, cfg: core.ProjectConfig, store: core.StateStore, records: Sequence[dict], state: Mapping[str, Any], ledger: Mapping[str, Any]) -> Dict[str, Any] - Execute offline next-steps CLI rollup and print Output receipts.

### mail/lib/python/mxy/mail/status/QuoteClassifier.py (485 lines, 16,072 bytes | Test: OK (mail/tests/python/mxy/mail/status/TestQuoteClassifier.py))

- Summary: RFQ currency formatter, thread timing calculator, and quote classifier.
- WMC Imports: mxy.mail (core)
- Class QuoteClassifier - Formats quote variances, computes thread timing, and classifies urgency.
  - formatMoney(cls, amount: Optional[float], currency: str = 'USD') -> str - Format numeric currency value cleanly or return em-dash.
  - formatVariance(cls, mid_val: Optional[float], pred_val: Optional[float]) -> str - Format midpoint-minus-predicted delta and percentage variance.
  - isCapexItem(cls, item: Any, pkg: Optional[Mapping[str, Any]] = None) -> bool - Return True when a BOM item represents one-time capital spend.
  - parseDateTs(date_str: str) -> float - Parse YYYY-MM-DD or ISO timestamp into epoch seconds, or 0.0.
  - computeTiming(cls, t_st: dict, call_logs: Sequence[dict], sent_date_str: str = '', now_ts: Optional[float] = None) -> Dict[str, Any] - Compute latest outbound, inbound, call, and stalled-day metrics.
  - numericQuote(cls, quote_entry: Optional[dict], currency: str = 'USD') -> Optional[float] - Extract positive numeric quote amount in campaign currency.
  - allPackageItems(record: dict) -> List[str] - Resolve full package item list with vendor_items fallback.
  - scopedItemNums(cls, record: dict) -> List[int] - Resolve 1-based scoped item numbers requested from record.
  - itemQuotesMap(cls, record: dict, quote_entry: Optional[dict], currency: str = 'USD') -> Dict[int, float] - Return 1-based item_num to numeric quote dict for a vendor entry.
  - inferScope(cls, record: dict, quote_entry: Optional[dict], currency: str = 'USD') -> str - Classify quote coverage as none, declined, pending_rom, or scope.
  - classifyUrgency(cls, record: dict, eff_status: str, timing: Dict[str, Any], quote_scope: str, stalled_days: int = DEFAULT_STALLED_DAYS) -> Dict[str, Any] - Return urgency badge, tone, call-needed flag, and priority rank.

### mail/lib/python/mxy/mail/status/Reporter.py (501 lines, 18,882 bytes | Test: OK (mail/tests/python/mxy/mail/status/TestReporter.py))

- Summary: Hierarchical RFQ status, BOM accuracy, and outreach text reporter.
- WMC Imports: mxy.core (log), mxy.mail (core)
- Class Reporter - Builds structured status models and renders hierarchical CLI reports.
  - __init__(self, paths: core.Paths, store: core.StateStore, config: Optional[core.ProjectConfig] = None) -> None - Bind workspace path resolver, state store, and project config.
  - formatMoney(cls, amount: Optional[float], currency: str = 'USD') -> str - Format numeric currency value cleanly or return em-dash.
  - formatVariance(cls, mid_val: Optional[float], pred_val: Optional[float]) -> str - Format midpoint-minus-predicted delta and percentage variance.
  - parseDateTs(date_str: str) -> float - Parse YYYY-MM-DD or ISO timestamp into epoch seconds, or 0.0.
  - computeTiming(cls, t_st: dict, call_logs: Sequence[dict], sent_date_str: str = '', now_ts: Optional[float] = None) -> Dict[str, Any] - Compute latest outbound, inbound, call, and stalled-day metrics.
  - numericQuote(cls, quote_entry: Optional[dict], currency: str = 'USD') -> Optional[float] - Extract positive numeric quote amount in campaign currency.
  - itemQuotesMap(cls, record: dict, quote_entry: Optional[dict], currency: str = 'USD') -> Dict[int, float] - Return 1-based item_num to numeric quote dict for a vendor entry.
  - inferScope(cls, record: dict, quote_entry: Optional[dict], currency: str = 'USD') -> str - Classify quote coverage as none, declined, pending_rom, or scope.
  - classifyUrgency(cls, record: dict, eff_status: str, timing: Dict[str, Any], quote_scope: str, stalled_days: int = DEFAULT_STALLED_DAYS) -> Dict[str, Any] - Return urgency badge, tone, call-needed flag, and priority rank.
  - buildModel(self, records: Sequence[dict], state: dict, ledger: dict, contacts_ledger: Optional[dict] = None, stalled_days: int = DEFAULT_STALLED_DAYS, now_ts: Optional[float] = None) -> Dict[str, Any] - Build complete structured status and BOM accuracy model.
  - formatReport(self, records: Sequence[dict], state: dict, ledger: dict, contacts_ledger: Optional[dict] = None, stalled_days: int = DEFAULT_STALLED_DAYS, include_flat: bool = False, now_ts: Optional[float] = None) -> str - Build complete hierarchical per-category status and BOM report.
  - printReport(self, records: Sequence[dict], state: dict, ledger: dict, contacts_ledger: Optional[dict] = None, stalled_days: int = DEFAULT_STALLED_DAYS, include_flat: bool = False, now_ts: Optional[float] = None) -> None - Print hierarchical status report followed by dispatch alert box.

### mail/lib/python/mxy/mail/status/SummaryStore.py (632 lines, 26,734 bytes | Test: OK (mail/tests/python/mxy/mail/status/TestSummaryStore.py))

- Summary: Per-thread running summary store, causality clamp, and 5-hop windowing.
- WMC Imports: mxy.mail (core), mxy.mail (message)
- Class SummaryStore - Manages project/data/mail/thread_summaries.json with causality guards.
  - __init__(self, paths: core.Paths, config: Optional[core.ProjectConfig] = None) -> None - Bind workspace path resolver, campaign config, and stitcher.
  - saveJsonAtomic(path: Path, payload: Any) -> None - Write JSON payload atomically via a .tmp sibling file.
  - load(self) -> Dict[str, Any] - Load thread_summaries.json with summary.md and analysis.md sync.
  - resolveEntry(self, rfq_key: str, summaries_payload: Optional[Mapping[str, Any]] = None) -> Optional[Dict[str, Any]] - Resolve 5-minute brief for rfq_key from payload or 5-file siblings.
  - readAnalysisFacts(self, rfq_key: str) -> Dict[str, List[Any]] - Read Layer-A 9-Kind RECORDS_JSONL facts and quotes from analysis.md.
  - save(self, payload: Dict[str, Any], now_str: Optional[str] = None) -> Path - Persist thread_summaries.json and sync summary.md siblings.
  - normalizeInput(cls, raw_val: Any) -> List[Dict[str, Any]] - Normalize list-shaped or dict-shaped thread_summaries JSON input.
  - validateEntry(cls, raw_entry: Mapping[str, Any], config: Optional[core.ProjectConfig] = None, override_forbidden: Optional[Sequence[str]] = None) -> Dict[str, Any] - Validate 5-field summary schema and enforce ProjectConfig OPSEC.
  - realMessages(all_msgs: Sequence[dict]) -> List[dict] - Return chronological messages excluding BOUNCE_DSN and VENDOR_OOO.
  - resolveWindow(cls, saved_entry: Optional[Mapping[str, Any]], all_msgs: Sequence[dict], pending_msgs: Optional[Sequence[dict]] = None, full_history: bool = False) -> Dict[str, Any] - Resolve incremental delta window vs. full-history ground truth.
  - mergeSummaries(cls, store_payload: Dict[str, Any], incoming_raw: Any, state: Dict[str, Any], config: Optional[core.ProjectConfig] = None, record_map: Optional[Mapping[str, dict]] = None, now_str: Optional[str] = None) -> int - Clamp through_message_id to synced state, update hops, and merge.
  - formatPromptLines(cls, entry: Optional[Mapping[str, Any]], window_info: Mapping[str, Any]) -> List[str] - Render RUNNING THREAD SUMMARY lines for PENDING_DRAFT_PROMPT.md.
  - formatBriefLines(cls, entry: Optional[Mapping[str, Any]], indent: str = '  ') -> List[str] - Render compact plain-text summary lines for CLI call sheets.
  - writeSummaryMd(self, rfq_key: str, entry: Mapping[str, Any], now_str: Optional[str] = None) -> Path - Atomically persist backtick-free 5-min executive brief summary.md.
  - syncSummaryMds(self, payload: Mapping[str, Any], now_str: Optional[str] = None) -> List[Path] - Synchronize vendor_threads/*/summary.md briefs from payload.

### mail/lib/python/mxy/mail/status/WaveExporter.py (583 lines, 24,753 bytes | Test: OK (mail/tests/python/mxy/mail/status/TestWaveExporter.py))

- Summary: Watermark-gated RFQ corpus wave packer and kind='corpus' SPRINT exporter.
- WMC Imports: mxy.core (log), mxy.core (workspace), mxy.mail (core), mxy.mail (message)
- Class WaveExporter - Packs stale RFQ transcripts into <=180KB waves and corpus SPRINT specs.
  - __init__(self, paths: core.Paths, store: Optional[core.StateStore] = None, config: Optional[core.ProjectConfig] = None, stream: Optional[TextIO] = None, clock: Optional[Callable[[], float]] = None, quiet: bool = False) -> None - Bind workspace paths, store, config, stitcher, and progress seams.
  - outputPath(self) -> Path - Return canonical domain path for pending_corpus_sprint.json.
  - wavesDir(self) -> Path - Return canonical domain directory for packed transcript waves.
  - selectCandidates(self, records: Sequence[dict], state: Optional[Mapping[str, Any]] = None, promote_legacy: bool = True, dry_run: bool = False) -> List[Dict[str, Any]] - Select threads whose substantive watermark exceeds analyzed node.
  - packWaves(self, candidates: Sequence[Mapping[str, Any]], max_wave_bytes: int = DEFAULT_MAX_WAVE_BYTES, max_wave_items: int = DEFAULT_MAX_WAVE_ITEMS, max_waves: int = DEFAULT_MAX_WAVES) -> List[Dict[str, Any]] - Pack candidate threads into deterministic <=180KB wave bundles.
  - writeWavePacks(self, waves: Sequence[Mapping[str, Any]], waves_dir: Optional[Path] = None) -> List[Path] - Atomically persist packed Markdown wave bundles with SHA-256 check.
  - buildSprintSpec(self, waves: Sequence[Mapping[str, Any]], gear: str = 'MED') -> Dict[str, Any] - Build pre-seeded kind='corpus' SPRINT manifest across packed waves.
  - exportCorpus(self, records: Sequence[dict], state: Optional[Mapping[str, Any]] = None, output_path: Optional[Path] = None, max_wave_bytes: int = DEFAULT_MAX_WAVE_BYTES, max_wave_items: int = DEFAULT_MAX_WAVE_ITEMS, max_waves: int = DEFAULT_MAX_WAVES, gear: str = 'MED', stitch_first: bool = True, dry_run: bool = False) -> Dict[str, Any] - Select stale transcripts, write <=180KB waves, and emit SPRINT JSON.
  - syncCliFlags(cls, base_subcommands: Sequence[str], value_flags: Set[str]) -> Tuple[str, ...] - Register export-corpus subcommand and value flags onto CliParser.
  - registerCli(cls, subparsers: Any, shared_factory: Callable[[], argparse.ArgumentParser], fmt_cls: Any, sub_epilog: Optional[str] = None) -> None - Attach export-corpus subparser onto the main RFQ CLI parser.
  - dispatchCli(cls, args: argparse.Namespace, paths: core.Paths, cfg: core.ProjectConfig, store: core.StateStore, records: Sequence[dict], state: Mapping[str, Any]) -> Dict[str, Any] - Execute export-corpus or --stitch-only CLI flow and print receipt.
