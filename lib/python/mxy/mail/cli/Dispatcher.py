import argparse
import imaplib
import os
from pathlib import Path
import ssl
import sys
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from mxy.core import mail as common_mail  # AccountConfig
from mxy.mail import catalog  # PackageCatalog, PartyInspector
from mxy.mail import core  # Paths, ProjectConfig, PromptRenderer, StateStore
from mxy.mail import dispatch  # CallWorkflow, DraftRunner
from mxy.mail import message  # HtmlRenderer, ImapIndexer, ThreadSyncer
from mxy.mail import status  # HtmlRenderer, NextStepsCompiler, WaveExporter

from .CyclePackager import CyclePackager
from .DmarcRuaAnalyzer import DmarcRuaAnalyzer
from .OfflineHandlers import OfflineHandlers
from .Parser import Parser
from .WatchCommand import WatchCommand

"""Project-isolated CLI subcommand dispatcher for the rfq engine."""

"""Project-isolated CLI subcommand dispatcher for the rfq engine."""

import argparse
import imaplib
import os
from pathlib import Path
import ssl
import sys
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from mxy.core import mail as common_mail  # AccountConfig
from mxy.mail import catalog  # PackageCatalog, PartyInspector
from mxy.mail import core  # Paths, ProjectConfig, PromptRenderer, StateStore
from mxy.mail import dispatch  # CallWorkflow, DraftRunner
from mxy.mail import message  # HtmlRenderer, ImapIndexer, ThreadSyncer
from mxy.mail import status  # HtmlRenderer, NextStepsCompiler, WaveExporter

from .CyclePackager import CyclePackager
from .OfflineHandlers import OfflineHandlers
from .Parser import Parser
from .WatchCommand import WatchCommand

"""Project-isolated CLI subcommand dispatcher for the rfq engine."""

"""Project-isolated CLI subcommand dispatcher for the rfq engine."""

import argparse
import imaplib
import os
from pathlib import Path
import ssl
import sys
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from mxy.core import mail as common_mail  # AccountConfig
from mxy.mail import catalog  # PackageCatalog, PartyInspector
from mxy.mail import core  # Paths, ProjectConfig, PromptRenderer, StateStore
from mxy.mail import dispatch  # CallWorkflow, DraftRunner
from mxy.mail import message  # HtmlRenderer, ImapIndexer, ThreadSyncer
from mxy.mail import status  # HtmlRenderer, NextStepsCompiler, WaveExporter

from .CyclePackager import CyclePackager
from .OfflineHandlers import OfflineHandlers
from .Parser import Parser


