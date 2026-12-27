"""Dynamic PEP 549 and PEP 562 class loader for mxy.mail.dispatch."""

from pathlib import Path
import pkgutil
import sys
from typing import List

_COMMON_LIB = (
    Path(__file__).resolve().parents[6] / "core" / "lib" / "python"
)
if _COMMON_LIB.is_dir() and str(_COMMON_LIB) not in sys.path:
    sys.path.insert(0, str(_COMMON_LIB))

from mxy.core import workspace as _workspace  # PackageExports

__path__ = pkgutil.extend_path(__path__, __name__)
__all__: List[str] = []

__all__, __getattr__, __dir__ = _workspace.PackageExports.bindPackage(
    __name__, __path__, globals(), eager=False
)
