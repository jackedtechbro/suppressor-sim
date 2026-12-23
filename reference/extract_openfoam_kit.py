"""Copy probe histories and metrics out of the OpenFOAM kit: python3 extract_openfoam_kit.py <kit root>"""
import csv
import json
import shutil
import sys
from pathlib import Path

import numpy as np

RUNS = {"bare": "bare-coarse-147", "advanced-final": "advanced-coarse-147-final"}
STEP = 2e-6  # s


def main(kit):
    out = Path(__file__).resolve().parent / "openfoam-kit"
    out.mkdir(exist_ok=True)
    summary = {}
    for name, run in RUNS.items():
        case = kit / "runs" / run
        variant = json.loads((case / "variant.json").read_text())
        pa = variant["p_atm_Pa"]
        blast = np.loadtxt(case / "postProcessing/blastProbes/0/p", comments="#")
        bore_p = np.loadtxt(case / "postProcessing/boreProbes/0/p", comments="#")
        blast_names = [p["name"] for p in variant["probes"]["blastProbes"]]
        bore_names = [p["name"] for p in variant["probes"]["boreProbes"]]
        # Each row holds the largest pressure since the row before, so thinning keeps the peaks.
        edges = np.arange(0, blast[-1, 0] + STEP, STEP)
        rows = []
        for lo, hi in zip(edges[:-1], edges[1:]):
            a, b = ((d[:, 0] > lo) & (d[:, 0] <= hi) for d in (blast, bore_p))
            if a.any() and b.any():
                rows.append([hi, *blast[a, 1:].max(0), *bore_p[b, 1:].mean(0)])
        with open(out / f"{name}.csv", "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["t_s"] + [f"{n}_max_Pa" for n in blast_names] + [f"{n}_mean_Pa" for n in bore_names])
            w.writerows([[f"{v:.7g}" for v in r] for r in rows])
        s = {"kit_run": run, "z_m": variant["z_m"], "muzzle_state": variant["muzzle_state"], "p_atm_Pa": pa,
             "T_atm_K": variant["T_atm_K"], "end_time_s": float(blast[-1, 0]),
             "probes_m": {p["name"]: p["pos_m"] for g in variant["probes"].values() for p in g}, "blast": {}}
        for i, n in enumerate(blast_names):
            dp = blast[:, i + 1] - pa
            k = int(dp.argmax())
            s["blast"][n] = {"peak_Pa": float(dp[k]), "t_peak_s": float(blast[k, 0]),
                             "t_arrival_s": float(blast[int((dp > 0.1 * dp[k]).argmax()), 0])}
        s["bolt_impulse_Ns"] = float(np.trapezoid(bore_p[:, 1] - pa, bore_p[:, 0]) * variant["bore_area_m2"]) \
            if hasattr(np, "trapezoid") else float(np.trapz(bore_p[:, 1] - pa, bore_p[:, 0]) * variant["bore_area_m2"])
        summary[name] = s
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    for f in ("comparison.csv", "probes.csv", "compare/ranking.md"):
        shutil.copy(kit / "results/final-vs-bare" / f, out / Path(f).name)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
