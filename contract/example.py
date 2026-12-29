"""Starts a run on your own simulator, follows it and downloads the results. Needs only Python 3.9 or newer.

    python3 example.py LINK can.stl

LINK is what the installer printed. A run costs real money on your Modal account: MAX_USD is the most this one may cost.
"""

import base64
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

MAX_USD = 8
SHOT = {"cal": "9mm", "load": "147 gr subsonic", "barrel": 16, "thread": "1/2x28"}
ASK_EVERY_S = 20
OVER = ("saved", "failed", "cancelled", "stopped")


def connect(link: str) -> tuple[str, str]:
    """The simulator's address and key, from the link or only the part after its #"""
    word = link.split("#")[-1].removeprefix("gcs1.")
    told = json.loads(base64.urlsafe_b64decode(word + "=" * (-len(word) % 4)))
    return told["a"], told["k"]


def main(link: str, can: Path) -> None:
    address, key = connect(link)

    def call(path: str, body: bytes = None) -> bytes:
        request = urllib.request.Request(address + path, body, {"Authorization": f"Bearer {key}"})
        try:
            with urllib.request.urlopen(request, timeout=300) as answer:
                return answer.read()
        except urllib.error.HTTPError as error:
            sys.exit(f"{error.code}: {error.read().decode()}")

    print("Connected to", json.loads(call("/version")))
    if input(f"Start a run that costs up to ${MAX_USD}? Type yes: ") != "yes":
        return
    told = {
        # What to simulate
        "setup": SHOT | {"name": can.stem, "threadLen": 12.7, "unit": "mm", "axis": "z", "flip": False, "mount": None,
                         "material": "ti64_lpbf", "gpu": "H100", "hours": 1.5, "max_usd": MAX_USD},
        # What the history shows
        "facts": {"name": can.stem, "gpu": "H100", "setup": SHOT | {"mount": "Direct thread", "built_in": True}},
        # Anything your app wants back from /library/<id>/setup while the run goes
        "app": {},
    }
    run_id = json.loads(call("/library/runs", json.dumps(told).encode() + b"\n" + can.read_bytes()))["id"]

    while True:
        run = next(r for r in json.loads(call("/library"))["runs"] if r["id"] == run_id)
        live = run.get("live") or {}
        print(run["state"], f"{live.get('t_ms') or 0:.2f} of {live.get('stop_ms') or 0:.2f} ms, ${live.get('cost_usd') or 0:.2f}", flush=True)
        if run["state"] in OVER:
            break
        time.sleep(ASK_EVERY_S)
    if run["state"] != "saved":
        sys.exit(run.get("reason") or run["state"])
    out = Path(f"{can.stem}-{run_id}.gcsim")
    out.write_bytes(call(f"/library/{run_id}/file"))
    print(f"{out}: {run['dB']} quieter than a bare muzzle, on average over the exit probes")


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]))
