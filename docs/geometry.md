# Geometry: any can, any mount

`ssim geometry prep` turns a can STL or STEP file, a cartridge, a barrel and a mount into the solver's input folder: `can.stl`, `barrel.stl` and `geometry.json`. The format is in [architecture.md](architecture.md#geometry).

```sh
uv run ssim geometry inspect can.stl
uv run ssim geometry prep can.stl --cartridge 9mm-luger --barrel-length 406.4 \
  --barrel-thread 1/2x28 --thread-length 12.7 --mount ecco-hub-direct --out runs/job/geometry
uv run ssim mounts list
uv run ssim mounts show dead-air-keymo-hub --barrel-thread 5/8x24
```

`prep` exits 1 and writes nothing when it finds an error. Warnings don't stop it, and they are saved in `geometry.json`. `--json` prints everything for a program to read.

## What prep does

1. **Reads and repairs the file.** [STEP files](#step-files) are meshed first. It welds corners, fills holes, and turns inward-facing triangles and shells around. A mesh it can't close is an error. Every repair becomes a warning.
2. **Finds the bore.** The axis can point anywhere. It comes from the surface the can was turned on, then moves to the widest clear line of sight. `--axis` overrides it.
3. **Finds the units.** It picks the unit (mm, cm, in or m) that gives a believable length, width and bore. `--units` overrides it.
4. **Finds the mount end.** The end whose hole fits the mount thread wins, otherwise the end with the bigger hole. `--mount-end` overrides it.
5. **Stacks the parts:** barrel shoulder, then each mount, then the can. This sets the muzzle position.
6. **Joins the mounts to the can** as one watertight body, and makes the barrel: closed breech, open muzzle, and the `--load`'s chamber. Give the load the run will use, because the solver stops if the barrel doesn't hold the hand-off's gas.
7. **Checks every bore** the bullet passes after the muzzle, first with everything centered, then for the [worst case](#bullet-clearance).

z = 0 stays at the **can's** rear face. A mount flange sticks out behind it, so `rear_z_mm` is negative with a HUB mount, and the muzzle can be negative too.

## STEP files

`.step` and `.stp` files work everywhere an STL does: for the can, and as a mount's `stl`. After meshing they go through the same repair, units, bore and clearance checks.

- **Meshing:** facets stay within 0.02 mm of the true surface and turn at most 0.1 rad (about 64 sides to a circle).
- **Units come from the file.** You get a warning if they make an unlikely size for a can. `--units` then replaces the unit the file states, without converting twice.
- **Several solids are joined into one** exactly, before meshing, so parts that touch face to face leave no gap. A warning gives the count (`solids` in the report). Leave barrels, bullets and jigs out of the export, because they would become part of the can.
- **Pieces that don't touch** get a warning, and so do solids that mostly overlap, which are often versions of the same part.
- **Loose surfaces** are sewn together, and the usual repair closes what is left.

The reader is OpenCascade, through `cadquery-ocp-novtk`. It is the kernel most open CAD tools use, joins solids exactly and knows the file's units. gmsh reads STEP with the same kernel but is GPL, and `cascadio` only converts, without joining. Full CadQuery adds a modelling layer that isn't needed here.

## Section drawings

`ssim geometry section` turns a drawing of a can cut in half lengthwise into a revolved solid. It is meant for the quick 2D mode, and `prep` takes the STL like any other can.

```sh
uv run ssim geometry section drawing.png --length 178 --od 38 --out runs/job/section
uv run ssim geometry prep runs/job/section/section.stl --cartridge 9mm-luger --barrel-thread 1/2x28 --out runs/job/geometry
```

### Rules for the drawing

- **PNG, JPG or SVG.** An SVG is drawn 3000 pixels wide. Bigger images are reduced to 6000 pixels.
- **Fill the cut metal with one solid dark color** on a light, plain background. Hatching, outlines without a fill, gradients and photos don't work. `--invert` is for light metal on a dark background.
- **Draw only the can.** Remove dimensions, labels, the barrel and the bullet. A thin line along the axis is fine and is left out, but nothing else may touch the axis.
- **The axis runs straight along the image** and the drawing has the same scale both ways.
- **The exit is on the right,** or name its side with `--exit`. An `up` or `down` drawing is turned so that the exit points right, and `--axis` then counts in the turned drawing.
- **Use enough pixels.** Edges are found to a fraction of a pixel, but aim for 0.1 mm per pixel or finer, which is 1800 pixels for a 180 mm can. You get a warning above 0.2 mm.

### Scale and axis

Give the overall `--length`, the outside diameter `--od`, or both. They measure the metal, not the image.

| `--axis` | Where the axis is |
|---|---|
| `auto` | The center, if the two halves match. Otherwise it follows from the length and the diameter, if both are given. Otherwise the bottom edge |
| `bottom`, `top` | That edge of the image, so crop a half section exactly at the axis |
| `center` | The middle of a full section. The upper half is used |
| a number | That pixel row from the top |

**Give both sizes for a half section** when you can. Then the crop doesn't matter. If the axis is given another way, the two sizes check each other: more than 1 % apart is a warning, and more than 5 % is an error.

### Output

- **`section.stl`:** the revolved solid, with z = 0 at the rear and +Z toward the exit.
- **`section.json`:** the same shape for a 2D solver. `outlines_zr_mm` is a list of closed loops of `[z, r]` points in mm, without repeating the first point. Metal loops run clockwise in (z, r), and holes run counterclockwise. It also has `length_mm`, `od_mm`, `bore_mm`, `mm_per_pixel`, `axis_px`, `source`, `mesh_check` and `warnings`.

**A revolved section is round everywhere.** Ports, slots, ribs and side channels turn into rings, so a flow-through can won't come out right. Use its STL or STEP file instead.

## Stack-up

- **The mount rests on the can** at the first place its flange can't pass. With no mount, the barrel's shoulder does the same. `--seat-z` overrides this.
- **The muzzle** is the barrel shoulder plus the barrel's **thread length**. An error in that length moves the muzzle by the same amount, so measure it. The defaults are SAAMI drawings by cartridge class where they exist, and otherwise estimates.
- **`--muzzle-z`** puts the muzzle somewhere else and adds a warning.
- **A can with its mount already in the STL** needs no `--mount`. Give the barrel thread only.
- **Threads are modelled as sealed.** The male thread is a cylinder at its major diameter in a hole at the minor one, so they overlap. If the can's hole is drawn at clearance size, the gap is filled and you get a warning.
- **The barrel bore** is the circle with the cartridge's bore and groove area, the same area the barrel model pushes on.

## Bullet clearance

Each bore gets two figures.

- **Centered:** `clearance_per_side_mm` and `status`. The bullet flies dead straight down the middle. Contact is an error and stops the export. Less than 0.5 mm per side is a warning.
- **Worst case:** `worst_gap_per_side_mm` and `verdict`. This takes off two allowances, bullet tilt and runout. `tight` and `fail` are warnings, because they mean the bullet *could* touch, not that it will.

`worst gap = bore radius - swept radius of the tilted bullet - runout at that bore`

The solver still flies the bullet centered and straight. This check doesn't change the flow.

### Bullet tilt

The bullet's real outline is turned about its center of mass, and the swept radius is the furthest any point gets from the axis. A long bullet needs more room than a short one at the same tilt. The center of mass assumes even density. Without `--load`, the cartridge's worst bullet is used.

The default is **1.5 degrees**, an estimate. [Applied Ballistics](https://www.appliedballisticsllc.com/wp-content/uploads/2021/06/BC-Testing.pdf) says rifle bullets typically leave the muzzle with less than 1 degree, and a [published M193 example](http://ffden-2.phys.uaf.edu/212fall2001_web_projects/isaac%20rowland/ballistics/bulletflight/shortr.htm) stays under 2. `--yaw` overrides it. An unstable bullet tilts far more, and this check doesn't cover it.

### Runout

Every joint shifts the parts ahead of it and tips them, so runout grows toward the front. Joints vary independently, so they add as a root sum of squares. That makes the result a likely worst case, not the absolute limit.

| Joint | Shift | Tip | Source |
|---|---|---|---|
| Barrel thread (direct thread, and the first joint of any stack) | 0.089 mm | 0.0254 mm across the shoulder | SAAMI Z299.6 limits: thread position .007 in diameter, shoulder square to .0010 in. Estimated for threads SAAMI doesn't cover |
| Thread adapter to can | 0.089 mm | 0.0254 mm across its flange | Estimate: SAAMI's limits assumed |
| HUB thread to can | 0.089 mm | 0.0254 mm across its flange | Estimate: no HUB tolerance is published |
| Quick-detach lock | 0.089 mm | 0.0254 mm across the device | Estimate: no maker publishes repeatability |

These are limits for good machined parts, not averages. The can itself is assumed to have its bores in line with its thread. **A 3D-printed can or a captured insert can be worse**, so measure it.

`--runout` takes a measurement: how far off center the front of the can sits, **per side**, for example with an alignment rod. The default shape is then scaled to match. A dial indicator's total reading is twice this.

As a check, one [gunsmithing guide](https://gunsmithzr.com/knowledge/suppressor-mount-alignment-and-baffle-strike-prevention) allows .010 in total at the can's exit, or 0.13 mm per side. The default for a 178 mm direct-thread can is 0.33 mm, so it is the more cautious of the two.

### Pass, tight or fail

| `verdict` | Worst gap per side |
|---|---|
| `pass` | 0.15 mm or more |
| `tight` | above 0, below 0.15 mm |
| `fail` | 0 or less |

The 0.15 mm covers what the allowances leave out: a bore cut .005 in small, SAAMI's default tolerance, takes 0.06 mm per side, and fouling or another half degree of tilt takes most of the rest.

It also agrees with common practice. For a 9mm bullet in a 178 mm direct-thread can, a bore .060 in over the bullet, a [usual guideline](https://customsilencercompany.com/SilencerDesignGuide.pdf), passes. One .050 in over, the bottom of the [usual range](https://libertycans.net/suppressor-bore-size), comes out tight.

`ssim geometry inspect --cartridge 9mm-luger` runs the same check before a mount is chosen. It assumes a typical mount of the suggested kind. It numbers bores from the can's seat, while `prep` numbers them from the muzzle, so match them by `z_mm`.

## Chambers

`geometry.json` and `inspect --json` list the gas volumes ahead of the muzzle, in the can's frame.

`chambers` runs from the muzzle to the exit: `BC` is the blast chamber, then `B1` is behind the first baffle, and so on. The last one ends at the front cap. It is empty for a bare muzzle.

| Key | Meaning |
|---|---|
| `id` | `BC`, `B1` ... `Bn` |
| `z_from_mm`, `z_to_mm` | The stretch **along the axis**, from the muzzle or the middle of one bore to the middle of the next |
| `volume_mm3` | Gas volume, without the side passages |
| `bore_mm` | Diameter of the bore at its front |
| `gas_from_mm`, `gas_to_mm` | How far its gas really reaches. Neighbors overlap in z when the baffles are cones |
| `probe_mm` | `[x, y, z]` of a roomy point in the gas, clear of the bullet, for a pressure probe |
| `open_to` | Chambers it joins directly other than through the bores, or `outside` |
| `openings` | `to` and `area_mm2` for each entry in `open_to` |

`chamber_passages` lists narrow volumes that link chambers, such as the outer channel of a flow-through can: `connects` (chamber ids, and `outside` for vents), `volume_mm3`, `openings`, `gas_from_mm` and `gas_to_mm`. Each opening has `to` and `area_mm2`, one per entry in `connects`. They belong to no chamber, because one channel can serve all of them.

- **How it's split:** the gas is cut into 0.4 mm cells and closed off at the tightest part of each bore. A chamber is what a 3.2 mm ball can reach from the axis, plus its own dead-end corners. Anything narrower that links chambers is a passage.
- **Opening areas** are the narrowest cut across the opening, added up over all its ports. In a passage, the search goes 4 mm in from the chamber.
- **Accuracy:** the chamber volumes of a baffled can added up to within 1 % of the CAD figure. Opening areas are within 10 % on simple test shapes. Small angled ports vary more: identical baffles in one flow-through can differed by up to 17 %.
- **GunCAD Bench has its own copy** in `packages/sim/src/chambers.ts`. After a change here, run `ssim contract` and copy the contract over; its tests compare the two.
- **`inspect` assumes a mount**, because none is chosen yet: a typical adapter in a HUB can, or a barrel with a typical thread length. The blast chamber changes with the real mount, and the rest don't.

## Ports

`ssim.geometry.ports` finds the openings in a can's side, for [finer cells](modal.md#finer-cells-in-side-ports) there. It works on cells of 0.35 mm, and measures widths on the mesh itself.

- **`opening`:** a way through the can's outside. A vent in the front face counts too. The bore's own exit, a gap around the barrel, and grooves or flutes that lead nowhere don't.
- **`sleeve`:** a passage inside the wall that an opening leads to.
- **`hole`:** what joins a sleeve to the inside. Chambers aren't part of any group.

Ports beside each other around the can are one group, with its narrowest width and where it is. With `--port-mm 0.125` the openings get 0.125 mm cells, holes 0.25 to 0.5 mm and sleeves 0.5 mm, since filling whole sleeves with the finest cells could take several times the memory. A port that already has 16 cells across at a coarser size keeps that size.

It can miss slots under about 0.7 mm, and openings over 16 mm count as part of the can's shape. It was checked on made-up cans and three real ones.

`make_case.py` and `ssim estimate` keep what they found in `ports.json`, beside `can.stl`.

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
- **An odd shape:** add `stl`, an STL or STEP file. Set `stl_units` if an STL isn't in mm. The bore is on Z, +Z points toward the exit, and z = 0 is the face the barrel shoulder rests on. The dimensions are still needed for the stack-up. `prep` fills both of its threads, because a drawn thread has gaps that gas would leak through, and refuses a barrel hole of the wrong size.

Repeat `--mount` from the barrel to the can to stack an adapter and a mount.

## Keys added to `geometry.json`

All are optional for the solver.

| Key | Meaning |
|---|---|
| `rear_z_mm` | Rear of everything in `can.stl` |
| `barrel_shoulder_z_mm`, `barrel_body_od_mm` | Where the barrel steps up, and its diameter behind that |
| `cartridge` | `id`, `bullet_diameter_mm`, and `load` if one was chosen |
| `mount` | `barrel_thread`, `barrel_thread_length_mm`, `can_seat_z_mm`, and the `stack` from the barrel to the can |
| `bore_clearance` | For each bore: `where`, `z_mm`, `diameter_mm`, `clearance_per_side_mm`, `status` (`ok`, `tight` or `contact`), `runout_mm`, `worst_gap_per_side_mm`, and `verdict` (`pass`, `tight` or `fail`) |
| `clearance` | The worst bore: `verdict`, `worst_gap_per_side_mm`, `worst_at`, `worst_z_mm`, `centered_gap_per_side_mm`, `tight_below_mm`. What it assumed: `bullet`, `bullet_length_mm`, `yaw_deg`, `yaw_source`, `swept_radius_mm`, `runout_at_front_mm`, `runout_source`, `joints`. The two sources are `default` or `user`. `null` when bare |
| `chambers`, `chamber_passages` | [Gas volumes](#chambers) ahead of the muzzle |
| `estimated` | Inputs that are not exact |
| `source` | The uploaded file's name and hash, the units, exit direction and mount end that were found, and the number of `solids` in a STEP file |
| `warnings` | Messages from prep |

## Limits

- The mount is centered on the bore axis.
- Boosters and pistons aren't modelled.
- The space between a quick-detach device and its mount is modelled as solid, because nobody publishes its shape.
- An auto-detected seat is only as good as the STL. If the can's metal starts 0.5 mm behind the adapter's real face, the automatic muzzle is 0.5 mm off too. `--seat-z` sets it by hand.
