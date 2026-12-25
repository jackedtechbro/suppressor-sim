# Heat over a string of shots

`ssim post <can run>` writes `post/heat.json`, which `ssim pack` copies into the `.ssim` file. The code is in `src/ssim/thermal/`.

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

Each string:

| Field | What it is |
|---|---|
| `material`, `material_id`, `limit_K`, `limit_reason` | The material and where to stop |
| `shots`, `K`, `outside_K` | Hottest metal and hottest outside surface just after each shot, from round 0 |
| `limit_round` | Round that reaches the limit, or `null` if none of the `limit_searched` rounds did |
| `peak_K`, `peak_outside_K`, `peak_at_mm` | Highest temperatures during the string, and where (`[z, r]`) |
| `cooling` | `t_s`, `hottest_K` and `outside_K` through the string and 10 minutes after |
| `along` | Highest temperature inside and outside, along the can |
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

These are temperatures to stop at, not proof of strength. Emissivity is measured for oxidised Inconel only (0.65, Brookhaven), and estimated for the rest.

## Checks

| Check | Result |
|---|---|
| Cooling of metal that conducts perfectly, against `exp(-hAt/mc)` | Within 0.5% |
| 30 shots with cooling between, against the exact geometric series | Within 1%, and the same limit round |
| Heat spreading along a bar, against the exact cosine decay | Within 1% |
| Metal volume from the STL | Within 1% on tubes and baffles, 0.4% on `traditional`, 0.1% on `advanced-v1` |
