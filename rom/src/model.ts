/*!
 * Blowdown of a barrel through a chain of chambers, in SI units.
 *
 * The chain (conservative mass and energy per chamber, orifice links, positivity limiter, Heun steps) is adapted from
 * Bad Idea Labs `physics-core` by cameronpsutcliff (src/transient-1d.ts),
 * https://github.com/cameronpsutcliff/bad-idea-labs at decebd0de5f2976c9090bae5590541816866dc1c.
 * Published under the AGPL 3.0 or later with the author's permission; see THIRD_PARTY.md. The 1D barrel, the bullet, the two gases, the jet that carries
 * through the bores and the side channels are ours.
 */

import { type Gas, dischargeCoefficient, massFlux } from './gas.ts'

export interface Air {
  gamma: number
  R_J_per_kgK: number
  p_Pa: number
  T_K: number
}

/** The gas in the barrel when the bullet's base is `distance_m` from the muzzle. With 0, the muzzle is already open. */
export interface Shot {
  barrel_length_m: number
  bore_diameter_m: number
  distance_m: number
  breech_pressure_Pa: number
  base_pressure_Pa: number
  T_K: number
  v_m_per_s: number
  exit_v_m_per_s: number
  gas: Gas
  air: Air
  /** `[distance from the base, radius]`. Without it no bullet blocks the bores. */
  bullet_outline_m?: number[][]
}

export interface Chamber {
  id: string
  /** The bore that ends it. */
  z_to_mm: number
  volume_mm3: number
  bore_mm: number
  openings?: Opening[]
}

export interface Opening {
  to: string
  area_mm2: number
}

export interface Passage {
  connects: string[]
  volume_mm3: number
  gas_from_mm: number
  gas_to_mm: number
  openings?: Opening[]
}

/** The parts of `geometry.json` the model reads. */
export interface Can {
  muzzle_z_mm: number
  chambers: Chamber[]
  chamber_passages: Passage[]
}

export interface Coefficients {
  /** Flow through the inner bores over the ideal for gas at rest, without the share the jet carries straight through. */
  bore: number
  /** The same for the front bore, into open air. */
  front: number
  /** Discharge coefficient of side openings and channels. */
  side: number
  /** Bore diameters over which the jet through one bore loses 63 % of what it carries into the next. */
  carry: number
  /** Heat transfer to the walls in W/m2/K. */
  heat: number
}

/** What moves where at chosen moments, for drawing. Volumes are the chambers in order, then the side passages. */
export interface Detail {
  t_ms: number[]
  /** Where the bullet's base is from the muzzle, in mm */
  base_mm: number[]
  volumes: { kPa: number[]; kg_per_m3: number[] }[]
  /** `to` is -1 for the outside. A bore is one the bullet flies through. */
  links: { from: number; to: number; bore: boolean; kg_per_s: number[] }[]
  muzzle_kg_per_s: number[]
  /** Per moment, from the breech to the bullet or the muzzle */
  barrel: { m_per_s: number[][]; kPa: number[][] }
}

export interface Trace {
  t_ms: number[]
  chambers: { id: string; kPa: number[]; peak_kPa: number; peak_ms: number }[]
  passages: { kPa: number[]; peak_kPa: number }[]
  breech_kPa: number[]
  /** Out of the front bore and any vents. */
  exit_kg_per_s: number[]
  /** Highest total enthalpy flow to the outside, in W. */
  exit_power_W: number
  exit_peak_kg_per_s: number
  gas_in_can_mg: number[]
  /** Gauge pressure on the breech over time, from the hand-off. */
  breech_impulse_Pa_s: number
  /** Time for the blast chamber to fall from its peak to 1/e of it, or null if it doesn't within the run. */
  blowdown_ms: number | null
  vented_kg: number
  /** Relative error, a check on the solver. */
  mass_error: number
  steps: number
  detail?: Detail
}

const CELLS = 40
const CHANNEL_CELLS = 4
const COURANT = 0.45
const MAX_STEP = 8e-6
const SAMPLES = 101
const WALL_K = 293.15
const MM2 = 1e-6
const MM3 = 1e-9

interface Link {
  from: number
  /** -1 is the outside. */
  to: number
  area: number
  /** Set for bores the bullet flies through. */
  z?: number
  /** The bore whose jet reaches this one, -1 for the muzzle, and the share that gets through. */
  jet?: { link: number; share: number }
}

