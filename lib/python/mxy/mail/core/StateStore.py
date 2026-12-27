import datetime
import json
from pathlib import Path
import shutil
import sys
from typing import Any, Dict, List, Mapping, Optional, Sequence

from mxy.mail import catalog  # ContactUpserter, PackageCatalog
from mxy.mail import dispatch  # CallMutator
from mxy.mail import hub  # ThreadRouter
from mxy.mail import message  # TranscriptCompiler
from mxy.mail import status  # SummaryStore

from .Paths import Paths
from .ProjectConfig import ProjectConfig
from .PromptCatalog import PromptCatalog

"""Project-isolated persistence for RFQ state, UID cache, and ledgers."""

"""Project-isolated persistence for RFQ state, UID cache, and ledgers."""

import datetime
import json
from pathlib import Path
import shutil
import sys
from typing import Any, Dict, List, Mapping, Optional, Sequence

from mxy.mail import catalog  # ContactUpserter, PackageCatalog
from mxy.mail import dispatch  # CallLogMutator
from mxy.mail import hub  # ThreadRouter
from mxy.mail import message  # TranscriptCompiler
from mxy.mail import status  # SummaryStore

from .Paths import Paths
from .ProjectConfig import ProjectConfig
from .PromptCatalog import PromptCatalog


class StateStore:
    """Manages shared UID caches in mail/data and campaign state per project."""

    CUR = "\x24"
    LEGACY_MIGRATED_BACKUP_SUFFIX = ".v5_migrated.bak"

    def __init__(
        self,
        paths: Paths,
        config: Optional[ProjectConfig] = None,
        prompt_catalog: Optional[PromptCatalog] = None,
        summary_store: Optional[status.SummaryStore] = None,
    ) -> None:
        """Bind workspace paths, project config, prompts, and summary store."""
        self.paths = paths
        self.config = config or ProjectConfig.load(
            paths.configPath, domain_project=paths.domain_project
        )
        self.prompt_catalog = prompt_catalog or PromptCatalog(paths)
        self.summary_store = summary_store or status.SummaryStore(
            paths, config=self.config
        )

    @staticmethod
    def isOutreach(record: dict) -> bool:
        """Return True when record uses non-BOM outreach correspondence mode."""
        return (
            str(record.get("mode") or "").strip().lower() == "outreach"
            or str(record.get("rfq_id") or "").startswith("contacts_")
        )

    @staticmethod
    def stripHeavyFields(msg: dict, uid_str: Optional[str] = None) -> dict:
        """Strip full email bodies before persisting slim thread metadata."""
        slim_atts = [
            {
                "filename": att.get("filename", ""),
                "path": att.get("path", ""),
                "zero_text_pdf": bool(att.get("zero_text_pdf", False)),
                "ocr_engine": att.get("ocr_engine"),
            }
            for att in msg.get("attachments", [])
        ]
        out = {
            "message_id": msg.get("message_id", ""),
            "x_wmc_project": msg.get("x_wmc_project", ""),
            "x_rfq_key": msg.get("x_rfq_key", ""),
            "from": msg.get("from", ""),
            "to": msg.get("to", ""),
            "cc": msg.get("cc", ""),
            "subject": msg.get("subject", ""),
            "date": msg.get("date", ""),
            "timestamp": msg.get("timestamp", 0),
            "direction": msg.get("direction", ""),
            "bounced_emails": msg.get("bounced_emails", []),
            "cc_bounced": bool(msg.get("cc_bounced", False)),
            "bounce_reason": msg.get("bounce_reason", ""),
            "in_reply_to": msg.get("in_reply_to", ""),
            "references": msg.get("references", ""),
            "attachments": slim_atts,
        }
        if uid_str or msg.get("uid"):
            out["uid"] = uid_str or msg.get("uid")
        return out

    @staticmethod
    def initThreadState(state: dict, record: dict) -> dict:
        """Return or initialize mutable thread state dict for record key."""
        t_st = state.setdefault("threads", {}).setdefault(record["key"], {})
        t_st["vendor_name"] = record.get("vendor_name", record["key"])
        fallback_to = ", ".join(record.get("configured_emails") or [])
        t_st["to"] = record["to"] if "to" in record else fallback_to
        t_st["subject"] = record.get("subject", "")
        t_st["external_thread"] = record.get("external_thread", False)
        if record.get("primary_category"):
            t_st["primary_category"] = record["primary_category"]
        if record.get("mode"):
            t_st["mode"] = record["mode"]
        t_st.setdefault("gm_thrids", [])
        if t_st.get("gm_thrid") and t_st["gm_thrid"] not in t_st["gm_thrids"]:
            t_st["gm_thrids"].append(t_st["gm_thrid"])
        t_st.setdefault(
            "status",
            "EXTERNAL_UNSYNCED"
            if record.get("external_thread")
            else "NOT_SENT",
        )
        t_st.setdefault("attempted_emails", [])
        t_st.setdefault("bounced_emails", {})
        t_st.setdefault("delivered_emails", [])
        t_st.setdefault("messages", {})
        return t_st

    @staticmethod
    def offlineStatus(state: dict, key: str, t_st: dict) -> str:
        """Resolve display status when initial drafts were staged offline."""
        raw_status = str(t_st.get("status", "NOT_SENT"))
        if raw_status == "NOT_SENT" and key in (state.get("drafted") or {}):
            return "DRAFT_STAGED"
        return raw_status

    @staticmethod
    def isThreadActive(t_st: dict) -> bool:
        """Return True when thread has delivered recipients or inbound mail."""
        if t_st.get("delivered_emails"):
            return True
        msgs = t_st.get("messages") or {}
        for m in msgs.values():
            if isinstance(m, dict) and m.get("direction") in (
                "VENDOR_INBOUND",
                "VENDOR_OOO",
            ):
                return True
        st = str(t_st.get("status", ""))
        if st.startswith("REACHED_OK") or st.startswith(
            "DELIVERED_AWAITING_REPLY"
        ):
            return True
        if st in ("VENDOR_REPLIED_ACTION_NEEDED", "REPLY_DRAFT_STAGED"):
            return bool(msgs)
        return False

    @staticmethod
    def _saveJsonAtomic(path: Path, payload: dict) -> None:
        """Serialize payload atomically via a .tmp sibling file."""
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = path.with_suffix(path.suffix + ".tmp")
        tmp_path.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        tmp_path.replace(path)

    def loadUidCache(self) -> dict:
        """Load split RFC822 and OCR UID cache from rfq/data."""
        p = self.paths.uidCachePath
        if p.exists():
            try:
                uc = json.loads(p.read_text(encoding="utf-8"))
                uc.setdefault("all_mail_uidvalidity", None)
                uc.setdefault("uids", {})
                return uc
            except Exception:
                pass
        return {"all_mail_uidvalidity": None, "uids": {}}

    def saveUidCache(self, uid_cache: dict) -> None:
        """Save UID cache atomically into mail/data/rfq_uid_cache.json."""
        target = self.paths.engine_data_dir / self.paths.UID_CACHE_FILENAME
        self.saveJsonAtomic(target, uid_cache)

    def _migrateLegacyHcipState(self) -> Optional[Path]:
        """Copy legacy mail/data/rfq_dispatch_state.json once for hcip."""
        is_hcip = (
            self.config.project_slug == "hcip"
            or self.paths.domain_project == "hcip"
            or bool(self.config.emit_legacy_hcip_headers)
        )
        if not is_hcip or not self.paths.state_in_domain_dir:
            return None
        target = self.paths.stateSavePath
        legacy = self.paths.legacyStatePath
        if target.exists() or not legacy.is_file() or target == legacy:
            return None
        try:
            loaded = json.loads(legacy.read_text(encoding="utf-8"))
        except Exception:
            return None
        if not isinstance(loaded, dict):
            return None

        bak = Path(str(legacy) + self.LEGACY_MIGRATED_BACKUP_SUFFIX)
        if not bak.exists():
            shutil.copy2(legacy, bak)
        self.saveJsonAtomic(target, loaded)
        print(
            f"  + Migrated legacy hcip dispatch state -> "
            f"{self.paths.formatRel(target)} "
            f"(backup preserved at {self.paths.formatRel(bak)})"
        )
        return target

    def _slimEmbeddedBodies(self, st: Dict[str, Any]) -> None:
        """Move legacy inline UID bodies out of dispatch state into UID cache."""
        legacy_cache = st.pop("all_mail_uid_cache", None)
        slimmed_any = False
        threads_obj = st.get("threads", {})
        if isinstance(threads_obj, dict):
            for t_val in threads_obj.values():
                msgs = t_val.get("messages", {})
                for m_id, m_obj in list(msgs.items()):
                    if isinstance(m_obj, dict) and (
                        "full_body" in m_obj or "delta_body" in m_obj
                    ):
                        msgs[m_id] = self.stripHeavyFields(m_obj)
                        slimmed_any = True
        if legacy_cache is not None or slimmed_any:
            uc = self.loadUidCache()
            if st.get("all_mail_uidvalidity") and not uc.get(
                "all_mail_uidvalidity"
            ):
                uc["all_mail_uidvalidity"] = st["all_mail_uidvalidity"]
            if isinstance(legacy_cache, dict):
                for u_k, u_v in legacy_cache.items():
                    uc["uids"].setdefault(u_k, u_v)
            self.saveUidCache(uc)
            self.saveState(st)

    def loadState(self) -> dict:
        """Load slim thread dispatch state, migrating legacy hcip once."""
        defaults: Dict[str, Any] = {
            "sent": {},
            "drafted": {},
            "threads": {},
            "last_prompt_modes": {},
            "last_prompt_anchors": {},
            "all_mail_uidvalidity": None,
            "labeled_all_mail_uids": [],
            "last_sync": None,
        }
        st = dict(defaults)
        self._migrateLegacyHcipState()
        state_path = self.paths.statePath
        if state_path.exists():
            try:
                loaded = json.loads(state_path.read_text(encoding="utf-8"))
                st.update(loaded)
                for k, d_val in defaults.items():
                    fallback = (
                        dict(d_val)
                        if isinstance(d_val, dict)
                        else (list(d_val) if isinstance(d_val, list) else d_val)
                    )
                    st.setdefault(k, fallback)
            except Exception:
                return st
        self._slimEmbeddedBodies(st)
        return st

    def saveState(self, state: dict) -> None:
        """Persist slim thread dispatch state into active campaign directory."""
        state.pop("all_mail_uid_cache", None)
        self.saveJsonAtomic(self.paths.stateSavePath, state)

    def loadQuotes(self) -> dict:
        """Load vendor_quotes_ledger.json from project/data/rfq."""
        p = self.paths.quotesLedgerPath
        if p.exists():
            try:
                return json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {"quotes": {}, "last_updated": None}

    def loadSummaries(self) -> Dict[str, Any]:
        """Load thread_summaries.json from project/data/rfq."""
        return self.summary_store.load()

    def saveSummaries(
        self, summaries_payload: Dict[str, Any], now_str: Optional[str] = None
    ) -> Path:
        """Persist thread_summaries.json atomically into project/data/rfq."""
        return self.summary_store.save(summaries_payload, now_str=now_str)

    def loadContacts(self) -> Dict[str, Any]:
        """Load contacts_ledger.json from project/data/rfq."""
        return catalog.ContactUpserter(
            self.paths, config=self.config
        ).loadLedger()

    def _saveContacts(
        self,
        contacts_ledger: Dict[str, Any],
        records: List[dict],
        state: Optional[dict] = None,
    ) -> Path:
        """Save contacts_ledger.json and refresh CONTACTS_SUMMARY.md."""
        active_state = state if state is not None else self.loadState()
        return catalog.ContactUpserter(
            self.paths, config=self.config
        ).saveLedger(contacts_ledger, records, state=active_state)

    def _refreshContactsSummary(
        self, records: List[dict], state: Optional[dict] = None
    ) -> Optional[Path]:
        """Write CONTACTS_SUMMARY.md when outreach contacts or ledger exist."""
        has_outreach = any(self.isOutreach(r) for r in records)
        if not has_outreach and not self.paths.contactsLedgerPath.is_file():
            return None
        active_state = state if state is not None else self.loadState()
        return catalog.ContactUpserter(
            self.paths, config=self.config
        ).writeSummary(records, state=active_state)

    @staticmethod
    def loadVendorLogs(vendor_folder: Path) -> List[dict]:
        """Load timestamped call and meeting notes from vendor_folder/calls."""
        calls_dir = vendor_folder / "calls"
        if not calls_dir.exists():
            return []
        out: List[dict] = []
        for p in sorted(calls_dir.glob("*")):
            if p.suffix.lower() in (".txt", ".md"):
                st = p.stat()
                dt_str = datetime.datetime.fromtimestamp(st.st_mtime).strftime(
                    "%Y-%m-%d %H:%M"
                )
                out.append(
                    {
                        "filename": p.name,
                        "timestamp": st.st_mtime,
                        "date": dt_str,
                        "text": p.read_text(
                            encoding="utf-8", errors="replace"
                        ).strip(),
                    }
                )
        return out

    def _resolveNoteRecord(
        self, records: List[dict], only_filter: Optional[str]
    ) -> dict:
        """Resolve only_filter to a single record or exit with error."""
        slug = self.config.project_slug
        if not only_filter or not str(only_filter).strip():
            sys.exit(
                f"ERROR: Pass a counterparty regex/substring via <vendor> or "
                f"--only=<regex> (e.g. rfq {slug} log <vendor> --notes='...')."
            )
        try:
            matches = catalog.PackageCatalog.filterByRegex(records, only_filter)
        except ValueError as rx_err:
            sys.exit(f"ERROR: {rx_err}")
        if len(matches) != 1:
            print(
                f"ERROR: '{only_filter}' matched {len(matches)} entries "
                "(must match exactly 1):",
                file=sys.stderr,
            )
            for m in matches:
                print(f"  - {m['key']} ({m['vendor_name']})", file=sys.stderr)
            sys.exit(1)
        return matches[0]

    def _applyLogEmails(
        self,
        mutator: dispatch.CallMutator,
        rec: dict,
        add_emails: Optional[str],
        mark_bad_emails: Optional[str],
    ) -> List[str]:
        """Apply optional email additions/bad-marks and print CLI receipts."""
        chunks: List[str] = []
        if not (add_emails or mark_bad_emails):
            return chunks
        upd = mutator.updateEmails(
            rec, add_emails=add_emails, mark_bad_emails=mark_bad_emails
        )
        if upd["added"]:
            msg_add = (
                f"Added active estimator email(s): {', '.join(upd['added'])}"
            )
            chunks.append(msg_add)
            print(f"✅ {msg_add} -> {self.paths.formatRel(upd['updated_path'])}")
        if upd["marked_bad"]:
            msg_bad = (
                f"Marked invalid email(s): {', '.join(upd['marked_bad'])}"
            )
            chunks.append(msg_bad)
            print(f"🚫 {msg_bad} -> {self.paths.formatRel(upd['updated_path'])}")
        return chunks

    def logNote(
        self,
        records: List[dict],
        only_filter: Optional[str],
        note_file: Optional[str] = None,
        notes: Optional[str] = None,
        audio_file: Optional[str] = None,
        add_emails: Optional[str] = None,
        mark_bad_emails: Optional[str] = None,
    ) -> Path:
        """Record call notes, update estimator emails, or stage audiox calls."""
        slug = self.config.project_slug
        rec = self._resolveNoteRecord(records, only_filter)
        mutator = dispatch.CallMutator(self.paths, config=self.config)
        chunks = self._applyLogEmails(mutator, rec, add_emails, mark_bad_emails)
        if note_file:
            raw_note = (
                Path(note_file)
                .expanduser()
                .read_text(encoding="utf-8", errors="replace")
                .strip()
            )
            chunks.append(raw_note)
        if notes and str(notes).strip():
            chunks.append(str(notes).strip())
        content = "\n".join(c for c in chunks if c).strip()

        if audio_file and str(audio_file).strip():
            ingested = mutator.ingestAudio(
                rec, Path(audio_file), notes=content
            )
            print(
                f"🎙️  Staged call recording + context.md for audiox -> "
                f"{self.paths.formatRel(ingested['meeting_dir'])}"
            )
            print(
                f"✅ Logged call pointer for {rec['vendor_name']} "
                f"({rec['key']}) -> {ingested['call_log_path']}"
            )
            return ingested["call_log_path"]

        if not content:
            sys.exit(
                f"ERROR: Provide --notes='...', --file=<path>, "
                f"--audio=<file.m4a>, --add-email=<addr>, or "
                f"--mark-bad=<addr> for rfq {slug} log."
            )
        calls_dir = self.paths.vendorThreadsDir / rec["key"] / "calls"
        calls_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        out_p = calls_dir / f"log_{stamp}.md"
        seq = 1
        while out_p.exists():
            seq += 1
            out_p = calls_dir / f"log_{stamp}_{seq}.md"
        out_p.write_text(content + "\n", encoding="utf-8")
        print(
            f"✅ Logged note/transcript for {rec['vendor_name']} "
            f"({rec['key']}) -> {out_p}"
        )
        if add_emails:
            print(
                f'👉 Run rfq {slug} stage --only "{rec["key"]}" or '
                f'rfq {slug} send --only "{rec["key"]}" to dispatch to newly '
                "added email(s)."
            )
        else:
            print(
                f"Run rfq {slug} sync --copy to bundle it into "
                "PENDING_DRAFT_PROMPT.md."
            )
        return out_p

    def _hydrateCachedMsgs(
        self,
        t_st: Mapping[str, Any],
        uid_map: Mapping[str, Any],
        mid_index: Mapping[str, Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """Hydrate slim thread messages from UID cache for offline compilation."""
        raw_msgs = t_st.get("messages") or {}
        if not isinstance(raw_msgs, Mapping):
            return []
        hydrated: List[Dict[str, Any]] = []
        for sm in raw_msgs.values():
            if not isinstance(sm, Mapping):
                continue
            uid_s = str(sm.get("uid") or "").strip()
            mid_s = str(sm.get("message_id") or "").strip()
            cached = (
                uid_map.get(uid_s)
                if uid_s and isinstance(uid_map.get(uid_s), Mapping)
                else mid_index.get(mid_s)
            )
            merged = dict(sm)
            if isinstance(cached, Mapping):
                merged.update(cached)
            atts_out: List[dict] = []
            for att in merged.get("attachments") or ():
                if not isinstance(att, Mapping):
                    continue
                att_c = dict(att)
                resolved = self.paths.resolveAttachment(att_c, uid_s)
                if str(resolved):
                    att_c["path"] = str(resolved)
                atts_out.append(att_c)
            merged["attachments"] = atts_out
            hydrated.append(merged)
        hydrated.sort(key=lambda item: float(item.get("timestamp") or 0.0))
        return hydrated

    def migrateTranscripts(
        self,
        records: Sequence[dict],
        uid_cache: Optional[dict] = None,
        state: Optional[dict] = None,
        symlink_legacy: bool = False,
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        """Compile transcript.md offline and retire thread.md post-SHA check."""
        active_state = state if state is not None else self.loadState()
        active_uid = uid_cache if uid_cache is not None else self.loadUidCache()
        uid_map = (
            active_uid.get("uids") or {}
            if isinstance(active_uid, Mapping)
            else {}
        )
        mid_idx = {
            str(v.get("message_id")).strip(): dict(v)
            for v in uid_map.values()
            if isinstance(v, Mapping) and str(v.get("message_id") or "").strip()
        }
        router = hub.ThreadRouter(self.paths, config=self.config)
        has_mc = router.ledgerPath.is_file()
        compiler = message.TranscriptCompiler(self.paths, config=self.config)
        now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        items: List[Dict[str, Any]] = []
        removed_cnt, symlinked_cnt, skipped_cnt = 0, 0, 0

        for rec in records or ():
            key = str(rec["key"])
            t_st = self.initThreadState(active_state, rec)
            v_dir = self.paths.vendorThreadsDir / key
            emails = self._hydrateCachedMsgs(t_st, uid_map, mid_idx)
            calls = self.loadVendorLogs(v_dir)
            mc_msgs = router.envelopesForContact(key) if has_mc else []
            legacy_p = self.paths.threadPath(key)
            has_legacy_file = legacy_p.is_file() and not legacy_p.is_symlink()

            if emails or calls or mc_msgs:
                if dry_run:
                    comp = compiler.compileRecord(
                        rec, t_state=t_st, emails=emails, call_logs=calls,
                        metacomm_msgs=mc_msgs, last_synced_at=now_str,
                    )
                    items.append({
                        "rfq_key": key, "action": "would_compile",
                        "node_count": len(comp["nodes"]),
                    })
                else:
                    res = compiler.writeTranscript(
                        rec, t_state=t_st, emails=emails, call_logs=calls,
                        metacomm_msgs=mc_msgs, last_synced_at=now_str,
                        symlink_legacy=symlink_legacy, vendor_dir=v_dir,
                    )
                    removed_cnt += int(res["legacy_action"] == "removed")
                    symlinked_cnt += int(res["legacy_action"] == "symlinked")
                    items.append({"rfq_key": key, "action": "compiled", **res})
            elif has_legacy_file:
                if dry_run:
                    items.append({
                        "rfq_key": key, "action": "would_migrate_legacy",
                        "node_count": 1,
                    })
                else:
                    res = compiler.migrateLegacyMd(
                        rec, legacy_p, last_synced_at=now_str,
                        symlink_legacy=symlink_legacy,
                    )
                    t_st["last_substantive_node_id"] = (
                        res["last_substantive_node_id"] or None
                    )
                    t_st["transcript_sha256"] = res["sha256"]
                    removed_cnt += int(res["legacy_action"] == "removed")
                    symlinked_cnt += int(res["legacy_action"] == "symlinked")
                    items.append({
                        "rfq_key": key, "action": "migrated_legacy", **res
                    })
            else:
                skipped_cnt += 1

        if items and not dry_run:
            self.saveState(active_state)
        return {
            "project_slug": self.config.project_slug,
            "dry_run": bool(dry_run),
            "symlink_legacy": bool(symlink_legacy),
            "migrated_count": len(items),
            "legacy_removed_count": removed_cnt,
            "legacy_symlinked_count": symlinked_cnt,
            "skipped_count": skipped_cnt,
            "items": items,
        }

    # Collaborator and backward-compatible snake_case bindings.
    saveJsonAtomic = _saveJsonAtomic
    saveContacts = _saveContacts
    refreshContactsSummary = _refreshContactsSummary
    is_outreach_record = isOutreach
    strip_heavy_message_fields = stripHeavyFields
    get_or_init_thread_state = initThreadState
    effective_offline_status = offlineStatus
    thread_already_reached_or_active = isThreadActive
    save_json_atomic = saveJsonAtomic
    load_uid_cache = loadUidCache
    save_uid_cache = saveUidCache
    load_local_state = loadState
    save_local_state = saveState
    load_quotes_ledger = loadQuotes
    load_thread_summaries = loadSummaries
    save_thread_summaries = saveSummaries
    load_contacts_ledger = loadContacts
    save_contacts_ledger = _saveContacts
    maybe_refresh_contacts_summary = _refreshContactsSummary
    load_vendor_logs = loadVendorLogs
    log_vendor_note = logNote
    migrate_transcripts = migrateTranscripts
