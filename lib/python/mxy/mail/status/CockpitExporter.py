"""Gate-1 viability cockpit JSON exporter with SKU variance and RBAC."""

"""Gate-1 viability cockpit JSON exporter with SKU variance and RBAC."""

import copy
import json
from pathlib import Path
import re
import time
from typing import Any, ClassVar, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from mxy.mail import core  # Paths, ProjectConfig, StateStore, VarianceResolver
from mxy.mail import dispatch  # CallWorkflow

from .DossierStitcher import DossierStitcher
from .Reporter import Reporter


class CockpitExporter:
    """Exports Gate-1 viability cockpit JSON with role-scoped OPSEC redaction."""

    SCHEMA_VERSION: ClassVar[str] = "1.0"
    COCKPIT_FILENAME: ClassVar[str] = "cockpit_summary.json"
    ALLOWED_ROLES: ClassVar[Tuple[str, ...]] = ("root", "family", "advisor")
    FUNNEL_KEYS: ClassVar[Tuple[str, ...]] = (
        "not_contacted", "sent", "replied_needs_response", "quoted", "bounced",
    )
    _RESOLVED_STATES: ClassVar[Set[str]] = {
        "resolved", "answered", "closed", "done", "complete",
    }
    _PLACEHOLDER_QS: ClassVar[Set[str]] = {
        "", "none", "n/a", "na", "nil", "-", "—",
    }
    _MD_QA_RE: ClassVar[re.Pattern[str]] = re.compile(
        r"\*\*\[(?:OURS|VENDOR)\]\s+([^\s(]+)\s+\([^)]*\):\*\*"
        r"(?:\s+\[[^\]]*\])?\s+(.+)$"
    )
    REDACTED_TOKEN: ClassVar[str] = "[REDACTED_ADVISOR]"
    REDACTED_EMAIL_TOKEN: ClassVar[str] = "[REDACTED_EMAIL]"
    _EMAIL_RE: ClassVar[re.Pattern[str]] = re.compile(
        r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"
    )

    def __init__(
        self,
        paths: core.Paths,
        store: core.StateStore,
        config: Optional[core.ProjectConfig] = None,
        reporter: Optional[Reporter] = None,
        call_mgr: Optional[dispatch.CallWorkflow] = None,
    ) -> None:
        """Bind workspace paths, state store, config, reporter, and calls."""
        self.paths = paths
        self.store = store
        cfg_path = getattr(paths, "configPath", None) or getattr(paths, "config_path")
        self.config = config or core.ProjectConfig.load(
            cfg_path, domain_project=paths.domain_project
        )
        self.reporter = reporter or Reporter(paths, store, config=self.config)
        self.call_mgr = call_mgr or dispatch.CallWorkflow(
            paths, store, reporter=self.reporter, config=self.config
        )
        self.stitcher = DossierStitcher(paths, config=self.config)

    def outputPath(self) -> Path:
        """Return canonical domain output path for cockpit_summary.json."""
        return self.paths.domain_rfq_dir / self.COCKPIT_FILENAME

    @classmethod
    def validateRole(cls, role: str) -> str:
        """Normalize and validate cockpit viewer role against ALLOWED_ROLES."""
        clean = str(role or "").strip().lower()
        if clean not in cls.ALLOWED_ROLES:
            allowed = ", ".join(cls.ALLOWED_ROLES)
            raise ValueError(
                f"Unknown cockpit role {role!r}; expected one of: {allowed}"
            )
        return clean

    @classmethod
    def classifyBucket(cls, eff_status: str, quote_scope: str) -> str:
        """Classify a vendor thread into one mutually exclusive funnel bucket."""
        status_u = str(eff_status or "NOT_SENT").strip().upper()
        scope_l = str(quote_scope or "none").strip().lower()
        if status_u in ("BOUNCED_UNREACHED", "BOUNCED_REPLACEMENT_QUEUED"):
            return "bounced"
        if status_u == "VENDOR_REPLIED_ACTION_NEEDED":
            return "replied_needs_response"
        if scope_l in ("full", "partial"):
            return "quoted"
        if status_u in ("NOT_SENT", "DRAFT_STAGED", "EXTERNAL_NO_MATCH"):
            return "not_contacted"
        return "sent"

    @classmethod
    def redactEmails(cls, text: str) -> str:
        """Replace RFC-style email addresses inside free text with token."""
        if not text:
            return ""
        return cls._EMAIL_RE.sub(cls.REDACTED_EMAIL_TOKEN, str(text))

    @classmethod
    def _emptyFunnel(cls) -> Dict[str, int]:
        """Return zero-initialized funnel bucket counter dictionary."""
        return {k: 0 for k in cls.FUNNEL_KEYS}

    def _discoverQuestions(
        self, records: Sequence[dict], summaries: Mapping[str, Any]
    ) -> Tuple[Dict[str, List[str]], Dict[str, Any]]:
        """Harvest per-thread unanswered questions from NEXT_STEPS and dossiers."""
        md_p = getattr(self.paths, "nextStepsMdPath", None) or (
            self.paths.domain_rfq_dir / "NEXT_STEPS.md"
        )
        js_p = getattr(self.paths, "nextStepsJsonPath", None) or (
            self.paths.domain_rfq_dir / "next_steps.json"
        )
        q_map: Dict[str, List[str]] = {}
        seen: Dict[str, Set[str]] = {}

        def _push(rfq_key: str, raw_q: Any) -> None:
            clean = re.sub(r"\s+", " ", DossierStitcher.sanitizeText(raw_q).strip())
            clean = clean.lstrip("-* ").strip()
            norm = re.sub(r"[^a-z0-9]+", "", clean.lower())
            if not rfq_key or not clean or clean.lower() in self._PLACEHOLDER_QS or len(norm) < 5:
                return
            k_seen = seen.setdefault(rfq_key, set())
            if norm not in k_seen:
                k_seen.add(norm)
                q_map.setdefault(rfq_key, []).append(clean)

        if isinstance(js_p, Path) and js_p.is_file():
            js_doc = json.loads(js_p.read_text(encoding="utf-8"))
            cats = (js_doc.get("categories") or {}) if isinstance(js_doc, Mapping) else {}
            for row in cats.get("UNANSWERED_QUESTIONS") or ():
                if isinstance(row, Mapping):
                    _push(str(row.get("rfq_key") or ""), row.get("question"))
        if isinstance(md_p, Path) and md_p.is_file():
            for ln in md_p.read_text(encoding="utf-8", errors="replace").splitlines():
                hit = self._MD_QA_RE.search(ln.strip())
                if hit:
                    _push(hit.group(1).strip(), hit.group(2).strip())

        sum_map = (summaries.get("summaries") or {}) if isinstance(summaries, Mapping) else {}
        for rec in records:
            key = str(rec["key"])
            s_ent = sum_map.get(key)
            if isinstance(s_ent, Mapping):
                rq = s_ent.get("open_questions") or s_ent.get("open_items")
                qs = rq if isinstance(rq, (list, tuple)) else re.split(r"[\n;]+", str(rq or ""))
                for el in qs:
                    _push(key, el)
            for r in self.stitcher.readRecords(key, kinds=("QA", "ISSUE", "DEPENDENCY", "TICKLER")):
                st = str(r.get("status") or r.get("state") or "").lower()
                if st in self._RESOLVED_STATES or ((r.get("answer") or r.get("resolution")) and st not in ("open", "unanswered", "pending")):
                    continue
                _push(key, r.get("question") or r.get("summary") or r.get("issue") or r.get("text"))

        fmt_rel = getattr(self.paths, "formatRel", str)
        meta = {
            "next_steps_md_path": fmt_rel(md_p) if isinstance(md_p, Path) and md_p.is_file() else "",
            "next_steps_md_exists": isinstance(md_p, Path) and md_p.is_file(),
            "next_steps_json_path": fmt_rel(js_p) if isinstance(js_p, Path) and js_p.is_file() else "",
            "next_steps_json_exists": isinstance(js_p, Path) and js_p.is_file(),
        }
        return q_map, meta

    def _buildVendorEntry(
        self,
        record: dict,
        state: dict,
        quotes_dict: Mapping[str, dict],
        stalled_days: int,
        now_ts: float,
        finance: Optional[Mapping[str, Any]] = None,
        questions_map: Optional[Mapping[str, List[str]]] = None,
        ledger_updated: str = "",
    ) -> Dict[str, Any]:
        """Compile per-vendor status, BOM/SKU alignment, quote age, and questions."""
        key = str(record["key"])
        t_st = dict(((state or {}).get("threads") or {}).get(key) or {})
        eff_status = core.StateStore.offlineStatus(state, key, t_st)
        v_root = getattr(self.paths, "vendorThreadsDir", None) or getattr(
            self.paths, "vendor_threads_dir"
        )
        call_logs = core.StateStore.loadVendorLogs(v_root / key)
        sent_date = str(((state or {}).get("sent") or {}).get(key) or "")
        timing = self.reporter.computeTiming(
            t_st, call_logs, sent_date_str=sent_date, now_ts=now_ts
        )
        q_entry = quotes_dict.get(key)
        cur = self.config.currency
        q_scope = self.reporter.inferScope(record, q_entry, currency=cur)
        q_amt = self.reporter.numericQuote(q_entry, currency=cur)
        item_q = self.reporter.itemQuotesMap(record, q_entry, currency=cur)
        urgency = self.reporter.classifyUrgency(
            record, eff_status, timing, q_scope, stalled_days=stalled_days
        )
        l_quotes = self.stitcher.readRecords(key, kinds=("QUOTE",))
        align = core.VarianceResolver.alignThread(
            record, q_entry, finance=finance, config=self.config, now_ts=now_ts,
            last_inbound_ts=float(timing.get("last_inbound_ts") or 0.0),
            layer_quotes=l_quotes, ledger_updated=ledger_updated,
        )
        open_qs = list((questions_map or {}).get(key) or ())
        phone_val = str(
            record.get("phones") or record.get("vendor_phone") or record.get("phone") or ""
        )
        return {
            "key": key,
            "rfq_id": str(record.get("rfq_id") or ""),
            "vendor_name": str(record.get("vendor_name") or record.get("name") or key),
            "primary_category": str(record.get("primary_category") or "vendor"),
            "is_outreach": bool(core.StateStore.isOutreach(record)),
            "status": eff_status,
            "funnel_bucket": self.classifyBucket(eff_status, q_scope),
            "bom_item_ids": align["bom_item_ids"],
            "compute_sku_coverage": align["compute_sku_coverage"],
            "quote_scope": q_scope,
            "quote_amount": q_amt,
            "quoted_price_raw": str((q_entry or {}).get("quoted_price_raw") or ""),
            "quote_date": align["quote_date"],
            "quote_age_days": align["quote_age_days"],
            "quote_stale": align["quote_stale"],
            "item_quotes": {str(k): v for k, v in item_q.items()},
            "quote_notes": str((q_entry or {}).get("notes") or ""),
            "unanswered_questions": open_qs,
            "emails": list(record.get("configured_emails") or ()),
            "delivered_emails": list(t_st.get("delivered_emails") or ()),
            "bounced_emails": dict(t_st.get("bounced_emails") or {}),
            "phone": phone_val,
            "timing": timing,
            "urgency": urgency,
        }

    def _packageQuoteStats(
        self, cat: Mapping[str, Any]
    ) -> Dict[str, Any]:
        """Compute quoted min/max/mid and variance fields for one package."""
        pred = float(cat.get("baseline_pred") or 0.0)
        has_full = bool(cat.get("has_full_quote"))
        item_cnt = int(cat.get("item_rollup_cnt") or 0)
        q_min = (
            float(cat["full_min"])
            if has_full
            else (float(cat["item_rollup_min"]) if item_cnt > 0 else None)
        )
        q_max = (
            float(cat["full_max"])
            if has_full
            else (float(cat["item_rollup_max"]) if item_cnt > 0 else None)
        )
        q_mid = (
            float(cat["full_mid"])
            if has_full
            else (float(cat["item_rollup_mid"]) if item_cnt > 0 else None)
        )
        basis_pred = (
            pred if has_full else float(cat.get("item_rollup_pred") or 0.0)
        )
        has_basis = q_mid is not None and basis_pred > 0
        var_amt = (q_mid - basis_pred) if has_basis else None
        var_pct = (
            (var_amt / basis_pred * 100.0) if var_amt is not None else None
        )
        var_str = (
            self.reporter.formatVariance(q_mid, basis_pred)
            if has_basis
            else "n/a"
        )
        return {
            "baseline_pred": pred,
            "has_full_quote": has_full,
            "partial_item_cnt": item_cnt,
            "quoted_min": q_min,
            "quoted_max": q_max,
            "quoted_mid": q_mid,
            "variance_amount": var_amt,
            "variance_pct": var_pct,
            "variance_str": var_str,
        }

    def _buildPackages(
        self,
        bom_categories: Sequence[Mapping[str, Any]],
        vendors_by_pkg: Mapping[str, Sequence[Dict[str, Any]]],
    ) -> Tuple[Dict[str, int], List[Dict[str, Any]]]:
        """Build per-package funnel counts, variance summary, and vendors."""
        totals = self._emptyFunnel()
        packages: List[Dict[str, Any]] = []
        for cat in bom_categories:
            rfq_id = str(cat["rfq_id"])
            pkg_vendors = list(vendors_by_pkg.get(rfq_id) or ())
            funnel = self._emptyFunnel()
            for v_row in pkg_vendors:
                b_key = v_row["funnel_bucket"]
                funnel[b_key] += 1
                totals[b_key] += 1
            pkg_entry: Dict[str, Any] = {
                "rfq_id": rfq_id,
                "domain_silo": core.VarianceResolver.classifyDomain(rfq_id),
                "vendor_count": len(pkg_vendors),
                "funnel": funnel,
            }
            pkg_entry.update(self._packageQuoteStats(cat))
            pkg_entry["vendors"] = pkg_vendors
            packages.append(pkg_entry)
        return totals, packages

    def _buildVarianceModes(
        self, bom_categories: Sequence[Mapping[str, Any]]
    ) -> Dict[str, Any]:
        """Build SKU sensitivity variance rollups across configured modes."""
        resolver = core.VarianceResolver(self.config)
        cur = self.config.currency
        modes = resolver.listModes()
        by_mode: Dict[str, Dict[str, Any]] = {}
        if resolver.isEnabled() and modes:
            for m_id in modes:
                by_mode[m_id] = resolver.buildRollup(
                    bom_categories, sizing_mode=m_id, currency=cur
                )
        else:
            fallback = resolver.buildRollup(bom_categories, currency=cur)
            by_mode[str(fallback.get("sizing_mode") or "default")] = fallback
        return {
            "enabled": resolver.isEnabled(),
            "default_sku_id": resolver.default_sku_id,
            "available_modes": list(modes),
            "modes": by_mode,
        }

    @staticmethod
    def _classifyActionKind(v_entry: Mapping[str, Any]) -> Tuple[str, str]:
        """Return (action_type, call_tier) for an actionable vendor row."""
        st_val = v_entry["status"]
        urg = v_entry["urgency"]
        if st_val == "VENDOR_REPLIED_ACTION_NEEDED":
            return "unread_vendor_reply", ""
        if st_val == "BOUNCED_UNREACHED":
            return "call_bounced", "P0_BOUNCED"
        if st_val == "BOUNCED_REPLACEMENT_QUEUED":
            return "send_replacement", ""
        if urg.get("needs_call") and urg.get("is_stalled"):
            return "overdue_followup", "P2_STALLED"
        if urg.get("needs_call"):
            return "call_portal", "P1_PORTAL_PHONE"
        return "", ""

    def _buildSingleAction(
        self,
        rec: dict,
        v_entry: Mapping[str, Any],
        t_st: Mapping[str, Any],
        s_obj: Mapping[str, Any],
        kind: str,
        call_tier: str,
    ) -> Dict[str, Any]:
        """Build one prioritized operator next_actions entry."""
        key = str(v_entry["key"])
        slug = self.config.project_slug
        msgs = list((t_st.get("messages") or {}).values())
        inbound = [m for m in msgs if m.get("direction") == "VENDOR_INBOUND"]
        latest_subj = str(inbound[-1].get("subject") or "") if inbound else ""
        script_fn = getattr(self.call_mgr, "callScript", None) or getattr(
            self.call_mgr, "build_call_script"
        )
        url_fn = getattr(self.call_mgr, "gmailThreadUrl", None) or getattr(
            self.call_mgr, "build_gmail_thread_url"
        )
        script = (
            script_fn(
                rec, call_tier, v_entry["timing"],
                v_entry["bounced_emails"], v_entry["delivered_emails"],
            )
            if call_tier else ""
        )
        pointer = (
            f"rfq {slug} calls --only {key}" if call_tier else (
                f"rfq {slug} prep-cycle"
                if kind == "unread_vendor_reply"
                else f"rfq {slug} send --only {key}"
            )
        )
        open_qs = list(v_entry.get("unanswered_questions") or ())
        open_txt = str(s_obj.get("open_items") or "; ".join(open_qs))
        return {
            "key": key,
            "rfq_id": v_entry["rfq_id"],
            "vendor_name": v_entry["vendor_name"],
            "action_type": kind,
            "priority": int(v_entry["urgency"]["priority"]),
            "badge": str(v_entry["urgency"]["badge"]),
            "days_since_touch": v_entry["timing"].get("days_since_touch"),
            "unread_inbound_count": len(inbound),
            "latest_inbound_subject": latest_subj,
            "bom_item_ids": list(v_entry.get("bom_item_ids") or ()),
            "compute_sku_coverage": dict(v_entry.get("compute_sku_coverage") or {}),
            "quote_date": str(v_entry.get("quote_date") or ""),
            "quote_age_days": v_entry.get("quote_age_days"),
            "quote_stale": bool(v_entry.get("quote_stale")),
            "unanswered_questions": open_qs,
            "open_questions": open_txt,
            "phone": v_entry["phone"],
            "emails": list(v_entry["emails"]),
            "gmail_url": url_fn(rec, t_st=dict(t_st), gmail_user=self.config.gmail_user),
            "call_tier": call_tier,
            "call_script_pointer": pointer,
            "call_script": script,
        }

    def _buildNextActions(
        self,
        records_by_key: Mapping[str, dict],
        vendor_entries: Sequence[Dict[str, Any]],
        state: dict,
        summaries: Mapping[str, Any],
    ) -> List[Dict[str, Any]]:
        """Build sorted next_actions list across all actionable threads."""
        threads_dict = (state or {}).get("threads") or {}
        sum_entries = (summaries or {}).get("summaries") or {}
        actions: List[Dict[str, Any]] = []
        for v_entry in vendor_entries:
            kind, call_tier = self._classifyActionKind(v_entry)
            if not kind:
                continue
            key = v_entry["key"]
            actions.append(
                self._buildSingleAction(
                    records_by_key[key],
                    v_entry,
                    threads_dict.get(key) or {},
                    sum_entries.get(key) or {},
                    kind,
                    call_tier,
                )
            )
        actions.sort(
            key=lambda item: (
                item["priority"],
                -(
                    int(item["days_since_touch"])
                    if item["days_since_touch"] is not None
                    else 0
                ),
                item["key"],
            )
        )
        return actions

    def buildPayload(
        self,
        records: Sequence[dict],
        state: dict,
        ledger: dict,
        role: str = "root",
        stalled_days: int = Reporter.DEFAULT_STALLED_DAYS,
        now_ts: Optional[float] = None,
        thread_summaries: Optional[dict] = None,
    ) -> Dict[str, Any]:
        """Build role-scoped Gate-1 viability cockpit dictionary."""
        norm_role = self.validateRole(role)
        eff_now = float(now_ts if now_ts is not None else time.time())
        build_fn = getattr(self.reporter, "buildModel", None) or getattr(
            self.reporter, "build_status_model"
        )
        status_model = build_fn(
            records, state, ledger, stalled_days=stalled_days, now_ts=eff_now
        )
        quotes_dict = (ledger or {}).get("quotes") or {}
        ledger_upd = str((ledger or {}).get("last_updated") or "")
        load_sum = getattr(self.store, "loadSummaries", None) or getattr(
            self.store, "load_thread_summaries"
        )
        summaries = thread_summaries if thread_summaries is not None else load_sum()
        fin = core.VarianceResolver.loadFinance(self.paths, self.config)
        q_map, ns_meta = self._discoverQuestions(records, summaries)
        records_by_key = {str(r["key"]): r for r in records}
        all_entries = [
            self._buildVendorEntry(
                r, state, quotes_dict, stalled_days, eff_now,
                finance=fin, questions_map=q_map, ledger_updated=ledger_upd,
            )
            for r in records
        ]
        vendors_by_pkg: Dict[str, List[Dict[str, Any]]] = {}
        for entry in all_entries:
            if not entry["is_outreach"]:
                vendors_by_pkg.setdefault(entry["rfq_id"], []).append(entry)
        funnel_totals, packages = self._buildPackages(
            status_model["bom_categories"], vendors_by_pkg
        )
        fin_align = {
            **core.VarianceResolver.formatFinanceSummary(fin, all_entries),
            **ns_meta,
        }
        raw_payload: Dict[str, Any] = {
            "schema_version": self.SCHEMA_VERSION,
            "project_slug": self.config.project_slug,
            "report_title": self.config.report_title,
            "role": norm_role,
            "redacted": False,
            "currency": self.config.currency,
            "stalled_days": stalled_days,
            "last_sync": status_model["last_sync"],
            "generated_at": status_model["generated_at"],
            "finance_alignment": fin_align,
            "funnel_totals": funnel_totals,
            "bom_rollup": copy.deepcopy(status_model["rollup"]),
            "packages": packages,
            "compute_variance_by_mode": self._buildVarianceModes(
                status_model["bom_categories"]
            ),
            "next_actions": self._buildNextActions(
                records_by_key, all_entries, state, summaries
            ),
        }
        return self.projectForRole(raw_payload, norm_role)

    @classmethod
    def _redactSkuRow(cls, s_row: Dict[str, Any]) -> None:
        """Redact quoted pricing and variance fields on one SKU row."""
        s_row["quoted_min"] = s_row["quoted_max"] = s_row["quoted_mid"] = None
        s_row["mid_variance_amount"] = s_row["mid_variance_pct"] = None
        s_row["mid_variance_str"] = cls.REDACTED_TOKEN

    @classmethod
    def _redactAdvisorCopy(cls, doc: Dict[str, Any]) -> Dict[str, Any]:
        """Redact vendor quote pricing and email addresses for advisor role."""
        doc["redacted"] = True
        rollup = doc.get("bom_rollup") or {}
        for num_k in (
            "quoted_pkg_min", "quoted_pkg_max", "quoted_pkg_mid",
            "partial_item_min", "partial_item_max", "partial_item_mid",
        ):
            rollup[num_k] = None
        for str_k in ("quoted_pkg_variance", "partial_item_variance"):
            rollup[str_k] = cls.REDACTED_TOKEN
        for s_row in rollup.get("sku_sensitivity") or ():
            cls._redactSkuRow(s_row)
        for pkg in doc.get("packages") or ():
            pkg["quoted_min"] = pkg["quoted_max"] = pkg["quoted_mid"] = None
            pkg["variance_amount"] = pkg["variance_pct"] = None
            pkg["variance_str"] = cls.REDACTED_TOKEN
            for v_row in pkg.get("vendors") or ():
                v_row["quote_amount"] = None
                v_row["quoted_price_raw"] = (
                    cls.REDACTED_TOKEN if v_row.get("quoted_price_raw") else ""
                )
                v_row["item_quotes"] = {}
                v_row["quote_notes"] = (
                    cls.REDACTED_TOKEN if v_row.get("quote_notes") else ""
                )
                v_row["unanswered_questions"] = [
                    cls.redactEmails(q)
                    for q in (v_row.get("unanswered_questions") or ())
                ]
                v_row["emails"] = []
                v_row["delivered_emails"] = []
                v_row["bounced_emails"] = {}
        modes_map = (doc.get("compute_variance_by_mode") or {}).get("modes") or {}
        for m_payload in modes_map.values():
            for s_row in m_payload.get("sku_rows") or ():
                cls._redactSkuRow(s_row)
        for act in doc.get("next_actions") or ():
            act["emails"] = []
            act["gmail_url"] = cls.redactEmails(act.get("gmail_url") or "")
            act["call_script"] = cls.redactEmails(act.get("call_script") or "")
            act["open_questions"] = cls.redactEmails(act.get("open_questions") or "")
            act["unanswered_questions"] = [
                cls.redactEmails(q)
                for q in (act.get("unanswered_questions") or ())
            ]
        return doc

    @classmethod
    def projectForRole(
        cls, payload: Mapping[str, Any], role: str
    ) -> Dict[str, Any]:
        """Return deep-copied cockpit payload projected to viewer role."""
        norm_role = cls.validateRole(role)
        out = copy.deepcopy(dict(payload))
        out["role"] = norm_role
        if norm_role == "advisor":
            return cls._redactAdvisorCopy(out)
        out["redacted"] = False
        return out

    def exportCockpit(
        self,
        records: Sequence[dict],
        state: dict,
        ledger: dict,
        role: str = "root",
        output_path: Optional[Path] = None,
        stalled_days: int = Reporter.DEFAULT_STALLED_DAYS,
        now_ts: Optional[float] = None,
        thread_summaries: Optional[dict] = None,
    ) -> Tuple[Path, Dict[str, Any]]:
        """Build and atomically persist cockpit_summary.json; return receipt."""
        payload = self.buildPayload(
            records,
            state,
            ledger,
            role=role,
            stalled_days=stalled_days,
            now_ts=now_ts,
            thread_summaries=thread_summaries,
        )
        target = (
            Path(output_path).resolve() if output_path else self.outputPath()
        )
        core.StateStore.saveJsonAtomic(target, payload)
        return target, payload

    # Backward-compatible snake_case aliases for CLI and orchestrator callers.
    default_output_path = outputPath
    validate_role = validateRole
    classify_funnel_bucket = classifyBucket
    redact_emails_in_text = redactEmails
    build_cockpit_payload = buildPayload
    project_for_role = projectForRole
    export_cockpit = exportCockpit
