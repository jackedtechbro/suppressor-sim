/** The instant estimate. It uses published values only and has not been checked against measurements; see docs/rom.md. */

import table from './loads.json' with { type: 'json' }
import { type Can, type Coefficients, type Shot, type Trace, simulate } from './model.ts'

export type { Can, Chamber, Detail, Opening, Passage, Shot, Trace } from './model.ts'

export interface LoadInfo {
  cartridge: string
  cartridge_name: string
  load: string
  bullet_g: number
  /** Barrel lengths the table covers, in inches. */
  barrel_in: [number, number]
  default_barrel_in: number
}

export interface Setup {
  can: Can & { front_z_mm?: number; od_mm?: number; max_od_mm?: number; rear_z_mm?: number | null }
  cartridge: string
  load: string
  barrel_in: number
  /** Overrides the load table, for a hand-off made by the barrel model. */
  shot?: Shot
  /** Moments in ms after the bullet leaves the barrel, to get `trace.detail` for drawing the flow */
  moments?: readonly number[]
}

export interface Estimate {
  kind: 'estimate'
  /** How much weaker the peak blast is than a bare muzzle's at the same distance, from the peak power leaving the can. */
  blast_dB: number
  /** Push on the bolt over a bare muzzle's. */
  push: number
  blowdown_ms: number | null
  chamber_peaks_kPa: { id: string; value: number; at_ms: number }[]
  exit_peak_g_per_s: number
  muzzle_velocity_m_per_s: number
  trace: Trace
  notes: string[]
}

/** Published values: 0.61 is the contraction of a sharp-edged hole, and a round jet keeps its core for about 6 diameters. */
export const coefficients: Coefficients = { bore: 0.61, front: 0.61, side: 0.61, carry: 6, heat: 0 }

// Fansler 1998, table 4: peak blast falls as (distance / scale)^-1.1, and the scale grows with the square root of the power.
const BLAST_EXPONENT = 1.1
const SOUND_M_PER_S = 343

const air = table.air

export const loads: readonly LoadInfo[] = table.loads.map((l) => ({
  cartridge: l.cartridge, cartridge_name: l.cartridge_name, load: l.load, bullet_g: l.bullet_g,
  barrel_in: [l.barrel_from_in, l.barrel_from_in + l.states.length - 1], default_barrel_in: l.default_barrel_in,
}))

/** The gas and bullet at the hand-off, between the two nearest barrel lengths the barrel model was run at. */
export function shotFor(cartridge: string, load: string, barrel_in: number): Shot {
  const l = table.loads.find((x) => x.cartridge === cartridge && x.load === load)
  if (!l) throw new Error(`no load ${load} for ${cartridge}`)
  const at = barrel_in - l.barrel_from_in
  if (!(at >= 0 && at <= l.states.length - 1)) {
    throw new Error(`${cartridge} covers barrels from ${l.barrel_from_in} to ${l.barrel_from_in + l.states.length - 1} in`)
  }
  const i = Math.min(l.states.length - 2, Math.floor(at)), f = at - i
  const [breech, base, T, v, exit] = l.states[i].map((a, n) => a * Math.pow(l.states[i + 1][n] / a, f))
  return {
    barrel_length_m: barrel_in * 0.0254, bore_diameter_m: l.bore_diameter_m, distance_m: l.distance_m,
    breech_pressure_Pa: breech, base_pressure_Pa: base, T_K: T, v_m_per_s: v, exit_v_m_per_s: exit,
    gas: l.gas, air, bullet_outline_m: l.outline_m,
  }
}

/** The can with its muzzle moved, for a different mount. Only the blast chamber changes, by its mean cross-section. */
export function withMuzzle<T extends Can>(can: T, muzzle_z_mm: number): T {
  const [first, ...rest] = can.chambers
  if (!first) return can
  const length = first.z_to_mm - can.muzzle_z_mm, left = first.z_to_mm - muzzle_z_mm
  if (!(left > 1)) throw new Error('the muzzle would reach the first baffle')
  return { ...can, muzzle_z_mm, chambers: [{ ...first, volume_mm3: (first.volume_mm3 * left) / length }, ...rest] }
}

let lastBare: { key: string; trace: Trace } | null = null
function bareTrace(shot: Shot): Trace {
  const key = JSON.stringify(shot)
  if (lastBare?.key !== key) lastBare = { key, trace: simulate(shot, null, coefficients) }
  return lastBare.trace
}

/** The whole estimate. Takes 10 to 50 ms, so call it on every change. Throws an `Error` with a readable message on bad input. */
export function estimate(setup: Setup): Estimate {
  const { can } = setup
  if (!can.chambers.length) throw new Error('this geometry has no chambers')
  const shot = setup.shot ?? shotFor(setup.cartridge, setup.load, setup.barrel_in)
  const notes: string[] = []
  const bullet = Math.max(0, ...(shot.bullet_outline_m ?? []).map(([, r]) => 2000 * r))
  const tight = can.chambers.find((c) => c.bore_mm <= bullet)
  if (tight) throw new Error(`the ${bullet.toFixed(2)} mm bullet doesn't fit the ${tight.bore_mm.toFixed(2)} mm bore after ${tight.id}`)

  const trace = simulate(shot, can, coefficients, 5, setup.moments), bare = bareTrace(shot)
  if (can.chamber_passages.some((p) => !p.openings?.length)) notes.push("This suppressor's side channels have no opening sizes, so they are left out.")
  if (shot.exit_v_m_per_s > SOUND_M_PER_S) notes.push("The bullet is supersonic. Its crack isn't part of these figures.")

  return {
    kind: 'estimate',
    blast_dB: BLAST_EXPONENT * 10 * Math.log10(bare.exit_power_W / trace.exit_power_W),
    push: trace.breech_impulse_Pa_s / bare.breech_impulse_Pa_s,
    blowdown_ms: trace.blowdown_ms,
    chamber_peaks_kPa: trace.chambers.map((c) => ({ id: c.id, value: c.peak_kPa, at_ms: c.peak_ms })),
    exit_peak_g_per_s: trace.exit_peak_kg_per_s * 1e3,
    muzzle_velocity_m_per_s: shot.exit_v_m_per_s,
    trace,
    notes,
  }
}
