"""`ssim post ...`"""

from pathlib import Path

from ssim.acoustics.run import sound, write_post
from ssim.results.run import Run
from ssim.thermal.model import materials
from ssim.thermal.run import heat


def register(subparsers) -> None:
    text = "Work out sound at 1 m and at the ear, and heating over a string of shots, from a finished run. Writes post/sound.json and post/heat.json."
    p = subparsers.add_parser("post", help="sound and heat of a finished run", description=text)
    p.set_defaults(run=_post)
    p.add_argument("run_folder", type=Path, nargs="+", help="run folder, with a can or bare")
    p.add_argument("--material", action="append", choices=list(materials()), help="can material; repeat for more, the first is shown first (default: all)")
    p.add_argument("--rounds", type=int, help="rounds in the string (default: 15 for pistol cartridges, 30 for rifle)")
    p.add_argument("--rate", type=float, help="rounds per minute (default: 30)")
    p.add_argument("--ambient", type=float, default=20.0, help="outside air for the string, in C (default: 20)")


def _post(args) -> int:
    for folder in args.run_folder:
        run = Run(folder)
        run.check_finished()
        found = sound(run)
        level = lambda key: "none" if found[key] is None else f"{found[key]:.1f}"  # noqa: E731
        print(f"{write_post(folder, 'sound', found)}: 1 m {level('spl_1m_dB')} dB, {level('spl_1m_dBA')} dBA; ear {level('spl_ear_dB')} dB, {level('spl_ear_dBA')} dBA")
        for note in found["notes"]:
            print(f"  note: {note}")
        warm = heat(run, args.material, args.rounds, args.rate, args.ambient + 273.15)
        if warm:
            s = warm["string"]
            reached = f"limit at round {s['limit_round']}" if s["limit_round"] else f"limit not reached in {s['limit_searched']} rounds"
            print(f"{write_post(folder, 'heat', warm)}: {warm['total_J']:.0f} J a shot, {s['material']} {s['peak_K'] - 273.15:.0f} C after {s['rounds']} rounds, {reached}")
            for m in ((warm["strength"] or {}).get("materials") or {}).values():
                print(f"  strength, {m['material']}: {m['verdict']}, holds {m['worst_margin']:.1f} times the worst-case load, weakest at {m['weakest']}")
    return 0
