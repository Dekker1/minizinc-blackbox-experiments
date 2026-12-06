"""lp-relaxation/lpsolve.py: the pinned HiGHS through its C API, shared rather than copied.

It is loaded by path under its own module name, since both experiments have
modules called bench, validate and analysis that must not shadow each other.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_PATH = Path(__file__).resolve().parent.parent / "lp-relaxation" / "lpsolve.py"
_spec = importlib.util.spec_from_file_location("lp_relaxation_lpsolve", _PATH)
_module = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = _module  # dataclasses look their module up here
_spec.loader.exec_module(_module)

Result = _module.Result
solve = _module.solve
solve_columns = _module.solve_columns
