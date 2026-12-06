"""lp-relaxation/lpstats.py: the blackbox library's call counters, shared rather than copied.

Loaded by path under its own module name, as lpsolve.py is.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_PATH = Path(__file__).resolve().parent.parent / "lp-relaxation" / "lpstats.py"
_spec = importlib.util.spec_from_file_location("lp_relaxation_lpstats", _PATH)
_module = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = _module
_spec.loader.exec_module(_module)

ENV = _module.ENV
parse_stats = _module.parse_stats