function limited(a: number, b: number): number {
  return a * b <= 0 ? 0 : Math.abs(a) < Math.abs(b) ? a : b
}

function radiusAt(outline: number[][], s: number): number {
  if (s < 0 || s > outline[outline.length - 1][0]) return 0
  let r = 0
  for (let i = 1; i < outline.length; i++) {
    const [s0, r0] = outline[i - 1]
    const [s1, r1] = outline[i]
    if (s >= s0 && s <= s1) r = Math.max(r, s1 > s0 ? r0 + ((r1 - r0) * (s - s0)) / (s1 - s0) : Math.max(r0, r1))
  }
  return r
}

function network(can: Can | null, carry: number): { volumes: number[]; links: Link[]; channels: number[][] } {
  const volumes: number[] = []
  const links: Link[] = []
  const channels: number[][] = []
  if (!can) return { volumes, links, channels }
  const index = new Map(can.chambers.map((c, i) => [c.id, i]))
  const at = (id: string): number => {
    if (id === 'outside') return -1
    const i = index.get(id)
    if (i === undefined) throw new Error(`unknown chamber ${id}`)
    return i
  }
  let z = can.muzzle_z_mm
  can.chambers.forEach((c, i) => {
    volumes.push(c.volume_mm3 * MM3)
    const share = Math.exp(-(c.z_to_mm - z) / (carry * c.bore_mm))
    links.push({
      from: i, to: i + 1 < can.chambers.length ? i + 1 : -1, area: (Math.PI / 4) * c.bore_mm ** 2 * MM2,
      z: (c.z_to_mm - can.muzzle_z_mm) / 1e3, jet: { link: i - 1, share },
    })
    z = c.z_to_mm
  })
  can.chambers.forEach((c, i) => {
    for (const o of c.openings ?? []) {
      const j = at(o.to)
      if (j === -1 || j > i) links.push({ from: i, to: j, area: o.area_mm2 * MM2 })
    }
  })
  for (const p of can.chamber_passages) {
    const length = p.gas_to_mm - p.gas_from_mm
    const cells = Array.from({ length: CHANNEL_CELLS }, (_, n) => {
      volumes.push((p.volume_mm3 / CHANNEL_CELLS) * MM3)
      return volumes.length - 1
    })
    for (let n = 1; n < CHANNEL_CELLS; n++) links.push({ from: cells[n - 1], to: cells[n], area: (p.volume_mm3 / length) * MM2 })
    for (const o of p.openings ?? []) {
      const j = at(o.to)
      const rear = j <= 0 ? can.muzzle_z_mm : can.chambers[j - 1].z_to_mm
      const middle = j < 0 ? p.gas_to_mm : (rear + can.chambers[j].z_to_mm) / 2
      const n = Math.max(0, Math.min(CHANNEL_CELLS - 1, Math.floor(((middle - p.gas_from_mm) / length) * CHANNEL_CELLS)))
      links.push(j < 0 ? { from: cells[n], to: -1, area: o.area_mm2 * MM2 } : { from: j, to: cells[n], area: o.area_mm2 * MM2 })
    }
    channels.push(cells)
  }
  return { volumes, links, channels }
}

