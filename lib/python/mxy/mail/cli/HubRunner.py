"""Zero-CWD CLI parser and subcommand dispatcher for the MetaComm hub."""

import argparse
import json
from pathlib import Path
import sys
from typing import Any, Callable, Dict, Optional, Sequence

from mxy.core import workspace  # AtomicFileWriter
from mxy.mail import catalog  # ContactDir, ProfileCatalog
from mxy.mail import core  # Paths, ProjectConfig
from mxy.mail import hub  # Adapter, ChatAdapter, MessageEnvelope, Server, ThreadRouter, WebAdapter


class HubRunner:
    """Executes project-isolated MetaComm switchboard and profile commands."""

    SUBCOMMANDS = (
        "contacts",
        "profiles",
        "ingest",
        "threads",
        "stage-reply",
        "approve-reply",
        "serve",
    )

    @staticmethod
    def _buildSharedParser() -> argparse.ArgumentParser:
        """Build shared parent parser for workspace root and receipt flags."""
        shared = argparse.ArgumentParser(add_help=False)
        shared.add_argument(
            "--projects-root",
            type=str,
            default=None,
            help="Explicit path to workspace projects root directory",
        )
        shared.add_argument(
            "--data-dir",
            type=str,
            default=None,
            help="Explicit path to project data/rfq directory",
        )
        shared.add_argument(
            "--output",
            type=str,
            default=None,
            help="Optional JSON receipt output file path",
        )
        return shared

    @classmethod
    def _registerCatalogSubparsers(cls, sub: Any) -> None:
        """Attach contacts and profiles subparsers to sub."""
        p_contacts = sub.add_parser(
            "contacts",
            parents=[cls._buildSharedParser()],
            help="Inspect or update unified multi-channel contact handles",
        )
        p_contacts.add_argument("--contact-key", type=str, default="")
        p_contacts.add_argument("--channel", type=str, default="")
        p_contacts.add_argument("--handle", type=str, default="")
        p_contacts.add_argument("--preferred-channel", type=str, default="")
        p_contacts.add_argument("--profile", type=str, default="")

        p_profiles = sub.add_parser(
            "profiles",
            parents=[cls._buildSharedParser()],
            help="List campaign profiles or render a profile draft preview",
        )
        p_profiles.add_argument("--profile", type=str, default="")
        p_profiles.add_argument("--contact-key", type=str, default="")
        p_profiles.add_argument("--vars-json", type=str, default="")

    @classmethod
    def _registerRouterSubparsers(cls, sub: Any) -> None:
        """Attach ingest, threads, stage-reply, and approve-reply subparsers."""
        p_ingest = sub.add_parser(
            "ingest",
            parents=[cls._buildSharedParser()],
            help="Ingest an OpenClaw inbound message webhook JSON or payload",
        )
        p_ingest.add_argument("--channel", type=str, required=True)
        p_ingest.add_argument("--payload-file", type=str, default="")
        p_ingest.add_argument("--sender", type=str, default="")
        p_ingest.add_argument("--body", type=str, default="")
        p_ingest.add_argument("--external-id", type=str, default="")
        p_ingest.add_argument("--subject", type=str, default="")

        p_threads = sub.add_parser(
            "threads",
            parents=[cls._buildSharedParser()],
            help="List unified per-recipient threads or inspect one thread",
        )
        p_threads.add_argument("--contact-key", type=str, default="")
        p_threads.add_argument("--include-quarantined", action="store_true")

        p_stage = sub.add_parser(
            "stage-reply",
            parents=[cls._buildSharedParser()],
            help="Validate OPSEC and stage a PENDING_APPROVAL reply",
        )
        p_stage.add_argument("--contact-key", type=str, required=True)
        p_stage.add_argument("--body", type=str, required=True)
        p_stage.add_argument("--subject", type=str, default="")
        p_stage.add_argument("--channel", type=str, default="")
        p_stage.add_argument("--profile", type=str, default="")

        p_approve = sub.add_parser(
            "approve-reply",
            parents=[cls._buildSharedParser()],
            help="Approve and dispatch a staged outbound reply by stage_id",
        )
        p_approve.add_argument("--stage-id", type=str, required=True)
        p_approve.add_argument("--approved-by", type=str, default="operator")

    @classmethod
    def _registerServeSubparser(cls, sub: Any) -> None:
        """Attach serve subparser mounting hub.Server on BorgWebServer."""
        p_serve = sub.add_parser(
            "serve",
            parents=[cls._buildSharedParser()],
            help="Mount hub.Server on BorgWebServer HTTP listener",
        )
        p_serve.add_argument("--host", type=str, default="127.0.0.1")
        p_serve.add_argument(
            "--port", type=int, default=hub.Server.resolvePort()
        )
        p_serve.add_argument("--webhook-secret", type=str, default="")
        p_serve.add_argument("--dry-run", action="store_true")

    @classmethod
    def buildParser(cls) -> argparse.ArgumentParser:
        """Build project-first CLI parser for mail_hub.py."""
        parser = argparse.ArgumentParser(
            prog="mail_hub.py",
            description=(
                "Project-isolated MetaComm multi-channel switchboard CLI."
            ),
        )
        parser.add_argument(
            "project",
            type=str,
            help="Mandatory target project slug (for example hcip or hays75)",
        )
        sub = parser.add_subparsers(dest="subcommand", required=True)
        cls._registerCatalogSubparsers(sub)
        cls._registerRouterSubparsers(sub)
        cls._registerServeSubparser(sub)
        return parser

    @classmethod
    def parseArgs(
        cls, argv: Optional[Sequence[str]] = None
    ) -> argparse.Namespace:
        """Validate mandatory positional project slug before parsing flags."""
        tokens = list(sys.argv[1:] if argv is None else argv)
        if not tokens:
            print(
                "ERROR: Missing mandatory positional project argument.",
                file=sys.stderr,
            )
            raise SystemExit(2)
        first = tokens[0].strip()
        if first in ("-h", "--help"):
            cls.buildParser().parse_args(tokens)
            raise SystemExit(0)
        if first.startswith("-") or first in cls.SUBCOMMANDS:
            print(
                "ERROR: First positional argument must be project slug, "
                f"got {first!r}.",
                file=sys.stderr,
            )
            raise SystemExit(2)
        return cls.buildParser().parse_args(tokens)

    @staticmethod
    def buildHubAdapter(
        paths: core.Paths,
        cfg: core.ProjectConfig,
        gchat_webhook_url: str = "",
    ) -> hub.Adapter:
        """Instantiate ChatAdapter when configured, else WebAdapter."""
        kind = hub.Adapter.selectAdapterKind(cfg.gmail_user)
        if kind == "google_chat_workspace" and gchat_webhook_url.strip():
            return hub.ChatAdapter(
                paths,
                account_email=cfg.gmail_user,
                webhook_url=gchat_webhook_url.strip(),
                config=cfg,
            )
        return hub.WebAdapter(paths, account_email=cfg.gmail_user)

    @staticmethod
    def _resolvePathAttr(obj: Any, attr_name: str) -> Path:
        """Return Path from a property or zero-arg method on obj."""
        val = getattr(obj, attr_name)
        return Path(val() if callable(val) else val)

    @staticmethod
    def _writeReceipt(
        paths: core.Paths,
        target: Path,
        payload: Optional[Dict[str, Any]] = None,
    ) -> Path:
        """Persist optional JSON payload and print workspace-relative receipt."""
        if payload is not None:
            afw_obj = getattr(workspace, "AtomicFileWriter")
            writer = getattr(afw_obj, "AtomicFileWriter", afw_obj)
            writer.write_json_atomic(target, payload)
        print(f"Output: {paths.formatRel(target)}")
        return target

    @classmethod
    def _runContactsCommand(
        cls,
        args: argparse.Namespace,
        paths: core.Paths,
        directory: catalog.ContactDir,
    ) -> int:
        """Execute contacts inspection or handle-upsert subcommand."""
        if args.contact_key and args.channel and args.handle:
            entry = directory.upsertHandles(
                contact_key=args.contact_key,
                handles={args.channel: [args.handle]},
                preferred_channel=args.preferred_channel or None,
                campaign_profile=args.profile or None,
            )
            print(
                f"Updated contact {entry['key']} "
                f"(preferred={entry['preferred_channel']})"
            )
            cls._writeReceipt(
                paths, cls._resolvePathAttr(directory, "handlesPath")
            )
            return 0

        compiled = directory.buildDir()
        out_p = (
            Path(args.output).expanduser().resolve()
            if args.output
            else (
                paths.domain_rfq_dir / "metacomm" / "contacts_snapshot.json"
            )
        )
        print(f"Unified contacts loaded: {len(compiled)}")
        cls._writeReceipt(paths, out_p, {"contacts": compiled})
        return 0

    @classmethod
    def _runProfilesCommand(
        cls,
        args: argparse.Namespace,
        paths: core.Paths,
        directory: catalog.ContactDir,
        profiles: catalog.ProfileCatalog,
    ) -> int:
        """Execute campaign profiles list or draft preview subcommand."""
        loaded = profiles.loadProfiles()
        if args.profile and args.contact_key:
            contact_map = directory.buildDir()
            if args.contact_key not in contact_map:
                raise ValueError(f"Unknown contact_key: {args.contact_key!r}")
            extra_vars = (
                json.loads(args.vars_json) if args.vars_json.strip() else {}
            )
            draft = profiles.renderDraft(
                args.profile,
                contact_map[args.contact_key],
                variables=extra_vars,
            )
            out_p = (
                Path(args.output).expanduser().resolve()
                if args.output
                else (
                    paths.domain_rfq_dir
                    / "metacomm"
                    / "rendered_profile_draft.json"
                )
            )
            print(
                f"Rendered profile {draft['profile_id']} "
                f"for {args.contact_key}"
            )
            cls._writeReceipt(paths, out_p, draft)
            return 0

        out_p = (
            Path(args.output).expanduser().resolve()
            if args.output
            else (
                paths.domain_rfq_dir / "metacomm" / "profiles_snapshot.json"
            )
        )
        print(f"Campaign profiles available: {', '.join(sorted(loaded))}")
        cls._writeReceipt(paths, out_p, {"profiles": loaded})
        return 0

    @classmethod
    def _runIngestOrThreads(
        cls,
        args: argparse.Namespace,
        paths: core.Paths,
        router: hub.ThreadRouter,
        hub_adapter: hub.Adapter,
    ) -> int:
        """Execute ingest or threads MetaComm router subcommand."""
        if args.subcommand == "ingest":
            if args.payload_file:
                p_file = Path(args.payload_file).expanduser().resolve()
                payload = json.loads(p_file.read_text(encoding="utf-8"))
            else:
                payload = {
                    "from": args.sender,
                    "body": args.body,
                    "external_id": args.external_id,
                    "subject": args.subject,
                }
            res = router.ingestInbound(args.channel, payload)
            if not res["duplicate"] and not res["quarantined"]:
                env = hub.MessageEnvelope.fromDict(res["envelope"])
                c_meta = router.directory.buildDir().get(env.contact_key)
                hub_adapter.publishEnvelope(env, contact=c_meta)
            print(f"Ingest status={res['status']} thread={res['thread_key']}")
            cls._writeReceipt(
                paths, cls._resolvePathAttr(router, "ledgerPath")
            )
            return 0

        if args.contact_key:
            data: Dict[str, Any] = {
                "thread": router.getThread(args.contact_key)
            }
        else:
            items = router.listThreads(
                include_quarantined=bool(args.include_quarantined)
            )
            data = {"threads": items, "count": len(items)}
        out_p = (
            Path(args.output).expanduser().resolve()
            if args.output
            else (paths.domain_rfq_dir / "metacomm" / "threads_snapshot.json")
        )
        print(f"Exported MetaComm threads snapshot ({paths.domain_project})")
        cls._writeReceipt(paths, out_p, data)
        return 0

    @classmethod
    def _runStageOrApprove(
        cls,
        args: argparse.Namespace,
        paths: core.Paths,
        router: hub.ThreadRouter,
        hub_adapter: hub.Adapter,
    ) -> int:
        """Execute stage-reply or approve-reply MetaComm router subcommand."""
        if args.subcommand == "stage-reply":
            staged = router.stageOutbound(
                contact_key=args.contact_key,
                body=args.body,
                subject=args.subject,
                channel=args.channel or None,
                profile_id=args.profile or None,
            )
            print(
                f"Staged reply {staged['stage_id']} -> "
                f"{staged['channel']} ({staged['recipient_handle']})"
            )
            cls._writeReceipt(
                paths, cls._resolvePathAttr(router, "stagingPath")
            )
            return 0

        approved = router.approveOutbound(
            stage_id=args.stage_id, approved_by=args.approved_by
        )
        if approved["status"] == "sent" and approved.get("envelope"):
            env = hub.MessageEnvelope.fromDict(approved["envelope"])
            c_meta = router.directory.buildDir().get(env.contact_key)
            hub_adapter.publishEnvelope(env, contact=c_meta)
        print(f"Approve status={approved['status']} stage_id={args.stage_id}")
        cls._writeReceipt(paths, cls._resolvePathAttr(router, "stagingPath"))
        return 0

    @classmethod
    def _runServeCommand(
        cls,
        args: argparse.Namespace,
        paths: core.Paths,
        cfg: core.ProjectConfig,
        router: hub.ThreadRouter,
        hub_adapter: hub.Adapter,
    ) -> int:
        """Run hub.Server in dry-run manifest mode or blocking HTTP listener."""
        server = hub.Server(
            paths,
            config=cfg,
            router=router,
            hub_adapter=hub_adapter,
            webhook_secret=args.webhook_secret,
        )
        if args.dry_run:
            out_p = (
                Path(args.output).expanduser().resolve()
                if args.output
                else (
                    paths.domain_rfq_dir / "metacomm" / "server_manifest.json"
                )
            )
            info = {
                "project": cfg.project_slug,
                "host": args.host,
                "port": args.port,
                "adapter": hub_adapter.adapterKind,
                "healthz": server.borg.build_healthz(),
            }
            print(f"Verified MetacommServer on http://{args.host}:{args.port}")
            cls._writeReceipt(paths, out_p, info)
            return 0

        httpd = server.createHttpServer(host=args.host, port=args.port)
        print(
            f"Serving MetaComm Hub ({cfg.project_slug}) on "
            f"http://{args.host}:{args.port}"
        )
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            httpd.server_close()
        return 0

    @classmethod
    def run(
        cls,
        argv: Optional[Sequence[str]] = None,
        outbound_sender: Optional[
            Callable[[hub.MessageEnvelope, Dict[str, Any]], Optional[str]]
        ] = None,
    ) -> int:
        """Execute MetaComm CLI command and return POSIX exit code."""
        args = cls.parseArgs(argv)
        proj_root = (
            Path(args.projects_root).expanduser().resolve()
            if args.projects_root
            else None
        )
        paths = core.Paths(
            projects_root=proj_root,
            domain_project=args.project,
            explicit_data_dir=args.data_dir,
        )
        cfg_path = cls._resolvePathAttr(paths, "configPath")
        try:
            cfg = core.ProjectConfig.load(
                cfg_path, domain_project=paths.domain_project
            )
            directory = catalog.ContactDir(paths, config=cfg)
            profiles = catalog.ProfileCatalog(paths, config=cfg)
            router = hub.ThreadRouter(
                paths,
                config=cfg,
                directory=directory,
                profiles=profiles,
                outbound_sender=outbound_sender,
            )
            hub_adapter = cls.buildHubAdapter(paths, cfg)

            if args.subcommand == "contacts":
                return cls._runContactsCommand(args, paths, directory)
            if args.subcommand == "profiles":
                return cls._runProfilesCommand(
                    args, paths, directory, profiles
                )
            if args.subcommand in ("ingest", "threads"):
                return cls._runIngestOrThreads(
                    args, paths, router, hub_adapter
                )
            if args.subcommand in ("stage-reply", "approve-reply"):
                return cls._runStageOrApprove(args, paths, router, hub_adapter)
            return cls._runServeCommand(args, paths, cfg, router, hub_adapter)
        except (
            FileNotFoundError,
            KeyError,
            PermissionError,
            ValueError,
        ) as err:
            print(f"ERROR: {err}", file=sys.stderr)
            return 2
