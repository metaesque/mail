PROJECT_DESC := Project-agnostic Gmail IMAP/SMTP vendor RFQ/RFP, phone call & MetaComm switchboard engine
PROJECT ?=

include ../.Makefile.inherit

REQUIRE_PROJECT = @test -n "$(PROJECT)" || (echo "Usage: make -C rfq $@-hcip (or PROJECT=slug)" && exit 2)

.PHONY: status-hcip status-html-hcip sync-hcip cockpit-hcip prep-hcip cycle-hcip apply-hcip draft-hcip nudge-hcip calls-hcip preview-hcip synthesize-hcip stitch-hcip next-steps-hcip watch-hcip hub-serve-hcip \
	status-hays75 status-html-hays75 sync-hays75 cockpit-hays75 prep-hays75 cycle-hays75 apply-hays75 draft-hays75 nudge-hays75 calls-hays75 preview-hays75 synthesize-hays75 stitch-hays75 next-steps-hays75 watch-hays75 hub-serve-hays75 \
	dmarc-check-haysinnovation.ca dmarc-check-metaxy.org \
	dmarc-graduate-haysinnovation.ca dmarc-graduate-metaxy.org \
	status status-html calls calls-interactive sync sync-copy preview draft draft-overwrite nudge nudge-dry stage stage-restage send log watch cockpit prep-cycle synthesize stitch next-steps auto-cycle auto-apply auto-cockpit hub-contacts hub-profiles hub-threads hub-ingest hub-stage hub-approve hub-serve

# --- Zero-Variable Convenience Aliases (hcip & hays75) ---

status-hcip: ## Print hierarchical HCIP RFQ Category -> Overview / BOM / Vendors status
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" hcip status $(ARGS)

status-html-hcip: ## Render & open standalone HTML status dashboard for HCIP
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" hcip status --html $(ARGS)

sync-hcip: ## Sync HCIP Gmail IMAP vendor threads & PDFs/DOCX/PPTX -> PENDING_DRAFT_PROMPT.md
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" hcip sync $(ARGS)

cockpit-hcip: ## Export HCIP Gate-1 viability cockpit_summary.json with role OPSEC projection
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" hcip cockpit $(ARGS)

prep-hcip: ## Package actionable HCIP replies into pending_gemini_cycle.json HIGH-gear ATTACH spec
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" hcip prep-cycle $(ARGS)

cycle-hcip: ## Sync HCIP Gmail threads and enqueue HIGH-gear Gemini cycle on loopback composer-queue
	@$(PYTHON) "$(PROJECT_DIR)/bin/run_rfq_auto.py" hcip --sync --enqueue $(ARGS)

apply-hcip: ## Validate HCIP draft_output.json pre-IMAP, stage Gmail drafts, and refresh cockpit
	@$(PYTHON) "$(PROJECT_DIR)/bin/run_rfq_auto.py" hcip --apply-draft $(ARGS)

draft-hcip: ## Stage validated threaded Gmail reply drafts from hcip/data/mail/draft_output.json
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" hcip draft $(ARGS)

nudge-hcip: ## Stage polite follow-up drafts on stalled HCIP threads in [Gmail]/Drafts
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" hcip nudge $(ARGS)

calls-hcip: ## Print prioritized HCIP phone call queue, Gmail URLs & 30s scripts
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" hcip calls $(ARGS)

preview-hcip: ## Render local .txt/.html HCIP outbound RFQ previews into hcip/data/mail/out_rfqs/
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" hcip preview $(ARGS)

synthesize-hcip: ## Export watermark-gated <=180KB HCIP corpus synthesis waves & SPRINT JSON
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" hcip export-corpus $(ARGS)

stitch-hcip: ## Promote legacy Layer-A files and stitch HCIP 5-file conversation.md dossiers
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" hcip export-corpus --stitch-only $(ARGS)

next-steps-hcip: ## Compile offline HCIP NEXT_STEPS.md and next_steps.json action rollup
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" next-steps --project hcip $(ARGS)

watch-hcip: ## List merged HCIP sender, domain, and thread watchlist rules offline
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" hcip watch list $(ARGS)

hub-serve-hcip: ## Launch MetaComm web switchboard for HCIP on 127.0.0.1:7703
	@$(PYTHON) "$(PROJECT_DIR)/bin/mail_hub.py" hcip serve $(ARGS)

status-hays75: ## Print hierarchical Hays 75th vendor status and CAD proposal ledger
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" hays status $(ARGS)

status-html-hays75: ## Render & open standalone HTML status dashboard for Hays 75th
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" hays status --html $(ARGS)

