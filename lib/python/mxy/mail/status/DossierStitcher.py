"""5-file RFQ dossier stitcher, Layer-A promoter, and RECORDS_JSONL reader."""

"""5-file RFQ dossier stitcher, Layer-A promoter, and RECORDS_JSONL reader."""

import json
from pathlib import Path
import re
import time
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from mxy.mail import core  # Paths, ProjectConfig
from mxy.mail import message  # SidecarWriter


class DossierStitcher:
    """Promotes legacy Layer-A files, parses RECORDS_JSONL, and stitches."""

    RECORD_KINDS: Tuple[str, ...] = (
        "FACT",
        "QUOTE",
        "PERSON",
        "DEPENDENCY",
        "QA",
        "ISSUE",
        "TICKLER",
        "MEM",
        "STORY",
    )
    DO_NOT_INGEST_TOKENS: Tuple[str, ...] = (
        "DO-NOT-INGEST",
        "DO_NOT_INGEST",
    )
    LEGACY_BACKUP_NAME: str = "_legacy_layer_a_summary.md"
    _NODE_RANK_RE = re.compile(r"^[nN]?0*([0-9]+)$")
    _META_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{1,40}$")
    _SEC1_HDR_RE = re.compile(
        r"^##\s+(?:1[\.\:\s]|Section\s+1\b|Executive\s+(?:Summary|Brief)\b)",
        re.IGNORECASE,
    )

    def __init__(
        self,
        paths: core.Paths,
        config: Optional[core.ProjectConfig] = None,
    ) -> None:
        """Bind workspace path resolver and campaign configuration."""
        self.paths = paths
        self.config = config or core.ProjectConfig.load(
            paths.configPath, domain_project=paths.domain_project
        )

    @staticmethod
    def sanitizeText(raw_text: Any) -> str:
        """Normalize line endings and replace backticks with single quotes."""
        norm = str(raw_text or "").replace("\r\n", "\n").replace("\r", "\n")
        return norm.replace("\x60", "'")

    @staticmethod
    def isLegacyLayerA(text: str) -> bool:
        """Return True when summary.md carries Layer-A markers or JSONL."""
        raw = str(text or "")
        return (
            "[RECORDS_JSONL]" in raw
            or "[/RECORDS_JSONL]" in raw
            or "layer_a_epoch" in raw
        )

    def promoteLegacy(
        self, rfq_key: str, dry_run: bool = False
    ) -> Dict[str, Any]:
        """Promote legacy Layer-A summary.md to analysis.md without data loss."""
        sum_p = self.paths.summaryPath(rfq_key)
        ana_p = self.paths.analysisPath(rfq_key)
        base: Dict[str, Any] = {
            "rfq_key": rfq_key,
            "promoted": False,
            "action": "none",
            "analysis_path": ana_p,
        }
        if not sum_p.is_file() or sum_p.is_symlink():
            return base
        try:
            raw_sum = sum_p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return base
        if not self.isLegacyLayerA(raw_sum):
            base["action"] = "summary_is_layer_b"
            return base
        if dry_run:
            act = (
                "would_promote"
                if not ana_p.is_file()
                else "would_preserve_existing"
            )
            return dict(base, promoted=True, action=act)

        sum_sha = message.SidecarWriter.textDigest(raw_sum)
        if not ana_p.is_file():
            disk_sha = message.SidecarWriter.writeAtomicSha256(
                ana_p, raw_sum
            )
            if disk_sha == sum_sha and ana_p.is_file():
                sum_p.unlink()
            return dict(base, promoted=True, action="promoted")

        existing = ana_p.read_text(encoding="utf-8", errors="replace")
        if message.SidecarWriter.textDigest(existing) == sum_sha:
            sum_p.unlink()
            return dict(base, promoted=True, action="deduped_identical")

        backup_p = self.paths.attachmentsDir(rfq_key) / self.LEGACY_BACKUP_NAME
        b_sha = message.SidecarWriter.writeAtomicSha256(
            backup_p, raw_sum
        )
        if b_sha == sum_sha and backup_p.is_file():
            sum_p.unlink()
        return dict(
            base,
            promoted=False,
            action="preserved_existing_analysis",
            backup_path=backup_p,
        )

    @classmethod
    def _unquoteScalar(cls, raw_val: str) -> str:
        """Unquote a scalar frontmatter or bullet value cleanly."""
        val = raw_val.strip()
        if len(val) >= 2 and val[0] == '"' and val[-1] == '"':
            val = (
                val[1:-1]
                .replace('\\"', '"')
                .replace("\\n", "\n")
                .replace("\\\\", "\\")
            )
        elif len(val) >= 2 and val[0] == "'" and val[-1] == "'":
            val = val[1:-1]
        return "" if val == "null" else val

    @classmethod
    def parseFrontmatter(cls, text: str) -> Dict[str, str]:
        """Extract YAML frontmatter scalars and top-level metadata bullets."""
        meta: Dict[str, str] = {}
        lines = str(text or "").splitlines()
        idx = 0
        if lines and lines[0].strip() == "---":
            idx = 1
            while idx < len(lines):
                raw_ln = lines[idx]
                if raw_ln.strip() == "---":
                    idx += 1
                    break
                if raw_ln and not raw_ln[0].isspace() and ":" in raw_ln:
                    k_part, v_part = raw_ln.split(":", 1)
                    k_clean = k_part.strip().strip('"').strip("'")
                    v_clean = v_part.strip()
                    if k_clean and v_clean not in ("", "[]", "{}"):
                        meta[k_clean] = cls._unquoteScalar(v_clean)
                idx += 1

        scan_end = min(len(lines), idx + 25)
        for raw_ln in lines[idx:scan_end]:
            s = raw_ln.strip()
            if s.startswith("## "):
                break
            if not s.startswith(("-", "*")) or ":" not in s:
                continue
            body = s.lstrip("-* ").strip()
            k_part, v_part = body.split(":", 1)
            k_norm = k_part.replace("*", "").strip().lstrip("- ").strip()
            v_norm = v_part.replace("*", "").strip()
            if cls._META_KEY_RE.match(k_norm) and k_norm not in meta:
                meta[k_norm] = cls._unquoteScalar(v_norm)
        return meta

    @classmethod
    def nodeRank(cls, node_id: Any) -> int:
        """Convert n-prefixed node identifier like n0006 into integer rank."""
        clean = str(node_id or "").strip()
        if not clean:
            return 0
        hit = cls._NODE_RANK_RE.match(clean)
        return int(hit.group(1)) if hit else 0

    @classmethod
    def _pickHighestNode(cls, candidates: Sequence[Any]) -> Tuple[str, int]:
        """Select candidate node ID carrying the highest numerical rank."""
        best_id = ""
        best_rank = 0
        for cand in candidates:
            txt = str(cand or "").strip()
            if not txt:
                continue
            rank = cls.nodeRank(txt)
            if rank > best_rank or (rank == 0 and not best_id):
                best_id = txt
                best_rank = rank
        return best_id, best_rank

    def inspectFreshness(
        self, rfq_key: str, t_state: Optional[Mapping[str, Any]] = None
    ) -> Dict[str, Any]:
        """Compare substantive vs analyzed watermarks and 5-file presence."""
        tx_p = self.paths.transcriptPath(rfq_key)
        leg_p = self.paths.threadPath(rfq_key)
        ana_p = self.paths.analysisPath(rfq_key)
        sum_p = self.paths.summaryPath(rfq_key)
        det_p = self.paths.detailsPath(rfq_key)
        conv_p = self.paths.conversationPath(rfq_key)
        ctx_p = self.paths.contextPath(rfq_key)

        tx_meta = (
            self.parseFrontmatter(
                tx_p.read_text(encoding="utf-8", errors="replace")
            )
            if tx_p.is_file()
            else {}
        )
        ana_meta: Dict[str, str] = {}
        if ana_p.is_file():
            ana_meta = self.parseFrontmatter(
                ana_p.read_text(encoding="utf-8", errors="replace")
            )
        elif sum_p.is_file():
            sum_txt = sum_p.read_text(encoding="utf-8", errors="replace")
            if self.isLegacyLayerA(sum_txt):
                ana_meta = self.parseFrontmatter(sum_txt)

        st_map = t_state if isinstance(t_state, Mapping) else {}
        sub_id, sub_rank = self._pickHighestNode(
            (
                tx_meta.get("last_substantive_node_id"),
                st_map.get("last_substantive_node_id"),
            )
        )
        ana_id, ana_rank = self._pickHighestNode(
            (
                tx_meta.get("last_analyzed_node_id"),
                ana_meta.get("last_analyzed_node_id"),
                ana_meta.get("through_node_id"),
                st_map.get("last_analyzed_node_id"),
            )
        )
        if sub_rank > 0 or ana_rank > 0:
            stale = sub_rank > ana_rank
        else:
            stale = bool(sub_id) and sub_id != ana_id

        if stale:
            verdict = "STALE"
        elif sub_id:
            verdict = "FRESH"
        elif leg_p.is_file() and not tx_p.is_file():
            verdict = "LEGACY_THREAD"
        else:
            verdict = "EMPTY"

        return {
            "rfq_key": rfq_key,
            "last_substantive_node_id": sub_id,
            "last_analyzed_node_id": ana_id,
            "substantive_rank": sub_rank,
            "analyzed_rank": ana_rank,
            "needs_synthesis": stale,
            "freshness": verdict,
            "siblings": {
                "transcript.md": tx_p.is_file(),
                "analysis.md": ana_p.is_file(),
                "summary.md": sum_p.is_file(),
                "details.md": det_p.is_file(),
                "conversation.md": conv_p.is_file() and not conv_p.is_symlink(),
                "context.md": ctx_p.is_file(),
                "thread.md": leg_p.is_file(),
            },
        }

    @classmethod
    def parseRecordsJsonl(cls, text: str) -> List[Dict[str, Any]]:
        """Parse validated 9-Kind RECORDS_JSONL objects from Layer-A text."""
        records: List[Dict[str, Any]] = []
        in_block = False
        for raw_ln in str(text or "").splitlines():
            tag = raw_ln.strip().strip("*").strip()
            if tag == "[RECORDS_JSONL]":
                in_block = True
                continue
            if tag == "[/RECORDS_JSONL]":
                in_block = False
                continue
            if not in_block:
                continue
            cand = raw_ln.strip()
            if not cand or not cand.startswith("{"):
                continue
            if any(tok in cand for tok in cls.DO_NOT_INGEST_TOKENS):
                continue
            try:
                parsed = json.loads(cand)
            except json.JSONDecodeError:
                continue
            if not isinstance(parsed, dict):
                continue
            kind = str(parsed.get("kind") or "").strip().upper()
            if kind not in cls.RECORD_KINDS:
                continue
            item = dict(parsed)
            item["kind"] = kind
            records.append(item)
        return records

    def readRecords(
        self, rfq_key: str, kinds: Optional[Sequence[str]] = None
    ) -> List[Dict[str, Any]]:
        """Read 9-Kind RECORDS_JSONL entries from analysis.md for rfq_key."""
        self.promoteLegacy(rfq_key)
        ana_p = self.paths.analysisPath(rfq_key)
        if not ana_p.is_file():
            return []
        try:
            raw_txt = ana_p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return []
        recs = self.parseRecordsJsonl(raw_txt)
        if kinds is None:
            return recs
        allowed = {str(k).strip().upper() for k in kinds if str(k).strip()}
        return [r for r in recs if r["kind"] in allowed]

    @classmethod
    def _recordLine(cls, rec: Mapping[str, Any]) -> str:
        """Extract a clean single-line summary from a FACT or QUOTE record."""
        for key in (
            "summary",
            "quote",
            "fact",
            "claim",
            "detail",
            "value",
            "text",
        ):
            val = cls.sanitizeText(rec.get(key)).strip()
            if val:
                price = cls.sanitizeText(
                    rec.get("price") or rec.get("amount") or ""
                ).strip()
                if price and price not in val:
                    return f"{price} - {val}"
                return val
        return ""

    @classmethod
    def _extractSection1Lines(cls, text: str) -> List[str]:
        """Collect prose and bullet lines belonging to Section 1 of text."""
        lines = str(text or "").splitlines()
        idx = 0
        if lines and lines[0].strip() == "---":
            idx = 1
            while idx < len(lines) and lines[idx].strip() != "---":
                idx += 1
            idx += 1

        sec1: List[str] = []
        in_sec1 = False
        has_sec1 = any(cls._SEC1_HDR_RE.match(ln.strip()) for ln in lines[idx:])
        for raw_ln in lines[idx:]:
            s = raw_ln.strip()
            if s.strip("*") in ("[RECORDS_JSONL]", "[/RECORDS_JSONL]"):
                break
            if has_sec1:
                if cls._SEC1_HDR_RE.match(s):
                    in_sec1 = True
                    continue
                if in_sec1 and s.startswith("## "):
                    break
                if in_sec1 and s:
                    sec1.append(s)
            else:
                if s.startswith("# "):
                    continue
                if s.startswith("## "):
                    if sec1:
                        break
                    continue
                if s:
                    sec1.append(s)
        return sec1

    @classmethod
    def parseSection1Brief(
        cls, text: str, rfq_key: str = ""
    ) -> Optional[Dict[str, Any]]:
        """Hydrate a 5-field executive summary dict from analysis.md Section 1."""
        meta = cls.parseFrontmatter(text)
        sec_lines = cls._extractSection1Lines(text)
        records = cls.parseRecordsJsonl(text)
        headline = ""
        facts: List[str] = []
        quotes: List[str] = []
        rejected: List[str] = []
        open_q: List[str] = []

        for raw_s in sec_lines:
            clean = cls.sanitizeText(raw_s).strip()
            low = clean.lower()
            if "layer_a_epoch" in low or "prompt_sha12" in low:
                continue
            if "status headline:" in low:
                headline = clean.split(":", 1)[1].replace("**", "").strip()
                continue
            stripped = clean.lstrip("-* ").replace("**", "").strip()
            if not stripped:
                continue
            if not headline:
                headline = stripped[:240].strip()
            elif stripped not in facts:
                facts.append(stripped)

        for rec in records:
            if rec["kind"] == "QA":
                q_txt = cls.sanitizeText(
                    rec.get("question") or rec.get("summary")
                ).strip()
                if q_txt and q_txt not in open_q:
                    open_q.append(q_txt)
                continue
            line = cls._recordLine(rec)
            if not line:
                continue
            if rec["kind"] == "QUOTE" and line not in quotes:
                quotes.append(line)
            elif rec["kind"] == "FACT" and line not in facts:
                facts.append(line)

        if not headline and quotes:
            headline = quotes[0][:240]
        elif not headline and facts:
            headline = facts[0][:240]
        if not headline:
            return None

        key = cls.sanitizeText(rfq_key or meta.get("rfq_key")).strip()
        anchor = cls.sanitizeText(
            meta.get("through_message_id")
            or meta.get("last_analyzed_node_id")
            or ""
        ).strip()
        upd = (
            cls.sanitizeText(
                meta.get("updated_at") or meta.get("analyzed_at") or ""
            ).strip()
            or None
        )
        return {
            "rfq_key": key,
            "status_headline": headline,
            "confirmed_facts": facts[:6],
            "quoted_options": quotes[:6],
            "rejected_scope": rejected,
            "open_questions": open_q[:4],
            "through_message_id": anchor,
            "updated_at": upd,
            "incremental_hops": 0,
        }

    def formatLayerALines(
        self, rfq_key: str, max_items: int = 8
    ) -> List[str]:
        """Render backtick-free Layer-A QUOTE and FACT lines from analysis.md."""
        recs = self.readRecords(rfq_key, kinds=("QUOTE", "FACT"))
        if not recs:
            return []
        quotes: List[str] = []
        facts: List[str] = []
        for rec in recs:
            line = self._recordLine(rec)
            if not line:
                continue
            if rec["kind"] == "QUOTE" and line not in quotes:
                quotes.append(line)
            elif rec["kind"] == "FACT" and line not in facts:
                facts.append(line)
        if not quotes and not facts:
            return []

        cap = max(int(max_items), 1)
        out = ["\n### LAYER-A ATTESTED RECORDS (analysis.md):"]
        if quotes:
            out.append("* **Attested Quotes (QUOTE):**")
            out.extend(f"  - {q}" for q in quotes[:cap])
        if facts:
            out.append("* **Attested Facts (FACT):**")
            out.extend(f"  - {f_txt}" for f_txt in facts[:cap])
        return out

    def _collectStitchSections(
        self, rfq_key: str
    ) -> List[Tuple[str, str, str]]:
        """Read available dossier siblings in strict reader-priority order."""
        tx_p = self.paths.transcriptPath(rfq_key)
        leg_p = self.paths.threadPath(rfq_key)
        eff_tx = tx_p if tx_p.is_file() else leg_p
        tx_name = "transcript.md" if tx_p.is_file() else "thread.md"

        candidates: Tuple[Tuple[str, str, Path], ...] = (
            ("context.md", "Context", self.paths.contextPath(rfq_key)),
            (
                "summary.md",
                "5-Minute Executive Summary",
                self.paths.summaryPath(rfq_key),
            ),
            (
                "details.md",
                "Baseline Reconciliation Details",
                self.paths.detailsPath(rfq_key),
            ),
            (
                "analysis.md",
                "Forensic Layer-A Analysis",
                self.paths.analysisPath(rfq_key),
            ),
            (
                tx_name,
                "Chronological Multi-Channel Transcript",
                eff_tx,
            ),
        )
        sections: List[Tuple[str, str, str]] = []
        has_ana = self.paths.analysisPath(rfq_key).is_file()
        deferred_ana: Optional[str] = None
        for name, title, file_p in candidates:
            if not file_p.is_file():
                if name == "analysis.md" and deferred_ana:
                    sections.append((name, title, deferred_ana))
                continue
            raw = file_p.read_text(encoding="utf-8", errors="replace").strip()
            if not raw:
                continue
            if name == "summary.md" and self.isLegacyLayerA(raw):
                if not has_ana:
                    deferred_ana = self.sanitizeText(raw)
                continue
            sections.append((name, title, self.sanitizeText(raw)))
        return sections

    def stitchDossier(
        self, rfq_key: str, promote_legacy: bool = True
    ) -> Dict[str, Any]:
        """Stitch regular-file conversation.md in reader-priority order."""
        t0 = time.perf_counter()
        promo = (
            self.promoteLegacy(rfq_key)
            if promote_legacy
            else {"promoted": False, "action": "skipped"}
        )
        conv_p = self.paths.conversationPath(rfq_key)
        sections = self._collectStitchSections(rfq_key)
        if not sections:
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
            return {
                "rfq_key": rfq_key,
                "stitched": False,
                "conversation_path": conv_p,
                "included": [],
                "byte_count": 0,
                "elapsed_ms": elapsed_ms,
                "promoted_legacy": bool(promo["promoted"]),
                "legacy_action": promo["action"],
            }

        included = [name for name, _title, _body in sections]
        clean_key = self.sanitizeText(rfq_key).strip()
        clean_proj = self.sanitizeText(self.paths.domain_project).strip()
        chunks: List[str] = [
            f"# Conversation Dossier: {clean_key}\n\n"
            f"* **Project:** {clean_proj}\n"
            f"* **Reader-Priority Order:** {', '.join(included)}"
        ]
        for name, title, body in sections:
            chunks.append(
                f"## Dossier Section: {title} ({name})\n\n{body}"
            )
        assembled = self.sanitizeText("\n\n---\n\n".join(chunks)).rstrip() + "\n"

        conv_p.parent.mkdir(parents=True, exist_ok=True)
        if conv_p.is_symlink():
            conv_p.unlink()
        message.SidecarWriter.writeAtomicSha256(conv_p, assembled)
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        return {
            "rfq_key": rfq_key,
            "stitched": True,
            "conversation_path": conv_p,
            "included": included,
            "byte_count": len(assembled.encode("utf-8")),
            "elapsed_ms": elapsed_ms,
            "promoted_legacy": bool(promo["promoted"]),
            "legacy_action": promo["action"],
        }

    def stitchCampaign(
        self,
        rfq_keys: Optional[Sequence[str]] = None,
        promote_legacy: bool = True,
    ) -> Dict[str, Any]:
        """Stitch conversation.md across discovered or specified threads."""
        t0 = time.perf_counter()
        if rfq_keys is not None:
            keys = [str(k).strip() for k in rfq_keys if str(k).strip()]
        else:
            vt_dir = self.paths.vendorThreadsDir
            keys = (
                [
                    d.name
                    for d in sorted(vt_dir.iterdir(), key=lambda p: p.name)
                    if d.is_dir() and not d.name.startswith((".", "_"))
                ]
                if vt_dir.is_dir()
                else []
            )
        receipts: List[Dict[str, Any]] = []
        promoted_cnt = 0
        stitched_cnt = 0
        for key in keys:
            res = self.stitchDossier(key, promote_legacy=promote_legacy)
            receipts.append(res)
            if res["promoted_legacy"]:
                promoted_cnt += 1
            if res["stitched"]:
                stitched_cnt += 1
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        return {
            "scanned_count": len(keys),
            "stitched_count": stitched_cnt,
            "promoted_count": promoted_cnt,
            "elapsed_ms": elapsed_ms,
            "receipts": receipts,
        }
