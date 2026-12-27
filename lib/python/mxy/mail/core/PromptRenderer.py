import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from mxy.core import log  # ProgressColumn, TextTable
from mxy.mail import catalog  # PackageCatalog
from mxy.mail import message  # HtmlRenderer, SidecarWriter
from mxy.mail import status  # DossierStitcher, QuoteClassifier, Reporter, SummaryStore

from .Paths import Paths
from .ProjectConfig import ProjectConfig
from .PromptCatalog import PromptCatalog
from .StateStore import StateStore

"""Markdown quote ledger, status/bounce report, and draft prompt renderer."""

"""Markdown quote ledger, status/bounce report, and draft prompt renderer."""

import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from mxy.mail import catalog  # PackageCatalog
from mxy.mail import message  # HtmlRenderer, SidecarWriter
from mxy.mail import status  # DossierStitcher, QuoteClassifier, Reporter, SummaryStore

from .Paths import Paths
from .ProjectConfig import ProjectConfig
from .PromptCatalog import PromptCatalog
from .StateStore import StateStore


class PromptRenderer:
    """Renders RFQ Markdown ledgers, dashboards, alert boxes, and prompts."""

    CUR = "\x24"

    def __init__(
        self,
        paths: Paths,
        store: Optional[StateStore] = None,
        config: Optional[ProjectConfig] = None,
        prompt_catalog: Optional[PromptCatalog] = None,
    ) -> None:
        """Bind workspace paths, state store, project config, and sidecars."""
        self.paths = paths
        self.config = (
            config
            or getattr(store, "config", None)
            or ProjectConfig.load(
                paths.configPath, domain_project=paths.domain_project
            )
        )
        self.store = store or StateStore(paths, config=self.config)
        self.prompt_catalog = (
            prompt_catalog
            or getattr(self.store, "prompt_catalog", None)
            or PromptCatalog(paths)
        )
        self.sidecars = message.SidecarWriter(paths=paths)
        self.stitcher = status.DossierStitcher(paths, config=self.config)

    @staticmethod
    def _partialBomBaseline(
        record: dict, item_quotes: Dict[int, float]
    ) -> Optional[Tuple[float, List[int]]]:
        """Return sum of predicted BOM baselines for quoted partial items."""
        bom_items = record.get("bom_items") or []
        if not bom_items:
            return None
        pred_by_num: Dict[int, float] = {}
        for it in bom_items:
            p_amt = it.get("predicted_amount")
            if (
                isinstance(p_amt, (int, float))
                and not isinstance(p_amt, bool)
                and p_amt > 0
            ):
                pred_by_num[int(it["item_num"])] = float(p_amt)
        nums = (
            sorted(item_quotes.keys())
            if item_quotes
            else list(record.get("scoped_item_numbers") or [])
        )
        if not nums or any(n not in pred_by_num for n in nums):
            return None
        return sum(pred_by_num[n] for n in nums), nums

    @classmethod
    def _formatQuoteCells(
        cls, record: dict, q: Optional[dict], base_amt: float, cur: str
    ) -> Tuple[str, str, str, str, str]:
        """Format raw price, numeric price, delta, lead time, and notes cells."""
        esc = message.HtmlRenderer.escapeMdCell
        if not q:
            wait = "*Awaiting Proposal*" if cur == "CAD" else "*Awaiting Quote*"
            raw_p = (
                "*External Thread*" if record.get("external_thread") else wait
            )
            return raw_p, "—", "—", "—", "—"

        q_scope = status.QuoteClassifier.inferScope(record, q, currency=cur)
        item_q = status.QuoteClassifier.itemQuotesMap(record, q, currency=cur)
        raw_p = esc(q.get("quoted_price_raw", "Pending"))
        val = status.QuoteClassifier.numericQuote(q, currency=cur)
        if val is None and item_q:
            val = sum(item_q.values())

        if val is not None and q_scope == "partial":
            val_str = f"{cls.CUR}{val:,.0f} {cur} (Partial)"
            part_base = cls._partialBomBaseline(record, item_q)
            if part_base is not None:
                p_sum, i_nums = part_base
                delta_str = f"{val - p_sum:+,.0f} {cur} (vs. Item {i_nums})"
            else:
                delta_str = "— (Partial Scope)"
        elif val is not None and base_amt > 0 and q_scope != "declined":
            val_str = f"{cls.CUR}{val:,.0f} {cur}"
            delta_str = f"{val - base_amt:+,.0f} {cur}"
        elif val is not None:
            val_str = f"{cls.CUR}{val:,.0f} {cur}"
            delta_str = "— (Declined)" if q_scope == "declined" else "—"
        else:
            val_str, delta_str = "—", "—"

        if cur == "CAD":
            lt = esc(
                str(
                    q.get("lead_time_weeks") or q.get("timeline") or "—"
                ).strip()
            )
        else:
            lt_v = str(q.get("lead_time_weeks", "—")).strip()
            lt = esc(lt_v) if "wk" in lt_v.lower() else f"{esc(lt_v)} wks"
        return raw_p, val_str, delta_str, lt, esc(q.get("notes", "—"))

    def writeQuotesVsBom(self, ledger: dict, records: List[dict]) -> Path:
        """Persist vendor_quotes_ledger.json and render VENDOR_QUOTES_VS_BOM.md."""
        ledger["last_updated"] = datetime.datetime.now().strftime(
            "%Y-%m-%d %H:%M:%S"
        )
        StateStore.saveJsonAtomic(self.paths.quotesLedgerPath, ledger)

        bom_records = [r for r in records if not StateStore.isOutreach(r)]
        esc = message.HtmlRenderer.escapeMdCell
        cfg = self.config
        is_cad = cfg.currency == "CAD"
        cur = "CAD" if is_cad else "USD"
        heading = cfg.quotes_report_heading or (
            f"{cfg.report_title} Vendor Proposal & Quote Comparison Ledger"
            if is_cad
            else f"{cfg.report_title} Master Vendor Quote-to-BOM Comparison Ledger"
        )
        lines = [f"# {heading}", f"* **Last Updated:** {ledger['last_updated']}"]
        if is_cad:
            lines.extend(
                [
                    "* **Currency:** CAD (Coordination fees separated from pass-through event rentals where itemized)\n",
                    "| Package & Scope | Budget Benchmark (CAD) | Vendor Name | Quoted Fee / Tiers (Raw) | Benchmark Compare (CAD) | Delta vs. Benchmark (CAD) | Timeline / Availability | Notes & Travel Overhead |",
                    "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
                ]
            )
        else:
            lines.extend(
                [
                    f"* **FX Conversion Assumption:** {cfg.fx_cad_per_usd:.2f} CAD / 1.00 USD\n",
                    "| RFQ Package & BOM IDs | Active BOM Baseline (USD Base) | Vendor Name | Quoted Price (Raw) | Quoted Equiv (USD) | Delta vs. BOM (USD) | Lead Time (Wks) | Tariff / Stock Notes |",
                    "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
                ]
            )
        for rec in bom_records:
            meta = catalog.PackageCatalog.bomMeta(rec, config=cfg)
            base_amt = float(
                (meta.get("baseline_cad") if is_cad else meta.get("baseline_usd"))
                or 0
            )
            base_cell = (
                f"{self.CUR}{base_amt:,.0f} CAD"
                if is_cad
                else f"{self.CUR}{base_amt:,.0f}"
            )
            q = (ledger.get("quotes") or {}).get(rec["key"])
            raw_p, val_s, delta_s, lt, notes = self._formatQuoteCells(
                rec, q, base_amt, cur
            )
            v_name = esc(rec.get("vendor_name", rec["key"]))
            lines.append(
                f"| **`{rec['rfq_id']}`** ({esc(meta['bom_ids'])}) | {base_cell} | "
                f"{v_name} | {raw_p} | {val_s} | {delta_s} | {lt} | {notes} |"
            )

        md_out = self.paths.quotesVsBomPath
        md_out.parent.mkdir(parents=True, exist_ok=True)
        md_out.write_text("\n".join(lines) + "\n", encoding="utf-8")
        refresh_fn = getattr(
            self.store, "refreshContactsSummary", None
        ) or getattr(self.store, "maybe_refresh_contacts_summary")
        refresh_fn(records)
        return md_out

    def writeDashboard(self, records: List[dict], state: dict) -> Path:
        """Write STATUS_DASHBOARD.md and refresh CONTACTS_SUMMARY.md."""
        esc = message.HtmlRenderer.escapeMdCell
        lines = [
            f"# {self.config.report_title} Vendor & External Thread Status Dashboard",
            f"* **Last Synced:** {state.get('last_sync', 'Never')}",
            f"* **Gmail Label:** `{self.config.gmail_label}`\n",
            "| # | Thread Key | Category | Counterparty Name | Sender Entity | Status | Active / Attempted | Bounced | Latest Activity |",
            "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
        ]
        for idx, rec in enumerate(records, 1):
            t_st = StateStore.initThreadState(state, rec)
            st_lbl = esc(StateStore.offlineStatus(state, rec["key"], t_st))
            cat_lbl = esc(rec.get("primary_category") or "vendor")
            msgs = sorted(
                (t_st.get("messages") or {}).values(),
                key=lambda x: float(x.get("timestamp") or 0),
            )
            last_date = msgs[-1].get("date", "—") if msgs else "—"
            deliv_cnt = len(t_st.get("delivered_emails", []))
            att_cnt = len(t_st.get("attempted_emails", []))
            bounced_keys = list((t_st.get("bounced_emails") or {}).keys())
            b_str = esc(", ".join(bounced_keys)) if bounced_keys else "0"
            v_name = esc(rec.get("vendor_name", rec["key"]))
            sender_co = esc(
                rec.get("sender_company", self.config.report_title)
            )
            lines.append(
                f"| {idx:02d} | `{rec['key']}` | `{cat_lbl}` | {v_name} | "
                f"{sender_co} | **{st_lbl}** | {deliv_cnt}/{att_cnt} | "
                f"{b_str} | {last_date} |"
            )
        out = self.paths.dashboardPath
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text("\n".join(lines) + "\n", encoding="utf-8")
        refresh_fn = getattr(
            self.store, "refreshContactsSummary", None
        ) or getattr(self.store, "maybe_refresh_contacts_summary")
        refresh_fn(records, state=state)
        return out

    def writeBounceReport(self, records: List[dict], state: dict) -> Path:
        """Write BOUNCE_REPORT.md in project/data/rfq."""
        esc = message.HtmlRenderer.escapeMdCell
        lines = [
            f"# {self.config.report_title} Vendor Email Bounce-Back & Reachability Report",
            f"* **Last Synced:** {state.get('last_sync', 'Never')}\n",
            "| # | RFQ Key | Vendor / Counterparty | Reachability Status | Active Emails | Bounced / Bad Emails | Phone for Follow-Up |",
            "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
        ]
        for idx, rec in enumerate(records, 1):
            t_st = StateStore.initThreadState(state, rec)
            st = esc(StateStore.offlineStatus(state, rec["key"], t_st))
            deliv = esc(", ".join(t_st.get("delivered_emails", [])) or "—")
            bounced = t_st.get("bounced_emails", {})
            b_str = (
                esc("; ".join(f"{k} ({v})" for k, v in bounced.items()))
                if bounced
                else "—"
            )
            v_name = esc(rec.get("vendor_name", rec["key"]))
            phones = esc(rec.get("phones", "—"))
            lines.append(
                f"| {idx:02d} | `{rec['key']}` | {v_name} | **{st}** | "
                f"{deliv} | {b_str} | {phones} |"
            )
        out = self.paths.bounceReportPath
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return out

    @staticmethod
    def _collectAlertBuckets(
        records: Sequence[dict], state: dict
    ) -> Dict[str, List[Any]]:
        """Partition records into unreached, queued, staged, and unsent buckets."""
        buckets: Dict[str, List[Any]] = {
            "need_email": [],
            "queued": [],
            "staged": [],
            "unsent": [],
            "portal": [],
            "ext_unmatched": [],
        }
        for rec in records:
            t_st = StateStore.initThreadState(state, rec)
            eff_st = StateStore.offlineStatus(state, rec["key"], t_st)
            is_out = StateStore.isOutreach(rec)
            if rec.get("external_thread"):
                if eff_st == "EXTERNAL_NO_MATCH":
                    buckets["ext_unmatched"].append(rec)
                continue
            if is_out and not rec.get("has_initial_outreach"):
                continue

            bounced = t_st.get("bounced_emails", {})
            attempted = set(t_st.get("attempted_emails", []))
            delivered = set(t_st.get("delivered_emails", []))
            configured = set(rec.get("configured_emails") or [])
            new_to_send = sorted(configured - attempted)

            if eff_st == "BOUNCED_UNREACHED":
                buckets["need_email"].append((rec, bounced))
            elif eff_st == "BOUNCED_REPLACEMENT_QUEUED":
                buckets["queued"].append((rec, bounced, new_to_send))
            elif eff_st == "DRAFT_STAGED":
                buckets["staged"].append((rec, configured))
            elif eff_st == "NOT_SENT":
                if configured:
                    buckets["unsent"].append((rec, configured))
                elif not is_out:
                    buckets["portal"].append(rec)
            elif (
                new_to_send
                and not delivered
                and not StateStore.isThreadActive(t_st)
            ):
                buckets["queued"].append((rec, bounced, new_to_send))
        return buckets

    def _printAlertSections(self, buckets: Dict[str, List[Any]]) -> None:
        """Print non-empty alert sections as aligned TextTable blocks."""
        sections: List[Tuple[str, List[Dict[str, str]]]] = []
        if buckets["need_email"]:
            cnt = len(buckets["need_email"])
            rows = [
                {
                    "key": r["key"],
                    "detail": (
                        f"{r.get('vendor_name', r['key'])} | Failed: "
                        + "; ".join(f"{k} ({v})" for k, v in bounced.items())
                        + f" | Phone: {r.get('phones', '—')}"
                    ),
                }
                for r, bounced in buckets["need_email"]
            ]
            sections.append(
                (f"CRITICAL -- {cnt} COUNTERPARTY(S) UNREACHED & NEED A NEW EMAIL", rows)
            )
        if buckets["queued"]:
            cnt = len(buckets["queued"])
            rows = [
                {"key": r["key"], "detail": f"Will send to: {', '.join(new_to)}"}
                for r, _, new_to in buckets["queued"]
            ]
            sections.append(
                (f"READY TO SEND -- {cnt} COUNTERPARTY(S) HAVE REPLACEMENT EMAILS QUEUED", rows)
            )
        if buckets["staged"]:
            cnt = len(buckets["staged"])
            rows = [
                {"key": r["key"], "detail": ", ".join(sorted(cfg_set))}
                for r, cfg_set in buckets["staged"]
            ]
            sections.append(
                (f"STAGED IN GMAIL DRAFTS -- {cnt} PACKAGE(S) READY FOR REVIEW / SEND", rows)
            )
        if buckets["unsent"]:
            cnt = len(buckets["unsent"])
            rows = [
                {"key": r["key"], "detail": ", ".join(sorted(cfg_set))}
                for r, cfg_set in buckets["unsent"]
            ]
            sections.append(
                (f"NOT YET SENT -- {cnt} PACKAGE(S) AWAITING INITIAL STAGE/SEND", rows)
            )
        if buckets["portal"]:
            rows = [
                {"key": r["key"], "detail": str(r.get("phones", "—"))}
                for r in buckets["portal"]
            ]
            sections.append(
                (f"PHONE / WEB-PORTAL INTAKE REQUIRED ({len(buckets['portal'])} VENDOR(S))", rows)
            )
        if buckets["ext_unmatched"]:
            cnt = len(buckets["ext_unmatched"])
            rows = [
                {
                    "key": r["key"],
                    "detail": (
                        f"Label '{self.config.gmail_label}' or query: "
                        f"{r.get('thread_query', '')}"
                    ),
                }
                for r in buckets["ext_unmatched"]
            ]
            sections.append(
                (f"EXTERNAL THREADS WITH 0 MATCHING MESSAGES ({cnt})", rows)
            )

        cols = [
            log.ProgressColumn("key", label="Counterparty", width=36),
            log.ProgressColumn("detail", label="Action / Details", width=50),
        ]
        for heading, rows in sections:
            tbl = log.TextTable(cols, title=heading, sep="  ")
            print("")
            print(tbl.render(rows))

    def printAlertBox(self, records: List[dict], state: dict) -> None:
        """Print actionable terminal summary of unreached, staged, or unsent items."""
        buckets = self._collectAlertBuckets(records, state)
        if not any(buckets.values()):
            return
        slug = self.config.project_slug
        print("\n" + "=" * 88)
        print(
            f"ACTIONABLE DISPATCH & REACHABILITY SUMMARY ({self.config.report_title})"
        )
        print("=" * 88)
        self._printAlertSections(buckets)
        if buckets["need_email"] or buckets["portal"]:
            print(
                f"\nNext: run rfq {slug} calls (or rfq {slug} calls -i) "
                "for phone scripts and logging."
            )
        if buckets["queued"] or buckets["unsent"]:
            print(
                f"\nNext: run rfq {slug} stage (stage initial drafts in Gmail Drafts) "
                f"or rfq {slug} send (interactive 'SEND {slug.upper()}' lock)."
            )
        elif buckets["staged"]:
            print(
                f"\nNext: review/send staged drafts in Gmail UI "
                f"(or run rfq {slug} sync once sent)."
            )
        print("=" * 88)

    def printStatusTable(
        self,
        records: List[dict],
        state: dict,
        ledger: dict,
        stalled_days: int = 5,
        include_flat: bool = False,
    ) -> None:
        """Print hierarchical per-category status and Predicted-vs-Quoted report."""
        status.Reporter(
            self.paths, self.store, config=self.config
        ).printReport(
            records,
            state,
            ledger,
            stalled_days=stalled_days,
            include_flat=include_flat,
        )

    def _renderThreadType(
        self, rec: dict, is_out: bool, omit_ref: bool
    ) -> str:
        """Format thread-type metadata line for PENDING_DRAFT_PROMPT.md."""
        cfg = self.config
        key = rec["key"]
        if is_out:
            prim = rec.get("primary_category") or "advisor"
            roles_s = ", ".join(rec.get("roles") or [prim])
            nda_s = "NDA" if rec.get("nda_signed") else "Pre-NDA"
            pid_s = (
                f" | Person ID: {rec['person_id']}"
                if rec.get("person_id")
                else ""
            )
            s_disp = rec.get("sender_display", cfg.sender_display)
            return (
                f"STAKEHOLDER OUTREACH THREAD (Category: {prim} | "
                f"Roles: {roles_s} | OPSEC: T{rec.get('opsec_tier', 2)} "
                f"({nda_s}){pid_s} | From: {s_disp} -- "
                f"Omit synthetic {cfg.ref_label} footer)"
            )
        if omit_ref:
            return (
                f"EXTERNAL ORGANIC THREAD (Omit synthetic {cfg.ref_label} footer)"
            )
        return f"Standard RFQ ({rec.get('rfq_ref_id', key)})"

    def _renderThreadMeta(
        self,
        idx: int,
        total: int,
        rec: dict,
        all_msgs: Sequence[dict],
        state: dict,
        win: Dict[str, Any],
    ) -> List[str]:
        """Render per-thread header, OPSEC bans, BOM baseline, and scope lines."""
        cfg = self.config
        key = rec["key"]
        is_ext = rec.get("external_thread", False)
        is_out = StateStore.isOutreach(rec)
        omit_ref = bool(rec.get("omit_ref_footer", is_ext or is_out))
        meta = catalog.PackageCatalog.bomMeta(rec, config=cfg)
        t_st = StateStore.initThreadState(state, rec)
        latest_subj = (
            all_msgs[-1]["subject"] if all_msgs else rec.get("subject", "")
        )
        active_addrs = ", ".join(t_st.get("delivered_emails", [])) or rec.get(
            "to", ""
        )
        eng = rec.get("engineering_notes") or rec.get(
            "v10_engineering_notes", ""
        )

        out = [
            f"## THREAD #{idx} OF {total}: {key} -- "
            f"{rec.get('vendor_name', key)} ({rec.get('sender_company', cfg.report_title)})",
            f"* **Thread Type:** {self._renderThreadType(rec, is_out, omit_ref)}",
        ]
        if rec.get("opsec_note"):
            out.append(
                f"* **Thread-Specific OPSEC / Privilege Note:** **{rec['opsec_note']}**"
            )
        if rec.get("forbidden_outbound_substrings"):
            bans = ", ".join(str(t) for t in rec["forbidden_outbound_substrings"])
            out.append(f"* **Active Outbound Substring Bans:** {bans}")
        if not is_out or rec.get("bom_meta_override"):
            if cfg.currency == "CAD":
                b_cad = meta.get("baseline_cad") or 0
                out.append(
                    f"* **Scope & Budget Benchmark:** {meta['bom_ids']} -- "
                    f"**{self.CUR}{b_cad:,.0f} CAD Benchmark** ({meta['desc']})"
                )
            else:
                out.append(
                    f"* **BOM Mapping & Baseline:** {meta['bom_ids']} -- "
                    f"**{self.CUR}{meta['baseline_usd']:,.0f} USD Base** ({meta['desc']})"
                )
        if eng:
            lbl = (
                "Stakeholder & Relationship Context"
                if is_out
                else (
                    "Planning & Logistics Context"
                    if cfg.currency == "CAD"
                    else "Engineering & Commercial Context"
                )
            )
            out.append(f"* **{lbl}:** {eng}")
        anchor = win["latest_message_id"] or "NONE"
        mode_s = (
            f"INCREMENTAL ({win['reason']})"
            if win["mode"] == "incremental"
            else f"FULL_HISTORY_RECOMPUTE ({win['reason']})"
        )
        out.extend(
            [
                f"* **Active Counterparty Contacts:** {active_addrs} | "
                f"Default Cc: {rec.get('effective_cc', '')} | {rec.get('phones', '—')}",
                f"* **Active Thread Subject:** {latest_subj}",
                f"* **Latest Synced Message-ID (through_message_id):** {anchor} | "
                f"**Prompt History Mode:** {mode_s}",
            ]
        )
        if rec.get("vendor_items") and not is_ext and not is_out:
            out.append("* **Scope Items Configured for This Package:**")
            out.extend(f"  - {it}" for it in rec["vendor_items"])
        return out

    @staticmethod
    def _renderThreadBody(
        win: Dict[str, Any],
        unresponded_logs: Sequence[dict],
        rfq_key: str = "",
        sidecars: Optional[message.SidecarWriter] = None,
        stitcher: Optional[status.DossierStitcher] = None,
    ) -> List[str]:
        """Render running summary, Layer-A records, messages, and call logs."""
        out = list(
            status.SummaryStore.formatPromptLines(win["summary_for_prompt"], win)
        )
        if stitcher is not None and rfq_key:
            out.extend(stitcher.formatLayerALines(rfq_key))
        msgs = win["messages_for_prompt"]
        writer = sidecars or message.SidecarWriter()
        if msgs:
            out.append(
                "\n### 🔥 NEW EMAIL MESSAGE(S) SINCE RUNNING SUMMARY:"
                if win["mode"] == "incremental"
                else "\n### 🔥 EMAIL MESSAGE(S) FOR ANALYSIS & REPLY:"
            )
            for msg in msgs:
                who = (
                    "📥 COUNTERPARTY INBOUND"
                    if msg["direction"] == "VENDOR_INBOUND"
                    else "📤 WADE SENT"
                )
                cc_s = f" | Cc: `{msg['cc']}`" if msg.get("cc") else ""
                mid = str(msg.get("message_id") or "")
                out.append(
                    f"#### {who} (From: `{msg['from']}` | To: `{msg['to']}`{cc_s} | "
                    f"Date: {msg['date']} | Message-ID: `{mid}`)"
                )
                out.extend(["```text", msg["delta_body"], "```"])
                for att in msg.get("attachments", []):
                    att_lines, _ = writer.renderBlock(
                        rfq_key, att, message_id=mid, use_workspace_rel=True
                    )
                    out.extend(att_lines)
        elif win["mode"] == "incremental":
            out.append(
                "\n*No new emails since `through_message_id`; see logged call/note entry below.*"
            )

        if unresponded_logs:
            out.append(
                "\n### 📞 LOGGED CALL / NOTE TRANSCRIPT(S) AWAITING FOLLOW-UP:"
            )
            for entry in unresponded_logs:
                out.append(
                    f"#### 📞 Logged Entry ({entry['date']} — `{entry['filename']}`):"
                )
                out.extend(["```text", entry["text"], "```"])
        out.append("\n---\n")
        return out

    def buildDraftPrompt(
        self,
        updated_threads: list,
        state: dict,
        now_str: str,
        full_history: bool = False,
        notes: Optional[str] = None,
        summaries_payload: Optional[Dict[str, Any]] = None,
    ) -> List[str]:
        """Write active PENDING_DRAFT_PROMPT.md and archive; return PDF alerts."""
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        archive_p = self.paths.promptsArchiveDir / f"draft_prompt_bundle_{stamp}.md"
        canon_p = self.paths.pendingPromptPath
        active_sum = (
            summaries_payload
            if summaries_payload is not None
            else self.store.loadSummaries()
        )
        sum_store = status.SummaryStore(self.paths, config=self.config)
        p_modes = state.setdefault("last_prompt_modes", {})
        p_anchors = state.setdefault("last_prompt_anchors", {})

        windows: Dict[str, Dict[str, Any]] = {}
        alerts: List[str] = []
        for rec, all_msgs, pend_msgs, _ in updated_threads:
            key = rec["key"]
            saved_entry = sum_store.resolveEntry(key, active_sum)
            win = status.SummaryStore.resolveWindow(
                saved_entry, all_msgs, pend_msgs, full_history=full_history
            )
            windows[key] = win
            p_modes[key] = win["mode"]
            p_anchors[key] = win["latest_message_id"]
            for msg in win["messages_for_prompt"]:
                for att in msg.get("attachments", []):
                    if att.get("zero_text_pdf"):
                        disp = att.get("display_path") or att.get("path")
                        alerts.append(f"{key} -> {disp}")

        draft_rel = self.paths.formatRel(self.paths.draftOutputPath)
        lines = self.prompt_catalog.renderDraftHeader(
            config=self.config, updated_threads=updated_threads, now_str=now_str,
            draft_rel_path=draft_rel, scanned_pdf_alerts=alerts, notes=notes,
        ).splitlines()
        lines.append("\n---\n")

        total = len(updated_threads)
        for idx, (rec, all_msgs, _pend, unresp_logs) in enumerate(updated_threads, 1):
            key = rec["key"]
            win = windows[key]
            lines.extend(self._renderThreadMeta(idx, total, rec, all_msgs, state, win))
            lines.extend(
                self._renderThreadBody(
                    win,
                    unresp_logs,
                    rfq_key=key,
                    sidecars=self.sidecars,
                    stitcher=self.stitcher,
                )
            )

        full_text = "\n".join(lines)
        canon_p.parent.mkdir(parents=True, exist_ok=True)
        archive_p.parent.mkdir(parents=True, exist_ok=True)
        canon_p.write_text(full_text, encoding="utf-8")
        archive_p.write_text(full_text, encoding="utf-8")
        return alerts
