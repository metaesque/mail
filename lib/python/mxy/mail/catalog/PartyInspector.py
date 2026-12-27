import datetime
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

from mxy.core import log  # ProgressColumn, TextTable
from mxy.mail import core  # Paths, ProjectConfig, StateStore
from mxy.mail import dispatch  # CallWorkflow
from mxy.mail import status  # DossierStitcher, SummaryStore

from .PackageCatalog import PackageCatalog

"""Counterparty directory formatter, single-record resolver, and inspector."""

"""Counterparty directory formatter, single-record resolver, and inspector."""

import datetime
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

from mxy.mail import core  # Paths, ProjectConfig, StateStore
from mxy.mail import dispatch  # CallWorkflow
from mxy.mail import status  # DossierStitcher, SummaryStore

from .PackageCatalog import PackageCatalog


class PartyInspector:
    """Formats counterparty directories, inspects timelines, and parks threads."""

    def __init__(
        self,
        paths: core.Paths,
        store: core.StateStore,
        config: Optional[core.ProjectConfig] = None,
    ) -> None:
        """Bind workspace path resolver, state store, config, and stitcher."""
        self.paths = paths
        self.store = store
        self.config = (
            config
            or getattr(store, "config", None)
            or core.ProjectConfig.load(
                paths.configPath, domain_project=paths.domain_project
            )
        )
        self.stitcher = status.DossierStitcher(paths, config=self.config)
        self.summary_store = status.SummaryStore(paths, config=self.config)

    @staticmethod
    def formatDirectory(
        records: Sequence[dict], project_slug: str = ""
    ) -> str:
        """Render grouped backtick-free directory of counterparties."""
        proj_lbl = f" for '{project_slug}'" if project_slug else ""
        if not records:
            return f"Available Counterparties{proj_lbl}: (none configured)"

        groups: Dict[str, List[dict]] = {}
        for rec in records:
            grp_key = str(rec.get("rfq_id") or "ungrouped")
            groups.setdefault(grp_key, []).append(rec)

        max_slug = max(
            (
                len(
                    str(
                        r.get("vendor_slug")
                        or r.get("slug")
                        or r.get("key")
                        or ""
                    )
                )
                for r in records
            ),
            default=16,
        )
        slug_w = max(min(max_slug, 32), 16)
        cols = [
            log.ProgressColumn("slug", label="Slug", width=slug_w),
            log.ProgressColumn("name", label="Counterparty", width=34),
            log.ProgressColumn("key", label="Key", width=36),
        ]

        lines: List[str] = [
            f"Available Counterparties{proj_lbl} "
            f"({len(records)} total - pass any slug, key, or regex "
            "via <vendor> or --only <regex>):"
        ]
        for grp_id, items in groups.items():
            tbl = log.TextTable(cols, title=f"[{grp_id}]", sep="  ")
            rows: List[Dict[str, str]] = []
            for rec in items:
                short_tok = str(
                    rec.get("vendor_slug")
                    or rec.get("slug")
                    or rec.get("key")
                    or ""
                )
                full_key = str(rec.get("key") or "")
                disp_name = str(rec.get("vendor_name") or full_key)
                rows.append(
                    {"slug": short_tok, "name": disp_name, "key": full_key}
                )
            lines.extend(f"  {ln}" for ln in tbl.renderLines(rows))
        return "\n".join(lines)

    @classmethod
    def resolveSingle(
        cls,
        records: Sequence[dict],
        query: Optional[str],
        project_slug: str = "",
        subcommand: str = "log",
    ) -> dict:
        """Resolve query to one counterparty record or raise ValueError."""
        proj = project_slug or "<project>"
        clean_q = str(query or "").strip()
        if not clean_q:
            directory = cls.formatDirectory(records, project_slug=proj)
            raise ValueError(
                "Pass a counterparty slug or regex via <vendor> or "
                f"--only <regex> (for example: rfq {proj} {subcommand} "
                f"<vendor>).\n\n{directory}"
            )

        matches = PackageCatalog.filterByRegex(records, clean_q)
        if len(matches) == 1:
            return matches[0]
        if len(matches) == 0:
            directory = cls.formatDirectory(records, project_slug=proj)
            raise ValueError(
                f"'{clean_q}' matched 0 counterparties in project '{proj}' "
                f"(must match exactly 1).\n\n{directory}"
            )

        exact = [
            m
            for m in matches
            if clean_q.lower()
            in {
                str(m.get("key") or "").lower(),
                str(m.get("vendor_slug") or "").lower(),
                str(m.get("slug") or "").lower(),
            }
        ]
        if len(exact) == 1:
            return exact[0]

        cand_lines = [
            f"  - {m.get('vendor_slug') or m.get('slug') or m['key']} : "
            f"{m.get('vendor_name', '')} (key: {m['key']})"
            for m in matches
        ]
        raise ValueError(
            f"'{clean_q}' matched {len(matches)} counterparties in project "
            f"'{proj}' (narrow your slug or pass full key):\n"
            + "\n".join(cand_lines)
        )

    @staticmethod
    def latestTargetId(
        t_st: Mapping[str, Any], call_logs: Sequence[dict]
    ) -> str:
        """Return latest actionable inbound Message-ID or call-log filename."""
        msgs = sorted(
            (
                m
                for m in (t_st.get("messages") or {}).values()
                if isinstance(m, dict)
            ),
            key=lambda m: float(m.get("timestamp") or 0.0),
        )
        real_in = [m for m in msgs if m.get("direction") == "VENDOR_INBOUND"]
        wade_out = [m for m in msgs if m.get("direction") == "WADE_OUTBOUND"]
        wade_ts = (
            float(wade_out[-1].get("timestamp") or 0.0) if wade_out else 0.0
        )
        in_ts = float(real_in[-1].get("timestamp") or 0.0) if real_in else 0.0
        unresp = [
            c
            for c in (call_logs or ())
            if float(c.get("timestamp") or 0.0) > wade_ts
        ]
        if unresp and (
            not real_in or float(unresp[-1].get("timestamp") or 0.0) >= in_ts
        ):
            return str(unresp[-1].get("filename") or "")
        if real_in:
            return str(real_in[-1].get("message_id") or "")
        if msgs:
            return str(msgs[-1].get("message_id") or "")
        return ""

    def ackParty(
        self,
        record: dict,
        state: dict,
        reason: str = "",
        unack: bool = False,
        now_str: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Mark counterparty thread COMPLETE_FOR_NOW or reopen when unack."""
        key = record["key"]
        t_st = core.StateStore.initThreadState(state, record)
        calls = core.StateStore.loadVendorLogs(
            self.paths.vendorThreadsDir / key
        )
        stamp = now_str or datetime.datetime.now().strftime(
            "%Y-%m-%d %H:%M:%S"
        )

        if unack:
            prev_target = t_st.pop("acked_target_id", None)
            t_st.pop("acked_at", None)
            t_st.pop("acked_reason", None)
            if t_st.get("status") == "COMPLETE_FOR_NOW":
                t_st["status"] = "VENDOR_REPLIED_ACTION_NEEDED"
            return {
                "action": "unacked",
                "key": key,
                "status": t_st["status"],
                "acked_target_id": prev_target or "",
            }

        target_id = self.latestTargetId(t_st, calls) or f"manual-ack-{key}"
        t_st["acked_target_id"] = target_id
        t_st["acked_at"] = stamp
        if str(reason or "").strip():
            t_st["acked_reason"] = str(reason).strip()
        t_st["status"] = "COMPLETE_FOR_NOW"
        return {
            "action": "acked",
            "key": key,
            "status": "COMPLETE_FOR_NOW",
            "acked_target_id": target_id,
            "acked_at": stamp,
        }

    @staticmethod
    def _lookupHydratedMsg(
        slim_msg: Mapping[str, Any], uid_dict: Mapping[str, Any]
    ) -> Mapping[str, Any]:
        """Locate full cached message with bodies/attachments in uid_cache."""
        uid_str = str(slim_msg.get("uid") or "").strip()
        if uid_str and isinstance(uid_dict.get(uid_str), Mapping):
            return uid_dict[uid_str]
        want_mid = str(slim_msg.get("message_id") or "").strip()
        if want_mid:
            for cand in uid_dict.values():
                if (
                    isinstance(cand, Mapping)
                    and str(cand.get("message_id") or "").strip() == want_mid
                ):
                    return cand
        return slim_msg

    def _renderPartyHeader(
        self,
        record: dict,
        t_st: dict,
        eff_st: str,
        thrids: List[str],
        thread_md_path: Path,
    ) -> List[str]:
        """Render top metadata block for formatDetail."""
        key = record["key"]
        gmail_url = dispatch.CallWorkflow.gmailThreadUrl(
            record, t_st, gmail_user=self.config.gmail_user
        )
        deliv = list(t_st.get("delivered_emails") or [])
        attempted = list(t_st.get("attempted_emails") or [])
        bounced = dict(t_st.get("bounced_emails") or {})
        cfg_emails = list(record.get("configured_emails") or [])
        domains = list(record.get("vendor_domains") or [])
        bad_all = list(bounced.keys()) + list(record.get("bad_emails") or [])
        short_slug = record.get("vendor_slug") or record.get("slug") or key
        cat_lbl = (
            f"{record.get('rfq_id')} "
            f"({record.get('primary_category', 'vendor')} | "
            f"mode={record.get('mode', 'rfq')})"
        )
        sender_lbl = record.get("sender_company", self.config.report_title)

        lines: List[str] = [
            "=" * 92,
            f"COUNTERPARTY RECORD: {record.get('vendor_name', key)}",
            "=" * 92,
            f"  Record Key        : {key}",
            f"  Short Slug        : {short_slug}",
            f"  Category / Mode   : {cat_lbl}",
            f"  Sender Entity     : {sender_lbl}",
            f"  Current Status    : {eff_st}",
        ]
        if t_st.get("acked_target_id"):
            ack_r = (
                f" ({t_st['acked_reason']})"
                if t_st.get("acked_reason")
                else ""
            )
            lines.append(
                f"  Parked / Acked    : {t_st['acked_target_id']} at "
                f"{t_st.get('acked_at', 'unknown')}{ack_r}"
            )
        md_rel = self.paths.formatRel(thread_md_path)
        md_tag = (
            " (exists)" if thread_md_path.is_file() else " (not yet written)"
        )
        cc_lbl = record.get("effective_cc") or "None"
        to_lbl = ", ".join(cfg_emails) or "None"
        deliv_lbl = ", ".join(deliv) or "None"
        thrid_lbl = ", ".join(thrids) or "None"
        lines.extend(
            [
                f"  Configured To     : {to_lbl} (Cc: {cc_lbl})",
                f"  Delivered Emails  : {deliv_lbl} "
                f"({len(deliv)}/{len(attempted)} attempted)",
                f"  Bounced / Bad     : {', '.join(bad_all) or 'None'}",
                f"  Tracked Domains   : {', '.join(domains) or 'None'}",
                f"  Phones            : {record.get('phones') or '—'}",
                f"  Gmail Thread IDs  : {thrid_lbl} "
                f"({len(thrids)} Gmail thread(s) merged)",
                f"  Gmail Web Link    : {gmail_url}",
                f"  Local Transcript  : {md_rel}{md_tag}",
            ]
        )
        if record.get("opsec_note"):
            lines.append(f"  OPSEC Note        : {record['opsec_note']}")
        return lines

    @staticmethod
    def _renderCorpusMeta(freshness: Mapping[str, Any]) -> List[str]:
        """Render backtick-free watermark freshness and 5-file sibling lines."""
        sub_id = str(freshness.get("last_substantive_node_id") or "NONE")
        ana_id = str(freshness.get("last_analyzed_node_id") or "NONE")
        verdict = str(freshness.get("freshness") or "EMPTY")
        needs = "yes" if freshness.get("needs_synthesis") else "no"
        sibs = freshness.get("siblings") or {}
        ordered = list(core.Paths.SIBLING_FILENAMES)
        if sibs.get("context.md"):
            ordered.insert(0, "context.md")
        sib_str = ", ".join(
            f"{name}={'yes' if sibs.get(name) else 'no'}" for name in ordered
        )
        return [
            f"  Corpus Freshness  : {verdict} "
            f"(last_substantive_node_id={sub_id} | "
            f"last_analyzed_node_id={ana_id} | needs_synthesis={needs})",
            f"  5-File Siblings   : {sib_str}",
        ]

    @staticmethod
    def _renderSummarySection(sum_entry: Any) -> List[str]:
        """Render the running across-all-emails summary subsection."""
        if not (
            isinstance(sum_entry, Mapping)
            and sum_entry.get("status_headline")
        ):
            return [
                "ACROSS-ALL-EMAILS SUMMARY: "
                "(none saved yet in thread_summaries.json)"
            ]
        hops = int(sum_entry.get("incremental_hops") or 0)
        max_hops = status.SummaryStore.MAX_INCREMENTAL_HOPS
        through = sum_entry.get("through_message_id") or "NONE"
        lines = [
            f"ACROSS-ALL-EMAILS SUMMARY ("
            f"Updated: {sum_entry.get('updated_at', '—')} | "
            f"Through Message-ID: {through} | "
            f"Hops: {hops}/{max_hops}):",
            f"  Headline: {sum_entry['status_headline']}",
        ]
        for f_key, f_lbl in (
            ("confirmed_facts", "Confirmed Facts"),
            ("quoted_options", "Quoted Options"),
            ("rejected_scope", "Rejected / Excluded"),
            ("open_questions", "Open Questions"),
        ):
            vals = [
                str(v).strip()
                for v in (sum_entry.get(f_key) or [])
                if str(v).strip()
            ]
            if vals:
                lines.append(f"  {f_lbl}:")
                lines.extend(f"    - {v}" for v in vals)
        return lines

    @classmethod
    def _renderDossierAndSummary(
        cls,
        key: str,
        quotes: Mapping[str, Any],
        contacts: Mapping[str, Any],
        sum_entry: Optional[Mapping[str, Any]],
        layer_a: Optional[Mapping[str, Any]] = None,
    ) -> List[str]:
        """Render quote entry, outreach dossier, Layer-A, and summary blocks."""
        clean = status.DossierStitcher.sanitizeText
        lines: List[str] = []
        q_entry = quotes.get(key)
        if isinstance(q_entry, Mapping) and q_entry:
            scope = clean(q_entry.get("quote_scope", "full"))
            lead = clean(q_entry.get("lead_time_weeks", "—"))
            lines.extend(
                [
                    "",
                    "QUOTE LEDGER ENTRY:",
                    "  Quoted Price Raw  : "
                    f"{clean(q_entry.get('quoted_price_raw', '—'))}",
                    f"  Scope / Lead Time : {scope} | {lead} wks",
                    f"  Notes             : {clean(q_entry.get('notes', '—'))}",
                ]
            )
        c_entry = contacts.get(key)
        if isinstance(c_entry, Mapping) and c_entry:
            lines.extend(["", "OUTREACH DOSSIER:"])
            for fact in c_entry.get("facts") or ():
                lines.append(f"  * Fact: {clean(fact)}")
            if c_entry.get("next_steps"):
                lines.append(f"  * Next Steps: {clean(c_entry['next_steps'])}")

        la_quotes = list((layer_a or {}).get("quotes") or ())
        la_facts = list((layer_a or {}).get("facts") or ())
        if la_quotes or la_facts:
            lines.extend(["", "LAYER-A ANALYSIS RECORDS (analysis.md):"])
            for q_txt in la_quotes[:6]:
                lines.append(f"  * Quote: {clean(q_txt)}")
            for f_txt in la_facts[:6]:
                lines.append(f"  * Fact: {clean(f_txt)}")

        lines.append("")
        lines.extend(
            clean(ln) for ln in cls._renderSummarySection(sum_entry)
        )
        return lines

    @classmethod
    def _renderEmailTimeline(
        cls,
        slim_msgs: Sequence[dict],
        thrids: Sequence[str],
        uid_dict: Mapping[str, Any],
        include_bodies: bool,
    ) -> List[str]:
        """Render chronological synced email list and optional full bodies."""
        lines = [
            "",
            f"SYNCED EMAIL MESSAGES ({len(slim_msgs)} message(s) across "
            f"{len(thrids)} Gmail thread(s)):",
        ]
        if not slim_msgs:
            lines.append("  (0 synced emails on this record)")
            return lines

        for idx, sm in enumerate(slim_msgs, 1):
            hyd = cls._lookupHydratedMsg(sm, uid_dict)
            atts = hyd.get("attachments") or sm.get("attachments") or []
            att_names = [
                str(a.get("filename") or "")
                for a in atts
                if isinstance(a, Mapping)
            ]
            att_tail = (
                f" | Attachments: {', '.join(att_names)}"
                if att_names
                else ""
            )
            cc_tail = f" (Cc: {sm.get('cc')})" if sm.get("cc") else ""
            lines.append(
                f"  [{idx:02d}] {sm.get('date', '—')} | "
                f"{sm.get('direction', '—')}\n"
                f"       From      : {sm.get('from', '—')}\n"
                f"       To        : {sm.get('to', '—')}{cc_tail}\n"
                f"       Subject   : {sm.get('subject', '—')}\n"
                f"       Message-ID: {sm.get('message_id', '—')}{att_tail}"
            )
            if include_bodies:
                body_txt = str(
                    hyd.get("delta_body") or hyd.get("full_body") or ""
                ).strip()
                if body_txt:
                    lines.append("       --- Body ---")
                    lines.extend(
                        f"       {ln}" for ln in body_txt.splitlines()
                    )
                for att in atts:
                    ext_txt = (
                        str(att.get("extracted_text") or "").strip()
                        if isinstance(att, Mapping)
                        else ""
                    )
                    if ext_txt:
                        lines.append(
                            "       --- Attachment: "
                            f"{att.get('filename', '')} ---"
                        )
                        lines.extend(
                            f"       {ln}" for ln in ext_txt.splitlines()
                        )
        return lines

    @staticmethod
    def _renderCallNotes(call_logs: Sequence[dict]) -> List[str]:
        """Render logged call and meeting notes footer section."""
        lines = [
            "",
            f"LOGGED CALL / MEETING NOTES ({len(call_logs)} entry(s)):",
        ]
        if not call_logs:
            lines.append("  (0 logged call notes)")
        else:
            for c_idx, entry in enumerate(call_logs, 1):
                lines.append(
                    f"  [Call {c_idx:02d}] {entry.get('date', '—')} "
                    f"({entry.get('filename', '')}):"
                )
                lines.extend(
                    f"    {c_ln}"
                    for c_ln in str(entry.get("text") or "").splitlines()
                )
        lines.append("=" * 92)
        return lines

    def resolveTranscriptPath(self, rfq_key: str) -> Path:
        """Return transcript.md when present, else legacy thread.md fallback."""
        canon_p = self.paths.transcriptPath(rfq_key)
        if canon_p.is_file():
            return canon_p
        legacy_p = self.paths.threadPath(rfq_key)
        if legacy_p.is_file():
            return legacy_p
        return canon_p

    def readTranscript(self, rfq_key: str) -> str:
        """Read transcript.md text with fallback to legacy thread.md."""
        target = self.resolveTranscriptPath(rfq_key)
        if not target.is_file():
            return ""
        return target.read_text(encoding="utf-8", errors="replace")

    def formatDetail(
        self,
        record: dict,
        state: dict,
        uid_cache: Optional[dict] = None,
        ledger: Optional[dict] = None,
        contacts_ledger: Optional[dict] = None,
        summaries_payload: Optional[dict] = None,
        include_bodies: bool = False,
    ) -> str:
        """Render complete multi-thread metadata, summary, emails, and calls."""
        key = record["key"]
        t_st = core.StateStore.initThreadState(state, record)
        eff_st = core.StateStore.offlineStatus(state, key, t_st)
        vendor_folder = self.paths.vendorThreadsDir / key
        call_logs = core.StateStore.loadVendorLogs(vendor_folder)
        thrids = [
            str(t) for t in (t_st.get("gm_thrids") or []) if str(t).strip()
        ]
        uid_dict: Mapping[str, Any] = (
            (uid_cache.get("uids") or {})
            if isinstance(uid_cache, Mapping)
            else {}
        )
        quotes = (
            (ledger.get("quotes") or {}) if isinstance(ledger, Mapping) else {}
        )
        contacts = (
            (contacts_ledger.get("entries") or {})
            if isinstance(contacts_ledger, Mapping)
            else {}
        )
        sum_entry = self.summary_store.resolveEntry(key, summaries_payload)
        layer_a = self.summary_store.readAnalysisFacts(key)
        freshness = self.stitcher.inspectFreshness(key, t_state=t_st)
        slim_msgs = sorted(
            (
                m
                for m in (t_st.get("messages") or {}).values()
                if isinstance(m, dict)
            ),
            key=lambda m: float(m.get("timestamp") or 0.0),
        )

        lines = [
            status.DossierStitcher.sanitizeText(ln)
            for ln in self._renderPartyHeader(
                record, t_st, eff_st, thrids, self.resolveTranscriptPath(key)
            )
        ]
        lines.extend(self._renderCorpusMeta(freshness))
        lines.extend(
            self._renderDossierAndSummary(
                key, quotes, contacts, sum_entry, layer_a=layer_a
            )
        )
        lines.extend(
            self._renderEmailTimeline(
                slim_msgs, thrids, uid_dict, include_bodies
            )
        )
        lines.extend(self._renderCallNotes(call_logs))
        return "\n".join(lines)

    resolve_transcript_path = resolveTranscriptPath
    read_transcript = readTranscript
