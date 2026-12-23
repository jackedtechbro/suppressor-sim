"""Time a few steps of each input file, once no other solver run is using the CPU: time_cases.py <inputs> ..."""
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXE = os.environ.get("SSIM_SOLVER", ROOT / "solver/build/ssim_solver")

while subprocess.run(["pgrep", "-f", "ssim[-_](solver|ke).* solver/runs/.*inputs"], capture_output=True).returncode == 0:
    time.sleep(1)
for case in sys.argv[1:]:
    log = subprocess.run([EXE, case, "run.max_step=60", "run.diag_int=20", "amr.v=0", "amrex.v=0",
                          f"run.out=solver/runs/time-{Path(case).stem}"], cwd=ROOT, capture_output=True, text=True)
    print(case, *(log.stdout + log.stderr).splitlines()[-12:], sep="\n", flush=True)
