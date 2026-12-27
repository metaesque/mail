# `rfq` Project Roadmap

## Completed Milestones

*   [x] Split `rfq_uid_cache.json` from dispatch state and add local PDF OCR
    (`ocrmypdf`, `tesseract`, macOS `Vision`) plus stdlib `.docx` extraction.
*   [x] Add 2-level nested Gmail HTML list rendering, AI-punctuation sanitizer,
    active-thread cold-RFQ guard, and burst `Cc:` preservation (`v5.0`-`v5.1`).
*   [x] Enforce mandatory positional `rfq <project> <subcommand>`, isolate
    per-project mutable state, and add `X-WMC-Project`, `SEND <PROJECT>`, and
    `forbidden_outbound_substrings` OPSEC gates (`v6.0`).
*   [x] Generalize `mxy.mail` with sharded `contacts/<category>.json` files,
    category-free `person__<slug>` keys, `outreach` mode, `rfq <project> add`,
    `--category`, `CONTACTS_SUMMARY.md`, and `config/prompts/` (`v6.1`-`v6.2`).
*   [x] Add hierarchical `RfqStatusReporter` (`Overview / BOM / Vendors` &
    Predicted-vs-Quoted accuracy), `CallWorkflowManager` (`calls -i`,
    `--add-email`, `audiox` `.m4a` ingestion), `.pptx` + inline-reply parsing,
    `nudge`, and zero-response thread forking (`v6.3`).
*   [x] Add `ThreadSummaryStore` (`thread_summaries.json`) with Draft-vs.-Sent
    `through_message_id` causality clamping, 5-hop drift recomputation, OPSEC
    validation, and HTML/`calls -i` surfacing (`v6.4`).

## Upcoming Milestones

*   [ ] Add automated bi-directional sync helper between `CONTACTS_SUMMARY.md`
    (`contacts_ledger.json`) and `<project>/data/people/hcip_people_v[N].md`.
