# rfq Agent Directives

Agents modifying rfq MUST enforce these project-specific invariants:

* **Mandatory Positional Project Slug:** Scripts mail/bin/dispatch_rfqs.py,
  mail/bin/mail_hub.py, and mail/bin/run_rfq_auto.py MUST require a target
  project slug with zero default (also accepting next-steps --project slug and
  project-optional dmarc on dispatch_rfqs.py), failing fast with exit code 2
  before touching disk, IMAP, SMTP, or HTTP listeners when omitted.
* **Zero Hardcoded Campaign Data:** NEVER embed hcip or hays75 addresses,
  labels, entity names, or BOM baselines inside mxy.mail Python classes; load
  all campaign parameters from project/data/mail/rfq_config.json,
  watchlist.json, rfq_template.txt, rfq_vendors.json, and
  campaign_profiles.json via core.ProjectConfig (preferring categorized
  finance/bom.json before legacy BOM paths), core.Watchlist,
  catalog.ProfileCatalog, and core.Paths.
* **First-Party Workspace Identities & DMARC Graduation:** Centralize
  first-party domain and Workspace group matching in core.IdentityPolicy
  (holst[.]ca, metaxy[.]org, and haysinnovation[.]ca including admin@, wade@,
  inquiries@, todd@, sherry@, and family@, merged with ProjectConfig
  first_party_domains and first_party_addresses) and wire it across
  MailParser, MimeBuilder, ReplyHeaders, ThreadSyncer, VendorMatcher, and
  NextStepsCompiler. Parse .xml, .xml.gz, .zip, .eml, and read-only IMAP DMARC
  RUA reports in cli.DmarcRuaAnalyzer (rfq dmarc, dmarc-check-%, and
  dmarc-graduate-% in mail/Makefile) and verify multi-day p=quarantine/reject,
  SPF -all, and mail.<domain> isolation via mail.DmarcGraduationEvaluator
  (--graduation-check) with <= 80-column zero-backtick tables.
* **Extensible Watchlists & Freemail Wildcard Guard:** Store mutable per-project
  sender, domain, subject, Message-ID, and Gmail label rules in
  project/data/mail/watchlist.json and merge them read-only with declarative
  rfq_config.json watchlist entries via core.Watchlist during IMAP sync
  (ImapIndexer, VendorMatcher, and ThreadSyncer) and offline cli.WatchCommand
  verbs (add, list, remove, suggest). ALWAYS block bare consumer freemail domain
  wildcards (such as gmail[.]com, outlook[.]com, yahoo[.]com, icloud[.]com, or
  proton[.]me) unless explicitly scoped by an exact email address, Message-ID,
  subject phrase, or Gmail label.
* **Human-Gated Mail & Mode B EMAIL_DRAFT:** NEVER delete or expunge Gmail
  messages via IMAP. NEVER open SMTP connections during status, sync, log,
  watch, dmarc, preview, stage, draft, nudge, export-corpus, next-steps,
  offline --migrate-transcripts, or cli.CycleRunner commands. Support offline
  --emit-email-draft export via dispatch.EmailDraftExporter emitting standalone
  zero-backtick EMAIL_DRAFT blocks with zero IMAP or SMTP calls; live SMTP send
  MUST require typing SEND PROJECT at a TTY, and MetaComm replies MUST stage as
  PENDING_APPROVAL before explicit operator approval.
* **Shared mxy.core.mail Delegation:** Delegate campaign-agnostic mail
  primitives onto mxy.core.mail (AccountConfig, ImapClient, MimeCodec,
  ThreadCleaner, AttachmentReader, and OpsecGuard) via module-qualified alias
  imports (from mxy.core import mail as common_mail): core.OpsecPolicy
  delegates to OpsecGuard; mail.HtmlRenderer, catalog.MimeBuilder, and
  dispatch.ReplyHeaders delegate to MimeCodec; mail.DocExtractor delegates to
  AttachmentReader; mail.MailParser delegates to ThreadCleaner; and
  mail.ImapIndexer, dispatch.DraftClient, dispatch.DraftRunner, and
  cli.DmarcRuaAnalyzer delegate read-only IMAP indexing and append-only Drafts
  staging (with atomic offline .eml fallback) to ImapClient.
* **Account Physics & OPSEC Gates:** Enforce hub.Adapter Google Workspace
  domain checks (blocking consumer gmail[.]com and googlemail[.]com accounts
  from hub.ChatAdapter), quarantine unrecognized inbound handles in
  hub.ThreadRouter, stamp X-WMC-Project headers on MIME emails, and enforce
  strictest-union forbidden_outbound_substrings across primary_category, roles,
  Two-Domain silos, and campaign profiles.
