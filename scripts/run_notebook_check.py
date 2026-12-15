"""Run every code cell of the notebook, in order, to make sure it is valid."""

from __future__ import annotations

import io
import json
import sys
import contextlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

plt.show = lambda *args, **kwargs: None

notebook = json.loads((ROOT / "notebooks" / "escalateiq_data.ipynb").read_text(encoding="utf-8"))
code_cells = [
    "".join(cell["source"]) for cell in notebook["cells"] if cell["cell_type"] == "code"
]
print(f"code cells: {len(code_cells)}")

namespace: dict = {"__name__": "__main__"}
for index, source in enumerate(code_cells, start=1):
    print(f"\n----- cell {index} -----")
    try:
        exec(compile(source, f"<cell {index}>", "exec"), namespace)
    except Exception as error:
        print("FAILED:", type(error).__name__, error)
        raise SystemExit(1)

print("\nall cells ran OK")
