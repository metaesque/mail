"""Offline RFQ CLI subcommand handlers with workspace-relative Output receipts."""

import argparse
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Any, Callable, Dict, List, Optional

from mxy.mail import catalog  # ContactUpserter, PackageCatalog, PartyInspector
from mxy.mail import core  # Paths, ProjectConfig, PromptRenderer, StateStore
from mxy.mail import message  # HtmlRenderer


class OfflineHandlers:
    """Executes offline add, log, show, ack, migrate, and path CLI handlers."""

    @staticmethod
    def _failTwo(message: str) -> None:
        """Print formatted error message to stderr and exit with code 2."""
        print(f"ERROR: {message}", file=sys.stderr)
        sys.exit(2)

    @staticmethod
    def printPaths(paths: core.Paths, cfg: core.ProjectConfig) -> None:
        """Print workspace-relative engine, domain, and manifest paths."""
        print(f"RFQ Project    : {cfg.project_slug} ({cfg.report_title})")
        print(f"RFQ Engine Dir : {paths.formatRel(paths.engine_data_dir)}")
        print(f"RFQ Domain Dir : {paths.formatRel(paths.domain_rfq_dir)}")
        manifest_p = paths.manifestPath
        if manifest_p is not None:
            notes = paths.manifestNotes()
            specs = paths.manifestSpecs()
            print(
                f"RFQ Manifest   : {paths.formatRel(manifest_p)} "
                f"({len(notes)} note(s), {len(specs)} spec(s))"
            )

    @classmethod
    def runAdd(
        cls,
        args: argparse.Namespace,
        paths: core.Paths,
        cfg: core.ProjectConfig,
        renderer: message.HtmlRenderer,
        pkg_cat: catalog.PackageCatalog,
        state: dict,
        eff_deadline: str,
        eff_cc: str,
    ) -> None:
        """Validate OPSEC, upsert contact shard entry, and emit Output paths."""
        if not args.category:
            cls._failTwo(f"rfq {args.project} add requires --category <cat>.")
        try:
            parsed_roles = [
                cfg.validateCategory(r)
                for r in catalog.PackageCatalog.parseRoles(args.roles)
            ]
            if args.initial_subject or args.initial_body:
                policy = cfg.resolvePolicy(
                    primary_category=args.category,
                    roles=parsed_roles,
                    nda_signed=bool(args.nda_signed),
                    explicit_opsec_tier=args.opsec_tier,
                )
                cfg.validateOutbound(
                    subject=args.initial_subject or "",
                    plain_body=renderer.stripMd(args.initial_body or ""),
                    html_body=renderer.markdownToHtml(args.initial_body or ""),
                    context_label=args.name,
                    override_forbidden=policy["forbidden_outbound_substrings"],
                )
            mgr = catalog.ContactUpserter(paths, config=cfg)
            res = mgr.upsertContact(
                category=args.category,
                name=args.name,
                org=args.org,
                emails=args.email,
                phones=args.phone,
                roles=parsed_roles,
                person_id=args.person_id,
                opsec_note=args.opsec_note,
                opsec_tier=args.opsec_tier,
                nda_signed=args.nda_signed,
                note=args.note,
                initial_subject=args.initial_subject,
                initial_markdown=args.initial_body,
                thread_query=args.thread_query,
                extra_cc=args.extra_cc,
                slug=args.slug,
                key_override=args.key_override,
            )
            all_records = pkg_cat.buildMessages(
                paths.templatePath,
                paths.vendorsJsonPath,
                override_company=args.ag_company_name,
                self_test=args.self_test,
                quote_deadline=eff_deadline,
                cc_addr=eff_cc,
            )
            summary_p = mgr.writeSummary(all_records, state=state)
        except ValueError as add_err:
            cls._failTwo(str(add_err))

        moved = (
            f" (promoted from {res['moved_from']}.json)"
            if res.get("moved_from")
            else ""
        )
        shard_rel = paths.formatRel(res["shard_path"])
        print(
            f"{res['action'].capitalize()} contact {res['key']} "
            f"[{res['primary_category']}]{moved}"
        )
        print(f"  Output: {shard_rel}")
        if res.get("note_path"):
            print(f"  Output: {paths.formatRel(res['note_path'])}")
        print(f"  Output: {paths.formatRel(summary_p)}")

    @classmethod
    def runLog(
        cls,
        args: argparse.Namespace,
        paths: core.Paths,
        cfg: core.ProjectConfig,
        store: core.StateStore,
        inspector: catalog.PartyInspector,
        scoped_records: List[dict],
        effective_only: Optional[str],
    ) -> None:
        """Record call notes, estimator emails, or audiox calls with Output path."""
        try:
            matched = inspector.resolveSingle(
                scoped_records,
                effective_only,
                project_slug=cfg.project_slug,
                subcommand="log",
            )
            exact_rx = f"^{re.escape(matched['key'])}\\Z"
            store.logNote(
                [matched],
                exact_rx,
                note_file=args.note_file,
                notes=args.notes,
                audio_file=args.audio_file,
                add_emails=args.add_email,
                mark_bad_emails=args.mark_bad,
            )
            v_dir = paths.vendorThreadsDir / matched["key"]
            print(f"  Output: {paths.formatRel(v_dir)}")
        except (FileNotFoundError, ValueError, OSError) as log_err:
            cls._failTwo(str(log_err))

    @classmethod
    def runShow(
        cls,
        args: argparse.Namespace,
        cfg: core.ProjectConfig,
        store: core.StateStore,
        inspector: catalog.PartyInspector,
        scoped_records: List[dict],
        effective_only: Optional[str],
        state: dict,
        uid_cache: dict,
        ledger: dict,
        cmd_runner: Optional[Callable[..., Any]] = None,
        which_fn: Optional[Callable[[str], Optional[str]]] = None,
    ) -> None:
        """Render and print single-counterparty timeline and summary report."""
        try:
            matched = inspector.resolveSingle(
                scoped_records,
                effective_only,
                project_slug=cfg.project_slug,
                subcommand="show",
            )
        except ValueError as show_err:
            cls._failTwo(str(show_err))

        report_txt = inspector.formatDetail(
            matched,
            state,
            uid_cache=uid_cache,
            ledger=ledger,
            contacts_ledger=store.loadContacts(),
            summaries_payload=store.loadSummaries(),
            include_bodies=bool(args.full),
        )
        print(report_txt)
        which = which_fn if which_fn is not None else shutil.which
        if args.copy and which("pbcopy"):
            runner = cmd_runner if cmd_runner is not None else subprocess.run
            runner(["pbcopy"], input=report_txt, text=True, check=False)
            print("Copied counterparty inspection report to macOS clipboard.")

    @classmethod
    def runAck(
        cls,
        args: argparse.Namespace,
        paths: core.Paths,
        cfg: core.ProjectConfig,
        store: core.StateStore,
        inspector: catalog.PartyInspector,
        prompt_renderer: core.PromptRenderer,
        scoped_records: List[dict],
        all_records: List[dict],
        effective_only: Optional[str],
        state: dict,
    ) -> None:
        """Mark counterparty COMPLETE_FOR_NOW or reopen and emit Output paths."""
        try:
            matched = inspector.resolveSingle(
                scoped_records,
                effective_only,
                project_slug=cfg.project_slug,
                subcommand="ack",
            )
        except ValueError as ack_err:
            cls._failTwo(str(ack_err))
        ack_res = inspector.ackParty(
            matched, state, reason=args.reason, unack=bool(args.unack)
        )
        store.saveState(state)
        dash_p = prompt_renderer.writeDashboard(all_records, state)
        if ack_res["action"] == "unacked":
            print(
                f"Reopened {ack_res['key']} -> {ack_res['status']} "
                f"(cleared target {ack_res['acked_target_id'] or 'none'})."
            )
        else:
            print(
                f"Marked {ack_res['key']} -> COMPLETE_FOR_NOW "
                f"(through target {ack_res['acked_target_id']})."
            )
        print(f"  Output: {paths.formatRel(dash_p)}")
        print(f"  Output: {paths.formatRel(paths.stateSavePath)}")

    @classmethod
    def runMigrate(
        cls,
        args: argparse.Namespace,
        paths: core.Paths,
        cfg: core.ProjectConfig,
        store: core.StateStore,
        records: List[dict],
        state: dict,
        uid_cache: dict,
    ) -> Dict[str, Any]:
        """Compile SHA-256-verified transcript.md files offline without IMAP."""
        cls.printPaths(paths, cfg)
        receipt = store.migrateTranscripts(
            records,
            uid_cache=uid_cache,
            state=state,
            symlink_legacy=bool(args.symlink_legacy),
            dry_run=bool(args.dry_run),
        )
        sum_synced = 0
        if not args.dry_run:
            allowed = {str(r["key"]) for r in records}
            loaded_sum = store.loadSummaries()
            scoped = {
                k: v
                for k, v in (loaded_sum.get("summaries") or {}).items()
                if k in allowed
            }
            if scoped:
                sum_synced = len(
                    store.summary_store.syncSummaryMds(
                        {"summaries": scoped},
                        now_str=loaded_sum.get("last_updated"),
                    )
                )
        mode_lbl = "DRY-RUN" if receipt["dry_run"] else "APPLIED"
        print(
            f"Transcript Migration ({mode_lbl}) : "
            f"{receipt['migrated_count']} migrated, "
            f"{receipt['legacy_removed_count']} legacy removed, "
            f"{receipt['legacy_symlinked_count']} legacy symlinked, "
            f"{receipt['skipped_count']} skipped, {sum_synced} summary.md synced."
        )
        for item in receipt["items"]:
            tx_p = item.get("transcript_path")
            rel = (
                paths.formatRel(tx_p)
                if isinstance(tx_p, Path)
                else f"vendor_threads/{item['rfq_key']}/transcript.md"
            )
            print(
                f"  - {item['rfq_key']} [{item['action']}] -> {rel} "
                f"({item['node_count']} node(s))"
            )
        if not args.dry_run:
            print(f"  Output: {paths.formatRel(paths.vendorThreadsDir)}")
        return receipt
