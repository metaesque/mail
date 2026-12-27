"""Hierarchical RFQ status, BOM accuracy, and outreach text reporter."""

from typing import Any, Dict, List, Optional, Sequence

from mxy.core import log  # ProgressColumn, TextTable
from mxy.mail import core  # Paths, ProjectConfig, PromptRenderer, StateStore, VarianceResolver

from .ModelBuilder import ModelBuilder
from .QuoteClassifier import QuoteClassifier


class Reporter:
    """Builds structured status models and renders hierarchical CLI reports."""

    CUR = QuoteClassifier.CUR
    DEFAULT_STALLED_DAYS = QuoteClassifier.DEFAULT_STALLED_DAYS
    DECLINED_TOKENS = QuoteClassifier.DECLINED_TOKENS

    def __init__(
        self,
        paths: core.Paths,
        store: core.StateStore,
        config: Optional[core.ProjectConfig] = None,
    ) -> None:
        """Bind workspace path resolver, state store, and project config."""
        self.paths = paths
        self.store = store
        self.config = (
            config
            or getattr(store, "config", None)
            or core.ProjectConfig.load(
                paths.configPath, domain_project=paths.domain_project
            )
        )

    @classmethod
    def formatMoney(
        cls, amount: Optional[float], currency: str = "USD"
    ) -> str:
        """Format numeric currency value cleanly or return em-dash."""
        return QuoteClassifier.formatMoney(amount, currency=currency)

    @classmethod
    def formatVariance(
        cls, mid_val: Optional[float], pred_val: Optional[float]
    ) -> str:
        """Format midpoint-minus-predicted delta and percentage variance."""
        return QuoteClassifier.formatVariance(mid_val, pred_val)

    @staticmethod
    def parseDateTs(date_str: str) -> float:
        """Parse YYYY-MM-DD or ISO timestamp into epoch seconds, or 0.0."""
        return QuoteClassifier.parseDateTs(date_str)

    @classmethod
    def computeTiming(
        cls,
        t_st: dict,
        call_logs: Sequence[dict],
        sent_date_str: str = "",
        now_ts: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Compute latest outbound, inbound, call, and stalled-day metrics."""
        return QuoteClassifier.computeTiming(
            t_st, call_logs, sent_date_str=sent_date_str, now_ts=now_ts
        )

    @classmethod
    def numericQuote(
        cls, quote_entry: Optional[dict], currency: str = "USD"
    ) -> Optional[float]:
        """Extract positive numeric quote amount in campaign currency."""
        return QuoteClassifier.numericQuote(
            quote_entry, currency=currency
        )

    @classmethod
    def itemQuotesMap(
        cls,
        record: dict,
        quote_entry: Optional[dict],
        currency: str = "USD",
    ) -> Dict[int, float]:
        """Return 1-based item_num to numeric quote dict for a vendor entry."""
        return QuoteClassifier.itemQuotesMap(
            record, quote_entry, currency=currency
        )

    @classmethod
    def inferScope(
        cls,
        record: dict,
        quote_entry: Optional[dict],
        currency: str = "USD",
    ) -> str:
        """Classify quote coverage as none, declined, pending_rom, or scope."""
        return QuoteClassifier.inferScope(
            record, quote_entry, currency=currency
        )

    @classmethod
    def classifyUrgency(
        cls,
        record: dict,
        eff_status: str,
        timing: Dict[str, Any],
        quote_scope: str,
        stalled_days: int = DEFAULT_STALLED_DAYS,
    ) -> Dict[str, Any]:
        """Return urgency badge, tone, call-needed flag, and priority rank."""
        return QuoteClassifier.classifyUrgency(
            record,
            eff_status,
            timing,
            quote_scope,
            stalled_days=stalled_days,
        )

    def buildModel(
        self,
        records: Sequence[dict],
        state: dict,
        ledger: dict,
        contacts_ledger: Optional[dict] = None,
        stalled_days: int = DEFAULT_STALLED_DAYS,
        now_ts: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Build complete structured status and BOM accuracy model."""
        return ModelBuilder(
            self.paths, self.store, config=self.config
        ).buildModel(
            records,
            state,
            ledger,
            contacts_ledger=contacts_ledger,
            stalled_days=stalled_days,
            now_ts=now_ts,
        )

    @staticmethod
    def _formatAsciiTable(
        headers: Sequence[str],
        rows: Sequence[Sequence[str]],
        indent: str = "    ",
    ) -> List[str]:
        """Render an indented CLI table via mxy.core.log.TextTable."""
        right_pfx = ("Predicted", "Quote ", "Mid ")
        cols: List[log.ProgressColumn] = []
        for idx, hdr in enumerate(headers):
            is_num = hdr.startswith(right_pfx)
            raw_w = max(
                [len(hdr), *(len(str(r[idx])) for r in rows if idx < len(r))],
                default=len(hdr),
            )
            max_w = 24 if is_num else 42
            width = max(len(hdr), min(raw_w, max_w))
            cols.append(
                log.ProgressColumn(
                    f"c{idx}",
                    label=hdr,
                    width=width,
                    align="right" if is_num else "left",
                )
            )
        tbl = log.TextTable(cols, sep="  ")
        return [f"{indent}{ln}" for ln in tbl.renderLines(rows)]

    @staticmethod
    def _renderCategoryVendors(cat: Dict[str, Any]) -> List[str]:
        """Render per-vendor BOM coverage and detailed vendor status bullets."""
        lines = ["    * Per-Vendor BOM Coverage:"]
        for vi in cat["vendors"]:
            lines.append(
                f"        - {vi['vendor_slug']:<28} : "
                f"{vi['scope_label']} -> {vi['coverage_summary']}"
            )
        lines.append("  Vendors:")
        for vi in cat["vendors"]:
            urg = vi["urgency"]
            rec = vi["record"]
            deliv = vi["delivered_emails"]
            att = vi["attempted_emails"]
            lines.append(
                f"    * {urg['badge']:<25} {vi['vendor_slug']} — "
                f"{vi['vendor_name']}"
            )
            lines.append(
                f"        Status : {vi['eff_status']} | "
                f"Active/Attempted: {len(deliv)}/{len(att)} | "
                f"Last Touch: {vi['timing']['last_touch_date']}"
            )
            if deliv:
                lines.append(f"        Reached: {', '.join(deliv)}")
            elif rec.get("configured_emails"):
                targets = ", ".join(rec["configured_emails"])
                lines.append(f"        Target : {targets}")
            if vi["invalid_parts"]:
                inv = "; ".join(vi["invalid_parts"])
                lines.append(f"        Invalid: {inv}")
            if urg["needs_call"] or not deliv:
                lines.append(f"        Phone  : {vi['phones']}")
            q_entry = vi["quote_entry"]
            if isinstance(q_entry, dict) and q_entry:
                lt_s = str(q_entry.get("lead_time_weeks") or "—").strip()
                q_raw = q_entry.get("quoted_price_raw", "—")
                lines.append(f"        Quote  : {q_raw} | Lead: {lt_s}")
        return lines

    @classmethod
    def _renderBomCategory(
        cls, cat: Dict[str, Any], cur_code: str, stalled_days: int
    ) -> List[str]:
        """Render Overview, BOM table, and Vendors lines for one BOM package."""
        funnel = (
            f"    * Funnel : {cat['configured_cnt']} configured | "
            f"{cat['reached_cnt']} reached | {cat['replied_cnt']} replied | "
            f"{cat['quoted_total_cnt']} quoted "
            f"({cat['quoted_full_cnt']} full, "
            f"{cat['quoted_part_cnt']} partial) | "
            f"{cat['stalled_cnt']} stalled (>={stalled_days}d) | "
            f"{cat['unreached_cnt']} bounced | "
            f"{cat['unsent_cnt']} unsent/staged"
        )
        lines = [
            "",
            "=" * 92,
            f"CATEGORY: {cat['rfq_id']} ({cat['sender_company']})",
            f"  Title   : {cat['title']}",
            "  Overview:",
            funnel,
            f"    * Health : {' | '.join(cat['health_parts'])}",
            "  BOM:",
            (
                f"    * Package Baseline ({cat['bom_ids']}): "
                f"Predicted {cat['pred_pkg_str']} | "
                f"Full-Pkg Quotes: {cat['pkg_q_summary']}"
            ),
        ]
        if cat["bom_rows"]:
            headers = (
                "Item",
                "BOM Scope Item",
                f"Predicted ({cur_code})",
                "Quote Min",
                "Quote Max",
                "Mid vs. Pred",
                "Quoted By",
            )
            rows = [
                (
                    f"#{br['item_num']}",
                    br["trunc_label"],
                    br["pred_cell"],
                    br["min_cell"],
                    br["max_cell"],
                    br["var_cell"],
                    br["by_cell"],
                )
                for br in cat["bom_rows"]
            ]
            lines.extend(cls._formatAsciiTable(headers, rows, indent="    "))
        lines.extend(cls._renderCategoryVendors(cat))
        return lines

    @classmethod
    def _renderAccuracyRollup(cls, model: Dict[str, Any]) -> List[str]:
        """Render BOM Prediction Accuracy Rollup and SKU sensitivity lines."""
        rup = model["rollup"]
        cur_code = model["currency"]
        if not model["bom_categories"] or rup["total_bom_pred"] <= 0:
            return []
        tot_s = cls.formatMoney(rup["total_bom_pred"], cur_code)
        cov_s = cls.formatMoney(rup["covered_pred"], cur_code)
        title = model["report_title"]
        lines = [
            "",
            "=" * 92,
            f"BOM PREDICTION ACCURACY ROLLUP ({title} — Quoted Scope Only):",
            (
                f"  * Total Predicted BOM (Shown Categories) : {tot_s} "
                f"(Quoted Coverage So Far: {cov_s} = "
                f"{rup['coverage_pct']:.1f}%)"
            ),
        ]
        if rup["quoted_pkg_cnt"] > 0:
            p_pred = cls.formatMoney(rup["quoted_pkg_pred"], cur_code)
            p_min = cls.formatMoney(rup["quoted_pkg_min"], cur_code)
            p_max = cls.formatMoney(rup["quoted_pkg_max"], cur_code)
            lines.append(
                f"  * Full-Package Quoted ({rup['quoted_pkg_cnt']} pkg)"
                f"          : Predicted {p_pred} vs. Quoted {p_min} .. "
                f"{p_max} | Mid Variance: {rup['quoted_pkg_variance']}"
            )
        if rup["partial_item_cnt"] > 0:
            i_pred = cls.formatMoney(rup["partial_item_pred"], cur_code)
            i_min = cls.formatMoney(rup["partial_item_min"], cur_code)
            i_max = cls.formatMoney(rup["partial_item_max"], cur_code)
            lines.append(
                f"  * Sub-Item Quoted ({rup['partial_item_cnt']} item(s))"
                f"         : Predicted {i_pred} vs. Quoted {i_min} .. "
                f"{i_max} | Mid Variance: {rup['partial_item_variance']}"
            )
        if model["compute_variance"].get("enabled"):
            lines.extend(
                core.VarianceResolver.formatLines(
                    model["compute_variance"], currency=cur_code
                )
            )
        return lines

    @staticmethod
    def _renderOutreachCats(
        outreach_cats: Sequence[Dict[str, Any]], stalled_days: int
    ) -> List[str]:
        """Render hierarchical non-BOM outreach category sections."""
        if not outreach_cats:
            return []
        lines = [""]
        for ocat in outreach_cats:
            lines.extend(
                [
                    "=" * 92,
                    f"OUTREACH CATEGORY: {ocat['rfq_id']} — {ocat['title']}",
                    "  Overview:",
                    (
                        f"    * Contacts: {ocat['tracked_cnt']} tracked | "
                        f"{ocat['reached_cnt']} active/reached | "
                        f"{ocat['action_cnt']} awaiting reply | "
                        f"{ocat['stalled_cnt']} stalled (>={stalled_days}d)"
                    ),
                    "  Contacts:",
                ]
            )
            for ci in ocat["contacts"]:
                pid = f"{ci['person_id']} — " if ci["person_id"] else ""
                lines.extend(
                    [
                        (
                            f"    * {ci['urgency']['badge']:<25} "
                            f"{pid}{ci['display_name']} ({ci['key']}) "
                            f"[T{ci['opsec_tier']} {ci['nda_label']}]"
                        ),
                        (
                            f"        Status : {ci['eff_status']} | "
                            f"Emails: {ci['emails']} | "
                            f"Phone: {ci['phones']} | "
                            f"Last Touch: {ci['last_touch_date']}"
                        ),
                        (
                            f"        Dossier: {ci['facts_cnt']} fact(s) | "
                            f"Next: {ci['next_steps']}"
                        ),
                    ]
                )
        return lines

    @staticmethod
    def _renderFlatSummary(
        records: Sequence[dict],
        state: dict,
        quotes_dict: Dict[str, dict],
        contact_entries: Dict[str, Any],
    ) -> List[str]:
        """Render compact one-line-per-thread flat summary via TextTable."""
        cols = [
            log.ProgressColumn("idx", label="#", width=3, align="right"),
            log.ProgressColumn("cat", label="Category", width=10, align="left"),
            log.ProgressColumn("key", label="Thread Key", width=34, align="left"),
            log.ProgressColumn("status", label="Status", width=26, align="left"),
            log.ProgressColumn("active", label="Act", width=5, align="right"),
            log.ProgressColumn("bounced", label="Bnc", width=3, align="right"),
            log.ProgressColumn("detail", label="Quote / Next", width=26, align="left"),
        ]
        rows: List[Dict[str, Any]] = []
        for idx, rec in enumerate(records, 1):
            key = rec["key"]
            cat_tag = str(rec.get("primary_category") or "vendor")
            t_st = core.StateStore.initThreadState(state, rec)
            st = core.StateStore.offlineStatus(state, key, t_st)
            deliv = len(t_st.get("delivered_emails", []))
            att = len(t_st.get("attempted_emails", []))
            bounced = len(t_st.get("bounced_emails", {}))
            if core.StateStore.isOutreach(rec):
                c_meta = contact_entries.get(key) or {}
                tail_lbl = f"Next: {c_meta.get('next_steps') or 'Outreach'}"
            else:
                q = quotes_dict.get(key) or {}
                tail_lbl = f"Quote: {q.get('quoted_price_raw', '—')}"
            rows.append(
                {
                    "idx": f"{idx:02d}",
                    "cat": cat_tag,
                    "key": key,
                    "status": st,
                    "active": f"{deliv}/{att}",
                    "bounced": str(bounced),
                    "detail": tail_lbl,
                }
            )
        tbl = log.TextTable(cols, sep="  ")
        lines = [
            "",
            "=" * 92,
            f"FLAT THREAD SUMMARY ({len(records)} Tracked):",
            "=" * 92,
        ]
        lines.extend(f"  {ln}" for ln in tbl.renderLines(rows))
        return lines

    def formatReport(
        self,
        records: Sequence[dict],
        state: dict,
        ledger: dict,
        contacts_ledger: Optional[dict] = None,
        stalled_days: int = DEFAULT_STALLED_DAYS,
        include_flat: bool = False,
        now_ts: Optional[float] = None,
    ) -> str:
        """Build complete hierarchical per-category status and BOM report."""
        c_ledger = (
            contacts_ledger
            if contacts_ledger is not None
            else self.store.loadContacts()
        )
        model = self.buildModel(
            records,
            state,
            ledger,
            contacts_ledger=c_ledger,
            stalled_days=stalled_days,
            now_ts=now_ts,
        )
        lines: List[str] = [
            f"\nRFQ Engine Dir : {self.paths.engine_data_dir}",
            f"RFQ Domain Dir : {self.paths.domain_rfq_dir}",
        ]
        if self.paths.state_in_domain_dir:
            lines.append(f"RFQ State Dir  : {self.paths.activeStateDir}")
        lines.append(
            f"{model['report_title'].upper()} CATEGORY, BOM ACCURACY & "
            f"THREAD STATUS ({len(model['bom_categories'])} BOM Categorie(s), "
            f"{model['bom_vendor_count']} Vendor(s), "
            f"{model['outreach_contact_count']} Outreach | "
            f"Stalled: >={stalled_days}d | Last Sync: {model['last_sync']})"
        )
        for cat in model["bom_categories"]:
            lines.extend(
                self._renderBomCategory(cat, model["currency"], stalled_days)
            )
        lines.extend(self._renderAccuracyRollup(model))
        lines.extend(
            self._renderOutreachCats(
                model["outreach_categories"], stalled_days
            )
        )
        if include_flat:
            quotes_dict = (ledger or {}).get("quotes") or {}
            c_entries = c_ledger.get("entries") or {}
            lines.extend(
                self._renderFlatSummary(records, state, quotes_dict, c_entries)
            )
        return "\n".join(lines)

    def printReport(
        self,
        records: Sequence[dict],
        state: dict,
        ledger: dict,
        contacts_ledger: Optional[dict] = None,
        stalled_days: int = DEFAULT_STALLED_DAYS,
        include_flat: bool = False,
        now_ts: Optional[float] = None,
    ) -> None:
        """Print hierarchical status report followed by dispatch alert box."""
        print(
            self.formatReport(
                records,
                state,
                ledger,
                contacts_ledger=contacts_ledger,
                stalled_days=stalled_days,
                include_flat=include_flat,
                now_ts=now_ts,
            )
        )
        core.PromptRenderer(
            self.paths, store=self.store, config=self.config
        ).printAlertBox(list(records), state)

    format_money = formatMoney
    format_variance = formatVariance
    parse_fallback_date_ts = parseDateTs
    compute_thread_timing = computeTiming
    extract_numeric_quote = numericQuote
    extract_item_quotes_map = itemQuotesMap
    infer_quote_scope = inferScope
    classify_vendor_urgency = classifyUrgency
    build_status_model = buildModel
    format_status_report = formatReport
    print_status_report = printReport
