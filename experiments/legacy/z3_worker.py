"""Run an EdTable model exported by compare.py on Python 3.8 x86."""

import json
import struct
import sys
from pathlib import Path

import psutil
import z3

# Embedded Python ignores PYTHONPATH. A portable probe ships both scripts together.
folder = Path(__file__).resolve().parent
sys.path.insert(
    0,
    str(
        folder
        if (folder / "z3_engine.py").exists()
        else folder.parents[1] / "src/edtable/scheduler/solvers"
    ),
)
from z3_engine import solve  # noqa: E402

if __name__ == "__main__":
    result = solve(json.load(sys.stdin))
    result.update(
        bits=8 * struct.calcsize("P"),
        peak_mib=psutil.Process().memory_info().peak_wset / 2**20,
        version=z3.get_version_string(),
    )
    if sys.argv[1:] == ["--demo"]:
        count = len(result.pop("chosen"))
        print("Lessons:", count)
        print(json.dumps(result, indent=2))
        if (result["bits"], result["status"], result["score"], count) != (32, "OPTIMAL", 1700, 112):
            sys.exit("FAIL: unexpected demo result")
        print("PASS")
    else:
        print(json.dumps(result))
