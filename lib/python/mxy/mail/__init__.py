"""Dynamic PEP 549 and PEP 562 lazy subpackage loader for mxy.mail."""

import importlib
from pathlib import Path
import pkgutil
import sys
from typing import Any, List

_COMMON_LIB = (
    Path(__file__).resolve().parents[5] / "core" / "lib" / "python"
)
if _COMMON_LIB.is_dir() and str(_COMMON_LIB) not in sys.path:
    sys.path.insert(0, str(_COMMON_LIB))

from mxy.core import workspace as _workspace  # PackageExports

__path__ = pkgutil.extend_path(__path__, __name__)
__all__: List[str] = []

_exports_all, _pkg_getattr, _pkg_dir = _workspace.PackageExports.bindPackage(
    __name__, __path__, globals(), eager=False
)
__all__ = _exports_all


def _discoverSubpackages() -> List[str]:
    """Return sorted public subpackage names present inside mxy.mail."""
    subpkgs: List[str] = []
    for _finder, mod_name, is_pkg in pkgutil.iter_modules(__path__):
        if not is_pkg or mod_name.startswith(("_", "Test")):
            continue
        if mod_name not in subpkgs:
            subpkgs.append(mod_name)
    subpkgs.sort()
    return subpkgs


def __getattr__(name: str) -> Any:
    """Lazily resolve mxy.mail subpackages and bound package exports."""
    if name in _discoverSubpackages():
        mod = importlib.import_module(f"{__name__}.{name}")
        globals()[name] = mod
        return mod
    return _pkg_getattr(name)


def __dir__() -> List[str]:
    """Return sorted globals merged with discovered mxy.mail subpackages."""
    return sorted(set(_pkg_dir()) | set(_discoverSubpackages()))
