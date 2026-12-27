"""Structured BOM accuracy, outreach category, and SKU rollup model builder."""

import datetime
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

from mxy.mail import catalog  # PackageCatalog
from mxy.mail import core  # Paths, ProjectConfig, StateStore, VarianceResolver

from .QuoteClassifier import QuoteClassifier


class ModelBuilder:
    """Compiles structured RFQ category, BOM variance, and outreach models."""

    CUR = QuoteClassifier.CUR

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

    def _resolvePkgBomItems(
        self, first_rec: dict, baseline_val: float
    ) -> List[dict]:
        """Return normalized per-item BOM metadata for a package category."""
        raw = first_rec.get("bom_items")
        if isinstance(raw, list) and raw:
            return list(raw)
        all_items = QuoteClassifier.allPackageItems(first_rec)
        if not all_items:
            return []
        return catalog.PackageCatalog.normalizeBomItems(
            {},
            all_items,
            baseline_val=baseline_val,
            currency=self.config.currency,
        )

    @staticmethod
    def _isCapexItem(item_dict: dict, has_any_pred: bool) -> bool:
        """Return True when item_dict is a priced CapEx BOM item."""
        if not QuoteClassifier.isCapexItem(item_dict):
            return False
        if not has_any_pred:
            return True
        pred = item_dict.get("predicted_amount")
        return not isinstance(pred, bool) and float(pred or 0.0) > 0.0

    def _formatCoverage(
        self,
        rec: dict,
        q_scope: str,
        num_q: Optional[float],
        item_q_dict: Dict[int, float],
        scoped_nums: List[int],
        bom_items: List[dict],
        has_any_pred: bool,
    ) -> Tuple[str, str]:
        """Format per-vendor scope label and BOM coverage summary string."""
        q_cls = QuoteClassifier
        cur_code = self.config.currency
        if rec.get("external_thread") and not bom_items:
            scope_lbl = "External Thread"
        elif bom_items:
            scope_lbl = f"Asked Items {scoped_nums}"
        else:
            scope_lbl = "Package Scope"

        if q_scope == "full" and num_q is not None:
            q_cov = f"Quoted FULL Package ({q_cls.formatMoney(num_q, cur_code)})"
        elif q_scope == "partial" and item_q_dict:
            parts = [
                f"Item #{k}: {q_cls.formatMoney(v, cur_code)}"
                for k, v in sorted(item_q_dict.items())
            ]
            capex_nums = {
                it["item_num"]
                for it in bom_items
                if self._isCapexItem(it, has_any_pred)
            }
            unq = [
                n
                for n in scoped_nums
                if n not in item_q_dict and n in capex_nums
            ]
            unq_tail = f" (Unquoted: {unq})" if unq else ""
            q_cov = f"Quoted PARTIAL [{', '.join(parts)}]{unq_tail}"
        elif q_scope == "partial" and num_q is not None:
            money = q_cls.formatMoney(num_q, cur_code)
            q_cov = f"Quoted PARTIAL Items {scoped_nums} ({money})"
        elif q_scope == "pending_rom":
            q_cov = "In Progress / Pending ROM (no firm price yet)"
        elif q_scope == "declined":
            q_cov = "Declined / Closed"
        else:
            q_cov = "0 items quoted"
        return scope_lbl, q_cov

    def _buildVendorInfo(
        self,
        rec: dict,
        state: dict,
        quotes_dict: Dict[str, dict],
        bom_items: List[dict],
        has_any_pred: bool,
        stalled_days: int,
        now_ts: float,
    ) -> Dict[str, Any]:
        """Evaluate state, timing, quote coverage, and urgency for vendor."""
        q_cls, cur_code, key = QuoteClassifier, self.config.currency, rec["key"]
        sent_dict = state.get("sent") or {}
        t_st = core.StateStore.initThreadState(state, rec)
        eff_st = core.StateStore.offlineStatus(state, key, t_st)
        logs = core.StateStore.loadVendorLogs(self.paths.vendorThreadsDir / key)
        timing = q_cls.computeTiming(
            t_st, logs, sent_date_str=str(sent_dict.get(key) or ""), now_ts=now_ts
        )
        q_entry = quotes_dict.get(key)
        q_scope = q_cls.inferScope(rec, q_entry, currency=cur_code)
        num_q = q_cls.numericQuote(q_entry, currency=cur_code)
        item_q = q_cls.itemQuotesMap(rec, q_entry, currency=cur_code)
        if q_scope == "full" and num_q is not None and len(bom_items) == 1 and bom_items[0]["item_num"] == 1:
            item_q.setdefault(1, num_q)
        urg = q_cls.classifyUrgency(rec, eff_st, timing, q_scope, stalled_days=stalled_days)
        scoped_nums = q_cls.scopedItemNums(rec)
        scope_lbl, q_cov = self._formatCoverage(
            rec, q_scope, num_q, item_q, scoped_nums, bom_items, has_any_pred
        )
        bounced = dict(t_st.get("bounced_emails") or {})
        invalid = [f"{addr} ({why})" for addr, why in bounced.items()]
        invalid.extend(f"{a} (known bad)" for a in (rec.get("bad_emails") or ()) if a not in bounced)
        v_short = str(rec.get("vendor_slug") or rec["vendor_name"])
        return {
            "record": rec, "vendor_slug": v_short, "vendor_name": str(rec["vendor_name"]),
            "t_st": t_st, "eff_status": eff_st, "timing": timing, "quote_entry": q_entry,
            "quote_scope": q_scope, "numeric_quote": num_q, "item_quotes": item_q,
            "scoped_nums": scoped_nums, "scope_label": scope_lbl, "coverage_summary": q_cov,
            "urgency": urg, "delivered_emails": list(t_st.get("delivered_emails") or []),
            "attempted_emails": list(t_st.get("attempted_emails") or []), "invalid_parts": invalid,
            "phones": str(rec.get("phones") or "—"),
            "log_cmd": f'rfq {self.config.project_slug} log "{v_short}" --notes "Spoke with ..."',
        }

    @classmethod
    def _buildBomRows(
        cls,
        bom_items: List[dict],
        has_any_pred: bool,
        item_agg: Dict[int, List[Tuple[str, float]]],
        full_quotes: List[Tuple[str, float]],
    ) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        """Build per-item BOM comparison rows and sub-item accuracy totals."""
        r_pred = r_min = r_max = r_mid = 0.0
        r_cnt = 0
        rows: List[Dict[str, Any]] = []
        for it in bom_items:
            inum, is_capex = it["item_num"], cls._isCapexItem(it, has_any_pred)
            b_tag = f" [{it['bom_id']}]" if it.get("bom_id") else ""
            full_lbl = f"{it['short_label']}{b_tag}"
            trunc_lbl = full_lbl[:39].rstrip() + "..." if len(full_lbl) > 42 else full_lbl
            pred_amt = it.get("predicted_amount")
            pred_cell = f"{cls.CUR}{pred_amt:,.0f}" if pred_amt is not None else "—"
            iq_list = item_agg.get(inum) or []
            var_diff: Optional[float] = None
            if iq_list:
                vals = [v for _, v in iq_list]
                q_min, q_max = min(vals), max(vals)
                q_mid = 0.5 * (q_min + q_max)
                min_cell, max_cell = f"{cls.CUR}{q_min:,.0f}", f"{cls.CUR}{q_max:,.0f}"
                var_cell = QuoteClassifier.formatVariance(q_mid, pred_amt)
                if pred_amt is not None and pred_amt > 0:
                    var_diff = q_mid - float(pred_amt)
                    r_pred, r_min, r_max, r_mid, r_cnt = (
                        r_pred + float(pred_amt), r_min + q_min, r_max + q_max, r_mid + q_mid, r_cnt + 1
                    )
                by_cell = ", ".join(name for name, _ in iq_list)
            elif full_quotes and len(bom_items) > 1 and is_capex:
                min_cell, max_cell, var_cell = "(in pkg)", "(in pkg)", "—"
                by_cell = ", ".join(name for name, _ in full_quotes)
            elif not is_capex:
                min_cell, max_cell, var_cell, by_cell = "—", "—", "—", "— (Spec/OpEx)"
            else:
                min_cell, max_cell, var_cell, by_cell = "—", "—", "—", "NONE"
            rows.append({
                "item_num": inum, "bom_id": str(it.get("bom_id") or ""),
                "short_label": str(it.get("short_label") or ""), "full_label": full_lbl,
                "trunc_label": trunc_lbl, "is_capex": is_capex, "predicted_amount": pred_amt,
                "pred_cell": pred_cell, "min_cell": min_cell, "max_cell": max_cell,
                "var_cell": var_cell, "var_diff": var_diff, "by_cell": by_cell,
            })
        return rows, {"pred": r_pred, "min": r_min, "max": r_max, "mid": r_mid, "cnt": r_cnt}

    @staticmethod
    def _buildHealthParts(
        reached_cnt: int,
        action_cnt: int,
        has_bom_items: bool,
        zero_items: List[int],
        unquoted_items: List[int],
        call_names: List[str],
    ) -> List[str]:
        """Assemble human-readable health and blind-spot alerts for package."""
        parts: List[str] = []
        if action_cnt:
            parts.append(f"ACTION NEEDED ({action_cnt} unread reply)")
        if reached_cnt == 0:
            parts.append("CRITICAL - 0 vendors reached yet")
        if zero_items:
            parts.append(
                f"BLIND SPOT - 0 active vendors on Item(s) {zero_items}"
            )
        elif has_bom_items and unquoted_items:
            parts.append(f"Unquoted BOM Item(s): {unquoted_items}")
        if call_names:
            parts.append(
                f"Call Queue ({len(call_names)}): {', '.join(call_names)}"
            )
        if not parts:
            parts.append("Healthy - coverage and quotes on track")
        return parts

    @staticmethod
    def _summarizeFullQuotes(
        full_quotes: List[Tuple[str, float]],
        baseline_val: float,
        cur_code: str,
    ) -> Tuple[float, float, float, str]:
        """Compute min, max, midpoint, and summary text across full quotes."""
        if not full_quotes:
            return 0.0, 0.0, 0.0, "No full-package quote yet"
        q_cls = QuoteClassifier
        vals = [v for _, v in full_quotes]
        f_min, f_max = min(vals), max(vals)
        f_mid = 0.5 * (f_min + f_max)
        min_s = q_cls.formatMoney(f_min, cur_code)
        max_s = q_cls.formatMoney(f_max, cur_code)
        rng = min_s if f_min == f_max else f"{min_s} .. {max_s}"
        var_s = q_cls.formatVariance(
            f_mid, baseline_val if baseline_val > 0 else None
        )
        return f_min, f_max, f_mid, f"{rng} | Mid vs. Predicted: {var_s}"

    def _aggregateCatVendors(
        self,
        cat_records: Sequence[dict],
        state: dict,
        quotes_dict: Dict[str, dict],
        bom_items: List[dict],
        has_pred: bool,
        stalled_days: int,
        now_ts: float,
    ) -> Dict[str, Any]:
        """Evaluate all vendors in a category and aggregate funnel metrics."""
        v_infos: List[Dict[str, Any]] = []
        full_quotes: List[Tuple[str, float]] = []
        item_agg: Dict[int, List[Tuple[str, float]]] = {it["item_num"]: [] for it in bom_items}
        scoped_cnts: Dict[int, int] = {it["item_num"]: 0 for it in bom_items}
        reached = replied = q_full = q_part = stalled = unreached = unsent = act = 0
        call_names: List[str] = []

        for rec in cat_records:
            vi = self._buildVendorInfo(rec, state, quotes_dict, bom_items, has_pred, stalled_days, now_ts)
            v_infos.append(vi)
            q_sc, num_q, eff_st = vi["quote_scope"], vi["numeric_quote"], vi["eff_status"]
            v_lbl = rec.get("subject_vendor") or rec["vendor_name"]
            reached += int(core.StateStore.isThreadActive(vi["t_st"]))
            replied += int(vi["timing"]["has_inbound_reply"] or q_sc in ("full", "partial", "pending_rom"))
            if q_sc == "full":
                q_full += 1
                if num_q is not None:
                    full_quotes.append((v_lbl, num_q))
            elif q_sc == "partial":
                q_part += 1
            for i_num, i_val in vi["item_quotes"].items():
                item_agg.setdefault(i_num, []).append((v_lbl, i_val))
            if q_sc != "declined" and eff_st != "BOUNCED_UNREACHED":
                for s_num in vi["scoped_nums"]:
                    if s_num in scoped_cnts:
                        scoped_cnts[s_num] += 1
            stalled += int(bool(vi["urgency"]["is_stalled"]))
            unreached += int(eff_st in ("BOUNCED_UNREACHED", "BOUNCED_REPLACEMENT_QUEUED"))
            unsent += int(eff_st in ("NOT_SENT", "DRAFT_STAGED"))
            act += int(eff_st == "VENDOR_REPLIED_ACTION_NEEDED")
            if vi["urgency"]["needs_call"]:
                call_names.append(vi["vendor_slug"])
        return {
            "v_infos": v_infos, "full_quotes": full_quotes, "item_agg": item_agg,
            "scoped_cnts": scoped_cnts, "reached": reached, "replied": replied,
            "q_full": q_full, "q_part": q_part, "stalled": stalled, "unreached": unreached,
            "unsent": unsent, "act": act, "call_names": call_names,
        }

    def buildBomCategory(
        self,
        rfq_id: str,
        cat_records: Sequence[dict],
        state: dict,
        quotes_dict: Dict[str, dict],
        stalled_days: int,
        now_ts: float,
    ) -> Dict[str, Any]:
        """Build structured Overview, BOM accuracy, and Vendors model."""
        cfg, cur_code, first = self.config, self.config.currency, cat_records[0]
        pkg_title = str(first.get("package_category_title") or first.get("category_title") or rfq_id)
        bom_meta = catalog.PackageCatalog.bomMeta(first, config=cfg)
        base_val = float((bom_meta.get("baseline_cad") if cur_code == "CAD" else bom_meta.get("baseline_usd")) or 0.0)
        bom_items = self._resolvePkgBomItems(first, base_val)
        has_pred = any(self._isCapexItem(it, True) for it in bom_items)
        agg = self._aggregateCatVendors(cat_records, state, quotes_dict, bom_items, has_pred, stalled_days, now_ts)
        unquoted = [
            it["item_num"] for it in bom_items
            if self._isCapexItem(it, has_pred) and not agg["item_agg"].get(it["item_num"]) and not agg["full_quotes"]
        ]
        zero_v = [
            it["item_num"] for it in bom_items
            if self._isCapexItem(it, has_pred) and agg["scoped_cnts"].get(it["item_num"], 0) == 0
        ]
        f_min, f_max, f_mid, pkg_q_sum = self._summarizeFullQuotes(agg["full_quotes"], base_val, cur_code)
        bom_rows, r_tot = self._buildBomRows(bom_items, has_pred, agg["item_agg"], agg["full_quotes"])
        q_tot = agg["q_full"] + agg["q_part"]
        health = self._buildHealthParts(agg["reached"], agg["act"], bool(bom_items), zero_v, unquoted, agg["call_names"])
        return {
            "rfq_id": rfq_id, "sender_company": str(first.get("sender_company") or cfg.report_title),
            "title": pkg_title, "bom_ids": str(bom_meta.get("bom_ids") or rfq_id),
            "bom_desc": str(bom_meta.get("desc") or pkg_title), "configured_cnt": len(cat_records),
            "reached_cnt": agg["reached"], "replied_cnt": agg["replied"],
            "quoted_full_cnt": agg["q_full"], "quoted_part_cnt": agg["q_part"],
            "quoted_total_cnt": q_tot, "stalled_cnt": agg["stalled"],
            "unreached_cnt": agg["unreached"], "unsent_cnt": agg["unsent"],
            "action_reply_cnt": agg["act"], "call_now_names": agg["call_names"],
            "zero_vendor_items": zero_v, "unquoted_items": unquoted,
            "has_blind_spot": bool(zero_v) or agg["reached"] == 0,
            "needs_call": bool(agg["call_names"]), "needs_action": agg["act"] > 0,
            "has_quote": q_tot > 0, "health_parts": health,
            "baseline_pred": base_val if base_val > 0 else 0.0,
            "pred_pkg_str": QuoteClassifier.formatMoney(base_val if base_val > 0 else None, cur_code),
            "pkg_q_summary": pkg_q_sum, "has_full_quote": bool(agg["full_quotes"]),
            "full_min": f_min, "full_max": f_max, "full_mid": f_mid,
            "bom_rows": bom_rows, "vendors": agg["v_infos"],
            "item_rollup_pred": r_tot["pred"], "item_rollup_min": r_tot["min"],
            "item_rollup_max": r_tot["max"], "item_rollup_mid": r_tot["mid"],
            "item_rollup_cnt": r_tot["cnt"],
        }

    def buildOutreachCat(
        self,
        cat_slug: str,
        cat_records: Sequence[dict],
        state: dict,
        contact_entries: Dict[str, Any],
        stalled_days: int,
        now_ts: float,
    ) -> Dict[str, Any]:
        """Build structured Overview and Contacts model for outreach shard."""
        preset = self.config.categoryPreset(cat_slug)
        sent_dict = state.get("sent") or {}
        reached = action = stalled = 0
        contacts_out: List[Dict[str, Any]] = []

        for rec in cat_records:
            key = rec["key"]
            t_st = core.StateStore.initThreadState(state, rec)
            eff_st = core.StateStore.offlineStatus(state, key, t_st)
            logs = core.StateStore.loadVendorLogs(
                self.paths.vendorThreadsDir / key
            )
            timing = QuoteClassifier.computeTiming(
                t_st,
                logs,
                sent_date_str=str(sent_dict.get(key) or ""),
                now_ts=now_ts,
            )
            urg = QuoteClassifier.classifyUrgency(
                rec, eff_st, timing, "none", stalled_days=stalled_days
            )
            reached += int(core.StateStore.isThreadActive(t_st))
            action += int(eff_st == "VENDOR_REPLIED_ACTION_NEEDED")
            stalled += int(bool(urg["is_stalled"]))

            c_meta = contact_entries.get(key) or {}
            facts = [
                str(f) for f in (c_meta.get("facts") or []) if str(f).strip()
            ]
            contacts_out.append(
                {
                    "record": rec,
                    "key": key,
                    "person_id": str(rec.get("person_id") or ""),
                    "display_name": str(rec["vendor_name"]),
                    "opsec_tier": int(rec.get("opsec_tier", 2)),
                    "nda_label": "NDA" if rec.get("nda_signed") else "Pre-NDA",
                    "eff_status": eff_st,
                    "emails": str(rec.get("to") or "None"),
                    "phones": str(rec.get("phones") or "—"),
                    "last_touch_date": timing["last_touch_date"],
                    "facts": facts,
                    "facts_cnt": len(facts),
                    "next_steps": str(c_meta.get("next_steps") or "—"),
                    "urgency": urg,
                }
            )

        return {
            "cat_slug": cat_slug,
            "rfq_id": f"contacts_{cat_slug}",
            "title": str(preset["category_title"]),
            "tracked_cnt": len(cat_records),
            "reached_cnt": reached,
            "action_cnt": action,
            "stalled_cnt": stalled,
            "contacts": contacts_out,
        }

    @staticmethod
    def _buildBomRollup(
        bom_categories: Sequence[Dict[str, Any]],
        bom_src: str,
        sku_rows: Sequence[Any],
    ) -> Dict[str, Any]:
        """Aggregate Predicted-vs-Quoted BOM coverage across packages."""
        tot_pred = pkg_pred = pkg_min = pkg_max = pkg_mid = 0.0
        part_pred = part_min = part_max = part_mid = 0.0
        pkg_cnt = part_cnt = 0
        for cat in bom_categories:
            tot_pred += cat["baseline_pred"]
            if cat["has_full_quote"] and cat["baseline_pred"] > 0:
                pkg_pred += cat["baseline_pred"]
                pkg_min += cat["full_min"]
                pkg_max += cat["full_max"]
                pkg_mid += cat["full_mid"]
                pkg_cnt += 1
            elif cat["item_rollup_cnt"] > 0:
                part_pred += cat["item_rollup_pred"]
                part_min += cat["item_rollup_min"]
                part_max += cat["item_rollup_max"]
                part_mid += cat["item_rollup_mid"]
                part_cnt += cat["item_rollup_cnt"]

        covered = pkg_pred + part_pred
        cov_pct = (covered / tot_pred * 100.0) if tot_pred > 0 else 0.0
        q_cls = QuoteClassifier
        return {
            "bom_source": bom_src,
            "total_bom_pred": tot_pred,
            "covered_pred": covered,
            "coverage_pct": cov_pct,
            "quoted_pkg_cnt": pkg_cnt,
            "quoted_pkg_pred": pkg_pred,
            "quoted_pkg_min": pkg_min,
            "quoted_pkg_max": pkg_max,
            "quoted_pkg_mid": pkg_mid,
            "quoted_pkg_variance": q_cls.formatVariance(pkg_mid, pkg_pred),
            "partial_item_cnt": part_cnt,
            "partial_item_pred": part_pred,
            "partial_item_min": part_min,
            "partial_item_max": part_max,
            "partial_item_mid": part_mid,
            "partial_item_variance": q_cls.formatVariance(part_mid, part_pred),
            "sku_sensitivity": sku_rows,
        }

    def buildModel(
        self,
        records: Sequence[dict],
        state: dict,
        ledger: dict,
        contacts_ledger: Optional[dict] = None,
        stalled_days: int = QuoteClassifier.DEFAULT_STALLED_DAYS,
        now_ts: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Build complete structured status and BOM accuracy model."""
        eff_now = float(now_ts if now_ts is not None else time.time())
        c_ledger = contacts_ledger if contacts_ledger is not None else self.store.loadContacts()
        contact_entries = c_ledger.get("entries") or {}
        quotes_dict: Dict[str, dict] = (ledger or {}).get("quotes") or {}
        cur_code = self.config.currency
        bom_recs = [r for r in records if not core.StateStore.isOutreach(r)]
        out_recs = [r for r in records if core.StateStore.isOutreach(r)]
        bom_groups: Dict[str, List[dict]] = {}
        for rec in bom_recs:
            bom_groups.setdefault(str(rec["rfq_id"]), []).append(rec)
        out_groups: Dict[str, List[dict]] = {}
        for rec in out_recs:
            out_groups.setdefault(str(rec.get("primary_category") or "advisor"), []).append(rec)
        bom_cats = [
            self.buildBomCategory(rid, grp, state, quotes_dict, stalled_days, eff_now)
            for rid, grp in bom_groups.items()
        ]
        out_cats = [
            self.buildOutreachCat(slug, grp, state, contact_entries, stalled_days, eff_now)
            for slug, grp in out_groups.items()
        ]
        comp_var = core.VarianceResolver(self.config).buildRollup(bom_cats, currency=cur_code)
        bom_src = str(getattr(self.config, "bom_source", "") or "")
        return {
            "project_slug": self.config.project_slug, "report_title": self.config.report_title,
            "currency": cur_code, "bom_source": bom_src, "stalled_days": stalled_days,
            "last_sync": str(state.get("last_sync") or "Never"),
            "generated_at": datetime.datetime.fromtimestamp(eff_now).strftime("%Y-%m-%d %H:%M:%S"),
            "bom_vendor_count": len(bom_recs), "outreach_contact_count": len(out_recs),
            "bom_categories": bom_cats, "outreach_categories": out_cats,
            "compute_variance": comp_var,
            "rollup": self._buildBomRollup(bom_cats, bom_src, comp_var["sku_rows"]),
        }
