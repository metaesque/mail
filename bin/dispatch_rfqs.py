#!/usr/bin/env python3
"""Zero-CWD CLI entrypoint for the project-isolated RFQ and outreach engine."""

import argparse
from pathlib import Path
import sys
from typing import Optional, Sequence, Set, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
PROJECTS_ROOT_DEFAULT = PROJECT_ROOT.parent
LIB_PYTHON_DIR = PROJECT_ROOT / "lib" / "python"
COMMON_LIB_DIR = PROJECTS_ROOT_DEFAULT / "core" / "lib" / "python"

for _lib_dir in (COMMON_LIB_DIR, LIB_PYTHON_DIR):
    if _lib_dir.is_dir() and str(_lib_dir) not in sys.path:
        sys.path.insert(0, str(_lib_dir))

from mxy.mail import cli  # Dispatcher, Parser, Router

IMAP_HOST = cli.Dispatcher.IMAP_HOST
IMAP_PORT_SSL = cli.Dispatcher.IMAP_PORT_SSL
SMTP_HOST = cli.Dispatcher.SMTP_HOST
SMTP_PORT_SSL = cli.Dispatcher.SMTP_PORT_SSL
SOCKET_TIMEOUT_SEC = cli.Dispatcher.SOCKET_TIMEOUT_SEC

KNOWN_SUBCOMMANDS: Tuple[str, ...] = cli.Parser.BASE_SUBCOMMANDS
FLAGS_TAKING_VALUE: Set[str] = set(cli.Parser.FLAGS_TAKING_VALUE)
CLI_EPILOG: str = cli.Parser.CLI_EPILOG


def buildCliParser(vendor_epilog: str = "") -> argparse.ArgumentParser:
    """Build project-first CLI parser via cli.Parser."""
    return cli.Parser.buildParser(vendor_epilog=vendor_epilog)


def parseCliArgs(
    raw_argv: Optional[Sequence[str]] = None,
) -> argparse.Namespace:
    """Validate mandatory positional project slug and parse all CLI flags."""
    global KNOWN_SUBCOMMANDS
    args = cli.Parser.parseArgs(raw_argv, default_root=PROJECTS_ROOT_DEFAULT)
    KNOWN_SUBCOMMANDS = cli.Parser.KNOWN_SUBCOMMANDS
    FLAGS_TAKING_VALUE.update(cli.Parser.FLAGS_TAKING_VALUE)
    return args


def main(raw_argv: Optional[Sequence[str]] = None) -> None:
    """Execute categorized or legacy mail CLI workflow via Router."""
    rc = cli.Router(
        default_root=PROJECTS_ROOT_DEFAULT,
        allow_empty_help=False,
    ).run(raw_argv, exe_path=str(Path(__file__).resolve()))
    if rc != 0:
        sys.exit(rc)


if __name__ == "__main__":
    main()
