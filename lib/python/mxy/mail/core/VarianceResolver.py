"""OPSEC-safe per-SKU RFQ baseline, BoP delta, and sensitivity resolver."""

import datetime
import json
from pathlib import Path
import re
from typing import Any, ClassVar, Dict, List, Mapping, Optional, Sequence, Tuple

from .ProjectConfig import ProjectConfig


class VarianceResolver:
    """Resolves per-SKU package baselines, BoP deltas, and quote variance."""

    CUR: ClassVar[str] = "\x24"
    PREFIX_TO_PKG: ClassVar[Dict[str, str]] = {
        "02A": "02A_800VDC_Switchgear_and_OE",
        "04A": "04A_Commercial_Greenhouse_and_Boilers",
        "06B": "06B_Civil_Earthworks_and_Geotech",
        "08": "08_NVIDIA_Vera_Rubin_DSX_Pod_and_Storage",
    }
    AG_PREFIXES: ClassVar[Tuple[str, ...]] = ("01", "02", "03", "04", "05", "06", "10")
    COMPUTE_PREFIXES: ClassVar[Tuple[str, ...]] = ("07", "08")
    BUS_LABELS: ClassVar[Dict[str, str]] = {
        "800_vdc": "800 VDC direct split-busway",
        "480_vac_50_vdc": "480 VAC distribution step-down",
        "208_415_vac": "415/240 VAC 3-phase distribution",
    }
    THERMAL_LABELS: ClassVar[Dict[str, str]] = {
        "dlc_100_45c": "45C warm-water hydronic recovery loop",
        "dlc_85_air_15": "35-37C hybrid warm-water hydronic loop",
        "rear_door_hx_air": "24C chilled-water loop with boiler trim",
    }
    AG_FORBIDDEN_WORDS: ClassVar[Tuple[str, ...]] = (
        "ai", "gpu", "gpus", "compute", "datacenter", "sacc", "nvidia", "amd",
        "rubin", "nvl72", "nvl4", "hgx", "gb200", "gb300", "mi355x", "mi455x",
        "helios", "dsx", "mgx",
    )
    AG_FORBIDDEN_PHRASES: ClassVar[Tuple[str, ...]] = (
        "data center", "compute affiliate", "vera rubin",
    )
    COMP_FORBIDDEN_WORDS: ClassVar[Tuple[str, ...]] = ("hays", "greenhouse", "venlo", "etfe")
    COMP_FORBIDDEN_PHRASES: ClassVar[Tuple[str, ...]] = ("ag-energy", "ag_energy")
    DEFAULT_STALE_QUOTE_DAYS: ClassVar[int] = 14
    _BOM_TOK_RE: ClassVar[re.Pattern[str]] = re.compile(
        r"\b(BOM|OpEx)(-|\s+)([0-9][A-Za-z0-9]*(?:\.[A-Za-z0-9]+)?|[A-Z0-9]{1,4}\b)"
        r"|(?:[,+&/]\s*)(\d+(?:\.\d+)+[A-Za-z]?)\b",
        re.IGNORECASE,
    )
    _ISO_DATE_RE: ClassVar[re.Pattern[str]] = re.compile(r"\b(20\d{2})-(\d{2})-(\d{2})\b")
    _MON_DAY_RE: ClassVar[re.Pattern[str]] = re.compile(
        r"(?<![A-Za-z0-9-])(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)"
        r"[a-z]*\.?\s+(\d{1,2})(?:,\s*(20\d{2}))?\b",
        re.IGNORECASE,
    )
    _MONTH_MAP: ClassVar[Dict[str, int]] = {
        "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
        "jul": 7, "aug": 8, "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dec": 12,
    }
    _SKU_HINT_KEYS: ClassVar[Tuple[str, ...]] = (
        "sku_id", "gpus", "gpu_count", "racks", "rack_count", "it_mw", "power_mw",
        "bus", "power_bus", "thermal_grade", "cooling", "package_baselines_usd",
    )
    _SKU_FIELD_SPECS: ClassVar[Tuple[Tuple[str, Tuple[str, ...], Any], ...]] = (
        ("label", ("label", "name"), str),
        ("vendor", ("vendor", "oem"), str),
        ("bus", ("bus", "power_bus"), str),
        ("thermal_grade", ("thermal_grade", "cooling"), str),
        ("racks", ("racks", "rack_count"), int),
        ("gpus", ("gpus", "gpu_count"), int),
        ("it_mw", ("it_mw", "power_mw"), float),
    )

    def __init__(self, config: Optional[ProjectConfig] = None) -> None:
        """Bind RFQ project configuration and index compute variant tables."""
        self.config = config or ProjectConfig()
        raw_cv = getattr(self.config, "compute_variants", None)
        self._cv: Dict[str, Any] = raw_cv if isinstance(raw_cv, dict) else {}
        modes_raw = self._cv.get("modes")
        self._modes: Dict[str, Dict[str, Any]] = modes_raw if isinstance(modes_raw, dict) else {}
        self.default_sku_id = str(self._cv.get("default_sku_id") or "vera_rubin_nvl72_dsx").strip()
        self.default_sizing_mode = str(self._cv.get("default_sizing_mode") or "constant_mw").strip()

    def isEnabled(self) -> bool:
        """Return True when compute_variants modes are configured."""
        return any(isinstance(v, dict) and bool(v) for v in self._modes.values())

    def listModes(self) -> Tuple[str, ...]:
        """Return configured sizing mode identifiers in declaration order."""
        return tuple(k for k, v in self._modes.items() if isinstance(v, dict) and v)

    def listSkuIds(self, sizing_mode: Optional[str] = None) -> Tuple[str, ...]:
        """Return configured SKU identifiers for the requested sizing mode."""
        if not self.isEnabled():
            return ()
        mode = str(sizing_mode or self.default_sizing_mode).strip()
        if mode not in self._modes:
            raise ValueError(f"Unknown compute sizing_mode {mode!r}.")
        return tuple(self._modes[mode].keys())

    @classmethod
    def classifyDomain(cls, rfq_id: str) -> str:
        """Classify package prefix into ag_energy, compute, or shared silo."""
        token = str(rfq_id or "").strip().split("_", 1)[0].upper()
        digits = "".join(ch for ch in token if ch.isdigit())
        if digits in cls.AG_PREFIXES:
            return "ag_energy"
        return "compute" if digits in cls.COMPUTE_PREFIXES else "shared"

    @classmethod
    def validateOpsec(cls, domain_silo: str, text: str) -> None:
        """Raise ValueError if text violates Two-Domain OPSEC silo rules."""
        low = str(text or "").lower()
        if domain_silo == "ag_energy":
            words, phrases = cls.AG_FORBIDDEN_WORDS, cls.AG_FORBIDDEN_PHRASES
        elif domain_silo == "compute":
            words, phrases = cls.COMP_FORBIDDEN_WORDS, cls.COMP_FORBIDDEN_PHRASES
        else:
            return
        for phrase in phrases:
            if phrase in low:
                raise ValueError(f"OPSEC violation in {domain_silo}: {phrase!r}")
        for word in words:
            if re.search(rf"\b{re.escape(word)}\b", low):
                raise ValueError(f"OPSEC violation in {domain_silo}: {word!r}")

    def _resolveSkuEntry(
        self, sku_id: Optional[str], sizing_mode: Optional[str]
    ) -> Tuple[str, str, Dict[str, Any]]:
        """Resolve validated (sku_id, sizing_mode, sku_entry_dict) tuple."""
        mode = str(sizing_mode or self.default_sizing_mode).strip()
        sku = str(sku_id or self.default_sku_id).strip()
        if not self.isEnabled():
            return sku, mode, {}
        if mode not in self._modes:
            raise ValueError(f"Unknown compute sizing_mode {mode!r}.")
        mode_entries = self._modes[mode]
        if sku not in mode_entries or not isinstance(mode_entries[sku], dict):
            raise ValueError(f"Unknown compute sku_id {sku!r} in mode {mode!r}.")
        return sku, mode, mode_entries[sku]

    def resolveBopDeltas(
        self, sku_id: Optional[str] = None, sizing_mode: Optional[str] = None
    ) -> Dict[str, Any]:
        """Return bus, hydronics, civil, pod, and crane deltas for a SKU."""
        sku, mode, entry = self._resolveSkuEntry(sku_id, sizing_mode)
        def_m = self.default_sizing_mode if self.default_sizing_mode in self._modes else next(iter(self._modes), mode)
        def_enc = ((self._modes.get(def_m) or {}).get(self.default_sku_id) or {}).get("enclosure") or {}
        enc = entry.get("enclosure") or {}
        deltas = entry.get("package_deltas_vs_default_usd") or {}
        bus_d = float(deltas.get(self.PREFIX_TO_PKG["02A"], 0.0))
        hyd_d = float(deltas.get(self.PREFIX_TO_PKG["04A"], 0.0))
        civ_d = float(deltas.get(self.PREFIX_TO_PKG["06B"], 0.0))
        pod_d = float(deltas.get(self.PREFIX_TO_PKG["08"], 0.0))
        bop_d = bus_d + hyd_d + civ_d
        min_crane = int(enc.get("min_crane_t") or def_enc.get("min_crane_t") or 130)
        def_crane = int(def_enc.get("min_crane_t") or 130)
        fp_m2 = float(enc.get("footprint_m2") or 0.0)
        def_fp = float(def_enc.get("footprint_m2") or fp_m2)
        return {
            "sku_id": sku, "sizing_mode": mode,
            "provenance": str(entry.get("provenance") or "unknown"),
            "racks": int(entry.get("racks") or 0), "gpus": int(entry.get("gpus") or 0),
            "it_mw": float(entry.get("it_mw") or 0.0),
            "bus": str(entry.get("bus") or "800_vdc"),
            "thermal_grade": str(entry.get("thermal_grade") or "dlc_100_45c"),
            "bus_delta_usd": bus_d, "hydronics_delta_usd": hyd_d,
            "civil_delta_usd": civ_d, "compute_pod_delta_usd": pod_d,
            "total_bop_delta_usd": bop_d, "total_campus_delta_usd": bop_d + pod_d,
            "min_crane_t": min_crane, "default_crane_t": def_crane,
            "crane_delta_t": min_crane - def_crane,
            "rigged_mass_t": float(enc.get("rigged_mass_t") or 0.0),
            "enclosure_count": int(enc.get("enclosure_count") or 1),
            "footprint_m2": fp_m2, "footprint_delta_m2": round(fp_m2 - def_fp, 2),
        }

    @classmethod
    def _buildScopeNote(
        cls, prefix: str, domain_silo: str, bop: Mapping[str, Any], delta_usd: float
    ) -> str:
        """Render an OPSEC-safe technical scope note for prefix and silo."""
        d_str = f"{'+' if delta_usd >= 0 else '-'}{cls.CUR}{abs(delta_usd):,.0f} USD"
        if prefix == "02A":
            b_lbl = cls.BUS_LABELS.get(str(bop["bus"]), str(bop["bus"]))
            return f"Utility switchgear scope: {b_lbl} ({d_str} vs. 800 VDC base)."
        if prefix == "04A":
            t_lbl = cls.THERMAL_LABELS.get(str(bop["thermal_grade"]), str(bop["thermal_grade"]))
            return f"Hydronic heating scope: {t_lbl} ({d_str} vs. warm-water base)."
        if prefix == "06B":
            return (
                f"Civil and rigging scope: {bop['enclosure_count']}x modular pad(s) "
                f"({bop['footprint_m2']:.2f} m2), {bop['rigged_mass_t']:.1f}t lift, "
                f"{bop['min_crane_t']}t crane ({bop['crane_delta_t']:+d}t crane, {d_str})."
            )
        if prefix == "08" and domain_silo == "compute":
            return (
                f"Compute pod scope: {bop['sku_id']} ({bop['sizing_mode']}), {bop['racks']} rack(s), "
                f"{bop['gpus']} GPU(s), {bop['it_mw']:.3f} MW IT, {bop['min_crane_t']}t crane ({d_str})."
            )
        return "Fixed baseline scope (invariant across equipment variants)."

    def resolveBaseline(
        self, rfq_id: str, sku_id: Optional[str] = None, sizing_mode: Optional[str] = None
    ) -> Dict[str, Any]:
        """Resolve OPSEC-safe per-SKU baseline, delta, and scope note."""
        clean_id = str(rfq_id or "").strip()
        head = clean_id.split("_", 1)[0].upper()
        prefix = head if head in self.PREFIX_TO_PKG else ""
        canon_pkg = self.PREFIX_TO_PKG.get(prefix, clean_id)
        domain_silo = self.classifyDomain(clean_id)
        sku, mode, entry = self._resolveSkuEntry(sku_id, sizing_mode)
        bop = self.resolveBopDeltas(sku, mode)
        cfg_pkgs = self.config.package_baselines or {}
        cfg_meta = cfg_pkgs.get(clean_id) or cfg_pkgs.get(canon_pkg) or {}
        def_usd = float(cfg_meta.get("baseline_usd") or 0.0)
        pkg_b = entry.get("package_baselines_usd") or {}
        raw_var = pkg_b.get(clean_id, pkg_b.get(canon_pkg))
        is_sens = bool(prefix) and raw_var is not None
        base_usd = float(raw_var) if raw_var is not None else def_usd
        if def_usd <= 0.0 and is_sens:
            def_usd = base_usd - float((entry.get("package_deltas_vs_default_usd") or {}).get(canon_pkg, 0.0))
        delta_usd = base_usd - def_usd
        fx = float(self.config.fx_cad_per_usd or 1.38)
        base_cad = float(cfg_meta["baseline_cad"]) if (not is_sens and cfg_meta.get("baseline_cad")) else round(base_usd * fx, 2)
        note = self._buildScopeNote(prefix, domain_silo, bop, delta_usd)
        self.validateOpsec(domain_silo, note)
        return {
            "rfq_id": clean_id, "domain_silo": domain_silo, "sku_id": sku,
            "sizing_mode": mode, "is_compute_sensitive": is_sens,
            "baseline_usd": base_usd, "baseline_cad": base_cad,
            "default_baseline_usd": def_usd, "delta_vs_default_usd": delta_usd,
            "min_crane_t": bop["min_crane_t"], "crane_delta_t": bop["crane_delta_t"],
            "opsec_scope_note": note,
        }

    def _buildSkuRollupRow(
        self, sku: str, mode: str, cur: str, bom_categories: Sequence[Mapping[str, Any]]
    ) -> Dict[str, Any]:
        """Compute Predicted-vs-Quoted BOM variance metrics for one SKU."""
        bop = self.resolveBopDeltas(sku, mode)
        tot_pred = cov_pred = q_min = q_max = q_mid = 0.0
        for cat in bom_categories:
            res = self.resolveBaseline(str(cat["rfq_id"]), sku, mode)
            c_base = float(cat.get("baseline_pred") or 0.0)
            pkg_pred = (res["baseline_cad"] if cur == "CAD" else res["baseline_usd"]) if res["is_compute_sensitive"] else c_base
            tot_pred += pkg_pred
            if cat.get("has_full_quote") and pkg_pred > 0:
                cov_pred += pkg_pred
                q_min += float(cat.get("full_min") or 0.0)
                q_max += float(cat.get("full_max") or 0.0)
                q_mid += float(cat.get("full_mid") or 0.0)
            elif int(cat.get("item_rollup_cnt") or 0) > 0:
                cov_pred += float(cat.get("item_rollup_pred") or 0.0) * ((pkg_pred / c_base) if c_base > 0 else 1.0)
                q_min += float(cat.get("item_rollup_min") or 0.0)
                q_max += float(cat.get("item_rollup_max") or 0.0)
                q_mid += float(cat.get("item_rollup_mid") or 0.0)
        cov_pct = (cov_pred / tot_pred * 100.0) if tot_pred > 0 else 0.0
        v_amt = (q_mid - cov_pred) if cov_pred > 0 else None
        v_pct = (v_amt / cov_pred * 100.0) if v_amt is not None else None
        v_str = f"{'+' if v_amt >= 0 else '-'}{self.CUR}{abs(v_amt):,.0f} ({v_pct:+.1f}%)" if (v_amt is not None and v_pct is not None) else "n/a"
        return {
            **bop, "total_bom_pred": tot_pred, "covered_pred": cov_pred,
            "coverage_pct": cov_pct, "quoted_min": q_min, "quoted_max": q_max,
            "quoted_mid": q_mid, "mid_variance_amount": v_amt,
            "mid_variance_pct": v_pct, "mid_variance_str": v_str,
        }

    def buildRollup(
        self, bom_categories: Sequence[Mapping[str, Any]],
        sizing_mode: Optional[str] = None, currency: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Compute Predicted-vs-Quoted BOM variance across all SKUs."""
        cur = str(currency or self.config.currency or "USD").strip().upper()
        mode = str(sizing_mode or self.default_sizing_mode).strip()
        if not self.isEnabled():
            return {
                "enabled": False, "default_sku_id": self.default_sku_id,
                "sizing_mode": mode, "available_modes": (), "sku_rows": [],
            }
        rows = [self._buildSkuRollupRow(sku, mode, cur, bom_categories) for sku in self.listSkuIds(mode)]
        return {
            "enabled": True, "default_sku_id": self.default_sku_id,
            "sizing_mode": mode, "available_modes": self.listModes(), "sku_rows": rows,
        }

    @classmethod
    def formatLines(cls, sensitivity: Mapping[str, Any], currency: str = "USD") -> List[str]:
        """Render ASCII sensitivity rollup lines for status reports."""
        rows = sensitivity.get("sku_rows") or []
        if not sensitivity.get("enabled") or not rows:
            return []
        mode = str(sensitivity.get("sizing_mode") or "constant_mw")
        def_sku = str(sensitivity.get("default_sku_id") or "")
        out = ["", "=" * 92, f"COMPUTE SKU SENSITIVITY & BOP VARIANCE ({mode} | Default: {def_sku}):"]
        for r in rows:
            bop_d = float(r["total_bop_delta_usd"])
            bop_s = f"{'+' if bop_d >= 0 else '-'}{cls.CUR}{abs(bop_d):,.0f}"
            pred_s = f"{cls.CUR}{float(r['total_bom_pred']):,.0f} {currency}"
            out.append(
                f"  {'*' if r['sku_id'] == def_sku else ' '} {r['sku_id']:<22} | {r['racks']:>2d}rk "
                f"{r['it_mw']:>5.2f}MW | Crane {r['min_crane_t']:>3d}t | BoP {bop_s:>11} | "
                f"Pred {pred_s:>15} | Var: {r['mid_variance_str']}"
            )
        return out

    @classmethod
    def parseBomIds(cls, raw_text: Any) -> List[str]:
        """Extract deduplicated canonical BOM and OpEx item identifiers."""
        if isinstance(raw_text, (list, tuple, set)):
            out: List[str] = []
            for el in raw_text:
                out.extend(t for t in cls.parseBomIds(el) if t not in out)
            return out
        txt = str(raw_text or "").strip()
        if re.fullmatch(r"\d+(?:\.\d+)?[A-Za-z]?", txt):
            return [f"BOM {txt}"]
        found: List[str] = []
        prefix = "BOM "
        for hit in cls._BOM_TOK_RE.finditer(txt):
            if hit.group(1):
                kind = "OpEx" if hit.group(1).lower() == "opex" else "BOM"
                prefix = f"{kind}{'-' if hit.group(2) == '-' else ' '}"
                cand = f"{prefix}{hit.group(3)}"
            else:
                cand = f"{prefix}{hit.group(4)}"
            if cand not in found:
                found.append(cand)
        return found

    @classmethod
    def _indexBomDoc(
        cls, bom_doc: Mapping[str, Any]
    ) -> Tuple[str, Dict[str, Dict[str, Any]], Dict[str, List[str]]]:
        """Index categorized v12 BOM line items and RFQ package mappings."""
        ver = str(bom_doc.get("bom_version") or bom_doc.get("version") or "v12").strip()
        by_id: Dict[str, Dict[str, Any]] = {}
        pkg_ids: Dict[str, List[str]] = {}
        v_keys = ("baseline_usd", "predicted_usd", "total_usd", "cost_usd", "capex_usd", "amount_usd", "usd")
        l_keys = ("short_label", "label", "name", "title", "desc", "description")

        def _walk(node: Any, cat_lbl: str, depth: int) -> None:
            if depth > 4:
                return
            if isinstance(node, list):
                for el in node:
                    _walk(el, cat_lbl, depth + 1)
                return
            if not isinstance(node, Mapping):
                return
            has_kids = isinstance(node.get("items") or node.get("line_items"), (list, Mapping))
            raw_id = node.get("bom_id") or node.get("item_id") or node.get("code") or (None if has_kids else node.get("id"))
            ids = cls.parseBomIds(raw_id) if raw_id else []
            if ids and not has_kids:
                lbl = next((str(node[k]).strip() for k in l_keys if node.get(k)), "")
                usd = next((float(node[k]) for k in v_keys if isinstance(node.get(k), (int, float)) and not isinstance(node.get(k), bool)), None)
                rfq_p = str(node.get("rfq_id") or node.get("rfq_package") or "").strip()
                by_id[ids[0]] = {"bom_id": ids[0], "category": cat_lbl, "label": lbl, "baseline_usd": usd, "rfq_id": rfq_p}
                if rfq_p:
                    pkg_ids.setdefault(rfq_p, []).extend(i for i in ids if i not in pkg_ids.get(rfq_p, ()))
                return
            nxt = str(node.get("category") or node.get("title") or node.get("name") or cat_lbl)
            for k, v in node.items():
                if k not in ("rfq_package_baselines", "compute_variants", "modes"):
                    _walk(v, nxt if has_kids else str(k), depth + 1)

        _walk(bom_doc, "general", 0)
        for rfq_k, p_m in (bom_doc.get("rfq_package_baselines") or {}).items():
            if isinstance(p_m, Mapping):
                for bid in cls.parseBomIds(p_m.get("bom_ids")):
                    by_id.setdefault(bid, {"bom_id": bid, "category": str(rfq_k), "label": str(p_m.get("desc") or ""), "baseline_usd": p_m.get("baseline_usd"), "rfq_id": str(rfq_k)})
                    if bid not in pkg_ids.setdefault(str(rfq_k), []):
                        pkg_ids[str(rfq_k)].append(bid)
        return ver, by_id, pkg_ids

    @classmethod
    def _indexComputeDoc(
        cls, comp_doc: Any, config: Optional[ProjectConfig] = None
    ) -> Dict[str, Dict[str, Any]]:
        """Normalize 12-SKU compute picklist entries from JSON and config."""
        skus: Dict[str, Dict[str, Any]] = {}
        containers = ("options", "compute_options", "skus", "picklist", "modes")

        def _walk(node: Any, hint: str, depth: int) -> None:
            if depth > 4:
                return
            if isinstance(node, list):
                for el in node:
                    _walk(el, "", depth + 1)
                return
            if not isinstance(node, Mapping):
                return
            if not any(isinstance(node.get(c), (list, Mapping)) for c in containers):
                if any(k in node for k in cls._SKU_HINT_KEYS):
                    sid = str(node.get("sku_id") or node.get("id") or node.get("slug") or hint).strip()
                    if sid:
                        cur = skus.setdefault(sid, {"sku_id": sid, "label": sid, "vendor": "", "bus": "", "thermal_grade": "", "racks": 0, "gpus": 0, "it_mw": 0.0, "rfq_packages": [], "package_baselines_usd": {}})
                        for dst, aliases, caster in cls._SKU_FIELD_SPECS:
                            val = next((node[a] for a in aliases if node.get(a)), None)
                            if val is not None:
                                cur[dst] = caster(val)
                        if node.get("rfq_packages") and not cur["rfq_packages"]:
                            cur["rfq_packages"] = [str(p) for p in node["rfq_packages"]]
                        if isinstance(node.get("package_baselines_usd"), Mapping):
                            cur["package_baselines_usd"] = {**dict(node["package_baselines_usd"]), **cur["package_baselines_usd"]}
                    return
            if isinstance(node.get("modes"), Mapping):
                dm = str(node.get("default_sizing_mode") or "constant_mw")
                m_map = node["modes"]
                for m_obj in ([m_map[dm]] if dm in m_map else []) + [v for k, v in m_map.items() if k != dm]:
                    if isinstance(m_obj, Mapping):
                        for sk, sv in m_obj.items():
                            _walk(sv, str(sk), depth + 1)
                return
            for k, v in node.items():
                if isinstance(v, (list, Mapping)):
                    _walk(v, str(k), depth + 1)

        _walk(comp_doc, "", 0)
        _walk(getattr(config, "compute_variants", None) or {}, "", 0)
        return skus

    @classmethod
    def loadFinance(cls, paths: Any, config: Optional[ProjectConfig] = None) -> Dict[str, Any]:
        """Auto-discover categorized finance/bom.json and compute_options.json."""
        d_dir = getattr(paths, "domainDataDir", None)
        if not isinstance(d_dir, Path):
            d_dir = Path(paths) if isinstance(paths, (str, Path)) else Path()
        ws_root, fmt_rel = getattr(paths, "projects_root", None), getattr(paths, "formatRel", None)
        bom_cands: List[Path] = [d_dir / "finance" / "bom.json", d_dir / "bom.json"] if d_dir != Path() else []
        bom_src = str(getattr(config, "bom_source", "") or "").strip()
        if bom_src and isinstance(ws_root, Path):
            bom_cands.append(ws_root / bom_src)
        if bom_src and d_dir != Path():
            bom_cands.append(d_dir / bom_src)
        bom_p = next((p.resolve() for p in bom_cands if p.is_file()), None)
        comp_cands = (d_dir / "finance" / "compute_options.json", d_dir / "compute_options.json") if d_dir != Path() else ()
        comp_p = next((p.resolve() for p in comp_cands if p.is_file()), None)
        bom_doc = json.loads(bom_p.read_text(encoding="utf-8")) if bom_p else {}
        comp_doc = json.loads(comp_p.read_text(encoding="utf-8")) if comp_p else {}
        ver, by_id, pkg_ids = cls._indexBomDoc(bom_doc if isinstance(bom_doc, Mapping) else {})
        skus = cls._indexComputeDoc(comp_doc, config=config)
        b_rel = (fmt_rel(bom_p) if callable(fmt_rel) else str(bom_p)) if bom_p else ""
        c_rel = (fmt_rel(comp_p) if callable(fmt_rel) else str(comp_p)) if comp_p else ""
        return {
            "bom_path": b_rel, "bom_exists": bom_p is not None, "bom_version": ver,
            "bom_items_by_id": by_id, "package_bom": pkg_ids,
            "compute_options_path": c_rel, "compute_options_exists": comp_p is not None,
            "sku_ids": tuple(skus.keys()), "total_skus": len(skus), "skus": skus,
        }

    @classmethod
    def _matchComputeSkus(
        cls, record: Mapping[str, Any], skus: Mapping[str, Dict[str, Any]]
    ) -> Dict[str, Any]:
        """Resolve 12-SKU compute option coverage for a vendor or outreach thread."""
        total = len(skus)
        rfq_id = str(record.get("rfq_id") or "").strip()
        is_out = str(record.get("mode") or "").lower() == "outreach" or (not rfq_id and bool(record.get("primary_category")))
        silo = cls.classifyDomain(rfq_id) if rfq_id else "outreach"
        head = rfq_id.split("_", 1)[0].upper() if rfq_id else ""
        if (is_out and not record.get("bom_meta_override")) or total == 0:
            return {
                "domain_silo": silo, "is_compute_sensitive": False, "covered_sku_ids": [],
                "covered_count": 0, "total_skus": total, "coverage_label": "n/a" if is_out else "0/0 SKUs",
            }
        exp = record.get("compute_sku_ids") or record.get("sku_ids")
        if isinstance(exp, (list, tuple)) and exp:
            cov = [str(s) for s in exp if str(s) in skus] or [str(s) for s in exp]
        else:
            canon = cls.PREFIX_TO_PKG.get(head, rfq_id)
            pkg_t = [sid for sid, s in skus.items() if s.get("rfq_packages") and (rfq_id in s["rfq_packages"] or head in s["rfq_packages"])]
            vt = f"{record.get('vendor_name', '')} {record.get('vendor_slug', '')}".lower()
            nv = any(t in vt for t in ("nvidia", "rubin", "nvl72")) and "amd" not in vt
            amd = any(t in vt for t in ("amd", "instinct", "mi355", "mi455", "helios")) and "nvidia" not in vt
            oem_s = [
                sid for sid, s in skus.items()
                if (nv and any(t in f"{sid} {s['vendor']} {s['label']}".lower() for t in ("nvidia", "rubin", "gb200", "gb300", "b200", "b300", "nvl", "hgx")))
                or (amd and any(t in f"{sid} {s['vendor']} {s['label']}".lower() for t in ("amd", "mi3", "mi4", "helios", "instinct")))
            ] if (silo == "compute" and (nv or amd)) else []
            base_s = [
                sid for sid, s in skus.items()
                if float((s.get("package_baselines_usd") or {}).get(rfq_id, (s.get("package_baselines_usd") or {}).get(canon, 1.0)) or 0.0) > 0.0
            ]
            cov = pkg_t or oem_s or base_s or list(skus.keys())
        return {
            "domain_silo": silo, "is_compute_sensitive": head in cls.PREFIX_TO_PKG,
            "covered_sku_ids": cov, "covered_count": len(cov),
            "total_skus": total, "coverage_label": f"{len(cov)}/{total} SKUs",
        }

    @classmethod
    def _resolveQuoteAge(
        cls, quote_entry: Optional[Mapping[str, Any]], layer_quotes: Sequence[Mapping[str, Any]],
        eff_now: float, last_inbound_ts: float, ledger_updated: str, stale_days: int,
    ) -> Dict[str, Any]:
        """Compute quote_date, quote_age_days, and >14d quote_stale flag."""
        qe = quote_entry if isinstance(quote_entry, Mapping) else {}
        iq = qe.get("item_quotes")
        has_num = any(
            isinstance(qe.get(k), (int, float)) and not isinstance(qe.get(k), bool) and float(qe[k]) > 0
            for k in ("quoted_price_usd", "quoted_price_cad", "amount")
        ) or (isinstance(iq, Mapping) and any(float(v or 0) > 0 for v in iq.values()))
        if not (has_num or layer_quotes or qe.get("quote_date") or qe.get("quoted_at")) or eff_now <= 0.0:
            return {"quote_date": "", "quote_age_days": None, "quote_stale": False}
        ref_yr = datetime.datetime.fromtimestamp(eff_now, tz=datetime.timezone.utc).year
        cands: List[float] = []

        def _pushTs(raw_val: Any) -> None:
            if isinstance(raw_val, (int, float)) and not isinstance(raw_val, bool):
                if 0.0 < float(raw_val) <= eff_now:
                    cands.append(float(raw_val))
                return
            txt = str(raw_val or "")
            for ym in cls._ISO_DATE_RE.finditer(txt):
                try:
                    ts = datetime.datetime(int(ym.group(1)), int(ym.group(2)), int(ym.group(3)), tzinfo=datetime.timezone.utc).timestamp()
                    if 0.0 < ts <= eff_now:
                        cands.append(ts)
                except ValueError:
                    pass
            for mm in cls._MON_DAY_RE.finditer(txt):
                mon = cls._MONTH_MAP.get(mm.group(1).lower()[:4].rstrip(".")) or cls._MONTH_MAP.get(mm.group(1).lower()[:3], 0)
                yr = int(mm.group(3)) if mm.group(3) else ref_yr
                try:
                    ts = datetime.datetime(yr, mon, int(mm.group(2)), tzinfo=datetime.timezone.utc).timestamp()
                    if not mm.group(3) and ts > eff_now + 172800.0:
                        ts = datetime.datetime(yr - 1, mon, int(mm.group(2)), tzinfo=datetime.timezone.utc).timestamp()
                    if 0.0 < ts <= eff_now:
                        cands.append(ts)
                except ValueError:
                    pass

        for fld in ("quote_date", "quoted_at", "updated_at", "date"):
            _pushTs(qe.get(fld))
        for lq in layer_quotes or ():
            if isinstance(lq, Mapping):
                _pushTs(lq.get("date") or lq.get("timestamp"))
        if not cands:
            _pushTs(qe.get("notes"))
            _pushTs(qe.get("quoted_price_raw"))
        if not cands and 0.0 < last_inbound_ts <= eff_now:
            cands.append(float(last_inbound_ts))
        if not cands and ledger_updated:
            _pushTs(ledger_updated)
        if not cands:
            return {"quote_date": "", "quote_age_days": None, "quote_stale": False}
        q_ts = max(cands)
        age = int(max(0.0, eff_now - q_ts) // 86400)
        q_dt = datetime.datetime.fromtimestamp(q_ts, tz=datetime.timezone.utc).strftime("%Y-%m-%d")
        return {"quote_date": q_dt, "quote_age_days": age, "quote_stale": age > int(stale_days)}

    @classmethod
    def alignThread(
        cls, record: Mapping[str, Any], quote_entry: Optional[Mapping[str, Any]] = None,
        finance: Optional[Mapping[str, Any]] = None, config: Optional[ProjectConfig] = None,
        now_ts: Optional[float] = None, last_inbound_ts: float = 0.0,
        layer_quotes: Sequence[Mapping[str, Any]] = (), ledger_updated: str = "",
        stale_days: int = DEFAULT_STALE_QUOTE_DAYS,
    ) -> Dict[str, Any]:
        """Cross-reference one vendor thread against v12 BOM, 12 SKUs, and quote age."""
        fin = finance if isinstance(finance, Mapping) else {}
        by_id, pkg_bom = fin.get("bom_items_by_id") or {}, fin.get("package_bom") or {}
        skus = fin.get("skus") if isinstance(fin.get("skus"), Mapping) else cls._indexComputeDoc({}, config=config)
        rfq_id = str(record.get("rfq_id") or "").strip()
        is_out = str(record.get("mode") or "").lower() == "outreach" or (not rfq_id and bool(record.get("primary_category")))
        scoped = {int(x) for x in (record.get("scoped_item_numbers") or ()) if str(x).isdigit()}
        bom_ids: List[str] = []
        line_items: List[Dict[str, Any]] = []
        if not is_out or record.get("bom_meta_override"):
            for b_it in record.get("bom_items") or ():
                if not isinstance(b_it, Mapping):
                    continue
                inum = int(b_it.get("item_num") or 0)
                if scoped and inum and inum not in scoped:
                    continue
                for bid in cls.parseBomIds(b_it.get("bom_id")):
                    if bid not in bom_ids:
                        bom_ids.append(bid)
                    f_it = by_id.get(bid) or {}
                    pred = b_it.get("predicted_amount", b_it.get("predicted_usd", f_it.get("baseline_usd")))
                    if not any(x["bom_id"] == bid for x in line_items):
                        line_items.append({"bom_id": bid, "label": str(f_it.get("label") or b_it.get("short_label") or ""), "baseline_usd": pred})
            cfg_b = ((getattr(config, "package_baselines", None) or {}).get(rfq_id) or {}).get("bom_ids")
            for src in (record.get("bom_ids"), cfg_b, pkg_bom.get(rfq_id)):
                for bid in cls.parseBomIds(src):
                    if bid not in bom_ids:
                        bom_ids.append(bid)
                    if bid in by_id and not any(x["bom_id"] == bid for x in line_items):
                        line_items.append({"bom_id": bid, "label": by_id[bid]["label"], "baseline_usd": by_id[bid]["baseline_usd"]})
        age_info = cls._resolveQuoteAge(
            quote_entry, layer_quotes, float(now_ts or 0.0), last_inbound_ts, ledger_updated, stale_days
        )
        return {
            "bom_item_ids": bom_ids, "bom_line_items": line_items,
            "compute_sku_coverage": cls._matchComputeSkus(record, skus), **age_info,
        }

    @classmethod
    def formatFinanceSummary(
        cls, finance: Mapping[str, Any], alignments: Sequence[Mapping[str, Any]] = (),
        stale_days: int = DEFAULT_STALE_QUOTE_DAYS,
    ) -> Dict[str, Any]:
        """Summarize discovered finance BOM, 12-SKU picklist, and stale quote counts."""
        return {
            "bom_path": str(finance.get("bom_path") or ""),
            "bom_exists": bool(finance.get("bom_exists")),
            "bom_version": str(finance.get("bom_version") or ""),
            "bom_line_item_count": len(finance.get("bom_items_by_id") or {}),
            "compute_options_path": str(finance.get("compute_options_path") or ""),
            "compute_options_exists": bool(finance.get("compute_options_exists")),
            "total_compute_skus": int(finance.get("total_skus") or 0),
            "compute_sku_ids": list(finance.get("sku_ids") or ()),
            "stale_quote_threshold_days": int(stale_days),
            "stale_quotes_count": sum(1 for a in alignments if a.get("quote_stale")),
            "bom_linked_threads": sum(1 for a in alignments if a.get("bom_item_ids")),
        }

    parse_bom_ids = parseBomIds
    load_finance = loadFinance
    align_thread = alignThread
    format_finance_summary = formatFinanceSummary
    is_enabled = isEnabled
    list_sizing_modes = listModes
    list_sku_ids = listSkuIds
    classify_package_domain = classifyDomain
    validate_domain_opsec = validateOpsec
    _resolve_sku_entry = _resolveSkuEntry
    resolve_bop_deltas = resolveBopDeltas
    _build_opsec_scope_note = _buildScopeNote
    resolve_package_baseline = resolveBaseline
    build_sku_sensitivity_rollup = buildRollup
    format_sensitivity_lines = formatLines
