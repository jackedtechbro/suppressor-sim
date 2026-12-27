# Sound at 1 m and at the ear

`ssim post <run>` reads a finished run and writes `post/sound.json`, which `ssim pack` copies into the `.gcsim` file. The code is in `src/ssim/acoustics/`. It runs in seconds on a Mac.

**Use the levels to compare cans.** No level here has been checked against a measured suppressed shot, and absolute suppressed dB is uncertain.

## Where the microphones are

Both follow SAAMI Z299.6 (2025), figure 1, and are level with the bore, 1.6 m above the ground.

| Spot | Position |
|---|---|
| `1m` | 1 m to the shooter's left, square to the bore, level with the bare muzzle or the **front face of the suppressor** |
| `ear` | 300 mm behind the breech face and 152 mm to the right of the bore |

MIL-STD-1474E gives the 1.6 m height and a position 15 cm from the ear. The "1 m left of the muzzle" spot that everyone credits to it isn't in its impulse-noise text, so SAAMI is the source here.

**These are the long-gun positions, for every caliber.** For handguns SAAMI's figure 2 puts the ear microphone 660 mm behind the breech face, so a pistol's `ear` level here reads high next to a SAAMI handgun test. SAAMI also averages real shots; this is one simulated one.

The ground, the shooter and the gun's body are left out. An echo off the ground arrives about 7 ms after the direct sound at 1 m, so it doesn't change the peak.

## Fields

| Field | What it is |
|---|---|
| `spl_1m_dB`, `spl_ear_dB` | Unweighted peak of the blast, dB re 20 µPa |
| `spl_1m_dBA`, `spl_ear_dBA` | Peak of the same trace after A-weighting |
| `exposure_1m_dBA`, `exposure_ear_dBA` | A-weighted sound exposure level of the recorded trace, re 1 s |
| `reaches_1m_ms` | When the trace first passes 10% of its peak, after the bullet leaves the barrel |
| `spectrum` | Sound exposure level at 1 m in 1/3-octave bands, 500 Hz to 16 kHz, unweighted |
| `crack_1m_dB`, `crack_1m_dBA` | Bullet crack **1 m to the side of the bullet's path, downrange**. `null` below Mach 1.05 |
| `crack_heard_from_mm`, `crack_ms`, `bullet_mach` | How far ahead of the exit the crack is first heard 1 m from the path, its length, and the bullet's Mach number |
| `jet_1m_dBA`, `jet_ear_dBA` | Loudest millisecond of the gas jet's roar. It's an average over that time, not a peak |
| `jet` | The jet's speed and total temperature at its loudest, its exposure and its spectrum at 1 m |
| `traces.m1`, `traces.ear` | Blast pressure over time |
| `notes` | Why a figure is missing |

The three sounds are kept apart. The `spl_` levels are the blast only.

**The crack never reaches the muzzle microphone or the shooter directly.** Its wave runs forward from the bullet, so it's only heard ahead of the exit by `crack_heard_from_mm` or more. A shooter hears it as an echo off the ground and what's downrange, which isn't modelled.

## How each is worked out

- **Blast:** the solver records pressure and velocity on a closed cylinder around the can. The Ffowcs Williams–Hawkings integral for a surface the gas can cross carries that out to the listener, with the pressure-based density of Spalart & Shur (2009) so that hot gas crossing the surface isn't mistaken for sound. The barrel's cross-section is cut out of the back cap.
- **The bullet crossing the front cap** would sound like a click of 80 Pa or more, as loud as a good can. For those moments, about 0.2 ms, the disc within 3 bullet diameters of the axis follows a straight line in time instead.
- **A-weighting:** the IEC 61672-1 filter, applied to the trace with its phase.
- **Crack:** Whitham's theory (1952), with the F-function of the bullet's own outline and his equal-area rule for the shocks. The wake is assumed to narrow to half the base, which affects the length but not the peak.
- **Jet:** the 90° level correlation in NASA TM X-71618 (Stone 1974), with the spectrum of table I in NASA/TM-2009-215524. The jet's speed, temperature and size come from the fluxes in `out/exit.csv`, as if the jet were steady at every instant. That report's own newer fit reads 0.8 to 2.5 dB lower. Screech and shock noise are left out, so it can read low.

## Checks

| Check | Result |
|---|---|
| Off-centre point source, 3 directions, against the exact field | Within 1% of the peak at every instant, 0.05 dB in peak level, 0.3 dB in the bands that carry the sound |
| Source outside the surface, which should give silence | Under 2% |
| Streamlined body leaving through the cap at 300 m/s | Under 10 Pa. 78 Pa without the fix |
| A-weighting against the table in IEC 61672-1 | Within 0.06 dB |
| Crack length against 196 rifle shots, 5.56 and 7.62 mm at 3 to 25 m (Volgyesi et al., MobiSys 2007) | Within 15% |
| Crack peak against the usual closed formula | 0 to 2.5 dB above it. Measurements of those calibers are about 2 dB above it (Stoughton 1997, quoted by Flamme & Murphy 2019) |
| Jet level against measured jets (Tam, Golebiowski & Seiner 1996, figure 4) | Within 3 dB for jets at 1.5 and 1.9 times the speed of sound. 6 dB low for one at 3.3 times, total temperature 1440 K |

The bullet sizes in the crack checks are typical ones, because the papers don't give them. No measured crack pressure was available in full, only that 2 dB remark.

### A bare 9 mm against published levels

At 1 m to the side, subsonic 9 mm, no suppressor:

| Source | Barrel | Level |
|---|---|---|
| [Finnish suppressor trials 1999](http://guns.connect.fi/rs/trial1999.html), MP5, 312 m/s | 225 mm | 155 dB (152 dB at the shooter) |
| [PEW Science 6.85](https://pewscience.com/sound-signature-reviews-free/sss-6-85-research-supplement-unsuppressed-subguns), HK SP5 | 8.9 in | 162.4 dB |
| The same, SP5K | 5.8 in | 164.5 dB |
| Our run `first-bare-bullet`, 147 gr | 16 in | 147 to 151 dB |

- **Ours isn't from the integral yet.** That run has no recording surface. It's the peak 300 mm to the side, 2340 Pa, carried to 1 m: 151 dB if it falls as 1/r, 147 dB if it keeps falling as it did from 150 to 300 mm.
- **The barrels differ.** The barrel model gives 9.3 MPa at the muzzle for 8.9 in and 3.8 MPa for 16 in. PEW's two barrels show how the level follows that pressure. Carrying that trend on to 16 in, which is a guess from two points, gives about 3 dB less: roughly 152 dB on the Finnish scale and 159 dB on PEW's.
- **So ours is 1 to 12 dB low**, and the published figures are 7 dB apart. The likely cause on our side is the grid: 4 mm cells at that distance round off the sharp front of the blast, and that takes most from the peak. It affects bare and suppressed runs alike, but not equally.
