# Geometry: any can, any mount

`ssim geometry prep` turns a can STL, a cartridge, a barrel and a mount into the solver's input folder: `can.stl`, `barrel.stl` and `geometry.json`. The format is in [architecture.md](architecture.md#geometry).

```sh
uv run ssim geometry inspect can.stl
uv run ssim geometry prep can.stl --cartridge 9mm-luger --barrel-length 406.4 \
  --barrel-thread 1/2x28 --thread-length 12.7 --mount ecco-hub-direct --out runs/job/geometry
uv run ssim mounts list
uv run ssim mounts show dead-air-keymo-hub --barrel-thread 5/8x24
```

`prep` exits 1 and writes nothing when it finds an error. Warnings don't stop it, and they are saved in `geometry.json`. `--json` prints everything for a program to read.

## What prep does

1. **Reads and repairs the STL.** It welds corners, fills holes, and turns inward-facing triangles and shells around. A mesh it can't close is an error. Every repair becomes a warning.
2. **Finds the bore.** The axis can point anywhere. It comes from the surface the can was turned on, then moves to the widest clear line of sight. `--axis` overrides it.
3. **Finds the units.** It picks the unit (mm, cm, in or m) that gives a believable length, width and bore. `--units` overrides it.
4. **Finds the mount end.** The end whose hole fits the mount thread wins, otherwise the end with the bigger hole. `--mount-end` overrides it.
5. **Stacks the parts:** barrel shoulder, then each mount, then the can. This sets the muzzle position.
6. **Joins the mounts to the can** as one watertight body, and makes the barrel: closed breech, open muzzle.
7. **Checks every bore** the bullet passes after the muzzle. Contact is an error, and less than 0.5 mm per side is a warning.

z = 0 stays at the **can's** rear face. A mount flange sticks out behind it, so `rear_z_mm` is negative with a HUB mount, and the muzzle can be negative too.

## Stack-up

- **The mount rests on the can** at the first place its flange can't pass. With no mount, the barrel's shoulder does the same. `--seat-z` overrides this.
- **The muzzle** is the barrel shoulder plus the barrel's **thread length**. An error in that length moves the muzzle by the same amount, so measure it. The defaults are SAAMI drawings by cartridge class where they exist, and otherwise estimates.
- **`--muzzle-z`** puts the muzzle somewhere else and adds a warning.
- **A can with its mount already in the STL** needs no `--mount`. Give the barrel thread only.
- **Threads are modelled as sealed.** The male thread is a cylinder at its major diameter in a hole at the minor one, so they overlap. If the can's hole is drawn at clearance size, the gap is filled and you get a warning.
- **The barrel bore** is the circle with the cartridge's bore and groove area, the same area the barrel model pushes on.

## Library

- **`data/threads/threads.yaml`:** each thread's major diameter, pitch, hand and typical barrel length. Minor diameters are computed.
- **`data/mounts/<id>.yaml`:** one mount each. `barrel_threads` lists the versions, and each version can change dimensions.
- **`generic:<barrel>:<can>`:** a plain adapter between any two threads, for example `generic:1/2x28:1-3/8x24`. All its numbers are rules of thumb.

Every dimension in a library file has a `provenance` line. It names a source, or says `estimate: true` and how the estimate was made. An estimate may also name the source it leans on. The loader rejects an entry without this.

**Most brand dimensions are not published.** No maker publishes a HUB drawing. ECCO Machine publishes a full set for its direct thread mounts, so the other HUB mounts borrow its thread length. For quick-detach mounts, the position of the barrel shoulder and the inside of the muzzle device are estimates. `estimated` in `geometry.json` lists what a run relied on.

### Mount frame

s = 0 is the face the barrel shoulder rests on, and +s points toward the exit.

| Field | Meaning |
|---|---|
| `barrel_thread_depth_mm` | Depth of the female thread, from s = 0 |
| `seat_offset_mm` | s = 0 to the face that rests on the can. This is the length the mount adds |
| `can_thread_length_mm` | Male thread, forward of the can seat |
| `flange_od_mm` | Body behind the can seat |
| `bore_mm` | Through hole, or the hole a muzzle device passes |
| `rear_overhang_mm`, `rear_bore_mm` | Body that reaches back around the barrel |
| `nose_length_mm`, `nose_od_mm` | Body past the can thread |
| `internal_steps` | Extra cuts: `from_mm`, `to_mm`, `diameter_mm`, and `end_diameter_mm` for a taper |
| `device` | A flash hider or brake: length, OD, bore and slots |
| `registers_on` | `shoulder`, or `muzzle` for face mounts that stop on the muzzle |

### Custom mounts

`ssim mounts schema` prints the JSON Schema for a form. `--mount` also takes a YAML or JSON file:

- **A new mount:** all the fields above. Custom threads are `{ major_mm, pitch_mm, hand }`.
- **A library mount you measured:** only what changes. `{ "base": "dead-air-keymo-hub", "device": { "bore_mm": 10.5 } }`
- **An odd shape:** add `stl` and `stl_units`. The bore is on Z, +Z points toward the exit, and z = 0 is the face the barrel shoulder rests on. The dimensions are still needed for the stack-up.

Repeat `--mount` from the barrel to the can to stack an adapter and a mount.

## Keys added to `geometry.json`

All are optional for the solver.

| Key | Meaning |
|---|---|
| `rear_z_mm` | Rear of everything in `can.stl` |
| `barrel_shoulder_z_mm`, `barrel_body_od_mm` | Where the barrel steps up, and its diameter behind that |
| `cartridge` | `id`, `bullet_diameter_mm`, and `load` if one was chosen |
| `mount` | `barrel_thread`, `barrel_thread_length_mm`, `can_seat_z_mm`, and the `stack` from the barrel to the can |
| `bore_clearance` | For each bore: `where`, `z_mm`, `diameter_mm`, `clearance_per_side_mm`, and `status` (`ok`, `tight` or `contact`) |
| `estimated` | Inputs that are not exact |
| `source` | The uploaded file's name and hash, and the units, exit direction and mount end that were found |
| `warnings` | Messages from prep |

## Limits

- The mount is centered on the bore axis.
- Boosters and pistons aren't modelled.
- The space between a quick-detach device and its mount is modelled as solid, because nobody publishes its shape.
- An auto-detected seat is only as good as the STL. In `advanced-final`, the can's metal starts 0.5 mm behind the adapter's real face, so the automatic muzzle is 44.1 mm instead of 44.6 mm. `--seat-z 31.9` gives 44.6 mm.
