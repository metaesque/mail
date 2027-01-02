# rfq Changelog

## v6.8 — 2026-12-17

*   **Architectural Cohesion Sweep, Wrapper Purge & Slow-Test Optimization
    (ARCH-SWEEP-RFQ):** Verified zero lingering top-level flat shims or
    backup artifacts under wmc.rfq and purged 21 retired internal snake_case
    wrappers across bin/dispatch_rfqs.py, bin/run_rfq_auto.py,
    catalog.PartyInspector, core.PromptRenderer, dispatch.OutreachStager, and
    mail.ThreadSyncer. Extracted cli.AstImportAudit (with per-run AST parse
    caching), cli.OfflineHandlers, mail.SyncProgress, and tracked
    rfq/web/status_report.css to bring all 54 subpackage classes under the
    650-line ceiling and clear cli.PackageAudit.SPAN_RATCHETS to empty.
    Adopted read-only wmc.common.log.TextTable with dollar-sign cell
    truncation in PartyInspector, PromptRenderer, and Reporter, eager-header
    ProgressTable in SyncProgress and WaveExporter, and workspace-relative
    Output: path receipts across file-writing CLI flows. Optimized slow-test
    hotspots via AST caching, injected cmd_runner and sleep_fn seams, and
    shared setUpClass fixtures across TestPackageAudit, TestDocExtractor,
    TestDispatcher, TestCycleRunner, TestCyclePackager, TestOutboundSender,
    TestWaveExporter, and TestNextStepsCompiler.
*   **Part-2 Zero-Shim Orwellian Cutover Across cli, dispatch, and hub
    (CLEAN-RFQ-ORW-2):** Replaced 10 package-redundant class names with concise
    Option 1B modules and 1:1 single-SUT unit suites: cli.CycleRunner,
    cli.Dispatcher, cli.HubRunner, cli.Parser, dispatch.CallMutator,
    dispatch.DraftRunner, hub.Adapter, hub.ChatAdapter, hub.Server, and
    hub.WebAdapter. Trimmed dispatch.OutboundSender to <= 650L, rewired
    rfq/bin/dispatch_rfqs.py, rfq/bin/metacomm_hub.py, and
    rfq/bin/run_rfq_auto.py to concise subpackage classes, enabled
    single_sut_tests in rfq/project.json, dropped 4 eliminated SPAN_RATCHETS
    in cli.PackageAudit, and activated cli.PackageAudit.auditPart2Refs to
    forbid all 27 retired Part-2 flat shims and 10 pre-rename classes.
*   **Part-1 Orwellian Class Cutover Across mail and status:** Replaced 7
    package-redundant class names with concise Option 1B modules and 1:1
    single-SUT unit suites: mail.DocExtractor, mail.SidecarWriter,
    status.CardRenderer, status.HtmlRenderer, status.ModelBuilder,
    status.Reporter, and status.WaveExporter.
*   **Zero-Shim Part-1 Enforcement Gate:** Rewired callers across core,
    catalog, mail, status, cli, dispatch, CallWorkflowManager, and
    DraftAndSmtpDispatcher to import subpackage modules directly, and enabled
    cli.PackageAudit.auditPart1Refs inside runAudit to forbid references to all
    45 retired Part-1 flat shims and 7 pre-rename classes while preserving the
    27 Part-2 cli, dispatch, and hub shims.

## v6.7 — 2026-12-16

*   **Categorized v12 BOM & 12-SKU Compute Picklist Alignment:** Extended
    core.VarianceResolver, status.NextStepsCompiler, and
    status.CockpitExporter to auto-discover categorized
    project/data/finance/bom.json and project/data/finance/compute_options.json
    alongside project/data/rfq/NEXT_STEPS.md, linking each active and stalled
    vendor thread to its v12 BOM item IDs, 12-SKU compute option coverage,
    quote age with a greater-than-14-day stale quote flag, and advisor-redacted
    unanswered technical questions.
