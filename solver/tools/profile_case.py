"""Sample a running case for a few seconds and list where threads spend time: profile_case.py <inputs>"""
import re
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
p = subprocess.Popen([ROOT / "solver/build/ssim_solver", sys.argv[1], "run.max_step=100000", "amr.v=0", "amrex.v=0",
                      "run.out=solver/runs/profile"], cwd=ROOT, stdout=subprocess.DEVNULL)
time.sleep(8)
out = subprocess.run(["sample", str(p.pid), "5"], capture_output=True, text=True).stdout
p.terminate()
tail = out.split("Sort by top of stack")[1].splitlines()[1:22]
print("\n".join(l.strip()[:170] for l in tail))
main = out.split("Call graph:")[1].split("Thread_", 2)[1]
c = Counter()
for m in re.finditer(r"^[ +!|:]*(\d+) (Solver::\w+|amrex::\w+)", main, re.M):
    c[m[2]] = max(c[m[2]], int(m[1]))
print("main thread:", c.most_common(14))
