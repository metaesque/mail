"""Stages threaded reply drafts, stalled follow-up nudges, and initial RFQs."""

import datetime
import imaplib
from pathlib import Path
import re
import ssl
import sys
import time
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from mxy.core import mail as common_mail  # ImapClient
from mxy.mail import catalog  # ContactUpserter, PackageCatalog
from mxy.mail import core  # Paths, ProjectConfig, PromptRenderer, StateStore
from mxy.mail import message  # HtmlRenderer, ImapIndexer
from mxy.mail import status  # Reporter, SummaryStore

from .EmailDraftExporter import EmailDraftExporter
from .OutboundSender import OutboundSender
from .ReplyHeaders import ReplyHeaders


class DraftRunner:
    """Stages reply drafts, follow-up nudges, previews, initial RFQs, and SMTP."""

    VALID_QUOTE_SCOPES = ReplyHeaders.VALID_QUOTE_SCOPES

    def __init__(
        self,
        paths: core.Paths,
        store: core.StateStore,
        renderer: Optional[message.HtmlRenderer] = None,
        config: Optional[core.ProjectConfig] = None,
        draft_client: Optional[Any] = None,
    ) -> None:
        """Bind workspace paths, state store, HTML renderer, and config."""
        self.paths = paths
        self.store = store
        self.config = (
            config
            or getattr(store, "config", None)
            or core.ProjectConfig.load(
                paths.configPath, domain_project=paths.domain_project
            )
        )
        self.renderer = renderer or message.HtmlRenderer(
            sender_email=self.config.gmail_user,
            signature_exact_matches=self.config.signature_exact_matches,
            signature_prefix_matches=self.config.signature_prefix_matches,
            ref_labels=(self.config.ref_label, "RFQ Reference", "Reference"),
        )
        self.draft_client = draft_client or common_mail.ImapClient()

    @staticmethod
    def collectBurst(msgs: List[dict]) -> List[dict]:
        """Return messages since the last WADE_OUTBOUND message for burst CCs."""
        return ReplyHeaders.collectBurst(msgs)

    @classmethod
    def isMultiVendorTo(
        cls,
        outbound_to_addrs: List[str],
        record: dict,
        primary_set: Optional[Set[str]] = None,
    ) -> bool:
        """Return True when WADE_OUTBOUND To spans foreign vendors or domains."""
        return ReplyHeaders.isMultiVendorTo(
            outbound_to_addrs, record, primary_set=primary_set
        )

    @classmethod
    def buildReplyAll(
        cls,
        last_msg: Optional[dict],
        record: dict,
        entry_extra_cc: Optional[List[str]] = None,
        to_override: Optional[object] = None,
        burst_msgs: Optional[List[dict]] = None,
    ) -> Tuple[str, str]:
        """Compute leak-safe (To, Cc) headers for a threaded reply."""
        return ReplyHeaders.buildReplyAll(
            last_msg,
            record,
            entry_extra_cc=entry_extra_cc,
            to_override=to_override,
            burst_msgs=burst_msgs,
        )

    @classmethod
    def resolveSubjectRefs(
        cls,
        record: dict,
        msgs: Sequence[dict],
        subj_override: Optional[object] = None,
    ) -> Tuple[str, Optional[str], Optional[str]]:
        """Resolve (subject, in_reply_to, references) for active or silent threads."""
        return ReplyHeaders.resolveSubjectRefs(
            record, msgs, subj_override=subj_override
        )

    def validateFullDraft(
        self, draft_file: Path, all_records: List[dict]
    ) -> Dict[str, List[dict]]:
        """Validate project_slug, rfq_key membership, upserts, and OPSEC pre-IMAP."""
        return ReplyHeaders(
            config=self.config, renderer=self.renderer
        ).validateFullDraft(draft_file, all_records)

    def validateDraft(
        self, draft_file: Path, all_records: List[dict]
    ) -> Tuple[List[dict], List[dict]]:
        """Validate draft_file pre-IMAP; return (replies_to_stage, quotes)."""
        return ReplyHeaders(
            config=self.config, renderer=self.renderer
        ).validateDraft(draft_file, all_records)

    def runPreview(
        self,
        records: List[dict],
        limit: Optional[int] = None,
        overwrite: bool = False,
    ) -> None:
        """Render initial outbound RFQ and outreach previews into out_rfqs/."""
        OutboundSender(self.paths, self.store, config=self.config).runPreview(
            records, limit=limit, overwrite=overwrite
        )

    @staticmethod
    def _nonNoiseMsgs(t_st: dict) -> List[dict]:
        """Return chronological thread messages excluding bounces and OOOs."""
        return [
            m
            for m in sorted(
                t_st.get("messages", {}).values(), key=lambda x: x["timestamp"]
            )
            if m.get("direction") not in ("BOUNCE_DSN", "VENDOR_OOO")
        ]

    def _resolveReplyContext(
        self, rec: dict, entry: dict, t_st: dict
    ) -> Tuple[str, str, str, Optional[str], Optional[str], str]:
        """Compute (to_addr, cc_str, subj, irt, refs, target_id) for reply."""
        key = entry["rfq_key"]
        extra_cc = catalog.PackageCatalog.parseEmails(
            entry.get("extra_cc") or entry.get("cc") or []
        )
        msgs = self._nonNoiseMsgs(t_st)
        calls = core.StateStore.loadVendorLogs(
            self.paths.vendorThreadsDir / key
        )
        last_msg = msgs[-1] if msgs else None
        to_addr, cc_str = self.buildReplyAll(
            last_msg,
            rec,
            entry_extra_cc=extra_cc,
            to_override=entry.get("to_override"),
            burst_msgs=self.collectBurst(msgs),
        )
        subj, irt, refs = self.resolveSubjectRefs(
            rec, msgs, subj_override=entry.get("subject_override")
        )
        call_newer = bool(
            calls
            and (not last_msg or calls[-1]["timestamp"] > last_msg["timestamp"])
        )
        target_id = (
            calls[-1]["filename"]
            if call_newer
            else (last_msg["message_id"] if last_msg else f"initial-{key}")
        )
        return to_addr, cc_str, subj, irt, refs, target_id

    def _stageSingleReply(
        self,
        imap: imaplib.IMAP4_SSL,
        entry: dict,
        rec_dict: Dict[str, dict],
        state: dict,
        drafts_idx: List[dict],
        hdrs: ReplyHeaders,
        overwrite: bool,
    ) -> bool:
        """Validate OPSEC and append one threaded reply draft into Gmail Drafts."""
        cfg = self.config
        key = entry["rfq_key"]
        md_reply = entry["reply_markdown"]
        rec = rec_dict[key]
        omit_ref = bool(
            rec.get(
                "omit_ref_footer",
                rec.get("external_thread", False)
                or core.StateStore.isOutreach(rec),
            )
        )
        if not omit_ref and rec["rfq_ref_id"] not in md_reply:
            md_reply = (
                md_reply.rstrip()
                + f"\n{cfg.formatRefFooter(rec['rfq_ref_id'])}\n"
            )

        t_st = core.StateStore.initThreadState(state, rec)
        to_addr, cc_str, subj, irt, refs, target_id = self._resolveReplyContext(
            rec, entry, t_st
        )
        if not overwrite and message.ImapIndexer.hasReplyDraft(
            drafts_idx, rec, target_id, t_st.get("gm_thrids", []), config=cfg
        ):
            print(
                "  ⏭️  SKIP (Unsent reply draft already in [Gmail]/Drafts for "
                f"'{target_id}') : {key}"
            )
            return False

        plain_b = self.renderer.stripMd(md_reply)
        html_b = self.renderer.markdownToHtml(md_reply)
        rec_forbid = tuple(rec.get("forbidden_outbound_substrings") or ())
        cfg.validateOutbound(
            subject=subj,
            plain_body=plain_b,
            html_body=html_b,
            context_label=key,
            override_forbidden=rec_forbid if rec_forbid else None,
        )
        msg = hdrs.buildReplyMime(
            rec, key, to_addr, cc_str, subj, plain_b, html_b,
            target_id=target_id, in_reply_to=irt, refs=refs, tag_kind="reply",
        )
        self.draft_client.stageDraft(msg, imap=imap, slug=f"reply-{key}")
        print(
            f"  ✅ STAGED THREADED REPLY DRAFT -> {key} "
            f"(To: {to_addr} | Cc: {cc_str or 'None'} | Subject: {subj})"
        )
        return True

    def _persistLedgersAndReceipts(
        self,
        draft_file: Path,
        all_records: List[dict],
        state: dict,
        ledger: dict,
        full_payload: Dict[str, List[dict]],
        contact_mgr: catalog.ContactUpserter,
        rec_dict: Dict[str, dict],
        staged_replies: int,
        staged_initials: int,
    ) -> None:
        """Persist quotes, contacts, summaries, state, and print receipts."""
        fmt = self.paths.formatRel
        for q_entry in full_payload["quotes_extracted"]:
            key = q_entry["rfq_key"]
            ledger.setdefault("quotes", {})[key] = q_entry
            print(
                f"  📊 UPDATED QUOTE LEDGER -> {key}: "
                f"{q_entry.get('quoted_price_raw')}"
            )

        facts_list = full_payload["facts_extracted"]
        if facts_list or full_payload["contacts_to_upsert"]:
            c_ledger = contact_mgr.loadLedger()
            if facts_list:
                n_facts = contact_mgr.mergeFacts(c_ledger, facts_list)
                rel_cl = fmt(self.paths.contactsLedgerPath)
                print(
                    f"  🗂️  UPDATED CONTACTS LEDGER ({n_facts}) -> {rel_cl}"
                )
            sum_out = contact_mgr.saveLedger(c_ledger, all_records, state=state)
            print(f"  📋 Updated Contacts Summary -> {fmt(sum_out)}")

        summaries_list = full_payload["thread_summaries"]
        if summaries_list:
            t_sum = self.store.loadSummaries()
            n_sum = status.SummaryStore.mergeSummaries(
                t_sum, summaries_list, state,
                config=self.config, record_map=rec_dict,
            )
            sum_p = self.store.saveSummaries(t_sum)
            print(f"  🧠 UPDATED THREAD SUMMARIES ({n_sum}) -> {fmt(sum_p)}")

        self.store.saveState(state)
        md_out = core.PromptRenderer(
            self.paths, store=self.store, config=self.config
        ).writeQuotesVsBom(ledger, all_records)
        print(
            f"\nStaged Draft Receipt ({staged_replies} reply draft(s), "
            f"{staged_initials} initial outreach draft(s)):"
        )
        print(f"   Draft Source   : {fmt(draft_file)}")
        print(f"   Dispatch State : {fmt(self.paths.stateSavePath)}")
        print(f"   Quotes Ledger  : {fmt(self.paths.quotesLedgerPath)}")
        print(f"   Quotes vs. BOM : {fmt(md_out)}")

    def runDraft(
        self,
        imap: imaplib.IMAP4_SSL,
        all_records: List[dict],
        state: dict,
        ledger: dict,
        draft_file: Path,
        overwrite: bool = False,
    ) -> None:
        """Apply upserts, facts, summaries, and stage validated reply drafts."""
        try:
            full_payload = self.validateFullDraft(draft_file, all_records)
        except (FileNotFoundError, ValueError) as exc:
            sys.exit(f"ERROR: {exc}")

        cfg = self.config
        contact_mgr = catalog.ContactUpserter(self.paths, config=cfg)
        sender = OutboundSender(
            self.paths, self.store, config=cfg, draft_client=self.draft_client
        )
        hdrs = ReplyHeaders(config=cfg, renderer=self.renderer)
        print(f"Draft Input    : {self.paths.formatRel(draft_file)}")
        all_records, staged_initials = sender.stageUpsertedInitials(
            imap, all_records, state,
            full_payload["contacts_to_upsert"],
            full_payload["replies_to_stage"],
            contact_mgr=contact_mgr, overwrite=overwrite,
            renderer=self.renderer,
        )
        drafts_q = OutboundSender.augmentQuery(
            cfg.buildDraftsQuery(), all_records
        )
        drafts_idx = message.ImapIndexer.indexHeaders(
            imap, "[Gmail]/Drafts", drafts_q
        )
        rec_dict = {r["key"]: r for r in all_records}
        staged_replies = 0
        now_iso = datetime.datetime.now().isoformat(timespec="seconds")

        for entry in full_payload["replies_to_stage"]:
            if self._stageSingleReply(
                imap, entry, rec_dict, state, drafts_idx, hdrs, overwrite
            ):
                staged_replies += 1
                state.setdefault("drafted", {})[entry["rfq_key"]] = now_iso

        self._persistLedgersAndReceipts(
            draft_file, all_records, state, ledger, full_payload,
            contact_mgr, rec_dict, staged_replies, staged_initials,
        )

    def exportReplyDrafts(
        self,
        all_records: List[dict],
        state: dict,
        draft_file: Path,
        stage_mode: str = EmailDraftExporter.DEFAULT_STAGE_MODE,
    ) -> Dict[str, Any]:
        """Export validated reply drafts as offline Mode B EMAIL_DRAFT blocks."""
        return EmailDraftExporter(
            self.paths, self.store, renderer=self.renderer, config=self.config
        ).exportReplies(all_records, state, draft_file, stage_mode=stage_mode)

    def nudgeMarkdown(self, record: dict, last_touch_date: str) -> str:
        """Build polite Tier-1 follow-up Markdown body for a stalled thread."""
        cfg = self.config
        greeting = str(
            record.get("greeting") or record.get("vendor_name") or "Team"
        ).strip()
        sender_co = str(
            record.get("sender_company") or cfg.report_title
        ).strip()
        raw_cat = str(
            record.get("category_title")
            or record.get("rfq_id")
            or "our project scope"
        )
        cat_title = re.sub(r"\s*\([^)]{15,}\)", "", raw_cat).strip()
        date_short = str(last_touch_date or "recently").split(" ")[0]

        if core.StateStore.isOutreach(record):
            sig = (
                f"Best regards,\n\n**Wade Holst**\n"
                f"Phone: 415-779-2334\nEmail: {cfg.gmail_user}"
            )
        else:
            sig = (
                f"Best regards,\n\n**Wade Holst, Ph.D.**\n"
                f"President & CEO, {sender_co}\n"
                f"Phone: 415-779-2334\nEmail: {cfg.gmail_user}"
            )
        body = (
            f"Dear {greeting},\n\n"
            "Following up briefly on the budgetary quotation request "
            f"{sender_co} sent on {date_short} regarding {cat_title}.\n\n"
            "Could you confirm whether our request reached the right "
            "estimator on your team (or let me know the best colleague to "
            "route it to), and share whether your group expects to put "
            "together a budgetary estimate?\n\n"
            f"{sig}"
        )
        omit_ref = bool(
            record.get(
                "omit_ref_footer",
                record.get("external_thread", False)
                or core.StateStore.isOutreach(record),
            )
        )
        ref_id = str(record.get("rfq_ref_id") or "").strip()
        if not omit_ref and ref_id and ref_id not in body:
            body = body.rstrip() + f"\n{cfg.formatRefFooter(ref_id)}\n"
        return body

    def _prepareNudgeCandidate(
        self,
        rec: dict,
        state: dict,
        quotes_dict: Dict[str, dict],
        reporter: status.Reporter,
        stalled_days: int,
        eff_now: float,
    ) -> Optional[Dict[str, Any]]:
        """Evaluate stalled thread and prepare OPSEC-checked nudge metadata."""
        if rec.get("external_thread") or core.StateStore.isOutreach(rec):
            return None
        key = rec["key"]
        t_st = core.StateStore.initThreadState(state, rec)
        eff_st = core.StateStore.offlineStatus(state, key, t_st)
        calls = core.StateStore.loadVendorLogs(
            self.paths.vendorThreadsDir / key
        )
        timing = reporter.computeTiming(
            t_st, calls,
            sent_date_str=str((state.get("sent") or {}).get(key) or ""),
            now_ts=eff_now,
        )
        q_scope = reporter.inferScope(
            rec, quotes_dict.get(key), currency=self.config.currency
        )
        urg = reporter.classifyUrgency(
            rec, eff_st, timing, q_scope, stalled_days=stalled_days
        )
        if not urg["is_stalled"]:
            return None

        msgs = self._nonNoiseMsgs(t_st)
        last_msg = msgs[-1] if msgs else None
        to_addr, cc_str = self.buildReplyAll(
            last_msg, rec, burst_msgs=self.collectBurst(msgs)
        )
        subj, irt, refs = self.resolveSubjectRefs(rec, msgs)
        nudge_md = self.nudgeMarkdown(rec, timing["last_touch_date"])
        plain_b = self.renderer.stripMd(nudge_md)
        html_b = self.renderer.markdownToHtml(nudge_md)
        rec_forbid = tuple(rec.get("forbidden_outbound_substrings") or ())
        self.config.validateOutbound(
            subject=subj, plain_body=plain_b, html_body=html_b,
            context_label=key,
            override_forbidden=rec_forbid if rec_forbid else None,
        )
        target_id = (
            f"nudge-{last_msg['message_id']}"
            if (last_msg and last_msg.get("message_id"))
            else f"nudge-{key}"
        )
        re_last = (
            ReplyHeaders.ensureRePrefix(last_msg["subject"]).lower()
            if (last_msg and last_msg.get("subject"))
            else ""
        )
        return {
            "key": key, "t_st": t_st, "timing": timing,
            "to_addr": to_addr, "cc_str": cc_str, "subj": subj,
            "irt": irt, "refs": refs, "plain_b": plain_b, "html_b": html_b,
            "target_id": target_id,
            "forked": bool(re_last and subj.lower() != re_last),
        }

    def _emitOrStageNudge(
        self,
        imap: Optional[imaplib.IMAP4_SSL],
        rec: dict,
        cand: Dict[str, Any],
        drafts_idx: List[dict],
        hdrs: ReplyHeaders,
        overwrite: bool,
        dry_run: bool,
    ) -> Tuple[Optional[Dict[str, Any]], bool]:
        """Preview or stage one prepared nudge candidate into Gmail Drafts."""
        key = cand["key"]
        item_meta = {
            "rfq_key": key,
            "to": cand["to_addr"],
            "cc": cand["cc_str"],
            "subject": cand["subj"],
            "forked_thread": cand["forked"],
            "days_stalled": cand["timing"]["days_since_touch"],
        }
        if dry_run:
            f_note = " [FORKS SHARED THREAD]" if cand["forked"] else ""
            print(
                f"  🧪 [DRY-RUN NUDGE]{f_note} {key} "
                f"(Stalled {cand['timing']['days_since_touch']}d)\n"
                f"      To     : {cand['to_addr']}\n"
                f"      Subject: {cand['subj']}"
            )
            return item_meta, False

        assert imap is not None
        if not overwrite and message.ImapIndexer.hasReplyDraft(
            drafts_idx, rec, cand["target_id"],
            cand["t_st"].get("gm_thrids", []), config=self.config,
        ):
            print(
                "  ⏭️  SKIP (Unsent nudge/reply draft already in "
                f"[Gmail]/Drafts) : {key}"
            )
            return None, True

        msg = hdrs.buildReplyMime(
            rec, key, cand["to_addr"], cand["cc_str"], cand["subj"],
            cand["plain_b"], cand["html_b"], target_id=cand["target_id"],
            in_reply_to=cand["irt"], refs=cand["refs"], tag_kind="nudge",
        )
        self.draft_client.stageDraft(msg, imap=imap, slug=f"nudge-{key}")
        f_note = " [FORKED VENDOR THREAD]" if cand["forked"] else ""
        print(
            f"  ✅ STAGED NUDGE DRAFT{f_note} -> {key} "
            f"(To: {cand['to_addr']} | Subject: {cand['subj']})"
        )
        return item_meta, False

    def runNudge(
        self,
        imap: Optional[imaplib.IMAP4_SSL],
        records: List[dict],
        all_records: List[dict],
        state: dict,
        ledger: dict,
        stalled_days: int = status.Reporter.DEFAULT_STALLED_DAYS,
        limit: Optional[int] = None,
        overwrite: bool = False,
        dry_run: bool = False,
        now_ts: Optional[float] = None,
    ) -> List[Dict[str, Any]]:
        """Stage polite follow-up drafts on stalled threads in Gmail Drafts."""
        cfg = self.config
        reporter = status.Reporter(self.paths, self.store, config=cfg)
        hdrs = ReplyHeaders(config=cfg, renderer=self.renderer)
        eff_now = float(now_ts if now_ts is not None else time.time())
        quotes_dict: Dict[str, dict] = (ledger or {}).get("quotes") or {}

        drafts_idx: List[dict] = []
        if not dry_run:
            if imap is None:
                raise ValueError(
                    "IMAP client is required for live nudge staging."
                )
            drafts_q = OutboundSender.augmentQuery(
                cfg.buildDraftsQuery(), all_records
            )
            drafts_idx = message.ImapIndexer.indexHeaders(
                imap, "[Gmail]/Drafts", drafts_q
            )

        staged_items: List[Dict[str, Any]] = []
        skipped = 0
        for rec in records:
            cand = self._prepareNudgeCandidate(
                rec, state, quotes_dict, reporter, stalled_days, eff_now
            )
            if cand is None:
                continue
            if limit is not None and len(staged_items) >= limit:
                print(
                    f"\n[LIMIT REACHED] Prepared {len(staged_items)} nudge "
                    f"draft(s) (--limit={limit})."
                )
                break
            item_meta, was_skipped = self._emitOrStageNudge(
                imap, rec, cand, drafts_idx, hdrs, overwrite, dry_run
            )
            if was_skipped:
                skipped += 1
            elif item_meta is not None:
                staged_items.append(item_meta)

        mode_lbl = "Dry-Run Previewed" if dry_run else "Staged"
        print(
            f"\nNudge Summary: {mode_lbl} {len(staged_items)} stalled "
            f"follow-up draft(s) (threshold >={stalled_days}d; "
            f"{skipped} already staged)."
        )
        return staged_items

    def exportNudgeDrafts(
        self,
        records: List[dict],
        state: dict,
        ledger: dict,
        stalled_days: int = status.Reporter.DEFAULT_STALLED_DAYS,
        limit: Optional[int] = None,
        now_ts: Optional[float] = None,
        stage_mode: str = EmailDraftExporter.DEFAULT_STAGE_MODE,
    ) -> Dict[str, Any]:
        """Export stalled follow-up nudges as offline Mode B EMAIL_DRAFT blocks."""
        return EmailDraftExporter(
            self.paths, self.store, renderer=self.renderer, config=self.config
        ).exportNudges(
            records,
            state,
            ledger,
            nudge_md_fn=self.nudgeMarkdown,
            stalled_days=stalled_days,
            limit=limit,
            now_ts=now_ts,
            stage_mode=stage_mode,
        )

    def runStage(
        self,
        imap: imaplib.IMAP4_SSL,
        records: List[dict],
        all_records: List[dict],
        state: dict,
        limit: Optional[int] = None,
        self_test: bool = False,
        force_new_recipients: bool = False,
        force_restage: bool = False,
    ) -> None:
        """Stage cold initial RFQ and outreach drafts into [Gmail]/Drafts."""
        OutboundSender(
            self.paths, self.store, config=self.config,
            draft_client=self.draft_client,
        ).runStage(
            imap, records, all_records, state, limit=limit,
            self_test=self_test, force_new_recipients=force_new_recipients,
            force_restage=force_restage,
        )

    def runSend(
        self,
        imap: imaplib.IMAP4_SSL,
        smtp_host: str,
        smtp_port: int,
        app_pw: str,
        ssl_ctx: ssl.SSLContext,
        records: List[dict],
        all_records: List[dict],
        state: dict,
        limit: Optional[int] = None,
        self_test: bool = False,
        force_new_recipients: bool = False,
    ) -> None:
        """Transmit unsent initial/replacement RFQs via SMTP after TTY lock."""
        OutboundSender(self.paths, self.store, config=self.config).runSend(
            imap, smtp_host, smtp_port, app_pw, ssl_ctx, records, all_records,
            state, limit=limit, self_test=self_test,
            force_new_recipients=force_new_recipients,
        )
