/** SilentLab's instant estimate. Everything here is an estimate fitted to a few 3D runs; docs/rom.md says how far to trust it. */

import calibration from './calibration.json' with { type: 'json' }
import table from './loads.json' with { type: 'json' }
import { type NearestMeasured, nearestMeasured } from './measured.ts'
import { type Can, type Shot, type Trace, simulate } from './model.ts'

export { type CanShape, type MeasuredCan, type NearestMeasured, measuredCans, nearestMeasured } from './measured.ts'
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

export interface Range {
  value: number
  low: number
  high: number
}

export interface Setup {
  can: Can & { front_z_mm?: number; od_mm?: number; max_od_mm?: number; rear_z_mm?: number | null }
  cartridge: string
  load: string
  barrel_in: number
  /** Overrides the load table, for a hand-off made by the barrel model. */
  shot?: Shot
  /** For a can with no 3D run behind the fit, so the bands are wider. */
  new_shape?: boolean
  /** Moments in ms after the bullet leaves the barrel, to get `trace.detail` for drawing the flow */
  moments?: readonly number[]
}

export interface Estimate {
  kind: 'estimate'
  /** How much quieter than a bare muzzle, averaged over the probes around the exit. */
  exit_dB: Range
  /** The same 300 mm to the side of the muzzle. */
  side_dB: Range
  /** Push on the bolt over a bare muzzle's. */
  push: Range
  blowdown_ms: number | null
  chamber_peaks_kPa: (Range & { id: string; at_ms: number })[]
  exit_peak_g_per_s: number
  muzzle_velocity_m_per_s: number
  trace: Trace
  nearest_measured: NearestMeasured | null
  /** True when the setup is unlike the 3D runs behind the fit, so the bands are wider. */
  extrapolated: boolean
  notes: string[]
}

// From the held-out runs in docs/rom.md, which miss by up to 2.5 dB, 27 % of the extra push and 22 % of a peak.
const BAND = { dB: 4, push: 0.35, least_push: 0.05, peak: 0.25 }
const WIDER = 1.5
const SOUND_M_PER_S = 343
const FITTED = { cartridge: '9mm-luger', barrel_in: [12, 20] }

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
  if (lastBare?.key !== key) lastBare = { key, trace: simulate(shot, null, calibration.coefficients) }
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

  const trace = simulate(shot, can, calibration.coefficients, 5, setup.moments), bare = bareTrace(shot)
  const barrel_in = shot.barrel_length_m / 0.0254
  const stretch = setup.cartridge !== FITTED.cartridge || barrel_in < FITTED.barrel_in[0] || barrel_in > FITTED.barrel_in[1]
  const extrapolated = stretch || !!setup.new_shape
  if (setup.new_shape) notes.push("No 3D run of this shape is behind the guess, so its ranges are wider. The chambers were read from the STL.")
  if (stretch) notes.push('The 3D runs behind this are all 9mm from a 16 in barrel, so this setup is a stretch.')
  if (can.chamber_passages.some((p) => !p.openings?.length)) notes.push("This suppressor's side channels have no opening sizes, so they are left out.")
  if (shot.exit_v_m_per_s > SOUND_M_PER_S) notes.push("The bullet is supersonic. Its crack isn't part of these figures.")

  const wide = extrapolated ? WIDER : 1
  const less = 10 * Math.log10(bare.exit_power_W / trace.exit_power_W)
  const dB = (line: typeof calibration.exit): Range => {
    const value = Math.max(0, line.bullet + line.slope * less)
    return { value, low: Math.max(0, value - BAND.dB * wide), high: value + BAND.dB * wide }
  }
  const push = trace.breech_impulse_Pa_s / bare.breech_impulse_Pa_s
  const pushBand = Math.max(BAND.least_push, Math.abs(push - 1) * BAND.push) * wide
  const front = can.front_z_mm ?? can.chambers[can.chambers.length - 1].z_to_mm
  return {
    kind: 'estimate',
    exit_dB: dB(calibration.exit), side_dB: dB(calibration.side),
    push: { value: push, low: push - pushBand, high: push + pushBand },
    blowdown_ms: trace.blowdown_ms,
    chamber_peaks_kPa: trace.chambers.map((c) => ({
      id: c.id, value: c.peak_kPa, low: c.peak_kPa * (1 - BAND.peak * wide), high: c.peak_kPa * (1 + BAND.peak * wide), at_ms: c.peak_ms,
    })),
    exit_peak_g_per_s: trace.exit_peak_kg_per_s * 1e3,
    muzzle_velocity_m_per_s: shot.exit_v_m_per_s,
    trace,
    nearest_measured: nearestMeasured({
      cartridge: setup.cartridge, subsonic: shot.exit_v_m_per_s < SOUND_M_PER_S, length_mm: front - Math.min(0, can.rear_z_mm ?? 0),
      od_mm: can.max_od_mm ?? can.od_mm ?? 38, baffles: can.chambers.length - 1, flow_through: can.chamber_passages.length > 0,
    }),
    extrapolated, notes,
  }
}
