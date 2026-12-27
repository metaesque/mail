"""Bulk Gmail IMAP UID/header fetcher, domain sweeper, and project matcher."""

"""Bulk Gmail IMAP UID/header fetcher, domain sweeper, and project matcher."""

import imaplib
import re
from typing import Dict, List, Optional, Set, Tuple

from mxy.core import mail as common_mail  # ImapClient
from mxy.mail import catalog  # PackageCatalog
from mxy.mail import core  # ProjectConfig, Watchlist

from .MailParser import MailParser


class ImapIndexer:
    """Indexes Gmail IMAP mailboxes and matches vendor headers per project."""

    _HEADER_FETCH_SPEC = (
        "(X-GM-THRID BODY.PEEK[HEADER.FIELDS "
        "(FROM TO CC SUBJECT MESSAGE-ID IN-REPLY-TO "
        "X-WMC-PROJECT X-WMC-RFQ-KEY X-HCIP-RFQ-KEY "
        "X-WMC-REPLY-TARGET X-HCIP-REPLY-TARGET)])"
    )

    @staticmethod
    def safeLogout(imap: imaplib.IMAP4_SSL) -> None:
        """Close IMAP session cleanly without raising socket teardown errors."""
        common_mail.ImapClient.safeLogout(imap)

    @staticmethod
    def quoteRaw(gm_query: str) -> str:
        """Escape backslashes and double quotes for IMAP X-GM-RAW queries."""
        return common_mail.ImapClient.quoteRaw(gm_query)

    @staticmethod
    def selectMailbox(
        imap: imaplib.IMAP4_SSL, mailbox: str, readonly: bool = True
    ) -> Tuple[bool, Optional[str]]:
        """Select mailbox and return (ok, uidvalidity_str)."""
        return common_mail.ImapClient.selectMailbox(
            imap, mailbox, readonly=readonly
        )

    @staticmethod
    def ensureLabel(imap: imaplib.IMAP4_SSL, label_name: str) -> None:
        """Create Gmail label via IMAP if it does not already exist."""
        common_mail.ImapClient.ensureLabel(imap, label_name)

    @staticmethod
    def applyLabel(
        imap: imaplib.IMAP4_SSL,
        mailbox: str,
        uids: List[bytes],
        label_name: str,
    ) -> None:
        """Apply +X-GM-LABELS to UIDs in chunks of 100 and restore readonly."""
        common_mail.ImapClient.applyLabel(imap, mailbox, uids, label_name)

    _UID_RE = re.compile(r"\bUID\s+(\d+)\b", re.IGNORECASE)
    _GM_LABELS_RE = re.compile(r"X-GM-LABELS\s*\(([^)]*)\)", re.IGNORECASE)
    _LABEL_TOK_RE = re.compile(r'"((?:[^"\\]|\\.)*)"|([^\s()]+)')

    @classmethod
    def _parseGmLabels(cls, raw_inner: str) -> List[str]:
        """Parse quoted and unquoted Gmail X-GM-LABELS tokens cleanly."""
        labels: List[str] = []
        seen: Set[str] = set()
        for q_tok, u_tok in cls._LABEL_TOK_RE.findall(raw_inner or ""):
            raw_tok = q_tok if q_tok else u_tok
            cleaned = (
                raw_tok.replace('\\"', '"')
                .replace("\\\\", "\\")
                .lstrip("\\")
                .strip()
            )
            low = cleaned.lower()
            if cleaned and low not in seen:
                seen.add(low)
                labels.append(cleaned)
        return labels

    @classmethod
    def _fetchGmLabels(
        cls, imap: imaplib.IMAP4_SSL, uids: List[bytes]
    ) -> Dict[str, List[str]]:
        """Fetch X-GM-LABELS per UID in chunks, tolerating mocks without labels."""
        by_uid: Dict[str, List[str]] = {}
        for i in range(0, len(uids), 60):
            chunk = b",".join(uids[i : i + 60])
            try:
                typ, data = imap.uid("FETCH", chunk, "(X-GM-LABELS)")
            except Exception:
                continue
            if typ != "OK" or not data:
                continue
            for item in data:
                raw_hdr = item[0] if isinstance(item, tuple) else item
                if not isinstance(raw_hdr, (bytes, bytearray)):
                    continue
                text = bytes(raw_hdr).decode("utf-8", errors="replace")
                m_uid = cls._UID_RE.search(text)
                m_lbl = cls._GM_LABELS_RE.search(text)
                if m_uid and m_lbl:
                    by_uid[m_uid.group(1)] = cls._parseGmLabels(m_lbl.group(1))
        return by_uid

    @classmethod
    def fetchHeaders(
        cls, imap: imaplib.IMAP4_SSL, uids: List[bytes]
    ) -> List[dict]:
        """Bulk-fetch X-GM-THRID, X-GM-LABELS, and routing headers for UIDs."""
        extra = (
            "REFERENCES",
            "X-WMC-PROJECT",
            "X-WMC-RFQ-KEY",
            "X-HCIP-RFQ-KEY",
            "X-WMC-REPLY-TARGET",
            "X-HCIP-REPLY-TARGET",
        )
        raw_rows = common_mail.ImapClient.fetchHeaders(
            imap, uids, extra_headers=extra, chunk_size=60
        )
        labels_by_uid = cls._fetchGmLabels(imap, uids) if uids else {}
        pkg_cat = catalog.PackageCatalog
        entries: List[dict] = []
        for row in raw_rows:
            hdrs = row.get("headers") or {}
            wmc_key = str(hdrs.get("x-wmc-rfq-key") or "").strip()
            hcip_key = str(hdrs.get("x-hcip-rfq-key") or "").strip()
            wmc_rt = str(hdrs.get("x-wmc-reply-target") or "").strip()
            hcip_rt = str(hdrs.get("x-hcip-reply-target") or "").strip()
            uid_s = str(row.get("uid") or "")
            raw_lbls = row.get("gm_labels") or row.get("labels")
            labels = (
                list(raw_lbls)
                if isinstance(raw_lbls, (list, tuple))
                else labels_by_uid.get(uid_s, [])
            )
            entries.append(
                {
                    "uid": uid_s.encode("ascii") if uid_s else b"",
                    "thrid": str(row.get("gm_thrid") or ""),
                    "message_id": str(row.get("message_id") or ""),
                    "references": str(hdrs.get("references") or ""),
                    "labels": labels,
                    "x_wmc_project": str(hdrs.get("x-wmc-project") or "").strip(),
                    "x_rfq_key": wmc_key or hcip_key,
                    "has_legacy_hcip_only": bool(hcip_key and not wmc_key),
                    "x_reply_target": wmc_rt or hcip_rt,
                    "has_legacy_hcip_rt_only": bool(hcip_rt and not wmc_rt),
                    "in_reply_to": str(row.get("in_reply_to") or ""),
                    "subject": str(row.get("subject") or ""),
                    "from_addrs": set(pkg_cat.parseEmails(row.get("from", ""))),
                    "to_addrs": set(pkg_cat.parseEmails(row.get("to", ""))),
                    "cc_addrs": set(pkg_cat.parseEmails(row.get("cc", ""))),
                }
            )
        return entries

    @classmethod
    def indexHeaders(
        cls, imap: imaplib.IMAP4_SSL, mailbox: str, gm_query: str
    ) -> List[dict]:
        """Search mailbox via X-GM-RAW and return parsed header entries."""
        ok, _ = cls.selectMailbox(imap, mailbox, readonly=True)
        if not ok:
            return []
        try:
            uids = common_mail.ImapClient.searchRaw(imap, gm_query)
        except Exception:
            return []
        return cls.fetchHeaders(imap, uids) if uids else []

    @staticmethod
    def _conflictsWithProject(
        entry: dict,
        record: dict,
        config: Optional[core.ProjectConfig] = None,
    ) -> bool:
        """Return True when header entry belongs to a foreign RFQ project."""
        target_proj = str(
            record.get("project_slug")
            or (config.project_slug if config else "")
        ).strip().lower()
        entry_proj = str(entry.get("x_wmc_project") or "").strip().lower()
        if entry_proj and target_proj and entry_proj != target_proj:
            return True

        allow_legacy = bool(
            config.emit_legacy_hcip_headers
            if config is not None
            else record.get("emit_legacy_hcip_headers", False)
        )
        if (
            entry.get("has_legacy_hcip_only")
            or entry.get("has_legacy_hcip_rt_only")
        ) and not allow_legacy:
            return True

        ref_prefix = str(
            record.get("ref_prefix") or (config.ref_prefix if config else "")
        ).strip()
        if ref_prefix:
            subj_prefixes = MailParser.extractRefPrefixes(
                str(entry.get("subject") or "")
            )
            if subj_prefixes and any(
                p != ref_prefix.upper() for p in subj_prefixes
            ):
                return True
        return False

    @staticmethod
    def _winsSharedSubject(
        subj_low: str,
        record: dict,
        siblings: List[dict],
        cat_low: str,
        sv_low: str,
    ) -> bool:
        """Disambiguate shared-inbox header entry against sibling packages."""
        if not siblings:
            return True
        exact = (cat_low and cat_low in subj_low) or (
            sv_low and len(sv_low) >= 4 and sv_low in subj_low
        )
        if exact:
            return True
        my_sc = MailParser.scoreSharedText(subj_low, record)
        best_sib = max(
            (MailParser.scoreSharedText(subj_low, sib) for sib in siblings),
            default=0,
        )
        if best_sib > my_sc:
            return False
        return not any(
            str(sib.get("category_title", "")).strip().lower() in subj_low
            for sib in siblings
            if sib.get("category_title")
        )

    @classmethod
    def matchVendor(
        cls,
        index_entries: List[dict],
        record: dict,
        all_records: Optional[List[dict]] = None,
        config: Optional[core.ProjectConfig] = None,
    ) -> List[dict]:
        """Match Sent/Drafts headers to record, disambiguating shared contacts."""
        matched: List[dict] = []
        known = set(record["all_known_emails"])
        known_doms = set(record["vendor_domains"])
        cat_low = str(record.get("category_title", "")).strip().lower()
        sv_low = str(record.get("subject_vendor", "")).strip().lower()
        subj_pfx = (
            str(
                record.get("subject_prefix")
                or (
                    config.subject_prefix
                    if config
                    else "Request for Quotation"
                )
            )
            .strip()
            .lower()
        )
        siblings = [
            sib
            for sib in (all_records or ())
            if sib["key"] != record["key"]
            and not sib.get("external_thread")
            and (
                (set(sib["all_known_emails"]) & known)
                or (set(sib["vendor_domains"]) & known_doms)
            )
        ]
        excl_doms = catalog.PackageCatalog.CONSUMER_AND_SELF_DOMAINS

        for entry in index_entries:
            if cls._conflictsWithProject(entry, record, config=config):
                continue
            x_key = entry.get("x_rfq_key", "")
            if x_key:
                if x_key == record["key"]:
                    matched.append(entry)
                continue
            if record.get("external_thread"):
                continue
            recip = entry["to_addrs"] | entry["cc_addrs"]
            recip_doms = {
                a.split("@")[-1] for a in recip if "@" in a
            } - excl_doms
            subj_low = entry["subject"].lower()
            if subj_pfx in subj_low and (
                (recip & known) or (recip_doms & known_doms)
            ):
                if cls._winsSharedSubject(
                    subj_low, record, siblings, cat_low, sv_low
                ):
                    matched.append(entry)
        return matched

    @classmethod
    def hasReplyDraft(
        cls,
        draft_entries: List[dict],
        record: dict,
        target_id: str,
        gm_thrids: List[str],
        config: Optional[core.ProjectConfig] = None,
    ) -> bool:
        """Return True when Drafts already holds an unsent reply for target_id."""
        clean_tid = (target_id or "").strip()
        thrid_set = set(gm_thrids or [])
        for entry in draft_entries:
            if cls._conflictsWithProject(entry, record, config=config):
                continue
            e_key = entry.get("x_rfq_key", "")
            if e_key and e_key != record.get("key"):
                continue
            x_rt = entry.get("x_reply_target", "")
            if x_rt:
                if clean_tid and x_rt == clean_tid:
                    return True
                continue
            if clean_tid and entry["in_reply_to"] == clean_tid:
                return True
            if entry["thrid"] and entry["thrid"] in thrid_set:
                if record.get("external_thread"):
                    return True
                if entry["in_reply_to"] or entry["subject"].lower().startswith(
                    "re:"
                ):
                    return True
        return False

    @classmethod
    def findExternalUids(
        cls, imap: imaplib.IMAP4_SSL, mailbox: str, record: dict
    ) -> List[bytes]:
        """Search mailbox using record thread_query for external threads."""
        query = record.get("thread_query", "").strip()
        if not query:
            return []
        status, _ = imap.select(f'"{mailbox}"', readonly=True)
        if status != "OK":
            return []
        found: Set[bytes] = set()
        try:
            typ, data = imap.uid(
                "SEARCH", None, "X-GM-RAW", cls.quoteRaw(query)
            )
            if typ == "OK" and data and data[0]:
                found.update(data[0].split())
        except Exception:
            pass
        return sorted(found, key=lambda x: int(x) if x.isdigit() else 0)

    @staticmethod
    def threadIdsForUids(
        imap: imaplib.IMAP4_SSL,
        uids: List[bytes],
        mailbox: Optional[str] = None,
    ) -> List[str]:
        """Fetch deduplicated X-GM-THRID strings for a list of UIDs."""
        return common_mail.ImapClient.threadIdsForUids(
            imap, uids, mailbox=mailbox, chunk_size=60
        )

    @staticmethod
    def _buildSweepTokens(
        records: List[dict], excl_self: Set[str]
    ) -> List[str]:
        """Build deduplicated domain and consumer-address X-GM-RAW terms."""
        tokens: List[str] = []
        seen: Set[str] = set()
        excl_doms = catalog.PackageCatalog.CONSUMER_AND_SELF_DOMAINS
        for rec in records:
            for dom in rec["vendor_domains"]:
                if dom not in seen:
                    seen.add(dom)
                    tokens.append(f"from:{dom} OR to:{dom} OR cc:{dom}")
            for addr in rec["all_known_emails"]:
                dom = addr.split("@")[-1] if "@" in addr else ""
                if (
                    dom in excl_doms
                    and addr not in excl_self
                    and addr not in seen
                ):
                    seen.add(addr)
                    tokens.append(f"from:{addr} OR to:{addr} OR cc:{addr}")
        return tokens

    @classmethod
    def sweepDomains(
        cls,
        imap: imaplib.IMAP4_SSL,
        mailbox: str,
        records: List[dict],
        newer_than_days: int = 120,
        config: Optional[core.ProjectConfig] = None,
        watchlist: Optional[core.Watchlist] = None,
        wl_rules: Optional[List[dict]] = None,
    ) -> List[dict]:
        """Sweep All Mail across vendor domains, contacts, and watchlist rules."""
        ok, _ = cls.selectMailbox(imap, mailbox, readonly=True)
        if not ok:
            return []
        excl_self: Set[str] = (
            config.selfAddresses()
            if config is not None
            else {catalog.PackageCatalog.GMAIL_USER.lower()}
        )
        tokens = cls._buildSweepTokens(records, excl_self)
        if watchlist is not None:
            for term in watchlist.buildRawTerms(rules=wl_rules):
                if term not in tokens:
                    tokens.append(term)
        if not tokens:
            return []

        discovered: Set[bytes] = set()
        batch_size = 12
        date_filter = (
            f" newer_than:{int(newer_than_days)}d"
            if newer_than_days and newer_than_days > 0
            else ""
        )
        for i in range(0, len(tokens), batch_size):
            gm_q = f"({' OR '.join(tokens[i : i + batch_size])}){date_filter}"
            try:
                typ, data = imap.uid(
                    "SEARCH", None, "X-GM-RAW", cls.quoteRaw(gm_q)
                )
                if typ == "OK" and data and data[0]:
                    discovered.update(data[0].split())
            except Exception:
                continue

        sorted_uids = sorted(
            discovered, key=lambda x: int(x) if x.isdigit() else 0
        )
        return cls.fetchHeaders(imap, sorted_uids)

    @staticmethod
    def _entryView(entry: dict) -> Dict[str, object]:
        """Project an indexed IMAP header dict into Watchlist matcher fields."""
        return {
            "from": sorted(entry.get("from_addrs", set())),
            "to": sorted(entry.get("to_addrs", set())),
            "cc": sorted(entry.get("cc_addrs", set())),
            "subject": entry.get("subject", ""),
            "message_id": entry.get("message_id", ""),
            "in_reply_to": entry.get("in_reply_to", ""),
            "references": entry.get("references", ""),
            "labels": entry.get("labels", []),
        }

    @classmethod
    def collectWatchUids(
        cls,
        entries: List[dict],
        watchlist: core.Watchlist,
        wl_rules: Optional[List[dict]] = None,
    ) -> Set[bytes]:
        """Return UIDs matching unscoped campaign watchlist rules."""
        active = wl_rules if wl_rules is not None else watchlist.loadMerged()
        unscoped = [r for r in active if not str(r.get("target_key") or "").strip()]
        if not unscoped:
            return set()
        hits: Set[bytes] = set()
        for item in entries:
            if item.get("uid") and watchlist.matchesEntry(
                cls._entryView(item), rules=unscoped
            ):
                hits.add(item["uid"])
        return hits

    @classmethod
    def entryMatches(
        cls,
        entry: dict,
        record: dict,
        config: Optional[core.ProjectConfig] = None,
        watchlist: Optional[core.Watchlist] = None,
        wl_rules: Optional[List[dict]] = None,
        include_unscoped: bool = True,
    ) -> bool:
        """Return True when header entry matches record or watchlist rule."""
        if cls._conflictsWithProject(entry, record, config=config):
            return False
        x_key = entry.get("x_rfq_key", "")
        if x_key:
            return x_key == record["key"]

        pkg_cat = catalog.PackageCatalog
        excl_self: Set[str] = (
            config.selfAddresses()
            if config is not None
            else {
                str(
                    record.get("sender_email") or pkg_cat.GMAIL_USER
                ).lower(),
                *pkg_cat.parseEmails(record.get("cc", "")),
            }
        )
        participants = (
            entry.get("from_addrs", set())
            | entry.get("to_addrs", set())
            | entry.get("cc_addrs", set())
        ) - excl_self
        if participants:
            if participants & set(record["all_known_emails"]):
                return True
            part_domains = {
                a.split("@")[-1] for a in participants if "@" in a
            } - pkg_cat.CONSUMER_AND_SELF_DOMAINS
            if part_domains & set(record["vendor_domains"]):
                return True

        if watchlist is not None and watchlist.matchesEntry(
            cls._entryView(entry),
            target_key=record["key"],
            include_unscoped=include_unscoped,
            rules=wl_rules,
        ):
            return True
        return False

    safe_imap_logout = safeLogout
    imap_quote_raw = quoteRaw
    select_mailbox_with_uidvalidity = selectMailbox
    ensure_gmail_label_exists = ensureLabel
    batch_apply_gmail_label = applyLabel
    fetch_header_entries_for_uids = fetchHeaders
    bulk_index_mailbox_headers = indexHeaders
    match_index_entries_for_vendor = matchVendor
    has_reply_draft_in_index = hasReplyDraft
    imap_find_external_uids = findExternalUids
    imap_get_thread_ids_for_uids = threadIdsForUids
    bulk_sweep_vendor_domains_and_contacts = sweepDomains
    header_entry_matches_vendor = entryMatches
