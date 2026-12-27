# Technical Architecture (`rfq` v6.4)

## 1. Directory & Data Separation

*   `mail/bin/dispatch_rfqs.py`: Zero-CWD CLI orchestrator requiring positional
    `<project>` + `{status,sync,calls,log,add,preview,stage,draft,nudge,send}`,
    `--html`, `--no-open`, regex `--only`, `--stalled`, and `--category <cat>`.
*   `mail/lib/python/mxy/mail/`: Sixteen single-class modules mirrored 1:1 under
    `mail/tests/python/mxy/mail/`: `AttachmentExtractor`, `BounceAndMailParser`,
    `CallWorkflowManager`, `ContactUpsertManager`, `DraftAndSmtpDispatcher`,
    `GmailHtmlRenderer`, `ImapHeaderIndexer`, `RfqPackageCatalog`,
    `RfqProjectConfig`, `RfqPromptCatalog`, `RfqStateStore`,
    `RfqStatusHtmlRenderer`, `RfqStatusReporter`, `RfqWorkspacePaths`,
    `ThreadSummaryStore`, and `ThreadSyncEngine`.
*   `config/prompts/`: Canonical editable Markdown prompt templates and
    `snippets/` loaded on demand by `RfqPromptCatalog`.
*   `mail/data/` (Shared Immutable RFC822/OCR Cache Only): `rfq_uid_cache.json`
    and `_uid_attachments/` (with stdlib `.docx`/`.pptx` + PDF OCR extraction).
*   `<projects_root>/<project>/data/mail/` (Isolated Campaign Directory):
    Required `rfq_config.json`, `rfq_template.txt`, and `rfq_vendors.json`,
    optional `contacts/<category>.json` shards, plus `thread_summaries.json`,
    `contacts_ledger.json`, `CONTACTS_SUMMARY.md`, `rfq_dispatch_state.json`,
    `draft_output.json`, `PENDING_DRAFT_PROMPT.md`,
    `vendor_quotes_ledger.json`, `out_rfqs/`, `vendor_threads/`,
    `STATUS_DASHBOARD.md`, `STATUS_REPORT.html`, `BOUNCE_REPORT.md`, and
    `VENDOR_QUOTES_VS_BOM.md`.

## 2. Key Safeguards

1.  **Fail-Fast `<project>` & Pre-IMAP `draft` Gate:** Validates `project_slug`,
    `rfq_key` membership, `quote_scope`/`item_quotes`, `contacts_to_upsert`,
    `facts_extracted`, `thread_summaries`, and unioned OPSEC rules pre-IMAP.
2.  **Draft-vs.-Sent Causality & 5-Hop Drift Guard:** Clamps
    `through_message_id` to synced Gmail `Message-ID`s and triggers full-thread
    recomputation at `incremental_hops >= 5` or `--full-history`.
3.  **Gmail Threading Preservation & `SEND <PROJECT>` Lock:** Preserves active
    thread `Subject:`/`In-Reply-To` headers, forks zero-response shared BOM
    threads cleanly, and requires typing `SEND <PROJECT>` at an interactive TTY
    before opening SMTP.
