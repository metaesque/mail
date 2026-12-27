"""Offline RFQ vendor stall, open-question, and next-step rollup compiler."""

"""Offline RFQ vendor stall, open-question, and next-step rollup compiler."""

import argparse
import datetime
import email
import email.utils
import json
from pathlib import Path
import re
import sys
import time
from typing import (
    Any, Callable, Dict, List, Mapping, Optional, Sequence, Set, Tuple
)

from mxy.mail import catalog  # PackageCatalog
from mxy.mail import core  # Paths, ProjectConfig, StateStore
from mxy.mail import message  # EpisodePartitioner, SidecarWriter, TranscriptCompiler

from .DossierStitcher import DossierStitcher
from .QuoteClassifier import QuoteClassifier
from .SummaryStore import SummaryStore


class NextStepsCompiler:
    """Compiles offline NEXT_STEPS.md and next_steps.json campaign rollups."""

    SCHEMA_VERSION: str = "1.0"
    MD_FILENAME: str = "NEXT_STEPS.md"
    JSON_FILENAME: str = "next_steps.json"
    DEFAULT_STALLED_DAYS: int = 7
    DEFAULT_VARIANCE_PCT: float = 15.0
    CLI_SUBCOMMANDS: Tuple[str, ...] = ("next-steps",)
    CLI_VALUE_FLAGS: Tuple[str, ...] = (
        "--project", "--variance-pct", "--md-out", "--json-out"
    )
    CATEGORIES: Tuple[str, ...] = (
        "BALL_IN_OUR_COURT", "VENDOR_STALLED_7D+",
        "UNANSWERED_QUESTIONS", "QUOTE_VARIANCE_REVIEW"
    )
    _RESOLVED_STATES: Set[str] = set(
        "resolved answered closed done complete".split()
    )
    _PLACEHOLDER_QS: Set[str] = {"", "none", "n/a", "na", "nil", "-", "—"}
    _YAML_RE = re.compile(r"\A---\n(.*?)\n---(?:\n|\Z)", re.S)
    _EDGE_RE = re.compile(
        r'-\s*(?:from|parent|src):\s*"?([^"\n]+?)"?\s*\n'
        r'\s*(?:to|child|dst):\s*"?([^"\n]+?)"?(?:\s|$)'
    )
    _NODE_HDR_RE = re.compile(
        r"^##\s+.*?\b(n\d{1,6})\b.*?\b(EMAIL_OUTBOUND|EMAIL_INBOUND|"
        r"DSN_BOUNCE|CALL_LOG|METACOMM_MSG|AUDIOX_MEETING)\b"
    )
    _RFC_RE = re.compile(r"```rfc822\n(.*?)\n```", re.S)
    _TEXT_RE = re.compile(r"```text\n(.*?)\n```", re.S)
    _META_RE = re.compile(r"^[-*]\s+\*\*([A-Za-z0-9_-]+):\*\*\s*(.+)$", re.M)
    _MONEY_RE = re.compile(
        r"(?:\x24|USD|CAD)\s*([0-9][0-9,]*(?:\.[0-9]+)?)\s*([kKmM])?|"
        r"([0-9][0-9,]*(?:\.[0-9]+)?)\s*([kKmM])?\s*(?:USD|CAD)"
    )

    def __init__(
        self, paths: core.Paths, store: Optional[core.StateStore] = None,
        config: Optional[core.ProjectConfig] = None,
        clock_fn: Callable[[], float] = time.time
    ) -> None:
        """Bind workspace paths, state store, campaign config, and clock."""
        self.paths = paths
        cfg = config or getattr(store, "config", None) or core.ProjectConfig.load(
            paths.configPath, domain_project=paths.domain_project
        )
        self.config = cfg
        self.store = store or core.StateStore(paths, config=cfg)
        self.stitcher = DossierStitcher(paths, config=cfg)
        self.summary_store = SummaryStore(paths, config=cfg)
        self.clock_fn = clock_fn

    def mdPath(self) -> Path:
        """Return canonical domain output path for NEXT_STEPS.md."""
        p = getattr(self.paths, "nextStepsMdPath", None)
        return p if isinstance(p, Path) else self.paths.domain_rfq_dir / self.MD_FILENAME

    def jsonPath(self) -> Path:
        """Return canonical domain output path for next_steps.json."""
        p = getattr(self.paths, "nextStepsJsonPath", None)
        return p if isinstance(p, Path) else self.paths.domain_rfq_dir / self.JSON_FILENAME

    @staticmethod
    def _parseTs(raw_val: Any) -> float:
        """Parse numeric epoch, ISO-8601, or RFC 2822 timestamp string."""
        if isinstance(raw_val, (int, float)) and not isinstance(raw_val, bool):
            return max(float(raw_val), 0.0)
        txt = str(raw_val or "").strip()
        if not txt:
            return 0.0
        try:
            return max(float(txt), 0.0)
        except ValueError:
            pass
        parsed = QuoteClassifier.parseDateTs(
            txt[:-1] + "+00:00" if txt.endswith("Z") else txt
        )
        if parsed > 0.0:
            return parsed
        try:
            return email.utils.parsedate_to_datetime(txt).timestamp()
        except (TypeError, ValueError, IndexError):
            return 0.0

    @classmethod
    def _finalizeNode(
        cls, seed: Dict[str, Any], policy: Optional[core.IdentityPolicy] = None
    ) -> Dict[str, Any]:
        """Populate defaults, actor direction, and substantive watermark."""
        node: Dict[str, Any] = {
            "external_id": "", "timestamp": 0.0, "date": "", "subject": "",
            "from": "", "in_reply_to": "", "references": [], "body": "",
            "attachments": [], "is_ooo": False, "direction": "inbound",
            "audiox_transcript": "", **seed
        }
        if node["timestamp"] <= 0.0:
            node["timestamp"] = cls._parseTs(node["date"])
        kind, mc_dir = node["kind"], str(node.get("direction") or "").lower()
        eff_pol = policy or core.IdentityPolicy.fromConfig()
        if kind in ("EMAIL_OUTBOUND", "EMAIL_INBOUND") and not node["is_ooo"] and node.get("from"):
            if eff_pol.isFirstPartySender(node["from"]):
                kind = "EMAIL_OUTBOUND"
                node["kind"] = kind
        is_out = kind in ("EMAIL_OUTBOUND", "CALL_LOG", "AUDIOX_MEETING") or (
            kind == "METACOMM_MSG" and mc_dir == "outbound"
        )
        is_in = (kind == "EMAIL_INBOUND" and not node["is_ooo"]) or (
            kind == "METACOMM_MSG" and mc_dir != "outbound"
        )
        node["actor"] = "ours" if is_out else ("vendor" if is_in else "noise")
        node["is_substantive"] = message.TranscriptCompiler.isSubstantive(node)
        return node

    @classmethod
    def _parseSection(
        cls, sec: str, policy: Optional[core.IdentityPolicy] = None
    ) -> Optional[Dict[str, Any]]:
        """Parse one H2 transcript node section into a finalized DAG node."""
        first, _, rest = sec.partition("\n")
        hdr = cls._NODE_HDR_RE.match(first.strip())
        if not hdr:
            return None
        dt_raw = first.split("—", 1)[1].strip() if "—" in first else ""
        dt_val = "" if dt_raw == "unknown" else dt_raw
        seed: Dict[str, Any] = {
            "node_id": hdr.group(1), "kind": hdr.group(2),
            "date": dt_val, "is_ooo": "[ooo]" in first.lower(),
        }
        rfc_hit = cls._RFC_RE.search(rest)
        if rfc_hit:
            msg = email.message_from_string(rfc_hit.group(1))
            irt = message.EpisodePartitioner.parseRefs(msg.get("In-Reply-To"))
            seed.update({
                "from": str(msg.get("From") or "").strip(),
                "date": str(msg.get("Date") or dt_val).strip(),
                "subject": str(msg.get("Subject") or "").strip(),
                "external_id": str(msg.get("Message-ID") or "").strip(),
                "in_reply_to": irt[0] if irt else "",
                "references": message.EpisodePartitioner.parseRefs(msg.get("References")),
            })
            if "ooo" in str(msg.get("X-WMC-Auto-Reply") or "").lower():
                seed["is_ooo"] = True
        else:
            for mk, mv in ((h.group(1).lower(), h.group(2).strip()) for h in cls._META_RE.finditer(rest)):
                if mk == "source-id":
                    seed["external_id"] = mv
                elif mk == "channel" and "(outbound:" in mv.lower():
                    seed["direction"] = "outbound"
                elif mk == "audiox-transcript":
                    seed["audiox_transcript"] = mv
        txt_hit = cls._TEXT_RE.search(rest)
        if txt_hit:
            seed["body"] = txt_hit.group(1).strip()
        elif not rfc_hit:
            skip = ("* **", "- **", "### ", "```")
            seed["body"] = "\n".join(x for x in rest.splitlines() if not x.strip().startswith(skip)).strip()
        if "### Attachment" in rest or "attachments/_" in rest:
            seed["attachments"] = [{"sidecar": True}]
        return cls._finalizeNode(seed, policy=policy)

    @classmethod
    def _fallbackNodes(
        cls,
        t_st: Mapping[str, Any],
        calls: Sequence[Mapping[str, Any]],
        policy: Optional[core.IdentityPolicy] = None,
    ) -> List[Dict[str, Any]]:
        """Synthesize DAG nodes from dispatch state when transcript is absent."""
        eff_pol = policy or core.IdentityPolicy.fromConfig()
        k_map = {"BOUNCE_DSN": "DSN_BOUNCE", "WADE_OUTBOUND": "EMAIL_OUTBOUND"}
        rows: List[Tuple[float, int, Dict[str, Any]]] = []
        for idx, m in enumerate((t_st.get("messages") or {}).values()):
            if not isinstance(m, Mapping):
                continue
            d_tag = eff_pol.classifyDirection(m, existing_direction=str(m.get("direction") or ""))
            ts = cls._parseTs(m.get("timestamp") or m.get("date"))
            txt = m.get("delta_body") or m.get("body") or m.get("full_body") or ""
            rows.append((ts, idx, {
                "kind": k_map.get(d_tag, "EMAIL_INBOUND"), "timestamp": ts,
                "from": str(m.get("from") or ""), "external_id": str(m.get("message_id") or ""),
                "date": str(m.get("date") or ""), "subject": str(m.get("subject") or ""),
                "in_reply_to": str(m.get("in_reply_to") or ""),
                "references": message.EpisodePartitioner.parseRefs(m.get("references")),
                "attachments": list(m.get("attachments") or ()),
                "is_ooo": d_tag == "VENDOR_OOO", "body": str(txt).strip(),
            }))
        for idx, c in enumerate(calls or (), len(rows)):
            ts = cls._parseTs(c.get("timestamp") or c.get("date"))
            rows.append((ts, idx, {
                "kind": "CALL_LOG", "timestamp": ts, "date": str(c.get("date") or ""),
                "external_id": str(c.get("filename") or ""), "body": str(c.get("text") or "").strip(),
            }))
        rows.sort(key=lambda r: (r[0], r[1]))
        return [cls._finalizeNode({**r[2], "node_id": f"n{i:04d}"}, policy=eff_pol) for i, r in enumerate(rows, 1)]

    @classmethod
    def parseTranscript(
        cls,
        vendor_dir: Path,
        t_state: Optional[Mapping[str, Any]] = None,
        call_logs: Sequence[Mapping[str, Any]] = (),
        policy: Optional[core.IdentityPolicy] = None,
    ) -> Dict[str, Any]:
        """Parse transcript.md (+ epochs) into frontmatter, nodes, and DAG."""
        shards = sorted(vendor_dir.glob("transcript_epoch_*.md")) if vendor_dir.is_dir() else []
        active_p = vendor_dir / "transcript.md"
        if active_p.is_file():
            shards.append(active_p)
        fm: Dict[str, str] = {}
        edge_set: Set[Tuple[str, str]] = set()
        nodes: List[Dict[str, Any]] = []
        for s_path in shards:
            txt = s_path.read_text(encoding="utf-8", errors="replace")
            if s_path == active_p or not fm:
                fm = DossierStitcher.parseFrontmatter(txt)
            y_hit = cls._YAML_RE.match(txt)
            for s, d in cls._EDGE_RE.findall(y_hit.group(1) if y_hit else ""):
                if s.strip() and d.strip() and s.strip() != d.strip():
                    edge_set.add((s.strip(), d.strip()))
            body_txt = txt[y_hit.end():] if y_hit else txt
            nodes.extend(n for sec in re.split(r"(?m)^(?=## (?:\[?n\d))", body_txt) if (n := cls._parseSection(sec, policy=policy)) is not None)
        if not nodes and isinstance(t_state, Mapping):
            nodes = cls._fallbackNodes(t_state, call_logs, policy=policy)
        by_ext: Dict[str, str] = {}
        for n in nodes:
            ext = str(n.get("external_id") or "").strip()
            for tok in message.EpisodePartitioner.parseRefs(ext):
                by_ext[tok] = n["node_id"]
            if ext:
                by_ext.setdefault(ext, n["node_id"])
        for n in nodes:
            for tok in message.EpisodePartitioner.parseRefs(n.get("in_reply_to")) or list(reversed(n.get("references") or ())):
                if by_ext.get(tok) and by_ext[tok] != n["node_id"]:
                    edge_set.add((by_ext[tok], n["node_id"]))
                    break
        kids: Dict[str, List[str]] = {n["node_id"]: [] for n in nodes}
        for s, d in sorted(edge_set):
            if s in kids:
                kids[s].append(d)
        subs = [n["node_id"] for n in nodes if n.get("is_substantive")]
        return {
            "has_transcript": active_p.is_file(), "frontmatter": fm, "nodes": nodes, "children": kids,
            "edges": [{"from": s, "to": d} for s, d in sorted(edge_set)],
            "leaf_node_ids": [k for k, v in kids.items() if not v],
            "last_substantive_node_id": str(fm.get("last_substantive_node_id") or (subs[-1] if subs else "")),
        }

    def _collectQuestions(
        self, ctx: Mapping[str, Any], summaries: Any = None
    ) -> List[Dict[str, Any]]:
        """Harvest and deduplicate unanswered questions across 3 sources."""
        base_ref = ctx["base_ref"]
        key, vendor = str(base_ref["rfq_key"]), str(base_ref["vendor_name"])
        def_own, seen, items = ("ours" if ctx["ball_ours"] else "vendor"), set(), []

        def _push(q_raw: Any, owner: str, src: str, nid: str) -> None:
            clean = re.sub(r"\s+", " ", DossierStitcher.sanitizeText(q_raw).strip())
            clean = clean.lstrip("-* ").strip()
            norm = re.sub(r"[^a-z0-9]+", "", clean.lower())
            if not clean or clean.lower() in self._PLACEHOLDER_QS or len(norm) < 5 or norm in seen:
                return
            seen.add(norm)
            act = (
                f"Draft reply answering vendor question on {key}" if owner == "ours"
                else f"Follow up with {vendor} for pending answer on {key}"
            )
            items.append({
                **base_ref, "category": "UNANSWERED_QUESTIONS", "owner": owner,
                "source": src, "node_id": nid, "question": clean,
                "days_open": ctx["days_ref"], "recommended_action": act
            })

        for r in self.stitcher.readRecords(key, kinds=("QA", "ISSUE", "DEPENDENCY", "TICKLER")):
            st = str(r.get("status") or r.get("state") or "").lower()
            ans = bool(r.get("answer") or r.get("resolution"))
            if st in self._RESOLVED_STATES or (ans and st not in ("open", "unanswered", "pending")):
                continue
            qt = r.get("question") or r.get("summary") or r.get("issue") or r.get("text")
            ro = str(r.get("owner") or r.get("awaiting") or "").lower()
            own = "ours" if ro in ("ours", "us", "wade", "buyer", "internal") else ("vendor" if ro else def_own)
            _push(qt, own, "analysis_records", str(r.get("node_id") or ""))

        s_ent = self.summary_store.resolveEntry(key, summaries_payload=summaries)
        if not isinstance(s_ent, Mapping) and isinstance(summaries, Mapping):
            raw_m = summaries.get("summaries")
            s_ent = raw_m.get(key) if isinstance(raw_m, Mapping) else None
        if isinstance(s_ent, Mapping):
            rq = s_ent.get("open_questions") or s_ent.get("open_items")
            qs = rq if isinstance(rq, (list, tuple)) else re.split(r"[\n;]+", str(rq or ""))
            for q_el in qs:
                _push(q_el, def_own, "thread_summary", str(s_ent.get("through_message_id") or ""))

        nodes, rk_fn = ctx["nodes"], DossierStitcher.nodeRank
        o_rk = max((rk_fn(n["node_id"]) for n in nodes if n["actor"] == "ours"), default=0)
        i_rk = max((rk_fn(n["node_id"]) for n in nodes if n["actor"] == "vendor" and n["is_substantive"]), default=0)
        for n in nodes:
            if not n["is_substantive"]:
                continue
            rk = rk_fn(n["node_id"])
            own = "ours" if (n["actor"] == "vendor" and rk > o_rk) else ("vendor" if (n["actor"] == "ours" and rk > i_rk) else "")
            if not own:
                continue
            found: List[str] = []
            for ln in DossierStitcher.sanitizeText(n["body"]).splitlines():
                s = ln.strip()
                if "?" in s and not s.startswith(">") and "://" not in s:
                    for p in re.split(r"(?<=\?)\s+", s.lstrip("-*0123456789.) ").strip()):
                        if p.strip().endswith("?") and 10 <= len(p.strip()) <= 240:
                            found.append(p.strip())
            for q_s in found[:4]:
                _push(q_s, own, "transcript_dag", n["node_id"])
        return items

    @classmethod
    def _layerQuoteAmt(cls, recs: Sequence[Mapping[str, Any]]) -> Optional[float]:
        """Extract first positive numeric amount from Layer-A QUOTE records."""
        for r in recs:
            for fld in ("amount", "price", "quoted_price_usd", "quoted_price_cad"):
                v = r.get(fld)
                if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
                    return float(v)
                hit = cls._MONEY_RE.search(str(v or ""))
                if hit:
                    ns = (hit.group(1) or hit.group(3) or "").replace(",", "")
                    ms = (hit.group(2) or hit.group(4) or "").lower()
                    mult = 1e3 if ms == "k" else (1e6 if ms == "m" else 1.0)
                    if float(ns) * mult > 0.0:
                        return float(ns) * mult
        return None

    def analyzeThread(
        self, record: dict, state: Mapping[str, Any], quotes_dict: Mapping[str, dict],
        now_ts: float, summaries: Optional[Mapping[str, Any]] = None,
        finance: Optional[Mapping[str, Any]] = None, ledger_updated: str = ""
    ) -> Dict[str, Any]:
        """Analyze one counterparty thread DAG, watermarks, BOM/SKU, and quote state."""
        key, policy = str(record["key"]), self.config.identityPolicy
        t_st = dict(((state.get("threads") or {}) if isinstance(state, Mapping) else {}).get(key) or {})
        raw_m = t_st.get("messages")
        if isinstance(raw_m, Mapping):
            t_st["messages"] = {
                mk: ({**mv, "direction": policy.classifyDirection(mv)} if isinstance(mv, Mapping) else mv)
                for mk, mv in raw_m.items()
            }
        eff_st = core.StateStore.offlineStatus(dict(state or {}), key, t_st)
        v_dir = self.paths.vendorThreadsDir / key
        calls = core.StateStore.loadVendorLogs(v_dir)
        dag = self.parseTranscript(v_dir, t_state=t_st, call_logs=calls, policy=policy)
        fresh = self.stitcher.inspectFreshness(key, t_state=t_st)
        tm = QuoteClassifier.computeTiming(t_st, calls, str(((state or {}).get("sent") or {}).get(key) or ""), now_ts=now_ts)
        ours = [n for n in dag["nodes"] if n["actor"] == "ours"]
        ins = [n for n in dag["nodes"] if n["actor"] == "vendor" and n["is_substantive"]]
        l_our, l_in = (ours[-1] if ours else None), (ins[-1] if ins else None)
        our_ts = max(float(tm.get("last_outbound_ts") or 0.0), float(tm.get("last_call_ts") or 0.0), float(l_our["timestamp"]) if l_our else 0.0)
        in_ts = max(float(tm.get("last_inbound_ts") or 0.0), float(l_in["timestamp"]) if l_in else 0.0)
        cur = self.config.currency
        bm = catalog.PackageCatalog.bomMeta(record, config=self.config)
        base = float(bm.get("baseline_cad" if cur.upper() == "CAD" else "baseline_usd") or bm.get("baseline_usd") or 0.0)
        qe = quotes_dict.get(key)
        scope = QuoteClassifier.inferScope(record, qe, currency=cur)
        iq = QuoteClassifier.itemQuotesMap(record, qe, currency=cur)
        qa = QuoteClassifier.numericQuote(qe, currency=cur) or (float(sum(iq.values())) if iq else None)
        l_quotes = self.stitcher.readRecords(key, kinds=("QUOTE",))
        fin = finance if finance is not None else core.VarianceResolver.loadFinance(self.paths, self.config)
        align = core.VarianceResolver.alignThread(
            record, qe, finance=fin, config=self.config, now_ts=now_ts,
            last_inbound_ts=in_ts, layer_quotes=l_quotes, ledger_updated=ledger_updated,
        )
        parked, decl = (eff_st == "COMPLETE_FOR_NOW"), (scope == "declined")
        court_msgs = [
            {"direction": "WADE_OUTBOUND" if n["actor"] == "ours" else "VENDOR_INBOUND", "from": n.get("from", "")}
            for n in dag["nodes"]
            if n["actor"] == "ours" or (n["actor"] == "vendor" and n["is_substantive"])
        ]
        court = policy.classifyCourt(court_msgs, acked=parked, sent_initial=bool(our_ts > 0.0), status_hint=eff_st)
        ball = (not decl) and court == core.IdentityPolicy.COURT_OURS
        fb_d = tm.get("days_since_touch")
        d_wait = int(max(0.0, now_ts - in_ts) // 86400) if in_ts > 0 else fb_d
        d_stl = int(max(0.0, now_ts - our_ts) // 86400) if (our_ts > 0 and now_ts >= our_ts) else fb_d
        vn = DossierStitcher.sanitizeText(record.get("vendor_name") or record.get("name") or key).strip()
        b_ref: Dict[str, Any] = {
            "rfq_key": key, "rfq_id": str(record.get("rfq_id") or ""), "vendor_name": vn,
            "baseline_amount": base, "bom_item_ids": align["bom_item_ids"],
            "compute_sku_coverage": align["compute_sku_coverage"], "quote_date": align["quote_date"],
            "quote_age_days": align["quote_age_days"], "quote_stale": align["quote_stale"],
        }
        qs = [] if (parked or decl) else self._collectQuestions(
            {"base_ref": b_ref, "nodes": dag["nodes"], "ball_ours": ball, "days_ref": d_wait if ball else d_stl},
            summaries,
        )
        b_ref["unanswered_questions"] = [q["question"] for q in qs]
        b_ref["unanswered_question_count"] = len(qs)
        return {
            **b_ref, "base_ref": b_ref, "bom_line_items": align["bom_line_items"], "record": record,
            "status": eff_st, "court": court, "is_parked": parked, "is_declined": decl, "dag": dag,
            "freshness": fresh, "our_ts": our_ts, "last_our": l_our, "last_in": l_in, "ball_ours": ball,
            "days_waiting": d_wait, "days_stalled": d_stl, "timing": tm, "quote_scope": scope,
            "quote_amount": qa, "item_quotes": iq, "questions": qs, "layer_quotes": l_quotes,
        }

    def _varianceItem(
        self, info: Mapping[str, Any], spread: Set[str], v_pct: float
    ) -> Optional[Dict[str, Any]]:
        """Evaluate one analyzed thread for QUOTE_VARIANCE_REVIEW triggers."""
        if info["is_declined"]:
            return None
        qa, l_qs, scope = info["quote_amount"], info["layer_quotes"], info["quote_scope"]
        eff = qa if qa is not None else self._layerQuoteAmt(l_qs)
        if eff is None and scope == "none" and not l_qs:
            return None
        base = float(info["baseline_amount"] or 0.0)
        b_items = info["record"].get("bom_items") or ()
        if scope == "partial" and info["item_quotes"] and b_items:
            sp = sum(float(b.get("predicted_amount") or 0.0) for b in b_items if int(b.get("item_num") or 0) in info["item_quotes"])
            base = sp if sp > 0.0 else base
        has_b = eff is not None and base > 0.0
        v_amt = (eff - base) if has_b else None
        vp = (v_amt / base * 100.0) if v_amt is not None else None
        trigs: List[str] = []
        if vp is not None and abs(vp) >= v_pct:
            trigs.append("high_baseline_variance")
        if info["rfq_id"] in spread and qa is not None:
            trigs.append("package_quote_spread")
        if scope in ("partial", "pending_rom"):
            trigs.append("partial_or_rom_scope")
        if qa is None and l_qs:
            trigs.append("unreconciled_synthesis_quote")
        if info.get("quote_stale"):
            trigs.append("stale_quote_14d")
        if not trigs:
            return None
        vs = QuoteClassifier.formatVariance(eff, base) if has_b else "n/a"
        return {
            **info["base_ref"], "category": "QUOTE_VARIANCE_REVIEW", "triggers": trigs,
            "quote_scope": scope, "quote_amount": eff, "baseline_amount": base,
            "variance_amount": v_amt, "variance_pct": round(vp, 2) if vp is not None else None,
            "variance_str": vs, "reason": ", ".join(trigs),
            "recommended_action": f"Reconcile {info['vendor_name']} quote vs BOM ({vs})"
        }

    @staticmethod
    def _classifyAction(info: Mapping[str, Any], st_days: int) -> Optional[Dict[str, Any]]:
        """Classify thread into BALL_IN_OUR_COURT or VENDOR_STALLED_7D+."""
        rec, fresh = info["record"], info["freshness"]
        sub_id = info["dag"]["last_substantive_node_id"] or fresh["last_substantive_node_id"]
        if info["ball_ours"]:
            nid = str((info["last_in"] or {}).get("node_id") or "")
            rsn = "Unread vendor reply action needed" if info["status"] == "VENDOR_REPLIED_ACTION_NEEDED" else f"Unanswered inbound substantive node {nid or sub_id}"
            return {
                **info["base_ref"], "category": "BALL_IN_OUR_COURT", "status": info["status"],
                "days_waiting": info["days_waiting"], "last_inbound_node_id": nid,
                "last_substantive_node_id": sub_id, "needs_synthesis": bool(fresh["needs_synthesis"]),
                "recommended_action": f"Draft reply for {info['rfq_key']}", "reason": rsn
            }
        ds = info["days_stalled"]
        skip = ("NOT_SENT", "DRAFT_STAGED", "BOUNCED_UNREACHED")
        if not (info["is_parked"] or info["is_declined"]) and info["status"] not in skip and info["quote_scope"] != "full" and info["our_ts"] > 0.0 and ds is not None and ds >= st_days:
            td = str(info["timing"].get("last_touch_date") or "")
            td = str((info["last_our"] or {}).get("date") or "n/a") if td in ("", "—") else td
            return {
                **info["base_ref"], "category": "VENDOR_STALLED_7D+", "status": info["status"],
                "days_stalled": int(ds), "last_touch_date": td,
                "phone": str(rec.get("phones") or rec.get("phone") or ""),
                "recommended_action": f"Nudge or call {info['vendor_name']} ({ds}d)",
                "reason": f"Awaiting reply {days_s}d (>= {st_days}d)" if (days_s := ds) else ""
            }
        return None

    def compileRollup(
        self, records: Sequence[dict], state: Optional[Mapping[str, Any]] = None,
        ledger: Optional[Mapping[str, Any]] = None, summaries: Optional[Mapping[str, Any]] = None,
        stalled_days: int = DEFAULT_STALLED_DAYS, variance_pct: float = DEFAULT_VARIANCE_PCT,
        now_ts: Optional[float] = None
    ) -> Dict[str, Any]:
        """Compile ranked 4-category offline next-steps rollup dictionary."""
        eff_now = float(now_ts if now_ts is not None else self.clock_fn())
        eff_st, eff_var = max(int(stalled_days), 1), max(float(variance_pct), 0.1)
        st_obj = state if state is not None else self.store.loadState()
        ld_obj = ledger if ledger is not None else self.store.loadQuotes()
        sm_obj = summaries if summaries is not None else self.store.loadSummaries()
        qd = (ld_obj.get("quotes") or {}) if isinstance(ld_obj, Mapping) else {}
        lu = str(ld_obj.get("last_updated") or "") if isinstance(ld_obj, Mapping) else ""
        fin = core.VarianceResolver.loadFinance(self.paths, self.config)

        analyzed = [
            self.analyzeThread(r, st_obj, qd, eff_now, sm_obj, finance=fin, ledger_updated=lu)
            for r in records
        ]
        cats: Dict[str, List[Dict[str, Any]]] = {k: [] for k in self.CATEGORIES}
        pkg_amts: Dict[str, List[float]] = {}
        for info in analyzed:
            cats["UNANSWERED_QUESTIONS"].extend(info["questions"])
            act = self._classifyAction(info, eff_st)
            if act is not None:
                cats[act["category"]].append(act)
            if not info["is_declined"] and info["rfq_id"] and info["quote_amount"] and info["quote_scope"] == "full":
                pkg_amts.setdefault(info["rfq_id"], []).append(float(info["quote_amount"]))

        spread = {k for k, v in pkg_amts.items() if len(v) >= 2 and min(v) > 0 and ((max(v) - min(v)) / min(v) * 100.0) >= eff_var}
        for info in analyzed:
            v_it = self._varianceItem(info, spread, eff_var)
            if v_it is not None:
                cats["QUOTE_VARIANCE_REVIEW"].append(v_it)

        cats["BALL_IN_OUR_COURT"].sort(key=lambda x: (x["status"] != "VENDOR_REPLIED_ACTION_NEEDED", -int(x["days_waiting"] or 0), not x["needs_synthesis"], -float(x["baseline_amount"] or 0.0), x["rfq_key"]))
        cats["VENDOR_STALLED_7D+"].sort(key=lambda x: (-int(x["days_stalled"]), -float(x["baseline_amount"] or 0.0), x["rfq_key"]))
        cats["UNANSWERED_QUESTIONS"].sort(key=lambda x: (x["owner"] != "ours", -int(x["days_open"] or 0), -float(x["baseline_amount"] or 0.0), x["rfq_key"], x["question"]))
        cats["QUOTE_VARIANCE_REVIEW"].sort(key=lambda x: (-abs(float(x["variance_amount"] or 0.0)), -abs(float(x["variance_pct"] or 0.0)), -float(x["baseline_amount"] or 0.0), x["rfq_key"]))
        fin_sum = core.VarianceResolver.formatFinanceSummary(fin, analyzed)
        counts = {
            "threads_scanned": len(analyzed),
            "parked_threads": sum(1 for a in analyzed if a["is_parked"]),
            "stale_synthesis_threads": sum(1 for a in analyzed if a["freshness"]["needs_synthesis"]),
            "stale_quotes_14d": fin_sum["stale_quotes_count"],
            **{k: len(v) for k, v in cats.items()}
        }
        dt = datetime.datetime.fromtimestamp(eff_now, tz=datetime.timezone.utc)
        return {
            "schema_version": self.SCHEMA_VERSION,
            "project_slug": self.config.project_slug or self.paths.domain_project,
            "report_title": DossierStitcher.sanitizeText(self.config.report_title).strip(),
            "currency": self.config.currency, "stalled_days_threshold": eff_st,
            "variance_pct_threshold": eff_var, "generated_at": dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "last_sync": str((st_obj or {}).get("last_sync") or "never"),
            "finance_alignment": fin_sum, "counts": counts, "categories": cats
        }

    @classmethod
    def renderMarkdown(cls, payload: Mapping[str, Any]) -> str:
        """Render zero-backtick NEXT_STEPS.md brief from compiled rollup."""
        slug = DossierStitcher.sanitizeText(payload.get("project_slug")).strip()
        title = DossierStitcher.sanitizeText(payload.get("report_title")).strip()
        cnt, cats, fin = (payload.get("counts") or {}), (payload.get("categories") or {}), (payload.get("finance_alignment") or {})
        cur, st_t, vr_t = str(payload.get("currency") or "USD"), int(payload.get("stalled_days_threshold") or 7), float(payload.get("variance_pct_threshold") or 15.0)
        lns: List[str] = [
            f"# RFQ Next-Steps Rollup: {title or slug} ({slug})", "",
            f"- **Generated At:** {payload.get('generated_at')}",
            f"- **Last Sync:** {payload.get('last_sync')}",
            f"- **Threads Scanned:** {cnt.get('threads_scanned', 0)} (parked: {cnt.get('parked_threads', 0)}, stale: {cnt.get('stale_synthesis_threads', 0)})",
            f"- **Finance & SKU Alignment:** BOM {fin.get('bom_path') or 'config'} ({fin.get('bom_line_item_count', 0)} items) | Compute Picklist {fin.get('total_compute_skus', 0)} SKUs | Stale Quotes (>14d): {cnt.get('stale_quotes_14d', 0)}",
            f"- **BALL_IN_OUR_COURT:** {cnt.get('BALL_IN_OUR_COURT', 0)}",
            f"- **VENDOR_STALLED_7D+ (>={st_t}d):** {cnt.get('VENDOR_STALLED_7D+', 0)}",
            f"- **UNANSWERED_QUESTIONS:** {cnt.get('UNANSWERED_QUESTIONS', 0)}",
            f"- **QUOTE_VARIANCE_REVIEW (>={vr_t:.1f}%):** {cnt.get('QUOTE_VARIANCE_REVIEW', 0)}",
        ]
        sec_defs = (
            ("## 1. BALL_IN_OUR_COURT", "BALL_IN_OUR_COURT"),
            (f"## 2. VENDOR_STALLED_7D+ (>={st_t}d)", "VENDOR_STALLED_7D+"),
            ("## 3. UNANSWERED_QUESTIONS", "UNANSWERED_QUESTIONS"),
            (f"## 4. QUOTE_VARIANCE_REVIEW (>={vr_t:.1f}%)", "QUOTE_VARIANCE_REVIEW"),
        )
        for hdr, c_key in sec_defs:
            rows: List[str] = []
            for x in cats.get(c_key) or ():
                hd = f"**{x['rfq_key']} ({x.get('vendor_name', '')}):**"
                cov = (x.get("compute_sku_coverage") or {}).get("coverage_label") or ""
                qa_d = x.get("quote_age_days")
                tags = [
                    ", ".join(x.get("bom_item_ids") or ()),
                    cov if cov not in ("", "n/a", "0/0 SKUs") else "",
                    f"quote {qa_d}d{' STALE_14D' if x.get('quote_stale') else ''}" if qa_d is not None else "",
                    f"{x.get('unanswered_question_count')} open Qs" if int(x.get("unanswered_question_count") or 0) > 0 and c_key != "UNANSWERED_QUESTIONS" else "",
                ]
                t_sfx = f" [{' | '.join(t for t in tags if t)}]" if any(tags) else ""
                if c_key == "BALL_IN_OUR_COURT":
                    ws = f"{x['days_waiting']}d" if x.get("days_waiting") is not None else "new"
                    sy = " | STALE_SYNTHESIS" if x.get("needs_synthesis") else ""
                    rows.append(f"{hd}{t_sfx} waiting {ws} | watermark {x.get('last_substantive_node_id') or 'n/a'}{sy} — {x['reason']}. Next: {x['recommended_action']}.")
                elif c_key == "VENDOR_STALLED_7D+":
                    ph = f" | tel {x['phone']}" if x.get("phone") else ""
                    rows.append(f"{hd}{t_sfx} stalled {x['days_stalled']}d (last touch {x['last_touch_date']}{ph}) — {x['recommended_action']}.")
                elif c_key == "UNANSWERED_QUESTIONS":
                    rows.append(f"**[{'OURS' if x['owner'] == 'ours' else 'VENDOR'}] {x['rfq_key']} ({x['source']}):**{t_sfx} {x['question']}")
                else:
                    qm, bm = QuoteClassifier.formatMoney(x.get("quote_amount"), cur), QuoteClassifier.formatMoney(x.get("baseline_amount"), cur)
                    rows.append(f"{hd}{t_sfx} quoted {qm} vs baseline {bm} ({x['variance_str']}, scope={x['quote_scope']}, triggers={x['reason']}).")
            lns.extend(["", hdr, "", *([f"{i}. {r}" for i, r in enumerate(rows, 1)] or ["- **None:** Zero items."])])
        return DossierStitcher.sanitizeText("\n".join(lns) + "\n")

    def writeRollup(self, records: Sequence[dict], **opts: Any) -> Dict[str, Any]:
        """Compile and atomically persist NEXT_STEPS.md and next_steps.json."""
        md_out, js_out, dry = opts.pop("md_out", None), opts.pop("json_out", None), bool(opts.pop("dry_run", False))
        payload = self.compileRollup(records, **opts)
        md_text = self.renderMarkdown(payload)
        md_p = (Path(md_out) if md_out else self.mdPath()).resolve()
        js_p = (Path(js_out) if js_out else self.jsonPath()).resolve()
        if not dry:
            message.SidecarWriter.writeAtomicSha256(md_p, md_text)
            message.SidecarWriter.writeAtomicSha256(js_p, json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
        return {
            "status": "dry_run_ready" if dry else "compiled",
            "md_path": md_p, "md_rel": self.paths.formatRel(md_p),
            "json_path": js_p, "json_rel": self.paths.formatRel(js_p),
            "markdown": md_text, "payload": payload
        }

    @classmethod
    def syncCliFlags(cls, base_subcommands: Sequence[str], value_flags: Set[str]) -> Tuple[str, ...]:
        """Register next-steps subcommand and value flags onto CliParser."""
        merged = [*base_subcommands, *(c for c in cls.CLI_SUBCOMMANDS if c not in base_subcommands)]
        value_flags.update(cls.CLI_VALUE_FLAGS)
        return tuple(merged)

    @classmethod
    def registerCli(
        cls, subparsers: Any, shared_factory: Callable[[], argparse.ArgumentParser],
        fmt_cls: Any, sub_epilog: Optional[str] = None
    ) -> None:
        """Attach offline next-steps subparser onto the main RFQ CLI parser."""
        sup = argparse.SUPPRESS
        p_ns = subparsers.add_parser(
            "next-steps", parents=[shared_factory()], formatter_class=fmt_cls,
            epilog=sub_epilog, help="Compile offline NEXT_STEPS.md and next_steps.json",
        )
        for flag, kw in (
            ("--project", {"dest": "next_steps_project", "default": sup}),
            ("--md-out", {"dest": "next_steps_md_out", "default": sup}),
            ("--json-out", {"dest": "next_steps_json_out", "default": sup}),
            ("--variance-pct", {"type": float, "default": sup}),
            ("--dry-run", {"action": "store_true", "default": sup}),
        ):
            p_ns.add_argument(flag, **kw)

    @classmethod
    def dispatchCli(
        cls, args: argparse.Namespace, paths: core.Paths, cfg: core.ProjectConfig,
        store: core.StateStore, records: Sequence[dict],
        state: Mapping[str, Any], ledger: Mapping[str, Any]
    ) -> Dict[str, Any]:
        """Execute offline next-steps CLI rollup and print Output receipts."""
        raw_st, raw_vp = getattr(args, "stalled", None), getattr(args, "variance_pct", None)
        st = max(int(cls.DEFAULT_STALLED_DAYS if raw_st is None else raw_st), 1)
        vp = float(cls.DEFAULT_VARIANCE_PCT if raw_vp is None else raw_vp)
        if vp <= 0.0:
            print("ERROR: --variance-pct must be positive.", file=sys.stderr)
            sys.exit(2)
        rmd, rjs = getattr(args, "next_steps_md_out", None), getattr(args, "next_steps_json_out", None)
        res = cls(paths, store=store, config=cfg).writeRollup(
            records, state=state, ledger=ledger, stalled_days=st, variance_pct=vp,
            md_out=Path(rmd) if rmd else None, json_out=Path(rjs) if rjs else None,
            dry_run=bool(getattr(args, "dry_run", False)),
        )
        cnt = res["payload"]["counts"]
        print(
            f"RFQ offline next-steps rollup ({res['status']}: ball_ours={cnt['BALL_IN_OUR_COURT']}, "
            f"stalled={cnt['VENDOR_STALLED_7D+']}, questions={cnt['UNANSWERED_QUESTIONS']}, variance={cnt['QUOTE_VARIANCE_REVIEW']})"
        )
        print(f"  Output: {res['md_rel']}\n  Output: {res['json_rel']}")
        return res
