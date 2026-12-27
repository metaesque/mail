"""Four-pass incremental Gmail IMAP thread synchronizer and prompt builder."""

import datetime
import imaplib
from pathlib import Path
import re
import shutil
import time
from typing import Any, Dict, List, Optional, Set, Tuple

from mxy.mail import catalog  # PackageCatalog
from mxy.mail import core  # Paths, ProjectConfig, PromptRenderer, StateStore, Watchlist

from .DocExtractor import DocExtractor
from .ImapIndexer import ImapIndexer
from .MailParser import MailParser
from .SidecarWriter import SidecarWriter
from .SyncProgress import SyncProgress
from .TranscriptCompiler import TranscriptCompiler
from .VendorMatcher import VendorMatcher

"""Four-pass incremental Gmail IMAP thread synchronizer and prompt builder."""

"""Four-pass incremental Gmail IMAP thread synchronizer and prompt builder."""

import datetime
import imaplib
from pathlib import Path
import re
import shutil
import subprocess
import time
from typing import Any, Dict, List, Optional, Set, Tuple

from mxy.mail import catalog  # PackageCatalog
from mxy.mail import core  # Paths, ProjectConfig, PromptRenderer, StateStore

from .DocExtractor import DocExtractor
from .ImapIndexer import ImapIndexer
from .MailParser import MailParser
from .SidecarWriter import SidecarWriter
from .TranscriptCompiler import TranscriptCompiler


