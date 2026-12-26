"""What runs cost, and the ledger that keeps the total under the approved cap."""

from datetime import datetime, timezone
from pathlib import Path

from ssim.cloud.app import CPU_CORES, MEMORY_GIB, ROOT

LEDGER = ROOT / "docs/modal-spend.md"
# Never to be passed. The margin covers billing that runs ahead of the estimates.
CAP_USD = 125.0
START_LIMIT_USD = 115.0
# The most --spend-limit can raise it to.
TOP_LIMIT_USD = 124.0
BEGAN = datetime(2026, 12, 24, tzinfo=timezone.utc)
# Dollars per hour, modal.com/pricing, 2026-12-24.
GPU_RATE = {"h100": 4.291, "a100": 2.689, "cpu": 0.0}
CORE_RATE, GIB_RATE = 0.0472, 0.00799
HEADER = """# Modal spend

Hard cap: $125 in total, never to be passed. Nothing starts if its worst case could take the total past $115. Costs are estimates: container time at Modal's list prices for the GPU, CPU cores and memory. Modal's own figure runs a few percent higher, and `ssim spend` shows whichever is higher.

| Date | Case | GPU | Wall time | Est. cost | Result |
|---|---|---|---|---|---|
"""


def rate(gpu: str) -> float:
    return GPU_RATE[gpu] + CPU_CORES[gpu] * CORE_RATE + MEMORY_GIB * GIB_RATE


def cost(gpu: str, seconds: float) -> float:
    return rate(gpu) * seconds / 3600


def spent(ledger: Path = LEDGER, since: datetime | None = None) -> float:
    if not ledger.exists():
        return 0.0
    rows = [line.split("|") for line in ledger.read_text().splitlines() if line.startswith("| 2")]
    return sum(float(r[5].strip().lstrip("$")) for r in rows if since is None or datetime.fromisoformat(r[1].strip()) >= since)


def record(case: str, gpu: str, seconds: float, result: str, ledger: Path = LEDGER) -> None:
    text = ledger.read_text() if ledger.exists() else HEADER
    minutes = f"{seconds / 60:.1f} min" if seconds < 5400 else f"{seconds / 3600:.2f} h"
    row = f"| {datetime.now():%Y-%m-%d %H:%M} | {case} | {gpu.upper()} | {minutes} | ${cost(gpu, seconds):.2f} | {result} |\n"
    ledger.write_text(text + row)


def metered() -> float:
    """What Modal has metered since the project began, before credits, up to the last full hour."""
    import modal

    items = modal.Workspace.from_context().billing.report(start=BEGAN, resolution="h")
    return sum(float(item["cost"] if isinstance(item, dict) else item.cost) for item in items)


def total(ledger: Path = LEDGER) -> float:
    """Spend so far: the ledger or Modal's own figure, whichever is higher."""
    hour = datetime.now().replace(minute=0, second=0, microsecond=0)
    try:
        # Runs that ended within this hour aren't in Modal's figure yet.
        return max(spent(ledger), metered() + spent(ledger, since=hour))
    except Exception as error:
        print(f"couldn't read Modal's billing ({type(error).__name__}), so this goes by the ledger alone")
        return spent(ledger)


def check(gpu: str, hours: float, open_usd: float, so_far: float, limit: float = START_LIMIT_USD) -> float:
    """The most this run can cost. Refuses one that could take the total past the starting limit."""
    if not 0 < limit <= TOP_LIMIT_USD:
        raise ValueError(f"--spend-limit must be above 0 and at most {TOP_LIMIT_USD:.0f}")
    most = rate(gpu) * hours
    worst = so_far + open_usd + most
    if worst > limit:
        raise ValueError(f"not started: the total could reach ${worst:.2f}. Nothing starts past ${limit:.0f}, "
                         f"so that ${CAP_USD:.0f} is never passed. A lower --max-hours may fit")
    return most
