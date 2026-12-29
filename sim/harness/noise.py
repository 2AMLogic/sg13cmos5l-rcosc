"""Sampled device noise: generator, density check and period statistics.

Standard library only and no PDK: everything here is exercised by
``sim/tests/test_noise.py``. ``noisebench.py`` drives ngspice with it.

Densities are one-sided. A sequence is periodic with period ``n * dt`` and has
no DC or Nyquist component.
"""

from __future__ import annotations

import bisect
import cmath
import math
import random


def fft(values: list[complex], inverse: bool = False) -> list[complex]:
    """Radix-2 DFT (unscaled in both directions); length must be a power of 2."""
    n = len(values)
    if n == 0 or n & (n - 1):
        raise ValueError(f"FFT length {n} is not a power of two")
    out = list(values)
    j = 0
    for i in range(1, n):
        bit = n >> 1
        while j & bit:
            j ^= bit
            bit >>= 1
        j |= bit
        if i < j:
            out[i], out[j] = out[j], out[i]
    sign = 1 if inverse else -1
    size = 2
    while size <= n:
        half = size // 2
        for k in range(half):
            w = cmath.exp(sign * 2j * math.pi * k / size)
            for a in range(k, n, size):
                b = a + half
                t = out[b] * w
                out[b] = out[a] - t
                out[a] += t
        size *= 2
    return out


def loglog_interp(freqs: list[float], values: list[float], f: float) -> float:
    """Interpolate a positive spectrum on log-log axes; never extrapolates."""
    if not freqs[0] * (1 - 1e-9) <= f <= freqs[-1] * (1 + 1e-9):
        raise ValueError(f"{f:g} Hz is outside the table {freqs[0]:g}..{freqs[-1]:g} Hz")
    i = min(max(bisect.bisect_right(freqs, f), 1), len(freqs) - 1)
    x = math.log(f / freqs[i - 1]) / math.log(freqs[i] / freqs[i - 1])
    return values[i - 1] * (values[i] / values[i - 1]) ** x


def _spectrum(freqs, asd, n: int, dt: float, seed: int) -> list[complex]:
    """Hermitian DFT coefficients of one realization of amplitude density ``asd``."""
    rng = random.Random(seed)
    out = [0j] * n
    for k in range(1, n // 2):
        sigma = loglog_interp(freqs, asd, k / (n * dt)) * math.sqrt(n / (4 * dt))
        c = complex(rng.gauss(0.0, sigma), rng.gauss(0.0, sigma))
        out[k] = c
        out[n - k] = c.conjugate()
    return out


def synthesize(sources: list[tuple], n: int, dt: float) -> list[list[float]]:
    """One sequence per ``(freqs, asd, seed)``: independent Gaussian noise
    whose expected periodogram is ``asd**2``. The seed fixes the sequence (to
    rounding if the grouping into pairs changes; exactly for the same call)."""
    out: list[list[float]] = []
    for i in range(0, len(sources), 2):
        specs = [_spectrum(f, a, n, dt, s) for f, a, s in sources[i:i + 2]]
        # two real sequences from one complex transform
        if len(specs) == 2:
            joined = [a + 1j * b for a, b in zip(*specs)]
        else:
            joined = specs[0]
        time = fft(joined, inverse=True)
        out.append([v.real / n for v in time])
        if len(specs) == 2:
            out.append([v.imag / n for v in time])
    return out


def band_ratio(samples: list[float], dt: float, freqs, asd, band, z: float) -> dict:
    """Measured over expected power in ``band`` for one full period of a
    Gaussian signal, with the interval (in dB) for the true ratio.

    Each periodogram bin is exponentially distributed about its expectation,
    so the ratio of band sums has relative deviation sqrt(sum e^2) / sum e.
    """
    n = len(samples)
    spectrum = fft([complex(v) for v in samples])
    k_lo = max(1, math.ceil(band[0] * n * dt))
    k_hi = min(n // 2 - 1, math.floor(band[1] * n * dt))
    measured = expected = squares = 0.0
    for k in range(k_lo, k_hi + 1):
        e = loglog_interp(freqs, asd, k / (n * dt)) ** 2
        measured += 2 * dt * abs(spectrum[k]) ** 2 / n
        expected += e
        squares += e * e
    if not expected:
        raise ValueError(f"no bins in band {band}")
    ratio = measured / expected
    rel = z * math.sqrt(squares) / expected

    def db(x: float) -> float:
        return 10 * math.log10(x) if x > 0 else -math.inf

    return {
        "band_hz": list(band),
        "bins": k_hi - k_lo + 1,
        "error_db": db(ratio),
        "interval_db": [db(ratio / (1 + rel)),
                        db(ratio / (1 - rel)) if rel < 1 else math.inf],
    }


def grade(interval_db, tolerance_db: float) -> str:
    """``pass`` only if the whole interval is inside the tolerance, ``fail``
    only if it is wholly outside, else ``unresolved``."""
    lo, hi = interval_db
    if -tolerance_db <= lo and hi <= tolerance_db:
        return "pass"
    if lo > tolerance_db or hi < -tolerance_db:
        return "fail"
    return "unresolved"


def combine(verdicts: list[str]) -> str:
    if not verdicts:
        return "unresolved"
    if "fail" in verdicts:
        return "fail"
    return "pass" if all(v == "pass" for v in verdicts) else "unresolved"


def rising_crossings(times, values, level: float) -> list[float]:
    """Linearly interpolated times at which ``values`` rises through ``level``."""
    out = []
    for i in range(1, len(values)):
        a, b = values[i - 1], values[i]
        if a < level <= b:
            out.append(times[i - 1] + (times[i] - times[i - 1]) * (level - a) / (b - a))
    return out


def period_stats(crossings: list[float]) -> dict:
    periods = [b - a for a, b in zip(crossings, crossings[1:])]
    if len(periods) < 3:
        raise ValueError(f"only {len(periods)} periods")
    mean = math.fsum(periods) / len(periods)
    rms = math.sqrt(math.fsum((p - mean) ** 2 for p in periods) / (len(periods) - 1))
    diffs = [b - a for a, b in zip(periods, periods[1:])]
    return {
        "periods": len(periods),
        "mean_period_s": mean,
        "rms_period_jitter_s": rms,
        "rms_cycle_to_cycle_s": math.sqrt(math.fsum(d * d for d in diffs) / len(diffs)),
    }


def spread(values: list[float]) -> dict:
    """Mean and sample standard deviation."""
    if len(values) < 2:
        raise ValueError("need at least two values")
    mean = math.fsum(values) / len(values)
    return {"mean": mean, "sigma": math.sqrt(
        math.fsum((v - mean) ** 2 for v in values) / (len(values) - 1))}


#: two-sided Student t quantiles at 95 %, by degrees of freedom
_T95 = (12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228,
        2.201, 2.179, 2.160, 2.145, 2.131)


def seed_interval(rms: list[float], confidence: float) -> dict:
    """Pool one RMS per independent seed: the root of the mean variance, with a
    Student-t interval on the mean variance."""
    if confidence != 0.95 or not 2 <= len(rms) <= len(_T95) + 1:
        raise ValueError("only 95 % over 2 to 16 seeds is supported")
    var = spread([v * v for v in rms])
    half = _T95[len(rms) - 2] * var["sigma"] / math.sqrt(len(rms))
    return {"count": len(rms), "rms": math.sqrt(var["mean"]),
            "interval": [math.sqrt(max(var["mean"] - half, 0.0)),
                         math.sqrt(var["mean"] + half)]}