sync-hays75: ## Sync Hays 75th Gmail IMAP vendor threads -> PENDING_DRAFT_PROMPT.md
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" hays sync $(ARGS)

cockpit-hays75: ## Export Hays 75th vendor proposal cockpit_summary.json
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" hays cockpit $(ARGS)

prep-hays75: ## Package actionable Hays 75th replies into pending_gemini_cycle.json
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" hays prep-cycle $(ARGS)

cycle-hays75: ## Sync Hays 75th Gmail threads and enqueue HIGH-gear Gemini cycle on loopback bridge
	@$(PYTHON) "$(PROJECT_DIR)/bin/run_rfq_auto.py" hays --sync --enqueue $(ARGS)

apply-hays75: ## Validate Hays 75th draft_output.json pre-IMAP, stage Gmail drafts, and refresh cockpit
	@$(PYTHON) "$(PROJECT_DIR)/bin/run_rfq_auto.py" hays --apply-draft $(ARGS)

draft-hays75: ## Stage validated threaded Gmail reply drafts from hays/data/mail/draft_output.json
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" hays draft $(ARGS)

nudge-hays75: ## Stage polite follow-up drafts on stalled Hays 75th threads in [Gmail]/Drafts
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" hays nudge $(ARGS)

calls-hays75: ## Print prioritized Hays 75th phone call queue, Gmail URLs & 30s scripts
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" hays calls $(ARGS)

preview-hays75: ## Render local .txt/.html Hays 75th RFP previews into hays/data/mail/out_rfqs/
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" hays preview $(ARGS)

synthesize-hays75: ## Export watermark-gated <=180KB Hays 75th corpus synthesis waves & SPRINT JSON
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" hays export-corpus $(ARGS)

stitch-hays75: ## Promote legacy Layer-A files and stitch Hays 75th 5-file conversation.md dossiers
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" hays export-corpus --stitch-only $(ARGS)

next-steps-hays75: ## Compile offline Hays 75th NEXT_STEPS.md and next_steps.json action rollup
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" next-steps --project hays75 $(ARGS)

watch-hays75: ## List merged Hays 75th sender, domain, and thread watchlist rules offline
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" hays watch list $(ARGS)

hub-serve-hays75: ## Launch MetaComm web switchboard for Hays 75th on 127.0.0.1:7703
	@$(PYTHON) "$(PROJECT_DIR)/bin/mail_hub.py" hays75 serve $(ARGS)

dmarc-check-haysinnovation.ca: ## Check DMARC RUA SPF/DKIM alignment for haysinnovation.ca
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" dmarc --target "haysinnovation.ca" $(ARGS)


dmarc-check-metaxy.org: ## Check DMARC RUA SPF/DKIM alignment for metaxy.org
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" dmarc --target "metaxy.org" $(ARGS)

dmarc-graduate-haysinnovation.ca: ## Check multi-day DMARC graduation readiness for haysinnovation.ca
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" dmarc --target "haysinnovation.ca" --graduation-check $(ARGS)


dmarc-graduate-metaxy.org: ## Check multi-day DMARC graduation readiness for metaxy.org
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" dmarc --target "metaxy.org" --graduation-check $(ARGS)

# --- Zero-Variable GNU Make 3.81 %-Pattern Rules (Longest Prefixes First) ---

dmarc-graduate-%:
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" dmarc --target "$*" --graduation-check $(ARGS)

dmarc-check-%:
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" dmarc --target "$*" $(ARGS)

status-html-%:
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" "$*" status --html $(ARGS)

status-%:
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" "$*" status $(ARGS)

sync-copy-%:
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" "$*" sync --copy $(ARGS)

sync-%:
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" "$*" sync $(ARGS)

cockpit-%:
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" "$*" cockpit $(ARGS)

prep-cycle-%:
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" "$*" prep-cycle $(ARGS)

prep-%:
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" "$*" prep-cycle $(ARGS)

cycle-%:
	@$(PYTHON) "$(PROJECT_DIR)/bin/run_rfq_auto.py" "$*" --sync --enqueue $(ARGS)

apply-%:
	@$(PYTHON) "$(PROJECT_DIR)/bin/run_rfq_auto.py" "$*" --apply-draft $(ARGS)

draft-overwrite-%:
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" "$*" draft --overwrite $(ARGS)

draft-%:
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" "$*" draft $(ARGS)

nudge-dry-%:
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" "$*" nudge --dry-run $(ARGS)

nudge-%:
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" "$*" nudge $(ARGS)

