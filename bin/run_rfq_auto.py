#!/usr/bin/env python3
"""Zero-CWD CLI entrypoint for the human-gated RFQ Sync-to-Gemini-to-Draft pipeline."""

import argparse
import inspect
from pathlib import Path
import sys
from typing import Any, Callable, Dict, Optional, Sequence

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
PROJECTS_ROOT = PROJECT_ROOT.parent
RFQ_LIB_PYTHON = PROJECT_ROOT / "lib" / "python"
COMMON_LIB_PYTHON = PROJECTS_ROOT / "core" / "lib" / "python"

for _lib_dir in (COMMON_LIB_PYTHON, RFQ_LIB_PYTHON):
    if _lib_dir.is_dir() and str(_lib_dir) not in sys.path:
        sys.path.insert(0, str(_lib_dir))

from mxy.core import workspace  # AtomicFileWriter
from mxy.mail import cli  # CyclePackager, CycleRunner
from mxy.mail import core  # Paths, ProjectConfig


def buildParser() -> argparse.ArgumentParser:
    """Build project-first CLI argument parser for run_rfq_auto.py."""
    parser = argparse.ArgumentParser(
        prog="run_rfq_auto.py",
        description=(
            "Automated human-gated RFQ sync, Gemini enqueue, and Gmail "
            "Drafts CLI."
        ),
    )
    parser.add_argument(
        "project_pos",
        nargs="?",
        default="",
        metavar="project",
        help="Target RFQ project slug (for example hcip or hays75)",
    )
    parser.add_argument(
        "--project",
        dest="project_opt",
        type=str,
        default="",
        help="Explicit target RFQ project slug for BorgWebServer CLI actions",
    )
    parser.add_argument(
        "--projects-root",
        type=str,
        default=None,
        help="Explicit workspace projects root directory override",
    )
    parser.add_argument(
        "--data-dir",
        type=str,
        default=None,
        help="Explicit campaign data/rfq directory override",
    )
    parser.add_argument(
        "--bridge-url",
        type=str,
        default=cli.CycleRunner.DEFAULT_BRIDGE_URL,
        help="Loopback companion bridge base URL (default: http://127.0.0.1:8766)",
    )
    _addModeFlags(parser)
    _addRuntimeFlags(parser)
    return parser


def _addModeFlags(parser: argparse.ArgumentParser) -> None:
    """Attach sync, enqueue, tier, watch, draft, and cockpit action flags."""
    parser.add_argument(
        "--sync",
        action="store_true",
        help="Run 4-pass Gmail IMAP thread sync before packaging cycle",
    )
    parser.add_argument(
        "--enqueue",
        action="store_true",
        help="POST HIGH-gear ATTACH spec to loopback composer-queue when actionable",
    )
    parser.add_argument(
        "--no-enqueue",
        action="store_true",
        help="Package cycle without POSTing to loopback composer-queue",
    )
    parser.add_argument(
        "--tier",
        type=str,
        default=cli.CyclePackager.DEFAULT_TIER,
        help="Gemini routing tier: standard (4 Neon HIGH) or frontier (4 Carbon HIGH)",
    )
    parser.add_argument(
        "--await-ingest",
        action="store_true",
        help="Poll draft_output.json mtime/SHA-256 until settled and stage drafts",
    )
    parser.add_argument(
        "--apply-draft",
        action="store_true",
        help="Validate existing draft_output.json pre-IMAP and stage Gmail Drafts",
    )
    parser.add_argument(
        "--refresh-cockpit",
        action="store_true",
        help="Refresh STATUS_DASHBOARD.md and Gate-1 cockpit_summary.json",
    )


def _addRuntimeFlags(parser: argparse.ArgumentParser) -> None:
    """Attach draft path, RBAC role, timeout, dry-run, and receipt flags."""
    parser.add_argument(
        "--draft-file",
        type=str,
        default=None,
        help="Explicit draft JSON or Mode B capture file path",
    )
    parser.add_argument(
        "--role",
        type=str,
        default="root",
        help="Cockpit projection role: root, family, or advisor (default: root)",
    )
    parser.add_argument(
        "--stalled",
        type=int,
        default=5,
        help="Days without reply before marking a delivered thread stalled",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Re-stage Gmail drafts even if SHA-256 or target draft exists",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=cli.CycleRunner.DEFAULT_TIMEOUT_SEC,
        help="Maximum seconds to wait in --await-ingest mode (default: 600)",
    )
    parser.add_argument(
        "--poll-interval",
        type=float,
        default=cli.CycleRunner.DEFAULT_POLL_SEC,
        help="Polling interval in seconds for --await-ingest mode (default: 2.0)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate campaign, cycle, or draft offline without IMAP or bridge IO",
    )
    parser.add_argument(
        "--output",
        type=str,
        default=None,
        help="Optional file path to persist the JSON run receipt",
    )


