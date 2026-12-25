"""Peak, half-width and positive impulse at every blast probe for several runs: converge.py <run> ..."""
import json
import sys
from pathlib import Path

import numpy as np

PROBES = json.loads((Path(__file__).resolve().parents[2] / "reference/openfoam-kit/summary.json").read_text())["bare"]["blast"]

for n in PROBES:
    for run in sys.argv[1:]:
        lines = (Path(run) / "probes.csv").read_text().splitlines()
        a = np.genfromtxt([l for l in lines if l.count(",") == lines[0].count(",")], delimiter=",", names=True)
        t, dp = a["t_s"], a["p_" + n] - 101325
        k = int(np.nanargmax(dp))
        i = j = k
        while i > 0 and dp[i] > dp[k] / 2:
            i -= 1
        while j < len(dp) - 1 and dp[j] > dp[k] / 2:
            j += 1
        impulse = np.sum(np.maximum(dp[1:], 0) * np.diff(t))
        print(f"{n:14s} {Path(run).name:20s} peak {dp[k]:7.0f} Pa at {t[k] * 1e3:.3f} ms, width {(t[j] - t[i]) * 1e3:.4f} ms, impulse {impulse:.3f} Pa s")
