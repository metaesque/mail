# mail CLI & Make Target Reference

Auto-generated Zero-CWD CLI and Make target index for mail.

## 1. Make Targets

- **make -C mail status-hcip** - Print hierarchical HCIP RFQ Category - Overview / BOM / Vendors status
- **make -C mail status-html-hcip** - Render & open standalone HTML status dashboard for HCIP
- **make -C mail sync-hcip** - Sync HCIP Gmail IMAP vendor threads & PDFs/DOCX/PPTX - PENDING_DRAFT_PROMPT.md
- **make -C mail cockpit-hcip** - Export HCIP Gate-1 viability cockpit_summary.json with role OPSEC projection
- **make -C mail prep-hcip** - Package actionable HCIP replies into pending_gemini_cycle.json HIGH-gear ATTACH spec
- **make -C mail cycle-hcip** - Sync HCIP Gmail threads and enqueue HIGH-gear Gemini cycle on loopback composer-queue
- **make -C mail apply-hcip** - Validate HCIP draft_output.json pre-IMAP, stage Gmail drafts, and refresh cockpit
- **make -C mail draft-hcip** - Stage validated threaded Gmail reply drafts from hcip/data/mail/draft_output.json
- **make -C mail nudge-hcip** - Stage polite follow-up drafts on stalled HCIP threads in [Gmail]/Drafts
- **make -C mail calls-hcip** - Print prioritized HCIP phone call queue, Gmail URLs & 30s scripts
- **make -C mail preview-hcip** - Render local .txt/.html HCIP outbound RFQ previews into hcip/data/mail/out_rfqs/
- **make -C mail synthesize-hcip** - Export watermark-gated =180KB HCIP corpus synthesis waves & SPRINT JSON
- **make -C mail stitch-hcip** - Promote legacy Layer-A files and stitch HCIP 5-file conversation.md dossiers
- **make -C mail next-steps-hcip** - Compile offline HCIP NEXT_STEPS.md and next_steps.json action rollup
- **make -C mail watch-hcip** - List merged HCIP sender, domain, and thread watchlist rules offline
- **make -C mail hub-serve-hcip** - Launch MetaComm web switchboard for HCIP on 127.0.0.1:7703
- **make -C mail status-hays75** - Print hierarchical Hays 75th vendor status and CAD proposal ledger
- **make -C mail status-html-hays75** - Render & open standalone HTML status dashboard for Hays 75th
- **make -C mail sync-hays75** - Sync Hays 75th Gmail IMAP vendor threads - PENDING_DRAFT_PROMPT.md
- **make -C mail cockpit-hays75** - Export Hays 75th vendor proposal cockpit_summary.json
- **make -C mail prep-hays75** - Package actionable Hays 75th replies into pending_gemini_cycle.json
- **make -C mail cycle-hays75** - Sync Hays 75th Gmail threads and enqueue HIGH-gear Gemini cycle on loopback bridge
- **make -C mail apply-hays75** - Validate Hays 75th draft_output.json pre-IMAP, stage Gmail drafts, and refresh cockpit
- **make -C mail draft-hays75** - Stage validated threaded Gmail reply drafts from hays/data/mail/draft_output.json
- **make -C mail nudge-hays75** - Stage polite follow-up drafts on stalled Hays 75th threads in [Gmail]/Drafts
- **make -C mail calls-hays75** - Print prioritized Hays 75th phone call queue, Gmail URLs & 30s scripts
- **make -C mail preview-hays75** - Render local .txt/.html Hays 75th RFP previews into hays/data/mail/out_rfqs/
- **make -C mail synthesize-hays75** - Export watermark-gated =180KB Hays 75th corpus synthesis waves & SPRINT JSON
- **make -C mail stitch-hays75** - Promote legacy Layer-A files and stitch Hays 75th 5-file conversation.md dossiers
- **make -C mail next-steps-hays75** - Compile offline Hays 75th NEXT_STEPS.md and next_steps.json action rollup
- **make -C mail watch-hays75** - List merged Hays 75th sender, domain, and thread watchlist rules offline
- **make -C mail hub-serve-hays75** - Launch MetaComm web switchboard for Hays 75th on 127.0.0.1:7703
- **make -C mail dmarc-check-haysinnovation.ca** - Check DMARC RUA SPF/DKIM alignment for haysinnovation.ca
- **make -C mail dmarc-check-metaxy.org** - Check DMARC RUA SPF/DKIM alignment for metaxy.org
- **make -C mail dmarc-graduate-haysinnovation.ca** - Check multi-day DMARC graduation readiness for haysinnovation.ca
- **make -C mail dmarc-graduate-metaxy.org** - Check multi-day DMARC graduation readiness for metaxy.org
- **make -C mail dmarc-graduate-%** (pattern)
- **make -C mail dmarc-check-%** (pattern)
- **make -C mail status-html-%** (pattern)
- **make -C mail status-%** (pattern)
- **make -C mail sync-copy-%** (pattern)
- **make -C mail sync-%** (pattern)
- **make -C mail cockpit-%** (pattern)
- **make -C mail prep-cycle-%** (pattern)
- **make -C mail prep-%** (pattern)
- **make -C mail cycle-%** (pattern)
- **make -C mail apply-%** (pattern)
- **make -C mail draft-overwrite-%** (pattern)
- **make -C mail draft-%** (pattern)
- **make -C mail nudge-dry-%** (pattern)
- **make -C mail nudge-%** (pattern)
- **make -C mail calls-interactive-%** (pattern)
- **make -C mail calls-%** (pattern)
- **make -C mail preview-%** (pattern)
- **make -C mail synthesize-%** (pattern)
- **make -C mail stitch-%** (pattern)
- **make -C mail next-steps-%** (pattern)
- **make -C mail watch-suggest-%** (pattern)
- **make -C mail watch-remove-%** (pattern)
- **make -C mail watch-list-%** (pattern)
- **make -C mail watch-add-%** (pattern)
- **make -C mail watch-%** (pattern)
- **make -C mail hub-serve-%** (pattern)
- **make -C mail hub-contacts-%** (pattern)
- **make -C mail hub-profiles-%** (pattern)
- **make -C mail hub-threads-%** (pattern)
- **make -C mail status** - Print hierarchical Category - Overview / BOM / Vendors status (PROJECT=slug)
- **make -C mail status-html** - Render & open standalone HTML status dashboard (PROJECT=slug)
- **make -C mail calls** - Print prioritized phone call queue, Gmail URLs & 30s scripts (PROJECT=slug)
- **make -C mail calls-interactive** - Step through prioritized calls interactively (PROJECT=slug)
- **make -C mail sync** - Sync Gmail IMAP vendor threads & PDFs/DOCX/PPTX - PENDING_DRAFT_PROMPT.md
- **make -C mail sync-copy** - Sync Gmail IMAP threads and copy PENDING_DRAFT_PROMPT.md to clipboard
- **make -C mail preview** - Render local .txt/.html outbound RFQ previews into project/data/mail/out_rfqs/
- **make -C mail draft** - Stage validated threaded Gmail reply drafts from project/data/mail/draft_output.json
- **make -C mail draft-overwrite** - Stage threaded Gmail reply drafts, replacing existing unsent drafts
- **make -C mail nudge** - Stage polite follow-up drafts on stalled threads in [Gmail]/Drafts
- **make -C mail nudge-dry** - Preview stalled follow-up targets & forked thread subjects offline
- **make -C mail stage** - Stage cold initial outbound RFQ packages into [Gmail]/Drafts
- **make -C mail stage-restage** - Stage fresh initial drafts even if unsent drafts exist in [Gmail]/Drafts
- **make -C mail send** - Transmit unsent initial RFQs via SMTP (guarded by 'SEND PROJECT' TTY lock)
- **make -C mail log** - Record call/audiox/email update (requires PROJECT=slug ONLY=regex NOTE/FILE/AUDIO)
- **make -C mail watch** - List merged sender, domain, and thread watchlist rules offline (PROJECT=slug)
- **make -C mail cockpit** - Export Gate-1 viability cockpit_summary.json with role OPSEC projection
- **make -C mail prep-cycle** - Package actionable replies into pending_gemini_cycle.json HIGH-gear ATTACH spec
- **make -C mail synthesize** - Export watermark-gated =180KB corpus synthesis waves & SPRINT JSON (PROJECT=slug)
- **make -C mail stitch** - Promote legacy Layer-A files and stitch 5-file conversation.md dossiers (PROJECT=slug)
- **make -C mail next-steps** - Compile offline NEXT_STEPS.md and next_steps.json action rollup (PROJECT=slug)
- **make -C mail auto-cycle** - Sync Gmail threads and enqueue HIGH-gear Gemini cycle on loopback composer-queue
- **make -C mail auto-apply** - Validate draft_output.json pre-IMAP, stage Gmail drafts, and refresh cockpit
- **make -C mail auto-cockpit** - Refresh STATUS_DASHBOARD.md and Gate-1 cockpit_summary.json via run_rfq_auto.py
- **make -C mail hub-contacts** - Export or update MetaComm unified multi-channel contact directory
- **make -C mail hub-profiles** - List or render MetaComm campaign profiles and Story Weaver hooks
- **make -C mail hub-threads** - Export MetaComm per-recipient multi-channel thread snapshot
- **make -C mail hub-ingest** - Ingest an OpenClaw inbound channel webhook payload into MetaComm
- **make -C mail hub-stage** - Stage an OPSEC-verified human-gated MetaComm outbound reply
- **make -C mail hub-approve** - Approve and transmit a staged MetaComm outbound reply
- **make -C mail hub-serve** - Launch BorgWebServer-backed MetaComm web switchboard on 127.0.0.1:7703
- **Inherited (.Makefile.inherit):** help, test, index, bundle, bundle-dl, bundle-tests, scan, build, version-check, release-preflight, clean-temp, clean

