"""Exit once every named run in a queue log has finished, or the queue has gone: wait_for.py <queue.log> <case> ..."""
import subprocess
import sys
import time
from pathlib import Path

log, cases = Path(sys.argv[1]), sys.argv[2:]
while True:
    text = log.read_text()
    if all(f"/{c}.inputs\nexit" in text for c in cases):
        break
    if subprocess.run(["pgrep", "-f", "run_cases.py"], capture_output=True).returncode:
        print("the queue is no longer running")
        break
    time.sleep(5)
print(log.read_text())