calls-interactive-%:
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" "$*" calls --interactive $(ARGS)

calls-%:
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" "$*" calls $(ARGS)

preview-%:
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" "$*" preview $(ARGS)

synthesize-%:
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" "$*" export-corpus $(ARGS)

stitch-%:
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" "$*" export-corpus --stitch-only $(ARGS)

next-steps-%:
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" next-steps --project "$*" $(ARGS)

watch-suggest-%:
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" "$*" watch suggest $(ARGS)

watch-remove-%:
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" "$*" watch remove $(ARGS)

watch-list-%:
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" "$*" watch list $(ARGS)

watch-add-%:
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" "$*" watch add $(ARGS)

watch-%:
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" "$*" watch list $(ARGS)

hub-serve-%:
	@$(PYTHON) "$(PROJECT_DIR)/bin/mail_hub.py" "$*" serve $(ARGS)

hub-contacts-%:
	@$(PYTHON) "$(PROJECT_DIR)/bin/mail_hub.py" "$*" contacts $(ARGS)

hub-profiles-%:
	@$(PYTHON) "$(PROJECT_DIR)/bin/mail_hub.py" "$*" profiles $(ARGS)

hub-threads-%:
	@$(PYTHON) "$(PROJECT_DIR)/bin/mail_hub.py" "$*" threads $(ARGS)

# --- Backward-Compatible PROJECT= Targets ---

status: ## Print hierarchical Category -> Overview / BOM / Vendors status (PROJECT=slug)
	$(REQUIRE_PROJECT)
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" "$(PROJECT)" status $(ARGS)

status-html: ## Render & open standalone HTML status dashboard (PROJECT=slug)
	$(REQUIRE_PROJECT)
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" "$(PROJECT)" status --html $(ARGS)

calls: ## Print prioritized phone call queue, Gmail URLs & 30s scripts (PROJECT=slug)
	$(REQUIRE_PROJECT)
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" "$(PROJECT)" calls $(ARGS)

calls-interactive: ## Step through prioritized calls interactively (PROJECT=slug)
	$(REQUIRE_PROJECT)
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" "$(PROJECT)" calls --interactive $(ARGS)

sync: ## Sync Gmail IMAP vendor threads & PDFs/DOCX/PPTX -> PENDING_DRAFT_PROMPT.md
	$(REQUIRE_PROJECT)
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" "$(PROJECT)" sync $(ARGS)

sync-copy: ## Sync Gmail IMAP threads and copy PENDING_DRAFT_PROMPT.md to clipboard
	$(REQUIRE_PROJECT)
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" "$(PROJECT)" sync --copy $(ARGS)

preview: ## Render local .txt/.html outbound RFQ previews into project/data/mail/out_rfqs/
	$(REQUIRE_PROJECT)
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" "$(PROJECT)" preview $(ARGS)

draft: ## Stage validated threaded Gmail reply drafts from project/data/mail/draft_output.json
	$(REQUIRE_PROJECT)
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" "$(PROJECT)" draft $(ARGS)

draft-overwrite: ## Stage threaded Gmail reply drafts, replacing existing unsent drafts
	$(REQUIRE_PROJECT)
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" "$(PROJECT)" draft --overwrite $(ARGS)

nudge: ## Stage polite follow-up drafts on stalled threads in [Gmail]/Drafts
	$(REQUIRE_PROJECT)
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" "$(PROJECT)" nudge $(ARGS)

nudge-dry: ## Preview stalled follow-up targets & forked thread subjects offline
	$(REQUIRE_PROJECT)
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" "$(PROJECT)" nudge --dry-run $(ARGS)

stage: ## Stage cold initial outbound RFQ packages into [Gmail]/Drafts
	$(REQUIRE_PROJECT)
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" "$(PROJECT)" stage $(ARGS)

stage-restage: ## Stage fresh initial drafts even if unsent drafts exist in [Gmail]/Drafts
	$(REQUIRE_PROJECT)
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" "$(PROJECT)" stage --force-restage $(ARGS)

send: ## Transmit unsent initial RFQs via SMTP (guarded by 'SEND PROJECT' TTY lock)
	$(REQUIRE_PROJECT)
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" "$(PROJECT)" send $(ARGS)

log: ## Record call/audiox/email update (requires PROJECT=slug ONLY=regex NOTE/FILE/AUDIO)
	$(REQUIRE_PROJECT)
	@test -n "$(ONLY)" || (echo "Usage: make -C rfq log PROJECT=project ONLY=vendor_regex NOTE='Call note'" && exit 2)
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" "$(PROJECT)" log --only "$(ONLY)" $(if $(NOTE),--notes "$(NOTE)",) $(if $(FILE),--note-file "$(FILE)",) $(if $(AUDIO),--audio "$(AUDIO)",) $(ARGS)