## 2. CLI Entrypoints (bin/)

### mail/bin/dispatch_rfqs.py

- **Summary:** Zero-CWD CLI entrypoint for the project-isolated RFQ and outreach engine.
- **Invoke:** python3 mail/bin/dispatch_rfqs.py

### mail/bin/mail_hub.py

- **Summary:** Zero-CWD CLI entrypoint for the MetaComm multi-channel switchboard and hub.
- **Invoke:** python3 mail/bin/mail_hub.py

### mail/bin/run_rfq_auto.py

- **Summary:** Zero-CWD CLI entrypoint for the human-gated RFQ Sync-to-Gemini-to-Draft pipeline.
- **Invoke:** python3 mail/bin/run_rfq_auto.py
- **Options:**
  - project_pos - Target RFQ project slug (for example hcip or hays75)
  - --project - Explicit target RFQ project slug for BorgWebServer CLI actions
  - --projects-root - Explicit workspace projects root directory override
  - --data-dir - Explicit campaign data/rfq directory override
  - --bridge-url - Loopback companion bridge base URL (default: http://127.0.0.1:8766)
  - --sync - Run 4-pass Gmail IMAP thread sync before packaging cycle
  - --enqueue - POST HIGH-gear ATTACH spec to loopback composer-queue when actionable
  - --no-enqueue - Package cycle without POSTing to loopback composer-queue
  - --tier - Gemini routing tier: standard (4 Neon HIGH) or frontier (4 Carbon HIGH)
  - --await-ingest - Poll draft_output.json mtime/SHA-256 until settled and stage drafts
  - --apply-draft - Validate existing draft_output.json pre-IMAP and stage Gmail Drafts
  - --refresh-cockpit - Refresh STATUS_DASHBOARD.md and Gate-1 cockpit_summary.json
  - --draft-file - Explicit draft JSON or Mode B capture file path
  - --role - Cockpit projection role: root, family, or advisor (default: root)
  - --stalled - Days without reply before marking a delivered thread stalled
  - --overwrite - Re-stage Gmail drafts even if SHA-256 or target draft exists
  - --timeout - Maximum seconds to wait in --await-ingest mode (default: 600)
  - --poll-interval - Polling interval in seconds for --await-ingest mode (default: 2.0)
  - --dry-run - Validate campaign, cycle, or draft offline without IMAP or bridge IO
  - --output - Optional file path to persist the JSON run receipt
