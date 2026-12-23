"""Run input files one after another, once no other solver run is using the CPU: run_cases.py <inputs> ..."""
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

for case in sys.argv[1:]:
    while subprocess.run(["pgrep", "-x", "ssim_solver"], capture_output=True).returncode == 0:
        time.sleep(2)
    out = ROOT / Path(case).with_suffix("")
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "log.txt", "w") as log:
        code = subprocess.run([ROOT / "solver/build/ssim_solver", case], cwd=ROOT, stdout=log, stderr=subprocess.STDOUT).returncode
    print(case, "exit", code, *(out / "log.txt").read_text().splitlines()[-3:], sep="\n", flush=True)
