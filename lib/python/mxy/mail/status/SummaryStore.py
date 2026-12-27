"""Per-thread running summary store, causality clamp, and 5-hop windowing."""

"""Per-thread running summary store, causality clamp, and 5-hop windowing."""

import datetime
import json
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from mxy.mail import core  # Paths, ProjectConfig
from mxy.mail import message  # SidecarWriter

from .DossierStitcher import DossierStitcher


class SummaryStore:
    """Manages project/data/mail/thread_summaries.json with causality guards."""

    MAX_INCREMENTAL_HOPS: int = 5
    LIST_FIELDS: Tuple[str, ...] = (
        "confirmed_facts", "quoted_options", "rejected_scope", "open_questions"
    )

    def __init__(
        self, paths: core.Paths, config: Optional[core.ProjectConfig] = None
    ) -> None:
        """Bind workspace path resolver, campaign config, and stitcher."""
        self.paths = paths
        self.config = config or core.ProjectConfig.load(
            paths.config_path, domain_project=paths.domain_project
        )
        self.stitcher = DossierStitcher(paths, config=self.config)

    @staticmethod
    def saveJsonAtomic(path: Path, payload: Any) -> None:
        """Write JSON payload atomically via a .tmp sibling file."""
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        text = json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True)
        tmp.write_text(text + "\n", encoding="utf-8")
        tmp.replace(path)

    def _hydrateThreadDiskBrief(
        self, rfq_key: str
    ) -> Optional[Dict[str, Any]]:
        """Promote legacy Layer-A file and read summary.md or analysis.md."""
        self.stitcher.promoteLegacy(rfq_key)
        md_p = self.paths.summaryMdPath(rfq_key)
        if md_p.is_file():
            parsed = self._parseSummaryMd(md_p, rfq_key)
            if parsed is not None:
                return parsed
        ana_p = self.paths.analysisPath(rfq_key)
        if ana_p.is_file():
            try:
                ana_txt = ana_p.read_text(encoding="utf-8", errors="replace")
            except OSError:
                return None
            return DossierStitcher.parseSection1Brief(ana_txt, rfq_key=rfq_key)
        return None

    def load(self) -> Dict[str, Any]:
        """Load thread_summaries.json with summary.md and analysis.md sync."""
        p = self.paths.thread_summaries_path
        last_upd: Optional[str] = None
        clean_entries: Dict[str, Dict[str, Any]] = {}
        if p.is_file():
            try:
                loaded = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    last_upd = loaded.get("last_updated")
                    raw_entries = loaded.get("summaries")
                    if isinstance(raw_entries, dict):
                        clean_entries = {
                            str(k): dict(v)
                            for k, v in raw_entries.items()
                            if isinstance(v, dict)
                        }
            except (OSError, json.JSONDecodeError):
                pass
        vt_dir = self.paths.vendorThreadsDir
        if vt_dir.is_dir():
            for child in sorted(vt_dir.iterdir(), key=lambda it: it.name):
                if not child.is_dir() or child.name.startswith((".", "_")):
                    continue
                disk_entry = self._hydrateThreadDiskBrief(child.name)
                if disk_entry is None:
                    continue
                cur = clean_entries.get(child.name)
                d_upd = str(disk_entry.get("updated_at") or "").strip()
                c_upd = str((cur or {}).get("updated_at") or "").strip()
                if (
                    cur is None
                    or not str(cur.get("status_headline") or "").strip()
                    or (d_upd and (not c_upd or d_upd > c_upd))
                ):
                    clean_entries[child.name] = disk_entry
                    if d_upd and (not last_upd or d_upd > str(last_upd)):
                        last_upd = d_upd
        return {"last_updated": last_upd, "summaries": clean_entries}

    def resolveEntry(
        self,
        rfq_key: str,
        summaries_payload: Optional[Mapping[str, Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        """Resolve 5-minute brief for rfq_key from payload or 5-file siblings."""
        key = str(rfq_key or "").strip()
        if not key:
            return None
        raw_map = (
            summaries_payload.get("summaries")
            if isinstance(summaries_payload, Mapping)
            else None
        )
        cur = raw_map.get(key) if isinstance(raw_map, Mapping) else None
        disk = self._hydrateThreadDiskBrief(key)
        if isinstance(cur, Mapping) and str(
            cur.get("status_headline") or ""
        ).strip():
            d_upd = str((disk or {}).get("updated_at") or "").strip()
            c_upd = str(cur.get("updated_at") or "").strip()
            if disk is not None and d_upd and (not c_upd or d_upd > c_upd):
                return disk
            return dict(cur)
        return disk

    def readAnalysisFacts(self, rfq_key: str) -> Dict[str, List[Any]]:
        """Read Layer-A 9-Kind RECORDS_JSONL facts and quotes from analysis.md."""
        recs = self.stitcher.readRecords(rfq_key)
        facts: List[str] = []
        quotes: List[str] = []
        for rec in recs:
            line = DossierStitcher._recordLine(rec)
            if not line:
                continue
            if rec["kind"] == "FACT" and line not in facts:
                facts.append(line)
            elif rec["kind"] == "QUOTE" and line not in quotes:
                quotes.append(line)
        return {"records": recs, "facts": facts, "quotes": quotes}

    def save(
        self, payload: Dict[str, Any], now_str: Optional[str] = None
    ) -> Path:
        """Persist thread_summaries.json and sync summary.md siblings."""
        stamp = now_str or datetime.datetime.now().strftime(
            "%Y-%m-%d %H:%M:%S"
        )
        out_payload = {
            "last_updated": stamp,
            "summaries": dict(payload.get("summaries") or {}),
        }
        self.saveJsonAtomic(self.paths.thread_summaries_path, out_payload)
        self.syncSummaryMds(out_payload, now_str=stamp)
        payload["last_updated"] = stamp
        payload["summaries"] = out_payload["summaries"]
        return self.paths.thread_summaries_path

    @classmethod
    def normalizeInput(cls, raw_val: Any) -> List[Dict[str, Any]]:
        """Normalize list-shaped or dict-shaped thread_summaries JSON input."""
        if raw_val is None:
            return []
        if isinstance(raw_val, list):
            out_list: List[Dict[str, Any]] = []
            for idx, item in enumerate(raw_val, 1):
                if not isinstance(item, dict):
                    raise ValueError(
                        f"thread_summaries[{idx}] must be an object."
                    )
                out_list.append(dict(item))
            return out_list
        if isinstance(raw_val, dict):
            out_mapped: List[Dict[str, Any]] = []
            for key_name, val in raw_val.items():
                if not isinstance(val, dict):
                    raise ValueError(
                        f"thread_summaries[{key_name!r}] must be an object."
                    )
                copied = dict(val)
                copied.setdefault("rfq_key", str(key_name).strip())
                out_mapped.append(copied)
            return out_mapped
        raise ValueError(
            "Malformed draft payload: 'thread_summaries' must be a list "
            "or object."
        )

    @staticmethod
    def _cleanStrList(
        raw_items: Any, field_name: str, key_label: str
    ) -> List[str]:
        """Validate a string list (or None) and deduplicate in order."""
        if raw_items is None:
            return []
        if not isinstance(raw_items, list):
            raise ValueError(
                f"'{field_name}' on thread_summaries entry '{key_label}' "
                "must be a list of strings."
            )
        cleaned: List[str] = []
        for idx, elem in enumerate(raw_items, 1):
            if not isinstance(elem, str):
                raise ValueError(
                    f"'{field_name}[{idx}]' on thread_summaries entry "
                    f"'{key_label}' must be a string."
                )
            txt = elem.strip()
            if txt and txt not in cleaned:
                cleaned.append(txt)
        return cleaned

    @staticmethod
    def _parseAnchorAndHops(
        raw_entry: Mapping[str, Any], key: str, normalized: Dict[str, Any]
    ) -> None:
        """Validate optional through_message_id and incremental_hops fields."""
        raw_mid = raw_entry.get("through_message_id")
        if raw_mid is not None and not isinstance(raw_mid, str):
            raise ValueError(
                f"'through_message_id' on thread_summaries entry '{key}' "
                "must be a string or null."
            )
        normalized["through_message_id"] = str(raw_mid or "").strip()
        raw_hops = raw_entry.get("incremental_hops")
        if raw_hops is not None:
            bad = isinstance(raw_hops, bool) or not isinstance(raw_hops, int)
            if bad or raw_hops < 0:
                raise ValueError(
                    f"'incremental_hops' on thread_summaries entry '{key}' "
                    "must be a non-negative integer."
                )
            normalized["incremental_hops"] = int(raw_hops)

    @classmethod
    def validateEntry(
        cls,
        raw_entry: Mapping[str, Any],
        config: Optional[core.ProjectConfig] = None,
        override_forbidden: Optional[Sequence[str]] = None,
    ) -> Dict[str, Any]:
        """Validate 5-field summary schema and enforce ProjectConfig OPSEC."""
        if not isinstance(raw_entry, Mapping):
            raise ValueError("thread_summaries entry must be a JSON object.")
        key = str(raw_entry.get("rfq_key") or raw_entry.get("key") or "").strip()
        if not key:
            raise ValueError("thread_summaries entry is missing 'rfq_key'.")
        raw_hl = raw_entry.get("status_headline")
        if not isinstance(raw_hl, str) or not raw_hl.strip():
            raise ValueError(
                "Empty or non-string 'status_headline' on thread_summaries "
                f"entry '{key}'."
            )
        headline = raw_hl.strip()
        normalized: Dict[str, Any] = {"rfq_key": key, "status_headline": headline}
        segments: List[str] = []
        for fname in cls.LIST_FIELDS:
            items = cls._cleanStrList(raw_entry.get(fname), fname, key)
            normalized[fname] = items
            segments.extend(items)
        cls._parseAnchorAndHops(raw_entry, key, normalized)
        if config is not None:
            over = override_forbidden if override_forbidden else None
            config.validateOutbound(
                subject=headline, plain_body="\n".join(segments), html_body="",
                context_label=f"thread_summaries:{key}", override_forbidden=over,
            )
        return normalized

    @staticmethod
    def realMessages(all_msgs: Sequence[dict]) -> List[dict]:
        """Return chronological messages excluding BOUNCE_DSN and VENDOR_OOO."""
        filtered = [
            m
            for m in (all_msgs or ())
            if isinstance(m, dict)
            and m.get("direction") not in ("BOUNCE_DSN", "VENDOR_OOO")
        ]
        filtered.sort(key=lambda item: float(item.get("timestamp") or 0.0))
        return filtered

    @staticmethod
    def _windowDict(
        mode: str, reason: str, summary_dict: Optional[Dict[str, Any]],
        msgs: List[dict], latest_mid: str, prior_hops: int,
    ) -> Dict[str, Any]:
        """Assemble normalized prompt window descriptor dictionary."""
        return {
            "mode": mode, "reason": reason, "summary_for_prompt": summary_dict,
            "messages_for_prompt": msgs, "latest_message_id": latest_mid,
            "prior_hops": prior_hops,
        }

    @classmethod
    def _sliceFromAnchor(
        cls, saved: Dict[str, Any], real_msgs: List[dict], latest: str, hops: int
    ) -> Dict[str, Any]:
        """Slice messages strictly after saved through_message_id anchor."""
        cap = cls.MAX_INCREMENTAL_HOPS
        anchor = str(saved.get("through_message_id") or "").strip()
        if not real_msgs:
            if anchor == "":
                return cls._windowDict(
                    "incremental", f"incremental (hop {hops + 1}/{cap})",
                    saved, [], "", hops,
                )
            return cls._windowDict(
                "full", "anchor_not_found_in_thread", saved, [], "", hops
            )
        if not anchor:
            return cls._windowDict(
                "full", "empty_anchor_with_synced_messages",
                saved, real_msgs, latest, hops,
            )
        for idx in range(len(real_msgs) - 1, -1, -1):
            if str(real_msgs[idx].get("message_id") or "").strip() == anchor:
                return cls._windowDict(
                    "incremental", f"incremental (hop {hops + 1}/{cap})",
                    saved, real_msgs[idx + 1 :], latest, hops,
                )
        return cls._windowDict(
            "full", "anchor_not_found_in_thread", saved, real_msgs, latest, hops
        )

    @classmethod
    def resolveWindow(
        cls,
        saved_entry: Optional[Mapping[str, Any]],
        all_msgs: Sequence[dict],
        pending_msgs: Optional[Sequence[dict]] = None,
        full_history: bool = False,
    ) -> Dict[str, Any]:
        """Resolve incremental delta window vs. full-history ground truth."""
        _ = pending_msgs
        real_msgs = cls.realMessages(all_msgs)
        latest = str(real_msgs[-1].get("message_id") or "").strip() if real_msgs else ""
        has_saved = bool(
            isinstance(saved_entry, Mapping)
            and str(saved_entry.get("status_headline") or "").strip()
        )
        saved = dict(saved_entry) if has_saved and saved_entry is not None else None
        hops = int((saved or {}).get("incremental_hops") or 0)
        cap = cls.MAX_INCREMENTAL_HOPS

        if full_history:
            return cls._windowDict(
                "full", "explicit --full-history", saved, real_msgs, latest, hops
            )
        if saved is None:
            return cls._windowDict(
                "full", "cold_start (no saved summary)", None, real_msgs, latest, 0
            )
        if hops >= cap:
            reason = f"drift_guard (incremental_hops={hops} >= {cap})"
            return cls._windowDict("full", reason, saved, real_msgs, latest, hops)
        return cls._sliceFromAnchor(saved, real_msgs, latest, hops)

    @classmethod
    def _resolveAnchoredId(
        cls, t_st: Mapping[str, Any], recorded_anchor: str
    ) -> str:
        """Clamp through_message_id strictly to synced Gmail Message-IDs."""
        synced = cls.realMessages(list((t_st.get("messages") or {}).values()))
        if not synced:
            return ""
        valid_ids: Set[str] = {
            str(m.get("message_id") or "").strip()
            for m in synced if str(m.get("message_id") or "").strip()
        }
        if recorded_anchor and recorded_anchor in valid_ids:
            return recorded_anchor
        return str(synced[-1].get("message_id") or "").strip()

    @staticmethod
    def _computeNextHops(
        prior: Any, prompt_mode: str, anchored_mid: str
    ) -> int:
        """Compute updated incremental hop counter after merging summary."""
        if not isinstance(prior, dict) or prompt_mode == "full":
            return 0
        prior_hops = int(prior.get("incremental_hops") or 0)
        prior_mid = str(prior.get("through_message_id") or "").strip()
        if anchored_mid == prior_mid and anchored_mid != "":
            return prior_hops
        return prior_hops + 1

    @classmethod
    def mergeSummaries(
        cls,
        store_payload: Dict[str, Any],
        incoming_raw: Any,
        state: Dict[str, Any],
        config: Optional[core.ProjectConfig] = None,
        record_map: Optional[Mapping[str, dict]] = None,
        now_str: Optional[str] = None,
    ) -> int:
        """Clamp through_message_id to synced state, update hops, and merge."""
        entries = cls.normalizeInput(incoming_raw)
        if not entries:
            return 0

        stamp = now_str or datetime.datetime.now().strftime(
            "%Y-%m-%d %H:%M:%S"
        )
        summaries = store_payload.setdefault("summaries", {})
        threads_state = (state or {}).get("threads") or {}
        prompt_modes = (state or {}).get("last_prompt_modes") or {}
        prompt_anchors = (state or {}).get("last_prompt_anchors") or {}
        updated_cnt = 0

        for raw_item in entries:
            probe = str(
                raw_item.get("rfq_key") or raw_item.get("key") or ""
            ).strip()
            rec_forbid: Optional[Sequence[str]] = None
            if record_map and probe in record_map:
                forb = tuple(
                    record_map[probe].get("forbidden_outbound_substrings") or ()
                )
                if forb:
                    rec_forbid = forb

            norm = cls.validateEntry(
                raw_item, config=config, override_forbidden=rec_forbid
            )
            key = norm["rfq_key"]
            anchored_mid = cls._resolveAnchoredId(
                threads_state.get(key) or {},
                str(prompt_anchors.get(key) or "").strip(),
            )
            p_mode = str(prompt_modes.get(key) or "").strip().lower()
            next_hops = cls._computeNextHops(
                summaries.get(key), p_mode, anchored_mid
            )
            summaries[key] = {
                "rfq_key": key,
                "status_headline": norm["status_headline"],
                "confirmed_facts": norm["confirmed_facts"],
                "quoted_options": norm["quoted_options"],
                "rejected_scope": norm["rejected_scope"],
                "open_questions": norm["open_questions"],
                "through_message_id": anchored_mid,
                "updated_at": stamp,
                "incremental_hops": next_hops,
            }
            updated_cnt += 1

        store_payload["last_updated"] = stamp
        return updated_cnt

    @classmethod
    def formatPromptLines(
        cls, entry: Optional[Mapping[str, Any]], window_info: Mapping[str, Any]
    ) -> List[str]:
        """Render RUNNING THREAD SUMMARY lines for PENDING_DRAFT_PROMPT.md."""
        if not entry or not str(entry.get("status_headline") or "").strip():
            return []
        anchor_lbl = str(entry.get("through_message_id") or "NONE")
        upd_lbl = str(entry.get("updated_at") or "unknown")
        hops_val = int(entry.get("incremental_hops") or 0)
        tk, cap = "\x60", cls.MAX_INCREMENTAL_HOPS
        if str(window_info.get("mode") or "incremental") == "full":
            hdr = (
                "\n### \U0001f9e0 PRIOR THREAD SUMMARY (Recompute Fresh "
                f"Ground-Truth Summary From Full History Below | "
                f"Prior Anchor: {tk}{anchor_lbl}{tk} | "
                f"Prior Hops: {tk}{hops_val}/{cap}{tk}):"
            )
        else:
            hdr = (
                "\n### \U0001f9e0 RUNNING THREAD SUMMARY (Synced Ground Truth "
                f"Through {tk}{anchor_lbl}{tk} | Updated: {upd_lbl} | "
                f"Incremental Hop: {tk}{hops_val + 1}/{cap}{tk}):"
            )
        lines: List[str] = [hdr, f"* **Status Headline:** {entry['status_headline']}"]
        labels = (
            ("confirmed_facts", "Confirmed Facts"),
            ("quoted_options", "Quoted Options"),
            ("rejected_scope", "Rejected / Excluded Scope"),
            ("open_questions", "Open Questions / Pending Verification"),
        )
        for field_key, title in labels:
            vals = [str(v).strip() for v in (entry.get(field_key) or []) if str(v).strip()]
            if vals:
                lines.append(f"* **{title}:**")
                lines.extend(f"  - {val}" for val in vals)
        return lines

    @classmethod
    def formatBriefLines(
        cls, entry: Optional[Mapping[str, Any]], indent: str = "  "
    ) -> List[str]:
        """Render compact plain-text summary lines for CLI call sheets."""
        if not entry or not str(entry.get("status_headline") or "").strip():
            return []
        lines: List[str] = [f"{indent}Thread Summary    : {entry['status_headline']}"]
        clean_l = lambda k: [str(x).strip() for x in (entry.get(k) or []) if str(x).strip()]
        quoted, facts, open_q = (
            clean_l("quoted_options"), clean_l("confirmed_facts"), clean_l("open_questions")
        )
        if quoted:
            lines.append(f"{indent}Quoted Options    : {' | '.join(quoted[:2])}")
        if facts:
            lines.append(f"{indent}Confirmed Facts   : {' | '.join(facts[:2])}")
        if open_q:
            lines.append(f"{indent}Open Questions    : {' | '.join(open_q[:3])}")
        return lines

    @staticmethod
    def _cleanBriefText(raw_val: Any) -> str:
        """Strip inline backticks and trim whitespace for summary.md prose."""
        return str(raw_val or "").replace("\x60", "'").strip()

    def writeSummaryMd(
        self, rfq_key: str, entry: Mapping[str, Any],
        now_str: Optional[str] = None,
    ) -> Path:
        """Atomically persist backtick-free 5-min executive brief summary.md."""
        key = self._cleanBriefText(rfq_key or entry.get("rfq_key"))
        self.stitcher.promoteLegacy(key)
        stamp = self._cleanBriefText(
            entry.get("updated_at") or now_str
            or datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        )
        anchor = self._cleanBriefText(entry.get("through_message_id"))
        hops = int(entry.get("incremental_hops") or 0)
        headline = self._cleanBriefText(entry.get("status_headline"))
        esc_q = lambda s: s.replace("\\", "\\\\").replace('"', "'")
        lines = [
            "---", "schema_version: 1", f'rfq_key: "{esc_q(key)}"',
            f'through_message_id: "{esc_q(anchor)}"',
            f'updated_at: "{esc_q(stamp)}"', f"incremental_hops: {hops}",
            "---", "", f"# Executive Summary: {key}", "",
            f"* **Status Headline:** {headline}",
        ]
        sec_map = (
            ("confirmed_facts", "Confirmed Facts"),
            ("quoted_options", "Quoted Options"),
            ("rejected_scope", "Rejected / Excluded Scope"),
            ("open_questions", "Open Questions / Pending Verification"),
        )
        for f_key, label in sec_map:
            items = [
                self._cleanBriefText(v) for v in (entry.get(f_key) or ())
                if self._cleanBriefText(v)
            ]
            if items:
                lines.append(f"* **{label}:**")
                lines.extend(f"  - {it}" for it in items)
        out_p = self.paths.summaryMdPath(key)
        message.SidecarWriter.writeAtomicSha256(
            out_p, "\n".join(lines) + "\n"
        )
        return out_p

    def syncSummaryMds(
        self, payload: Mapping[str, Any], now_str: Optional[str] = None
    ) -> List[Path]:
        """Synchronize vendor_threads/*/summary.md briefs from payload."""
        raw_map = payload.get("summaries") or {}
        if not isinstance(raw_map, Mapping):
            return []
        written: List[Path] = []
        for key, entry in sorted(raw_map.items()):
            if not isinstance(entry, Mapping):
                continue
            if not str(entry.get("status_headline") or "").strip():
                continue
            written.append(self.writeSummaryMd(str(key), entry, now_str=now_str))
        return written

    @classmethod
    def _parseSummaryMd(
        cls, md_path: Path, fallback_key: str
    ) -> Optional[Dict[str, Any]]:
        """Hydrate one summary entry dictionary from an on-disk summary.md."""
        try:
            text = md_path.read_text(encoding="utf-8")
        except OSError:
            return None
        if DossierStitcher.isLegacyLayerA(text):
            return None
        entry: Dict[str, Any] = {
            "rfq_key": fallback_key, "status_headline": "",
            "confirmed_facts": [], "quoted_options": [],
            "rejected_scope": [], "open_questions": [],
            "through_message_id": "", "updated_at": None, "incremental_hops": 0,
        }
        sec_lookup = {
            "* **Confirmed Facts:**": "confirmed_facts",
            "* **Quoted Options:**": "quoted_options",
            "* **Rejected / Excluded Scope:**": "rejected_scope",
            "* **Open Questions / Pending Verification:**": "open_questions",
        }
        active_list: Optional[str] = None
        for raw_ln in text.splitlines():
            s = raw_ln.strip()
            if s.startswith("through_message_id:"):
                entry["through_message_id"] = s.split(":", 1)[1].strip().strip('"')
            elif s.startswith("updated_at:"):
                entry["updated_at"] = s.split(":", 1)[1].strip().strip('"') or None
            elif s.startswith("incremental_hops:"):
                raw_h = s.split(":", 1)[1].strip()
                entry["incremental_hops"] = int(raw_h) if raw_h.isdigit() else 0
            elif s.startswith("* **Status Headline:**"):
                entry["status_headline"] = s.split("**Status Headline:**", 1)[1].strip()
                active_list = None
            elif s in sec_lookup:
                active_list = sec_lookup[s]
            elif active_list and s.startswith("- "):
                val = s[2:].strip()
                if val:
                    entry[active_list].append(val)
        if entry["status_headline"]:
            return entry
        return DossierStitcher.parseSection1Brief(text, rfq_key=fallback_key)

    # Backward-compatible snake_case aliases for CLI and monolith callers.
    save_json_atomic = saveJsonAtomic
    normalize_raw_summaries_input = normalizeInput
    _clean_string_list = _cleanStrList
    validate_and_normalize_entry = validateEntry
    real_thread_messages = realMessages
    resolve_prompt_window = resolveWindow
    merge_summaries = mergeSummaries
    format_prompt_summary_lines = formatPromptLines
    format_cli_brief_lines = formatBriefLines
    write_summary_md = writeSummaryMd
    sync_summary_mds = syncSummaryMds
    resolve_entry = resolveEntry
    read_analysis_facts = readAnalysisFacts
