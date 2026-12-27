import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { build } from 'esbuild'
import { criticalRatio, massFlux } from '../src/gas.ts'
import { coefficients as k, estimate, loads, shotFor, withMuzzle } from '../src/index.ts'
import { type Can, simulate } from '../src/model.ts'

const canOf = (name: string): Can => JSON.parse(readFileSync(new URL(`../../contract/chambers/${name}.json`, import.meta.url), 'utf8'))
const plain = canOf('plain'), vented = canOf('vented')
const setup = { can: plain, cartridge: '9mm-luger', load: '147-xtp-ultimate-max', barrel_in: 16 }
const shot = shotFor(setup.cartridge, setup.load, setup.barrel_in)

test('orifice flow: textbook choked value, continuous at the critical ratio, none backwards', () => {
  assert.ok(Math.abs(massFlux(1e6, 300, 1e5, 1.4, 287.05) - (0.040418 * 1e6) / Math.sqrt(300)) < 1)
  const r = criticalRatio(1.4)
  assert.ok(Math.abs(massFlux(1e6, 300, 1e6 * r * 1.0001, 1.4, 287.05) / massFlux(1e6, 300, 1e6 * r, 1.4, 287.05) - 1) < 1e-6)
  assert.equal(massFlux(1e5, 300, 1e6, 1.4, 287.05), 0)
})

test('mass is conserved with and without a can', () => {
  for (const can of [plain, vented, null]) assert.ok(simulate(shot, can, k).mass_error < 1e-10)
})

test('a can weakens the blast and pushes the bolt harder than a bare muzzle', () => {
  const e = estimate(setup)
  assert.ok(e.blast_dB > 0 && e.push > 1, `${e.blast_dB} dB, push ${e.push}`)
})

test('the blast follows the published power law', () => {
  const power = (can: Can | null) => simulate(shot, can, k).exit_power_W
  assert.ok(Math.abs(estimate(setup).blast_dB - 20 * Math.log10(Math.sqrt(power(null) / power(plain)) ** 1.1)) < 1e-9)
})

test('every load runs at both ends of its barrel range', () => {
  const wide: Can = { ...plain, chambers: plain.chambers.map((c) => ({ ...c, bore_mm: 13 })) }
  for (const l of loads) for (const barrel_in of l.barrel_in) {
    const e = estimate({ can: wide, cartridge: l.cartridge, load: l.load, barrel_in })
    assert.ok([e.blast_dB, e.push, ...e.trace.exit_kg_per_s].every(Number.isFinite), `${l.load} ${barrel_in}`)
    assert.ok(e.trace.mass_error < 1e-10)
  }
})

test('a barrel length between two table rows gives values between them', () => {
  const [a, b, c] = [10, 10.5, 11].map((x) => shotFor('9mm-luger', '124-xtp-ultimate-max', x))
  assert.ok(a.breech_pressure_Pa > b.breech_pressure_Pa && b.breech_pressure_Pa > c.breech_pressure_Pa)
  assert.throws(() => shotFor('9mm-luger', '124-xtp-ultimate-max', 40), /covers barrels/)
})

test('a smaller blast chamber peaks higher', () => {
  const moved = estimate({ ...setup, can: withMuzzle(plain, plain.muzzle_z_mm + 10) })
  assert.ok(moved.chamber_peaks_kPa[0].value > estimate(setup).chamber_peaks_kPa[0].value)
  assert.throws(() => withMuzzle(plain, 100), /first baffle/)
})

test('a bullet wider than a bore is an error', () => {
  assert.throws(() => estimate({ ...setup, can: { ...plain, chambers: plain.chambers.map((c) => ({ ...c, bore_mm: 8 })) } }), /doesn't fit/)
})

test('heat loss lowers the front pressures', () => {
  const [cold, warm] = [0, 1000].map((heat) => simulate(shot, plain, { ...k, heat }).chambers.at(-1)!.peak_kPa)
  assert.ok(warm < cold)
})

test('the committed bundle matches the source and never touches the network', async () => {
  const out = await build({ absWorkingDir: new URL('..', import.meta.url).pathname, entryPoints: ['src/index.ts'], bundle: true, format: 'esm', platform: 'neutral', target: 'es2022', write: false })
  const bundle = readFileSync(new URL('../../src/ssim/rom/rom.mjs', import.meta.url), 'utf8')
  assert.equal(out.outputFiles[0].text, bundle, 'run `npm run build`')
  assert.doesNotMatch(bundle, /fetch\(|XMLHttpRequest|WebSocket|^import /m)
})
