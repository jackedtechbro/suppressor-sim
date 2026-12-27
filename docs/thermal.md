# Heat over a string of shots

`ssim post <can run>` writes `post/heat.json`, which `ssim pack` copies into the `.gcsim` file. The code is in `src/ssim/thermal/`.

```
ssim post runs/my-can --material in718 --material ti64 --rounds 30 --rate 30 --ambient 20
```

By default it works through every material with 15 rounds for pistol cartridges or 30 for rifle, one every 2 s.

## Method

1. **Heat per shot** comes from the solver: energy into the metal in 1 mm steps along and across the bore (`out/wall_heat.csv`). It also records how that falls as the wall warms, so a hot can takes less heat from the next shot.
2. **The can** is cut from its STL into rings, 1 mm by 1 mm, each with the metal it really holds. Uneven features around the bore, such as ribs and ports, are averaged around the ring.
3. **Between shots** heat spreads through the rings. The outside loses it to still air (Churchill & Chu 1975, horizontal cylinder) and by radiation.
4. **The limit** is the round at which the hottest ring reaches the material's limit. If the string is too short to get there, it keeps firing at the same rate, up to 1000 rounds or until the temperature settles.

## What it leaves out

- The skin of a baffle gets hotter than its ring for a few milliseconds in each shot. Erosion there isn't predicted.
- Heat from the gas still in the can when the run ends, and heat that comes in or leaves through the barrel and the thread. Cooling by gas or air inside the can.
- Wind, handling and covers.
- **No comparison with a measured can yet.** For scale, a [Gemtech developer's post](https://www.ar15.com/forums/armory/Suppressor_heat/20-205449) reports about 750 °F of rise after 100 rounds through an M4, and 850 °F after 120.

## Fields

| Field | What it is |
|---|---|
| `total_J`, `parts` | Heat into the can from one shot, and the share of each chamber. `Rear` and `Front` are the metal behind and ahead of the chambers |
| `string` | The first material |
| `strings` | Every material, by its ID |
| `strength` | Would a printed plastic can hold, [below](#can-strength). `null` when the run has no chamber pressures or no plastic was chosen. `by_rounds` holds the same materials for each string length in `counts` |
| `counts` | String lengths the app offers |

Each string:

| Field | What it is |
|---|---|
| `material`, `material_id`, `limit_K`, `limit_reason` | The material and where to stop |
| `shots`, `K`, `outside_K` | Hottest metal and hottest outside surface just after each shot, from round 0 |
| `limit_round` | Round that reaches the limit, or `null` if none of the `limit_searched` rounds did |
| `peak_K`, `peak_outside_K`, `peak_at_mm` | Highest temperatures during the string, and where (`[z, r]`) |
| `cooling` | `t_s`, `hottest_K` and `outside_K` through the string and 10 minutes after |
| `along` | Highest temperature inside and outside, along the can |
| `by_shot` | The same just after each shot, in 2 mm steps, starting with the cold can. The app plays these for files without `longer` |
| `longer` | `K`, `outside_K` and `by_shot` for the same string fired on to 100 rounds. Its `by_shot` keeps the shots in `shots`: each of the first 20, then every fifth |
| `rounds`, `rounds_per_min`, `ambient_K`, `mass_kg` | What was assumed |

## Materials

`src/ssim/thermal/materials.yaml` holds the properties, their sources and which values are estimates. The limits:

| Material | Limit | Why |
|---|---|---|
| Titanium Ti-6Al-4V, wrought and printed | 427 °C | C.A.T.'s service limit for its printed titanium suppressors |
| 17-4 PH, H900 | 482 °C | Its hardening temperature |
| 316 and printed 316L | 649 °C | Yield strength is 53 to 58% of its cold value (ATI) |
| Inconel 718, wrought and printed | 594 °C | C.A.T.'s service limit |
| Aluminium 7075-T6 | 149 °C | 46 to 64% of its yield strength is left after 100 h (NACA TM 1419) |
| PA6-CF plastic | 173 °C | Heat deflection temperature at 1.8 MPa |
| PLA, PETG, ABS | 58, 68, 98 °C | Heat deflection temperature at 1.8 MPa |
| ASA, PC | 98, 111 °C | Glass transition temperature |

These are temperatures to stop at, not proof of strength. Emissivity is measured for oxidised Inconel only (0.65, Brookhaven), and estimated for the rest.

## Checks

| Check | Result |
|---|---|
| Cooling of metal that conducts perfectly, against `exp(-hAt/mc)` | Within 0.5% |
| 30 shots with cooling between, against the exact geometric series | Within 1%, and the same limit round |
| Heat spreading along a bar, against the exact cosine decay | Within 1% |
| Metal volume from the STL | Within 1% on tubes and baffles, 0.4% on `traditional`, 0.1% on `advanced-v1` |

## Can strength

**A screening estimate, not a safety rating.** "Pass" means nothing in this short list looks overloaded. It doesn't mean the can is safe to fire. The code is `src/ssim/thermal/strength.py`, and it covers printed plastics only for now.

1. **Pressure** is each chamber's, from `out/chambers.csv`. It is one spot per chamber, so a blast focused on a small area can be higher. A load that arrives faster than the part can flex counts for up to twice as much.
2. **Thickness** is measured from the STL in 24 cuts through the bore, and the thin end of the range is used.
3. **Stress:** the tube is a thick-walled cylinder (Lamé). Baffles and caps are flat rings clamped at the outer edge, or cones when that gives less. The thread shears along its full length under the highest force on the can.
4. **Strength** is the pull across the layers at 23 °C, whichever way the part was printed, lowered for the wall temperature after each round of the string.
5. **Worst case:** powder +4%, gas +8% (pressure up 12% together), heat +25% and strength −10%. These allowances are judgment, not data.
6. **Verdict** from the worst case: below 1 fails, 1 to 2 is tight, 2 or more passes.

It leaves out: bullet strikes, a blocked bore, poor printing, notches and port edges, creep, chemical attack, buckling, the walls of inner channels, and how a metal mount grips the plastic. A mount that isn't in the library has no known thread length, so `Thread` is missing from the list.

| `strength` field | What it is |
|---|---|
| `label` | Show it wherever the result is shown |
| `rounds`, `rounds_per_min`, `ambient_K`, `worst_case`, `pass_from`, `fail_below` | What was assumed |
| `materials` | By material ID, printed plastics only |

Each material: `material`, `verdict` (`pass`, `tight`, `fail`), `margin` (strength over stress), `worst_margin`, `weakest` (a part's name), `fails_at_round` (worst case, or `null`), `rounds_to_crack` (rough, at most `rounds_to_crack_most`), `estimated` and `parts`.

Each part: `name`, `kind` (`tube`, `baffle`, `cap`, `thread`), `verdict`, `margin`, `worst_margin`, `fails_at_round`, `stress_MPa`, `strength_MPa`, `wall_K`, `pressure_MPa`, `thickness_mm` (`null` for the thread). Stress, strength and wall temperature are the normal case at its lowest margin.

| Material | Across the layers | Strength against temperature |
|---|---|---|
| PLA | 40.5 MPa | Estimated: a straight line to nothing at 61 °C |
| PETG | 18 MPa, Prusament's layer adhesion; other brands publish 35 to 43 | Estimated: to nothing at 68 °C |
| ABS | 29.7 MPa | Estimated: to nothing at 101 °C |
| ASA | 32 MPa | Estimated: to nothing at 98 °C |
| PC | 34.5 MPa | Estimated: to nothing at 111 °C |
| PA6-CF | 25.5 MPa moist, as after weeks in room air; 54 dry | Measured on printed PA12-CF15 up to 120 °C, then estimated to nothing at 219 °C |

**Rounds to crack** is rough. It uses upright printed bars of ULTEM 9085 for the plain plastics and Nylon 12CF for PA6-CF (Stratasys), as a share of strength. No such data was found for these plastics themselves, and heat speeds cracking up.

| Check | Result |
|---|---|
| Tube against the thin-wall formula, plate against the textbook clamped disc | Within 1% |
| Sudden load counts twice, slow load once | Within 1% and 3% |
| Thickness measured from meshes of known size | Within 1%, 2% for a cone |
| Any can that was fired or burst | **None** |
