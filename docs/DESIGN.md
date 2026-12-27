# MetaClaw rfq and MetaComm Project Design

## 1. Purpose & Problem Statement

Managing concurrent commercial Request for Quotation (RFQ) packages, community
Request for Proposal (RFP) campaigns, phone-based estimator discovery, and
multi-channel 1-to-1 stakeholder correspondence across Gmail, WhatsApp, Signal,
Telegram, Discord, and SMS introduces severe operational hazards: cross-project
contamination, leaking pre-NDA compute terminology to community or agricultural
contacts, confusing partial single-item quotes with full-package BOM quotes,
stalled silent vendor threads, context bloat across long threads, broken Gmail
threading, and unverified inbound handles polluting trusted threads.

The rfq engine (v6.5+, invoked via rfq project subcommand) and its MetaComm
multi-channel switchboard (invoked via mail_hub.py project subcommand)
solve these hazards through mandatory positional project routing,
causality-clamped running thread summaries (thread_summaries.json),
hierarchical BOM accuracy reporting, phone call scripts integrated with audiox,
strictest-union OPSEC gates, thread-preserving draft staging, idempotent JSONL
envelope ledgers, and human-gated multi-channel outbound staging.

## 2. Core RFQ & Outreach Capabilities (v6.5 Baseline)

* **Hierarchical Category, BOM Accuracy & Urgency Triage:** StatusReporter,
  StatusBuilder, QuoteClassifier, and VarianceResolver (shimmed via
  RfqStatusReporter and RfqComputeVarianceResolver) group commercial packages
  into Overview, BOM (Predicted BOM vs. Quote Min/Max/Variance, per-SKU BoP
  deltas, and per-vendor item matrices), and Vendors (with urgency badges,
  phone links, and running summaries rendered by StatusHtmlRenderer and
  StatusCardRenderer into STATUS_REPORT.html).
* **Causality-Guarded Running Thread Summaries:** SummaryStore (shimmed via
  ThreadSummaryStore) anchors through_message_id strictly to synced Gmail
  Message-IDs in thread_summaries.json, feeds saved summaries plus sent/inbound
  deltas on incremental ThreadSyncer runs, and auto-recomputes ground truth
  every 5 incremental hops or on --full-history.
* **Integrated Phone Call & audiox Workflow:** CallWorkflow and CallLogMutator
  (shimmed via CallWorkflowManager) generate prioritized call queues with
  running summaries and OPSEC-safe scripts, update estimator emails atomically,
  stage .m4a call recordings into data/audiox/meetings/, and pair with
  ReplyHeaders to fork silent legacy shared threads.
* **Category-Free Stakeholder Shards & Strictest-Union OPSEC:** PackageCatalog,
  MimeBuilder, ShardLoader, ContactUpserter, OutreachStager, OpsecPolicy, and
  ProjectConfig store BOM packages in rfq_vendors.json and non-vendor contacts
  in contacts/category.json using person__slug keys while enforcing
  strictest-union forbidden_outbound_substrings across all assigned roles.

## 3. MetaComm Multi-Channel Switchboard & Campaign Profiles

* **Unified Contact Directory & Handle Collision Guard:** ContactDir (shimmed
  via UnifiedContactDirectory) bridges PackageCatalog shards,
  contacts_ledger.json, and metacomm/channel_handles.json across email, sms,
  whatsapp, signal, telegram, and discord handles, enforcing E.164 phone
  normalization, cross-contact collision rejection, preferred_channel routing,
  and strictest-union OPSEC policies via ProjectConfig.
* **Idempotent Envelope Ledger & Quarantine Isolation:** MessageEnvelope
  (shimmed via ChannelMessageEnvelope) and ThreadRouter persist append-only
  traffic in metacomm/messages_ledger.jsonl deduplicated by (channel,
  external_id), quarantining unrecognized inbound handles so unknown senders
  never leak into verified contact timelines.
* **Pluggable Workspace Chat & Web Hub Adapters:** HubAdapter enforces Google
  API domain physics: ChatSpaceAdapter (shim GoogleChatWorkspaceAdapter)
  formats Cards v2 payloads with REPLY_MESSAGE_FALLBACK_TO_NEW_THREAD and
  per-recipient threadKey bindings for Google Workspace accounts (such as
  wade@holst[.]ca), while consumer Gmail accounts fail closed on Workspace Chat
  and route to WebHubAdapter (shim MetacommWebHubAdapter) with local
  web_hub_feed.json persistence and optional Telegram/Discord relays.