class ThreadSyncer:
    """Synchronizes Gmail threads, bounce DSNs, and attachments per project."""

    _BOUNCE_QUERY = (
        '(from:mailer-daemon OR from:postmaster '
        'OR subject:"Delivery Status Notification" '
        'OR subject:Undeliverable OR subject:"Mail delivery failed" '
        'OR subject:"Message blocked")'
    )

    def __init__(
        self,
        paths: core.Paths,
        store: core.StateStore,
        parser: Optional[MailParser] = None,
        extractor: Optional[DocExtractor] = None,
        config: Optional[core.ProjectConfig] = None,
        progress: Optional[SyncProgress] = None,
        watchlist: Optional[core.Watchlist] = None,
    ) -> None:
        """Bind workspace paths, state store, mail parser, OCR, and watchlist."""
        self.paths = paths
        self.store = store
        self.config = (
            config
            or getattr(store, "config", None)
            or core.ProjectConfig.load(
                paths.configPath, domain_project=paths.domain_project
            )
        )
        self.extractor = extractor or DocExtractor()
        self.parser = parser or MailParser(self.extractor, config=self.config)
        self.sidecars = SidecarWriter(paths=paths)
        self.compiler = TranscriptCompiler(
            paths, config=self.config, sidecar_writer=self.sidecars
        )
        self.renderer = core.PromptRenderer(
            paths, store=self.store, config=self.config
        )
        self.progress = progress or SyncProgress(paths, self.config)
        self.watchlist = watchlist or core.Watchlist(paths, config=self.config)

    def _emitSyncReceipts(
        self,
        actionable: List[tuple],
        scanned_alerts: List[str],
        elapsed: float,
        copy_clipboard: bool,
    ) -> None:
        """Delegate workspace-relative sync Output receipts to SyncProgress."""
        self.progress.emitReceipts(
            actionable, scanned_alerts, elapsed=elapsed, copy_clipboard=copy_clipboard
        )

    def _pass1And2Index(
        self,
        imap: imaplib.IMAP4_SSL,
        records: List[dict],
        state: dict,
        uid_cache: dict,
        reocr_pdfs: bool,
        newer_than_days: int,
    ) -> Dict[str, Any]:
        """Execute Passes 1 and 2 indexing Sent, Drafts, labels, and domains."""
        cfg = self.config
        idxr = ImapIndexer
        wl_rules = self.watchlist.loadMerged()
        idxr.ensureLabel(imap, cfg.gmail_label)
        print("\n[1/4] Bulk-indexing [Gmail]/Sent Mail & [Gmail]/Drafts headers...")
        sent_idx = idxr.indexHeaders(imap, "[Gmail]/Sent Mail", cfg.buildSentQuery())
        drafts_idx = idxr.indexHeaders(imap, "[Gmail]/Drafts", cfg.buildDraftsQuery())

        all_box = "[Gmail]/All Mail"
        ok_all, cur_uv = idxr.selectMailbox(imap, all_box, readonly=True)
        if not ok_all:
            all_box = "INBOX"
            _, cur_uv = idxr.selectMailbox(imap, all_box, readonly=True)
        if cur_uv and uid_cache.get("all_mail_uidvalidity") not in (None, cur_uv):
            print("  ⚠️ IMAP UIDVALIDITY changed; resetting All Mail UID cache.")
            uid_cache["uids"] = {}
            state["labeled_all_mail_uids"] = []
        if cur_uv:
            uid_cache["all_mail_uidvalidity"] = cur_uv
            state["all_mail_uidvalidity"] = cur_uv

        up_pdfs = self.extractor.upgradePdfs(uid_cache, self.paths, force_reocr=reocr_pdfs)
        up_inline = self.parser.refreshInline(uid_cache)
        if up_pdfs or up_inline:
            self.store.saveUidCache(uid_cache)
            if up_pdfs:
                print(f"  🔎 Re-inspected / extracted {up_pdfs} cached PDF/DOCX/PPTX attachment(s).")
            if up_inline:
                print(f"  🔎 Restored inline-annotated quoted blocks on {up_inline} cached email(s).")

        print(f"[2/4] Sweeping '{cfg.gmail_label}' label, bounce DSNs & active vendor domains...")
        labeled_idx = idxr.indexHeaders(imap, all_box, f"label:{cfg.gmail_label}")
        d_clause = f" newer_than:{int(newer_than_days)}d" if newer_than_days and newer_than_days > 0 else ""
        bounce_idx = idxr.indexHeaders(imap, all_box, self._BOUNCE_QUERY + d_clause)
        sweep_idx = idxr.sweepDomains(
            imap, all_box, records, newer_than_days=newer_than_days,
            config=cfg, watchlist=self.watchlist, wl_rules=wl_rules,
        )
        uid_labels: Dict[str, List[str]] = {}
        for item in labeled_idx + bounce_idx + sweep_idx:
            if item.get("uid") and item.get("labels"):
                uid_labels[item["uid"].decode("ascii")] = list(item["labels"])
        return {
            "all_box": all_box, "sent_idx": sent_idx, "drafts_idx": drafts_idx,
            "labeled_idx": labeled_idx, "bounce_idx": bounce_idx,
            "sweep_idx": sweep_idx, "wl_rules": wl_rules, "uid_labels": uid_labels,
        }

    def _pass3Candidates(
        self,
        imap: imaplib.IMAP4_SSL,
        records: List[dict],
        all_records: List[dict],
        state: dict,
        idx_ctx: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Resolve per-record X-GM-THRID memberships and candidate UID lists."""
        cfg, idxr, all_box = self.config, ImapIndexer, idx_ctx["all_box"]
        wl_rules = idx_ctx.get("wl_rules") or []
        global_uids = {e["uid"] for e in (idx_ctx["labeled_idx"] + idx_ctx["bounce_idx"]) if e.get("uid")}
        global_uids |= idxr.collectWatchUids(idx_ctx["sweep_idx"], self.watchlist, wl_rules)
        print(f"[3/4] Resolving conversation threads across {len(records)} configured entries...")
        cand_by_key: Dict[str, List[bytes]] = {}
        needed_uids: Set[bytes] = set(global_uids)
        thrid_cache: Dict[str, List[bytes]] = {}
        extra_pool = idx_ctx["labeled_idx"] + idx_ctx["sweep_idx"]

        for rec in records:
            t_state = core.StateStore.initThreadState(state, rec)
            gm_thrids = list(t_state["gm_thrids"])
            c_uids: Set[bytes] = set()
            if rec.get("external_thread", False):
                ext_uids = idxr.findExternalUids(imap, all_box, rec)
                if ext_uids:
                    c_uids.update(ext_uids)
                    for tid in idxr.threadIdsForUids(imap, ext_uids, mailbox=all_box):
                        if tid not in gm_thrids:
                            gm_thrids.append(tid)
            else:
                for entry in idxr.matchVendor(idx_ctx["sent_idx"], rec, all_records=all_records, config=cfg):
                    if entry["thrid"] and entry["thrid"] not in gm_thrids:
                        gm_thrids.append(entry["thrid"])

            for extra in extra_pool:
                if idxr.entryMatches(
                    extra, rec, config=cfg, watchlist=self.watchlist,
                    wl_rules=wl_rules, include_unscoped=False,
                ):
                    if extra["uid"]:
                        c_uids.add(extra["uid"])
                    if extra["thrid"] and extra["thrid"] not in gm_thrids:
                        gm_thrids.append(extra["thrid"])

            t_state["gm_thrids"] = gm_thrids
            imap.select(f'"{all_box}"', readonly=True)
            for tid in gm_thrids:
                if tid not in thrid_cache:
                    typ_t, data_t = imap.uid("SEARCH", None, "X-GM-THRID", tid)
                    thrid_cache[tid] = data_t[0].split() if (typ_t == "OK" and data_t and data_t[0]) else []
                c_uids.update(thrid_cache[tid])

            c_uids.update(global_uids)
            sorted_u = sorted(c_uids, key=lambda x: int(x) if x.isdigit() else 0)
            cand_by_key[rec["key"]] = sorted_u
            needed_uids.update(sorted_u)
        return {
            "cand_by_key": cand_by_key, "needed_uids": needed_uids,
            "thrid_cache": thrid_cache, "global_uids": global_uids,
        }

    def _downloadMissingUids(
        self,
        imap: imaplib.IMAP4_SSL,
        all_box: str,
        uid_cache: dict,
        needed_uids: Set[bytes],
        global_uids: Set[bytes],
    ) -> Dict[str, dict]:
        """Download uncached or upgraded RFC822 UIDs with ProgressTable output."""
        uid_dict: Dict[str, dict] = uid_cache.setdefault("uids", {})
        stale_dsn = {
            u for u in global_uids
            if u.decode("ascii") in uid_dict
            and uid_dict[u.decode("ascii")].get("direction") == "BOUNCE_DSN"
            and not uid_dict[u.decode("ascii")].get("bounced_emails")
            and not uid_dict[u.decode("ascii")].get("cc_bounced")
        }
        missing = sorted(
            [u for u in needed_uids if (u.decode("ascii") not in uid_dict or u in stale_dsn)],
            key=lambda x: int(x) if x.isdigit() else 0,
        )
        print(
            f"[4/4] Cached messages: {len(needed_uids) - len(missing)} | "
            f"New/upgraded messages to download: {len(missing)}"
        )
        if not missing:
            return uid_dict
        imap.select(f'"{all_box}"', readonly=True)
        dl_tbl = self.progress.startDownloadTable(len(missing))
        for idx, uid in enumerate(missing, 1):
            uid_s = uid.decode("ascii")
            typ_f, msg_data = imap.uid("FETCH", uid, "(RFC822)")
            dl_state = "empty"
            if typ_f == "OK" and msg_data:
                raw_b = next(
                    (it[1] for it in msg_data if isinstance(it, tuple) and len(it) >= 2),
                    None,
                )
                if isinstance(raw_b, (bytes, bytearray)):
                    uid_dict[uid_s] = self.parser.parseEmailBytes(
                        bytes(raw_b), self.paths.sharedAttsDir / uid_s
                    )
                    dl_state = str(uid_dict[uid_s].get("direction") or "parsed")
            dl_tbl.step(uid=uid_s, state=dl_state)
            if idx % 5 == 0:
                self.store.saveUidCache(uid_cache)
        self.store.saveUidCache(uid_cache)
        return uid_dict

    def _pass4DownloadAndAudit(
        self,
        imap: imaplib.IMAP4_SSL,
        all_box: str,
        uid_cache: dict,
        cand_ctx: Dict[str, Any],
    ) -> Tuple[List[str], Dict[str, str], Dict[str, Set[str]]]:
        """Fetch missing RFC822 UIDs, audit CC bounces/OOOs, and map owners."""
        needed_uids: Set[bytes] = cand_ctx["needed_uids"]
        uid_dict = self._downloadMissingUids(
            imap, all_box, uid_cache, needed_uids, cand_ctx["global_uids"]
        )
        cfg, pkg_cat = self.config, catalog.PackageCatalog
        policy = cfg.identityPolicy
        self_set = cfg.selfAddresses() | set(policy.allAddresses())
        cc_addrs = set(pkg_cat.parseEmails(cfg.gmail_cc))
        cc_reasons: List[str] = []
        ooo_toks = ("out of the office", "out of office", "in observance of", "when i return")
        for u_s in (u.decode("ascii") for u in needed_uids):
            cm = uid_dict.get(u_s)
            if not cm:
                continue
            if cm.get("direction") != "BOUNCE_DSN" and policy.isFirstPartySender(cm):
                cm["direction"] = "WADE_OUTBOUND"
            if cm.get("direction") == "BOUNCE_DSN":
                m_proj = str(cm.get("x_wmc_project") or "").strip().lower()
                if (not m_proj or m_proj == cfg.project_slug.lower()) and (
                    cm.get("cc_bounced") or (cc_addrs & set(cm.get("bounced_emails", [])))
                ):
                    cc_reasons.append(cm.get("bounce_reason", "Bounce detected on CC group"))
            elif cm.get("direction") == "VENDOR_INBOUND" and not cm.get("attachments"):
                s_low = str(cm.get("subject", "")).lower()
                b_low = str(cm.get("delta_body", "")).lower()
                if s_low.startswith(("automatic reply:", "auto-reply:", "out of office:")) and any(
                    ph in b_low for ph in ooo_toks
                ):
                    s_set = set(pkg_cat.parseEmails(cm.get("from", "")))
                    b_set = set(policy.filterExternalAddrs(cm.get("delta_body", ""))) - s_set - self_set
                    if not b_set:
                        cm["direction"] = "VENDOR_OOO"

        ref_re = re.compile(rf"{re.escape(cfg.ref_prefix)}-([A-Za-z0-9_]+)")
        uid_to_tid, tid_owners = {}, {}
        for tid, t_uids in cand_ctx["thrid_cache"].items():
            owners: Set[str] = set()
            for u_b in t_uids:
                u_s = u_b.decode("ascii")
                uid_to_tid[u_s] = tid
                pm = uid_dict.get(u_s)
                if not pm:
                    continue
                m_proj = str(pm.get("x_wmc_project") or "").strip().lower()
                if (m_proj and m_proj != cfg.project_slug.lower()) or (
                    pm.get("has_legacy_hcip_only") and not cfg.emit_legacy_hcip_headers
                ):
                    continue
                if pm.get("x_rfq_key"):
                    owners.add(pm["x_rfq_key"])
                owners.update(m.group(1) for m in ref_re.finditer(pm.get("full_body", "")))
            if owners:
                tid_owners[tid] = owners
        return cc_reasons, uid_to_tid, tid_owners

    def _hydrateVendorMsgs(
        self,
        record: dict,
        cand_uids: List[bytes],
        sync_ctx: Dict[str, Any],
        att_folder: Path,
    ) -> Tuple[Dict[str, dict], List[dict]]:
        """Filter candidate UIDs belonging to record and sync attachment copies."""
        key = record["key"]
        uid_dict = sync_ctx["uid_dict"]
        uid_to_tid, tid_owners = sync_ctx["uid_to_tid"], sync_ctx["tid_owners"]
        uid_labels = sync_ctx.get("uid_labels") or {}
        wl_rules = sync_ctx.get("wl_rules") or []
        policy = self.config.identityPolicy
        slim_msgs: Dict[str, dict] = {}
        hyd_msgs: Dict[str, dict] = {}

        for uid in cand_uids:
            uid_s = uid.decode("ascii")
            parsed = uid_dict.get(uid_s)
            if not parsed:
                continue
            tid = uid_to_tid.get(uid_s)
            if (
                parsed.get("direction") != "BOUNCE_DSN"
                and tid in tid_owners
                and key not in tid_owners[tid]
            ):
                continue
            msg_copy = dict(parsed)
            msg_copy["direction"] = policy.classifyDirection(msg_copy)
            if uid_s in uid_labels and not msg_copy.get("labels"):
                msg_copy["labels"] = list(uid_labels[uid_s])
            if not VendorMatcher.belongsToVendor(
                msg_copy, record, all_records=sync_ctx["all_records"],
                shared_info=sync_ctx["shared_info"], config=self.config,
                watchlist=self.watchlist, wl_rules=wl_rules,
            ):
                continue
            sync_ctx["matched_uids"].add(uid)
            if tid and not msg_copy.get("gm_thrid"):
                msg_copy["gm_thrid"] = tid
            att_copies = []
            for att in parsed.get("attachments", []):
                att_c = dict(att)
                src_p = self.paths.resolveAttachment(att, uid_s)
                att_c["path"] = str(src_p) if str(src_p) else att_c.get("path", "")
                if src_p.exists():
                    att_folder.mkdir(parents=True, exist_ok=True)
                    dst_p = att_folder / att["filename"]
                    if not dst_p.exists() and src_p != dst_p:
                        shutil.copy2(src_p, dst_p)
                    att_c["display_path"] = str(dst_p)
                    if att_c.get("zero_text_pdf"):
                        att_c["extracted_text"] = (
                            f"⚠️ SCANNED IMAGE PDF (ZERO TEXT EXTRACTED) — "
                            f"DO NOT GUESS CONTENTS! ATTACH {dst_p} DIRECTLY TO CHAT."
                        )
                att_copies.append(att_c)
            msg_copy["attachments"] = att_copies
            if att_copies:
                self.sidecars.syncMessageAtts(key, [msg_copy], vendor_dir=att_folder.parent)
            m_id = msg_copy["message_id"] or f"uid-{uid_s}"
            hyd_msgs[m_id] = msg_copy
            slim_msgs[m_id] = core.StateStore.stripHeavyFields(msg_copy, uid_str=uid_s)
        return slim_msgs, sorted(hyd_msgs.values(), key=lambda x: x["timestamp"])

    @staticmethod
    def _computeReachability(
        rec: dict, t_state: dict, all_msgs: List[dict], self_set: Set[str]
    ) -> Tuple[Set[str], Dict[str, str], Set[str], List[str]]:
        """Populate attempted, bounced, and delivered recipient sets on t_state."""
        key, pkg_cat = rec["key"], catalog.PackageCatalog
        policy = core.IdentityPolicy.fromConfig(extra_addresses=tuple(self_set))
        attempted: Set[str] = set()
        bounced: Dict[str, str] = {}
        for msg in all_msgs:
            d_tag = msg["direction"]
            if d_tag == "WADE_OUTBOUND":
                hdr = pkg_cat.parseEmails(msg.get("to", "")) + pkg_cat.parseEmails(msg.get("cc", ""))
                attempted.update(a for a in hdr if not policy.isFirstPartyAddress(a))
            elif d_tag in ("VENDOR_INBOUND", "VENDOR_OOO"):
                attempted.update(
                    a for a in pkg_cat.parseEmails(msg.get("from", ""))
                    if not policy.isFirstPartyAddress(a)
                )
            elif d_tag == "BOUNCE_DSN":
                b_list = [
                    a for a in msg.get("bounced_emails", [])
                    if not policy.isFirstPartyAddress(a)
                    and (a in rec["all_known_emails"] or a.split("@")[-1] in rec["vendor_domains"] or msg.get("x_rfq_key") == key)
                ]
                reason = msg.get("bounce_reason", "Delivery failed")
                if b_list:
                    for b_addr in b_list:
                        bounced[b_addr] = reason
                elif len(attempted) == 1 and not msg.get("cc_bounced"):
                    bounced[next(iter(attempted))] = reason

        attempted |= set(bounced.keys())
        delivered = attempted - set(bounced.keys())
        pend_new = [] if rec.get("external_thread", False) else sorted(set(rec["configured_emails"]) - attempted)
        t_state["attempted_emails"] = sorted(attempted)
        t_state["bounced_emails"] = bounced
        t_state["delivered_emails"] = sorted(delivered)
        return attempted, bounced, delivered, pend_new

    def _evaluateVendorThread(
        self,
        idx: int,
        rec: dict,
        t_state: dict,
        state: dict,
        all_msgs: List[dict],
        call_logs: List[dict],
        sync_ctx: Dict[str, Any],
        thread_tbl: Optional[Any] = None,
    ) -> Optional[tuple]:
        """Update thread status, record ProgressTable row, and triage replies."""
        _ = idx
        key = rec["key"]
        is_ext = rec.get("external_thread", False)
        idxr = ImapIndexer
        attempted, bounced, delivered, pend_new = self._computeReachability(
            rec, t_state, all_msgs, sync_ctx["self_set"]
        )
        real_in = [m for m in all_msgs if m["direction"] == "VENDOR_INBOUND"]
        wade_out = [m for m in all_msgs if m["direction"] == "WADE_OUTBOUND"]
        wade_ts = wade_out[-1]["timestamp"] if wade_out else 0
        in_ts = real_in[-1]["timestamp"] if real_in else 0
        unresp_logs = [c for c in call_logs if c["timestamp"] > wade_ts]
        act_tuple: Optional[tuple] = None

        if not all_msgs and not call_logs:
            if is_ext:
                t_state["status"] = "EXTERNAL_NO_MATCH"
            elif idxr.matchVendor(
                sync_ctx["drafts_idx"], rec, all_records=sync_ctx["all_records"], config=self.config
            ):
                t_state["status"] = "DRAFT_STAGED"
            else:
                t_state["status"] = "NOT_SENT"
                state["drafted"].pop(key, None)
        else:
            if all_msgs:
                state["sent"].setdefault(key, all_msgs[0]["date"])
            if (real_in and in_ts >= wade_ts) or unresp_logs:
                use_log = unresp_logs and (not real_in or unresp_logs[-1]["timestamp"] >= in_ts)
                tid = unresp_logs[-1]["filename"] if use_log else real_in[-1]["message_id"]
                if idxr.hasReplyDraft(
                    sync_ctx["drafts_idx"], rec, tid, t_state["gm_thrids"], config=self.config
                ):
                    t_state["status"] = "REPLY_DRAFT_STAGED"
                else:
                    t_state["status"] = "VENDOR_REPLIED_ACTION_NEEDED"
                    pend_in = [m for m in real_in if m["timestamp"] >= wade_ts]
                    p_msgs = all_msgs if (is_ext and len(all_msgs) <= 6) else (pend_in or real_in[-1:])
                    act_tuple = (rec, all_msgs, p_msgs, unresp_logs)
            elif not delivered and bounced:
                t_state["status"] = "BOUNCED_REPLACEMENT_QUEUED" if pend_new else "BOUNCED_UNREACHED"
            elif delivered and bounced:
                t_state["status"] = f"REACHED_OK ({len(delivered)}/{len(attempted)} Delivered)"
            else:
                pfx = "EXTERNAL_AWAITING_REPLY" if is_ext else "DELIVERED_AWAITING_REPLY"
                t_state["status"] = f"{pfx} ({len(delivered)}/{len(attempted)})"

        if thread_tbl is not None:
            self.progress.recordThread(thread_tbl, rec, t_state, pend_new)
        return act_tuple

    def _writeVendorThreadMd(
        self,
        vendor_folder: Path,
        rec: dict,
        t_state: dict,
        all_msgs: List[dict],
        call_logs: List[dict],
        is_ext: bool = False,
        now_str: str = "",
    ) -> Dict[str, Any]:
        """Compile SHA-256-verified transcript.md and retire legacy thread.md."""
        _ = is_ext
        return self.compiler.writeTranscript(
            rec, t_state=t_state, emails=all_msgs, call_logs=call_logs,
            last_synced_at=now_str, vendor_dir=vendor_folder,
        )

    def _processVendorRecords(
        self,
        records: List[dict],
        state: dict,
        cand_by_key: Dict[str, List[bytes]],
        sync_ctx: Dict[str, Any],
        now_str: str,
    ) -> List[tuple]:
        """Hydrate, evaluate, and compile transcript.md across counterparty records."""
        actionable: List[tuple] = []
        thread_tbl = self.progress.startThreadTable(len(records))
        for idx, rec in enumerate(records, 1):
            key = rec["key"]
            is_ext = rec.get("external_thread", False)
            t_state = core.StateStore.initThreadState(state, rec)
            v_folder = self.paths.vendorThreadsDir / key
            slim_msgs, all_msgs = self._hydrateVendorMsgs(
                rec, cand_by_key.get(key, []), sync_ctx, v_folder / "attachments"
            )
            t_state["messages"] = slim_msgs
            call_logs = core.StateStore.loadVendorLogs(v_folder)
            act_item = self._evaluateVendorThread(
                idx, rec, t_state, state, all_msgs, call_logs, sync_ctx, thread_tbl=thread_tbl
            )
            if act_item is not None:
                actionable.append(act_item)
            if all_msgs or call_logs:
                self._writeVendorThreadMd(
                    v_folder, rec, t_state, all_msgs, call_logs, is_ext, now_str=now_str
                )
        return actionable

    def _finalizeSync(
        self,
        imap: imaplib.IMAP4_SSL,
        all_box: str,
        records: List[dict],
        state: dict,
        uid_cache: dict,
        ledger: dict,
        matched_uids: Set[bytes],
        cc_bounces: List[str],
        actionable: List[tuple],
        now_str: str,
        elapsed: float,
        copy_clipboard: bool,
        full_history: bool,
        notes: Optional[str],
    ) -> None:
        """Apply Gmail labels, persist state/ledgers, build prompt, and print receipts."""
        cfg = self.config
        labeled_set: Set[str] = set(
            state.setdefault("labeled_all_mail_uids", [])
        )
        unlabeled = [
            u
            for u in sorted(
                matched_uids,
                key=lambda x: int(x) if x.isdigit() else 0,
            )
            if u.decode("ascii") not in labeled_set
        ]
        if unlabeled:
            ImapIndexer.applyLabel(imap, all_box, unlabeled, cfg.gmail_label)
            labeled_set.update(u.decode("ascii") for u in unlabeled)
            state["labeled_all_mail_uids"] = sorted(labeled_set)

        self.store.saveUidCache(uid_cache)
        state["last_sync"] = now_str
        self.store.saveState(state)
        self.renderer.writeDashboard(records, state)
        self.renderer.writeBounceReport(records, state)
        self.renderer.writeQuotesVsBom(ledger, records)
        if cc_bounces and cfg.gmail_cc:
            print(
                f"\nWARNING: Detected {len(cc_bounces)} bounce DSN(s) on CC group {cfg.gmail_cc}. "
                f"Ensure {cfg.gmail_cc} allows external posting in Google Groups."
            )
        self.renderer.printAlertBox(records, state)
        scanned_alerts: List[str] = []
        if actionable:
            scanned_alerts = self.renderer.buildDraftPrompt(
                actionable, state, now_str, full_history=full_history, notes=notes
            )
            self.store.saveState(state)
        self._emitSyncReceipts(actionable, scanned_alerts, elapsed, copy_clipboard)

    def syncThreads(
        self,
        imap: imaplib.IMAP4_SSL,
        records: List[dict],
        all_records: List[dict],
        state: dict,
        uid_cache: dict,
        ledger: dict,
        copy_clipboard: bool = False,
        full_history: bool = False,
        notes: Optional[str] = None,
        reocr_pdfs: bool = False,
        newer_than_days: int = 120,
    ) -> None:
        """Execute 4-pass IMAP sync and write transcripts, ledgers, and prompt."""
        t0 = time.time()
        self.paths.ensureDirs()
        idx_ctx = self._pass1And2Index(
            imap, records, state, uid_cache, reocr_pdfs, newer_than_days
        )
        cand_ctx = self._pass3Candidates(imap, records, all_records, state, idx_ctx)
        cc_bounces, uid_to_tid, tid_owners = self._pass4DownloadAndAudit(
            imap, idx_ctx["all_box"], uid_cache, cand_ctx
        )
        sync_ctx: Dict[str, Any] = {
            "uid_dict": uid_cache.setdefault("uids", {}),
            "uid_to_tid": uid_to_tid,
            "tid_owners": tid_owners,
            "all_records": all_records,
            "shared_info": self.parser.sharedIdentifiers(all_records),
            "drafts_idx": idx_ctx["drafts_idx"],
            "self_set": self.config.selfAddresses(),
            "matched_uids": set(),
            "wl_rules": idx_ctx.get("wl_rules") or [],
            "uid_labels": idx_ctx.get("uid_labels") or {},
        }
        now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        actionable = self._processVendorRecords(
            records, state, cand_ctx["cand_by_key"], sync_ctx, now_str
        )
        self._finalizeSync(
            imap, idx_ctx["all_box"], records, state, uid_cache, ledger,
            sync_ctx["matched_uids"], cc_bounces, actionable, now_str,
            time.time() - t0, copy_clipboard, full_history, notes,
        )

    _emit_sync_receipts = _emitSyncReceipts
    _write_vendor_thread_md = _writeVendorThreadMd
