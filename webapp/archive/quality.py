"""Quality of single lights: guiding RMS during the exposure (PHD2) and a score from robust baselines.

Guiding per light: RMS of the PHD2 guide error (RA, Dec, total, arcsec) over the samples that fall into
the exposure, settling after dithers left out - the same measure as the RMS of a guiding section.

Score: every metric of a light is compared with the median of its group (same camera, focal length and
filter - within the session or over the whole archive) in units of the robust spread (1.4826 x MAD):
  z <= 1.5 good, <= 2.5 normal, <= 4 watch, above reject - only in the direction that is worse
  (higher FWHM / HFR / eccentricity / guiding, fewer stars). Advisory only: nothing is moved or hidden.
"""
from __future__ import annotations

import bisect
import math
import statistics
from collections import defaultdict
from datetime import timedelta

# metric -> +1 when higher is worse, -1 when lower is worse. The background is shown but not scored: it
# follows the sky (moon, twilight, exposure), not the quality of the light.
METRICS = {"fwhm_px": 1, "hfr_px": 1, "ecc": 1, "stars": -1, "guide": 1}
# least spread a metric is assumed to have (relative to the median, absolute): seeing changes a few percent
# over a night anyway - an even group must not turn that into outliers
FLOOR = {"fwhm_px": (0.06, 0.0), "hfr_px": (0.06, 0.0), "ecc": (0.0, 0.04), "stars": (0.10, 0.0), "guide": (0.10, 0.15)}
MIN_GROUP = 6
BANDS = ((1.5, "good"), (2.5, "ok"), (4.0, "watch"), (math.inf, "reject"))


# --------------------------------------------------------------------------- guiding per light
def frame_guiding(lights, secs) -> dict[int, dict]:
    """light id -> {ra, dec, total (arcsec RMS), n samples} for the lights a guiding section covers."""
    samples = []                                         # (abs time, ra, dec), settled only
    for sec in secs:
        for row in sec.series or []:
            t, ra, dec = row[0], row[1], row[2]
            if ra is None or dec is None or (len(row) > 3 and row[3]):
                continue
            samples.append((sec.start_utc + timedelta(seconds=t), ra, dec))
    if not samples:
        return {}
    samples.sort(key=lambda s: s[0])
    times = [s[0] for s in samples]
    out = {}
    for f in lights:
        if f.date_obs is None or not f.exptime:
            continue
        i = bisect.bisect_left(times, f.date_obs)
        j = bisect.bisect_right(times, f.date_obs + timedelta(seconds=f.exptime))
        win = samples[i:j]
        if len(win) < 3:
            continue
        ra = math.sqrt(sum(s[1] ** 2 for s in win) / len(win))
        de = math.sqrt(sum(s[2] ** 2 for s in win) / len(win))
        out[f.id] = dict(ra=round(ra, 3), dec=round(de, 3), total=round(math.hypot(ra, de), 3), n=len(win))
    return out


def session_guiding(lights) -> dict[int, dict]:
    """Guiding per light for lights of one session (PHD2 sections around their time span)."""
    from .phd2 import sections_for
    timed = [f for f in lights if f.date_obs is not None]
    if not timed:
        return {}
    lo = min(f.date_obs for f in timed)
    hi = max(f.date_obs + timedelta(seconds=f.exptime or 0) for f in timed)
    return frame_guiding(timed, sections_for(lo, hi))


# --------------------------------------------------------------------------- score
def values(m, guide: dict | None) -> dict[str, float | None]:
    """Metric values of a light (star measurement m, guiding dict)."""
    return dict(fwhm_px=m.fwhm_px if m else None, hfr_px=m.hfr_px if m else None, ecc=m.ecc if m else None,
                stars=m.stars if m else None, background=m.background if m else None,
                guide=guide["total"] if guide else None)


def baselines(items) -> dict:
    """items: [(group key, {metric: value})] -> {group: {metric: (median, robust sigma)}}."""
    by: dict = defaultdict(lambda: defaultdict(list))
    for key, vals in items:
        for k, v in vals.items():
            if v is not None and k in METRICS:
                by[key][k].append(v)
    out = {}
    for key, metrics in by.items():
        out[key] = {}
        for k, vs in metrics.items():
            if len(vs) < MIN_GROUP:
                continue
            med = statistics.median(vs)
            mad = statistics.median(abs(v - med) for v in vs)
            rel, absolute = FLOOR.get(k, (0.02, 0.0))
            sigma = max(1.4826 * mad, abs(med) * rel, absolute, 1e-9)
            out[key][k] = (med, sigma)
    return out


def band(z: float | None) -> str | None:
    if z is None:
        return None
    for lim, name in BANDS:
        if z <= lim:
            return name
    return "reject"


def score(vals: dict, base: dict) -> dict:
    """{z: {metric: signed z (positive = worse)}, band: {metric: band}, worst, score 0-100}."""
    z = {}
    for k, v in vals.items():
        if v is None or k not in base or k not in METRICS:
            continue
        med, sigma = base[k]
        z[k] = round(METRICS[k] * (v - med) / sigma, 2)
    if not z:
        return dict(z={}, band={}, worst=None, score=None)
    bands = {k: band(max(v, 0.0)) for k, v in z.items()}
    worst = max((max(v, 0.0) for v in z.values()), default=0.0)
    pts = [max(0.0, 1.0 - max(v, 0.0) / 4.0) for v in z.values()]
    return dict(z=z, band=bands, worst=band(worst), score=round(100 * sum(pts) / len(pts)))


def group_key(f) -> tuple:
    """Lights that are comparable: same camera, focal length (rounded) and filter."""
    return (f.camera, round(f.focal) if f.focal else None, f.filter)