class Dispatcher:
    """Executes offline, IMAP, and SMTP rfq CLI subcommands per project."""

    IMAP_HOST = "imap.gmail.com"
    IMAP_PORT_SSL = 993
    SMTP_HOST = "smtp.gmail.com"
    SMTP_PORT_SSL = 465
    SOCKET_TIMEOUT_SEC = 30

    def __init__(
        self,
        imap_factory: Optional[Callable[[], Any]] = None,
        default_root: Optional[Path] = None,
    ) -> None:
        """Bind optional injectable IMAP factory and default projects root."""
        self.imap_factory = imap_factory
        self.default_root = default_root

    @staticmethod
    def printPaths(paths: core.Paths, cfg: core.ProjectConfig) -> None:
        """Print workspace-relative engine, domain, and manifest paths."""
        OfflineHandlers.printPaths(paths, cfg)

    @staticmethod
    def _failTwo(message: str) -> None:
        """Print formatted error message to stderr and exit with code 2."""
        print(f"ERROR: {message}", file=sys.stderr)
        sys.exit(2)

    def _bootstrapProject(
        self, args: argparse.Namespace
    ) -> Tuple[
        core.Paths, core.ProjectConfig, message.HtmlRenderer,
        catalog.PackageCatalog, core.StateStore,
    ]:
        """Validate campaign files and construct core project collaborators."""
        raw_root = args.projects_root or self.default_root
        proj_root = Path(raw_root).expanduser().resolve() if raw_root else None
        paths = core.Paths(
            projects_root=proj_root,
            domain_project=args.project,
            explicit_data_dir=args.data_dir,
        )
        missing_files = paths.missingFiles()
        if missing_files:
            discovered = core.Paths.discoverProjects(paths.projects_root)
            miss_rels = ", ".join(paths.formatRel(p) for p in missing_files)
            disc_lbl = ", ".join(discovered) or "(none found)"
            self._failTwo(
                f"Unknown or incomplete RFQ project '{args.project}' "
                f"(missing: {miss_rels}).\n"
                f"  Discovered RFQ projects : {disc_lbl}\n"
                f"  Did you mean: rfq <project> {args.subcommand}?"
            )
        try:
            cfg = core.ProjectConfig.loadStrict(
                paths.configPath, domain_project=args.project
            )
            if args.category:
                args.category = cfg.validateCategory(args.category)
        except (FileNotFoundError, ValueError, OSError) as cfg_err:
            self._failTwo(str(cfg_err))

        paths.state_in_domain_dir = cfg.state_in_domain_dir
        paths.ensureDirs()
        renderer = message.HtmlRenderer(
            sender_email=cfg.gmail_user,
            signature_exact_matches=cfg.signature_exact_matches,
            signature_prefix_matches=cfg.signature_prefix_matches,
            ref_labels=(cfg.ref_label, "RFQ Reference", "Reference"),
        )
        return (
            paths, cfg, renderer,
            catalog.PackageCatalog(renderer=renderer, config=cfg),
            core.StateStore(paths, config=cfg),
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
        """Delegate contact shard upsert and summary refresh to OfflineHandlers."""
        OfflineHandlers.runAdd(
            args, paths, cfg, renderer, pkg_cat, state, eff_deadline, eff_cc
        )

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
        """Delegate call note, email, and audiox logging to OfflineHandlers."""
        OfflineHandlers.runLog(
            args, paths, cfg, store, inspector, scoped_records, effective_only
        )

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
    ) -> None:
        """Delegate single-counterparty detail inspection to OfflineHandlers."""
        OfflineHandlers.runShow(
            args, cfg, store, inspector, scoped_records, effective_only,
            state, uid_cache, ledger,
        )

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
        """Delegate thread ack/unack state transitions to OfflineHandlers."""
        OfflineHandlers.runAck(
            args, paths, cfg, store, inspector, prompt_renderer,
            scoped_records, all_records, effective_only, state,
        )

    @staticmethod
    def runStatus(
        args: argparse.Namespace,
        paths: core.Paths,
        cfg: core.ProjectConfig,
        store: core.StateStore,
        prompt_renderer: core.PromptRenderer,
        records: List[dict],
        state: dict,
        ledger: dict,
        stalled_threshold: int,
    ) -> None:
        """Render terminal or standalone HTML5 category and BOM status report."""
        shown = records[: args.limit] if args.limit is not None else records
        manifest_p = paths.manifestPath
        if manifest_p is not None:
            print(f"Discovered manifest -> {paths.formatRel(manifest_p)}")
        if args.html:
            html_renderer = status.HtmlRenderer(paths, store, config=cfg)
            out_target = Path(args.html_out) if args.html_out else None
            should_open = not bool(args.no_open)
            written_html = html_renderer.writeReport(
                shown,
                state,
                ledger,
                stalled_days=stalled_threshold,
                output_path=out_target,
                open_browser=should_open,
            )
            rel_html = paths.formatRel(written_html)
            opened_note = " (opened in browser)" if should_open else ""
            print(f"Wrote HTML status report{opened_note}")
            print(f"  Output: {rel_html}")
            if args.flat:
                prompt_renderer.printStatusTable(
                    shown,
                    state,
                    ledger,
                    stalled_days=stalled_threshold,
                    include_flat=True,
                )
            else:
                prompt_renderer.printAlertBox(shown, state)
        else:
            prompt_renderer.printStatusTable(
                shown,
                state,
                ledger,
                stalled_days=stalled_threshold,
                include_flat=bool(args.flat),
            )

    @staticmethod
    def runCalls(
        args: argparse.Namespace,
        paths: core.Paths,
        cfg: core.ProjectConfig,
        store: core.StateStore,
        records: List[dict],
        state: dict,
        ledger: dict,
        stalled_threshold: int,
    ) -> None:
        """Print prioritized phone call queue or launch interactive stepper."""
        call_mgr = dispatch.CallWorkflow(paths, store, config=cfg)
        if args.interactive:
            queue = call_mgr.buildQueue(
                records, state, ledger,
                stalled_days=stalled_threshold, limit=args.limit,
            )
            call_mgr.runInteractive(queue, open_gmail=not bool(args.no_open))
        else:
            call_mgr.printQueue(
                records, state, ledger,
                stalled_days=stalled_threshold, limit=args.limit,
            )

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
        """Delegate offline transcript.md migration to OfflineHandlers."""
        return OfflineHandlers.runMigrate(
            args, paths, cfg, store, records, state, uid_cache
        )

    def _openImapSession(
        self,
        cfg: core.ProjectConfig,
        app_pw: str,
        ctx: ssl.SSLContext,
        imap_host: Optional[str] = None,
        imap_port: Optional[int] = None,
    ) -> Any:
        """Create and authenticate IMAP session via factory seam or SSL host."""
        if self.imap_factory is not None:
            return self.imap_factory()
        host = str(imap_host or self.IMAP_HOST).strip()
        port = int(imap_port or self.IMAP_PORT_SSL)
        imap = imaplib.IMAP4_SSL(
            host, port,
            ssl_context=ctx, timeout=self.SOCKET_TIMEOUT_SEC,
        )
        imap.login(cfg.gmail_user, app_pw)
        return imap

    def _dispatchLiveImap(
        self, imap: Any, args: argparse.Namespace, ctx_bag: Dict[str, Any]
    ) -> None:
        """Execute sync, draft, nudge, stage, or send over an IMAP session."""
        cmd = args.subcommand
        dispatcher: dispatch.DraftRunner = ctx_bag["dispatcher"]
        records: List[dict] = ctx_bag["records"]
        all_records: List[dict] = ctx_bag["all_records"]
        state: dict = ctx_bag["state"]
        ledger: dict = ctx_bag["ledger"]

        if cmd == "sync":
            syncer = message.ThreadSyncer(
                ctx_bag["paths"], ctx_bag["store"], config=ctx_bag["cfg"]
            )
            syncer.syncThreads(
                imap, records, all_records, state, ctx_bag["uid_cache"], ledger,
                copy_clipboard=args.copy, full_history=args.full_history,
                notes=args.notes, reocr_pdfs=args.reocr_pdfs,
                newer_than_days=args.newer_than_days,
            )
        elif cmd == "draft":
            dispatcher.runDraft(
                imap, all_records, state, ledger,
                ctx_bag["draft_path"], overwrite=args.overwrite,
            )
        elif cmd == "nudge":
            dispatcher.runNudge(
                imap, records, all_records, state, ledger,
                stalled_days=ctx_bag["stalled"], limit=args.limit,
                overwrite=args.overwrite, dry_run=False,
            )
        elif cmd == "stage":
            dispatcher.runStage(
                imap, records, all_records, state,
                limit=args.limit, self_test=args.self_test,
                force_new_recipients=args.force_new_recipients,
                force_restage=args.force_restage,
            )
        elif cmd == "send":
            dispatcher.runSend(
                imap, self.SMTP_HOST, self.SMTP_PORT_SSL,
                ctx_bag["app_pw"], ctx_bag["ssl_ctx"],
                records, all_records, state,
                limit=args.limit, self_test=args.self_test,
                force_new_recipients=args.force_new_recipients,
            )

    def runImapCmd(
        self, args: argparse.Namespace, paths: core.Paths,
        cfg: core.ProjectConfig, store: core.StateStore,
        dispatcher: dispatch.DraftRunner, records: List[dict],
        all_records: List[dict], state: dict, uid_cache: dict,
        ledger: dict, stalled_threshold: int,
    ) -> None:
        """Enforce pre-IMAP draft OPSEC gate and dispatch IMAP/SMTP command."""
        draft_path: Optional[Path] = None
        if args.subcommand == "draft":
            draft_path = paths.resolveDraftFile(
                args.draft_file_pos or args.draft_file
            )
            try:
                dispatcher.validateFullDraft(draft_path, all_records)
            except (FileNotFoundError, ValueError) as draft_err:
                self._failTwo(str(draft_err))

        acct, app_pw = common_mail.AccountConfig.resolveForEmail(
            cfg.gmail_user
        )
        if not app_pw and self.imap_factory is None:
            sys.exit(
                f"\nERROR: IMAP password missing for {cfg.gmail_user}.\n"
                "  Configure ~/.config/mxy/mail_credentials.json via "
                "core/bin/init_mail_credentials.py --init or set "
                "GMAIL_APP_PASSWORD."
            )
        self.printPaths(paths, cfg)
        ssl_ctx = ssl.create_default_context()
        imap = None
        try:
            imap = self._openImapSession(
                cfg,
                app_pw,
                ssl_ctx,
                imap_host=acct.imap_host if acct is not None else None,
                imap_port=acct.imap_port if acct is not None else None,
            )
            message.ImapIndexer.ensureLabel(imap, cfg.gmail_label)
            self._dispatchLiveImap(
                imap, args,
                {
                    "paths": paths, "cfg": cfg, "store": store,
                    "dispatcher": dispatcher, "records": records,
                    "all_records": all_records, "state": state,
                    "uid_cache": uid_cache, "ledger": ledger,
                    "draft_path": draft_path, "stalled": stalled_threshold,
                    "app_pw": app_pw, "ssl_ctx": ssl_ctx,
                },
            )
        except (TimeoutError, OSError, ssl.SSLError, imaplib.IMAP4.error) as err:
            store.saveUidCache(uid_cache)
            store.saveState(state)
            rel_state = paths.formatRel(paths.activeStateDir)
            sys.exit(
                f"\n⚠️ Network/IMAP interrupted ({type(err).__name__}: {err}).\n"
                f"   Progress checkpointed to {rel_state} - simply re-run!"
            )
        finally:
            if imap is not None:
                message.ImapIndexer.safeLogout(imap)

    @classmethod
    def _filterRecords(
        cls,
        scoped_records: List[dict],
        effective_only: Optional[str],
        inspector: catalog.PartyInspector,
        project_slug: str,
    ) -> List[dict]:
        """Filter scoped_records by --only regex or exit 2 when 0 match."""
        if not effective_only:
            return scoped_records
        try:
            filtered = catalog.PackageCatalog.filterByRegex(
                scoped_records, effective_only
            )
        except ValueError as rx_err:
            cls._failTwo(str(rx_err))
        if not filtered:
            directory = inspector.formatDirectory(
                scoped_records, project_slug=project_slug
            )
            cls._failTwo(
                f"--only '{effective_only}' matched 0 counterparties in "
                f"project '{project_slug}'.\n\n{directory}"
            )
        return filtered

    def _dispatchCounterpartyCmd(
        self, args: argparse.Namespace, bag: Dict[str, Any]
    ) -> bool:
        """Execute log, show, or ack command and return True when handled."""
        cmd = args.subcommand
        if cmd == "log":
            self.runLog(
                args, bag["paths"], bag["cfg"], bag["store"],
                bag["inspector"], bag["scoped"], bag["eff_only"],
            )
            return True
        if cmd == "show":
            self.runShow(
                args, bag["cfg"], bag["store"], bag["inspector"],
                bag["scoped"], bag["eff_only"], bag["state"],
                bag["uid_cache"], bag["ledger"],
            )
            return True
        if cmd == "ack":
            self.runAck(
                args, bag["paths"], bag["cfg"], bag["store"],
                bag["inspector"], bag["prompt_renderer"], bag["scoped"],
                bag["all_records"], bag["eff_only"], bag["state"],
            )
            return True
        return False

    @staticmethod
    def _runWatch(
        args: argparse.Namespace,
        paths: core.Paths,
        cfg: core.ProjectConfig,
        store: core.StateStore,
        pkg_cat: catalog.PackageCatalog,
        state: dict,
        uid_cache: dict,
        eff_deadline: str,
        eff_cc: str,
    ) -> None:
        """Execute watch verbs offline without blocking on outbound MIME checks."""
        records: List[dict] = []
        if getattr(args, "watch_action", "list") == "suggest":
            try:
                records = pkg_cat.buildMessages(
                    paths.templatePath,
                    paths.vendorsJsonPath,
                    override_company=args.ag_company_name,
                    self_test=args.self_test,
                    quote_deadline=eff_deadline,
                    cc_addr=eff_cc,
                )
            except ValueError as err:
                print(
                    f"WARNING: Skipping campaign records for watch suggest ({err}).",
                    file=sys.stderr,
                )
        WatchCommand.dispatchCli(
            args, paths, cfg, store, records, state, uid_cache
        )

    def _emitEmailDrafts(
        self,
        args: argparse.Namespace,
        paths: core.Paths,
        dispatcher: dispatch.DraftRunner,
        records: List[dict],
        all_records: List[dict],
        state: dict,
        ledger: dict,
        stalled: int,
    ) -> None:
        """Emit offline Mode B EMAIL_DRAFT blocks without IMAP or SMTP."""
        if args.subcommand == "draft":
            draft_p = paths.resolveDraftFile(
                args.draft_file_pos or args.draft_file
            )
            try:
                res = dispatcher.exportReplyDrafts(all_records, state, draft_p)
            except (FileNotFoundError, ValueError) as err:
                self._failTwo(str(err))
        else:
            res = dispatcher.exportNudgeDrafts(
                records, state, ledger, stalled_days=stalled, limit=args.limit
            )
        text = str(res.get("text") or "")
        out_arg = getattr(args, "email_draft_out", None)
        if out_arg:
            out_p = Path(str(out_arg)).expanduser().resolve()
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(text, encoding="utf-8")
            print(f"Exported {res['count']} EMAIL_DRAFT block(s)")
            print(f"  Output: {paths.formatRel(out_p)}")
        elif text:
            print(text, end="")
        else:
            print("No EMAIL_DRAFT blocks to emit.")

    def _dispatchFilteredCmd(
        self, args: argparse.Namespace, bag: Dict[str, Any]
    ) -> None:
        """Route offline preview, migrate, corpus, cockpit, status, or IMAP."""
        cmd = args.subcommand
        paths, cfg, store = bag["paths"], bag["cfg"], bag["store"]
        records, all_records = bag["records"], bag["all_records"]
        state, uid_cache, ledger = bag["state"], bag["uid_cache"], bag["ledger"]
        dispatcher: dispatch.DraftRunner = bag["dispatcher"]
        if getattr(args, "migrate_transcripts", False):
            self.runMigrate(args, paths, cfg, store, records, state, uid_cache)
            return
        if cmd == "preview":
            dispatcher.runPreview(
                records, limit=args.limit, overwrite=args.overwrite
            )
            return
        if cmd in status.WaveExporter.CLI_SUBCOMMANDS:
            status.WaveExporter.dispatchCli(
                args, paths, cfg, store, records, state
            )
            return
        if cmd in status.NextStepsCompiler.CLI_SUBCOMMANDS:
            status.NextStepsCompiler.dispatchCli(
                args, paths, cfg, store, records, state, ledger
            )
            return
        stalled = max(int(args.stalled), 1)
        if cmd in CyclePackager.CLI_SUBCOMMANDS:
            CyclePackager.dispatchCli(
                args, paths, cfg, store, records,
                all_records, state, uid_cache, ledger,
            )
            return
        if cmd == "status":
            self.runStatus(
                args, paths, cfg, store, bag["prompt_renderer"],
                records, state, ledger, stalled,
            )
            return
        if cmd == "calls":
            self.runCalls(args, paths, cfg, store, records, state, ledger, stalled)
            return
        if cmd in ("draft", "nudge") and getattr(args, "emit_email_draft", False):
            self._emitEmailDrafts(
                args, paths, dispatcher, records, all_records,
                state, ledger, stalled,
            )
            return
        if cmd == "nudge" and args.dry_run:
            dispatcher.runNudge(
                None, records, all_records, state, ledger,
                stalled_days=stalled, limit=args.limit,
                overwrite=args.overwrite, dry_run=True,
            )
            return
        self.runImapCmd(
            args, paths, cfg, store, dispatcher, records,
            all_records, state, uid_cache, ledger, stalled,
        )

    def run(self, raw_argv: Optional[Sequence[str]] = None) -> None:
        """Parse CLI arguments and execute the requested rfq subcommand."""
        args = Parser.parseArgs(raw_argv, default_root=self.default_root)
        if args.subcommand in DmarcRuaAnalyzer.CLI_SUBCOMMANDS:
            if args.project:
                paths, cfg, _, _, _ = self._bootstrapProject(args)
                DmarcRuaAnalyzer.dispatchCli(
                    args,
                    paths.projects_root,
                    project_slug=cfg.project_slug,
                    config=cfg,
                    imap_factory=self.imap_factory,
                )
            else:
                raw_root = (
                    args.projects_root
                    or self.default_root
                    or Parser._defaultProjectsRoot()
                )
                proj_root = Path(raw_root).expanduser().resolve()
                DmarcRuaAnalyzer.dispatchCli(
                    args,
                    proj_root,
                    project_slug=None,
                    config=None,
                    imap_factory=self.imap_factory,
                )
            return
        paths, cfg, renderer, pkg_cat, store = self._bootstrapProject(args)
        state, uid_cache, ledger = (
            store.loadState(), store.loadUidCache(), store.loadQuotes()
        )
        eff_cc = cfg.gmail_cc if args.cc is None else args.cc
        eff_deadline = (
            args.deadline or cfg.default_deadline
            or catalog.PackageCatalog.defaultDeadline()
        )
        if args.subcommand == "add":
            self.runAdd(
                args, paths, cfg, renderer, pkg_cat, state, eff_deadline, eff_cc
            )
            return
        if args.subcommand in WatchCommand.CLI_SUBCOMMANDS:
            self._runWatch(
                args, paths, cfg, store, pkg_cat, state, uid_cache,
                eff_deadline, eff_cc,
            )
            return
        try:
            all_records = pkg_cat.buildMessages(
                paths.templatePath, paths.vendorsJsonPath,
                override_company=args.ag_company_name, self_test=args.self_test,
                quote_deadline=eff_deadline, cc_addr=eff_cc,
            )
        except ValueError as opsec_err:
            self._failTwo(str(opsec_err))

        inspector = catalog.PartyInspector(paths, store, config=cfg)
        bag: Dict[str, Any] = {
            "paths": paths, "cfg": cfg, "store": store, "inspector": inspector,
            "prompt_renderer": core.PromptRenderer(paths, store=store, config=cfg),
            "dispatcher": dispatch.DraftRunner(
                paths, store, renderer=renderer, config=cfg
            ),
            "all_records": all_records,
            "scoped": catalog.PackageCatalog.filterByCategory(
                all_records, args.category
            ),
            "eff_only": args.vendor_pos or args.only,
            "state": state, "uid_cache": uid_cache, "ledger": ledger,
        }
        if self._dispatchCounterpartyCmd(args, bag):
            return
        bag["records"] = self._filterRecords(
            bag["scoped"], bag["eff_only"], inspector, cfg.project_slug
        )
        self._dispatchFilteredCmd(args, bag)