*   **Prep-Cycle Prompt Enrichment & 4 Neon HIGH Auto-Cycle Routing:** Updated
    cli.CyclePackager, cli.AutoCycleRunner, and rfq/bin/run_rfq_auto.py to
    auto-attach discovered finance and NEXT_STEPS files, idempotently inject
    compact v12 BOM line-item and NEXT_STEPS summaries into
    PENDING_DRAFT_PROMPT.md, and default outbound Gemini draft turns to tier
    standard (4 Neon HIGH) with an optional --tier frontier (4 Carbon HIGH)
    override.

## v6.6 — 2026-12-14

*   **Offline Next-Steps Rollup Compiler:** Added status.NextStepsCompiler
    (with 1:1 TestNextStepsCompiler.py), parsing YAML-headed RFC 822
    transcript.md vendor thread DAGs, substantive watermarks, and 5-file
    RECORDS_JSONL and summary.md dossiers offline to classify and rank
    BALL_IN_OUR_COURT replies, VENDOR_STALLED_7D+ follow-ups,
    UNANSWERED_QUESTIONS, and QUOTE_VARIANCE_REVIEW items.
*   **CLI & Zero-Variable Make Targets:** Wired dispatch_rfqs.py next-steps
    --project slug alongside slug next-steps (defaulting stalled threshold to
    7 days) and zero-variable Make pattern targets next-steps-%
    (next-steps-hcip, next-steps-hays75), writing project/data/rfq/NEXT_STEPS.md
    and project/data/rfq/next_steps.json with workspace-relative Output:
    receipts.

## v6.5 — 2026-11-23

*   Added RfqCounterpartyInspector with format_counterparty_directory,
    appending grouped counterparty slugs and keys to project --help output and
    printing available options whenever a counterparty filter is omitted or
    unmatched.
*   Added offline subcommands show (inspecting all synced emails across
    multiple Gmail threads, extracted attachments, call logs, and running
    summaries for a single counterparty) and ack (marking answered threads
    COMPLETE_FOR_NOW without staging dummy Gmail drafts).

## v6.4 — 2026-11-20

*   Added ThreadSummaryStore (<project>/data/rfq/thread_summaries.json),
    maintaining persistent 5-field running summaries (status_headline,
    confirmed_facts, quoted_options, rejected_scope, open_questions) across
    incremental sync and draft cycles.
*   Enforced Draft-vs.-Sent Causality clamping (through_message_id anchored
    strictly to synced Gmail Message-IDs so unsent drafts never masquerade as
    sent facts, while capturing actual sent WADE_OUTBOUND edits plus new
    VENDOR_INBOUND replies on the next sync) and a 5-hop Drift Guard
    (incremental_hops >= 5 or --full-history forces full-history recompute).
*   Surfaced OPSEC-validated running summaries across PENDING_DRAFT_PROMPT.md,
    STATUS_REPORT.html (status --html), and rfq <project> calls [-i].

## v6.3 — 2026-11-20

*   Added RfqStatusReporter and RfqStatusHtmlRenderer (status --html),
    delivering a hierarchical per-category Overview / BOM / Vendors report
    (comparing Predicted BOM baselines against full and partial vendor quotes,
    excluding Spec/OpEx rows from unquoted CapEx alerts, flagging blind spots,
    and supporting --flat, --stalled, --no-open, and regex --only).