/** Fire `shot` through `can`, or from a bare muzzle, until `end_ms` after the bullet's base leaves the barrel. */
export function simulate(shot: Shot, can: Can | null, k: Coefficients, end_ms = 5, moments?: readonly number[]): Trace {
  const { gas, air } = shot
  const { gamma: g, R_J_per_kgK: R, covolume_m3_per_kg: b } = gas
  const cv = R / (g - 1)
  const cvAir = air.R_J_per_kgK / (air.gamma - 1)
  const back = air.p_Pa
  const bore = (Math.PI / 4) * shot.bore_diameter_m ** 2
  const { volumes, links, channels } = network(can, k.carry)
  const M = volumes.length
  const N = CELLS
  const wet = volumes.map((v) => 5.8 * Math.pow(v, 2 / 3))
  const last = can ? can.chambers.length - 1 : -1

  // Barrel: mass, momentum and energy per cell. Chambers: propellant, air and energy.
  const size = 3 * (N + M)
  const y = new Float64Array(size)
  const y1 = new Float64Array(size)
  const d0 = new Float64Array(size)
  const d1 = new Float64Array(size)
  const c0 = 3 * N

  const start = shot.barrel_length_m - shot.distance_m
  const speed = shot.v_m_per_s
  const meanSpeed = (shot.v_m_per_s + shot.exit_v_m_per_s) / 2
  const exitTime = shot.distance_m > 0 ? shot.distance_m / meanSpeed : 0
  for (let i = 0; i < N; i++) {
    const xi = (i + 0.5) / N
    const p = shot.breech_pressure_Pa + (shot.base_pressure_Pa - shot.breech_pressure_Pa) * xi * xi
    const rho = 1 / ((R * shot.T_K) / p + b)
    const u = speed * xi
    const v = (bore * start) / N
    y[3 * i] = rho * v
    y[3 * i + 1] = rho * u * v
    y[3 * i + 2] = rho * v * (cv * shot.T_K + (u * u) / 2)
  }
  const airRho = back / (air.R_J_per_kgK * air.T_K)
  for (let c = 0; c < M; c++) {
    y[c0 + 3 * c + 1] = airRho * volumes[c]
    y[c0 + 3 * c + 2] = airRho * volumes[c] * cvAir * air.T_K
  }

  const rho = new Float64Array(N)
  const u = new Float64Array(N)
  const p = new Float64Array(N)
  const P = new Float64Array(M)
  const T = new Float64Array(M)
  const G = new Float64Array(M)
  const RR = new Float64Array(M)
  const share = new Float64Array(M)
  const flowMass = new Float64Array(links.length)
  const flowGas = new Float64Array(links.length)
  const flowHeat = new Float64Array(links.length)
  const moved = new Float64Array(links.length)
  const out = new Float64Array(M)
  const now = { muzzle: 0, muzzleGas: 0, muzzleHeat: 0, exit: 0, exitGas: 0, power: 0, fastest: 0 }

  const travel = (t: number): number =>
    t < exitTime ? shot.distance_m * (t / exitTime) - shot.distance_m : (t - exitTime) * shot.exit_v_m_per_s

  function rates(s: Float64Array, t: number, dt: number, d: Float64Array): void {
    d.fill(0)
    const inBore = t < exitTime
    const dx = (inBore ? shot.barrel_length_m + travel(t) : shot.barrel_length_m) / N
    const volume = bore * dx
    now.fastest = 1
    for (let i = 0; i < N; i++) {
      rho[i] = Math.max(1e-6, s[3 * i] / volume)
      u[i] = s[3 * i + 1] / s[3 * i]
      p[i] = Math.max(50, ((g - 1) * (s[3 * i + 2] / volume - (rho[i] * u[i] * u[i]) / 2)) / (1 - b * rho[i]))
      now.fastest = Math.max(now.fastest, Math.abs(u[i]) + Math.sqrt((g * p[i]) / (rho[i] * (1 - b * rho[i]))))
    }
    for (let c = 0; c < M; c++) {
      const mg = Math.max(0, s[c0 + 3 * c])
      const ma = Math.max(0, s[c0 + 3 * c + 1])
      const heat = mg * cv + ma * cvAir
      RR[c] = (mg * R + ma * air.R_J_per_kgK) / (mg + ma)
      G[c] = 1 + (mg * R + ma * air.R_J_per_kgK) / heat
      T[c] = s[c0 + 3 * c + 2] / heat
      P[c] = ((mg * R + ma * air.R_J_per_kgK) * T[c]) / (volumes[c] - mg * b)
      share[c] = mg / (mg + ma)
      out[c] = 0
    }

    const wall = inBore ? meanSpeed : 0
    d[1] += p[0] * bore
    for (let i = 1; i < N; i++) {
      const w = (wall * i) / N
      const l = i - 1
      const slope = (a: Float64Array, j: number): number => (j > 0 && j < N - 1 ? limited(a[j] - a[j - 1], a[j + 1] - a[j]) / 2 : 0)
      const rl = rho[l] + slope(rho, l), ul = u[l] + slope(u, l), pl = p[l] + slope(p, l)
      const rr = rho[i] - slope(rho, i), ur = u[i] - slope(u, i), pr = p[i] - slope(p, i)
      const cl = Math.sqrt((g * pl) / (rl * (1 - b * rl))), cr = Math.sqrt((g * pr) / (rr * (1 - b * rr)))
      const el = (pl * (1 - b * rl)) / (g - 1) + (rl * ul * ul) / 2, er = (pr * (1 - b * rr)) / (g - 1) + (rr * ur * ur) / 2
      const sl = Math.min(0, Math.min(ul - cl, ur - cr) - w), sr = Math.max(0, Math.max(ul + cl, ur + cr) - w)
      const hll = (fl: number, fr: number, ql: number, qr: number): number => (sr * fl - sl * fr + sl * sr * (qr - ql)) / (sr - sl)
      const f0 = bore * hll(rl * (ul - w), rr * (ur - w), rl, rr)
      const f1 = bore * hll(rl * ul * (ul - w) + pl, rr * ur * (ur - w) + pr, rl * ul, rr * ur)
      const f2 = bore * hll(el * (ul - w) + pl * ul, er * (ur - w) + pr * ur, el, er)
      d[3 * l] -= f0; d[3 * i] += f0
      d[3 * l + 1] -= f1; d[3 * i + 1] += f1
      d[3 * l + 2] -= f2; d[3 * i + 2] += f2
    }

    const e = N - 1
    now.muzzle = now.muzzleGas = now.muzzleHeat = now.exit = now.exitGas = now.power = 0
    if (inBore) {
      d[3 * e + 1] -= p[e] * bore
      d[3 * e + 2] -= p[e] * wall * bore
    } else {
      const ahead = M ? P[0] : back
      const Tl = (p[e] * (1 / rho[e] - b)) / R
      const T0 = Tl + (Math.max(0, u[e]) ** 2 * (g - 1)) / (2 * g * R)
      const p0 = p[e] * Math.pow(T0 / Tl, g / (g - 1))
      let mass: number, push: number, heat: number
      if (u[e] >= Math.sqrt(g * R * Tl)) {
        mass = rho[e] * u[e]
        push = p[e] + mass * u[e]
        heat = mass * ((g * R * T0) / (g - 1))
      } else if (p0 > ahead) {
        mass = massFlux(p0, T0, ahead, g, R)
        const pe = Math.max(ahead, p0 * Math.pow(2 / (g + 1), g / (g - 1)))
        const Te = T0 * Math.pow(pe / p0, (g - 1) / g)
        push = pe + mass * Math.sqrt(Math.max(0, (2 * g * R * (T0 - Te)) / (g - 1)))
        heat = mass * ((g * R * T0) / (g - 1))
      } else {
        const Ta = M ? T[0] : air.T_K, Ga = M ? G[0] : air.gamma, Ra = M ? RR[0] : air.R_J_per_kgK
        mass = -massFlux(ahead, Ta, p[e], Ga, Ra)
        push = Math.max(p[e], ahead * Math.pow(2 / (Ga + 1), Ga / (Ga - 1)))
        heat = (mass * Ga * Ra * Ta) / (Ga - 1)
      }
      d[3 * e] -= mass * bore
      d[3 * e + 1] -= push * bore
      d[3 * e + 2] -= heat * bore
      now.muzzle = mass * bore
      now.muzzleGas = now.muzzle * (mass > 0 ? 1 : M ? share[0] : 0)
      now.muzzleHeat = heat * bore
      if (!M) {
        now.exit = now.exitGas = now.muzzle
        now.power = now.muzzleHeat
      }
    }

    const base = travel(t)
    for (let n = 0; n < links.length; n++) {
      const link = links[n]
      let area = link.area
      if (link.z !== undefined && shot.bullet_outline_m) area -= Math.PI * radiusAt(shot.bullet_outline_m, link.z - base) ** 2
      area = Math.max(0, area)
      const i = link.from, j = link.to
      const pj = j < 0 ? back : P[j]
      const forward = P[i] >= pj
      const from = forward ? i : j
      const Tu = from < 0 ? air.T_K : T[from], Gu = from < 0 ? air.gamma : G[from], Ru = from < 0 ? air.R_J_per_kgK : RR[from]
      const up = Math.max(P[i], pj), down = Math.min(P[i], pj)
      const cd = dischargeCoefficient(link.z === undefined ? k.side : j < 0 ? k.front : k.bore, down / up, Gu)
      let m = cd * area * massFlux(up, Tu, down, Gu, Ru) * (forward ? 1 : -1)
      let mg = m * (from < 0 ? 0 : share[from])
      let h = (m * Gu * Ru * Tu) / (Gu - 1)
      if (link.jet) {
        const before = link.jet.link
        const jm = before < 0 ? now.muzzle : flowMass[before]
        if (jm > 0) {
          const through = link.jet.share * (area / link.area)
          m = m * (1 - link.jet.share) + jm * through
          mg = mg * (1 - link.jet.share) + (before < 0 ? now.muzzleGas : flowGas[before]) * through
          h = h * (1 - link.jet.share) + (before < 0 ? now.muzzleHeat : flowHeat[before]) * through
        }
      }
      flowMass[n] = m; flowGas[n] = mg; flowHeat[n] = h
      if (m > 0) out[i] += m
      else if (j >= 0) out[j] -= m
    }
    if (M) {
      d[c0] += now.muzzleGas
      d[c0 + 1] += now.muzzle - now.muzzleGas
      d[c0 + 2] += now.muzzleHeat
    }
    for (let n = 0; n < links.length; n++) {
      const { from: i, to: j } = links[n]
      const source = flowMass[n] > 0 ? i : j
      let scale = 1
      if (source >= 0 && out[source] > 0) {
        const most = (0.42 * (s[c0 + 3 * source] + s[c0 + 3 * source + 1])) / dt + (source === 0 ? Math.max(0, now.muzzle) : 0)
        if (out[source] > most) scale = most / out[source]
      }
      const m = flowMass[n] * scale, mg = flowGas[n] * scale, h = flowHeat[n] * scale
      moved[n] = m
      d[c0 + 3 * i] -= mg; d[c0 + 3 * i + 1] -= m - mg; d[c0 + 3 * i + 2] -= h
      if (j >= 0) {
        d[c0 + 3 * j] += mg; d[c0 + 3 * j + 1] += m - mg; d[c0 + 3 * j + 2] += h
      } else {
        now.exit += m
        now.exitGas += mg
        now.power += h
      }
    }
    if (k.heat > 0) for (let c = 0; c < M; c++) d[c0 + 3 * c + 2] -= k.heat * wet[c] * (T[c] - WALL_K)
  }

  const total = (): number => {
    let m = 0
    for (let i = 0; i < N; i++) m += y[3 * i]
    for (let c = 0; c < M; c++) m += y[c0 + 3 * c] + y[c0 + 3 * c + 1]
    return m
  }

  const end = exitTime + end_ms / 1e3
  const initial = total()
  const times: number[] = []
  const history = Array.from({ length: M + 3 }, () => [] as number[])
  const peak = new Float64Array(M)
  const peakAt = new Float64Array(M)
  const seen: { p: Float64Array; rho: Float64Array; q: Float64Array; muzzle: number; u: Float64Array; pb: Float64Array }[] = []
  let t = 0, impulse = 0, vented = 0, power = 0, exitPeak = 0, blowdown: number | null = null
  let step = 1e-7
  while (true) {
    rates(y, t, step, d0)
    const gauge = p[0] - back
    for (let c = 0; c < M; c++) {
      if (P[c] - back > peak[c]) {
        peak[c] = P[c] - back
        peakAt[c] = t - exitTime
        if (c === 0) blowdown = null
      }
    }
    if (M && blowdown === null && P[0] - back < peak[0] / Math.E) blowdown = (t - exitTime - peakAt[0]) * 1e3
    power = Math.max(power, now.power)
    exitPeak = Math.max(exitPeak, now.exit)
    times.push(t - exitTime)
    for (let c = 0; c < M; c++) history[c].push(P[c] - back)
    history[M].push(gauge)
    history[M + 1].push(now.exit)
    let held = 0
    for (let c = 0; c < M; c++) held += y[c0 + 3 * c]
    history[M + 2].push(held * 1e6)
    if (moments) {
      const dense = P.map((_, c) => (y[c0 + 3 * c] + y[c0 + 3 * c + 1]) / volumes[c])
      seen.push({ p: P.slice(), rho: dense, q: moved.slice(), muzzle: now.muzzle, u: u.slice(), pb: p.slice() })
    }
    if (t >= end) break

    const length = shot.barrel_length_m + Math.min(0, travel(t))
    let next = Math.min(MAX_STEP, (COURANT * length) / N / now.fastest, end - t)
    if (t < exitTime) next = Math.min(next, exitTime - t)
    step = Math.max(next, 1e-10)
    rates(y, t, step, d0)
    const leaving = now.exit
    for (let i = 0; i < size; i++) y1[i] = y[i] + step * d0[i]
    // A step that ends at the exit stays in the bore for both of its stages.
    const later = t < exitTime ? Math.min(t + step, exitTime * (1 - 1e-12)) : t + step
    rates(y1, later, step, d1)
    for (let i = 0; i < size; i++) y[i] += (step / 2) * (d0[i] + d1[i])
    impulse += (step / 2) * (gauge + p[0] - back)
    vented += (step / 2) * (leaving + now.exit)
    t = t + step >= exitTime && t < exitTime ? exitTime : t + step
    if (!Number.isFinite(y[0]) || !Number.isFinite(y[size - 1])) throw new Error('the estimate became unstable for this setup')
  }

  const t_ms = Array.from({ length: SAMPLES }, (_, i) => (i * end_ms) / (SAMPLES - 1))
  const sample = (values: number[], scale = 1): number[] => {
    let i = 0
    return t_ms.map((ms) => {
      while (i < times.length - 2 && times[i + 1] < ms / 1e3) i++
      const f = Math.max(0, Math.min(1, (ms / 1e3 - times[i]) / (times[i + 1] - times[i])))
      return (values[i] + (values[i + 1] - values[i]) * f) * scale
    })
  }
  const detail = (at: readonly number[]): Detail => {
    const near = at.map((ms) => { let i = 0; while (i < times.length - 1 && times[i] < ms / 1e3) i++; return seen[i] })
    const gauge = (v: number): number => (v - back) / 1e3
    const C = can?.chambers.length ?? 0
    const groups = [...Array.from({ length: C }, (_, c) => [c]), ...channels]
    const group = (c: number): number => (c < C ? c : C + channels.findIndex((cells) => cells.includes(c)))
    const over = (cells: number[], pick: (c: number) => number): number => cells.reduce((a, c) => a + pick(c), 0) / cells.length
    return {
      t_ms: [...at], base_mm: at.map((ms) => travel(ms / 1e3 + exitTime) * 1e3),
      volumes: groups.map((cells) => ({ kPa: near.map((s) => gauge(over(cells, (c) => s.p[c]))), kg_per_m3: near.map((s) => over(cells, (c) => s.rho[c])) })),
      // Flow along a channel stays inside one volume.
      links: links.flatMap((l, n) => {
        const from = group(l.from), to = l.to < 0 ? -1 : group(l.to)
        return from === to ? [] : [{ from, to, bore: l.z !== undefined, kg_per_s: near.map((s) => s.q[n]) }]
      }),
      muzzle_kg_per_s: near.map((s) => s.muzzle),
      barrel: { m_per_s: near.map((s) => [...s.u]), kPa: near.map((s) => [...s.pb].map(gauge)) },
    }
  }
  const mean = (cells: number[]): number[] => history[cells[0]].map((_, i) => cells.reduce((a, c) => a + history[c][i], 0) / cells.length)
  return {
    t_ms,
    chambers: (can?.chambers ?? []).map((c, i) => ({
      id: c.id, kPa: sample(history[i], 1e-3), peak_kPa: peak[i] / 1e3, peak_ms: peakAt[i] * 1e3,
    })),
    passages: channels.map((cells) => {
      const values = mean(cells)
      return { kPa: sample(values, 1e-3), peak_kPa: values.reduce((a, v) => Math.max(a, v), 0) / 1e3 }
    }),
    breech_kPa: sample(history[M], 1e-3),
    exit_kg_per_s: sample(history[M + 1]),
    exit_power_W: power,
    exit_peak_kg_per_s: exitPeak,
    gas_in_can_mg: sample(history[M + 2]),
    breech_impulse_Pa_s: impulse,
    blowdown_ms: last >= 0 ? blowdown : null,
    vented_kg: vented,
    mass_error: Math.abs(total() + vented - initial) / initial,
    steps: times.length,
    ...(moments ? { detail: detail(moments) } : {}),
  }
}
