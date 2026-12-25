"""Sound levels of a pressure trace: peak, A-weighted (IEC 61672-1) and 1/3-octave bands."""

import numpy as np

P_REF = 20e-6
# IEC 61672-1 pole frequencies in Hz.
F1, F2, F3, F4 = 20.598997, 107.65265, 737.86223, 12194.217
BANDS_HZ = (500, 630, 800, 1000, 1250, 1600, 2000, 2500, 3150, 4000, 5000, 6300, 8000, 10000, 12500, 16000)


def dB(pressure: float) -> float:
    return float(20 * np.log10(max(pressure, 1e-12) / P_REF))


def a_response(f: np.ndarray) -> np.ndarray:
    """Complex A-weighting, 1 at 1 kHz."""
    def raw(f):
        s = 1j * np.asarray(f, dtype=float)
        return F4**2 * s**4 / ((s + F1) ** 2 * (s + F2) * (s + F3) * (s + F4) ** 2)
    return raw(f) / abs(raw(1000.0))


def _spectrum(p: np.ndarray, dt: float) -> tuple[np.ndarray, np.ndarray, int]:
    # Fade the cut end, which would otherwise read as a click.
    fade = max(2, len(p) // 20)
    p = np.array(p, dtype=float)
    p[-fade:] *= 0.5 * (1 + np.cos(np.linspace(0, np.pi, fade)))
    # At least 0.1 s, so the narrowest band holds many lines and the filter's tail doesn't wrap around.
    n = 1 << int(np.ceil(np.log2(max(2 * len(p), 0.1 / dt))))
    return np.fft.rfftfreq(n, dt), np.fft.rfft(p, n), n


def a_weighted(p: np.ndarray, dt: float) -> np.ndarray:
    f, spectrum, n = _spectrum(p, dt)
    return np.fft.irfft(spectrum * a_response(f), n)[: len(p)]


def third_octaves(p: np.ndarray, dt: float) -> list[float]:
    """Sound exposure level of each band in BANDS_HZ, dB re (20 uPa)^2 s, unweighted."""
    f, spectrum, n = _spectrum(p, dt)
    energy = 2 * np.abs(spectrum * dt) ** 2 / (n * dt)
    centres = 1000 * 10 ** (np.round(10 * np.log10(np.array(BANDS_HZ) / 1000)) / 10)
    out = []
    for c in centres:
        inside = (f >= c * 10**-0.05) & (f < c * 10**0.05)
        out.append(float(10 * np.log10(max(energy[inside].sum(), 1e-30) / P_REF**2)))
    return out


def describe(t: np.ndarray, p: np.ndarray) -> dict:
    """Every level of one trace on an even clock."""
    dt = float(t[1] - t[0])
    weighted, peak = a_weighted(p, dt), float(np.abs(p).max())
    arrival = float(t[np.argmax(np.abs(p) >= 0.1 * peak)]) if peak > 0 else None
    exposure = float(np.sum(weighted**2) * dt)
    return {
        "peak_dB": dB(peak),
        "peak_dBA": dB(float(np.abs(weighted).max())),
        "exposure_dBA": 10 * np.log10(max(exposure, 1e-30) / P_REF**2),
        "LIAeq100ms_dBA": 10 * np.log10(max(exposure / 0.1, 1e-30) / P_REF**2),
        "arrival_s": arrival,
        "bands_dB": third_octaves(p, dt),
    }