* **Five-File Vendor Thread & Sidecar Contract:** Reserve transcript.md,
  analysis.md, summary.md, details.md, and conversation.md (plus optional
  context.md) inside project/data/mail/vendor_threads/rfq_key/. Extract PDF,
  DOCX, and PPTX text via mail.DocExtractor, compile YAML frontmatter, 6-kind
  DAG nodes, and substantive watermarks via mail.TranscriptCompiler, partition
  episodes via mail.EpisodePartitioner, and persist attachment sidecars via
  mail.SidecarWriter (16,384-byte inline threshold). Promote legacy Layer-A
  summary.md files to analysis.md, read 9-kind RECORDS_JSONL facts/quotes and
  Section 1 briefs, and stitch regular-file conversation.md dossiers in
  reader-priority order via status.DossierStitcher. Sync 5-minute summary.md
  briefs with thread_summaries.json in status.SummaryStore, build status models
  and HTML cards via status.ModelBuilder, status.Reporter, status.CardRenderer,
  and status.HtmlRenderer, surface watermark freshness in
  catalog.PartyInspector, pack watermark-gated <= 180 KB corpus SPRINT waves
  via status.WaveExporter, and compile offline NEXT_STEPS.md and
  next_steps.json rollups across BALL_IN_OUR_COURT, VENDOR_STALLED_7D+,
  UNANSWERED_QUESTIONS, and QUOTE_VARIANCE_REVIEW via status.NextStepsCompiler.
* **Subpackage Layout & Zero-Shim Cutover:** Partition canonical mxy.mail
  classes across catalog, cli, core, dispatch, hub, mail, and status with
  5-to-12 class files per subpackage (61 total, including
  mail.DmarcGraduationEvaluator, dispatch.EmailDraftExporter,
  core.IdentityPolicy, core.Watchlist, cli.DmarcRuaAnalyzer, cli.WatchCommand,
  and dispatch.DraftClient), zero __init__.py in PEP 420 parent directories or
  mxy/rfq/ itself, and mxy.core.workspace.PackageExports bindPackage in all
  7 leaf __init__.py loaders. Retain zero top-level flat shims in mxy/rfq/*.py.
* **Relative vs. Module Import Law:** Inside any subpackage class module,
  import same-subpackage collaborators strictly via level-1 relative sibling
  imports (from .Sibling import Sibling) with zero self-subpackage imports
  (never from mxy.mail import own_subpkg). Across lib, bin, and subpackage
  tests, import external namespaces strictly as commented modules (for example,
  from mxy.mail import core  # Paths, from mxy.mail import status  # Reporter,
  and from mxy.core import workspace  # PackageExports) with zero direct
  class imports, zero non-wmc.common cross-project imports, and zero references
  to retired Part-1 or Part-2 flat shims or pre-rename classes enforced by
  cli.PackageAudit.auditPart1Refs and cli.PackageAudit.auditPart2Refs.
* **Non-Privileged Seams & Single-SUT Test Hygiene:** Maintain
  mail/project.json with single_sut_tests, style.module_imports, and
  style.option_1b enabled so OrwStyleVerifier, OoGranularityVerifier,
  GitignoreHygieneVerifier, TestMethodAnchorVerifier, and cli.PackageAudit
  pass. Inject optional cmd_runner, which_fn, sleep_fn, clock_fn, imap_factory,
  and draft_client seams so all 61 1:1 subpackage TestClass suites run
  deterministically inside Seatbelt jails with tempfile.TemporaryDirectory,
  Path(tmp).resolve(), <= 45-char test_{method} or test_{method}_{1word}
  single-SUT names (zero _and_ names), and context-safe bounded assertTrue
  diagnostics instead of raw full-buffer assertIn/assertNotIn dumps.
* **Tracked vs. Gitignored Taxonomy:** Keep mail/project.json, Makefiles, bin,
  lib, tests, web, per-campaign project/data/mail/watchlist.json, and
  <= 80-column zero-backtick docs Tracked; keep .env*, *credentials*.json,
  *token*.json, *.pem, *.key, WORKSPACE_CLI.md, WORKSPACE_INTERFACE.md,
  WORKSPACE_INVENTORY.md, .quarantine/, .partial/, mail/data/ UID/attachment
  caches, data/eml_drafts/, *.eml, transient buffers,
  pending_corpus_sprint.json, corpus_waves/, NEXT_STEPS.md, next_steps.json,
  *.prev*, *.md.tmp, .*.md.tmp, *.tmp, *.bak, tool caches, and mail_bundle*.txt
  Gitignored without masking source trees.
