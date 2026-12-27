/*!
 * Compressible flow through an orifice.
 *
 * Adapted from Bad Idea Labs `physics-core` by cameronpsutcliff (src/transient-1d.ts, src/data/catalog.ts),
 * https://github.com/cameronpsutcliff/bad-idea-labs at decebd0de5f2976c9090bae5590541816866dc1c.
 * Published under the AGPL 3.0 or later with the author's permission; see THIRD_PARTY.md.
 */

export interface Gas {
  gamma: number
  R_J_per_kgK: number
  covolume_m3_per_kg: number
}

export const criticalRatio = (g: number): number => Math.pow(2 / (g + 1), g / (g - 1))

/** Mass flow per area in kg/s/m2 from gas at rest at (p, T) into pressure `back`. */
export function massFlux(p: number, T: number, back: number, g: number, R: number): number {
  if (back >= p) return 0
  const r = back / p
  const rho = p / (R * T)
  if (r <= criticalRatio(g)) return Math.sqrt(g * p * rho) * Math.pow(2 / (g + 1), (g + 1) / (2 * (g - 1)))
  return Math.sqrt(2 * p * rho * (g / (g - 1)) * (Math.pow(r, 2 / g) - Math.pow(r, (g + 1) / g)))
}

/** A sharp-edged hole passes a larger share of the ideal flow as the pressure ratio across it grows. */
export function dischargeCoefficient(base: number, ratio: number, g: number): number {
  return base * (1 + 0.46 * Math.max(0, 1 - base) * (1 - Math.max(criticalRatio(g), Math.min(1, ratio))))
}
