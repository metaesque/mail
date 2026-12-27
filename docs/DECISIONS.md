# rfq Architecture Decision Records

## ADR-001: Human-Gated Automated Sync-to-Gemini-to-Gmail Draft Pipeline

* **Status:** Accepted (2026-12-06, Sprint RFQ-AUTO)
* **Context:** Prior to Sprint RFQ-AUTO, executing an RFQ response cycle
  required four manual CLI steps: running IMAP sync, packaging and uploading
  context files to Gemini Web, saving Mode B draft_output.json, and running the
  draft stager plus cockpit exporter. Operators needed one-click orchestration
  without weakening pre-IMAP OPSEC checks or human send controls.
* **Decision:** Introduce AutoCycleRunner (aliased as RfqAutoCycleRunner) to
  chain optional 4-pass IMAP sync and pending_gemini_cycle.json generation (via
  RfqCyclePackager), loopback-only HTTP POST of the HIGH-gear ATTACH spec to
  127.0.0.1:8766/composer-queue with clean fast-exit when zero threads are
  actionable, baseline mtime/SHA-256 polling on draft_output.json, offline
  pre-IMAP validation via
  DraftAndSmtpDispatcher.load_and_validate_full_draft_payload, SHA-256
  idempotency persistence in auto_cycle_state.json, Gmail Drafts staging via
  DraftAndSmtpDispatcher.run_draft, and automatic STATUS_DASHBOARD.md plus
  cockpit_summary.json export.
* **Safety Invariant:** AutoCycleRunner never imports smtplib and never invokes
  DraftAndSmtpDispatcher.run_send. Every automated cycle terminates at Gmail
  Drafts staging so final outbound transmission remains 100% human-gated.

## ADR-002: Standalone Zero-CWD run_rfq_auto.py & Root-Only /actionz Wiring

* **Status:** Accepted (2026-12-06, Sprint RFQ-AUTO)
* **Context:** rfq/bin/dispatch_rfqs.py is a 1,348-line ratcheted monolith, and
  BorgWebServer executes declarative CLI actions by passing --flag=value tokens
  from a temporary working directory.
* **Decision:** Provide a dedicated zero-CWD CLI at rfq/bin/run_rfq_auto.py
  that anchors module imports via file location, requires an explicit project
  slug (accepting positional project for shell users and --project for
  BorgWebServer CLI actions, failing with exit code 2 when omitted), and prints
  workspace-relative Output path receipts. Register rfq_auto_cycle,
  rfq_apply_draft_output, and rfq_refresh_cockpit in MetacommServer under
  write_roles=('root',) and write_scope='rfq:auto' so advisor, operator,
  preview-token, and anonymous principals cannot list or invoke host pipeline
  actions.

## ADR-003: Engine Cache .gitignore vs. Domain Campaign Ledger Taxonomy

* **Status:** Accepted (2026-12-06, Sprint RFQ-AUTO)
* **Context:** The rfq engine separates shared multi-project IMAP parsing
  caches in rfq/data/ from project-isolated commercial and outreach state in
  each sibling domain project's data/rfq/ directory. Without top-level
  rfq/.gitignore coverage, backup files, bytecode, context bundles, and raw
  mail caches risk polluting git status or leaking raw MIME attachments.