def parseArgs(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    """Parse CLI arguments and enforce mandatory project slug with exit code 2."""
    tokens = list(sys.argv[1:] if argv is None else argv)
    if not tokens:
        print(
            "ERROR: Missing mandatory project argument. "
            "Usage: run_rfq_auto.py <project> [options]",
            file=sys.stderr,
        )
        raise SystemExit(2)
    args = buildParser().parse_args(tokens)
    pos = str(args.project_pos or "").strip()
    opt = str(args.project_opt or "").strip()
    if pos and opt and pos != opt:
        print(
            f"ERROR: Conflicting project arguments: positional {pos!r} "
            f"vs --project {opt!r}.",
            file=sys.stderr,
        )
        raise SystemExit(2)
    project = pos or opt
    if not project or project.startswith("-"):
        print(
            "ERROR: Mandatory project slug is required before running "
            "RFQ auto pipeline.",
            file=sys.stderr,
        )
        raise SystemExit(2)
    try:
        t_spec = cli.CyclePackager.resolveTierSpec(args.tier)
    except ValueError as tier_err:
        print(f"ERROR: {tier_err}", file=sys.stderr)
        raise SystemExit(2)
    args.tier = t_spec["tier"]
    args.project = project
    return args


def _resolveEnqueueFlag(args: argparse.Namespace) -> bool:
    """Determine whether composer-queue POST enqueue is enabled for args."""
    if args.no_enqueue:
        return False
    if args.enqueue or args.await_ingest:
        return True
    if args.apply_draft or args.refresh_cockpit:
        return False
    return True


def _writeReceiptJson(target: Path, payload: Dict[str, Any]) -> None:
    """Write JSON run receipt atomically via mxy.core.workspace."""
    raw_writer = workspace.AtomicFileWriter
    writer_cls = getattr(raw_writer, "AtomicFileWriter", raw_writer)
    write_fn = getattr(writer_cls, "writeJsonAtomic", None) or getattr(
        writer_cls, "write_json_atomic"
    )
    write_fn(target, payload)


def _emitStdoutReceipts(
    paths: core.Paths, result: Dict[str, Any], receipt_out: Optional[str]
) -> None:
    """Print workspace-relative run summary and output path receipts."""
    tier_lbl = result.get("tier") or cli.CyclePackager.DEFAULT_TIER
    print(
        f"RFQ Auto Pipeline ({result['project_slug']}): "
        f"status={result['status']} "
        f"tier={tier_lbl} "
        f"actionable={result.get('actionable_count', 0)} "
        f"staged={result.get('draft_staged', False)}"
    )
    out_paths: Dict[str, str] = dict(result.get("output_paths") or {})
    if receipt_out:
        target = Path(receipt_out).expanduser().resolve()
        _writeReceiptJson(target, result)
        out_paths["receipt_json_path"] = paths.formatRel(target)
    primary_printed = False
    for label, rel_p in out_paths.items():
        if not primary_printed:
            print(f"Output: {rel_p}")
            primary_printed = True
        print(f"  {label}: {rel_p}")


def run(
    argv: Optional[Sequence[str]] = None,
    runner_factory: Optional[
        Callable[[core.Paths, core.ProjectConfig], cli.CycleRunner]
    ] = None,
) -> int:
    """Execute validated RFQ auto pipeline CLI command and return exit code."""
    args = parseArgs(argv)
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
    missing = paths.missingFiles()
    if missing:
        miss_str = ", ".join(paths.formatRel(p) for p in missing)
        print(
            f"ERROR: Incomplete or unknown RFQ project {args.project!r} "
            f"(missing: {miss_str}).",
            file=sys.stderr,
        )
        return 2
    try:
        cfg = core.ProjectConfig.loadStrict(
            paths.configPath, domain_project=args.project
        )
        runner = (
            runner_factory(paths, cfg)
            if runner_factory is not None
            else cli.CycleRunner(paths, config=cfg, bridge_url=args.bridge_url)
        )
        draft_p = paths.resolveDraftFile(args.draft_file) if args.draft_file else None
        run_kw: Dict[str, Any] = {
            "run_sync": bool(args.sync),
            "enqueue": _resolveEnqueueFlag(args),
            "await_ingest": bool(args.await_ingest),
            "apply_draft": bool(args.apply_draft),
            "refresh_cockpit": bool(args.refresh_cockpit),
            "draft_file": draft_p,
            "overwrite": bool(args.overwrite),
            "dry_run": bool(args.dry_run),
            "role": str(args.role or "root"),
            "stalled_days": max(1, int(args.stalled)),
            "timeout_sec": float(args.timeout),
            "poll_interval_sec": float(args.poll_interval),
        }
        params = inspect.signature(runner.runCycle).parameters
        if "tier" in params or any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
        ):
            run_kw["tier"] = args.tier
        result = runner.runCycle(**run_kw)
    except (FileNotFoundError, PermissionError, ValueError) as val_err:
        print(f"ERROR: {val_err}", file=sys.stderr)
        return 2
    except (RuntimeError, TimeoutError, OSError) as run_err:
        print(f"ERROR: {run_err}", file=sys.stderr)
        return 1

    _emitStdoutReceipts(paths, result, args.output)
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Entrypoint wrapper for run_rfq_auto.py."""
    return run(argv)


if __name__ == "__main__":
    raise SystemExit(main())
