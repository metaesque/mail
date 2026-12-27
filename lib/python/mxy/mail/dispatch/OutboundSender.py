"""Initial RFQ previewer, cold Gmail Drafts stager, and TTY-locked SMTP sender."""

import datetime
import imaplib
import smtplib
import ssl
import sys
import time
from typing import Callable, List, Optional, Sequence, Set, Tuple

from mxy.mail import catalog  # ContactUpserter, PackageCatalog
from mxy.mail import core  # Paths, ProjectConfig, StateStore
from mxy.mail import message  # HtmlRenderer, ImapIndexer

from .DraftClient import DraftClient


class OutboundSender:
    """Renders previews, stages cold initial drafts, and transmits SMTP RFQs."""

    def __init__(
        self,
        paths: core.Paths,
        store: core.StateStore,
        config: Optional[core.ProjectConfig] = None,
        sleep_fn: Optional[Callable[[float], None]] = None,
        draft_client: Optional[DraftClient] = None,
    ) -> None:
        """Bind workspace paths, state store, config, sleep, and client."""
        self.paths = paths
        self.store = store
        self.config = (
            config
            or getattr(store, "config", None)
            or core.ProjectConfig.load(
                paths.configPath, domain_project=paths.domain_project
            )
        )
        self._sleep_fn = sleep_fn
        self.draft_client = draft_client or DraftClient()

    def _sleep(self, seconds: float) -> None:
        """Pause between IMAP/SMTP dispatches via injected or stdlib sleep."""
        fn = self._sleep_fn if self._sleep_fn is not None else time.sleep
        fn(seconds)

    @staticmethod
    def augmentQuery(base_query: str, records: Sequence[dict]) -> str:
        """Append outreach recipient To terms onto base Gmail X-GM-RAW query."""
        extra_addrs: List[str] = []
        for rec in records:
            if core.StateStore.isOutreach(rec):
                for addr in rec.get("configured_emails") or []:
                    if (
                        addr
                        and addr not in extra_addrs
                        and len(extra_addrs) < 40
                    ):
                        extra_addrs.append(addr)
        if not extra_addrs:
            return base_query
        to_clause = " OR ".join(f"to:{addr}" for addr in extra_addrs)
        return f"({base_query}) OR ({to_clause})"

    @staticmethod
    def _skipNonStageable(
        idx: int, rec: dict, long_outreach: bool = False
    ) -> bool:
        """Print skip receipt and return True when record has no cold outbound."""
        if core.StateStore.isOutreach(rec) and not rec.get(
            "has_initial_outreach"
        ):
            noun = "Outreach contact" if long_outreach else "Outreach"
            print(
                f"  [{idx:02d}] 🔗 SKIP ({noun} without initial_markdown) : "
                f"{rec['key']}"
            )
            return True
        if rec.get("external_thread"):
            print(
                f"  [{idx:02d}] 🔗 SKIP (External organic thread) : "
                f"{rec['key']}"
            )
            return True
        return False

    def runPreview(
        self,
        records: List[dict],
        limit: Optional[int] = None,
        overwrite: bool = False,
    ) -> None:
        """Render initial outbound RFQ and outreach previews into out_rfqs/."""
        out_dir = self.paths.outRfqsDir
        fmt = self.paths.formatRel
        print(f"RFQ Domain Dir : {fmt(self.paths.domain_rfq_dir)}")
        print(f"Preview Dir    : {fmt(out_dir)}")
        created, skipped, ext_skipped = 0, 0, 0

        for idx, rec in enumerate(records, 1):
            if self._skipNonStageable(idx, rec):
                ext_skipped += 1
                continue
            if not rec["configured_emails"]:
                print(
                    f"  [{idx:02d}] SKIP (Phone/portal intake only) : "
                    f"{rec['key']}"
                )
                continue
            if (
                limit is not None
                and not overwrite
                and (created + skipped) >= limit
            ):
                print(
                    f"\n[LIMIT REACHED] {created + skipped} preview pair(s) "
                    f"ready (--limit={limit})."
                )
                break
            if limit is not None and overwrite and created >= limit:
                print(
                    f"\n[LIMIT REACHED] Overwrote {created} preview pair(s) "
                    f"(--limit={limit})."
                )
                break

            if catalog.PackageCatalog.writePreviews(
                out_dir, rec, overwrite=overwrite
            ):
                created += 1
                rel_txt = fmt(out_dir / f"{rec['key']}.txt")
                rel_html = fmt(out_dir / f"{rec['key']}.html")
                print(
                    f"  [{idx:02d}] CREATED PREVIEW ({created}) : "
                    f"{rec['key']} -> {rel_txt}, {rel_html}"
                )
            else:
                skipped += 1
                print(
                    f"  [{idx:02d}] SKIP (Already in {fmt(out_dir)}) : "
                    f"{rec['key']}"
                )

        print(
            f"\nPreview Summary ({fmt(out_dir)}): {created} written, "
            f"{skipped} untouched, {ext_skipped} external/outreach skipped."
        )
        print(f"  Output: {fmt(out_dir)}")

    def _applyContactUpserts(
        self,
        all_records: List[dict],
        contacts_to_upsert: List[dict],
        contact_mgr: catalog.ContactUpserter,
        renderer: Optional[message.HtmlRenderer],
    ) -> Tuple[List[dict], List[str]]:
        """Apply contact shard upserts and collect keys with initial outreach."""
        init_keys: List[str] = []
        if not contacts_to_upsert:
            return all_records, init_keys

        cfg = self.config
        fmt = self.paths.formatRel
        results = contact_mgr.applyUpserts(contacts_to_upsert)
        for res_item, raw_item in zip(results, contacts_to_upsert):
            rel_shard = fmt(res_item["shard_path"])
            print(
                f"  📇 UPSERTED CONTACT ({res_item['action'].upper()}) -> "
                f"{res_item['key']} [{res_item['primary_category']}] "
                f"({rel_shard})"
            )
            init_md = (
                raw_item.get("initial_markdown")
                or raw_item.get("initial_body")
                or ""
            )
            if (
                str(raw_item.get("initial_subject") or "").strip()
                and str(init_md).strip()
            ):
                init_keys.append(res_item["key"])

        active_renderer = renderer or message.HtmlRenderer(
            sender_email=cfg.gmail_user,
            signature_exact_matches=cfg.signature_exact_matches,
            signature_prefix_matches=cfg.signature_prefix_matches,
            ref_labels=(cfg.ref_label, "RFQ Reference", "Reference"),
        )
        cat = catalog.PackageCatalog(renderer=active_renderer, config=cfg)
        vendors = [r for r in all_records if not core.StateStore.isOutreach(r)]
        rebuilt = vendors + cat.buildContacts(
            self.paths.contactsDir, existing_keys=[r["key"] for r in vendors]
        )
        return rebuilt, init_keys

    def stageUpsertedInitials(
        self,
        imap: imaplib.IMAP4_SSL,
        all_records: List[dict],
        state: dict,
        contacts_to_upsert: List[dict],
        replies_list: List[dict],
        contact_mgr: Optional[catalog.ContactUpserter] = None,
        overwrite: bool = False,
        renderer: Optional[message.HtmlRenderer] = None,
    ) -> Tuple[List[dict], int]:
        """Upsert contacts and stage any new initial outreach drafts in Gmail."""
        cfg = self.config
        mgr = contact_mgr or catalog.ContactUpserter(self.paths, config=cfg)
        all_records, init_keys = self._applyContactUpserts(
            all_records, contacts_to_upsert, mgr, renderer
        )
        if not init_keys:
            return all_records, 0

        pkg = catalog.PackageCatalog
        idx_cls = message.ImapIndexer
        sent_q = self.augmentQuery(cfg.buildSentQuery(), all_records)
        drafts_q = self.augmentQuery(cfg.buildDraftsQuery(), all_records)
        sent_idx = idx_cls.indexHeaders(imap, "[Gmail]/Sent Mail", sent_q)
        drafts_idx = idx_cls.indexHeaders(imap, "[Gmail]/Drafts", drafts_q)
        rec_dict = {r["key"]: r for r in all_records}
        reply_keys = {e["rfq_key"] for e in replies_list}
        now_iso = datetime.datetime.now().isoformat(timespec="seconds")
        save_st = getattr(self.store, "saveState", None) or getattr(
            self.store, "save_local_state"
        )
        staged = 0

        for init_key in init_keys:
            if init_key in reply_keys or init_key not in rec_dict:
                continue
            r_init = rec_dict[init_key]
            if not r_init.get("configured_emails") or not r_init.get(
                "has_initial_outreach"
            ):
                continue
            t_init = core.StateStore.initThreadState(state, r_init)
            sent_hits = idx_cls.matchVendor(
                sent_idx, r_init, all_records=all_records, config=cfg
            )
            if core.StateStore.isThreadActive(t_init) or sent_hits:
                continue
            draft_hits = (
                []
                if overwrite
                else idx_cls.matchVendor(
                    drafts_idx, r_init, all_records=all_records, config=cfg
                )
            )
            drafted_addrs = {a for e in draft_hits for a in e["to_addrs"]}
            targets = [
                a
                for a in r_init["configured_emails"]
                if a not in drafted_addrs and a not in r_init["bad_emails"]
            ]
            if not targets:
                continue
            pkg.writePreviews(self.paths.outRfqsDir, r_init, overwrite=True)
            init_mime = pkg.createMime(r_init, targets, config=cfg)
            self.draft_client.stageDraft(
                init_mime, imap=imap, slug=f"initial-{init_key}"
            )
            state.setdefault("drafted", {})[init_key] = now_iso
            save_st(state)
            staged += 1
            rel_prev = self.paths.formatRel(
                self.paths.outRfqsDir / f"{init_key}.txt"
            )
            print(
                f"  ✅ STAGED INITIAL OUTREACH DRAFT -> {init_key} "
                f"(To: {', '.join(targets)} | Preview: {rel_prev})"
            )
        return all_records, staged

    def _resolveStageTargets(
        self,
        idx: int,
        rec: dict,
        t_st: dict,
        sent_idx: List[dict],
        drafts_idx: List[dict],
        all_records: List[dict],
        self_test: bool,
        force_new_recipients: bool,
        force_restage: bool,
    ) -> Optional[List[str]]:
        """Return target email list for initial staging, or None if skipped."""
        if self_test:
            return list(rec["configured_emails"])
        cfg = self.config
        matched_sent = message.ImapIndexer.matchVendor(
            sent_idx, rec, all_records=all_records, config=cfg
        )
        if not force_new_recipients and (
            core.StateStore.isThreadActive(t_st) or matched_sent
        ):
            print(
                f"  [{idx:02d}] ⏭️  SKIP (Thread already active/reached) : "
                f"{rec['key']}"
            )
            return None

        already_sent = (
            {a for e in matched_sent for a in e["to_addrs"]}
            | set(t_st.get("attempted_emails", []))
            | set(t_st.get("delivered_emails", []))
        )
        already_drafted: Set[str] = (
            set()
            if force_restage
            else {
                a
                for e in message.ImapIndexer.matchVendor(
                    drafts_idx, rec, all_records=all_records, config=cfg
                )
                for a in e["to_addrs"]
            }
        )
        targets = [
            a
            for a in rec["configured_emails"]
            if a not in already_sent
            and a not in already_drafted
            and a not in rec["bad_emails"]
        ]
        if not targets:
            print(
                f"  [{idx:02d}] ⏭️  SKIP (All recipients already sent/staged) : "
                f"{rec['key']}"
            )
            return None
        return targets

    def _appendInitialStageDraft(
        self,
        imap: imaplib.IMAP4_SSL,
        idx: int,
        created: int,
        rec: dict,
        targets: List[str],
        state: dict,
        now_iso: str,
        self_test: bool,
    ) -> None:
        """Write preview pair, append cold initial draft via client, and log."""
        pkg = catalog.PackageCatalog
        out_dir = self.paths.outRfqsDir
        pkg.writePreviews(out_dir, rec, overwrite=True)
        mime_msg = pkg.createMime(rec, targets, config=self.config)
        self.draft_client.stageDraft(
            mime_msg, imap=imap, slug=f"initial-{rec['key']}"
        )
        if not self_test:
            save_st = getattr(self.store, "saveState", None) or getattr(
                self.store, "save_local_state"
            )
            state["drafted"][rec["key"]] = now_iso
            save_st(state)
        kind = "OUTREACH" if core.StateStore.isOutreach(rec) else "RFQ"
        rel_prev = self.paths.formatRel(out_dir / f"{rec['key']}.txt")
        print(
            f"  [{idx:02d}] STAGED INITIAL {kind} ({created}) : "
            f"{rec['key']} -> {', '.join(targets)} (Preview: {rel_prev})"
        )
        self._sleep(0.3)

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
        cfg = self.config
        sent_q = self.augmentQuery(cfg.buildSentQuery(), records)
        drafts_q = self.augmentQuery(cfg.buildDraftsQuery(), records)
        sent_idx = message.ImapIndexer.indexHeaders(
            imap, "[Gmail]/Sent Mail", sent_q
        )
        drafts_idx = message.ImapIndexer.indexHeaders(
            imap, "[Gmail]/Drafts", drafts_q
        )
        now_iso = datetime.datetime.now().isoformat(timespec="seconds")
        created, skipped, ext_skipped = 0, 0, 0

        for idx, rec in enumerate(records, 1):
            if self._skipNonStageable(idx, rec):
                ext_skipped += 1
                continue
            if not rec["configured_emails"]:
                print(
                    f"  [{idx:02d}] 📞 SKIP (Phone/portal intake only) : "
                    f"{rec['key']}"
                )
                continue
            if limit is not None and (created + skipped) >= limit:
                print(f"\n[LIMIT REACHED] Processed {limit} item(s).")
                break

            t_st = core.StateStore.initThreadState(state, rec)
            targets = self._resolveStageTargets(
                idx,
                rec,
                t_st,
                sent_idx,
                drafts_idx,
                all_records,
                self_test,
                force_new_recipients,
                force_restage,
            )
            if targets is None:
                skipped += 1
                continue
            created += 1
            self._appendInitialStageDraft(
                imap, idx, created, rec, targets, state, now_iso, self_test
            )

        refresh_fn = getattr(
            self.store, "refreshContactsSummary", None
        ) or getattr(self.store, "maybe_refresh_contacts_summary")
        refresh_fn(all_records, state=state)
        rel_state = self.paths.formatRel(self.paths.stateSavePath)
        print(
            f"\nStage Summary ({rel_state}): Staged {created} new initial "
            f"draft(s); skipped {skipped} "
            f"({ext_skipped} external/outreach skipped)."
        )

    def _buildSendPlan(
        self,
        records: List[dict],
        all_records: List[dict],
        state: dict,
        sent_idx: List[dict],
        now_iso: str,
        limit: Optional[int],
        self_test: bool,
        force_new_recipients: bool,
    ) -> Tuple[List[tuple], int, int]:
        """Compile list of unsent initial/replacement MIME messages for SMTP."""
        cfg = self.config
        save_st = getattr(self.store, "saveState", None) or getattr(
            self.store, "save_local_state"
        )
        plan: List[tuple] = []
        skipped, ext_skipped = 0, 0

        for idx, rec in enumerate(records, 1):
            if self._skipNonStageable(idx, rec, long_outreach=True):
                ext_skipped += 1
                continue
            if not rec["configured_emails"]:
                print(
                    f"  [{idx:02d}] 📞 SKIP (Phone/portal intake only) : "
                    f"{rec['key']}"
                )
                continue
            if limit is not None and (len(plan) + skipped) >= limit:
                print(f"\n[LIMIT REACHED] Evaluated {limit} item(s).")
                break

            t_st = core.StateStore.initThreadState(state, rec)
            targets = list(rec["configured_emails"])
            if not self_test:
                matched_sent = message.ImapIndexer.matchVendor(
                    sent_idx, rec, all_records=all_records, config=cfg
                )
                if not force_new_recipients and (
                    core.StateStore.isThreadActive(t_st) or matched_sent
                ):
                    state["sent"].setdefault(rec["key"], now_iso)
                    save_st(state)
                    skipped += 1
                    print(
                        f"  [{idx:02d}] ⏭️  SKIP (Thread already active/reached)"
                        f" : {rec['key']}"
                    )
                    continue

                already_sent = (
                    {a for e in matched_sent for a in e["to_addrs"]}
                    | set(t_st.get("attempted_emails", []))
                    | set(t_st.get("delivered_emails", []))
                )
                targets = [
                    a
                    for a in rec["configured_emails"]
                    if a not in already_sent and a not in rec["bad_emails"]
                ]
                if not targets:
                    state["sent"][rec["key"]] = now_iso
                    save_st(state)
                    skipped += 1
                    print(
                        f"  [{idx:02d}] ⏭️  SKIP (All active recipients already"
                        f" sent) : {rec['key']}"
                    )
                    continue

            mime_msg = catalog.PackageCatalog.createMime(
                rec, targets, config=cfg
            )
            plan.append((idx, rec, targets, mime_msg))
        return plan, skipped, ext_skipped

    def _confirmSmtpQueue(self, send_plan: Sequence[tuple]) -> bool:
        """Print SMTP dispatch queue and enforce TTY SEND PROJECT lock."""
        cfg = self.config
        tk = "\x60"
        expected = f"SEND {cfg.project_slug.upper()}"
        print("\n" + "=" * 88)
        print(
            f"🔒 LIVE SMTP DISPATCH QUEUE ({len(send_plan)} EMAIL(S) STAGED "
            "FOR TRANSMISSION):"
        )
        print("-" * 88)
        print(f"  Project     : {cfg.project_slug} ({cfg.report_title})")
        print(f"  From        : {cfg.sender_display}")
        print(f"  Default Cc  : {cfg.gmail_cc or 'None'}")
        print(f"  Gmail Label : {cfg.gmail_label}")
        print("=" * 88)
        for q_idx, (_, rec, targets, mime_msg) in enumerate(send_plan, 1):
            print(f"  {q_idx:02d}. {rec['key']}")
            print(
                f"      From   : {mime_msg.get('From', cfg.sender_display)}"
            )
            print(f"      To     : {', '.join(targets)}")
            print(f"      Cc     : {mime_msg.get('Cc', 'None')}")
            print(f"      Subject: {mime_msg['Subject']}")
        print("=" * 88)

        if not sys.stdin.isatty():
            sys.exit(
                f"\n🛑 REFUSED: {tk}send{tk} requires an interactive terminal "
                f"confirmation ('{expected}')."
            )
        confirm = input(
            f"\n⚠️  Type '{expected}' (exact caps) to transmit "
            f"{len(send_plan)} live email(s), or Enter to abort: "
        ).strip()
        if confirm != expected:
            print(
                f"🛑 Aborted (expected '{expected}'). Zero live emails "
                f"transmitted (use {tk}rfq {cfg.project_slug} stage{tk} "
                "for Gmail Drafts)."
            )
            return False
        return True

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
        cfg = self.config
        pkg = catalog.PackageCatalog
        sent_q = self.augmentQuery(cfg.buildSentQuery(), records)
        sent_idx = message.ImapIndexer.indexHeaders(
            imap, "[Gmail]/Sent Mail", sent_q
        )
        now_iso = datetime.datetime.now().isoformat(timespec="seconds")
        send_plan, skipped, ext_skipped = self._buildSendPlan(
            records,
            all_records,
            state,
            sent_idx,
            now_iso,
            limit,
            self_test,
            force_new_recipients,
        )
        if not send_plan:
            print(
                f"\nSend Summary: 0 new emails queued ({skipped} already sent, "
                f"{ext_skipped} external/outreach skipped). "
                "Zero SMTP connections opened."
            )
            return
        if not self._confirmSmtpQueue(send_plan):
            return

        save_st = getattr(self.store, "saveState", None) or getattr(
            self.store, "save_local_state"
        )
        sent_count = 0
        with smtplib.SMTP_SSL(
            smtp_host, smtp_port, context=ssl_ctx, timeout=30
        ) as smtp:
            smtp.login(cfg.gmail_user, app_pw)
            for orig_idx, rec, targets, mime_msg in send_plan:
                pkg.writePreviews(self.paths.outRfqsDir, rec, overwrite=True)
                rcpts = list(
                    dict.fromkeys(
                        targets + pkg.parseEmails(mime_msg.get("Cc", ""))
                    )
                )
                smtp.sendmail(
                    cfg.gmail_user, rcpts, pkg.serializeMime(mime_msg)
                )
                sent_count += 1
                if not self_test:
                    state["sent"][rec["key"]] = now_iso
                    save_st(state)
                print(
                    f"  [{orig_idx:02d}] SENT "
                    f"({sent_count}/{len(send_plan)}) : "
                    f"{rec['key']} -> {', '.join(targets)}"
                )
                if sent_count < len(send_plan):
                    self._sleep(3.5)
        print(
            f"\nSend Summary: Sent {sent_count} new email(s); "
            f"skipped {skipped}."
        )
