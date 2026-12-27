"""`ssim pack ...`"""

from pathlib import Path

from ssim.results.pack import write


def register(subparsers) -> None:
    text = "Write a finished can run and its bare-muzzle run as one .gcsim results file."
    p = subparsers.add_parser("pack", help="turn two finished runs into a results file", description=text)
    p.set_defaults(run=_pack)
    p.add_argument("can_run", type=Path, help="run folder with the can")
    p.add_argument("bare_run", type=Path, help="run folder with the same barrel and load, no can")
    p.add_argument("-o", "--out", type=Path, help="default: <can run's folder name>.gcsim, here")
    p.add_argument("--name", help="name shown in the app; default: the can run's")


def _pack(args) -> int:
    out, manifest = write(args.can_run, args.bare_run, args.out, args.name)
    can = manifest["results"]["can"]
    print(f"wrote {out}: {out.stat().st_size / 1e6:.1f} MB, {can['front_dB']} quieter at the exit, {can['in_front_dB'] or 'no figure'} in front, {can['side_dB']} to the side, "
          f"push {can['push']}")
    for note in manifest["solver"]["notes"]:
        print(f"  note: {note}")
    return 0
