"""Conversao de objetos do nucleo (dataclasses, Enum, Path) para JSON estrito.

O nucleo `tqs2etabs` e stdlib puro (sem numpy), entao nao ha tipos de array a tratar. Floats nao finitos
(NaN/inf) viram null para nao quebrar o JSON consumido pelo front.
"""

from __future__ import annotations

import dataclasses
import math
from enum import Enum
from pathlib import Path
from typing import Any


def jsonable(obj: Any) -> Any:
    """Estrutura so com dict/list/str/int/float/bool/None (floats nao finitos -> None)."""
    if obj is None or isinstance(obj, (str, bool, int)):
        return obj
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, Enum):
        return jsonable(obj.value)
    if isinstance(obj, Path):
        return str(obj)
    if isinstance(obj, dict):
        return {str(k): jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set, frozenset)):
        return [jsonable(v) for v in obj]
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return {f.name: jsonable(getattr(obj, f.name)) for f in dataclasses.fields(obj) if f.repr}
    return str(obj)