watch: ## List merged sender, domain, and thread watchlist rules offline (PROJECT=slug)
	$(REQUIRE_PROJECT)
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" "$(PROJECT)" watch list $(ARGS)

cockpit: ## Export Gate-1 viability cockpit_summary.json with role OPSEC projection
	$(REQUIRE_PROJECT)
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" "$(PROJECT)" cockpit $(ARGS)

prep-cycle: ## Package actionable replies into pending_gemini_cycle.json HIGH-gear ATTACH spec
	$(REQUIRE_PROJECT)
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" "$(PROJECT)" prep-cycle $(ARGS)

synthesize: ## Export watermark-gated <=180KB corpus synthesis waves & SPRINT JSON (PROJECT=slug)
	$(REQUIRE_PROJECT)
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" "$(PROJECT)" export-corpus $(ARGS)

stitch: ## Promote legacy Layer-A files and stitch 5-file conversation.md dossiers (PROJECT=slug)
	$(REQUIRE_PROJECT)
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" "$(PROJECT)" export-corpus --stitch-only $(ARGS)

next-steps: ## Compile offline NEXT_STEPS.md and next_steps.json action rollup (PROJECT=slug)
	$(REQUIRE_PROJECT)
	@$(PYTHON) "$(PROJECT_DIR)/bin/dispatch_rfqs.py" next-steps --project "$(PROJECT)" $(ARGS)

auto-cycle: ## Sync Gmail threads and enqueue HIGH-gear Gemini cycle on loopback composer-queue
	$(REQUIRE_PROJECT)
	@$(PYTHON) "$(PROJECT_DIR)/bin/run_rfq_auto.py" "$(PROJECT)" --sync --enqueue $(ARGS)

auto-apply: ## Validate draft_output.json pre-IMAP, stage Gmail drafts, and refresh cockpit
	$(REQUIRE_PROJECT)
	@$(PYTHON) "$(PROJECT_DIR)/bin/run_rfq_auto.py" "$(PROJECT)" --apply-draft $(ARGS)

auto-cockpit: ## Refresh STATUS_DASHBOARD.md and Gate-1 cockpit_summary.json via run_rfq_auto.py
	$(REQUIRE_PROJECT)
	@$(PYTHON) "$(PROJECT_DIR)/bin/run_rfq_auto.py" "$(PROJECT)" --refresh-cockpit $(ARGS)

hub-contacts: ## Export or update MetaComm unified multi-channel contact directory
	$(REQUIRE_PROJECT)
	@$(PYTHON) "$(PROJECT_DIR)/bin/mail_hub.py" "$(PROJECT)" contacts $(ARGS)

hub-profiles: ## List or render MetaComm campaign profiles and Story Weaver hooks
	$(REQUIRE_PROJECT)
	@$(PYTHON) "$(PROJECT_DIR)/bin/mail_hub.py" "$(PROJECT)" profiles $(ARGS)

hub-threads: ## Export MetaComm per-recipient multi-channel thread snapshot
	$(REQUIRE_PROJECT)
	@$(PYTHON) "$(PROJECT_DIR)/bin/mail_hub.py" "$(PROJECT)" threads $(ARGS)

hub-ingest: ## Ingest an OpenClaw inbound channel webhook payload into MetaComm
	$(REQUIRE_PROJECT)
	@$(PYTHON) "$(PROJECT_DIR)/bin/mail_hub.py" "$(PROJECT)" ingest $(ARGS)

hub-stage: ## Stage an OPSEC-verified human-gated MetaComm outbound reply
	$(REQUIRE_PROJECT)
	@$(PYTHON) "$(PROJECT_DIR)/bin/mail_hub.py" "$(PROJECT)" stage-reply $(ARGS)

hub-approve: ## Approve and transmit a staged MetaComm outbound reply
	$(REQUIRE_PROJECT)
	@$(PYTHON) "$(PROJECT_DIR)/bin/mail_hub.py" "$(PROJECT)" approve-reply $(ARGS)

hub-serve: ## Launch BorgWebServer-backed MetaComm web switchboard on 127.0.0.1:7703
	$(REQUIRE_PROJECT)
	@$(PYTHON) "$(PROJECT_DIR)/bin/mail_hub.py" "$(PROJECT)" serve $(ARGS)
