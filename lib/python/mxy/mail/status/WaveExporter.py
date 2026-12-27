"""Watermark-gated RFQ corpus wave packer and kind='corpus' SPRINT exporter."""

import argparse
import json
from pathlib import Path
import re
import sys
from typing import (
    Any, Callable, Dict, List, Mapping, Optional, Sequence, Set, TextIO, Tuple
)

_COMMON_LIB = Path(__file__).resolve().parents[6] / "core" / "lib" / "python"
if _COMMON_LIB.is_dir() and str(_COMMON_LIB) not in sys.path:
    sys.path.insert(0, str(_COMMON_LIB))

from mxy.core import log  # ProgressColumn, ProgressTable  # noqa: E402
from mxy.core import workspace  # PromptLoader  # noqa: E402
from mxy.mail import core  # Paths, ProjectConfig, StateStore  # noqa: E402
from mxy.mail import message  # SidecarWriter  # noqa: E402

from .DossierStitcher import DossierStitcher  # noqa: E402


class WaveExporter:
    """Packs stale RFQ transcripts into <=180KB waves and corpus SPRINT specs."""

    CLI_SUBCOMMANDS: Tuple[str, ...] = ("export-corpus",)
    CLI_VALUE_FLAGS: Tuple[str, ...] = (
        "--output",
        "--out",
        "--max-wave-bytes",
        "--max-wave-items",
        "--max-waves",
        "--gear",
    )
    DEFAULT_MAX_WAVE_BYTES: int = 180 * 1024
    DEFAULT_MAX_WAVE_ITEMS: int = 4
    DEFAULT_MAX_WAVES: int = 16
    ALLOWED_GEARS: Tuple[str, ...] = ("HIGH", "MED", "LOW")
    MANIFEST_FILENAME: str = "pending_corpus_sprint.json"
    WAVES_DIRNAME: str = "corpus_waves"

    def __init__(
        self,
        paths: core.Paths,
        store: Optional[core.StateStore] = None,
        config: Optional[core.ProjectConfig] = None,
        stream: Optional[TextIO] = None,
        clock: Optional[Callable[[], float]] = None,
        quiet: bool = False,
    ) -> None:
        """Bind workspace paths, store, config, stitcher, and progress seams."""
        self.paths = paths
        self.config = (
            config
            or getattr(store, "config", None)
            or core.ProjectConfig.load(
                paths.configPath, domain_project=paths.domain_project
            )
        )
        self.store = store
        self.stitcher = DossierStitcher(paths, config=self.config)
        self._stream = stream
        self._clock = clock
        self.quiet = bool(quiet)

    def outputPath(self) -> Path:
        """Return canonical domain path for pending_corpus_sprint.json."""
        return self.paths.activeStateDir / self.MANIFEST_FILENAME

    def wavesDir(self) -> Path:
        """Return canonical domain directory for packed transcript waves."""
        return self.paths.activeStateDir / self.WAVES_DIRNAME

    @classmethod
    def _validateGear(cls, raw_gear: str) -> str:
        """Normalize and validate batch thinking gear token."""
        clean = str(raw_gear or "MED").strip().upper()
        if clean not in cls.ALLOWED_GEARS:
            allowed = ", ".join(cls.ALLOWED_GEARS)
            raise ValueError(
                f"Invalid corpus gear {raw_gear!r}; expected one of {allowed}."
            )
        return clean

    @staticmethod
    def _sprintId(project_slug: str) -> str:
        """Build a valid <=16-character RFC 8259 SPRINT identifier."""
        clean = re.sub(r"[^A-Za-z0-9]+", "", str(project_slug or "RFQ")).upper()
        token = clean[:8] or "RFQ"
        return f"RFQ5F-{token}"[:16]

    @staticmethod
    def _formatWaveHeader(project_slug: str, wave_num: int, count: int) -> str:
        """Render deterministic backtick-free header for one wave pack."""
        clean_proj = DossierStitcher.sanitizeText(project_slug).strip()
        return (
            f"# RFQ Corpus Synthesis Wave {wave_num:02d} ({clean_proj})\n\n"
            f"* **Counterparty Count:** {count}\n"
            "* **Synthesis Contract:** Layer-A writes analysis.md with 9-Kind "
            "RECORDS_JSONL; Layer-B writes 5-minute summary.md and details.md "
            "with zero inline backticks.\n"
        )

    @staticmethod
    def _formatWaveEntry(item: Mapping[str, Any]) -> str:
        """Render one counterparty transcript section inside a wave pack."""
        key = DossierStitcher.sanitizeText(item.get("rfq_key")).strip()
        vendor = DossierStitcher.sanitizeText(item.get("vendor_name")).strip()
        sub_id = DossierStitcher.sanitizeText(
            item.get("last_substantive_node_id")
        ).strip()
        ana_id = (
            DossierStitcher.sanitizeText(
                item.get("last_analyzed_node_id")
            ).strip()
            or "NONE"
        )
        tx_rel = DossierStitcher.sanitizeText(
            item.get("transcript_rel")
        ).strip()
        body = DossierStitcher.sanitizeText(
            item.get("transcript_text")
        ).strip()
        return (
            f"\n---\n\n## Counterparty Thread: {key} ({vendor})\n\n"
            f"* **Transcript Path:** {tx_rel}\n"
            f"* **Target Watermark (last_substantive_node_id):** {sub_id}\n"
            f"* **Prior Analyzed Watermark (last_analyzed_node_id):** {ana_id}\n\n"
            f"{body}\n"
        )

    def selectCandidates(
        self,
        records: Sequence[dict],
        state: Optional[Mapping[str, Any]] = None,
        promote_legacy: bool = True,
        dry_run: bool = False,
    ) -> List[Dict[str, Any]]:
        """Select threads whose substantive watermark exceeds analyzed node."""
        threads_map = (
            (state.get("threads") or {}) if isinstance(state, Mapping) else {}
        )
        prog = log.ProgressTable(
            title="Scanning RFQ corpus candidates",
            total=len(records),
            columns=[
                log.ProgressColumn("key", label="Counterparty", width=34),
                log.ProgressColumn("verdict", label="Verdict", width=14),
            ],
            stream=self._stream,
            quiet=self.quiet,
            clock=self._clock,
            eager_header=True,
        )
        selected: List[Dict[str, Any]] = []
        seen: Set[str] = set()
        for rec in records:
            key = str(rec.get("key") or "").strip()
            if not key or key in seen:
                prog.step(key=key or "(blank)", verdict="duplicate")
                continue
            seen.add(key)
            if promote_legacy and not dry_run:
                self.stitcher.promoteLegacy(key)
            tx_p = self.paths.transcriptPath(key)
            if not tx_p.is_file():
                prog.step(key=key, verdict="no_transcript")
                continue
            t_st = threads_map.get(key)
            fresh = self.stitcher.inspectFreshness(
                key, t_state=t_st if isinstance(t_st, Mapping) else None
            )
            if not fresh["needs_synthesis"]:
                prog.step(key=key, verdict="fresh")
                continue
            tx_txt = tx_p.read_text(encoding="utf-8", errors="replace")
            entry_item: Dict[str, Any] = {
                "rfq_key": key,
                "vendor_name": str(rec.get("vendor_name") or key),
                "rfq_id": str(rec.get("rfq_id") or ""),
                "last_substantive_node_id": fresh["last_substantive_node_id"],
                "last_analyzed_node_id": fresh["last_analyzed_node_id"],
                "substantive_rank": fresh["substantive_rank"],
                "analyzed_rank": fresh["analyzed_rank"],
                "transcript_path": tx_p,
                "transcript_rel": self.paths.formatRel(tx_p),
                "analysis_rel": self.paths.formatRel(self.paths.analysisPath(key)),
                "summary_rel": self.paths.formatRel(self.paths.summaryPath(key)),
                "details_rel": self.paths.formatRel(self.paths.detailsPath(key)),
                "transcript_text": tx_txt,
            }
            entry_md = self._formatWaveEntry(entry_item)
            entry_item["entry_markdown"] = entry_md
            entry_item["entry_bytes"] = len(entry_md.encode("utf-8"))
            selected.append(entry_item)
            prog.step(key=key, verdict="queued")
        return selected

    def packWaves(
        self,
        candidates: Sequence[Mapping[str, Any]],
        max_wave_bytes: int = DEFAULT_MAX_WAVE_BYTES,
        max_wave_items: int = DEFAULT_MAX_WAVE_ITEMS,
        max_waves: int = DEFAULT_MAX_WAVES,
    ) -> List[Dict[str, Any]]:
        """Pack candidate threads into deterministic <=180KB wave bundles."""
        byte_cap = max(int(max_wave_bytes), 4096)
        item_cap = max(int(max_wave_items), 1)
        wave_cap = min(max(int(max_waves), 1), 16)
        slug = self.config.project_slug or self.paths.domain_project
        prog = log.ProgressTable(
            title="Packing RFQ corpus waves",
            total=len(candidates),
            columns=[
                log.ProgressColumn("key", label="Counterparty", width=34),
                log.ProgressColumn("wave", label="Wave", width=6),
                log.ProgressColumn("kb", label="KB", width=6, align="right"),
            ],
            stream=self._stream,
            quiet=self.quiet,
            clock=self._clock,
            eager_header=True,
        )
        raw_groups: List[List[Dict[str, Any]]] = []
        cur_group: List[Dict[str, Any]] = []
        cur_bytes = 0
        hdr_allow = len(self._formatWaveHeader(slug, 99, item_cap).encode("utf-8"))
        for cand in candidates:
            item = dict(cand)
            e_md = str(item.get("entry_markdown") or self._formatWaveEntry(item))
            e_bytes = int(item.get("entry_bytes") or len(e_md.encode("utf-8")))
            item["entry_markdown"], item["entry_bytes"] = e_md, e_bytes
            projected = (cur_bytes + e_bytes) if cur_group else (hdr_allow + e_bytes)
            if cur_group and (projected > byte_cap or len(cur_group) >= item_cap):
                raw_groups.append(cur_group)
                if len(raw_groups) >= wave_cap:
                    cur_group = []
                    break
                cur_group, cur_bytes = [], 0
            cur_group.append(item)
            cur_bytes = (cur_bytes + e_bytes) if len(cur_group) > 1 else (hdr_allow + e_bytes)
            prog.step(
                key=str(item.get("rfq_key") or ""),
                wave=f"w{len(raw_groups) + 1:02d}",
                kb=f"{e_bytes / 1024.0:.1f}",
            )
        if cur_group and len(raw_groups) < wave_cap:
            raw_groups.append(cur_group)
        waves: List[Dict[str, Any]] = []
        w_dir = self.wavesDir()
        for idx, grp in enumerate(raw_groups, 1):
            pack_p = w_dir / f"wave_{idx:02d}.md"
            content = self._formatWaveHeader(slug, idx, len(grp)) + "".join(
                it["entry_markdown"] for it in grp
            )
            b_cnt = len(content.encode("utf-8"))
            waves.append({
                "wave_index": idx, "wave_id": f"w{idx:02d}", "wave_path": pack_p,
                "wave_rel": self.paths.formatRel(pack_p), "items": grp,
                "rfq_keys": [it["rfq_key"] for it in grp], "byte_count": b_cnt,
                "oversized_single": len(grp) == 1 and b_cnt > byte_cap, "content": content,
            })
        return waves

    def writeWavePacks(
        self,
        waves: Sequence[Mapping[str, Any]],
        waves_dir: Optional[Path] = None,
    ) -> List[Path]:
        """Atomically persist packed Markdown wave bundles with SHA-256 check."""
        target_dir = (waves_dir or self.wavesDir()).resolve()
        target_dir.mkdir(parents=True, exist_ok=True)
        for stale_p in sorted(target_dir.glob("wave_*.md")):
            if stale_p.is_file():
                stale_p.unlink()
        written: List[Path] = []
        for wave in waves:
            idx = int(wave["wave_index"])
            out_p = target_dir / f"wave_{idx:02d}.md"
            message.SidecarWriter.writeAtomicSha256(
                out_p, str(wave["content"])
            )
            written.append(out_p)
        return written

    def _resolveContextFiles(
        self, waves: Sequence[Mapping[str, Any]]
    ) -> List[str]:
        """Collect workspace-relative governance and wave files for SPRINT."""
        candidates = [
            self.paths.projects_root / "AGENTS.md",
            (
                self.paths.projects_root
                / "config"
                / "prompts"
                / "profiles"
                / "gemini_web.md"
            ),
            self.paths.rfq_project_root / "docs" / "AGENTS.md",
            self.paths.configPath,
        ]
        if self.paths.manifestPath is not None:
            candidates.append(self.paths.manifestPath)
        rel_list: List[str] = []
        for cand in candidates:
            if cand.is_file():
                rel = self.paths.formatRel(cand)
                if rel not in rel_list:
                    rel_list.append(rel)
        for wave in waves:
            w_rel = str(wave.get("wave_rel") or "").strip()
            if w_rel and w_rel not in rel_list:
                rel_list.append(w_rel)
        return rel_list

    @staticmethod
    def _buildWaveBatches(
        wave: Mapping[str, Any], gear: str, projects_root: Optional[Path] = None
    ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        """Construct Layer-A and Layer-B corpus BatchSpec dicts via PromptLoader."""
        idx = int(wave["wave_index"])
        w_id = str(wave["wave_id"])
        w_rel = DossierStitcher.sanitizeText(wave["wave_rel"]).strip()
        items = list(wave.get("items") or ())
        keys_s = ", ".join(f"{it['rfq_key']}->{it['last_substantive_node_id']}" for it in items)
        ana_files = [str(it["analysis_rel"]) for it in items]
        b_files = [p for it in items for p in (str(it["summary_rel"]), str(it["details_rel"]))]
        target_dir = str(Path(ana_files[0]).parent.as_posix()) if ana_files else "{thread_dir}"
        loader = workspace.PromptLoader(projects_root=projects_root) if projects_root else None
        raw_tpl = (loader.readPromptTemplate("corpus_wave_combined") if loader else "") or (
            workspace.PromptLoader().readPromptTemplate("corpus_wave_combined")
        )
        base_vars = {
            "SOURCE_NOTE": f"from '{w_rel}'", "TARGET_LABEL": f"({keys_s})",
            "TARGET_DIR": target_dir, "VERSION": "1", "EXTRA_INDEX_NOTE": "",
        }
        raw_a = workspace.PromptLoader.hydrateTemplate(raw_tpl, {
            **base_vars, "MASTER_PROMPT_LABEL": "RFQ Layer-A",
            "SECTION_NOTE": "rfq_key + last_analyzed_node_id frontmatter, ",
        })
        raw_b = workspace.PromptLoader.hydrateTemplate(raw_tpl, {
            **base_vars, "MASTER_PROMPT_LABEL": "RFQ Layer-B",
            "SECTION_NOTE": "through_message_id frontmatter, ",
        })
        prompt_a = " ".join(raw_a.split()).replace("\x60", "").replace('"', "'")[:800]
        prompt_b = " ".join(raw_b.split()).replace("\x60", "").replace('"', "'")[:800]
        batch_a = {
            "id": f"{w_id}-layer-a"[:24],
            "title": f"Wave {idx:02d} Layer-A forensic analysis.md ({len(items)} thread(s))",
            "gear": gear, "run_tests": False, "post_batch_hook": "corpus_layer_a",
            "expected_files": ana_files, "prompt": prompt_a,
        }
        batch_b = {
            "id": f"{w_id}-layer-b"[:24],
            "title": f"Wave {idx:02d} Layer-B summary.md and details.md ({len(items)} thread(s))",
            "gear": gear, "run_tests": False, "post_batch_hook": "corpus_layer_b",
            "expected_files": b_files, "prompt": prompt_b,
        }
        return batch_a, batch_b

    def buildSprintSpec(
        self, waves: Sequence[Mapping[str, Any]], gear: str = "MED"
    ) -> Dict[str, Any]:
        """Build pre-seeded kind='corpus' SPRINT manifest across packed waves."""
        if not waves:
            raise ValueError("Cannot build corpus SPRINT spec with 0 waves.")
        eff_gear = self._validateGear(gear)
        slug = self.config.project_slug or self.paths.domain_project
        batches: List[Dict[str, Any]] = []
        for wave in waves:
            b_a, b_b = self._buildWaveBatches(
                wave, eff_gear, projects_root=self.paths.projects_root
            )
            batches.append(b_a)
            batches.append(b_b)

        total_threads = sum(len(w.get("items") or ()) for w in waves)
        return {
            "sprint_id": self._sprintId(slug),
            "title": (
                f"Synthesize {slug} 5-file RFQ dossiers "
                f"({total_threads} thread(s) across {len(waves)} wave(s))"
            ),
            "kind": "corpus",
            "autonomy_mode": "yolo",
            "data_only": True,
            "max_discovery_turns": 0,
            "post_batch_hook": "corpus_layer_a",
            "target_projects": [slug],
            "context_files": self._resolveContextFiles(waves),
            "batches": batches,
            "manual_actions": [
                {
                    "title": (
                        f"Stitch 5-file conversation.md dossiers for {slug}"
                    ),
                    "command": f"make -C rfq stitch-{slug}",
                    "note": (
                        "Deterministic <50ms stitch of context, summary, "
                        "details, analysis, and transcript siblings."
                    ),
                }
            ],
        }

    def exportCorpus(
        self,
        records: Sequence[dict],
        state: Optional[Mapping[str, Any]] = None,
        output_path: Optional[Path] = None,
        max_wave_bytes: int = DEFAULT_MAX_WAVE_BYTES,
        max_wave_items: int = DEFAULT_MAX_WAVE_ITEMS,
        max_waves: int = DEFAULT_MAX_WAVES,
        gear: str = "MED",
        stitch_first: bool = True,
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        """Select stale transcripts, write <=180KB waves, and emit SPRINT JSON."""
        eff_gear = self._validateGear(gear)
        keys = [str(r.get("key") or "").strip() for r in records if r.get("key")]
        stitch_res = (
            self.stitcher.stitchCampaign(rfq_keys=keys, promote_legacy=True)
            if (stitch_first and not dry_run)
            else {
                "scanned_count": len(keys),
                "stitched_count": 0,
                "promoted_count": 0,
                "elapsed_ms": 0.0,
                "receipts": [],
            }
        )
        candidates = self.selectCandidates(
            records,
            state=state,
            promote_legacy=not dry_run,
            dry_run=dry_run,
        )
        waves = self.packWaves(
            candidates,
            max_wave_bytes=max_wave_bytes,
            max_wave_items=max_wave_items,
            max_waves=max_waves,
        )
        manifest_p = (output_path or self.outputPath()).resolve()
        if not waves:
            return {
                "status": "idle_all_threads_fresh",
                "candidate_count": 0,
                "packed_thread_count": 0,
                "wave_count": 0,
                "batch_count": 0,
                "wave_paths": [],
                "output_path": self.paths.vendorThreadsDir,
                "output_rel": self.paths.formatRel(self.paths.vendorThreadsDir),
                "sprint_spec": None,
                "stitch": stitch_res,
            }

        sprint_spec = self.buildSprintSpec(waves, gear=eff_gear)
        written_waves: List[Path] = []
        if not dry_run:
            written_waves = self.writeWavePacks(waves)
            serialized = (
                json.dumps(sprint_spec, indent=2, ensure_ascii=False) + "\n"
            )
            message.SidecarWriter.writeAtomicSha256(
                manifest_p, serialized
            )
        packed_cnt = sum(len(w["items"]) for w in waves)
        return {
            "status": "dry_run_ready" if dry_run else "exported",
            "candidate_count": len(candidates),
            "packed_thread_count": packed_cnt,
            "wave_count": len(waves),
            "batch_count": len(sprint_spec["batches"]),
            "wave_paths": written_waves,
            "output_path": manifest_p,
            "output_rel": self.paths.formatRel(manifest_p),
            "sprint_spec": sprint_spec,
            "stitch": stitch_res,
        }

    @classmethod
    def syncCliFlags(
        cls, base_subcommands: Sequence[str], value_flags: Set[str]
    ) -> Tuple[str, ...]:
        """Register export-corpus subcommand and value flags onto CliParser."""
        merged = list(base_subcommands)
        for cmd in cls.CLI_SUBCOMMANDS:
            if cmd not in merged:
                merged.append(cmd)
        value_flags.update(cls.CLI_VALUE_FLAGS)
        return tuple(merged)

    @classmethod
    def registerCli(
        cls,
        subparsers: Any,
        shared_factory: Callable[[], argparse.ArgumentParser],
        fmt_cls: Any,
        sub_epilog: Optional[str] = None,
    ) -> None:
        """Attach export-corpus subparser onto the main RFQ CLI parser."""
        sup = argparse.SUPPRESS
        p_exp = subparsers.add_parser(
            "export-corpus",
            parents=[shared_factory()],
            formatter_class=fmt_cls,
            epilog=sub_epilog,
            help="Stitch 5-file dossiers and export <=180KB corpus SPRINT waves",
        )
        p_exp.add_argument("--stitch-only", dest="stitch_only", action="store_true", default=sup, help="Promote legacy Layer-A files and stitch conversation.md only")
        p_exp.add_argument("--dry-run", action="store_true", default=sup, help="Preview stale candidate threads and waves without writing")
        p_exp.add_argument("--output", "--out", dest="corpus_out", type=str, default=sup, help="Explicit output path for pending_corpus_sprint.json")
        p_exp.add_argument("--max-wave-bytes", dest="max_wave_bytes", type=int, default=sup, help="Maximum UTF-8 bytes per packed transcript wave (184320)")
        p_exp.add_argument("--max-wave-items", dest="max_wave_items", type=int, default=sup, help="Maximum counterparty threads per wave batch (default: 4)")
        p_exp.add_argument("--max-waves", dest="max_waves", type=int, default=sup, help="Maximum waves per corpus SPRINT manifest (1..16)")
        p_exp.add_argument("--gear", dest="corpus_gear", type=str, default=sup, help="Batch thinking gear for corpus waves (HIGH, MED, or LOW)")

    @classmethod
    def dispatchCli(
        cls,
        args: argparse.Namespace,
        paths: core.Paths,
        cfg: core.ProjectConfig,
        store: core.StateStore,
        records: Sequence[dict],
        state: Mapping[str, Any],
    ) -> Dict[str, Any]:
        """Execute export-corpus or --stitch-only CLI flow and print receipt."""
        exporter = cls(paths, store=store, config=cfg)
        keys = [str(r.get("key") or "").strip() for r in records if r.get("key")]
        if bool(getattr(args, "stitch_only", False)):
            stitch_res = exporter.stitcher.stitchCampaign(
                rfq_keys=keys, promote_legacy=True
            )
            rel_vt = paths.formatRel(paths.vendorThreadsDir)
            print(
                "Stitched RFQ 5-file dossiers "
                f"(scanned={stitch_res['scanned_count']}, "
                f"stitched={stitch_res['stitched_count']}, "
                f"promoted={stitch_res['promoted_count']}, "
                f"elapsed_ms={stitch_res['elapsed_ms']})"
            )
            print(f"  Output: {rel_vt}")
            return dict(stitch_res, output_rel=rel_vt)

        raw_out = getattr(args, "corpus_out", None)
        out_arg = Path(raw_out) if raw_out else None
        try:
            res = exporter.exportCorpus(
                records,
                state=state,
                output_path=out_arg,
                max_wave_bytes=int(
                    getattr(args, "max_wave_bytes", cls.DEFAULT_MAX_WAVE_BYTES)
                ),
                max_wave_items=int(
                    getattr(args, "max_wave_items", cls.DEFAULT_MAX_WAVE_ITEMS)
                ),
                max_waves=int(
                    getattr(args, "max_waves", cls.DEFAULT_MAX_WAVES)
                ),
                gear=str(getattr(args, "corpus_gear", "MED") or "MED"),
                stitch_first=True,
                dry_run=bool(getattr(args, "dry_run", False)),
            )
        except ValueError as val_err:
            print(f"ERROR: {val_err}", file=sys.stderr)
            sys.exit(2)

        print(
            "RFQ 5-file corpus synthesis export "
            f"(status={res['status']}, "
            f"candidates={res['candidate_count']}, "
            f"waves={res['wave_count']}, "
            f"batches={res['batch_count']})"
        )
        for w_path in res["wave_paths"]:
            print(f"  Wave  : {paths.formatRel(w_path)}")
        print(f"  Output: {res['output_rel']}")
        return res
