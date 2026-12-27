import argparse
from pathlib import Path
import sys
from typing import Any, Callable, List, Optional, Sequence, Set, Tuple

from mxy.mail import catalog  # PackageCatalog, PartyInspector
from mxy.mail import core  # Paths, ProjectConfig
from mxy.mail import message  # HtmlRenderer
from mxy.mail import status  # NextStepsCompiler, WaveExporter

from .CyclePackager import CyclePackager
from .DmarcRuaAnalyzer import DmarcRuaAnalyzer
from .WatchCommand import WatchCommand

"""Project-first CLI argument parser and help epilog builder for rfq."""

"""Project-first CLI argument parser and help epilog builder for rfq."""

import argparse
from pathlib import Path
import sys
from typing import Any, Callable, List, Optional, Sequence, Set, Tuple

from mxy.mail import catalog  # PackageCatalog, PartyInspector
from mxy.mail import core  # Paths, ProjectConfig
from mxy.mail import message  # HtmlRenderer
from mxy.mail import status  # NextStepsCompiler, WaveExporter

from .CyclePackager import CyclePackager
from .WatchCommand import WatchCommand


class Parser:
    """Builds and parses project-first rfq CLI arguments and help epilogs."""

    CLI_EPILOG = (
        "\n"
        "================================================================================\n"
        "SUBCOMMAND REFERENCE (OFFLINE vs. IMAP vs. LIVE SMTP):\n"
        "  status   [OFFLINE] Hierarchical Category -> Overview / BOM / Vendors report.\n"
        "  calls    [OFFLINE] Prioritized phone queue (P0 -> P1 -> P2) & Gmail opener.\n"
        "  log      [OFFLINE] Record call notes, --add-email / --mark-bad, or --audio.\n"
        "  show     [OFFLINE] Inspect synced emails, call logs, quotes & summary.\n"
        "  ack      [OFFLINE] Mark thread COMPLETE_FOR_NOW without replying (--unack).\n"
        "  add      [OFFLINE] Upsert/promote a stakeholder in contacts/<category>.json.\n"
        "  watch    [OFFLINE] Manage sender, domain, and thread watchlists.\n"
        "  dmarc    [OFFLINE] Analyze DMARC RUA .xml/.xml.gz/.zip/.eml or IMAP reports.\n"
        "  preview  [OFFLINE] Render initial .txt/.html previews into out_rfqs/.\n"
        "  sync     [IMAP]    Sync Gmail replies/bounces -> PENDING_DRAFT_PROMPT.md.\n"
        "  stage    [IMAP]    Stage cold initial RFQs/outreach into [Gmail]/Drafts.\n"
        "  draft    [IMAP]    Stage threaded replies from draft_output.json.\n"
        "  nudge    [IMAP]    Stage follow-ups on stalled threads (--dry-run offline).\n"
        "  send     [SMTP]    Transmit unsent initial RFQs (TTY SEND <PROJECT> lock).\n"
        "\n"
        "================================================================================\n"
        "RECOMMENDED REAL-WORLD CONTROL FLOW (CLOSED-LOOP PROCUREMENT CYCLE):\n"
        "  1. Inspect Coverage & BOM Accuracy (Offline):\n"
        "       rfq hcip status --html\n"
        "       rfq hcip show Kit_Buildings_Canada --full --copy\n"
        '       rfq hcip ack Harnois_Greenhouses --reason "Parked until Q1 2027"\n'
        "  2. Run Phone Call Sprint (Offline):\n"
        '       rfq hcip calls -i --only "^08"\n'
        "  3. Log Call Outcomes, Estimator Emails, or Recordings:\n"
        '       rfq hcip log HPE_Canada --add-email jane@hpe.com --notes "Routed."\n'
        "  4. Dispatch Replacement Emails or Nudge Stalled Threads:\n"
        "       rfq hcip nudge --dry-run\n"
        "  5. Sync Inbound Quotes & Stage Draft Replies:\n"
        "       rfq hcip sync --copy\n"
        "       hodo --project hcip --draft\n"
        "\n"
        "================================================================================\n"
        "COMMON ACTIONS HOW-TO COOKBOOK:\n"
        '  * HTML dashboard filtered by category: rfq hcip status --only "^01|^08" --html\n'
        "  * Full-history summary recompute     : rfq hcip sync --full-history --copy\n"
        "  * HTML report without opening browser: rfq hcip status --html --no-open\n"
        "  * Re-stage modified reply drafts     : rfq hcip draft --overwrite\n"
        "\n"
        "Workspace Layout (zero CWD dependence):\n"
        "  Shared Engine Cache    : <projects_root>/mail/data/\n"
        "  Isolated Project Data  : <projects_root>/<project>/data/mail/\n"
        "================================================================================\n"
    )
    BASE_SUBCOMMANDS: Tuple[str, ...] = (
        "status", "sync", "calls", "log", "show", "ack",
        "add", "preview", "stage", "draft", "nudge", "send",
    )
    KNOWN_SUBCOMMANDS: Tuple[str, ...] = BASE_SUBCOMMANDS
    FLAGS_TAKING_VALUE: Set[str] = {
        "--projects-root", "--data-dir", "--only", "--category", "--stalled",
        "--html-out", "--deadline", "--cc", "--ag-company-name", "--limit",
        "--newer-than-days", "--notes", "--reason", "--file", "--call-file",
        "--note-file", "--audio", "--audio-file", "--add-email",
        "--add-emails", "--mark-bad", "--draft-file", "--email-draft-out",
        "--name", "--org", "--email", "--emails", "--phone", "--phones",
        "--roles", "--person-id", "--opsec-note", "--opsec-tier", "--note",
        "--initial-subject", "--initial-body", "--initial-markdown",
        "--slug", "--key-override", "--extra-cc", "--thread-query",
    }

    @staticmethod
    def _defaultProjectsRoot() -> Path:
        """Return workspace projects root anchored to mxy/rfq/cli/ depth."""
        return Path(__file__).resolve().parents[6]

    @staticmethod
    def _buildSharedParser(live_deadline: str) -> argparse.ArgumentParser:
        """Build fresh parent parser with SUPPRESS defaults for shared flags."""
        shared = argparse.ArgumentParser(add_help=False)
        sup = argparse.SUPPRESS
        str_opts = (
            ("--projects-root", "Explicit path to workspace/src/projects root"),
            ("--data-dir", "Explicit path to domain RFQ data dir (<project>/data/mail)"),
            ("--only", "Case-insensitive regex matched on package ID, key, slug, or name"),
            ("--category", "Role category filter or target slug"),
            ("--deadline", f"Quote response deadline (default: '{live_deadline}')"),
            ("--cc", "Base CC address override (defaults to project rfq_config.json)"),
            ("--ag-company-name", "Optional override for Ag/Energy sender company name"),
        )
        for flag, help_s in str_opts:
            shared.add_argument(flag, type=str, default=sup, help=help_s)
        shared.add_argument(
            "--stalled", type=int, default=sup,
            help="Days without reply before flagging thread as STALLED (default: 5)",
        )
        bool_opts = (
            ("--self-test", "Route outbound stage/send to sender email for rendering test"),
            ("--force-new-recipients", "Allow cold stage/send to new emails on reached threads"),
            ("--migrate-transcripts", "Compile canonical transcript.md files offline via SHA-256"),
            ("--symlink-legacy", "Symlink legacy thread.md to transcript.md during migration"),
        )
        for flag, help_s in bool_opts:
            shared.add_argument(flag, action="store_true", default=sup, help=help_s)
        return shared

    @staticmethod
    def _setParserDefaults(parser: argparse.ArgumentParser) -> None:
        """Populate top-level Namespace defaults across all subcommands."""
        parser.set_defaults(
            projects_root=None, data_dir=None, subcommand=None, only=None,
            category=None, stalled=5, flat=False, html=False, html_out=None,
            no_open=False, interactive=False, dry_run=False, full=False,
            unack=False, reason="", vendor_pos=None, limit=None,
            overwrite=False, force_restage=False, deadline=None, cc=None,
            self_test=False, force_new_recipients=False,
            migrate_transcripts=False, symlink_legacy=False, copy=False,
            full_history=False, reocr_pdfs=False, newer_than_days=120,
            notes=None, note_file=None, audio_file=None, add_email=None,
            mark_bad=None, draft_file=None, draft_file_pos=None,
            emit_email_draft=False, email_draft_out=None,
            ag_company_name=None, name=None, org="", email="", phone="",
            roles="", person_id="", opsec_note="", opsec_tier=None,
            nda_signed=None, note="", initial_subject="", initial_body="",
            slug="", key_override="", extra_cc="", thread_query="",
            stitch_only=False, corpus_out=None,
            max_wave_bytes=status.WaveExporter.DEFAULT_MAX_WAVE_BYTES,
            max_wave_items=status.WaveExporter.DEFAULT_MAX_WAVE_ITEMS,
            max_waves=status.WaveExporter.DEFAULT_MAX_WAVES,
            corpus_gear="MED", next_steps_project=None,
            next_steps_md_out=None, next_steps_json_out=None,
            variance_pct=status.NextStepsCompiler.DEFAULT_VARIANCE_PCT,
            dmarc_files=None, dmarc_paths=None, dmarc_target="",
            dmarc_domains=None, dmarc_imap=False, dmarc_mailbox=None,
            dmarc_days=None, dmarc_user="", dmarc_json=False,
            dmarc_json_out=None, dmarc_fail_only=False,
        )

    @staticmethod
    def _registerStatusSyncCalls(
        sub: Any,
        shared_fn: Callable[[], argparse.ArgumentParser],
        raw_fmt: Any,
        sub_epilog: Optional[str],
    ) -> None:
        """Register status, sync, and calls subparsers."""
        sup = argparse.SUPPRESS
        p_status = sub.add_parser(
            "status", parents=[shared_fn()], formatter_class=raw_fmt,
            epilog=sub_epilog,
            help="Hierarchical per-category Overview / BOM Accuracy / Vendors report",
        )
        p_status.add_argument("--limit", type=int, default=sup)
        p_status.add_argument("--flat", action="store_true", default=sup)
        p_status.add_argument("--html", dest="html", action="store_true", default=sup)
        p_status.add_argument("--html-out", dest="html_out", type=str, default=sup)
        p_status.add_argument("--no-open", dest="no_open", action="store_true", default=sup)

        p_sync = sub.add_parser(
            "sync", parents=[shared_fn()], formatter_class=raw_fmt,
            epilog=sub_epilog,
            help="Sync Gmail threads, summaries & attachments -> PENDING_DRAFT_PROMPT.md",
        )
        p_sync.add_argument("--copy", action="store_true", default=sup)
        p_sync.add_argument("--full-history", action="store_true", default=sup)
        p_sync.add_argument("--reocr-pdfs", action="store_true", default=sup)
        p_sync.add_argument("--newer-than-days", type=int, default=sup)
        p_sync.add_argument("--notes", type=str, default=sup)
        p_sync.add_argument("--dry-run", dest="dry_run", action="store_true", default=sup)

        p_calls = sub.add_parser(
            "calls", parents=[shared_fn()], formatter_class=raw_fmt,
            epilog=sub_epilog,
            help="Prioritized phone call queue, summaries, Gmail opener & logger",
        )
        p_calls.add_argument("--limit", type=int, default=sup)
        p_calls.add_argument(
            "-i", "--interactive", dest="interactive", action="store_true", default=sup,
        )
        p_calls.add_argument("--no-open", dest="no_open", action="store_true", default=sup)

    @staticmethod
    def _registerLogShowAck(
        sub: Any,
        shared_fn: Callable[[], argparse.ArgumentParser],
        raw_fmt: Any,
        sub_epilog: Optional[str],
    ) -> None:
        """Register log, show, and ack counterparty subparsers."""
        sup = argparse.SUPPRESS
        p_log = sub.add_parser(
            "log", parents=[shared_fn()], formatter_class=raw_fmt,
            epilog=sub_epilog,
            help="Log call notes, audiox recordings, or --add-email / --mark-bad",
        )
        p_log.add_argument("vendor_pos", nargs="?", default=sup)
        p_log.add_argument("--notes", type=str, default=sup)
        p_log.add_argument(
            "--file", "--call-file", "--note-file", dest="note_file", type=str, default=sup,
        )
        p_log.add_argument(
            "--audio", "--audio-file", dest="audio_file", type=str, default=sup,
        )
        p_log.add_argument(
            "--add-email", "--add-emails", dest="add_email", type=str, default=sup,
        )
        p_log.add_argument("--mark-bad", dest="mark_bad", type=str, default=sup)

        p_show = sub.add_parser(
            "show", parents=[shared_fn()], formatter_class=raw_fmt,
            epilog=sub_epilog,
            help="Inspect all synced emails, threads, call logs & summary for 1 party",
        )
        p_show.add_argument("vendor_pos", nargs="?", default=sup)
        p_show.add_argument("--full", action="store_true", default=sup)
        p_show.add_argument("--copy", action="store_true", default=sup)

        p_ack = sub.add_parser(
            "ack", parents=[shared_fn()], formatter_class=raw_fmt,
            epilog=sub_epilog,
            help="Mark a counterparty thread COMPLETE_FOR_NOW without sending a reply",
        )
        p_ack.add_argument("vendor_pos", nargs="?", default=sup)
        p_ack.add_argument("--reason", type=str, default=sup)
        p_ack.add_argument("--unack", action="store_true", default=sup)

    @staticmethod
    def _registerAddSubparser(
        sub: Any,
        shared_fn: Callable[[], argparse.ArgumentParser],
        raw_fmt: Any,
        sub_epilog: Optional[str],
    ) -> None:
        """Register add contact shard upsert subparser."""
        sup = argparse.SUPPRESS
        p_add = sub.add_parser(
            "add", parents=[shared_fn()], formatter_class=raw_fmt,
            epilog=sub_epilog,
            help="Upsert or promote a contact in project/data/mail/contacts/<cat>.json",
        )
        p_add.add_argument("--name", type=str, required=True)
        for flags, dest in (
            (("--org",), "org"), (("--email", "--emails"), "email"),
            (("--phone", "--phones"), "phone"), (("--roles",), "roles"),
            (("--person-id",), "person_id"), (("--opsec-note",), "opsec_note"),
            (("--note",), "note"), (("--initial-subject",), "initial_subject"),
            (("--initial-body", "--initial-markdown"), "initial_body"),
            (("--slug",), "slug"), (("--key-override",), "key_override"),
            (("--extra-cc",), "extra_cc"), (("--thread-query",), "thread_query"),
        ):
            p_add.add_argument(*flags, dest=dest, type=str, default=sup)
        p_add.add_argument("--opsec-tier", type=int, default=sup)
        p_add.add_argument("--nda-signed", dest="nda_signed", action="store_true", default=sup)

    @staticmethod
    def _registerOutboundSubparsers(
        sub: Any,
        shared_fn: Callable[[], argparse.ArgumentParser],
        raw_fmt: Any,
        sub_epilog: Optional[str],
    ) -> None:
        """Register preview, stage, draft, nudge, and send subparsers."""
        sup = argparse.SUPPRESS
        p_prev = sub.add_parser(
            "preview", parents=[shared_fn()], formatter_class=raw_fmt,
            epilog=sub_epilog,
            help="Render initial RFQ/outreach .txt/.html previews into out_rfqs/",
        )
        p_prev.add_argument("--limit", type=int, default=sup)
        p_prev.add_argument("--overwrite", action="store_true", default=sup)

        p_stage = sub.add_parser(
            "stage", parents=[shared_fn()], formatter_class=raw_fmt,
            epilog=sub_epilog,
            help="Stage cold initial RFQs & outreach drafts into [Gmail]/Drafts",
        )
        p_stage.add_argument("--limit", type=int, default=sup)
        p_stage.add_argument("--force-restage", action="store_true", default=sup)

        p_draft = sub.add_parser(
            "draft", parents=[shared_fn()], formatter_class=raw_fmt,
            epilog=sub_epilog,
            help="Stage validated reply drafts, quotes & summaries from draft_output.json",
        )
        p_draft.add_argument("draft_file_pos", nargs="?", default=sup)
        p_draft.add_argument("--draft-file", dest="draft_file", type=str, default=sup)
        p_draft.add_argument("--overwrite", action="store_true", default=sup)
        p_draft.add_argument(
            "--emit-email-draft", dest="emit_email_draft", action="store_true", default=sup
        )
        p_draft.add_argument(
            "--email-draft-out", dest="email_draft_out", type=str, default=sup
        )

        p_nudge = sub.add_parser(
            "nudge", parents=[shared_fn()], formatter_class=raw_fmt,
            epilog=sub_epilog,
            help="Stage polite follow-up drafts on stalled threads",
        )
        p_nudge.add_argument("--limit", type=int, default=sup)
        p_nudge.add_argument("--overwrite", action="store_true", default=sup)
        p_nudge.add_argument("--dry-run", dest="dry_run", action="store_true", default=sup)
        p_nudge.add_argument(
            "--emit-email-draft", dest="emit_email_draft", action="store_true", default=sup
        )
        p_nudge.add_argument(
            "--email-draft-out", dest="email_draft_out", type=str, default=sup
        )

        p_send = sub.add_parser(
            "send", parents=[shared_fn()], formatter_class=raw_fmt,
            epilog=sub_epilog,
            help="Transmit unsent initial/replacement emails via SMTP ('SEND <PROJECT>')",
        )
        p_send.add_argument("--limit", type=int, default=sup)

    @classmethod
    def buildParser(cls, vendor_epilog: str = "") -> argparse.ArgumentParser:
        """Build project-first CLI parser (rfq <project> <subcommand> [opts])."""
        live_deadline = catalog.PackageCatalog.defaultDeadline()
        top_epilog = (
            f"{cls.CLI_EPILOG.rstrip()}\n\n{vendor_epilog}\n"
            if vendor_epilog
            else cls.CLI_EPILOG
        )
        sub_epilog = f"\n{vendor_epilog}\n" if vendor_epilog else None
        raw_fmt = argparse.RawDescriptionHelpFormatter
        shared_fn = lambda: cls._buildSharedParser(live_deadline)

        parser = argparse.ArgumentParser(
            prog="rfq",
            description=(
                "MetaClaw Project-Agnostic RFQ, Phone Call & Multi-Category "
                "Correspondence Engine (v6.8)."
            ),
            epilog=top_epilog,
            formatter_class=raw_fmt,
            parents=[shared_fn()],
        )
        cls._setParserDefaults(parser)
        parser.add_argument(
            "project",
            type=str,
            help="Mandatory RFQ project slug (<project>/data/mail/rfq_config.json)",
        )
        sub = parser.add_subparsers(
            dest="subcommand",
            required=True,
            title="subcommands",
            metavar=(
                "{status,sync,calls,log,show,ack,add,watch,dmarc,preview,stage,"
                "draft,nudge,send,cockpit,prep-cycle,export-corpus,next-steps}"
            ),
        )
        cls._registerStatusSyncCalls(sub, shared_fn, raw_fmt, sub_epilog)
        cls._registerLogShowAck(sub, shared_fn, raw_fmt, sub_epilog)
        cls._registerAddSubparser(sub, shared_fn, raw_fmt, sub_epilog)
        cls._registerOutboundSubparsers(sub, shared_fn, raw_fmt, sub_epilog)
        CyclePackager.registerCli(parser, sub, shared_fn, raw_fmt, sub_epilog)
        status.WaveExporter.registerCli(sub, shared_fn, raw_fmt, sub_epilog)
        status.NextStepsCompiler.registerCli(sub, shared_fn, raw_fmt, sub_epilog)
        WatchCommand.registerCli(sub, shared_fn, raw_fmt, sub_epilog)
        DmarcRuaAnalyzer.registerCli(sub, shared_fn, raw_fmt, sub_epilog)
        return parser

    @classmethod
    def extractRoot(
        cls, argv: Sequence[str], default_root: Optional[Path] = None
    ) -> Path:
        """Extract --projects-root from argv or resolve default projects root."""
        for idx, tok in enumerate(argv):
            if tok == "--projects-root" and idx + 1 < len(argv):
                return Path(argv[idx + 1]).expanduser().resolve()
            if tok.startswith("--projects-root="):
                return Path(tok.split("=", 1)[1]).expanduser().resolve()
        base = (
            default_root
            if default_root is not None
            else cls._defaultProjectsRoot()
        )
        return Path(base).expanduser().resolve()

    @staticmethod
    def extractDataDir(argv: Sequence[str]) -> Optional[str]:
        """Extract --data-dir override from raw argv tokens when present."""
        for idx, tok in enumerate(argv):
            if tok == "--data-dir" and idx + 1 < len(argv):
                return argv[idx + 1]
            if tok.startswith("--data-dir="):
                return tok.split("=", 1)[1]
        return None

    @staticmethod
    def loadVendorEpilog(
        projects_root: Path,
        project_slug: str,
        explicit_data_dir: Optional[str] = None,
    ) -> str:
        """Load counterparty directory epilog text for --help when on disk."""
        try:
            paths = core.Paths(
                projects_root=projects_root,
                domain_project=project_slug,
                explicit_data_dir=explicit_data_dir,
            )
            if paths.missingFiles():
                return ""
            cfg = core.ProjectConfig.loadStrict(
                paths.configPath, domain_project=project_slug
            )
            renderer = message.HtmlRenderer(
                sender_email=cfg.gmail_user,
                signature_exact_matches=cfg.signature_exact_matches,
                signature_prefix_matches=cfg.signature_prefix_matches,
                ref_labels=(cfg.ref_label, "RFQ Reference", "Reference"),
            )
            pkg_cat = catalog.PackageCatalog(renderer=renderer, config=cfg)
            records = pkg_cat.buildMessages(
                paths.templatePath, paths.vendorsJsonPath
            )
            return catalog.PartyInspector.formatDirectory(
                records, project_slug=cfg.project_slug
            )
        except Exception:
            return ""

    @classmethod
    def extractPosTokens(cls, argv: Sequence[str]) -> List[str]:
        """Return positional tokens while skipping values bound to known flags."""
        pos: List[str] = []
        skip_next = False
        for tok in argv:
            if skip_next:
                skip_next = False
                continue
            if tok in ("-h", "--help"):
                continue
            if tok.startswith("--"):
                if "=" not in tok and tok in cls.FLAGS_TAKING_VALUE:
                    skip_next = True
                continue
            if tok.startswith("-") and len(tok) > 1:
                continue
            pos.append(tok)
        return pos

    @classmethod
    def failMissingProj(
        cls,
        projects_root: Path,
        bad_subcmd: Optional[str] = None,
        extra_reason: str = "",
    ) -> None:
        """Print discovered RFQ projects and exit with status 2 pre-disk."""
        discovered = core.Paths.discoverProjects(projects_root)
        proj_str = ", ".join(discovered) if discovered else "(none found)"
        sub_hint = bad_subcmd or "<subcommand>"
        lines = [
            f"usage: rfq <project> {{{','.join(cls.KNOWN_SUBCOMMANDS)}}} [options]",
            "",
        ]
        if extra_reason:
            lines.append(f"ERROR: {extra_reason}")
        elif bad_subcmd:
            lines.append(
                "ERROR: Missing mandatory <project> argument before "
                f"subcommand '{bad_subcmd}'."
            )
        else:
            lines.append(
                "ERROR: Missing mandatory <project> and <subcommand> arguments."
            )
        lines.append(f"  Discovered RFQ projects : {proj_str}")
        lines.append(f"  Did you mean: rfq <project> {sub_hint}?")
        if discovered:
            lines.append(
                f"  Example     : rfq {discovered[0]} {bad_subcmd or 'status'}"
            )
        print("\n".join(lines), file=sys.stderr)
        sys.exit(2)

    @classmethod
    def _reorderArgv(cls, argv: Sequence[str], first_pos: str) -> List[str]:
        """Move flags placed between project and subcommand after subcommand."""
        reordered: List[str] = []
        deferred: List[str] = []
        saw_project = False
        saw_subcmd = False
        i = 0
        while i < len(argv):
            tok = argv[i]
            if not saw_project and tok == first_pos:
                saw_project = True
                reordered.append(tok)
                i += 1
                continue
            if saw_project and not saw_subcmd:
                if tok in cls.KNOWN_SUBCOMMANDS:
                    saw_subcmd = True
                    reordered.append(tok)
                    reordered.extend(deferred)
                    deferred = []
                    i += 1
                    continue
                if tok.startswith("-"):
                    deferred.append(tok)
                    if (
                        "=" not in tok
                        and tok in cls.FLAGS_TAKING_VALUE
                        and i + 1 < len(argv)
                    ):
                        deferred.append(argv[i + 1])
                        i += 2
                        continue
                    i += 1
                    continue
            reordered.append(tok)
            i += 1
        reordered.extend(deferred)
        return reordered

    @classmethod
    def _normalizeNextStepsArgv(
        cls, argv: Sequence[str], projects_root: Path
    ) -> List[str]:
        """Normalize 'next-steps --project slug' while guarding legacy cmds."""
        if not any(t == "--project" or t.startswith("--project=") for t in argv):
            return list(argv)
        cleaned, proj_val, idx = [], "", 0
        while idx < len(argv):
            tok = argv[idx]
            if tok == "--project" or tok.startswith("--project="):
                if tok == "--project":
                    proj_val = argv[idx + 1].strip() if idx + 1 < len(argv) else ""
                    idx += 2
                else:
                    proj_val = tok.split("=", 1)[1].strip()
                    idx += 1
                if not proj_val or proj_val.startswith("-"):
                    cls.failMissingProj(projects_root, bad_subcmd="next-steps")
                continue
            cleaned.append(tok)
            idx += 1
        pos = cls.extractPosTokens(cleaned)
        if "next-steps" not in pos:
            cls.failMissingProj(
                projects_root,
                extra_reason="'--project' flag was retired in v6.0; pass <project> as the first positional argument.",
            )
        if pos[0] == "next-steps":
            cleaned.insert(cleaned.index("next-steps"), proj_val)
        elif pos[0] != proj_val:
            cls.failMissingProj(
                projects_root,
                extra_reason=f"Conflicting project '{pos[0]}' and --project '{proj_val}'.",
            )
        return cleaned

    @classmethod
    def parseArgs(
        cls,
        raw_argv: Optional[Sequence[str]] = None,
        default_root: Optional[Path] = None,
    ) -> argparse.Namespace:
        """Validate mandatory positional project and parse all CLI flags."""
        synced = CyclePackager.syncCliFlags(cls.KNOWN_SUBCOMMANDS, cls.FLAGS_TAKING_VALUE)
        synced = status.WaveExporter.syncCliFlags(synced, cls.FLAGS_TAKING_VALUE)
        synced = status.NextStepsCompiler.syncCliFlags(synced, cls.FLAGS_TAKING_VALUE)
        synced = WatchCommand.syncCliFlags(synced, cls.FLAGS_TAKING_VALUE)
        cls.KNOWN_SUBCOMMANDS = DmarcRuaAnalyzer.syncCliFlags(synced, cls.FLAGS_TAKING_VALUE)
        raw_list = list(sys.argv[1:] if raw_argv is None else raw_argv)
        projects_root = cls.extractRoot(raw_list, default_root=default_root)
        explicit_data_dir = cls.extractDataDir(raw_list)
        has_help = any(tok in ("-h", "--help") for tok in raw_list)
        has_stalled = any(tok == "--stalled" or tok.startswith("--stalled=") for tok in raw_list)
        if not raw_list:
            cls.failMissingProj(projects_root)
        if has_help and len(raw_list) == 1:
            cls.buildParser().print_help()
            sys.exit(0)
        argv = cls._normalizeNextStepsArgv(raw_list, projects_root)
        pos_tokens = cls.extractPosTokens(argv)
        if not pos_tokens:
            if has_help:
                cls.buildParser().print_help()
                sys.exit(0)
            cls.failMissingProj(projects_root)
        first_pos = pos_tokens[0]
        injected_dmarc = first_pos in DmarcRuaAnalyzer.CLI_SUBCOMMANDS
        if injected_dmarc:
            argv = list(argv)
            argv.insert(argv.index(first_pos), "_dmarc")
            first_pos = "_dmarc"
        elif first_pos in cls.KNOWN_SUBCOMMANDS:
            cls.failMissingProj(projects_root, bad_subcmd=first_pos)
        vendor_epilog = (
            cls.loadVendorEpilog(projects_root, first_pos, explicit_data_dir)
            if (has_help and not injected_dmarc)
            else ""
        )
        ns = cls.buildParser(vendor_epilog=vendor_epilog).parse_args(cls._reorderArgv(argv, first_pos))
        if injected_dmarc:
            ns.project = None
        if ns.subcommand == "next-steps":
            ns.next_steps_project = ns.project
            if not has_stalled:
                ns.stalled = status.NextStepsCompiler.DEFAULT_STALLED_DAYS
        return ns
