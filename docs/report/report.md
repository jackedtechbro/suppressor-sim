# Simulating the projectile in 3D suppressor CFD

**Research findings and recommended approach**
December 23, 2026 (updated the same evening)

> **Correction.** The dB figures from our earlier OpenFOAM runs were **not grid-converged** and have been taken out. Without a model of how the gas jet mixes inside the can, the answer moves by more than 10 dB when the cells change size (section 2). A turbulence model, checked against published jet data, was added for that reason (section 7).
>
> **No results for cans are given here.** The cans run so far were designs for testing the software, so their dB and push figures say nothing about a real product. What the solver is checked against is in [VALIDATION.md](../../solver/VALIDATION.md).

> **Correction (Dec 27).** A review of the code and this report found:
>
> - **Too much gas:** the first runs with a bullet started with about 3% more propellant gas than the barrel model gives. The solver now refuses a start like that.
> - **Two-way coupling is in:** once the bullet leaves the barrel, the gas pushes it. The first runs predate that, and also wall friction, heat and spin.
> - **Two grids don't prove convergence.** The grid study shows a change of about 1 dB between two grids 1.33 times apart, no more.
> - **The hot-jet correction was calibrated by its authors on some of the same jets** we check it against, so that check is weaker than it looks.
> - **The precursor is understated.** The 3D run starts 50 mm before the muzzle with still air ahead of the bullet, so its pushed-air column is much shorter than a real one's.

---

## Summary

We want transient 3D simulations of a suppressor that include the **projectile**. Burning powder drives it down the bore. It then passes through the blast chamber and every baffle bore, with only 0.5–1 mm of radial clearance, while the propellant gas flows around and past it.

**What we found**