*   Added CallWorkflowManager and rfq <project> calls [-i|--interactive]
    with prioritized P0/P1/P2 call scripts, automatic Chrome Gmail thread
    opening (#all/<hex_thrid> / rfc822msgid under gmail_user), atomic
    --add-email / --mark-bad JSON updaters, and --audio <recording.m4a>
    ingestion into <project>/data/audiox/meetings/.
*   Added stdlib .pptx slide/table extraction in AttachmentExtractor,
    inline-annotated reply preservation (in green, inline below) in
    BounceAndMailParser, active-thread Subject: preservation on to_override,
    automatic zero-response shared-thread forking, nudge, and an expanded
    --help Control-Flow & How-To Cookbook.

## v6.2 — 2026-11-19

*   Externalized all hardcoded reply-drafting prompt instructions, Tier-1
    outbound email hygiene rules, scanned-PDF alert banners, USD/CAD quote
    schemas, and [JSON] / [FILE] capture templates out of RfqStateStore into
    config/prompts/rfq_pending_draft_prompt.md and
    config/prompts/snippets/rfq_*.md, loaded via RfqPromptCatalog.

## v6.1 — 2026-11-18

*   Generalized wmc.rfq into a multi-category stakeholder correspondence
    engine supporting optional <project>/data/rfq/contacts/<category>.json
    shards across 11 categories (advisor, community, expert, tenant, investor,
    lender, government, counsel, family, vendor, candidate) while keeping
    rfq_vendors.json and VENDOR_QUOTES_VS_BOM.md dedicated to commercial BOM
    packages.

## v6.0 — 2026-11-18

*   Made <project> a mandatory first positional CLI argument
    (rfq <project> <subcommand>), isolated per-project mutable state inside
    <project>/data/rfq/, and added SEND <PROJECT>, X-WMC-Project,
    project_slug verification, and OPSEC substring gates.

## v6.9 — 2026-12-18

*   **Campaign-Agnostic Mail Draft Seams (RFQ-MAIL-PREP):** Pre-factored
    RFC 5322 multipart MIME building, reply-header normalization, human-gated
    IMAP Drafts staging, and outbound OPSEC checks onto plain DTO seams ready
    for 1:1 lift into wmc.common.mail: added core.OpsecPolicy.findViolations
    and checkOutbound, catalog.MimeBuilder.buildMessage,
    dispatch.ReplyHeaders.normalizeReplySpec and normalizeReplyTargets, and
    pure-stdlib dispatch.DraftClient (with atomic offline .eml fallback and
    1:1 TestDraftClient.py). Routed all 5 Gmail Drafts append call sites in
    DraftRunner, OutboundSender, and OutreachStager through DraftClient.
*   **Gitignore Hardening & Non-Privileged Test Seams:** Hardened
    rfq/.gitignore to ignore stray generated WORKSPACE_CLI.md,
    WORKSPACE_INTERFACE.md, WORKSPACE_INVENTORY.md, credential/key patterns,
    and offline .eml draft staging buffers. Injected optional cmd_runner and
    which_fn seams into mail.SyncProgress and cli.OfflineHandlers with 1:1
    TemporaryDirectory tests and updated rfq/docs/AGENTS.md for the 55-class
    layout.

## 2026-12-18 (Sprint COMMON-MAIL)

*   **Shared wmc.common.mail Delegation:** Rewired core.OpsecPolicy,
    mail.HtmlRenderer, catalog.MimeBuilder, dispatch.ReplyHeaders,
    mail.DocExtractor, mail.MailParser, mail.ImapIndexer,
    dispatch.DraftClient, and dispatch.DraftRunner onto wmc.common.mail via
    module-qualified alias imports (from wmc.common import mail as
    common_mail), preserving all 55 subpackage classes, zero flat shims,
    PackageAudit import rules, and existing campaign CLI/test contracts.

## 2026-12-23 (Sprint BACKLOG-DRY)

*   **Externalized ChatAdapter Account Defaults:** Removed the hardcoded
    personal email default from hub.ChatAdapter, added
    ChatAdapter.resolveAccountEmail (resolving explicit arg, ProjectConfig,
    on-disk rfq_config.json, and WMC_GCHAT_ACCOUNT_EMAIL /
    WMC_RFQ_ACCOUNT_EMAIL env vars before failing closed), wired config=cfg in
    cli.HubRunner.buildHubAdapter, and migrated TestChatAdapter and
    TestHubRunner to RFC 2606 example.com fixtures.

## 2026-12-23 - RFQ-WATCHLIST

* Added core.Watchlist and Paths.watchlistPath storing per-campaign rules in
  project/data/rfq/watchlist.json merged with declarative rfq_config.json rules
  during sync, blocking bare freemail domain wildcards unless scoped by exact
  email, Message-ID, subject, or Gmail label.
* Extended mail.ImapIndexer, mail.VendorMatcher, mail.MailParser, and
  mail.ThreadSyncer to fetch X-GM-LABELS, normalize folded Message-ID and
  References headers, sweep safe watchlist X-GM-RAW clauses, and match rules
  without leaking across projects.
* Added offline cli.WatchCommand (rfq project watch add, list, remove, suggest),
  watch-% Make targets in rfq/Makefile, and 57-class PackageAudit parity.

## 2026-12-24 - RFQ-DMARC-MBOX

* Added core.IdentityPolicy and ProjectConfig first-party fields
  (first_party_domains, first_party_addresses, use_default_first_party, and
  identityPolicy property) recognizing haysinnovation[.]ca Google Workspace
  addresses and groups (admin@, wade@, inquiries@, todd@, sherry@, family@)
  alongside holst[.]ca and metaxy[.]org.
* Wired core.IdentityPolicy across MailParser, MimeBuilder, ReplyHeaders,
  ThreadSyncer, VendorMatcher, and NextStepsCompiler so outbound and CC'd
  Workspace threads classify BALL_IN_OUR_COURT vs. AWAITING_VENDOR accurately
  without leaking first-party groups into vendor To headers or domains.
* Added cli.DmarcRuaAnalyzer parsing RFC 7489 DMARC RUA .xml, .xml.gz, .zip,
  .eml, and read-only IMAP reports with 10 MB decompression caps, deduplication,
  and strictly <= 80-column SPF/DKIM alignment tables wired to rfq dmarc and
  dmarc-check-% targets in rfq/Makefile, plus 59-class PackageAudit parity.

## 2026-12-24 - RFQ-DMARC-GRAD

* Added mail.DmarcGraduationEvaluator (with 1:1 TestDmarcGraduationEvaluator)
  evaluating multi-day RFC 7489 DMARC RUA rollups for minimum observation span,
  first-party alignment pass rates across haysinnovation[.]ca, holst[.]ca, and
  metaxy[.]org, apex vs. mail.<domain> subdomain isolation, and copy-ready DNS
  TXT upgrade records for p=quarantine, p=reject, SPF -all, and isolated mail
  subdomains rendered in strictly <= 80-column zero-backtick ASCII tables.
* Wired --graduation-check, --min-days, --min-pass-pct, --target-policy, and
  --mail-subdomain into cli.DmarcRuaAnalyzer alongside dmarc-graduate-% targets
  (dmarc-graduate-haysinnovation.ca, dmarc-graduate-hq.example.com,
  dmarc-graduate-metaxy.org) in rfq/Makefile.
* Added dispatch.EmailDraftExporter (with 1:1 TestEmailDraftExporter),
  DraftRunner.exportReplyDrafts/exportNudgeDrafts, and offline
  --emit-email-draft / --email-draft-out CLI flags on draft and nudge in
  cli.Parser and cli.Dispatcher to emit standalone human-gated Mode B
  EMAIL_DRAFT JSON blocks with zero IMAP or SMTP calls and 61-class
  PackageAudit parity.

## 2027-01-01 - MAIL-CLI-DND

* **Categorized In-Process CLI Router:** Added mxy.mail.cli.Router (with 1:1
  TestRouter) grouping all 18 flat mail verbs under five cohesive categories
  with pipe-delimited aliases (inbox|in, outreach|out, calls|cal, corpus|co,
  and security|sec), flexible -p/--project flag placement, and in-process
  Dispatcher execution while preserving backward-compatible positional
  project-first dispatch for Makefile targets.
* **Canonical dnd-Style Help & Interactive REPL:** Added mxy.mail.cli.ShellRepl
  (with 1:1 TestShellRepl) powering mmail shell|sh with optional active project
  context, auto-injected -p project arguments, and resilient input handling.
  Formatted mmail --help, mmail -h, mmail helpsh, and category help in the
  column-28 aligned dnd layout with zero ASCII tree glyphs or cookbook banners.
* **Zero-CWD Entrypoint & Legacy Delegation:** Added zero-CWD mail/bin/mmail
  and routed mail/bin/dispatch_rfqs.py main() through cli.Router while
  retaining all legacy module exports and helpers for existing callers.
