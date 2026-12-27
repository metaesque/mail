#!/usr/bin/env python3
"""Zero-CWD CLI entrypoint for the MetaComm multi-channel switchboard and hub."""

from pathlib import Path
import sys
from typing import Optional, Sequence

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
PROJECTS_ROOT = PROJECT_ROOT.parent
RFQ_LIB_PYTHON = PROJECT_ROOT / "lib" / "python"
COMMON_LIB_PYTHON = PROJECTS_ROOT / "core" / "lib" / "python"

for _lib_dir in (COMMON_LIB_PYTHON, RFQ_LIB_PYTHON):
    if _lib_dir.is_dir() and str(_lib_dir) not in sys.path:
        sys.path.insert(0, str(_lib_dir))

from mxy.mail import cli  # HubRunner


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Run cli.HubRunner with zero current-working-directory assumptions."""
    return cli.HubRunner.run(argv)


if __name__ == "__main__":
    raise SystemExit(main())