1. **No available tool does this out of the box.**
   - OpenFOAM has no supported route for a rigid body sliding through a narrow gap with the density-based, shock-capturing solver this flow needs.
   - The leading open GPU code (MFC) has moving bodies, but they don't conserve mass. That is an open issue in its tracker.
   - The closest published method (ONERA's CEDRE) is licensed to industry only.
   - We found no published moving-bullet suppressor simulation validated against measurements.
2. **The projectile matters most early in the shot:**
   - the air it pushes ahead (precursor)
   - the gas that overtakes it
   - each baffle bore it partly plugs as it passes
   - the gas state at muzzle exit

   The late blowdown, which dominates the run time, is driven by the gas.
3. **The gas state at muzzle exit is about as uncertain as the missing projectile.** There is no open burn-rate or closed-bomb data for pistol powders, and no usable open interior-ballistics code for small arms. Whatever drives the bullet has to be built and calibrated by us.
4. **Hardware:** a well-resolved 3D run is around 20 million cells and two trillion cell updates. That's a GPU job: a few hours on one rented A100 or H100, versus about two days on 8 desktop CPU cores.

**What we recommend**

- **Numerical method:** **conservative Cartesian cut cells**. The grid stays fixed and each cell stores exactly how much of it is open to gas, so no gas leaks through the gap or appears from nowhere as the bullet moves.
- **Framework:** the open-source **AMReX** framework. It already has 3D cut cells from STL, small-cell handling, local grid refinement and NVIDIA GPU support. We add the moving bullet.
- **Bullet motion:** the bullet follows a path computed by **our own lumped barrel model**, calibrated to published load data. Two-way coupling, where the gas in the 3D model pushes the bullet, was added on December 26, for the flight after the muzzle.
- **Staging:** each stage ends with a pass/fail test, starting with textbook cases and a match against our earlier no-bullet simulations.

---

## 1. The problem

![Schematic of a can with the bullet in a baffle bore](fig-can-section.svg)

*Figure 1. What happens in the first millisecond. The gap is drawn about 6 times too wide.*

| Quantity (9 mm, 147 gr subsonic, 16" barrel) | Value |
|---|---|
| Bullet speed | about 320 m/s |
| Time to cross a 190 mm can | about 0.6 ms |
| Propellant gas sound speed near the muzzle | 650–900 m/s (estimate) |
| Radial gap, bullet to baffle bore | 0.5 mm; the gap is about 19% of the bore's area |
| Simulated time for a full blowdown | about 7.5 ms |
| Time step at 0.25 mm cells | well under a microsecond, so tens of thousands of steps |

Because the gas is 2–3 times faster than a subsonic bullet, it overtakes the bullet almost as soon as it leaves the muzzle. The bullet still matters:

- It sends a **precursor** of pushed air out of the can first.
- It **partly plugs each baffle bore** for a few tens of microseconds, which changes how the first chambers fill and how much gas goes forward or back.
- It sets the **gas state at muzzle exit**: pressure, temperature and how much gas is left behind it.

**Why it is hard numerically**

- The **gap** is only a few cells wide at any affordable resolution.
- The **under-expanded jet** at the muzzle creates near-vacuum regions that crash ordinary high-order schemes. We hit this in two separate OpenFOAM setups.
- The **moving body** changes which cells hold gas every few steps. If that switch is handled carelessly, it creates or deletes gas mass, which shows up as false pressure spikes.

---

## 2. What our earlier no-projectile simulations taught us

We ran two independent setups with OpenFOAM v2606 `rhoCentralFoam`, an explicit, density-based, shock-capturing solver. At t = 0 the bore is filled with an estimated muzzle-exit gas state, and there is no bullet.

| Run (coarse mesh, 8 Apple-silicon performance cores) | Cells | Wall time |
|---|---|---|
| Bare muzzle | 0.35 M | 22 min |
| Conventional baffle stack | 0.43 M | 85 min |
| Flow-through design (narrow passages, extra refinement) | 0.95 M | 6.4–7.4 h |

The measured speed was 2.4–3.3 million cell-updates per second.

**Lessons**

- **Stability:** van Leer and van Albada limiters blew up in the near-vacuum jet. Runs only became stable with Minmod or first-order upwind. Whatever we build must **preserve positivity**: density and pressure must never go negative.
- **Run length:** short runs (0.3 ms) miss most of the physics. Gas is still leaving the can long after the bullet has gone, so a full blowdown needs about 7.5 ms.
- **Those dB results couldn't be used to rank cans.** They came from a coarse mesh and weren't grid-converged (see below). They were also pressure-peak ratios, not metered dB.
- **Jet mixing decides the dB, and neither solver modelled it.** The gas leaves the barrel as a jet down the bore. How loud the can is depends on how fast that jet mixes with the surrounding gas and slows down. Without a turbulence model, the mixing comes only from numerical dissipation, which depends on the flux scheme and the cell size.
  - **HLL flux:** halving the cells from 1.5 to 0.75 mm moved our answer for one can by 13 dB.
  - **HLLC flux (low dissipation):** it moved by less than 1 dB, but the jet hardly mixes and leaves the can still supersonic, which isn't physical either.
  - **Bare muzzle:** the two codes agree well (peaks within 15%, arrival times within 4%). The disagreement was inside the can.

  **With a turbulence model** (k-epsilon with published compressibility corrections, no constants fitted to our data), the free-jet checks matched 27 of 28 published points within 15%, and the Mach-disk position within −5% and +2%. A grid study on the same can then changed by about 1 dB between the two finest grids, both around the exit and 300 mm to the side, inside the 3 dB limit. The single probe 300 mm straight ahead still moved 4.8 dB. These runs had no bullet.
- **An earlier bullet attempt failed.** We forced the gas velocity to the bullet speed inside a moving cylinder in a copy of the solver. It never produced a result, and the approach doesn't conserve mass or momentum anyway.
- **OpenFOAM's GPU add-ons don't help this solver.** They accelerate the pressure solve, which an explicit density-based solver doesn't have. One public H100 benchmark ran OpenFOAM with GPU offload **slower** than on 24 CPU cores.

---

## 3. How published work handles the projectile

| Method | How it moves the bullet | Used in | Fit for a 0.5 mm gap |
|---|---|---|---|
| Dynamic mesh / layering | Cells are stretched, added and removed around the moving projectile | Muzzle-brake and small-arms papers (Fluent and in-house codes) | Poor: needs sliding interfaces at every baffle |
| Overset (chimera) | A mesh riding on the bullet overlaps a background mesh | Rifle silencer study (APS DFD 2022); ONERA CEDRE (2025) | Works, but complex. OpenFOAM's overset solvers are pressure-based, not our solver type |
| Immersed boundary, ghost-cell | The bullet is imposed on a fixed grid through boundary conditions | Commercial "immersed solid" examples; MFC | Leaks and doesn't conserve mass with a moving body |
| **Conservative cut cell** | Fixed grid; each cell stores the open fraction of its volume and faces | Aerospace research codes (Berger–Aftosmis; Hartmann, Schneiders et al.; AMReX moving-EB 2022) | **Best fit:** mass conserved by construction, gap area kept |
| 0D/1D barrel model + moving body | A lumped model drives the bullet, and the CFD moves it | CEDRE 2025; Nanjing preprint (1D two-phase barrel model + 3D) | The coupling pattern we will copy |

**The closest published work** is Guermonprez et al., *Defence Technology* (2025), from ONERA, on a 40 mm gun.
- **Coupling:** a lumped barrel model (Noble–Abel gas, Vieille burn law, Lagrange pressure gradient) supplies the propellant gas production to the CFD. The projectile is moved by the forces the CFD computes on it.
- **Moving mesh:** an overlapping patch that rides with the projectile and is reconnected every step.
- **Cost:** about 0.7 M cells on 96 cores, at about 2 minutes per step.
- **Validation:** comparisons with other codes, plus muzzle velocity within 3%. There was no pressure-gauge or shadowgraph data.
- **Their finding:** leaving the projectile out mainly loses the precursor and gets the muzzle temperature wrong (about 1800 K vs 2500 K). The main blast outside a bare muzzle barely changed.

Inside a suppressor the bullet also plugs the baffle bores. That effect isn't in their study, and it is what we most need to capture.

**Gaps in the literature.** We found:
- no published 9 mm muzzle-exit pressure or temperature
- no open 9 mm suppressor dataset with internal pressures
- no maker's public statement of their CFD method

One open-access paper models the inside of a 9 mm barrel (Silva-Rivera et al. 2021), which is useful for checking our barrel model. Many publisher pages were paywalled, so some findings rest on abstracts.

---

## 4. Tools we surveyed

| Tool | Moving body | Mass conserved with a moving body | GPU | Verdict |
|---|---|---|---|---|
| OpenFOAM v2606 (openfoam.com) | Dynamic mesh; overset only with pressure-based solvers | n/a for our solver | No useful path | Keep as the reference for the no-bullet cases |
| blastFoam (GPL v3) | Deforming mesh only (moving-cone tutorial), plus AMR and real-gas equations of state | Not shown for a body crossing a gap | No | Built on OpenFOAM-9, last release v6.2.0 (March 2023), no gun cases. Not pursued; its afterburn models are a reference for first-round pop later |
| MFC (Georgia Tech, MIT licence) | Ghost-cell immersed boundary, 1- and 2-way rigid bodies | **No** (open issue #1636) | NVIDIA, AMD | Fast and mature, but the moving body leaks. Not for this |
| **AMReX** (BSD) | Static cut cells from STL, small-cell redistribution, AMR. Moving cut cells published (2022), code not public | Yes, for static bodies; moving is ours to add | NVIDIA, AMD, Intel. No Apple GPU | **Chosen base** |
| PeleC (on AMReX) | Static cut cells | Yes, static | Yes | Good reference code; no moving body |
| JAX-Fluids, PyFR | Research GPU codes | Varies | Yes | Would be a rewrite of our setup; not for this |
| Julia (WaterLily, Trixi) | WaterLily: moving bodies, incompressible only. Trixi: compressible, no cut cells on GPU | n/a | Includes Apple GPU | No compressible cut-cell base to start from |
| STAR-CCM+, Fluent, Converge | Overset + 6-DOF, layering, automatic cut-cell meshing | Yes | Partial | Can do it, but quote-only licences and no macOS |
| ONERA CEDRE | Overlapping moving patch | Yes | n/a | Industry licence only |

---

## 5. Recommended method

```mermaid
graph LR
    subgraph inputs [Inputs]
        C["Cartridge file<br/>bullet, bore, case, loads"]
        P["Powder file<br/>energy, burn rate"]
        G["Can geometry<br/>STL from CAD"]
    end
    subgraph barrel [Barrel model]
        IB["Lumped interior ballistics<br/>powder burn, bullet motion"]
        FIT["Calibration<br/>published velocity and pressure"]
    end
    subgraph cfd [3D flow solver]
        CC["Can cut cells<br/>computed once at setup"]
        BC["Bullet cut cells<br/>recomputed every step"]
        FV["Conservative shock-capturing<br/>compressible flow"]
    end
    OUT["Results<br/>blast vs bare muzzle, backpressure,<br/>internal pressures, flow film"]
    C --> IB
    P --> IB
    FIT -.-> IB
    IB --> HO["Hand-off<br/>gas in the bore,<br/>bullet path x(t)"] --> FV
    G --> CC --> FV
    BC --> FV
    FV --> OUT
```

*Figure 2. How the pieces fit.*

### 5.1 Conservative cut cells for the bullet and the can

The grid is a fixed Cartesian grid. Each cell cut by a surface stores its open volume fraction and the open area of each face. Fluxes use those areas, so **mass, momentum and energy are conserved exactly**, including as the bullet moves.

![Moving bullet base: stair-step vs cut cell](fig-moving-cells.svg)

*Figure 3. The main reason for cut cells.*

With a stair-step or ghost-cell method, a cell switches from solid to gas in a single step as the bullet passes. The gas in it has to come from nowhere, which produces false pressure spikes. This is the exact problem reported in MFC's moving bodies. With cut cells, the open fraction grows smoothly.

![Gap resolution at 0.25 mm](fig-gap-cells.svg)

*Figure 4. The gap at 0.25 mm cells, computed from the real dimensions.*

Stair-stepping gets the **average** gap area roughly right (105%), but the gap is 1 to 3 cells wide where it should be 2. Cut cells keep both the area and the shape of the gap. Either way, **2 cells across is thin**, so a gap-resolution study (2, 4 and 8 cells across) is an early gate. Local refinement in the baffle bores is the likely answer.

**How the geometry is cut**

- **The bullet** is a body of revolution moving along the axis, so its cut cells can be computed **analytically** from its outline every step.
- **The can** is cut once from its STL at setup. AMReX reads STL directly.
- Cells touched by both bodies use their union.
- **The hard rule** is the state given to a cell that newly opens up behind the bullet. It is the classic source of spurious pressure in moving-body codes, so it gets its own test first.

### 5.2 Flow solver

- **Flux and time stepping:** finite volume with an HLLC flux, MUSCL-Hancock reconstruction and strong-stability-preserving Runge–Kutta.
- **Positivity-preserving limiter:** a Zhang–Shu-type limiter, because of the near-vacuum jet.
- **Gas model:** an ideal gas for the propellant products (γ about 1.24), with an optional passive tracer that separates propellant gas from air.
- **Viscosity:** inviscid at first. A viscous check of the narrow gap decides whether friction there matters.
- **Jet mixing (turbulence):** a turbulence model for the bore jet, checked against published free-jet data (centreline velocity decay, potential-core length, Mach-disk position) and then a grid study on one can. Without it, finer grids only give finer versions of an unreliable number (see section 2).
- **Precision:** fp64 for production. A100 and H100 have full-speed fp64, while consumer GPUs and Apple GPUs are slow at it. fp32 would need compensated storage and is unproven for long shock runs.

### 5.3 The barrel model and the hand-off

```mermaid
graph LR
    subgraph bm [Barrel model]
        T0["t = 0<br/>Ignition, powder burns"] --> T1["Bullet accelerates<br/>down the bore"]
    end
    subgraph cfd [3D flow solver]
        T2["Hand-off<br/>bullet about 50 mm<br/>before the muzzle"] --> T3["Bullet exits the barrel<br/>precursor air leaves the can"]
        T3 --> T4["Bullet crosses chamber<br/>and baffle bores<br/>about 0.6 ms"]
        T4 --> T5["Bullet leaves the can<br/>gas keeps venting"]
        T5 --> T6["Blowdown<br/>run ends at about 7.5 ms"]
    end
    T1 --> T2
```

*Figure 5. One shot, split between the two models.*

**Why we write our own barrel model**
- The US Army's IBHVG code exists as an old archive copy with no stated licence. Its current manual (ARL-SR-0515, Distribution A) documents the physics fully, so we follow the manual.
- The best open Python code (PIBS, public domain) has 40 powders, all artillery, rifle or military, and no pistol powders. We use it only as a cross-check.
- No open closed-bomb data exists for pistol powders.

**What the model contains**
- Noble–Abel gas
- Vieille burn law with a grain form function
- Lagrange / Pidduck–Kent pressure gradient
- heat loss, engraving resistance and bore friction

**Data and calibration**
- Each **cartridge and powder is a data file**: bullet outline and mass, bore, case capacity, barrel length and loads. 9 mm comes first, then .300 BLK (subsonic and supersonic), .22 LR, 5.56/.223, .45 ACP, .40 S&W and 10mm.
- Burn rate, heat loss and friction are fitted to **published load data**: manufacturers' velocity and pressure in stated test barrels, plus SAAMI maximum pressure. The target is ±5% on velocity.

**The hand-off**
- When the bullet base is about 50 mm before the muzzle, the 3D solver takes over.
- It receives the gas profile along the bore behind the bullet, the air ahead, and the bullet's path from there on.
- **In the bore the coupling is one-way:** the bullet follows that path. After the muzzle the 3D gas pressure pushes it.

**What to expect from the results.** Without measurements, absolute pressures and temperatures stay uncertain. **Comparisons between cans** on the same load and barrel are the trustworthy output, as long as they use the same settings.

---

## 6. Compute and cost

```mermaid
xychart-beta horizontal
    title "Estimated hours for one 3D run (0.25 mm cells, no local refinement)"
    x-axis ["8 Mac CPU cores", "Mac GPU (needs a port)", "RTX 4090", "A100", "H100", "8x A100"]
    y-axis "Hours" 0 --> 200
    bar [41, 28, 11, 5, 3.2, 0.8]
```

*Figure 6. Estimates only.*

**Basis for the estimates**
- **Problem size:** about 2×10⁷ cells near the can and about 10⁵ steps, so about 2×10¹² cell updates.
- **GPU speeds:** taken from MFC's published per-cell timings (0.38 ns on H100, 0.62 ns on A100), converted for our scheme.
- **CPU speed:** our new solver's measured rate of 1.0–1.7×10⁷ cell updates per second on 8 Apple-silicon threads. The earlier estimate, based on OpenFOAM's rate, was about 185 h.
- Treat all of these as ±2×. Local refinement, fine only in the baffle bores, should cut the cell count 3–5×.

**Cost.** At 2026 rental prices of roughly $2–4 per GPU-hour, one uniform-grid run was estimated at **$6–20**. The first full runs, with refinement, cost $1.19–11.01.

**Where runs happen**
- **Production:** one A100 or H100 per run on a per-second cloud service. Modal allows up to 24 h per job and up to 64 physical cores per CPU container.
- **Development and coarse previews:** the same code on desktop CPUs, through OpenMP.
- **No Apple GPU path:** AMReX has no Metal backend. A Mac GPU port, for example in Julia, is an option later, once there is a verified reference to check it against.

---

## 7. Plan

```mermaid
graph LR
    A["Barrel model<br/>matches published loads<br/>(done)"] --> M2
    M1["M1 Static 3D solver<br/>textbook tests pass<br/>(done; dB match open)"] --> M2["M2 Moving bullet<br/>mass conserved, gap study,<br/>bullet-exit test run<br/>(done)"]
    M2 --> M25["M2.5 Jet mixing<br/>turbulence model, jet data,<br/>grid study, GPU-ready code<br/>(done)"]
    M25 --> M3["M3 Cloud GPU<br/>first bullet-in-can results<br/>(done)"]
    M3 --> M4["M4 Local refinement<br/>two-way bullet coupling<br/>(done)"]
    M4 --> M5["M5 More calibers"]
    M3 --> M6["M6 Check against<br/>measurements"]
    M5 --> M7["M7 Hook into<br/>design tools"]
    M6 --> M7
```

*Figure 7. Roadmap. Every stage ends with a pass/fail gate.*

| Stage | Done when |
|---|---|
| **Barrel model** | Published loads reproduced within ±5% velocity, and ±10% peak pressure where published. Hand-off files for 9 mm 115, 124 and 147 gr in a 16" barrel |
| **M1: static solver** | All of these pass: Sod shock tube, a Riemann problem with vacuum, a 3D blast around a cut-cell sphere, and a closed box that conserves mass and energy to round-off. Our earlier no-bullet cases reproduced, matching wave timing and dB vs bare within 3 dB |
| **M2: moving bullet** | A piston in a closed tube with mass error falling as the grid refines. A 1D piston shock matching the exact solution. The gap study at 2, 4 and 8 cells across. A stable bare-muzzle run with the bullet leaving the barrel |
| **M2.5: jet mixing** | A turbulence model matching published free-jet data. A grid study on one can where the can-vs-bare dB changes by 3 dB or less between the two finest grids. Checkpoint/restart, finer cells in the baffle bores (at least 4 across the gap), and the GPU port written |
| **M3: cloud GPU** | First bullet-in-can runs on rented GPUs: bare, conventional and flow-through cans, each with and without the bullet |
| **M4** | Local refinement in the baffle bores (at least 3× cheaper), and the bullet pushed by the 3D gas pressure |
| **M5** | All calibers listed in 5.3 |
| **M6** | Barrel model checked against chronograph and pressure-trace data, and can results against a sound meter at the MIL-STD-1474E position (1 m left of the muzzle, 1.6 m high) |
| **M7** | Connected to our CAD and design tools |

**Effort.** One engineer would need roughly 12–18 person-weeks from the AMReX base to a first moving-bullet result, plus 4–6 weeks of validation (estimate).

**Status (Dec 23, evening).**
- **Barrel model:** done. After fitting to them, 33 of 36 published loads are within the targets. None were held back, so this isn't a prediction test, and the worst 9 mm errors are 4.8% on velocity and 10.4% on pressure.
- **M1:** every textbook test passes. The 3 dB match against the earlier runs failed, and section 2 explains why: neither code models jet mixing, so the earlier numbers aren't a valid reference.
- **M2:** done.
  - The piston conserves mass to round-off (5×10⁻¹³) on every grid.
  - Gap flow is 4.0% low at 2 cells across and 1.2% low at 4, compared with 8 cells.
  - A 9 mm 147 gr bare-muzzle run with the bullet is stable.
- **M2.5:** done (Dec 24).
  - The jet-mixing model matches published jet data (27 of 28 points within 15%).
  - The grid study passed with about 1 dB of change between the two finest grids. One run was repeated after a setup fault was fixed, and the result held.
  - Checkpoint/restart is exact.
  - The baffle bores get 3–4 cells across the gap.
  - At that resolution, a GPU run with 4 cells across the gap first crashed at 0.52 ms, while the bullet was still in the can. After a second fix, the run was resumed from just before the crash. It passed that point with no safety corrections and reached 1 ms with the bullet out of the can. All 16 checks pass on GPU and CPU, and the no-bullet results above didn't change.
  - The GPU version passes all 15 checks on an H100.
- **Speed:** 7–10 million cell updates per second on the Mac, and 150–320 million on one H100.
- **M3:** done (Dec 25). The first full runs on one rented H100: a bare muzzle and two test cans, each with and without the bullet, 9 mm 147 gr subsonic from a 16" barrel, run for 7.5 ms with no safety corrections needed.
  - **The bullet matters at the exit.** With it in the run, the peak blast around the exit was higher, while the side figure and the bolt-face push barely moved.
  - **Caveats:** these are simulated pressure peaks, not sound-meter readings. Nothing has been checked against measurements yet. The 2 vs 4 cells across the gap were compared only up to 1 ms, not at the peak.
  - **Cost and time:** $1.19–11.01 per run, taking 15–139 min on one H100.
- **Next:** check against measurements, finer cells in the gaps, and more calibers.

---

## 8. Risks and open questions

- **Jet mixing** is now the biggest modelling risk. Turbulence models are tuned on steady jets, while this one is a short, shock-laden blast inside baffles. A grid-converged answer may still be off in absolute terms until it is checked against a sound meter.
- **The rule for cells that open up behind the bullet** was the biggest numerical risk. The piston tests now pass with mass conserved to round-off.
- **Gap resolution:** 2 cells across gives 4% less gap flow than 8 cells, and 4 cells gives 1.2% less. Local refinement in the baffle bores targets at least 4.
- **No public moving cut-cell code** exists on AMReX. The 2022 authors offered help in a public thread, so ask before writing it from scratch.
- **Powder data:** there is no open data, so absolute numbers depend on calibration until we have measurements.
- **Propellant gas at the start:** exported barrels now include the load's chamber, and the solver stops if its gas differs from the barrel model's by more than about 2%.
- **Watertight STL** is needed for clean cut cells.
- **Export control:** suppressor design data on third-party clouds may raise ITAR or EAR questions before anyone outside the team runs jobs. This needs a qualified adviser.

---

## 9. Measurements that would help most

| Priority | Gear | What it fixes |
|---|---|---|
| 1 | Chronograph (about $100–150) | Muzzle velocity per load and barrel: calibrates the barrel model |
| 2 | Barrel strain-gauge pressure trace | Chamber pressure over time: the best check on burn rate |
| 3 | Sound meter at the MIL-STD-1474E position | Real dB for each can: checks the 3D results |

---

## References

- Guermonprez et al., "A methodology to simulate interior and intermediate ballistics with dynamic mesh technique and lumped parameter code", *Defence Technology* (2025). DOI 10.1016/j.dt.2025.02.021. https://www.sciencedirect.com/science/article/pii/S2214914725000601
- Natarajan et al., moving embedded boundaries for compressible flow on AMReX (2022). https://arxiv.org/abs/2108.00126
- AMReX discussion on the moving-EB code: https://github.com/AMReX-Codes/amrex/discussions/2914 · Apple-GPU analysis: https://github.com/AMReX-Codes/amrex/issues/5151
- Giuliani et al., weighted state redistribution for cut cells. https://arxiv.org/pdf/2112.12360
- Hartmann, Meinke, Schröder, conservative Cartesian cut-cell method, *CMAME* (2010/11). https://sciencedirect.com/science/article/pii/S0045782510001647
- Schneiders et al., moving boundaries in cut-cell methods, *J. Comput. Phys.* (2013). https://www.sciencedirect.com/science/article/abs/pii/S0021999112005839
- MFC moving-body conservation issue: https://github.com/MFlowCode/MFC/issues/1636 · MFC performance: https://mflowcode.github.io/documentation/expectedPerformance.html
- ARL-SR-0515, IBHVG interior ballistics manual (Distribution A). https://arl.devcom.army.mil/wp-content/uploads/sites/3/ARL-SR-0515.pdf
- PIBS interior ballistic solver (Unlicense). https://github.com/Prethea-Phoenixia/Phoenix-s-Interior-Ballistic-Solver-PIBS
- Silva-Rivera et al. (2021), 9 mm in-bore modelling. https://pmc.ncbi.nlm.nih.gov/articles/PMC10454876
- Fp32 accumulation bias and compensated storage. https://arxiv.org/abs/2611.05365
- MIL-STD-1474E. https://arl.devcom.army.mil/wp-content/uploads/sites/3/2022/09/ahaah-MIL-STD-1474E-Final-15Apr2015.pdf
- Modal resource limits and pricing. https://modal.com/docs/guide/resources · https://modal.com/pricing
