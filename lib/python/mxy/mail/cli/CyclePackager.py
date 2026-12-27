"""One-command Gemini RFQ cycle packager and cockpit/prep-cycle CLI router."""

"""One-command Gemini RFQ cycle packager and cockpit/prep-cycle CLI router."""

import argparse
import datetime
import imaplib
import json
import os
from pathlib import Path
import re
import ssl
import sys
import time
from typing import (
    Any, Callable, ClassVar, Dict, List, Mapping, Optional, Sequence, Set, Tuple,
)

_COMMON_LIB = Path(__file__).resolve().parents[6] / "core" / "lib" / "python"
if _COMMON_LIB.is_dir() and str(_COMMON_LIB) not in sys.path:
    sys.path.insert(0, str(_COMMON_LIB))

from mxy.core import workspace  # PromptLoader  # noqa: E402
from mxy.mail import core  # Paths, ProjectConfig, PromptCatalog, StateStore, VarianceResolver  # noqa: E402
from mxy.mail import message  # ImapIndexer, SidecarWriter, ThreadSyncer  # noqa: E402
from mxy.mail import status  # CockpitExporter, DossierStitcher, NextStepsCompiler  # noqa: E402


class CyclePackager:
    """Packages actionable RFQ prompts into HIGH-gear ATTACH specs."""

    SCHEMA_VERSION: ClassVar[str] = "1.0"
    CYCLE_FILENAME: ClassVar[str] = "pending_gemini_cycle.json"
    CLI_SUBCOMMANDS: ClassVar[Tuple[str, ...]] = ("cockpit", "prep-cycle")
    CLI_VALUE_FLAGS: ClassVar[Tuple[str, ...]] = (
        "--role", "--output", "--out", "--tier",
    )
    DEFAULT_TIER: ClassVar[str] = "standard"
    TIER_SPECS: ClassVar[Dict[str, Dict[str, str]]] = {
        "standard": {"tier": "standard", "model": "4 Neon", "gear": "HIGH"},
        "frontier": {"tier": "frontier", "model": "4 Carbon", "gear": "HIGH"},
    }
    ALIGNMENT_HEADING: ClassVar[str] = (
        "### V12 BOM LINE-ITEM & NEXT-STEPS ALIGNMENT SUMMARY"
    )
    _ALIGNMENT_SEC_RE: ClassVar[re.Pattern[str]] = re.compile(
        r"\n*### V12 BOM LINE-ITEM & NEXT-STEPS ALIGNMENT SUMMARY\n"
        r"[\s\S]*?(?=\n---\n|\n### |\n## |\Z)"
    )
    TEXT_SPEC_SUFFIXES: ClassVar[Tuple[str, ...]] = (
        ".json", ".md", ".txt", ".dot", ".csv", ".yaml", ".yml",
    )
    IMAP_HOST: ClassVar[str] = "imap.gmail.com"
    IMAP_PORT_SSL: ClassVar[int] = 993
    SOCKET_TIMEOUT_SEC: ClassVar[int] = 30
    _PDF_ALERT_RE: ClassVar[re.Pattern[str]] = re.compile(
        r"ATTACH\s+([^\s]+?\.pdf)\s+DIRECTLY", re.IGNORECASE
    )

    def __init__(
        self,
        paths: core.Paths,
        store: core.StateStore,
        config: Optional[core.ProjectConfig] = None,
        sync_runner: Optional[Callable[..., None]] = None,
    ) -> None:
        """Bind workspace paths, state store, project config, and sync seam."""
        self.paths = paths
        self.store = store
        self.config = config or core.ProjectConfig.load(
            paths.configPath, domain_project=paths.domain_project
        )
        self.sync_runner = sync_runner

    def outputPath(self) -> Path:
        """Return canonical domain output path for pending_gemini_cycle.json."""
        return self.paths.domain_rfq_dir / self.CYCLE_FILENAME

    def _collectScannedPdfs(
        self,
        records: Sequence[dict],
        state: Mapping[str, Any],
        actionable_keys: Sequence[str],
        prompt_text: str,
    ) -> List[str]:
        """Collect workspace-relative zero-text scanned PDF attachment paths."""
        threads_dict = (state or {}).get("threads") or {}
        active_set = set(actionable_keys)
        found: List[str] = []
        for rec in records:
            key = str(rec["key"])
            if key not in active_set:
                continue
            t_st = threads_dict.get(key) or {}
            for msg in (t_st.get("messages") or {}).values():
                for att in msg.get("attachments") or ():
                    if not att.get("zero_text_pdf"):
                        continue
                    fname = str(att.get("filename") or "").strip()
                    cand = (
                        Path(str(att["display_path"]))
                        if att.get("display_path")
                        else (self.paths.vendorThreadsDir / key / "attachments" / fname)
                    )
                    rel = self.paths.formatRel(cand) if (fname or cand.name) else ""
                    if rel and rel not in found:
                        found.append(rel)
        for match in self._PDF_ALERT_RE.finditer(prompt_text or ""):
            rel_m = self.paths.formatRel(Path(match.group(1).strip()))
            if rel_m and rel_m not in found:
                found.append(rel_m)
        return found

    def inspectPrompt(
        self, records: Sequence[dict], state: Mapping[str, Any]
    ) -> Dict[str, Any]:
        """Inspect dispatch state and PENDING_DRAFT_PROMPT.md for replies."""
        p_path = self.paths.pendingPromptPath
        exists = p_path.is_file() and p_path.stat().st_size > 0
        prompt_text = p_path.read_text(encoding="utf-8") if exists else ""
        state_dict = dict(state or {})
        threads_dict = state_dict.get("threads") or {}
        has_synced = bool(threads_dict) or bool(state_dict.get("last_sync"))
        actionable_keys: List[str] = []
        for rec in records:
            key = str(rec["key"])
            t_st = dict(threads_dict.get(key) or {})
            if core.StateStore.offlineStatus(state_dict, key, t_st) == "VENDOR_REPLIED_ACTION_NEEDED":
                actionable_keys.append(key)
        if not has_synced and exists:
            for rec in records:
                key = str(rec["key"])
                if key in prompt_text and key not in actionable_keys:
                    actionable_keys.append(key)
        has_replies = bool(actionable_keys)
        scanned = (
            self._collectScannedPdfs(records, state_dict, actionable_keys, prompt_text)
            if has_replies else []
        )
        return {
            "pending_prompt_path": self.paths.formatRel(p_path),
            "pending_prompt_exists": exists,
            "has_actionable_replies": has_replies,
            "ready_to_stage": bool(exists and has_replies),
            "actionable_count": len(actionable_keys),
            "actionable_keys": actionable_keys,
            "scanned_pdf_alerts": scanned,
        }

    def _appendFileRel(self, out: List[str], cand: Optional[Path]) -> None:
        """Append workspace-relative path of cand when file exists on disk."""
        if cand is not None and cand.is_file():
            rel = self.paths.formatRel(cand.resolve())
            if rel and rel not in out:
                out.append(rel)

    def resolveContext(
        self, scanned_pdfs: Sequence[str] = (), include_prompt: bool = True
    ) -> List[str]:
        """Resolve existing governance, finance, NEXT_STEPS, and RFQ state files."""
        out: List[str] = []
        root, d_dir = self.paths.projects_root, self.paths.domainDataDir
        for gov in ("AGENTS.md", "config/prompts/profiles/gemini_web.md", "mail/docs/AGENTS.md"):
            self._appendFileRel(out, root / gov)
        for rfq_p in (
            self.paths.configPath, self.paths.vendorsJsonPath,
            self.paths.quotesLedgerPath, self.paths.summariesPath,
            self.paths.contactsLedgerPath, self.paths.dashboardPath,
            self.paths.nextStepsMdPath, self.paths.manifestPath,
            d_dir / "finance" / "bom.json",
            d_dir / "finance" / "compute_options.json",
        ):
            self._appendFileRel(out, rfq_p)
        bom_rel = str(self.config.bom_source or "").strip()
        if bom_rel:
            cand = root / bom_rel
            self._appendFileRel(
                out, cand if cand.is_file() else (self.paths.configPath.parent / bom_rel)
            )
        for note in self.paths.manifestNotes():
            if note.get("exists") and note.get("auto_hydrate", True):
                self._appendFileRel(out, note.get("abs_path"))
        for spec in self.paths.manifestSpecs():
            abs_p = spec.get("abs_path")
            if isinstance(abs_p, Path) and abs_p.is_file() and abs_p.suffix.lower() in self.TEXT_SPEC_SUFFIXES:
                self._appendFileRel(out, abs_p)
        if include_prompt:
            self._appendFileRel(out, self.paths.pendingPromptPath)
        for pdf_rel in scanned_pdfs or ():
            self._appendFileRel(out, root / str(pdf_rel))
        return out

    @classmethod
    def resolveTierSpec(cls, tier: Optional[str] = None) -> Dict[str, str]:
        """Resolve validated tier routing dict ('standard' 4 Neon or 'frontier')."""
        raw = cls.DEFAULT_TIER if (tier is None or not str(tier).strip()) else str(tier)
        clean = raw.strip().lower()
        if clean not in cls.TIER_SPECS:
            allowed = ", ".join(cls.TIER_SPECS)
            raise ValueError(f"Unknown RFQ cycle tier {tier!r}; expected one of: {allowed}")
        return dict(cls.TIER_SPECS[clean])

    def _summarizeNextSteps(
        self,
        records: Sequence[dict],
        state: Mapping[str, Any],
        ledger: Mapping[str, Any],
        active_keys: Set[str],
        eff_now: float,
    ) -> List[str]:
        """Build compact NEXT_STEPS count and open-question summary bullets."""
        js_p, md_p = self.paths.nextStepsJsonPath, self.paths.nextStepsMdPath
        if js_p.is_file():
            ns_doc = json.loads(js_p.read_text(encoding="utf-8"))
        else:
            ns_doc = status.NextStepsCompiler(
                self.paths, store=self.store, config=self.config
            ).compileRollup(records, state=state, ledger=ledger, now_ts=eff_now)
        cnt = (ns_doc.get("counts") or {}) if isinstance(ns_doc, Mapping) else {}
        cats = (ns_doc.get("categories") or {}) if isinstance(ns_doc, Mapping) else {}
        src_lbl = self.paths.formatRel(md_p) if md_p.is_file() else "compiled offline"
        out = [
            f"* **Next-Steps Summary ({src_lbl}):** "
            f"ball_ours={cnt.get('BALL_IN_OUR_COURT', 0)}, "
            f"stalled_7d={cnt.get('VENDOR_STALLED_7D+', 0)}, "
            f"open_questions={cnt.get('UNANSWERED_QUESTIONS', 0)}, "
            f"variance_review={cnt.get('QUOTE_VARIANCE_REVIEW', 0)}, "
            f"stale_quotes_14d={cnt.get('stale_quotes_14d', 0)}"
        ]
        q_rows = list(cats.get("UNANSWERED_QUESTIONS") or ())
        ordered = [q for q in q_rows if q.get("rfq_key") in active_keys] + [
            q for q in q_rows if q.get("rfq_key") not in active_keys
        ]
        for q_it in ordered[:5]:
            own = "OURS" if q_it.get("owner") == "ours" else "VENDOR"
            out.append(f"* **Open Question [{own}] ({q_it.get('rfq_key')}):** {q_it.get('question')}")
        if not ordered and md_p.is_file():
            for ln in md_p.read_text(encoding="utf-8", errors="replace").splitlines():
                s = ln.strip()
                if ("**[OURS]" in s or "**[VENDOR]" in s) and len(out) < 6:
                    out.append(f"* **Next-Steps Item:** {s.lstrip('0123456789. ')}")
        return out

    def renderAlignmentBlock(
        self,
        records: Sequence[dict],
        state: Mapping[str, Any],
        ledger: Optional[Mapping[str, Any]] = None,
        now_ts: Optional[float] = None,
    ) -> str:
        """Render zero-backtick v12 BOM line-item, 12-SKU, and NEXT_STEPS block."""
        eff_now = float(now_ts if now_ts is not None else time.time())
        fin = core.VarianceResolver.loadFinance(self.paths, self.config)
        load_q = getattr(self.store, "loadQuotes", None) or getattr(self.store, "load_quotes_ledger")
        ld_obj = ledger if isinstance(ledger, Mapping) else load_q()
        q_dict = (ld_obj.get("quotes") or {}) if isinstance(ld_obj, Mapping) else {}
        lu = str(ld_obj.get("last_updated") or "") if isinstance(ld_obj, Mapping) else ""
        act_set = set(self.inspectPrompt(records, state)["actionable_keys"])
        scoped = [r for r in records if str(r.get("key")) in act_set] or [
            r for r in records if not core.StateStore.isOutreach(r)
        ][:8]
        bom_lbl = fin["bom_path"] or str(self.config.bom_source or "rfq_config")
        comp_sfx = f" ({fin['compute_options_path']})" if fin["compute_options_path"] else ""
        lines = [
            self.ALIGNMENT_HEADING,
            f"* **Finance & Compute Picklist:** BOM {bom_lbl} "
            f"({fin['bom_version']}, {len(fin['bom_items_by_id'])} line items) | "
            f"Compute Options: {fin['total_skus']} SKUs{comp_sfx}",
        ]
        for rec in scoped[:12]:
            key = str(rec["key"])
            al = core.VarianceResolver.alignThread(
                rec, q_dict.get(key), finance=fin, config=self.config, now_ts=eff_now, ledger_updated=lu
            )
            li_parts = [
                f"{li['bom_id']} {li['label']}"
                + (f" (\x24{float(li['baseline_usd']):,.0f} USD)" if isinstance(li.get("baseline_usd"), (int, float)) and not isinstance(li.get("baseline_usd"), bool) else "")
                for li in al["bom_line_items"][:4]
            ]
            bom_s = "; ".join(p.strip() for p in li_parts) or ", ".join(al["bom_item_ids"]) or "outreach"
            qa = al["quote_age_days"]
            q_s = f"quote {qa}d{' STALE_14D' if al['quote_stale'] else ''}" if qa is not None else "unquoted"
            v_nm = str(rec.get("vendor_name") or rec.get("name") or key)
            lines.append(
                f"* **Thread {key} ({v_nm}):** BOM [{bom_s}] | "
                f"SKUs: {al['compute_sku_coverage']['coverage_label']} | Quote: {q_s}"
            )
        lines.extend(self._summarizeNextSteps(records, state, ld_obj, act_set, eff_now))
        return status.DossierStitcher.sanitizeText("\n".join(lines))

    def enrichPrompt(
        self,
        records: Sequence[dict],
        state: Mapping[str, Any],
        ledger: Optional[Mapping[str, Any]] = None,
        now_ts: Optional[float] = None,
        dry_run: bool = False,
    ) -> str:
        """Idempotently inject v12 BOM and NEXT_STEPS block into draft prompt."""
        p_path = self.paths.pendingPromptPath
        if not p_path.is_file() or p_path.stat().st_size == 0:
            return ""
        raw_text = p_path.read_text(encoding="utf-8")
        block = self.renderAlignmentBlock(records, state, ledger=ledger, now_ts=now_ts)
        cleaned = self._ALIGNMENT_SEC_RE.sub("", raw_text).strip()
        if "\n---\n" in cleaned:
            head, tail = cleaned.split("\n---\n", 1)
            updated = f"{head.rstrip()}\n\n{block}\n---\n{tail.lstrip()}\n"
        else:
            updated = f"{cleaned}\n\n{block}\n"
        if not dry_run and updated != raw_text:
            message.SidecarWriter.writeAtomicSha256(p_path, updated)
        return block

    def buildAttachSpec(
        self,
        context_files: Sequence[str],
        inspection: Mapping[str, Any],
        tier: str = DEFAULT_TIER,
    ) -> Dict[str, Any]:
        """Build HIGH-gear Mode B ATTACH composer specification via PromptLoader."""
        t_spec = self.resolveTierSpec(tier)
        slug = self.config.project_slug
        pack_name = f"rfq_{re.sub(r'[^a-z0-9_]', '_', slug.lower())[:10]}_cycle"[:20]
        prompt_rel = str(
            inspection.get("pending_prompt_path")
            or self.paths.formatRel(self.paths.pendingPromptPath)
        )
        draft_rel = self.paths.formatRel(self.paths.draftOutputPath)
        cnt = int(inspection.get("actionable_count") or 0)
        pdfs = [str(p) for p in (inspection.get("scanned_pdf_alerts") or ()) if str(p).strip()]
        pdf_note = f" Scanned PDF alert(s): {', '.join(pdfs)}." if pdfs else ""
        raw_tpl = (
            workspace.PromptLoader(
                projects_root=self.paths.projects_root, prompts_dir=self.paths.promptsDir
            ).readPromptTemplate("rfq_draft_json_schema")
            or workspace.PromptLoader(
                prompts_dir=self.paths.repoPromptsDir
            ).readPromptTemplate("rfq_draft_json_schema")
        )
        sec_tpl = core.PromptCatalog.extractSection(raw_tpl, "Auto-Cycle Attach Prompt")
        prompt_str = workspace.PromptLoader.hydrateTemplate(
            sec_tpl,
            variables={
                "REPORT_TITLE": self.config.report_title,
                "PROJECT_SLUG": slug,
                "PENDING_PROMPT_REL": prompt_rel,
                "ACTIONABLE_SUMMARY": f"{cnt} actionable counterparty thread(s)",
                "SCANNED_PDF_NOTE": pdf_note,
                "DRAFT_REL_PATH": draft_rel,
            },
        ).replace("\x60", "")
        return {
            "target": "new", "gear": t_spec["gear"], "tier": t_spec["tier"],
            "model": t_spec["model"], "pack_name": pack_name,
            "files": list(context_files), "prompt": prompt_str,
        }

    def _postIngestMeta(self) -> Dict[str, Any]:
        """Build post-ingest CLI draft and cockpit command metadata dict."""
        slug = self.config.project_slug
        draft_rel = self.paths.formatRel(self.paths.draftOutputPath)
        cockpit_rel = self.paths.formatRel(
            self.paths.domain_rfq_dir / status.CockpitExporter.COCKPIT_FILENAME
        )
        return {
            "capture_channel": self.config.capture_channel,
            "draft_output_path": draft_rel,
            "draft_command": f"rfq {slug} draft {draft_rel}",
            "draft_overwrite_command": f"rfq {slug} draft {draft_rel} --overwrite",
            "cockpit_command": f"rfq {slug} cockpit",
            "cockpit_output_path": cockpit_rel,
        }

    def buildPayload(
        self,
        records: Sequence[dict],
        state: Mapping[str, Any],
        synced: bool = False,
        now_ts: Optional[float] = None,
        tier: str = DEFAULT_TIER,
    ) -> Dict[str, Any]:
        """Build complete pending_gemini_cycle.json payload dictionary."""
        t_spec = self.resolveTierSpec(tier)
        eff_now = float(now_ts if now_ts is not None else time.time())
        gen_str = datetime.datetime.fromtimestamp(eff_now).strftime("%Y-%m-%d %H:%M:%S")
        inspection = self.inspectPrompt(records, state)
        ctx_files = self.resolveContext(
            scanned_pdfs=inspection["scanned_pdf_alerts"],
            include_prompt=inspection["pending_prompt_exists"],
        )
        return {
            "schema_version": self.SCHEMA_VERSION,
            "project_slug": self.config.project_slug,
            "report_title": self.config.report_title,
            "generated_at": gen_str,
            "tier": t_spec["tier"],
            "model": t_spec["model"],
            "synced": bool(synced),
            "last_sync": str((state or {}).get("last_sync") or "Never"),
            **inspection,
            "context_files": ctx_files,
            "attach_spec": self.buildAttachSpec(ctx_files, inspection, tier=t_spec["tier"]),
            "post_ingest": self._postIngestMeta(),
        }

    def _runDefaultImapSync(
        self,
        records: List[dict],
        all_records: List[dict],
        state: dict,
        uid_cache: dict,
        ledger: dict,
        sync_opts: Mapping[str, Any],
    ) -> None:
        """Open Gmail IMAP session via mail_credentials.json or env fallback."""
        from mxy.core import mail as common_mail  # AccountConfig

        acct, app_pw = common_mail.AccountConfig.resolveForEmail(
            self.config.gmail_user
        )
        if not app_pw:
            raise RuntimeError(
                "IMAP password not found in mail_credentials.json or "
                "GMAIL_APP_PASSWORD for prep-cycle --sync."
            )
        host = acct.imap_host if acct is not None else self.IMAP_HOST
        port = acct.imap_port if acct is not None else self.IMAP_PORT_SSL
        imap: Optional[imaplib.IMAP4_SSL] = None
        try:
            imap = imaplib.IMAP4_SSL(
                host, port,
                ssl_context=ssl.create_default_context(),
                timeout=self.SOCKET_TIMEOUT_SEC,
            )
            imap.login(self.config.gmail_user, app_pw)
            message.ThreadSyncer(self.paths, self.store, config=self.config).syncThreads(
                imap, records, all_records, state, uid_cache, ledger,
                copy_clipboard=False,
                full_history=bool(sync_opts.get("full_history", False)),
                notes=sync_opts.get("notes"),
                reocr_pdfs=bool(sync_opts.get("reocr_pdfs", False)),
                newer_than_days=int(sync_opts.get("newer_than_days", 120)),
            )
        finally:
            if imap is not None:
                message.ImapIndexer.safeLogout(imap)

    def packageCycle(
        self,
        records: List[dict],
        all_records: List[dict],
        state: dict,
        uid_cache: dict,
        ledger: dict,
        run_sync: bool = False,
        output_path: Optional[Path] = None,
        sync_opts: Optional[Mapping[str, Any]] = None,
        now_ts: Optional[float] = None,
        tier: str = DEFAULT_TIER,
        dry_run: bool = False,
    ) -> Tuple[Path, Dict[str, Any]]:
        """Optionally sync, enrich PENDING_DRAFT_PROMPT.md, and write cycle JSON."""
        t_spec = self.resolveTierSpec(tier)
        opts = dict(sync_opts or {})
        if run_sync and not dry_run:
            if self.sync_runner is not None:
                self.sync_runner(records, all_records, state, uid_cache, ledger, opts)
            else:
                self._runDefaultImapSync(records, all_records, state, uid_cache, ledger, opts)
        self.enrichPrompt(
            all_records or records, state, ledger=ledger, now_ts=now_ts, dry_run=dry_run
        )
        payload = self.buildPayload(
            records, state, synced=bool(run_sync and not dry_run),
            now_ts=now_ts, tier=t_spec["tier"],
        )
        target = Path(output_path).resolve() if output_path else self.outputPath()
        core.StateStore.saveJsonAtomic(target, payload)
        return target, payload

    @classmethod
    def syncCliFlags(
        cls, base_subcommands: Sequence[str], value_flags: Set[str]
    ) -> Tuple[str, ...]:
        """Register cockpit and prep-cycle subcommands and value flags."""
        value_flags.update(cls.CLI_VALUE_FLAGS)
        return tuple(dict.fromkeys([*base_subcommands, *cls.CLI_SUBCOMMANDS]))

    @classmethod
    def registerCli(
        cls,
        parser: argparse.ArgumentParser,
        subparsers: Any,
        shared_factory: Callable[[], argparse.ArgumentParser],
        fmt_cls: Any,
        sub_epilog: Optional[str] = None,
    ) -> None:
        """Attach cockpit and prep-cycle subparsers to main RFQ CLI parser."""
        parser.set_defaults(
            role="root", cockpit_out=None, cycle_out=None,
            sync_first=False, tier=cls.DEFAULT_TIER,
        )
        p_cockpit = subparsers.add_parser(
            "cockpit", parents=[shared_factory()], formatter_class=fmt_cls,
            epilog=sub_epilog,
            help="Export Gate-1 viability cockpit_summary.json with role OPSEC projection",
        )
        p_cockpit.add_argument(
            "--role", type=str, default=argparse.SUPPRESS,
            help="Projection role: root, family, or advisor (default: root)",
        )
        p_cockpit.add_argument(
            "--output", "--out", dest="cockpit_out", type=str, default=argparse.SUPPRESS,
            help="Explicit output file path for cockpit_summary.json",
        )
        cls._addPrepSubparser(subparsers, shared_factory, fmt_cls, sub_epilog)

    @staticmethod
    def _addPrepSubparser(
        subparsers: Any,
        shared_factory: Callable[[], argparse.ArgumentParser],
        fmt_cls: Any,
        sub_epilog: Optional[str],
    ) -> None:
        """Register prep-cycle subcommand flags onto subparsers."""
        sup = argparse.SUPPRESS
        p_prep = subparsers.add_parser(
            "prep-cycle", parents=[shared_factory()], formatter_class=fmt_cls,
            epilog=sub_epilog,
            help="Optionally sync and write pending_gemini_cycle.json HIGH-gear ATTACH spec",
        )
        p_prep.add_argument(
            "--sync", dest="sync_first", action="store_true", default=sup,
            help="Run 4-pass Gmail IMAP sync before inspecting prompt",
        )
        p_prep.add_argument(
            "--tier", type=str, default=sup,
            help="Gemini routing tier: standard (4 Neon HIGH) or frontier (4 Carbon HIGH)",
        )
        p_prep.add_argument(
            "--output", "--out", dest="cycle_out", type=str, default=sup,
            help="Explicit output file path for pending_gemini_cycle.json",
        )
        p_prep.add_argument("--full-history", action="store_true", default=sup)
        p_prep.add_argument("--reocr-pdfs", action="store_true", default=sup)
        p_prep.add_argument("--newer-than-days", type=int, default=sup)
        p_prep.add_argument("--notes", type=str, default=sup)

    @staticmethod
    def _dispatchCockpitCli(
        args: argparse.Namespace,
        paths: core.Paths,
        cfg: core.ProjectConfig,
        store: core.StateStore,
        records: List[dict],
        state: dict,
        ledger: dict,
        stalled_days: int,
    ) -> Path:
        """Execute cockpit export CLI subcommand and print receipt."""
        exporter = status.CockpitExporter(paths, store, config=cfg)
        raw_out = getattr(args, "cockpit_out", None)
        try:
            out_path, payload = exporter.exportCockpit(
                records, state, ledger,
                role=str(getattr(args, "role", "root") or "root"),
                output_path=Path(raw_out) if raw_out else None,
                stalled_days=stalled_days,
            )
        except ValueError as role_err:
            print(f"ERROR: {role_err}", file=sys.stderr)
            sys.exit(2)
        print(
            f"Exported Gate-1 cockpit (role={payload['role']}, "
            f"packages={len(payload['packages'])}, actions={len(payload['next_actions'])})"
        )
        print(f"  Output: {paths.formatRel(out_path)}")
        return out_path

    @classmethod
    def dispatchCli(
        cls,
        args: argparse.Namespace,
        paths: core.Paths,
        cfg: core.ProjectConfig,
        store: core.StateStore,
        records: List[dict],
        all_records: List[dict],
        state: dict,
        uid_cache: dict,
        ledger: dict,
        sync_runner: Optional[Callable[..., None]] = None,
    ) -> Path:
        """Execute cockpit or prep-cycle CLI subcommand and print receipt."""
        stalled_days = max(int(getattr(args, "stalled", 5)), 1)
        if args.subcommand == "cockpit":
            return cls._dispatchCockpitCli(
                args, paths, cfg, store, records, state, ledger, stalled_days
            )
        packager = cls(paths, store, config=cfg, sync_runner=sync_runner)
        raw_cycle = getattr(args, "cycle_out", None)
        sync_opts = {
            "full_history": bool(getattr(args, "full_history", False)),
            "reocr_pdfs": bool(getattr(args, "reocr_pdfs", False)),
            "newer_than_days": int(getattr(args, "newer_than_days", 120)),
            "notes": getattr(args, "notes", None),
        }
        tier_arg = str(getattr(args, "tier", cls.DEFAULT_TIER) or cls.DEFAULT_TIER)
        try:
            out_path, payload = packager.packageCycle(
                records, all_records, state, uid_cache, ledger,
                run_sync=bool(getattr(args, "sync_first", False)),
                output_path=Path(raw_cycle) if raw_cycle else None,
                sync_opts=sync_opts, tier=tier_arg,
            )
        except (RuntimeError, ValueError) as prep_err:
            print(f"ERROR: {prep_err}", file=sys.stderr)
            sys.exit(2)
        print(
            "Prepared Gemini RFQ cycle "
            f"(tier={payload['tier']}, model={payload['model']}, "
            f"actionable={payload['actionable_count']}, ready={payload['ready_to_stage']})"
        )
        print(f"  Output: {paths.formatRel(out_path)}")
        return out_path

    default_output_path = outputPath
    inspect_pending_prompt = inspectPrompt
    resolve_context_files = resolveContext
    resolve_tier_spec = resolveTierSpec
    render_alignment_block = renderAlignmentBlock
    enrich_prompt = enrichPrompt
    build_attach_spec = buildAttachSpec
    build_cycle_payload = buildPayload
    package_cycle = packageCycle
    sync_cli_flags = syncCliFlags
    register_cli = registerCli
    dispatch_cli = dispatchCli
