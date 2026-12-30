# References

What the simulator is built on. Code and data we use, with their licences, are in [THIRD_PARTY.md](../THIRD_PARTY.md). The source of each number in `data/` is in its own file.

## Solver

| Used for | Source |
|---|---|
| Grid, refinement and GPU support | Zhang et al., "AMReX: a framework for block-structured adaptive mesh refinement", *J. Open Source Software* 4(37), 1370, 2019 |
| HLLC flux | Toro, Spruce and Speares, "Restoration of the contact surface in the HLL-Riemann solver", *Shock Waves* 4, 1994 |
| HLL flux, used in strong shocks | Harten, Lax and van Leer, "On upstream differencing and Godunov-type schemes for hyperbolic conservation laws", *SIAM Review* 25, 1983 |
| Why strong shocks need it | Quirk, "A contribution to the great Riemann solver debate", *Int. J. Numer. Methods Fluids* 18, 1994 |
| Small cut cells | Giuliani et al., "A weighted state redistribution algorithm for embedded boundary grids", [arXiv 2112.12360](https://arxiv.org/abs/2112.12360) |
| Moving cut cells, background | Hartmann, Meinke and Schröder, *Comput. Methods Appl. Mech. Eng.*, 2010 ([link](https://sciencedirect.com/science/article/pii/S0045782510001647)); Schneiders et al., *J. Comput. Phys.*, 2013 ([link](https://www.sciencedirect.com/science/article/abs/pii/S0021999112005839)); Natarajan et al., 2022, [arXiv 2108.00126](https://arxiv.org/abs/2108.00126) |
| Compressible turbulence | Sarkar et al., *J. Fluid Mech.* 227, 1991 |
| Hot jets | Abdol-Hamid, Pao, Massey and Elmiligui, *J. Fluids Eng.* 126, 844, 2004; formula, cap and model comparison from Georgiadis, Yoder and Engblom, AIAA 2006-0490 |
| Wall friction | Spalding, "A single formula for the law of the wall", *J. Appl. Mech.* 28, 1961; van Driest, "Turbulent boundary layer in compressible fluids", *J. Aeronaut. Sci.* 18, 1951 |
| Wall heat | Kader, *Int. J. Heat Mass Transfer* 24, 1981 |
| Rifling drag | Nikuradse, *Strömungsgesetze in rauhen Rohren*, VDI-Forschungsheft 361, 1933 |

## Barrel model

| Used for | Source |
|---|---|
| Lumped interior ballistics | IBHVG2: BRL-TR-2829 and [ARL-SR-0515](https://arl.devcom.army.mil/wp-content/uploads/sites/3/ARL-SR-0515.pdf) |
| Starting values for powders | [PIBS](https://github.com/Prethea-Phoenixia/Phoenix-s-Interior-Ballistic-Solver-PIBS) |
| Handing a lumped barrel model to a 3D solver | Guermonprez et al., *Defence Technology*, 2025, [doi 10.1016/j.dt.2025.02.021](https://doi.org/10.1016/j.dt.2025.02.021) |

## Sound and heat

| Used for | Source |
|---|---|
| Sound carried to the microphones | Ffowcs Williams and Hawkings, *Phil. Trans. R. Soc. A* 264, 1969; Spalart and Shur, *Int. J. Aeroacoustics* 8, 2009 |
| Bullet crack | Whitham, "The flow pattern of a supersonic projectile", *Comm. Pure Appl. Math.* 5, 1952 |
| Jet noise | Stone, NASA TM X-71618, 1974; NASA/TM-2009-215524 |
| Microphone positions | MIL-STD-1474E; SAAMI Z299.6-2025 |
| Cooling between shots | Churchill and Chu, *Int. J. Heat Mass Transfer* 18, 1975 |

## Instant estimate

| Used for | Source |
|---|---|
| Chain of chambers and orifice flow | Bad Idea Labs `physics-core`, see [THIRD_PARTY.md](../THIRD_PARTY.md#bad-idea-labs-physics-core) |
| Blast from the power leaving the can | Fansler, "Description of muzzle blast by modified ideal scaling models", *Shock and Vibration* 5, 1998, [doi 10.1155/1998/640253](https://doi.org/10.1155/1998/640253) |
| Flow through sharp-edged holes, and how far a jet holds together | Textbook values: contraction 0.61, core about 6 diameters |

## Measurements the solver is tested against

| Test | Source |
|---|---|
| Mach 2 jets | Seiner, Ponton, Jansen and Lagen, AIAA 92-02-046 |
| Subsonic jets | Bridges and Wernet, AIAA 2010-3751 and NASA/TM-2011-216807 |
| Both sets of jet data | NASA's [Turbulence Modeling Resource](https://tmbwg.github.io/turbmodels/) |
| Mach disk position | Crist, Glass and Sherman, *AIAA Journal*, 1966, as quoted by Patel et al., *J. Fluid Mech.* 1000, A60, 2024 |
| Crack length | Volgyesi et al., MobiSys 2007 |

The [report](report/report.md) lists more background reading.
