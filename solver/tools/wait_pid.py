"""Exit once no process matches a pattern, then print a file: wait_pid.py <pattern> <file>"""
import subprocess
import sys
import time
from pathlib import Path

while subprocess.run(["pgrep", "-f", sys.argv[1]], capture_output=True).stdout.split() not in ([], [b""]):
    others = [p for p in subprocess.run(["pgrep", "-fl", sys.argv[1]], capture_output=True, text=True).stdout.splitlines()
              if "wait_pid.py" not in p]
    if not others:
        break
    time.sleep(5)
print(Path(sys.argv[2]).read_text())