* **Decision:** Enforce a two-tier storage boundary across rfq/ and sibling
  campaign projects:
  * **Gitignored in rfq/ (Engine Caches & Ephemeral Artifacts):**
    rfq/data/rfq_uid_cache.json (shared multi-megabyte RFC822/OCR text cache),
    rfq/data/_uid_attachments/ (extracted vendor PDF/DOCX/PPTX binaries),
    legacy engine-local rfq/data/rfq_dispatch_state.json,
    rfq/data/PENDING_DRAFT_PROMPT.md, rfq/data/prompts/, and
    rfq/data/draft_output.json, plus all *.prev, *.prev.json, *.tmp, *.bak,
    __pycache__/, *.py[cod], .DS_Store, and rfq_bundle*.txt artifacts.
  * **Tracked in rfq/ (Engine Source, Shims, Web Hub, Tests, & Governance):**
    rfq/Makefile, rfq/bin/*.py, canonical and 7-line shim modules under
    rfq/lib/python/wmc/rfq/*.py, 1:1 unit tests under
    rfq/tests/python/wmc/rfq/Test*.py, rfq/web/{index.html,app.js,styles.css},
    and rfq/docs/*.md.
  * **Scoped to Sibling Domain Projects (project/data/rfq/):** Declarative
    campaign inputs (rfq_config.json, rfq_template.txt, rfq_vendors.json,
    campaign_profiles.json, contacts/*.json) and structured campaign ledgers
    (vendor_quotes_ledger.json, contacts_ledger.json, thread_summaries.json,
    VENDOR_QUOTES_VS_BOM.md, CONTACTS_SUMMARY.md, STATUS_DASHBOARD.md, and
    cockpit_summary.json) reside inside each domain project's data/rfq/ tree
    and are governed by that domain project's own .gitignore policy while
    transient Mode B buffers (PENDING_DRAFT_PROMPT.md, draft_output.json,
    auto_cycle_state.json) remain regenerable operational artifacts.

## ADR-004: Two-Phase Orwellian Option 1B Migration & Seven-Line Subclass Shims

* **Status:** Accepted (2026-12-06, Sprint STYLE-RFQ-1)
* **Context:** Migrating wmc.rfq to the workspace Orwellian Option 1B style
  (<= 20-char PascalCase class names stripped of redundant Rfq/Metacomm
  prefixes, <= 18-char camelCase public methods with TitleCase acronyms, and
  <= 45-char method-anchored 1:1 unit tests) must not break cross-project
  callers in hcip (HipCockpitRouter, TestHipActionOrchestrator) or untouched
  >750L monoliths inside rfq.
* **Decision:** Execute the migration in two strictly bounded sprints without
  touching files outside rfq/:
  * **Phase 1 (STYLE-RFQ-1 - 12 Sub-700L Modular Core, MetaComm & Auto-Cycle):**
    Upgrade wmc.rfq.__init__ to eager plus PEP 562 lazy class loading and
    migrate ProjectConfig, Paths, HtmlRenderer, PromptCatalog, SummaryStore,
    ContactUpserter, HubAdapter, ContactDir, MessageEnvelope, ProfileCatalog,
    VarianceResolver, and AutoCycleRunner. Keep 7-line alias subclasses at all
    11 renamed filenames, retain snake_case delegating aliases (and
    bidirectional subclass dispatch on HubAdapter), and add 1:1 TestNewClass.py
    mirrors using tempfile.TemporaryDirectory (zero New runtime artifacts; all
    new source and test files are Tracked).
  * **Phase 2 (STYLE-RFQ-2 - Remaining 13 Sub-700L Classes & 6 Monoliths):**
    Migrate the remaining 13 sub-700L modules (AttachmentExtractor,
    BounceAndMailParser, ImapHeaderIndexer, ThreadSyncEngine,
    RfqCounterpartyInspector, CounterpartyOutreachStager, RfqCockpitExporter,
    RfqCyclePackager, GoogleChatWorkspaceAdapter, MetacommWebHubAdapter,
    ThreadRouter, MetacommCli, MetacommServer) and decompose the 6 ratcheted
    >750L monoliths (DraftAndSmtpDispatcher, RfqStatusReporter,
    RfqPackageCatalog, RfqStateStore, RfqStatusHtmlRenderer,
    CallWorkflowManager) plus dispatch_rfqs.py into sub-700L collaborators.

## ADR-005: Six-Monolith & CLI Decomposition, Facade Hygiene, & Storage Audit

* **Status:** Accepted (2026-12-07, Sprint STYLE-RFQ-2)
* **Context:** Completing Phase 2 of ADR-004 required decomposing six ratcheted
  over-750L library monoliths (DraftAndSmtpDispatcher at 1,259L,
  RfqStatusReporter at 1,207L, RfqPackageCatalog at 1,148L, RfqStateStore at
  966L, RfqStatusHtmlRenderer at 874L, and CallWorkflowManager at 753L) plus
  the 1,348-line rfq/bin/dispatch_rfqs.py CLI script, while migrating the
  remaining 13 sub-700L modules to Orwellian Option 1B naming without violating
  the <= 750-line class, <= 90-line method, or <= 16-public-method
  OoGranularityVerifier bounds and without breaking cross-project hcip callers.
* **Decision:** Decompose every monolith along single-mandate domain seams into
  a zero-cycle, FQN-imported collaborator graph of 44 canonical classes and 28
  legacy compatibility shims/facades, paired 1:1 with 72 deterministic
  TemporaryDirectory unit test suites:
  * **Monolith Collaborator Splits:** Extract MimeBuilder, ShardLoader, and
    OpsecPolicy from PackageCatalog; VendorMatcher from MailParser and
    ImapIndexer; CallLogMutator and PromptRenderer from StateStore;
    QuoteClassifier and StatusBuilder from StatusReporter; StatusCardRenderer
    from StatusHtmlRenderer; CallLogMutator delegation from CallWorkflow;
    ReplyHeaders and OutboundSender from DraftDispatcher; and CliParser plus
    CliDispatcher from rfq/bin/dispatch_rfqs.py (slimming dispatch_rfqs.py
    below 140 lines while preserving build_cli_parser, parse_cli_args, main,
    and module constants).
  * **MetaComm & Bin Option 1B Completion:** Migrate ChatSpaceAdapter,
    WebHubAdapter, ThreadRouter, HubServer, and HubCli with canonical FQN
    imports across rfq/bin/dispatch_rfqs.py, rfq/bin/metacomm_hub.py, and
    rfq/bin/run_rfq_auto.py, verified for eager and PEP 562 export parity in
    TestHubCli.
  * **16-Method Facade Hygiene:** Keep 24 renamed legacy filenames as 7-line
    alias subclasses and host legacy snake_case def wrappers on 4 thin facade
    subclasses (RfqStateStore, RfqStatusReporter, CallWorkflowManager, and
    DraftAndSmtpDispatcher) whenever dual camelCase + snake_case method defs
    would exceed 16 public methods on a canonical class.
  * **Tracked vs. Gitignored Storage Audit:** All newly extracted canonical
    classes, legacy subclass shims, thin zero-CWD CLIs, 1:1 TestClass mirrors,
    and governance docs under rfq/ are Tracked repository source. Zero new
    runtime cache or scratch artifact types were introduced; existing
    rfq/.gitignore and rfq/data/.gitignore rules continue to gitignore shared
    RFC822/OCR caches (rfq/data/rfq_uid_cache.json, rfq/data/_uid_attachments/),
    transient *.tmp/*.bak/*.prev files, __pycache__/, and rfq_bundle*.txt packs.

## ADR-006: Seven-Subpackage Partition, Module-Only Import Cutover, & AST Gate

* **Status:** Accepted (2026-12-07, Sprints STYLE-RFQ-PKG & STYLE-RFQ-B13)
* **Context:** Following ADR-005, wmc.rfq contained 72 flat Python modules in a
  single directory, exceeding the workspace 5-to-10-file subpackage guideline,
  and rfq/bin/run_rfq_auto.py still carried direct class imports from
  wmc.common.workspace.AtomicFileWriter and flat wmc.rfq modules. A permanent
  in-project AST audit gate was also needed so future edits cannot reintroduce
  direct wmc.* class imports, cross-project imports outside wmc.common, or
  oversized classes.
* **Decision:** Complete the subpackage and module-import architecture across
  wmc.rfq and lock it with an automated AST unit-test gate:
  * **Seven-Subpackage Partition (4-to-8 Class Modules Each):** Organize the 45
    canonical Option 1B classes across catalog (7), cli (6, including
    PackageAudit), core (7), dispatch (6), hub (6), mail (6), and status (7),
    each backed by a PEP 549 and PEP 562 leaf __init__.py loader and 1:1
    subpackage unit tests under rfq/tests/python/wmc/rfq/<subpkg>/Test*.py,
    with zero __init__.py files in PEP 420 parent directories. Keep all 72 flat
    modules in rfq/lib/python/wmc/rfq/*.py as identity re-exports, 7-line alias
    subclasses, or thin snake_case facades so legacy and cross-project hcip
    imports remain 100% compatible.
  * **Module-Only Import Cutover Across bin, lib, and Subpackage Tests:**
    Update rfq/bin/run_rfq_auto.py to use from wmc.common import workspace
    (with a 2-line getattr class-or-module guard for AtomicFileWriter) and from
    wmc.rfq import cli, core, aligning all three zero-CWD rfq/bin/*.py scripts,
    all 7 canonical subpackages, all 72 flat shims, and all subpackage tests on
    module-qualified non-local imports and relative same-subpackage sibling
    imports.
  * **Automated AST & Layout Invariant Gate (cli.PackageAudit):** Add
    wmc.rfq.cli.PackageAudit and TestPackageAudit to audit AST across all 7
    canonical subpackages, 72 flat shims, subpackage tests, and rfq/bin/*.py
    during every test run for zero direct wmc.rfq or wmc.common class imports,
    zero non-wmc.common cross-project imports, 4-to-8 class files per
    subpackage, PEP 549 class export survival, and <= 650-line AST ClassDef
    target spans (with frozen <= 730-line ratchets on nine 80-column-wrapped
    split classes).
  * **Tracked vs. Gitignored Storage Classification:** New source and test
    files (rfq/lib/python/wmc/rfq/cli/PackageAudit.py and
    rfq/tests/python/wmc/rfq/cli/TestPackageAudit.py) alongside updated
    rfq/bin/run_rfq_auto.py and rfq/docs/*.md are Tracked repository source.
    Zero new runtime, build, or cache file patterns were introduced, and
    existing rfq/.gitignore rules continue to ignore rfq/data/ caches,
    attachments, scratch files, bytecode, and generated rfq_bundle*.txt packs.

## ADR-007: Option 1B Manifest Opt-In, PackageExports, & 5-to-10 Audit Bounds

* **Status:** Accepted (2026-12-07, Sprint CLEAN-RFQ)
* **Context:** Following ADR-006, completing workspace-wide OrwStyleVerifier,
  OoGranularityVerifier, and GitignoreHygieneVerifier compliance required
  replacing custom per-subpackage PEP 549 loader classes with shared
  wmc.common.workspace.PackageExports bindings, eliminating self-subpackage
  module imports inside canonical classes, cutting over all 72 flat shim test
  suites to commented module-qualified imports and camelCase test method names,
  replacing unbounded full-document assertIn dumps with bounded diagnostics,
  tightening subpackage cardinality to 5..10 files, reconciling .gitignore
  rules, and enabling Option 1B enforcement in rfq/project.json.
* **Decision:** Lock full Option 1B and module-import compliance across rfq:
  * **Project Manifest Opt-In:** Add rfq/project.json (schema_version 1, name
    rfq, version 1.13.27, tag_prefix rfq-v, changelog rfq/docs/CHANGELOG.md,
    lockstep_group metaclaw_core) with style.module_imports and style.option_1b
    set to true so OrwStyleVerifier enforces Option 1B rules on rfq.
  * **Five-to-Ten Subpackages & PackageExports:** Standardize all 7 leaf
    subpackage __init__.py loaders (plus top-level lib and test wmc.rfq
    __init__.py bridges) on wmc.common.workspace.PackageExports.bindPackage and
    enforce 5..10 class modules per subpackage (6..7 across catalog, cli, core,
    dispatch, hub, mail, and status; 45 total).
  * **Relative Sibling vs. Commented Module Imports:** Require level-1 relative
    sibling imports (from .Sibling import Sibling) inside subpackage modules
    with zero self-subpackage from wmc.rfq import <same> statements, and
    require commented module-qualified imports (from wmc.rfq import core  # ...,
    from wmc import rfq  # ..., from wmc.common import workspace  # ...) across
    all 45 subpackage files, 72 flat shims, 45 subpackage tests, 72 flat tests,
    and 3 bin CLIs, verified continuously by cli.PackageAudit and
    OrwStyleVerifier.
  * **Bounded Test Diagnostics:** Standardize all 117 unit test suites on
    <= 45-char test_{camelMethod} names, Path(tmp).resolve() symlink
    canonicalization, and context-safe bounded assertTrue diagnostics instead
    of raw full-buffer assertIn or assertNotIn calls on HTML5, Markdown, MIME,
    JSON, CLI stdout, and prompt payloads.
  * **Evaluated Alternatives:** Rejected retaining bespoke _Subpackage PEP 549
    loader classes in leaf __init__.py files (duplicated loader logic),
    rejected self-subpackage module imports inside sibling classes (import
    cycle hazard and OrwStyleVerifier violation), and rejected raw assertIn on
    rendered documents (unbounded failure log bloat).
  * **Tracked vs. Gitignored Classification:** Track rfq/project.json,
    rfq/.gitignore, rfq/data/.gitignore, rfq/Makefile, rfq/bin/*.py,
    rfq/lib/python/wmc/rfq/**, rfq/tests/python/wmc/rfq/**, rfq/web/*, and
    rfq/docs/*.md in git. Gitignore .env* secrets, .quarantine/ and .partial/
    staging shards (*.partial, *.part, *.quarantine), rfq/data/ UID and
    attachment caches, legacy rfq/data/ dispatch/prompt/draft buffers,
    *.prev*, *.tmp, *.bak, Python/tool caches, and rfq_bundle*.txt /
    *_bundle.txt packs without masking any source tree.