* **BorgWebServer Hub & Campaign Profiles:** HubServer (shim MetacommServer)
  mounts mail/web onto mxy.core.web.BorgWebServer read-only with HMAC webhook
  verification and RBAC-gated stage/approve APIs, paired with HubCli (shim
  MetacommCli), ProfileCatalog (vendor_rfq, investor_outreach, event_rsvp,
  personal_catchup), and workspace-contained Story Weaver dossier file hooks.

## 4. Automated Sync-to-Gemini-to-Gmail Draft Pipeline & Cache Hygiene

* **Stateful Auto-Cycle Orchestrator:** cli.AutoCycleRunner (shim
  RfqAutoCycleRunner) chains optional 4-pass IMAP thread sync via
  mail.ThreadSyncer, HIGH-gear ATTACH cycle packaging into
  pending_gemini_cycle.json via cli.CyclePackager (shim RfqCyclePackager),
  loopback-verified POST dispatch to 127.0.0.1:8766/composer-queue
  (fast-exiting cleanly when zero counterparty replies are actionable), bounded
  mtime/SHA-256 settlement polling on draft_output.json, pre-IMAP OPSEC
  validation via dispatch.DraftDispatcher.validateFullDraft and
  dispatch.ReplyHeaders, SHA-256 idempotency tracking in auto_cycle_state.json,
  Gmail Drafts staging via dispatch.DraftDispatcher.runDraft, and automatic
  STATUS_DASHBOARD.md plus Gate-1 cockpit_summary.json refresh via
  core.PromptRenderer and status.CockpitExporter.
* **Human-Gated Outbound SMTP Boundary:** cli.AutoCycleRunner and
  mail/bin/run_rfq_auto.py never import smtplib and never invoke
  dispatch.OutboundSender.runSend or dispatch.DraftDispatcher.runSend. All
  automated email replies land strictly in Gmail Drafts for human inspection,
  while initial SMTP batch dispatches remain locked behind interactive TTY
  confirmation.
* **Root-Only /actionz & Zero-CWD CLIs:** hub.HubServer registers declarative
  actions (rfq_auto_cycle, rfq_apply_draft_output, and rfq_refresh_cockpit)
  bound to mail/bin/run_rfq_auto.py with write_roles restricted to root and
  write_scope set to rfq:auto. All three bin scripts operate with zero
  Path.cwd() assumptions and commented module-qualified imports (zero direct
  mxy.* class imports): mail/bin/dispatch_rfqs.py (via from mxy.mail import
  cli),
  mail/bin/mail_hub.py (via from mxy.mail import cli), and
  mail/bin/run_rfq_auto.py (via from mxy.core import workspace plus from
  mxy.mail import cli, core).
