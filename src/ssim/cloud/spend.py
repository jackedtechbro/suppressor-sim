"""What runs cost, and the ledger that keeps the total under the approved cap."""

from datetime import datetime
from pathlib import Path

from ssim.cloud.app import CPU_CORES, MEMORY_GIB, ROOT

LEDGER = ROOT / "docs/modal-spend.md"
CAP_USD = 100.0
# Dollars per hour, modal.com/pricing, 2026-12-24.
GPU_RATE = {"h100": 4.291, "a100": 2.689, "cpu": 0.0}
CORE_RATE, GIB_RATE = 0.0472, 0.00799
HEADER = """# Modal spend

Approved: $100 in total. Costs are estimates: container time at Modal's list prices for the GPU, CPU cores and memory. The Modal dashboard has the billed amount.

| Date | Case | GPU | Wall time | Est. cost | Result |
|---|---|---|---|---|---|
"""


def rate(gpu: str) -> float:
    return GPU_RATE[gpu] + CPU_CORES[gpu] * CORE_RATE + MEMORY_GIB * GIB_RATE


def cost(gpu: str, seconds: float) -> float:
    return rate(gpu) * seconds / 3600


def spent(ledger: Path = LEDGER) -> float:
    if not ledger.exists():
        return 0.0
    rows = [line.split("|") for line in ledger.read_text().splitlines() if line.startswith("| 2")]
    return sum(float(r[5].strip().lstrip("$")) for r in rows)


def record(case: str, gpu: str, seconds: float, result: str, ledger: Path = LEDGER) -> None:
    text = ledger.read_text() if ledger.exists() else HEADER
    minutes = f"{seconds / 60:.1f} min" if seconds < 5400 else f"{seconds / 3600:.2f} h"
    row = f"| {datetime.now():%Y-%m-%d %H:%M} | {case} | {gpu.upper()} | {minutes} | ${cost(gpu, seconds):.2f} | {result} |\n"
    ledger.write_text(text + row)


def check(gpu: str, hours: float, open_usd: float, ledger: Path = LEDGER) -> float:
    """The most this run can cost. Refuses one that could take the total past the cap."""
    most = rate(gpu) * hours
    total = spent(ledger) + open_usd + most
    if total > CAP_USD:
        raise ValueError(f"this run could take the total to ${total:.2f}, past the ${CAP_USD:.0f} cap. "
                         f"Lower --max-hours, or raise the cap in {Path(__file__).name} once it's approved")
    return most