* **Tracked Source vs. Gitignored Caches:** Top-level mail/.gitignore and
  mail/data/.gitignore exclude .env* secrets, .quarantine/ and .partial/ staging
  shards, shared immutable RFC822 UID caches (mail/data/rfq_uid_cache.json),
  extracted binary attachments (mail/data/_uid_attachments/), legacy
  mail/data/ dispatch/prompt/draft buffers, scratch backups (*.prev*, *.tmp,
  *.bak), Python/tool caches (__pycache__/, .pytest_cache/, .mypy_cache/,
  .ruff_cache/), and context packs (mail_bundle*.txt, *_bundle.txt) without
  masking any source tree. Conversely, mail/project.json, mail/Makefile,
  mail/.gitignore, mail/data/.gitignore, all 45 canonical subpackage classes, 7
  leaf __init__.py loaders, top-level package/test __init__.py bridges, 72 flat
  compatibility shims, 117 1:1 TestClass suites (45 subpackage + 72 flat), 3
  bin CLIs, mail/web/*, and mail/docs/*.md are Tracked repository source, while
  per-campaign configs and ledgers reside under each domain project's data/rfq/
  tree.

## 5. Orwellian Option 1B Architecture & Zero-Cycle Collaborator Graph

* **PackageExports Loaders & 72 Flat Shims:** Top-level
  mail/lib/python/mxy/mail/__init__.py, mail/tests/python/mxy/mail/__init__.py,
  and
  all seven leaf subpackage __init__.py loaders delegate PEP 562 lazy class
  export resolution and __dir__ discovery to
  mxy.core.workspace.PackageExports.bindPackage with sibling
  core/lib/python path bootstrapping and zero __init__.py files in PEP 420
  parent directories. Across mxy.mail, 45 canonical Option 1B classes live
  inside seven cohesive 5-to-10-file subpackages while 72 flat modules in
  mail/lib/python/mxy/mail/*.py (identity re-exports, 7-line legacy alias
  subclasses, and 4 thin snake_case facade subclasses on RfqStateStore,
  RfqStatusReporter, CallWorkflowManager, and DraftAndSmtpDispatcher) keep
  every canonical class <= 16 public methods and external hcip callers
  unbroken.
* **Phase 1 Core Migration (STYLE-RFQ-1):** Established ProjectConfig (shim
  RfqProjectConfig), Paths (shim RfqWorkspacePaths), HtmlRenderer (shim
  GmailHtmlRenderer), PromptCatalog (shim RfqPromptCatalog), SummaryStore (shim
  ThreadSummaryStore), ContactUpserter (shim ContactUpsertManager), HubAdapter,
  ContactDir (shim UnifiedContactDirectory), MessageEnvelope (shim
  ChannelMessageEnvelope), ProfileCatalog (shim CampaignProfileCatalog),
  VarianceResolver (shim RfqComputeVarianceResolver), and AutoCycleRunner (shim
  RfqAutoCycleRunner).
* **Phase 2 Monolith Splits (STYLE-RFQ-2):** Decomposed all six over-750L
  monoliths and the 1,348-line dispatch_rfqs.py CLI while completing Option 1B
  naming: PackageCatalog + MimeBuilder + ShardLoader + OpsecPolicy (shim
  RfqPackageCatalog); MailParser + VendorMatcher + AttachmentExtractor +
  ImapIndexer (shims BounceAndMailParser, ImapHeaderIndexer); StateStore +
  CallLogMutator + PromptRenderer (shim RfqStateStore); StatusReporter +
  QuoteClassifier + StatusBuilder (shim RfqStatusReporter); StatusHtmlRenderer
  + StatusCardRenderer (shim RfqStatusHtmlRenderer); CallWorkflow +
  PartyInspector + OutreachStager + CockpitExporter (shims CallWorkflowManager,
  RfqCounterpartyInspector, CounterpartyOutreachStager, RfqCockpitExporter);
  ThreadSyncer + CyclePackager + ReplyHeaders + OutboundSender +
  DraftDispatcher (shims ThreadSyncEngine, RfqCyclePackager,
  DraftAndSmtpDispatcher); ChatSpaceAdapter + WebHubAdapter + ThreadRouter +
  HubServer + HubCli (shims GoogleChatWorkspaceAdapter, MetacommWebHubAdapter,
  MetacommServer, MetacommCli); and CliParser + CliDispatcher.
* **Phase 3 Subpackage Partition (STYLE-RFQ-PKG):** Partitioned all 45
  canonical classes into seven domain subpackages within 5-to-10-file bounds:
  core (7: OpsecPolicy, Paths, ProjectConfig, PromptCatalog, PromptRenderer,
  StateStore, VarianceResolver), catalog (7: ContactDir, ContactUpserter,
  MimeBuilder, PackageCatalog, PartyInspector, ProfileCatalog, ShardLoader),
  mail (6: AttachmentExtractor, HtmlRenderer, ImapIndexer, MailParser,
  ThreadSyncer, VendorMatcher), status (7: CockpitExporter, QuoteClassifier,
  StatusBuilder, StatusCardRenderer, StatusHtmlRenderer, StatusReporter,
  SummaryStore), dispatch (6: CallLogMutator, CallWorkflow, DraftDispatcher,
  OutboundSender, OutreachStager, ReplyHeaders), hub (6: ChatSpaceAdapter,
  HubAdapter, HubServer, MessageEnvelope, ThreadRouter, WebHubAdapter), and cli
  (6: AutoCycleRunner, CliDispatcher, CliParser, CyclePackager, HubCli,
  PackageAudit).
* **Phase 4 Option 1B Opt-In (CLEAN-RFQ):** Enabled style.module_imports and
  style.option_1b in mail/project.json (v1.13.27, lockstep_group metaclaw_core),
  standardized all 7 leaf __init__.py loaders on PackageExports.bindPackage,
  enforced level-1 relative sibling imports (from .Sibling import Sibling)
  within subpackages with zero self-subpackage from mxy.mail import <same>
  imports, cut over all 45 subpackage files, 72 flat shims, 45 subpackage
  tests, 72 flat tests, and 3 bin CLIs to commented module-qualified
  cross-namespace imports, replaced raw full-buffer assertIn/assertNotIn checks
  with context-safe bounded assertTrue diagnostics, and upgraded
  cli.PackageAudit to enforce 5..10 subpackage cardinality alongside
  OrwStyleVerifier, OoGranularityVerifier, and GitignoreHygieneVerifier.
* **Four-Layer Zero-Cycle Collaborator DAG:** Dependencies flow strictly
  downward without circular imports: (1) core & status.SummaryStore Primitives
  & Policy (OpsecPolicy, ProjectConfig, Paths, PromptCatalog, VarianceResolver,
  mail.HtmlRenderer, status.SummaryStore); (2) catalog, mail & core Persistence
  (MimeBuilder, ShardLoader, PackageCatalog, AttachmentExtractor,
  VendorMatcher, MailParser, ImapIndexer, dispatch.CallLogMutator,
  ContactUpserter, StateStore); (3) status, mail & dispatch Orchestration
  (QuoteClassifier, StatusBuilder, PromptRenderer, StatusReporter,
  StatusCardRenderer, StatusHtmlRenderer, CallWorkflow, PartyInspector,
  OutreachStager, CockpitExporter, ThreadSyncer, ReplyHeaders, OutboundSender,
  DraftDispatcher); and (4) hub & cli Entrypoints (ContactDir, MessageEnvelope,
  ProfileCatalog, HubAdapter, ChatSpaceAdapter, WebHubAdapter, ThreadRouter,
  HubServer, CyclePackager, AutoCycleRunner, HubCli, CliParser, CliDispatcher,
  PackageAudit, and mail/bin/*.py).

## 6. Evaluated Options & Why Rejected or Superseded

* **Single Google Chat Adapter (Rejected):** Google restricts Chat Apps and
  incoming webhooks to Google Workspace domains and blocks consumer gmail[.]com
  and googlemail[.]com accounts; solved via the pluggable HubAdapter contract
  with WebHubAdapter fallback.
* **Switchboard Flags in dispatch_rfqs.py (Rejected):** dispatch_rfqs.py was a
  1,348-line ratcheted monolith; solved by isolating MetaComm CLI orchestration
  inside cli.HubCli and zero-CWD mail/bin/mail_hub.py while decomposing RFQ
  CLI parsing and dispatch into cli.CliParser and cli.CliDispatcher.
* **Auto-Sending Webhook Replies (Rejected):** Unreviewed multi-channel
  auto-replies risk irreversible OPSEC or cross-party errors; solved by staging
  every draft as PENDING_APPROVAL until operator approval.
* **Auto-Watch Flags in dispatch_rfqs.py (Rejected):** Expanding
  dispatch_rfqs.py with composer-queue HTTP callers and polling loops would
  couple offline RFQ subcommands to loopback bridge transport; solved via
  cohesive cli.AutoCycleRunner and zero-CWD mail/bin/run_rfq_auto.py.
* **Automated Outbound SMTP Send (Rejected):** Allowing unattended LLM output
  to transmit live vendor emails risks commercial and OPSEC exposure; solved by
  terminating automation at Gmail Drafts staging and requiring 100% human-gated
  final send.
* **Tracking RFC822 UID Caches in Git (Rejected):** Raw MIME caches and
  extracted PDFs in mail/data/ exceed tens of megabytes and contain third-party
  correspondence; solved by gitignoring engine caches in mail/.gitignore while
  keeping structured domain ledgers isolated per campaign project.
* **Deleting Legacy Flat Filenames (Rejected):** Deleting RfqWorkspacePaths or
  RfqProjectConfig or rewriting >750L monoliths in one unshimmed pass would
  break cross-project hcip callers; solved via multi-phase migration preserving
  7-line alias and facade subclasses at all 72 flat paths.
* **Stuffing 25+ Aliases on One Class (Superseded):** Keeping >750L legacy
  classes or defining both 12+ camelCase methods and 12+ snake_case def
  wrappers directly on large canonical classes breaches OoGranularityVerifier
  750-line and 16-method ceilings; superseded by extracting sub-700L
  collaborators and hosting snake_case wrappers on thin facade subclasses.
* **Flat 72-Module Package Root (Superseded):** Hosting 44 canonical classes
  and 28 compatibility shims in one flat directory exceeded the workspace
  5-to-10-file subpackage rule and obscured domain boundaries; superseded by
  partitioning canonical classes into seven 6-to-7-class subpackages with
  module-qualified imports while keeping lightweight flat shims at
  mxy/rfq/*.py.
* **Bespoke Leaf PEP 549 Subclasses (Superseded):** Maintaining custom
  _Subpackage module subclasses across seven leaf __init__.py files duplicated
  export-binding logic; superseded in CLEAN-RFQ by delegating all leaf loaders
  to mxy.core.workspace.PackageExports.bindPackage.
* **Self-Subpackage Module Imports (Rejected):** Writing from mxy.mail import
  core inside mxy/rfq/core/*.py introduces circular initialization hazards and
  fails OrwStyleVerifier; solved by enforcing level-1 relative sibling imports
  within a subpackage and commented module-qualified imports across package
  boundaries.
* **Full-Buffer assertIn in Unit Tests (Rejected):** Running assertIn or
  assertNotIn directly on multi-kilobyte HTML5, Markdown, MIME, or prompt
  strings floods failure logs and context windows; solved by using bounded
  assertTrue expressions with concise diagnostic messages.
